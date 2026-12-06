"""A private, revocable customer view tied to an authorized operations session."""

from secrets import token_urlsafe
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials

from . import pilot_customer_controls as controls, pilot_suboperators
from .pilot import router as pilot_router, security, who
from .pilot_engagement import customer_router as engagement_router
from .pilot_requests import customer_router as requests_router
from .pilot_store import now, session_fingerprint, store, transaction_guard


MOUNT = "/api/ops/mirror"
TTL = 20 * 60
TRADING = {"orders", "funds", "block-trades", "ipos", "reconcile", "quant"}
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_mirror_grants (
        id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL,
        operator_id INTEGER NOT NULL REFERENCES pilot_users(id),
        operator_session TEXT NOT NULL REFERENCES pilot_sessions(token) ON DELETE CASCADE,
        customer_id INTEGER NOT NULL REFERENCES pilot_users(id), expires INTEGER NOT NULL)""",
    """CREATE INDEX IF NOT EXISTS pilot_mirror_customer ON pilot_mirror_grants(customer_id)""",
    """CREATE TABLE IF NOT EXISTS pilot_mirror_events (
        id TEXT PRIMARY KEY, grant_id TEXT NOT NULL,
        operator_id INTEGER NOT NULL REFERENCES pilot_users(id),
        customer_id INTEGER NOT NULL REFERENCES pilot_users(id),
        action TEXT NOT NULL, route TEXT, created INTEGER NOT NULL)""",
    """CREATE INDEX IF NOT EXISTS pilot_mirror_audit_customer ON pilot_mirror_events(customer_id,created)""",
)


def record(db, grant, action, route=None, identifier=None):
    db.execute("""INSERT INTO pilot_mirror_events VALUES (?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING""",
               (identifier or str(uuid4()), grant["id"], grant["operator_id"], grant["customer_id"], action, route, now()))


def allow(db, user, owner, *, trade=False):
    primary = controls.require_operator(db, user, owner)
    controls.require_customer(db, owner)
    if controls.blocked(db, owner) or db.execute("SELECT 1 FROM pilot_disabled_accounts WHERE user_id=?", (owner,)).fetchone():
        raise HTTPException(403, "customer_login_restricted")
    if not primary:
        granted = set(pilot_suboperators.permissions_for(db, user["id"]))
        if not {"funding", "orders"} <= granted or (trade and "trade" not in granted):
            raise HTTPException(403, "suboperator_permission_required")


def get_grant(db, digest, *, trade=False):
    grant = db.execute("""SELECT g.*,ou.role AS operator_role,cu.login AS customer_login
        FROM pilot_mirror_grants g JOIN pilot_sessions s ON s.token=g.operator_session AND s.user_id=g.operator_id
        JOIN pilot_users ou ON ou.id=g.operator_id JOIN pilot_users cu ON cu.id=g.customer_id
        WHERE g.digest=? AND g.expires>? AND s.expires>? AND s.token LIKE 'v1:operations:%'
        AND NOT EXISTS (SELECT 1 FROM pilot_disabled_accounts d WHERE d.user_id=ou.id)""", (digest, now(), now())).fetchone()
    if grant is None:
        raise HTTPException(401, "session_expired")
    allow(db, {"id": grant["operator_id"], "role": grant["operator_role"]}, grant["customer_id"], trade=trade)
    return grant


def operations_router(operator_dependency):
    router = APIRouter(prefix="/api/ops")

    @router.post("/customers/{owner}/mirror", status_code=201)
    def start(owner: int, user: operator_dependency):
        with store(write=True) as db:
            allow(db, user, owner)
            session = db.execute("SELECT expires FROM pilot_sessions WHERE token=? AND user_id=? AND expires>?",
                                 (user["session"], user["id"], now())).fetchone()
            if session is None:
                raise HTTPException(401, "session_expired")
            db.execute("DELETE FROM pilot_mirror_grants WHERE expires<=?", (now(),))
            identifier, token = str(uuid4()), token_urlsafe(32)
            expires = min(session["expires"], now() + TTL)
            grant = {"id": identifier, "operator_id": user["id"], "customer_id": owner}
            db.execute("INSERT INTO pilot_mirror_grants VALUES (?,?,?,?,?,?)",
                       (identifier, session_fingerprint(token), user["id"], user["session"], owner, expires))
            record(db, grant, "open")
            return {"id": identifier, "token": token, "expires": expires}

    @router.delete("/customers/{owner}/mirror/{identifier}")
    def finish(owner: int, identifier: UUID, user: operator_dependency):
        with store(write=True) as db:
            grant = db.execute("""SELECT * FROM pilot_mirror_grants
                WHERE id=? AND customer_id=? AND operator_id=? AND operator_session=?""",
                               (str(identifier), owner, user["id"], user["session"])).fetchone()
            if grant:
                db.execute("DELETE FROM pilot_mirror_grants WHERE id=?", (grant["id"],))
                record(db, grant, "close")
        return {"closed": True}

    return router


async def mirror_identity(request: Request,
                          credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)]):
    if not credentials or credentials.scheme.lower() != "bearer" or len(credentials.credentials) > 128:
        raise HTTPException(401, "session_expired")
    digest = session_fingerprint(credentials.credentials)
    path = request.url.path.split("/api/pilot/", 1)[-1]
    method = request.method
    mutation = method in {"POST", "PUT", "PATCH", "DELETE"}
    trade = mutation and path.split("/", 1)[0] in TRADING
    event = str(uuid4())

    with store() as db:
        grant = get_grant(db, digest, trade=trade)

    def guard(db, write):
        current = get_grant(db, digest, trade=trade)
        if write and mutation and path != "logout":
            record(db, current, method, path, event)

    context = transaction_guard.set(guard)
    try:
        yield {"id": grant["customer_id"], "login": grant["customer_login"], "role": "tester",
               "session": grant["id"]}
    finally:
        transaction_guard.reset(context)


def build_app(extra_router):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    routes = APIRouter()
    for original in (pilot_router, engagement_router, requests_router, extra_router):
        routes.routes.extend(route for route in original.routes if isinstance(route, APIRoute)
                             and route.path != "/api/pilot/logout"
                             and any(dep.call is who for dep in route.dependant.dependencies))
    app.include_router(routes)
    app.dependency_overrides[who] = mirror_identity

    @app.post("/api/pilot/logout")
    def close(user: Annotated[dict, Depends(mirror_identity)]):
        with store(write=True) as db:
            grant = db.execute("SELECT * FROM pilot_mirror_grants WHERE id=?", (user["session"],)).fetchone()
            db.execute("DELETE FROM pilot_mirror_grants WHERE id=?", (user["session"],))
            record(db, grant, "close")
        return {"closed": True}

    return app

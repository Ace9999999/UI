"""Loopback-only operator view spanning the seed APK and the local Paper service."""
import json
from secrets import token_urlsafe
from urllib.error import HTTPError
from urllib.request import Request as UpstreamRequest, urlopen

from fastapi import FastAPI, Header, HTTPException, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .pilot import Capital, Login, apply_capital
from .pilot_review_policy import configured_login
from .pilot_store import identity, now, password_hash, store

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
API = "http://127.0.0.1:47327/api/pilot"
WEB = "http://127.0.0.1:47326"


def upstream(url, auth=None, body=None):
    request = UpstreamRequest(url, data=json.dumps(body).encode() if body is not None else None)
    if body is not None:
        request.add_header("Content-Type", "application/json")
    if auth:
        request.add_header("Authorization", auth)
    try:
        with urlopen(request, timeout=18) as result:
            return result.read(), result.headers.get_content_type()
    except HTTPError as error:
        raise HTTPException(error.code, "upstream_request_failed") from error


def api(path, auth=None, body=None):
    return json.loads(upstream(API + path, auth, body)[0])


@app.get("/pilot-admin")
def page():
    content, mime = upstream(WEB + "/pilot-admin")
    return Response(content, media_type=mime)


@app.get("/_next/{asset:path}")
def static(asset: str):
    if ".." in asset or not asset.startswith("static/"):
        raise HTTPException(404)
    content, mime = upstream(WEB + "/_next/" + asset)
    return Response(content, media_type=mime)


@app.post("/api/pilot/login")
def login(payload: Login):
    return api("/login", body=payload.model_dump())


@app.post("/api/pilot/logout")
def logout(authorization: str = Header()):
    return api("/logout", authorization, {})


@app.get("/api/pilot/admin")
def overview(authorization: str = Header()):
    result = api("/admin", authorization)
    with store() as db:
        for user in db.execute("SELECT id,login,created FROM pilot_users WHERE role='tester' ORDER BY id"):
            wallets = db.execute("SELECT market,initial,cash FROM pilot_wallets WHERE user_id=? AND route='local'", (user["id"],))
            result["users"].append({**dict(user), "id": -user["id"], "login": "APK · " + user["login"],
                                    "paper_configured": False, "wallets": list(map(dict, wallets))})
        for row in db.execute("SELECT * FROM pilot_audit ORDER BY id DESC LIMIT 24"):
            result["audit"].append({**dict(row), "id": -row["id"], "user_id": -row["user_id"]})
    result["audit"] = sorted(result["audit"], key=lambda item: item["created"], reverse=True)[:24]
    return result


@app.post("/api/pilot/admin/users/{target}/probe")
def probe(target: int, authorization: str = Header()):
    if target <= 0:
        raise HTTPException(404)
    return api(f"/admin/users/{target}/probe", authorization, {})


@app.post("/api/pilot/admin/users/{target}/capital")
def capital(target: int, payload: Capital, authorization: str = Header()):
    if target >= 0:
        return api(f"/admin/users/{target}/capital", authorization, payload.model_dump())
    actor = api("/me", authorization)
    if actor.get("role") != "admin":
        raise HTTPException(403)
    upstream_id, login = actor.get("id"), actor.get("login")
    if type(upstream_id) is not int or upstream_id <= 0 or not isinstance(login, str):
        raise HTTPException(502, "invalid_upstream_admin")
    try:
        login = identity(login)
    except HTTPException as error:
        raise HTTPException(502, "invalid_upstream_admin") from error
    if login != configured_login():
        raise HTTPException(403, "primary_admin_required")

    owner = -target
    # Colons put this login outside the sign-in and registration namespace.
    mapped_login = f"seed-admin:{upstream_id}:{login}"
    with store(write=True) as db:
        if not db.execute("SELECT 1 FROM pilot_users WHERE id=? AND role='tester'", (owner,)).fetchone():
            raise HTTPException(404, "invalid_identity")
        mapped = db.execute("SELECT id, role FROM pilot_users WHERE login=?", (mapped_login,)).fetchone()
        if mapped:
            if mapped["role"] != "admin" or mapped["id"] >= 0:
                raise HTTPException(409, "invalid_seed_admin_mapping")
            local_id = mapped["id"]
        else:
            # Old audit rows contain positive upstream IDs, including IDs absent from the seed DB.
            local_id = db.execute("SELECT MIN(0, COALESCE(MIN(id), 0)) - 1 FROM pilot_users").fetchone()[0]
            db.execute("INSERT INTO pilot_users (id,login,password,role,created) VALUES (?,?,?,'admin',?)",
                       (local_id, mapped_login, password_hash(token_urlsafe(32)), now()))
    return apply_capital(owner, payload, {"id": local_id, "role": "admin"}, seed_login=login)

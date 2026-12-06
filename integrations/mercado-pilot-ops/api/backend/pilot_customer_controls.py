"""Operator permissions, customer enrollment and account settings."""

import json
import re
from secrets import randbelow, token_urlsafe
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import pilot_review_policy, pilot_suboperators
from .pilot_store import MARKET_CASH, identity, now, password_hash, store


SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_customer_controls (
        user_id INTEGER PRIMARY KEY REFERENCES pilot_users(id), region TEXT CHECK(region IN ('MX','RO')),
        vip_level INTEGER NOT NULL DEFAULT 0 CHECK(vip_level BETWEEN 0 AND 9),
        loans_enabled INTEGER NOT NULL DEFAULT 0 CHECK(loans_enabled IN (0,1)),
        withdrawals_blocked INTEGER NOT NULL DEFAULT 0 CHECK(withdrawals_blocked IN (0,1)),
        login_blocked INTEGER NOT NULL DEFAULT 0 CHECK(login_blocked IN (0,1)))""",
    """CREATE TABLE IF NOT EXISTS pilot_suboperator_invites (
        operator_id INTEGER PRIMARY KEY REFERENCES pilot_suboperators(user_id),
        code TEXT UNIQUE NOT NULL CHECK(length(code)=6 AND code NOT GLOB '*[^0-9]*'),
        updated INTEGER NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS pilot_customer_control_events (
        id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES pilot_users(id),
        actor INTEGER NOT NULL REFERENCES pilot_users(id), action TEXT NOT NULL,
        details TEXT NOT NULL, created INTEGER NOT NULL)""",
    """CREATE INDEX IF NOT EXISTS pilot_customer_assignment_lookup
        ON pilot_suboperator_customers(customer_id,operator_id)""",
)
OPTIONS = ("vip_level", "loans_enabled", "withdrawals_blocked", "login_blocked")
REGION_PREFIXES = (("+52", "MX"), ("+40", "RO"))


class CustomerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    login: str = Field(min_length=1, max_length=190)
    region: Literal["MX", "RO"] = "MX"
    operator_id: int | None = Field(default=None, strict=True, gt=0, le=2**63-1)


class ControlsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vip_level: int | None = Field(default=None, strict=True, ge=0, le=9)
    loans_enabled: bool | None = Field(default=None, strict=True)
    withdrawals_blocked: bool | None = Field(default=None, strict=True)
    login_blocked: bool | None = Field(default=None, strict=True)


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operator_id: int | None = Field(strict=True, gt=0, le=2**63-1)


def current(db, owner):
    row = db.execute("SELECT * FROM pilot_customer_controls WHERE user_id=?", (owner,)).fetchone()
    return {"vip_level": row["vip_level"] if row else 0,
            **{key: bool(row[key]) if row else False for key in OPTIONS[1:]}}


def blocked(db, owner):
    return bool(db.execute("SELECT 1 FROM pilot_customer_controls WHERE user_id=? AND login_blocked=1",
                           (owner,)).fetchone())


def require_withdrawals(db, owner):
    if db.execute("SELECT 1 FROM pilot_customer_controls WHERE user_id=? AND withdrawals_blocked=1",
                  (owner,)).fetchone():
        raise HTTPException(403, "withdrawal_restricted")


def require_operator(db, user, owner=None):
    """The main account can work across accounts, a suboperator only within its own assignments."""
    if pilot_review_policy.is_primary(db, user):
        return True
    if user["role"] == "suboperator" and pilot_suboperators.enabled(db, user["id"]):
        if owner is not None:
            pilot_suboperators.require_customer(db, user, owner)
        return False
    raise HTTPException(403, "customer_management_forbidden")


def require_customer(db, owner):
    if not db.execute("SELECT 1 FROM pilot_users WHERE id=? AND role='tester'", (owner,)).fetchone():
        raise HTTPException(404, "invalid_identity")


def ensure_operator(db, operator):
    if not db.execute("""SELECT 1 FROM pilot_suboperators s JOIN pilot_users u ON u.id=s.user_id
        WHERE s.user_id=? AND s.enabled=1 AND u.role='suboperator'
        AND NOT EXISTS (SELECT 1 FROM pilot_disabled_accounts d WHERE d.user_id=u.id)""", (operator,)).fetchone():
        raise HTTPException(404, "suboperator_not_found")


def invite_code(db, operator, *, rotate=False):
    existing = db.execute("SELECT code FROM pilot_suboperator_invites WHERE operator_id=?", (operator,)).fetchone()
    if existing and not rotate:
        return existing["code"]
    for _ in range(64):
        code = f"{randbelow(1_000_000):06d}"
        if db.execute("SELECT 1 FROM pilot_suboperator_invites WHERE code=?", (code,)).fetchone():
            continue
        db.execute("""INSERT INTO pilot_suboperator_invites VALUES (?,?,?)
            ON CONFLICT(operator_id) DO UPDATE SET code=excluded.code,updated=excluded.updated""",
                   (operator, code, now()))
        return code
    raise HTTPException(503, "invite_generation_unavailable")


def invited_by(db, code):
    if not re.fullmatch(r"[0-9]{6}", code.strip()):
        raise HTTPException(403, "invalid_invite")
    row = db.execute("""SELECT i.operator_id FROM pilot_suboperator_invites i
        JOIN pilot_suboperators s ON s.user_id=i.operator_id AND s.enabled=1
        JOIN pilot_users u ON u.id=s.user_id AND u.role='suboperator'
        WHERE i.code=? AND NOT EXISTS (SELECT 1 FROM pilot_disabled_accounts d WHERE d.user_id=u.id)""",
                     (code.strip(),)).fetchone()
    if row is None:
        raise HTTPException(403, "invalid_invite")
    return row["operator_id"]


def log(db, owner, actor, action, details):
    db.execute("""INSERT INTO pilot_customer_control_events(customer_id,actor,action,details,created)
        VALUES (?,?,?,?,?)""", (owner, actor, action, json.dumps(details, sort_keys=True), now()))


def create_customer(db, login, digest, *, operator=None, region=None, actor=None):
    if db.execute("SELECT 1 FROM pilot_users WHERE login=?", (login,)).fetchone():
        raise HTTPException(409, "login_exists")
    customer = db.execute("INSERT INTO pilot_users(login,password,created) VALUES (?,?,?)",
                          (login, digest, now())).lastrowid
    db.executemany("INSERT INTO pilot_wallets VALUES (?,'local',?,?,?,NULL)",
                   [(customer, market, amount, amount) for market, amount in MARKET_CASH.items()])
    region = next((name for prefix, name in REGION_PREFIXES if login.startswith(prefix)), region)
    if region:
        db.execute("INSERT INTO pilot_customer_controls(user_id,region) VALUES (?,?)", (customer, region))
    if operator is not None:
        db.execute("INSERT INTO pilot_suboperator_customers VALUES (?,?)", (operator, customer))
    if actor is not None:
        log(db, customer, actor, "create", {"operator_id": operator, "region": region})
    elif operator is not None:
        log(db, customer, customer, "register", {"operator_id": operator, "region": region})
    return customer


def settings(db, owner):
    require_customer(db, owner)
    assigned = [dict(row) for row in db.execute("""SELECT u.id,u.login,s.enabled
        FROM pilot_suboperator_customers a JOIN pilot_suboperators s ON s.user_id=a.operator_id
        JOIN pilot_users u ON u.id=s.user_id WHERE a.customer_id=? ORDER BY u.id""", (owner,))]
    return current(db, owner) | {"assigned": assigned}


def operations_router(operator_dependency):
    router = APIRouter(prefix="/api/ops")

    @router.post("/customers", status_code=201)
    def create(payload: CustomerCreate, user: operator_dependency):
        login = identity(payload.login)
        initial_password = token_urlsafe(24)
        digest = password_hash(initial_password)
        with store(write=True) as db:
            primary = require_operator(db, user)
            chosen = payload.operator_id
            if not primary:
                if chosen is not None and chosen != user["id"]:
                    raise HTTPException(403, "customer_management_forbidden")
                chosen = user["id"]
            if chosen is not None:
                ensure_operator(db, chosen)
            identifier = create_customer(db, login, digest, operator=chosen, region=payload.region, actor=user["id"])
            return {"id": identifier, "login": login, "operator_id": chosen, "initial_password": initial_password}

    @router.get("/customers/{owner}/account-settings")
    def get_settings(owner: int, user: operator_dependency):
        with store() as db:
            primary = require_operator(db, user, owner)
            return settings(db, owner) | {"primary": primary}

    @router.get("/customers/{owner}/account-events")
    def account_events(owner: int, user: operator_dependency):
        with store() as db:
            pilot_review_policy.require_primary(db, user)
            require_customer(db, owner)
            rows = db.execute("""SELECT e.action,e.created,u.login AS actor,NULL AS route
                FROM pilot_customer_control_events e JOIN pilot_users u ON u.id=e.actor WHERE e.customer_id=?
                UNION ALL
                SELECT e.action,e.created,u.login,e.route
                FROM pilot_mirror_events e JOIN pilot_users u ON u.id=e.operator_id WHERE e.customer_id=?
                ORDER BY 2 DESC LIMIT 20""", (owner, owner)).fetchall()
            return {"items": [dict(row) for row in rows]}

    @router.patch("/customers/{owner}/account-settings")
    def set_settings(owner: int, payload: ControlsPatch, user: operator_dependency):
        changes = payload.model_dump(exclude_none=True)
        if not changes:
            raise HTTPException(422, "empty_customer_settings")
        with store(write=True) as db:
            primary = require_operator(db, user, owner)
            if not primary and any(key != "vip_level" for key in changes):
                raise HTTPException(403, "primary_admin_required")
            require_customer(db, owner)
            before = current(db, owner)
            saved = before | changes
            db.execute("""INSERT INTO pilot_customer_controls(user_id,vip_level,loans_enabled,withdrawals_blocked,login_blocked)
                VALUES (?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET vip_level=excluded.vip_level,
                loans_enabled=excluded.loans_enabled,withdrawals_blocked=excluded.withdrawals_blocked,
                login_blocked=excluded.login_blocked""", (owner, *(saved[key] for key in OPTIONS)))
            if changes.get("login_blocked"):
                db.execute("DELETE FROM pilot_sessions WHERE user_id=? AND token LIKE 'v1:customer:%'", (owner,))
                db.execute("DELETE FROM pilot_mirror_grants WHERE customer_id=?", (owner,))
            if saved != before:
                log(db, owner, user["id"], "settings", changes)
            return settings(db, owner) | {"primary": primary}

    @router.post("/customers/{owner}/transfer")
    def transfer(owner: int, payload: Assignment, user: operator_dependency):
        with store(write=True) as db:
            pilot_review_policy.require_primary(db, user)
            previous = [item["id"] for item in settings(db, owner)["assigned"]]
            chosen = payload.operator_id
            if chosen is not None:
                ensure_operator(db, chosen)
            if previous != ([] if chosen is None else [chosen]):
                db.execute("DELETE FROM pilot_suboperator_customers WHERE customer_id=?", (owner,))
                if chosen is not None:
                    db.execute("INSERT INTO pilot_suboperator_customers VALUES (?,?)", (chosen, owner))
                db.execute("DELETE FROM pilot_mirror_grants WHERE customer_id=?", (owner,))
                log(db, owner, user["id"], "transfer", {"from": previous, "to": chosen})
            return settings(db, owner) | {"primary": True}

    @router.get("/referral-invites")
    def invites(user: operator_dependency):
        with store() as db:
            primary = require_operator(db, user)
            return [dict(row) for row in db.execute("""SELECT u.id,u.login,i.code,
                CASE WHEN s.enabled=1 THEN 'active' ELSE 'disabled' END AS status,
                (SELECT COUNT(*) FROM pilot_suboperator_customers a WHERE a.operator_id=u.id) AS customers
                FROM pilot_suboperator_invites i
                JOIN pilot_suboperators s ON s.user_id=i.operator_id JOIN pilot_users u ON u.id=s.user_id
                WHERE (? OR u.id=?) AND u.role='suboperator' ORDER BY u.login""", (primary, user["id"]))]

    return router

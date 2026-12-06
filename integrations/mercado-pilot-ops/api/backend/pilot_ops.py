"""Private operations API for the seed database."""

import argparse
import getpass
import os
from contextlib import asynccontextmanager
from secrets import token_hex
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, Field, StringConstraints, model_validator

from . import (pilot_activity, pilot_cash_overview, pilot_console, pilot_customer_controls, pilot_delegated_trades, pilot_fx,
               pilot_loans, pilot_mirror, pilot_review_policy, pilot_suboperators, pilot_totp)
from .market import MARKETS
from .pilot import Capital, Currency, FullOperator, Login, apply_capital, authenticate, operations_user, revoke_session, throttle
from .pilot_engagement import ops_router as engagement_router
from .pilot_http import harden
from .pilot_requests import ops_router as requests_router
from .pilot_store import identity, initialize, now, password_hash, session_fingerprint, store
from .pilot_trades import funding_available, local_order_snapshot, public_order

ROLES = ("admin", "operator")
PREFIX = "/api/ops"
ProductControl = Literal["stock", "quant", "fund", "block", "ipo", "applications"]
PRODUCT_ACTIONS = {
    "stock": {"save", "publish", "pause", "withdraw"},
    "quant": {"open", "pause", "close"},
    "fund": {"save", "publish", "pause", "withdraw"},
    "block": {"save", "publish", "pause", "withdraw"},
    "ipo": {"save", "publish", "pause", "withdraw"},
    "applications": {"approve", "reject"},
}


def check_database_configuration():
    if not os.environ.get("TRADING_PILOT_DB_PATH"):
        raise RuntimeError("Set TRADING_PILOT_DB_PATH to the seed database explicitly")


@asynccontextmanager
async def lifespan(_app):
    check_database_configuration()
    initialize()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(engagement_router)
app.include_router(requests_router)
harden(app)


@app.middleware("http")
async def private_response(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


Operator = Annotated[dict, Depends(operations_user)]
app.include_router(pilot_customer_controls.operations_router(Operator))
app.include_router(pilot_mirror.operations_router(Operator))
app.mount(pilot_mirror.MOUNT, pilot_mirror.build_app(pilot_loans.customer_router))


class OperationsLogin(Login):
    totp_code: pilot_totp.TotpCode | None = None


def administrator(user: Operator):
    if user["role"] != "admin":
        raise HTTPException(403, "admin_required")
    return user


Administrator = Annotated[dict, Depends(administrator)]
CustomerIDs = Annotated[list[Annotated[int, Field(strict=True, gt=0, le=2**63-1)]], Field(max_length=500)]
SuboperatorPermissions = Annotated[list[Literal["orders", "funding", "trade"]], Field(max_length=3)]


CUSTOMER_SCOPE = """ AND (:scope IS NULL OR EXISTS (
    SELECT 1 FROM pilot_suboperator_customers a JOIN pilot_suboperators s ON s.user_id=a.operator_id
    WHERE a.operator_id=:scope AND a.customer_id=u.id AND s.enabled=1))"""


class NewSuboperator(BaseModel):
    login: str = Field(min_length=1, max_length=190)
    customer_ids: CustomerIDs
    permissions: SuboperatorPermissions | None = None


class EditSuboperator(BaseModel):
    enabled: bool | None = Field(default=None, strict=True)
    customer_ids: CustomerIDs | None = None
    permissions: SuboperatorPermissions | None = None

    @model_validator(mode="after")
    def changes_present(self):
        if self.enabled is None and self.customer_ids is None and self.permissions is None:
            raise ValueError("No changes submitted")
        return self


class Invite(BaseModel):
    region: Literal["MX", "RO"]
    valid_days: int = Field(default=7, strict=True, ge=1, le=30)


class CapitalChange(Capital):
    id: UUID
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class Closure(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


def wallet_rows(db, owner):
    available = funding_available(db, owner)
    return [dict(row) | {"currency": MARKETS[row["market"]]["currency"],
            "available": available[MARKETS[row["market"]]["currency"]]}
            for row in db.execute("""SELECT market, initial, cash FROM pilot_wallets
                WHERE user_id=? AND route='local' ORDER BY market""", (owner,))]


def customer(db, owner, user=None):
    if user is not None:
        pilot_suboperators.require_customer(db, user, owner)
    row = db.execute("SELECT id, login, created FROM pilot_users WHERE id=? AND role='tester'", (owner,)).fetchone()
    if not row:
        raise HTTPException(404, "invalid_identity")
    return dict(row)


@app.post(PREFIX + "/login")
def sign_in(payload: OperationsLogin, request: Request):
    return authenticate(payload, request, "operations")


@app.post(PREFIX + "/logout")
def sign_out(user: Operator):
    return revoke_session(user)


@app.get(PREFIX + "/totp")
def totp_status(user: Operator):
    return pilot_totp.status(user)


@app.post(PREFIX + "/totp")
def totp_setup(payload: pilot_totp.StartSetup, user: Operator, request: Request):
    throttle("totp:manage", request, user["login"])
    return pilot_totp.start_setup(user, payload.password)


@app.post(PREFIX + "/totp/confirm")
def totp_confirm(payload: pilot_totp.ConfirmSetup, user: Operator, request: Request):
    throttle("totp:manage", request, user["login"])
    return pilot_totp.confirm_setup(user, payload.totp_code)


@app.post(PREFIX + "/totp/disable")
def totp_disable(payload: pilot_totp.DisableSetup, user: Operator, request: Request):
    throttle("totp:manage", request, user["login"])
    return pilot_totp.disable(user, payload.password, payload.totp_code)


@app.get(PREFIX + "/subaccounts")
def subaccounts(user: Administrator):
    with store() as db:
        pilot_review_policy.require_primary(db, user)
        codes = dict(db.execute("SELECT operator_id,code FROM pilot_suboperator_invites"))
        return [account | {"invite_code": codes.get(account["id"])} for account in pilot_suboperators.list_accounts(db)]


@app.post(PREFIX + "/subaccounts", status_code=201)
def make_subaccount(payload: NewSuboperator, user: Administrator):
    with store(write=True) as db:
        pilot_review_policy.require_primary(db, user)
        account = pilot_suboperators.create(db, payload.login, payload.customer_ids, user["id"], now(),
                                           permissions=payload.permissions)
        return account | {"invite_code": pilot_customer_controls.invite_code(db, account["id"]),
                          "totp": pilot_totp.provision_operator(db, account["id"], account["login"])}


@app.patch(PREFIX + "/subaccounts/{identifier}")
def update_subaccount(identifier: int, payload: EditSuboperator, user: Administrator):
    with store(write=True) as db:
        pilot_review_policy.require_primary(db, user)
        account = pilot_suboperators.update(db, identifier, payload.enabled, payload.customer_ids, user["id"], now(),
                                            permissions=payload.permissions)
        return account | {"invite_code": pilot_customer_controls.invite_code(db, identifier)}


@app.post(PREFIX + "/subaccounts/{identifier}/reset-password")
def reset_subaccount_password(identifier: int, user: Administrator):
    with store(write=True) as db:
        pilot_review_policy.require_primary(db, user)
        return pilot_suboperators.reset_password(db, identifier, user["id"], now())


@app.post(PREFIX + "/subaccounts/{identifier}/reset-totp")
def reset_subaccount_totp(identifier: int, user: Administrator):
    with store(write=True) as db:
        pilot_review_policy.require_primary(db, user)
        account = pilot_suboperators.lookup(db, identifier)
        result = pilot_totp.provision_operator(db, identifier, account["login"])
        pilot_suboperators.log(db, identifier, user["id"], "reset_totp", now())
        return {"totp": result}


@app.get(PREFIX + "/customers")
def customers(user: Operator):
    with store() as db:
        return [dict(row) for row in db.execute("""SELECT u.id, u.login, u.created, d.created AS disabled,
            d.reason AS disabled_reason, a.login AS disabled_by FROM pilot_users u
            LEFT JOIN pilot_disabled_accounts d ON d.user_id=u.id LEFT JOIN pilot_users a ON a.id=d.actor
            WHERE u.role='tester'""" + CUSTOMER_SCOPE + " ORDER BY u.created DESC,u.id DESC",
            {"scope": pilot_suboperators.scope_id(user)})]


@app.get(PREFIX + "/dashboard")
def dashboard(user: Operator, since: Annotated[int, Query(ge=0)] = 0):
    """Read-only totals for the console home and customer table; `since` is the viewer's local midnight."""
    params = {"scope": pilot_suboperators.scope_id(user), "since": since}
    with store() as db:
        primary = pilot_review_policy.is_primary(db, user)
        permissions = pilot_suboperators.permissions_for(db, user["id"]) if params["scope"] is not None else None
        params["order_access"] = permissions is None or "orders" in permissions
        people = [dict(row) for row in db.execute("""SELECT u.id, u.login, u.created, d.created AS disabled,
            COALESCE(c.region,i.region) AS region, COALESCE(c.vip_level,0) AS vip_level,
            COALESCE(c.login_blocked,0) AS login_blocked,
            (SELECT COUNT(*) FROM pilot_positions p WHERE p.user_id=u.id AND p.route='local') AS positions,
            CASE WHEN :order_access THEN (SELECT COUNT(*) FROM pilot_orders o WHERE o.user_id=u.id AND o.route='local') END AS orders,
            CASE WHEN :order_access THEN (SELECT MAX(created) FROM pilot_orders o WHERE o.user_id=u.id AND o.route='local') END AS last_order
            FROM pilot_users u LEFT JOIN pilot_disabled_accounts d ON d.user_id=u.id
            LEFT JOIN pilot_invites i ON i.redeemed_by=u.id
            LEFT JOIN pilot_customer_controls c ON c.user_id=u.id
            WHERE u.role='tester'""" + CUSTOMER_SCOPE + " ORDER BY u.created DESC,u.id DESC", params)]
        for person in people:
            person["wallets"] = wallet_rows(db, person["id"])
        source = "FROM pilot_orders o JOIN pilot_users u ON u.id=o.user_id WHERE :order_access AND o.route='local' AND u.role='tester'" + CUSTOMER_SCOPE
        total, today, pending = db.execute(f"""SELECT COUNT(*), COALESCE(SUM(o.created>=:since),0),
            COALESCE(SUM(o.archived=0 AND o.status IN ('pending','partial')),0) {source}""", params).fetchone()
        # What was paid once anything filled; otherwise what the order was priced at when placed.
        recent = [dict(row) for row in db.execute(f"""SELECT o.id, o.user_id, u.login, o.market, o.symbol, o.side,
            o.quantity, o.filled_qty, o.status, o.created,
            CASE WHEN o.filled_qty>0 THEN o.filled_cost ELSE o.quantity*o.reserved_price END AS amount
            {source} ORDER BY o.created DESC, o.id DESC LIMIT 8""", params)]
    summary = {"customers": people, "primary_admin": primary,
               "orders": {"recent": recent, "today": today, "pending": pending, "total": total}}
    if permissions is not None:
        summary["permissions"] = permissions
    return summary


@app.get(PREFIX + "/dashboard/cash")
def cash_dashboard(user: Operator, currency: Currency = "USD", days: Annotated[int, Query(ge=1, le=30)] = 7,
                   offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
                   operator_id: Annotated[int | None, Query(gt=0)] = None,
                   tz: Annotated[str, Query(min_length=1, max_length=64)] = "UTC",
                   category: Literal["all","funding","loan","trading","capital"] = "all"):
    return pilot_cash_overview.overview(user, currency=currency, days=days, offset=offset,
                                        operator_id=operator_id, timezone=tz, category=category)


@app.get(PREFIX + "/customers/{owner}")
def account(owner: int, _user: Operator):
    with store() as db:
        profile = customer(db, owner, _user)
        wallets = wallet_rows(db, owner)
        positions = [dict(row) for row in db.execute("""SELECT market, symbol, quantity, cost FROM pilot_positions
            WHERE user_id=? AND route='local' ORDER BY market, symbol""", (owner,))]
    return profile | {"wallets": wallets, "positions": positions}


@app.get(PREFIX + "/customers/{owner}/orders")
def orders(owner: int, _user: Operator, offset: Annotated[int, Query(ge=0)] = 0):
    with store() as db:
        customer(db, owner, _user)
        pilot_suboperators.require_permission(db, _user, owner, "orders")
        rows = db.execute("""SELECT o.*, EXISTS(SELECT 1 FROM pilot_delegated_orders d WHERE d.order_id=o.id) AS delegated
            FROM pilot_orders o WHERE o.user_id=? AND o.route='local'
            ORDER BY o.created DESC, o.id DESC LIMIT 11 OFFSET ?""", (owner, offset)).fetchall()
        return {"items": [public_order(row) | {"archived": bool(row["archived"])} |
                          ({"delegated": True} if row["delegated"] else {}) for row in rows[:10]], "offset": offset,
                "next_offset": offset + 10 if len(rows) > 10 else None}


@app.post(PREFIX + "/customers/{owner}/delegated-orders")
def delegated_order(owner: int, payload: pilot_delegated_trades.DelegatedOrder, user: Operator):
    return pilot_delegated_trades.place(owner, payload, user)


@app.post(PREFIX + "/customers/{owner}/delegated-orders/{identifier}/cancel")
def cancel_delegated_order(owner: int, identifier: UUID, payload: pilot_delegated_trades.DelegatedCancellation,
                           user: Operator):
    return pilot_delegated_trades.cancel(owner, identifier, payload, user)


@app.get(PREFIX + "/customers/{owner}/orders/{identifier}")
def receipt(owner: int, identifier: UUID, _user: Operator):
    with store() as db:
        customer(db, owner, _user)
        pilot_suboperators.require_permission(db, _user, owner, "orders")
        order = db.execute("""SELECT o.*,EXISTS(SELECT 1 FROM pilot_delegated_orders d WHERE d.order_id=o.id) AS delegated
            FROM pilot_orders o WHERE o.user_id=? AND o.id=? AND o.route='local'""",
                           (owner, str(identifier))).fetchone()
        if not order:
            raise HTTPException(404, "order_not_found")
        sees_funding = _user["role"] != "suboperator" or "funding" in pilot_suboperators.permissions_for(db, _user["id"])
        return {"order": public_order(order) | ({"delegated": True} if order["delegated"] else {}),
                "snapshot": local_order_snapshot(db, order),
                "funding": pilot_fx.order_funding(db, order) if sees_funding else None}


@app.get(PREFIX + "/customers/{owner}/funding")
def funding(owner: int, user: Operator, cursor: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
            order_id: UUID | None = None):
    def authorize(db):
        customer(db, owner, user)
        pilot_suboperators.require_permission(db, user, owner, "funding")
        if order_id is not None:
            pilot_suboperators.require_permission(db, user, owner, "orders")

    # Tie cursors to the operator session and customer, so switching customer invalidates a cursor.
    return pilot_activity.transactions(owner, f'{user["session"]}:{owner}', None, cursor, 10,
                                       str(order_id) if order_id is not None else None,
                                       authorize=authorize)


@app.get(PREFIX + "/invites")
def invites(_user: FullOperator):
    stamp = now()
    with store() as db:
        rows = db.execute("""SELECT m.id, i.region, m.created, m.expires, m.disabled,
            i.redeemed_by, creator.login AS created_by, disabler.login AS disabled_by
            FROM pilot_managed_invites m JOIN pilot_invites i USING(fingerprint)
            JOIN pilot_users creator ON creator.id=m.created_by
            LEFT JOIN pilot_users disabler ON disabler.id=m.disabled_by ORDER BY m.created DESC, m.id""").fetchall()
    return [dict(row) | {"status": ("redeemed" if row["redeemed_by"] else "disabled" if row["disabled"] is not None
                                   else "expired" if row["expires"] <= stamp else "active")} for row in rows]


@app.post(PREFIX + "/invites", status_code=201)
def create_invite(payload: Invite, user: Administrator):
    identifier, code = str(uuid4()), token_hex(12).upper()
    fingerprint = session_fingerprint(code)
    stamp = now()
    expires = stamp + payload.valid_days * 86400
    with store(write=True) as db:
        db.execute("INSERT INTO pilot_invites(fingerprint,region) VALUES (?,?)", (fingerprint, payload.region))
        db.execute("INSERT INTO pilot_managed_invites(id,fingerprint,created_by,created,expires) VALUES (?,?,?,?,?)",
                   (identifier, fingerprint, user["id"], stamp, expires))
    return {"id": identifier, "code": code, "expires": expires}


@app.post(PREFIX + "/invites/{identifier}/disable")
def disable_invite(identifier: UUID, user: Administrator):
    with store(write=True) as db:
        row = db.execute("""SELECT m.disabled, i.redeemed_by FROM pilot_managed_invites m
            JOIN pilot_invites i USING(fingerprint) WHERE m.id=?""", (str(identifier),)).fetchone()
        if not row:
            raise HTTPException(404, "invalid_invite")
        if row["redeemed_by"] is not None:
            raise HTTPException(409, "invite_redeemed")
        if row["disabled"] is None:
            db.execute("UPDATE pilot_managed_invites SET disabled=?, disabled_by=? WHERE id=?",
                       (now(), user["id"], str(identifier)))
    return {"ok": True}


@app.post(PREFIX + "/customers/{owner}/capital")
def capital(owner: int, payload: CapitalChange, user: Administrator):
    return apply_capital(owner, payload, user, operation_id=str(payload.id), reason=payload.reason)


@app.post(PREFIX + "/customers/{owner}/disable")
def disable_customer(owner: int, payload: Closure, user: Administrator):
    with store(write=True) as db:
        customer(db, owner)
        close_account(db, owner, token_hex(32))
        pilot_console.disable(db, owner, user["id"], payload.reason)
    return {"ok": True}


@app.get(PREFIX + "/customers/{owner}/products")
def products(owner: int, _user: Operator):
    with store() as db:
        customer(db, owner, _user)
        return pilot_console.product_records(db, owner)


def product_control_module(kind: ProductControl):
    from . import pilot_offer_controls, pilot_stock_controls, pilot_wallet_controls

    return {"stock": pilot_stock_controls, "quant": pilot_wallet_controls}.get(kind, pilot_offer_controls)


@app.get(PREFIX + "/product-controls/{kind}")
def product_controls(kind: ProductControl, _user: Administrator,
                     owner: Annotated[int | None, Query(gt=0)] = None,
                     offset: Annotated[int, Query(ge=0)] = 0):
    module = product_control_module(kind)
    with store() as db:
        if owner is not None:
            customer(db, owner)
        return {"items": module.operations_list(db, kind, owner=owner, offset=offset)}


@app.post(PREFIX + "/product-controls/{kind}")
def change_product_control(kind: ProductControl, payload: dict[str, Any], user: Administrator):
    module = product_control_module(kind)
    data = dict(payload)
    action = data.pop("action", None)
    if not isinstance(action, str) or action not in PRODUCT_ACTIONS[kind]:
        raise HTTPException(422, "invalid_product_action")
    with store(write=True) as db:
        if kind == "applications":
            pilot_review_policy.require_primary(db, user)
        return {"item": module.operations_apply(db, kind, action, data, user["id"], now())}


@app.get(PREFIX + "/content")
def articles(_user: FullOperator):
    with store() as db:
        return pilot_console.every_article(db)


@app.post(PREFIX + "/content", status_code=201)
def create_article(payload: pilot_console.Article, user: Administrator):
    with store(write=True) as db:
        return {"id": pilot_console.create_article(db, payload, user["id"])}


@app.put(PREFIX + "/content/{identifier}")
def edit_article(identifier: UUID, payload: pilot_console.Article, user: Administrator):
    with store(write=True) as db:
        pilot_console.edit_article(db, str(identifier), payload, user["id"])
    return {"ok": True}


@app.post(PREFIX + "/content/{identifier}/{action}")
def move_article(identifier: UUID, action: Literal["publish", "withdraw"], user: Administrator):
    with store(write=True) as db:
        pilot_console.set_status(db, str(identifier), "published" if action == "publish" else "draft", user["id"])
    return {"ok": True}


@app.get(PREFIX + "/audit")
def audit(_user: FullOperator, owner: int | None = None, offset: Annotated[int, Query(ge=0)] = 0):
    with store() as db:
        rows = db.execute("""SELECT a.id, a.user_id, a.action, a.market, a.amount, a.created, u.login AS actor,
            d.operation_id, COALESCE(o.reason,t.reason,c.reason) AS reason,COALESCE(t.order_id,c.order_id) AS order_id,
            d.before_initial, d.after_initial, d.before_cash, d.after_cash,
            d.before_available, d.after_available
            FROM pilot_audit a LEFT JOIN pilot_users u ON u.id=a.actor
            LEFT JOIN pilot_capital_audit_details d ON d.audit_id=a.id
            LEFT JOIN pilot_capital_operations o ON o.id=d.operation_id
            LEFT JOIN pilot_delegated_orders t ON t.audit_id=a.id
            LEFT JOIN pilot_delegated_cancellations c ON c.audit_id=a.id
            WHERE (? IS NULL OR a.user_id=?) ORDER BY a.id DESC LIMIT 11 OFFSET ?""",
                          (owner, owner, offset)).fetchall()
    return {"items": [dict(row) for row in rows[:10]], "offset": offset,
            "next_offset": offset + 10 if len(rows) > 10 else None}


@app.get(PREFIX + "/markets")
def markets(_user: Operator):
    with store() as db:
        observed = {row["market"]: dict(row) for row in db.execute("SELECT * FROM pilot_market_health")}
    stamp = now()
    for market, row in observed.items():
        if stamp - row["checked_at"] > 180:
            observed[market] = row | {"status": "unavailable", "failure": "origin_stale"}
    return [observed.get(market, {"market": market, "source": "unknown", "status": "unavailable",
                                 "failure": "no_origin_report"}) for market in MARKETS]


def new_password():
    password = getpass.getpass("Password (12–128 characters): ")
    if not 12 <= len(password) <= 128 or password != getpass.getpass("Repeat password: "):
        raise SystemExit("Passwords must match and have 12–128 characters")
    return password


def close_account(db, owner, password):
    db.execute("UPDATE pilot_users SET password=? WHERE id=?", (password_hash(password), owner))
    db.execute("DELETE FROM pilot_sessions WHERE user_id=?", (owner,))


def replace_password(name, password):
    """Set a new password and end every session of the account."""
    initialize()
    with store(write=True) as db:
        user = db.execute("SELECT id FROM pilot_users WHERE login=?", (name,)).fetchone()
        if not user:
            raise SystemExit("No account has this login")
        close_account(db, user["id"], password)
        db.execute("DELETE FROM pilot_disabled_accounts WHERE user_id=?", (user["id"],))


def create_operator():
    parser = argparse.ArgumentParser(description="Create or manage a named Mercado Pilot account")
    parser.add_argument("role", choices=(*ROLES, "reset-password", "disable"))
    parser.add_argument("login")
    args = parser.parse_args()
    check_database_configuration()
    name = identity(args.login)
    if args.role == "disable":
        # Nobody knows this password; reset-password enables the account again.
        replace_password(name, token_hex(32))
        with store(write=True) as db:
            owner = db.execute("SELECT id FROM pilot_users WHERE login=?", (name,)).fetchone()
            return pilot_console.disable(db, owner["id"], None, "command line")
    password = new_password()
    if args.role == "reset-password":
        return replace_password(name, password)
    initialize()
    with store(write=True) as db:
        if db.execute("SELECT 1 FROM pilot_users WHERE login=?", (name,)).fetchone():
            raise SystemExit("This login already exists")
        db.execute("INSERT INTO pilot_users (login,password,role,created) VALUES (?,?,?,?)",
                   (name, password_hash(password), args.role, now()))


if __name__ == "__main__":
    create_operator()

"""Place local stock orders using an operator's authorized customer scope."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints

from . import pilot_stock_controls, pilot_suboperators
from .pilot import Order, create_stock_order, existing_order
from .pilot_store import now, store
from .pilot_trades import cancel_local_order, find_quote, order_row, public_order


SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_delegated_orders (
        order_id TEXT PRIMARY KEY REFERENCES pilot_orders(id),
        audit_id INTEGER NOT NULL UNIQUE REFERENCES pilot_audit(id),
        reason TEXT NOT NULL CHECK(length(reason) BETWEEN 1 AND 200)
    )""",
)

CANCELLATION_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_delegated_cancellations (
        order_id TEXT PRIMARY KEY REFERENCES pilot_delegated_orders(order_id),
        audit_id INTEGER NOT NULL UNIQUE REFERENCES pilot_audit(id),
        reason TEXT NOT NULL CHECK(length(reason) BETWEEN 1 AND 200)
    )""",
)

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00]+$")]


class DelegatedOrder(Order):
    model_config = ConfigDict(extra="forbid")

    route: Literal["local"]
    funding_quote_id: None = None
    reason: Reason


class DelegatedCancellation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Reason


def require_authorized(db, owner, user, timestamp):
    actor = db.execute("""SELECT u.role FROM pilot_users u JOIN pilot_sessions s ON s.user_id=u.id
        WHERE u.id=? AND s.token=? AND s.expires>? AND NOT EXISTS (
            SELECT 1 FROM pilot_disabled_accounts d WHERE d.user_id=u.id
        )""", (user["id"], user["session"], timestamp)).fetchone()
    if actor is None or actor["role"] != user["role"]:
        raise HTTPException(401, "session_expired")
    if actor["role"] not in ("admin", "suboperator"):
        raise HTTPException(403, "delegated_trade_required")
    if not 0 < owner <= 2**63 - 1:
        raise HTTPException(404, "invalid_identity")
    pilot_suboperators.require_permission(db, user, owner, "trade")
    customer = db.execute("""SELECT d.user_id AS disabled FROM pilot_users u
        LEFT JOIN pilot_disabled_accounts d ON d.user_id=u.id WHERE u.id=? AND u.role='tester'""", (owner,)).fetchone()
    if customer is None:
        raise HTTPException(404, "invalid_identity")
    if customer["disabled"] is not None:
        raise HTTPException(409, "customer_disabled")


def existing_delegated_order(db, owner, payload, actor):
    order = existing_order(db, owner, payload)
    if order is None:
        return None
    record = db.execute("""SELECT a.actor,d.reason FROM pilot_delegated_orders d
        JOIN pilot_audit a ON a.id=d.audit_id WHERE d.order_id=?""", (order["id"],)).fetchone()
    if record is None or record["actor"] != actor or record["reason"] != payload.reason:
        raise HTTPException(409, "order_conflict")
    return order


def place(owner: int, payload: DelegatedOrder, user: dict):
    actor = user["id"]
    with store() as db:
        require_authorized(db, owner, user, now())
        order = existing_delegated_order(db, owner, payload, actor)
        if order is not None:
            return public_order(order) | {"delegated": True}
        pilot_stock_controls.require_new_order(db, owner, payload)
    asset = find_quote(payload.market, payload.symbol)

    with store(write=True) as db:
        timestamp = now()
        require_authorized(db, owner, user, timestamp)
        order = existing_delegated_order(db, owner, payload, actor)
        if order is None:
            order = create_stock_order(db, owner, payload, asset, timestamp)
            audit = db.execute("""INSERT INTO pilot_audit(actor,user_id,action,market,amount,created)
                VALUES (?,?,'delegated_order',?,0,?)""", (actor, owner, payload.market, timestamp)).lastrowid
            db.execute("INSERT INTO pilot_delegated_orders(order_id,audit_id,reason) VALUES (?,?,?)",
                       (order["id"], audit, payload.reason))
        return public_order(order) | {"delegated": True}


def cancel(owner: int, identifier: UUID, payload: DelegatedCancellation, user: dict):
    with store(write=True) as db:
        timestamp = now()
        require_authorized(db, owner, user, timestamp)
        order = order_row(db, owner, str(identifier))
        if order["route"] != "local" or not db.execute(
            "SELECT 1 FROM pilot_delegated_orders WHERE order_id=?", (order["id"],),
        ).fetchone():
            raise HTTPException(404, "invalid_order")
        cancelled = cancel_local_order(db, order, timestamp, actor=user["id"])
        if order["status"] != cancelled["status"]:
            audit = db.execute("""INSERT INTO pilot_audit(actor,user_id,action,market,amount,created)
                VALUES (?,?,'delegated_cancel',?,0,?)""",
                               (user["id"], owner, order["market"], timestamp)).lastrowid
            db.execute("INSERT INTO pilot_delegated_cancellations(order_id,audit_id,reason) VALUES (?,?,?)",
                       (order["id"], audit, payload.reason))
        return public_order(cancelled) | {"delegated": True}

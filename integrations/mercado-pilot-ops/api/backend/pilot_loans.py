"""Interest-free internal credit with primary approval and an auditable balance."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from . import pilot_customer_controls as controls
from .market import MARKET_FOR
from .pilot import Currency, User
from .pilot_store import now, store
from .pilot_trades import funding_available


SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_loans (
        id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES pilot_users(id),
        currency TEXT NOT NULL CHECK(currency IN ('MXN','RON','USD')),
        principal INTEGER NOT NULL CHECK(principal>0), remaining INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected','cancelled')),
        reason TEXT, created INTEGER NOT NULL, updated INTEGER NOT NULL,
        CHECK(remaining>=0 AND remaining<=principal AND (status='approved' OR remaining=0)))""",
    """CREATE UNIQUE INDEX IF NOT EXISTS pilot_loan_open
        ON pilot_loans(user_id) WHERE status='pending' OR remaining>0""",
    """CREATE INDEX IF NOT EXISTS pilot_loan_by_owner ON pilot_loans(user_id,created DESC,id DESC)""",
    """CREATE TABLE IF NOT EXISTS pilot_loan_events (
        id INTEGER PRIMARY KEY, loan_id TEXT NOT NULL REFERENCES pilot_loans(id),
        operation TEXT UNIQUE, actor INTEGER NOT NULL REFERENCES pilot_users(id),
        action TEXT NOT NULL, cash_delta INTEGER NOT NULL DEFAULT 0,
        reason TEXT, created INTEGER NOT NULL)""",
)
customer_router = APIRouter(prefix="/api/pilot")
Amount = Annotated[int, Field(strict=True, gt=0, le=100_000_000)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]


class LoanAmount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    amount: Amount


class LoanApplication(LoanAmount):
    currency: Currency


def available(db, owner):
    return controls.current(db, owner)["loans_enabled"] or bool(
        db.execute("SELECT 1 FROM pilot_loans WHERE user_id=? LIMIT 1", (owner,)).fetchone())


def find(db, identifier, owner=None):
    return db.execute("""SELECT l.*,u.login FROM pilot_loans l JOIN pilot_users u ON u.id=l.user_id
        WHERE l.id=? AND (? IS NULL OR l.user_id=?)""", (str(identifier), owner, owner)).fetchone()


def present(db, loan, *, operations=False):
    events = db.execute("""SELECT e.action,e.created,e.reason,e.cash_delta,u.login AS actor
        FROM pilot_loan_events e JOIN pilot_users u ON u.id=e.actor WHERE loan_id=?
        ORDER BY e.id""", (loan["id"],))
    item = {key: loan[key] for key in ("id", "currency", "status", "created", "updated", "reason")}
    item.update(kind="loan", amount=loan["principal"], details={"remaining":loan["remaining"]},
                events=[dict(event) if operations else {key: event[key] for key in
                        ("action", "created", "reason", "cash_delta")} for event in events])
    if operations:
        item.update(login=loan["login"], user_id=loan["user_id"], can_decide=True, review_lane="primary")
    return item


def event(db, loan, actor, action, *, reason=None, cash=0, operation=None):
    from .pilot_engagement import emit_notification

    stamp = now()
    cursor = db.execute("""INSERT INTO pilot_loan_events(loan_id,operation,actor,action,cash_delta,reason,created)
        VALUES (?,?,?,?,?,?,?)""", (loan["id"], operation, actor, action, cash, reason, stamp))
    if action != "repay":
        emit_notification(db, loan["user_id"], key=f"loan:{cursor.lastrowid}", kind="request",
                          subject="loan", body=action, reference=loan["id"], timestamp=stamp,
                          details={"kind":"loan", "status":action})


def post_cash(db, loan, amount):
    changed = db.execute("""UPDATE pilot_wallets SET cash=cash+?
        WHERE user_id=? AND route='local' AND market=? AND cash+?>=0""",
                         (amount, loan["user_id"], MARKET_FOR[loan["currency"]], amount)).rowcount
    if changed != 1:
        raise HTTPException(409, "insufficient_cash")


def transition(db, loan, status, actor, reason=None):
    if loan["status"] == status:
        if loan["reason"] != reason:
            raise HTTPException(409, "request_conflict")
        return
    if loan["status"] != "pending":
        raise HTTPException(409, "request_closed")
    cash = 0
    if status == "approved":
        if not controls.current(db, loan["user_id"])["loans_enabled"]:
            raise HTTPException(403, "loans_disabled")
        cash = loan["principal"]
        post_cash(db, loan, cash)
    db.execute("UPDATE pilot_loans SET status=?,remaining=?,reason=?,updated=? WHERE id=?",
               (status, cash, reason, now(), loan["id"]))
    event(db, loan, actor, status, reason=reason, cash=cash)


@customer_router.get("/loans")
def list_loans(user: User, offset: Offset = 0):
    with store() as db:
        rows = db.execute("""SELECT * FROM pilot_loans WHERE user_id=?
            ORDER BY created DESC,rowid DESC LIMIT 21 OFFSET ?""", (user["id"], offset)).fetchall()
        active = db.execute("""SELECT 1 FROM pilot_loans WHERE user_id=?
            AND (status='pending' OR remaining>0)""", (user["id"],)).fetchone()
        return {"items": [present(db, row) for row in rows[:20]],
                "next_offset": offset+20 if len(rows)>20 else None,
                "can_apply": not active and controls.current(db, user["id"])["loans_enabled"]}


@customer_router.post("/loans", status_code=201)
def apply(payload: LoanApplication, user: User):
    owner, identifier = user["id"], str(payload.id)
    with store(write=True) as db:
        existing = find(db, identifier)
        if existing:
            if (existing["user_id"], existing["principal"], existing["currency"]) != (owner, payload.amount, payload.currency):
                raise HTTPException(409, "request_conflict")
            return {"item": present(db, existing)}
        if not controls.current(db, owner)["loans_enabled"]:
            raise HTTPException(403, "loans_disabled")
        if db.execute("""SELECT 1 FROM pilot_loans WHERE user_id=?
            AND (status='pending' OR remaining>0)""", (owner,)).fetchone():
            raise HTTPException(409, "loan_already_open")
        stamp = now()
        db.execute("""INSERT INTO pilot_loans(id,user_id,currency,principal,status,created,updated)
            VALUES (?,?,?,?,'pending',?,?)""", (identifier, owner, payload.currency, payload.amount, stamp, stamp))
        loan = find(db, identifier)
        event(db, loan, owner, "pending")
        return {"item": present(db, loan)}


@customer_router.post("/loans/{identifier}/repay")
def repay(identifier: UUID, payload: LoanAmount, user: User):
    owner = user["id"]
    with store(write=True) as db:
        loan = find(db, identifier, owner)
        if not loan:
            raise HTTPException(404, "invalid_request")
        operation = str(payload.id)
        previous = db.execute("SELECT * FROM pilot_loan_events WHERE operation=?", (operation,)).fetchone()
        if previous:
            if (previous["loan_id"], previous["cash_delta"]) != (str(identifier), -payload.amount):
                raise HTTPException(409, "request_conflict")
            return {"item": present(db, loan)}
        if loan["status"] != "approved" or loan["remaining"] < payload.amount:
            raise HTTPException(422, "invalid_loan_repayment")
        if funding_available(db, owner)[loan["currency"]] < payload.amount:
            raise HTTPException(409, "insufficient_cash")
        post_cash(db, loan, -payload.amount)
        db.execute("UPDATE pilot_loans SET remaining=remaining-?,updated=? WHERE id=?",
                   (payload.amount, now(), loan["id"]))
        event(db, loan, owner, "repay", cash=-payload.amount, operation=operation)
        return {"item": present(db, find(db, identifier, owner))}

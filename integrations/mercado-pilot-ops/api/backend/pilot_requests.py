"""Persistent request workflows for the simulated customer accounts."""

import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, StringConstraints

from . import (pilot_customer_controls as controls, pilot_loans, pilot_margin,
               pilot_profile_requests as profile, pilot_review_policy as review)
from .market import MARKET_FOR
from .pilot import Currency, Market, User, operations_user, throttle
from .pilot_engagement import emit_notification
from .pilot_store import now, store, verify_password
from .pilot_trades import funding_available

customer_router = APIRouter(prefix="/api/pilot")
ops_router = APIRouter(prefix="/api/ops")
Kind = Literal["deposit", "withdrawal", "identity", "margin"]
ProfileKind = Literal["bank", "name", "password", "funds_pin"]
ReviewKind = Literal["deposit", "withdrawal", "identity", "margin", "bank", "name", "password", "funds_pin", "loan"]
Operator = Annotated[dict, Depends(operations_user)]
State = Literal["pending", "needs_info", "approved", "rejected", "cancelled"]
Amount = Annotated[int, Field(strict=True, ge=1, le=100_000_000)]
Pin = Annotated[str, StringConstraints(pattern=r"^[0-9]{6}$")]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]


class Identified(BaseModel):
    id: UUID


class MoneyRequest(Identified):
    currency: Currency
    amount: Amount


class Withdrawal(MoneyRequest):
    bank_account_id: UUID
    pin: Pin


class IdentityDetails(BaseModel):
    region: Market
    scenario: Literal["verified", "needs_review"]


class Identity(IdentityDetails, Identified):
    pass


class Margin(Identified):
    currency: Currency
    principal: Amount
    days: Annotated[int, Field(strict=True, ge=1, le=365)]
    drop_bps: Annotated[int, Field(strict=True, ge=0, le=10_000)]


class BankMethod(Identified):
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=45)]
    last_four: Annotated[str, StringConstraints(pattern=r"^[0-9]{4}$")]


class CustomerName(Identified):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=90)]


class PinChange(BaseModel):
    id: UUID | None = None
    pin: Pin
    current_pin: Pin | None = None


class PinReset(BaseModel):
    id: UUID | None = None
    pin: Pin
    password: Annotated[str, Field(min_length=1, max_length=128)]


class Decision(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]


def retry(row, owner, kind, submitted):
    if row["user_id"] != owner or row["kind"] != kind or row["submitted"] != submitted:
        raise HTTPException(409, "request_conflict")


def present(db, row, operations=False):
    events = db.execute("""SELECT e.action, e.reason, e.created, e.cash_delta, e.hold_delta, u.login AS actor
                            FROM pilot_request_events e JOIN pilot_users u ON u.id=e.actor
                            WHERE e.request_id=? ORDER BY e.id""", (row["id"],))
    item = {key: row[key] for key in ("id", "kind", "status", "currency", "amount", "reason", "created", "updated")}
    item.update(details=json.loads(row["details"]), simulated=True,
                events=[dict(event) if operations else {k: event[k] for k in event.keys() if k != "actor"}
                        for event in events])
    if operations:
        item.update(user_id=row["user_id"], login=row["login"])
    return item


def find(db, identifier, kind=None, owner=None):
    return db.execute("""SELECT r.*, u.login FROM pilot_customer_requests r JOIN pilot_users u ON u.id=r.user_id
        WHERE r.id=? AND (? IS NULL OR r.kind=?) AND (? IS NULL OR r.user_id=?)""",
                      (str(identifier), kind, kind, owner, owner)).fetchone()


def list_requests(owner, kind, status, offset):
    with store() as db:
        rows = db.execute("""SELECT r.*,u.login FROM pilot_customer_requests r JOIN pilot_users u ON u.id=r.user_id
            WHERE (? IS NULL OR r.user_id=?) AND (? IS NULL OR r.kind=?) AND (? IS NULL OR r.status=?)
            ORDER BY r.created DESC,r.id DESC LIMIT 21 OFFSET ?""",
                          (owner, owner, kind, kind, status, status, offset)).fetchall()
        return {"items": [present(db, row, owner is None) for row in rows[:20]],
                "next_offset": offset+20 if len(rows)>20 else None}


def record(db, row, action, actor, reason=None, cash=0, hold=0):
    event_id = db.execute("""INSERT INTO pilot_request_events(request_id,action,actor,reason,created,cash_delta,hold_delta)
                  VALUES(?,?,?,?,?,?,?)""", (row["id"], action, actor, reason, now(), cash, hold))
    emit_notification(db, row["user_id"], key=f"request:{row['id']}:{event_id.lastrowid}", kind="request",
                      subject=row["kind"], body=action, reference=row["id"],
                      details={"kind": row["kind"], "status": action})


def verify_pin(db, owner, pin):
    row = db.execute("SELECT digest FROM pilot_funds_pins WHERE user_id=?", (owner,)).fetchone()
    if not verify_password(pin or "", row["digest"] if row else None):
        raise HTTPException(403, "invalid_funds_pin")


def submit(kind, payload, user):
    owner = user["id"]
    identifier = str(payload.id)
    values = payload.model_dump(mode="json", exclude={"id", "pin"})
    submitted = json.dumps(values, sort_keys=True)
    currency = values.get("currency")
    amount = values.get("amount", values.get("principal"))
    details = dict(values)
    hold = 0
    with store(write=True) as db:
        previous = find(db, identifier)
        if previous:
            retry(previous, owner, kind, submitted)
            return {"item": present(db, previous)}
        if profile.read(db, identifier):
            raise HTTPException(409, "request_conflict")
        if kind == "withdrawal":
            controls.require_withdrawals(db, owner)
            verify_pin(db, owner, payload.pin)
            bank = db.execute("SELECT id,label,last_four FROM pilot_bank_methods WHERE id=? AND user_id=? AND deleted IS NULL",
                              (str(payload.bank_account_id), owner)).fetchone()
            if not bank:
                raise HTTPException(404, "invalid_bank_method")
            if funding_available(db, owner)[currency] < amount:
                raise HTTPException(409, "insufficient_cash")
            details["bank_account"] = dict(bank)
            hold = amount
        if kind == "identity" and db.execute("""SELECT 1 FROM pilot_customer_requests
                WHERE user_id=? AND kind='identity' AND status IN ('pending','needs_info')""", (owner,)).fetchone():
            raise HTTPException(409, "identity_pending")
        if kind == "margin":
            details["estimate"] = pilot_margin.estimate(currency, amount, payload.days, payload.drop_bps,
                                                         funding_available(db, owner))
        stamp = now()
        db.execute("""INSERT INTO pilot_customer_requests
            (id,user_id,kind,status,currency,amount,submitted,details,created,updated)
            VALUES(?,?,?,'pending',?,?,?,?,?,?)""",
                   (identifier, owner, kind, currency, amount, submitted, json.dumps(details), stamp, stamp))
        row = find(db, identifier)
        record(db, row, "pending", owner, hold=hold)
        return {"item": present(db, row)}


def transition(db, row, status, actor, reason=None):
    if row["status"] == status:
        return
    if row["status"] != "pending" and not (row["status"] == "needs_info" and status == "cancelled"):
        raise HTTPException(409, "request_closed")
    kind, amount = row["kind"], row["amount"]
    hold = -amount if kind == "withdrawal" else 0
    cash = 0
    if status == "approved" and kind in ("deposit", "withdrawal"):
        if kind == "withdrawal":
            controls.require_withdrawals(db, row["user_id"])
        cash = amount if kind == "deposit" else -amount
        changed = db.execute("""UPDATE pilot_wallets SET cash=cash+?
              WHERE user_id=? AND route='local' AND market=? AND cash+?>=0""",
                             (cash, row["user_id"], MARKET_FOR[row["currency"]], cash)).rowcount
        if changed != 1:
            raise HTTPException(409, "insufficient_cash")
    db.execute("UPDATE pilot_customer_requests SET status=?,reason=?,updated=? WHERE id=?",
               (status, reason, now(), row["id"]))
    record(db, row, status, actor, reason, cash, hold)


def cancel_withdrawals_for_reset(db, owner, currency, actor_id):
    rows = db.execute("""SELECT * FROM pilot_customer_requests
        WHERE user_id=? AND kind='withdrawal' AND status='pending' AND currency=?""",
                      (owner, currency)).fetchall()
    for row in rows:
        transition(db, row, "cancelled", actor_id, "capital_reset")


@customer_router.get("/funding/deposits")
def deposits(user: User, offset: Offset = 0):
    return list_requests(user["id"], "deposit", None, offset)


@customer_router.post("/funding/deposits", status_code=201)
def deposit(payload: MoneyRequest, user: User):
    return submit("deposit", payload, user)


@customer_router.get("/funding/withdrawals")
def withdrawals(user: User, offset: Offset = 0):
    return list_requests(user["id"], "withdrawal", None, offset)


@customer_router.post("/funding/withdrawals", status_code=201)
def withdrawal(payload: Withdrawal, request: Request, user: User):
    throttle("funds-withdrawal", request, str(user["id"]))
    return submit("withdrawal", payload, user)


@customer_router.get("/identity/applications")
def identities(user: User, offset: Offset = 0):
    return list_requests(user["id"], "identity", None, offset)


@customer_router.post("/identity/applications", status_code=201)
def apply_identity(payload: Identity, user: User):
    return submit("identity", payload, user)


@customer_router.post("/identity/applications/{identifier}/supplement")
def supplement_identity(identifier: UUID, payload: IdentityDetails, user: User):
    with store(write=True) as db:
        row = find(db, identifier, "identity", user["id"])
        if not row:
            raise HTTPException(404, "invalid_request")
        fields = payload.model_dump()
        original = json.loads(row["details"])
        if row["status"] == "pending" and original.get("supplement") == fields:
            return {"item": present(db, row)}
        if row["status"] != "needs_info":
            raise HTTPException(409, "request_closed")
        original.update(fields, supplement=fields)
        db.execute("UPDATE pilot_customer_requests SET status='pending',details=?,reason=NULL,updated=? WHERE id=?",
                   (json.dumps(original), now(), str(identifier)))
        record(db, row, "supplemented", user["id"])
        return {"item": present(db, find(db, identifier))}


@customer_router.get("/margin/applications")
def margins(user: User, offset: Offset = 0):
    return list_requests(user["id"], "margin", None, offset)


@customer_router.post("/margin/applications", status_code=201)
def apply_margin(payload: Margin, user: User):
    return submit("margin", payload, user)


@customer_router.post("/requests/{kind}/{identifier}/cancel")
def cancel(kind: ReviewKind, identifier: UUID, user: User):
    with store(write=True) as db:
        if kind == "loan":
            row = pilot_loans.find(db, identifier, user["id"])
            if not row:
                raise HTTPException(404, "invalid_request")
            pilot_loans.transition(db, row, "cancelled", user["id"])
            return {"item": pilot_loans.present(db, pilot_loans.find(db, identifier))}
        if kind in profile.KINDS:
            row = profile.read(db, identifier)
            if not row or row["kind"] != kind or row["user_id"] != user["id"]:
                raise HTTPException(404, "invalid_request")
            profile.transition(db, row, "cancelled", user["id"])
            return {"item": profile.present(db, profile.read(db, identifier))}
        row = find(db, identifier, kind, user["id"])
        if not row:
            raise HTTPException(404, "invalid_request")
        transition(db, row, "cancelled", user["id"])
        return {"item": present(db, find(db, identifier))}


@customer_router.get("/requests/{kind}/{identifier}")
def request_detail(kind: ReviewKind, identifier: UUID, user: User):
    with store() as db:
        if kind == "loan":
            row = pilot_loans.find(db, identifier, user["id"])
            if not row:
                raise HTTPException(404, "invalid_request")
            return {"item": pilot_loans.present(db, row)}
        if kind in profile.KINDS:
            row = profile.read(db, identifier)
            if not row or row["kind"] != kind or row["user_id"] != user["id"]:
                raise HTTPException(404, "invalid_request")
            return {"item": profile.present(db, row)}
        row = find(db, identifier, kind, user["id"])
        if not row:
            raise HTTPException(404, "invalid_request")
        return {"item": present(db, row)}


@ops_router.get("/requests")
def requests_queue(user: Operator, kind: ReviewKind | None = None, status: State | None = None, offset: Offset = 0):
    with store() as db:
        primary = review.is_primary(db, user)
        scoped_id = user["id"] if user["role"] == "suboperator" else None
        rows = db.execute(f"""WITH inbox AS (
            SELECT id,kind,status,created FROM pilot_customer_requests WHERE :primary
            UNION ALL SELECT id,'loan',status,created FROM pilot_loans WHERE :primary
            UNION ALL
            SELECT r.id,r.kind,r.status,r.created FROM pilot_profile_requests r
            WHERE :primary OR (r.kind='name' AND {review.REVIEWER}=:operator)
        ) SELECT id,kind FROM inbox WHERE (:kind IS NULL OR kind=:kind)
          AND (:status IS NULL OR status=:status) ORDER BY created DESC,id DESC LIMIT 21 OFFSET :offset""",
                          dict(primary=primary, operator=scoped_id, kind=kind, status=status, offset=offset)).fetchall()
        items = []
        for row in rows[:20]:
            if row["kind"] == "loan":
                items.append(pilot_loans.present(db, pilot_loans.find(db, row["id"]), operations=True))
            elif row["kind"] in profile.KINDS:
                items.append(profile.present(db, profile.read(db, row["id"]), operations=True,
                                             primary=primary, operator_id=scoped_id))
            else:
                items.append(present(db, find(db, row["id"]), operations=True) |
                             {"can_decide": primary, "review_lane": "primary"})
    return {"items": items, "next_offset": offset + 20 if len(rows) > 20 else None}


@ops_router.post("/requests/{kind}/{identifier}/{action}")
def decide(kind: ReviewKind, identifier: UUID, action: Literal["approve", "reject", "request-info"], payload: Decision, user: Operator):
    if action == "request-info" and kind != "identity":
        raise HTTPException(422, "invalid_request")
    with store(write=True) as db:
        status = {"approve": "approved", "reject": "rejected", "request-info": "needs_info"}[action]
        if kind in profile.KINDS:
            row = profile.read(db, identifier)
            primary = review.is_primary(db, user)
            scoped = user["role"] == "suboperator"
            if not primary and (kind != "name" or not scoped):
                raise HTTPException(403, "primary_admin_required")
            if not row or row["kind"] != kind or (not primary and row["reviewer_id"] != user["id"]):
                raise HTTPException(404, "invalid_request")
            profile.transition(db, row, status, user["id"], payload.reason)
            return {"item": profile.present(db, profile.read(db, identifier), operations=True,
                                            primary=primary, operator_id=user["id"] if scoped else None)}
        review.require_primary(db, user)
        if kind == "loan":
            row = pilot_loans.find(db, identifier)
            if not row:
                raise HTTPException(404, "invalid_request")
            pilot_loans.transition(db, row, status, user["id"], payload.reason)
            return {"item": pilot_loans.present(db, pilot_loans.find(db, identifier), operations=True)}
        row = find(db, identifier, kind)
        if not row:
            raise HTTPException(404, "invalid_request")
        if row["status"] == status and row["reason"] != payload.reason:
            raise HTTPException(409, "request_conflict")
        transition(db, row, status, user["id"], payload.reason)
        return {"item": present(db, find(db, identifier), operations=True)}


@customer_router.get("/profile/requests/{kind}")
def profile_history(kind: ProfileKind, user: User, offset: Offset = 0):
    with store() as db:
        rows = db.execute("""SELECT id FROM pilot_profile_requests WHERE user_id=? AND kind=?
            ORDER BY created DESC,id DESC LIMIT 21 OFFSET ?""", (user["id"], kind, offset)).fetchall()
        name = db.execute("SELECT name FROM pilot_customer_names WHERE user_id=?", (user["id"],)).fetchone()
        return {"items": [profile.present(db, profile.read(db, row["id"])) for row in rows[:20]],
                "name": name[0] if kind == "name" and name else None,
                "next_offset": offset + 20 if len(rows) > 20 else None}


@customer_router.post("/profile/name", status_code=201)
def change_name(payload: CustomerName, user: User):
    with store(write=True) as db:
        name = db.execute("SELECT name FROM pilot_customer_names WHERE user_id=?", (user["id"],)).fetchone()
        if name and name[0] == payload.name and not profile.read(db, payload.id):
            raise HTTPException(409, "same_name")
        return profile.enqueue(db, user["id"], "name", payload.id, {"name": payload.name})


@customer_router.get("/bank-accounts")
def banks(user: User, offset: Offset = 0):
    with store() as db:
        rows = db.execute("""SELECT id,label,last_four,is_default,created FROM pilot_bank_methods
             WHERE user_id=? AND deleted IS NULL ORDER BY is_default DESC,created DESC,id LIMIT 21 OFFSET ?""",
                          (user["id"], offset)).fetchall()
    return {"items": [dict(row) | {"simulated": True} for row in rows[:20]],
            "next_offset": offset+20 if len(rows)>20 else None}


@customer_router.post("/bank-accounts", status_code=201)
def add_bank(payload: BankMethod, user: User):
    owner = user["id"]
    with store(write=True) as db:
        if not profile.read(db, payload.id):
            if db.execute("SELECT 1 FROM pilot_bank_methods WHERE id=?", (str(payload.id),)).fetchone():
                raise HTTPException(409, "request_conflict")
            if db.execute("SELECT count(*) FROM pilot_bank_methods WHERE user_id=? AND deleted IS NULL",
                          (owner,)).fetchone()[0] >= 20:
                raise HTTPException(409, "bank_method_limit")
        return profile.enqueue(db, owner, "bank", payload.id,
                               {"action": "add", "label": payload.label, "last_four": payload.last_four})


def bank_change(identifier, request_id, user, action):
    with store(write=True) as db:
        previous = profile.read(db, request_id) if request_id else None
        if previous and previous["user_id"] == user["id"] and previous["kind"] == "bank":
            details = json.loads(previous["details"])
            if details.get("bank_account_id") != str(identifier) or details.get("action") != action:
                raise HTTPException(409, "request_conflict")
        else:
            method = profile.bank_method(db, user["id"], identifier)
            details = {"action": action, "bank_account_id": method["id"], "label": method["label"],
                       "last_four": method["last_four"]}
        return profile.enqueue(db, user["id"], "bank", request_id, details)


@customer_router.put("/bank-accounts/{identifier}/default")
def default_bank(identifier: UUID, user: User, request_id: UUID | None = None):
    return bank_change(identifier, request_id, user, "default")


@customer_router.delete("/bank-accounts/{identifier}")
def remove_bank(identifier: UUID, user: User, request_id: UUID | None = None):
    return bank_change(identifier, request_id, user, "remove")


@customer_router.get("/security/funds-pin")
def pin_status(user: User):
    with store() as db:
        configured = db.execute("SELECT 1 FROM pilot_funds_pins WHERE user_id=?", (user["id"],)).fetchone() is not None
        pending = db.execute("""SELECT 1 FROM pilot_profile_requests
            WHERE user_id=? AND kind='funds_pin' AND status='pending'""", (user["id"],)).fetchone() is not None
        return {"configured": configured, "pending": pending}


@customer_router.put("/security/funds-pin")
def change_pin(payload: PinChange, request: Request, user: User):
    owner = user["id"]
    throttle("funds-pin-change", request, str(owner))
    with store(write=True) as db:
        configured = db.execute("SELECT 1 FROM pilot_funds_pins WHERE user_id=?", (owner,)).fetchone() is not None
        if configured:
            verify_pin(db, owner, payload.current_pin)
        details = {"action": "set"}
        return profile.enqueue(db, owner, "funds_pin", payload.id, details,
                               current=profile.pin_base(db, owner, False), new_password=payload.pin)


@customer_router.post("/security/funds-pin/reset")
def reset_pin(payload: PinReset, request: Request, user: User):
    owner = user["id"]
    throttle("funds-pin-reset", request, str(owner))
    with store(write=True) as db:
        row = db.execute("SELECT password FROM pilot_users WHERE id=?", (owner,)).fetchone()
        if not verify_password(payload.password, row["password"] if row else None):
            raise HTTPException(403, "wrong_password")
        return profile.enqueue(db, owner, "funds_pin", payload.id, {"action": "reset"},
                               current=profile.pin_base(db, owner, True), new_password=payload.pin)

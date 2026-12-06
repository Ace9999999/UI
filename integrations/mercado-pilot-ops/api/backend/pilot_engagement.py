"""Customer notification inbox and support conversations."""

import asyncio
import json
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, StringConstraints
from starlette.concurrency import run_in_threadpool

from .pilot import Admin, FullOperator, User
from .pilot_customer_controls import blocked
from .pilot_price_alerts import PriceAlertInput, add_alert, list_alerts, remove_alert
from .pilot_store import now, store

customer_router = APIRouter(prefix="/api/pilot", tags=["customer engagement"])
ops_router = APIRouter(prefix="/api/ops", tags=["support operations"])

ORDER_NOTICE = """INSERT INTO pilot_notifications(
        owner,event_key,kind,subject,body,reference,details,created
    ) VALUES (
        NEW.user_id,'order:' || NEW.id || ':' || NEW.status || ':' || NEW.filled_qty,
        'order',NEW.symbol,NEW.status,NEW.id,
        json_object('market',NEW.market,'symbol',NEW.symbol,'status',NEW.status,
                    'filled_qty',NEW.filled_qty,'quantity',NEW.quantity),NEW.updated
    ) ON CONFLICT(owner,event_key) DO NOTHING;"""

ENGAGEMENT_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL REFERENCES pilot_users(id),
        event_key TEXT NOT NULL, kind TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
        reference TEXT, details TEXT NOT NULL, created INTEGER NOT NULL, read_at INTEGER,
        UNIQUE(owner,event_key)
    )""",
    "CREATE INDEX IF NOT EXISTS pilot_notifications_owner_page ON pilot_notifications(owner,id DESC)",
    "CREATE INDEX IF NOT EXISTS pilot_notifications_owner_unread ON pilot_notifications(owner) WHERE read_at IS NULL",
    """CREATE TABLE IF NOT EXISTS pilot_support_tickets (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE,
        owner INTEGER NOT NULL REFERENCES pilot_users(id), subject TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('open','closed')), created INTEGER NOT NULL,
        updated INTEGER NOT NULL, closed_by INTEGER REFERENCES pilot_users(id), closed_at INTEGER
    )""",
    "CREATE INDEX IF NOT EXISTS pilot_support_tickets_owner ON pilot_support_tickets(owner,seq DESC)",
    """CREATE TABLE IF NOT EXISTS pilot_support_messages (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE,
        ticket_id TEXT NOT NULL REFERENCES pilot_support_tickets(id),
        actor INTEGER NOT NULL REFERENCES pilot_users(id),
        author_role TEXT NOT NULL CHECK(author_role IN ('customer','operator')),
        body TEXT NOT NULL, created INTEGER NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS pilot_support_messages_ticket ON pilot_support_messages(ticket_id,seq DESC)",
    f"""CREATE TRIGGER IF NOT EXISTS pilot_order_notice_insert AFTER INSERT ON pilot_orders
        WHEN NEW.route='local' AND EXISTS (SELECT 1 FROM pilot_users WHERE id=NEW.user_id AND role='tester')
        BEGIN {ORDER_NOTICE} END""",
    f"""CREATE TRIGGER IF NOT EXISTS pilot_order_notice_update AFTER UPDATE OF status,filled_qty ON pilot_orders
        WHEN NEW.route='local' AND (NEW.status!=OLD.status OR NEW.filled_qty!=OLD.filled_qty)
             AND EXISTS (SELECT 1 FROM pilot_users WHERE id=NEW.user_id AND role='tester')
        BEGIN {ORDER_NOTICE} END""",
)

Limit = Annotated[int, Query(ge=1, le=100)]
Before = Annotated[int | None, Query(ge=1, le=2**63 - 1)]
TicketStatus = Literal["open", "closed"]
SupportRevision = Annotated[str | None, Query(pattern=r"^\d{1,19}:\d{1,19}:\d{1,19}$", max_length=59)]
SupportBody = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1800)]


class TicketInput(BaseModel):
    id: UUID
    subject: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    message: SupportBody


class ReplyInput(BaseModel):
    id: UUID
    body: SupportBody


def emit_notification(db, owner, *, key, kind, subject, body, reference=None, details=None, timestamp=None):
    """Append an inbox event in the same transaction as its originating action."""
    db.execute(
        """INSERT INTO pilot_notifications(owner,event_key,kind,subject,body,reference,details,created)
            VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(owner,event_key) DO NOTHING""",
        (owner, key, kind, subject, body, reference, json.dumps(details or {}),
         now() if timestamp is None else timestamp),
    )


@customer_router.get("/price-alerts")
def price_alerts(user: User):
    return list_alerts(user["id"])


@customer_router.post("/price-alerts")
def create_price_alert(payload: PriceAlertInput, user: User):
    return add_alert(user["id"], payload)


@customer_router.delete("/price-alerts/{identifier}")
def delete_price_alert(identifier: UUID, user: User):
    return remove_alert(user["id"], identifier)


@customer_router.get("/notifications")
def notifications(user: User, limit: Limit = 20, before: Before = None):
    with store() as db:
        rows = db.execute(
            """SELECT id,kind,subject,body,reference,details,created,read_at FROM pilot_notifications
                WHERE owner=? AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT ?""",
            (user["id"], before, before, limit + 1),
        ).fetchall()
        unread = db.execute(
            "SELECT count(*) FROM pilot_notifications WHERE owner=? AND read_at IS NULL",
            (user["id"],),
        ).fetchone()[0]
    return {
        "items": [dict(row) | {"details": json.loads(row["details"])} for row in rows[:limit]],
        "unread_count": unread,
        "next_before": rows[limit - 1]["id"] if len(rows) > limit else None,
    }


@customer_router.put("/notifications/{identifier}/read")
def read_notification(identifier: Annotated[int, Field(ge=1, le=2**63 - 1)], user: User):
    with store(write=True) as db:
        row = db.execute(
            """UPDATE pilot_notifications SET read_at=COALESCE(read_at,?)
                WHERE id=? AND owner=? RETURNING id,read_at""",
            (now(), identifier, user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(404, "notification_not_found")
        return dict(row)


def ticket_info(row, ops=False):
    record = {key: row[key] for key in ("id", "subject", "status", "created", "updated", "closed_at")}
    if ops:
        record.update(owner=row["owner"], login=row["login"], closed_by=row["closed_by"])
    return record


def select_ticket(db, identifier, owner):
    row = db.execute(
        """SELECT t.*,u.login FROM pilot_support_tickets t JOIN pilot_users u ON t.owner=u.id
            WHERE t.id=? AND (? IS NULL OR t.owner=?)""",
        (identifier, owner, owner),
    ).fetchone()
    if not row:
        raise HTTPException(404, "ticket_not_found")
    return row


def ticket_page(owner, status, limit, before):
    with store() as db:
        rows = db.execute(
            """SELECT t.*,u.login FROM pilot_support_tickets t JOIN pilot_users u ON t.owner=u.id
                WHERE (? IS NULL OR t.owner=?) AND (? IS NULL OR t.status=?)
                  AND (? IS NULL OR t.seq<?) ORDER BY t.seq DESC LIMIT ?""",
            (owner, owner, status, status, before, before, limit + 1),
        ).fetchall()
    return {
        "items": [ticket_info(row, owner is None) for row in rows[:limit]],
        "next_before": rows[limit - 1]["seq"] if len(rows) > limit else None,
    }


def ticket_detail(db, identifier, owner, limit=40, before=None):
    ticket = select_ticket(db, identifier, owner)
    rows = db.execute(
        """SELECT seq,id,actor,author_role,body,created FROM pilot_support_messages
            WHERE ticket_id=? AND (? IS NULL OR seq<?) ORDER BY seq DESC LIMIT ?""",
        (identifier, before, before, limit + 1),
    ).fetchall()
    keys = ("id", "author_role", "body", "created") if owner is not None else ("id", "actor", "author_role", "body", "created")
    return ticket_info(ticket, owner is None) | {
        "messages": [{key: row[key] for key in keys} for row in reversed(rows[:limit])],
        "next_before": rows[limit - 1]["seq"] if len(rows) > limit else None,
    }


def support_revision(user, owner):
    with store() as db:
        # Mirror grants are rechecked by the transaction guard.
        if user["session"].startswith("v1:") and not db.execute("""SELECT 1 FROM pilot_sessions s
                JOIN pilot_users u ON u.id=s.user_id WHERE s.token=? AND u.id=? AND u.role=? AND s.expires>?
                AND NOT EXISTS(SELECT 1 FROM pilot_disabled_accounts d WHERE d.user_id=u.id)""",
                (user["session"], user["id"], user["role"], now())).fetchone():
            raise HTTPException(401, "session_expired")
        if owner is not None and blocked(db, owner):
            raise HTTPException(401, "session_expired")
        tickets = db.execute("""SELECT COALESCE(MAX(seq),0),COUNT(CASE WHEN status='closed' THEN 1 END)
            FROM pilot_support_tickets WHERE (? IS NULL OR owner=?)""", (owner, owner)).fetchone()
        message = db.execute("""SELECT COALESCE(MAX(m.seq),0) FROM pilot_support_messages m
            JOIN pilot_support_tickets t ON t.id=m.ticket_id WHERE (? IS NULL OR t.owner=?)""", (owner, owner)).fetchone()[0]
        return f"{tickets[0]}:{tickets[1]}:{message}"


async def wait_for_support(request, user, owner, after):
    deadline = monotonic() + 20
    while True:
        revision = await run_in_threadpool(support_revision, user, owner)
        if revision != after or monotonic() >= deadline or await request.is_disconnected():
            return {"revision": revision}
        await asyncio.sleep(0.4)


@customer_router.get("/support/update")
async def customer_support_update(user: User, request: Request, response: Response, after: SupportRevision = None):
    response.headers["Cache-Control"] = "no-store"
    return await wait_for_support(request, user, user["id"], after)


@ops_router.get("/support/update")
async def operations_support_update(user: FullOperator, request: Request, response: Response, after: SupportRevision = None):
    response.headers["Cache-Control"] = "no-store"
    return await wait_for_support(request, user, None, after)


@customer_router.get("/support/tickets")
def customer_tickets(user: User, limit: Limit = 20, before: Before = None, status: TicketStatus | None = None):
    return ticket_page(user["id"], status, limit, before)


@ops_router.get("/support/tickets")
def operations_tickets(_user: FullOperator, limit: Limit = 20, before: Before = None, status: TicketStatus | None = None):
    return ticket_page(None, status, limit, before)


@customer_router.post("/support/tickets", status_code=201)
def create_ticket(payload: TicketInput, user: User):
    owner, identifier = user["id"], str(payload.id)
    with store(write=True) as db:
        existing = db.execute("SELECT owner,subject FROM pilot_support_tickets WHERE id=?", (identifier,)).fetchone()
        if existing:
            if existing["owner"] != owner:
                raise HTTPException(404, "ticket_not_found")
            first = db.execute(
                "SELECT body FROM pilot_support_messages WHERE ticket_id=? ORDER BY seq LIMIT 1", (identifier,),
            ).fetchone()
            if existing["subject"] != payload.subject or first["body"] != payload.message:
                raise HTTPException(409, "ticket_conflict")
        else:
            timestamp = now()
            db.execute(
                """INSERT INTO pilot_support_tickets(id,owner,subject,status,created,updated)
                    VALUES (?,?,?,'open',?,?)""",
                (identifier, owner, payload.subject, timestamp, timestamp),
            )
            db.execute(
                "INSERT INTO pilot_support_messages(id,ticket_id,actor,author_role,body,created) VALUES (?,?,?,'customer',?,?)",
                (identifier, identifier, owner, payload.message, timestamp),
            )
        return ticket_detail(db, identifier, owner)


@customer_router.get("/support/tickets/{identifier}")
def customer_detail(identifier: UUID, user: User, limit: Limit = 40, before: Before = None):
    with store() as db:
        return ticket_detail(db, str(identifier), user["id"], limit, before)


@ops_router.get("/support/tickets/{identifier}")
def operations_detail(identifier: UUID, _user: FullOperator, limit: Limit = 40, before: Before = None):
    with store() as db:
        return ticket_detail(db, str(identifier), None, limit, before)


def append_message(identifier, owner, actor, payload):
    role = "customer" if owner is not None else "operator"
    message = str(payload.id)
    with store(write=True) as db:
        ticket = select_ticket(db, identifier, owner)
        existing = db.execute("SELECT ticket_id,actor,body FROM pilot_support_messages WHERE id=?", (message,)).fetchone()
        if existing:
            if (existing["ticket_id"], existing["actor"], existing["body"]) != (identifier, actor, payload.body):
                raise HTTPException(409, "message_conflict")
            return ticket_detail(db, identifier, owner)
        if ticket["status"] == "closed":
            raise HTTPException(409, "ticket_closed")
        timestamp = now()
        db.execute(
            "INSERT INTO pilot_support_messages(id,ticket_id,actor,author_role,body,created) VALUES (?,?,?,?,?,?)",
            (message, identifier, actor, role, payload.body, timestamp),
        )
        db.execute("UPDATE pilot_support_tickets SET updated=? WHERE id=?", (timestamp, identifier))
        if role == "operator":
            emit_notification(db, ticket["owner"], key=f"support:{message}", kind="support",
                              subject=ticket["subject"], body="reply", reference=identifier,
                              details={"event": "reply"}, timestamp=timestamp)
        return ticket_detail(db, identifier, owner)


@customer_router.post("/support/tickets/{identifier}/messages")
def customer_reply(identifier: UUID, payload: ReplyInput, user: User):
    return append_message(str(identifier), user["id"], user["id"], payload)


@ops_router.post("/support/tickets/{identifier}/messages")
def operations_reply(identifier: UUID, payload: ReplyInput, user: Admin):
    return append_message(str(identifier), None, user["id"], payload)


def close_ticket(identifier, owner, actor):
    with store(write=True) as db:
        ticket = select_ticket(db, identifier, owner)
        if ticket["status"] != "closed":
            timestamp = now()
            db.execute(
                "UPDATE pilot_support_tickets SET status='closed',updated=?,closed_at=?,closed_by=? WHERE id=?",
                (timestamp, timestamp, actor, identifier),
            )
            if owner is None:
                emit_notification(db, ticket["owner"], key=f"support:closed:{identifier}", kind="support",
                                  subject=ticket["subject"], body="closed", reference=identifier,
                                  details={"event": "closed"}, timestamp=timestamp)
        return ticket_detail(db, identifier, owner)


@customer_router.post("/support/tickets/{identifier}/close")
def customer_close(identifier: UUID, user: User):
    return close_ticket(str(identifier), user["id"], user["id"])


@ops_router.post("/support/tickets/{identifier}/close")
def operations_close(identifier: UUID, user: Admin):
    return close_ticket(str(identifier), None, user["id"])


"""Approval-backed account maintenance. Secrets never enter the request history."""

import hashlib
import json
from uuid import uuid4

from fastapi import HTTPException

from . import pilot_review_policy
from .pilot_engagement import emit_notification
from .pilot_store import now, password_hash, store, verify_password


SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_customer_names (
        user_id INTEGER PRIMARY KEY REFERENCES pilot_users(id), name TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS pilot_profile_requests (
        id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES pilot_users(id),
        kind TEXT NOT NULL CHECK(kind IN ('bank','name','password')),
        status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected','cancelled')),
        details TEXT NOT NULL, reason TEXT, created INTEGER NOT NULL, updated INTEGER NOT NULL,
        new_digest TEXT, base_fingerprint TEXT)""",
    """CREATE UNIQUE INDEX IF NOT EXISTS pilot_profile_pending
        ON pilot_profile_requests(user_id,kind) WHERE status='pending'""",
    """CREATE INDEX IF NOT EXISTS pilot_profile_queue ON pilot_profile_requests(status,created DESC,id DESC)""",
    """CREATE TABLE IF NOT EXISTS pilot_profile_request_events (
        id INTEGER PRIMARY KEY, request_id TEXT NOT NULL REFERENCES pilot_profile_requests(id),
        action TEXT NOT NULL, actor INTEGER NOT NULL REFERENCES pilot_users(id),
        reason TEXT, created INTEGER NOT NULL)""",
)
PIN_APPROVAL_SCHEMA = (
    "ALTER TABLE pilot_profile_requests RENAME TO previous_profile_requests",
    "ALTER TABLE pilot_profile_request_events RENAME TO previous_profile_request_events",
    "DROP INDEX pilot_profile_pending",
    "DROP INDEX pilot_profile_queue",
    SCHEMA[1].replace("'bank','name','password'", "'bank','name','password','funds_pin'"),
    *SCHEMA[2:],
    "INSERT INTO pilot_profile_requests SELECT * FROM previous_profile_requests",
    "INSERT INTO pilot_profile_request_events SELECT * FROM previous_profile_request_events",
    "DROP TABLE previous_profile_request_events",
    "DROP TABLE previous_profile_requests",
)
KINDS = ("bank", "name", "password", "funds_pin")


def read(db, identifier):
    return db.execute(f"""SELECT r.*,u.login,{pilot_review_policy.REVIEWER} AS reviewer_id
        FROM pilot_profile_requests r JOIN pilot_users u ON u.id=r.user_id
        WHERE r.id=?""", (str(identifier),)).fetchone()


def record(db, row, action, actor, reason=None):
    stamp = now()
    event = db.execute("""INSERT INTO pilot_profile_request_events(request_id,action,actor,reason,created)
        VALUES (?,?,?,?,?)""", (row["id"], action, actor, reason, stamp))
    emit_notification(db, row["user_id"], key=f"profile:{event.lastrowid}", kind="request",
                      subject=row["kind"], body=action, reference=row["id"],
                      details={"kind": row["kind"], "status": action}, timestamp=stamp)


def present(db, row, *, operations=False, primary=False, operator_id=None):
    events = db.execute("""SELECT e.action,e.reason,e.created,u.login AS actor
        FROM pilot_profile_request_events e JOIN pilot_users u ON u.id=e.actor
        WHERE e.request_id=? ORDER BY e.id""", (row["id"],))
    item = {key: row[key] for key in ("id","kind","status","reason","created","updated")}
    item.update(currency=None, amount=None, details=json.loads(row["details"]),
                events=[dict(event) if operations else {k: event[k] for k in ("action","reason","created")}
                        for event in events])
    if operations:
        reviewer = row["reviewer_id"] if row["kind"] == "name" else None
        item.update(login=row["login"], user_id=row["user_id"], can_decide=primary or
                    (reviewer is not None and reviewer == operator_id),
                    review_lane="assigned" if reviewer is not None else "primary")
    return item


def fingerprint(digest):
    return hashlib.sha256(digest.encode("ascii")).hexdigest()


def enqueue(db, owner, kind, identifier, details, *, current=None, new_password=None):
    identifier = str(identifier or uuid4())
    previous = read(db, identifier)
    if previous:
        same_password = new_password is None or (
            previous["new_digest"] is not None and verify_password(new_password, previous["new_digest"]))
        if previous["user_id"] != owner or previous["kind"] != kind or previous["details"] != json.dumps(details) or not same_password:
            raise HTTPException(409, "request_conflict")
        return {"item": present(db, previous)}
    if db.execute("SELECT 1 FROM pilot_customer_requests WHERE id=?", (identifier,)).fetchone():
        raise HTTPException(409, "request_conflict")
    if db.execute("""SELECT 1 FROM pilot_profile_requests
            WHERE user_id=? AND kind=? AND status='pending'""", (owner, kind)).fetchone():
        raise HTTPException(409, "profile_request_pending")
    stamp = now()
    db.execute("""INSERT INTO pilot_profile_requests
        (id,user_id,kind,status,details,created,updated,new_digest,base_fingerprint)
        VALUES (?,?,?,'pending',?,?,?,?,?)""",
               (identifier, owner, kind, json.dumps(details), stamp, stamp,
                password_hash(new_password) if new_password else None, fingerprint(current) if current else None))
    row = read(db, identifier)
    record(db, row, "pending", owner)
    return {"item": present(db, row)}


def request_password(user, payload):
    owner = user["id"]
    with store(write=True) as db:
        current = db.execute("SELECT password FROM pilot_users WHERE id=?", (owner,)).fetchone()
        if not current or not verify_password(payload.current_password, current["password"]):
            raise HTTPException(403, "wrong_password")
        if payload.new_password == payload.current_password:
            raise HTTPException(400, "same_password")
        return enqueue(db, owner, "password", payload.id, {}, current=current["password"],
                       new_password=payload.new_password)


def pin_base(db, owner, reset):
    current = db.execute("SELECT digest FROM pilot_funds_pins WHERE user_id=?", (owner,)).fetchone()
    base = current["digest"] if current else "unconfigured"
    if reset:
        password = db.execute("SELECT password FROM pilot_users WHERE id=?", (owner,)).fetchone()["password"]
        base += ":" + password
    return base


def apply_pin(db, row, details):
    owner = row["user_id"]
    reset = details["action"] == "reset"
    if not row["new_digest"] or fingerprint(pin_base(db, owner, reset)) != row["base_fingerprint"]:
        raise HTTPException(409, "credential_changed")
    db.execute("""INSERT INTO pilot_funds_pins VALUES(?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET digest=excluded.digest,updated=excluded.updated""",
        (owner, row["new_digest"], now()))
    if reset:
        db.execute("DELETE FROM pilot_sessions WHERE user_id=?", (owner,))


def bank_method(db, owner, identifier):
    row = db.execute("""SELECT id,label,last_four,is_default FROM pilot_bank_methods
        WHERE id=? AND user_id=? AND deleted IS NULL""", (str(identifier), owner)).fetchone()
    if not row:
        raise HTTPException(404, "invalid_bank_method")
    return row


def apply_bank(db, row, details):
    owner = row["user_id"]
    action = details["action"]
    if action == "add":
        current = db.execute("""SELECT count(*) FROM pilot_bank_methods
            WHERE user_id=? AND deleted IS NULL""", (owner,)).fetchone()[0]
        if current >= 20:
            raise HTTPException(409, "bank_method_limit")
        db.execute("""INSERT INTO pilot_bank_methods(id,user_id,label,last_four,is_default,created)
            VALUES (?,?,?,?,?,?)""", (row["id"], owner, details["label"], details["last_four"], int(current == 0), now()))
        return
    method = bank_method(db, owner, details["bank_account_id"])
    if action == "default":
        db.execute("UPDATE pilot_bank_methods SET is_default=0 WHERE user_id=?", (owner,))
        db.execute("UPDATE pilot_bank_methods SET is_default=1 WHERE id=?", (method["id"],))
    else:
        db.execute("UPDATE pilot_bank_methods SET is_default=0,deleted=? WHERE id=?", (now(), method["id"]))
        if method["is_default"]:
            db.execute("""UPDATE pilot_bank_methods SET is_default=1 WHERE id=(
                SELECT id FROM pilot_bank_methods WHERE user_id=? AND deleted IS NULL
                ORDER BY created DESC,id LIMIT 1)""", (owner,))


def transition(db, row, status, actor, reason=None):
    if row["status"] == status and row["reason"] == reason:
        return
    if row["status"] != "pending":
        raise HTTPException(409, "request_closed")
    if status == "approved":
        details = json.loads(row["details"])
        if row["kind"] == "bank":
            apply_bank(db, row, details)
        elif row["kind"] == "funds_pin":
            apply_pin(db, row, details)
        elif row["kind"] == "name":
            db.execute("""INSERT INTO pilot_customer_names VALUES (?,?)
                ON CONFLICT(user_id) DO UPDATE SET name=excluded.name""", (row["user_id"], details["name"]))
        else:
            current = db.execute("SELECT password FROM pilot_users WHERE id=?", (row["user_id"],)).fetchone()
            if not row["new_digest"] or fingerprint(current["password"]) != row["base_fingerprint"]:
                raise HTTPException(409, "password_changed")
            db.execute("UPDATE pilot_users SET password=? WHERE id=?", (row["new_digest"], row["user_id"]))
            db.execute("DELETE FROM pilot_sessions WHERE user_id=?", (row["user_id"],))
    db.execute("""UPDATE pilot_profile_requests SET status=?,reason=?,updated=?,new_digest=NULL,
        base_fingerprint=NULL WHERE id=?""", (status, reason, now(), row["id"]))
    record(db, row, status, actor, reason)

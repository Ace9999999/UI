"""Self-service TOTP for private operations accounts."""

import base64
import hmac
import os
import re
import secrets
from typing import Annotated
from urllib.parse import quote, urlencode

from fastapi import HTTPException
from pydantic import BaseModel, Field

from .pilot_store import now, store, verify_password


ISSUER = "Mercado Pilot"
KEY_ENV = "PILOT_TOTP_KEY"
PERIOD = 30
SETUP_TTL = 600
PROVISIONED = "initial-operator-login"
TotpCode = Annotated[str, Field(strict=True, pattern=r"^[0-9]{6}$", min_length=6, max_length=6)]

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_totp (
        user_id INTEGER PRIMARY KEY REFERENCES pilot_users(id) ON DELETE CASCADE,
        salt BLOB NOT NULL CHECK(length(salt)=32),
        key_check BLOB NOT NULL CHECK(length(key_check)=16),
        setup_session TEXT,
        setup_expires INTEGER,
        last_counter INTEGER,
        CHECK ((setup_session IS NOT NULL AND setup_expires IS NOT NULL AND last_counter IS NULL)
            OR (setup_session IS NULL AND setup_expires IS NULL AND last_counter >= 0
                AND last_counter IS NOT NULL))
    )""",
)


class StartSetup(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class ConfirmSetup(BaseModel):
    totp_code: TotpCode


class DisableSetup(StartSetup, ConfirmSetup):
    pass


def _key():
    value = os.environ.get(KEY_ENV, "")
    if re.fullmatch(r"[0-9a-fA-F]{64}", value):
        return bytes.fromhex(value)
    return None


def _derive(key, purpose, user_id, salt, length):
    # Separate the key check from the seed so the database reveals neither the seed nor the master key.
    context = b"mercado-pilot:ops-totp:v1\x00" + purpose + b"\x00" + user_id.to_bytes(8, "big") + salt
    return hmac.digest(key, context, "sha256")[:length]


def _key_matches(key, record):
    return key is not None and hmac.compare_digest(
        record["key_check"], _derive(key, b"key-check", record["user_id"], record["salt"], 16)
    )


def _seed(record):
    key = _key()
    if not _key_matches(key, record):
        raise HTTPException(503, "totp_unavailable")
    return _derive(key, b"seed", record["user_id"], record["salt"], 20)


def _code(seed, counter):
    digest = hmac.digest(seed, counter.to_bytes(8, "big"), "sha1")
    offset = digest[-1] & 0x0f
    number = int.from_bytes(digest[offset:offset + 4], "big") & 0x7fffffff
    return f"{number % 1_000_000:06d}"


def _matching_counter(seed, code, at, last_counter):
    if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code):
        raise HTTPException(401, "invalid_totp")
    counter = at // PERIOD
    accepted = None
    for candidate in range(max(0, counter - 1), counter + 2):
        if hmac.compare_digest(code, _code(seed, candidate)):
            accepted = candidate
    if accepted is None or (last_counter is not None and accepted <= last_counter):
        raise HTTPException(401, "invalid_totp")
    return accepted


def _record(db, user_id):
    return db.execute("SELECT * FROM pilot_totp WHERE user_id=?", (user_id,)).fetchone()


def _enabled(record):
    return record is not None and record["last_counter"] is not None


def _pending_for(record, user, at):
    return (record is not None and record["setup_session"] == user["session"]
            and record["setup_expires"] is not None and record["setup_expires"] > at)


def _current_account(db, user, at):
    # Recheck after taking the write lock so revoke/reset and TOTP changes cannot race.
    account = db.execute("""SELECT u.password FROM pilot_users u
        JOIN pilot_sessions s ON s.user_id=u.id
        LEFT JOIN pilot_suboperators o ON o.user_id=u.id
        WHERE u.id=? AND s.token=? AND s.expires>?
            AND (u.role IN ('admin','operator') OR (u.role='suboperator' AND o.enabled=1))""",
        (user["id"], user["session"], at)).fetchone()
    if account is None:
        raise HTTPException(401, "session_expired")
    return account


def _revoke_other_sessions(db, user):
    db.execute("""DELETE FROM pilot_sessions
        WHERE user_id=? AND token LIKE 'v1:operations:%' AND token<>?""", (user["id"], user["session"]))


def _state(enabled, pending=False, available=True):
    return {"enabled": enabled, "setup_pending": pending, "available": available}


def status(user):
    with store() as db:
        record = _record(db, user["id"])
    enabled = _enabled(record)
    pending = _pending_for(record, user, now())
    key = _key()
    available = _key_matches(key, record) if enabled else key is not None
    return _state(enabled, pending, available)


def start_setup(user, password):
    with store(write=True) as db:
        at = now()
        account = _current_account(db, user, at)
        if not verify_password(password, account["password"]):
            raise HTTPException(401, "bad_login")
        if _enabled(_record(db, user["id"])):
            raise HTTPException(409, "totp_already_enabled")
        return enroll(db, user["id"], user["login"], user["session"], at + SETUP_TTL)


def enroll(db, identifier, login, session, expires_at):
    key = _key()
    if key is None:
        raise HTTPException(503, "totp_unavailable")
    salt = secrets.token_bytes(32)
    key_check = _derive(key, b"key-check", identifier, salt, 16)
    db.execute("""INSERT INTO pilot_totp(user_id,salt,key_check,setup_session,setup_expires)
        VALUES (?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET salt=excluded.salt,key_check=excluded.key_check,
        setup_session=excluded.setup_session,setup_expires=excluded.setup_expires,last_counter=NULL""",
        (identifier, salt, key_check, session, expires_at))
    secret = base64.b32encode(_derive(key, b"seed", identifier, salt, 20)).decode("ascii")
    label = f"{quote(ISSUER, safe='')}:{quote(login, safe='')}"
    query = urlencode({"secret": secret, "issuer": ISSUER, "algorithm": "SHA1", "digits": 6, "period": PERIOD})
    return {"secret": secret, "otpauth_uri": f"otpauth://totp/{label}?{query}", "expires_at": expires_at}


def provision_operator(db, identifier, login):
    result = enroll(db, identifier, login, PROVISIONED, 2**63-1)
    db.execute("DELETE FROM pilot_sessions WHERE user_id=?", (identifier,))
    return {key: result[key] for key in ("secret", "otpauth_uri")}


def confirm_setup(user, code):
    with store(write=True) as db:
        at = now()
        _current_account(db, user, at)
        record = _record(db, user["id"])
        if _enabled(record):
            raise HTTPException(409, "totp_already_enabled")
        if not _pending_for(record, user, at):
            raise HTTPException(409, "totp_setup_required")
        counter = _matching_counter(_seed(record), code, at, None)
        db.execute("UPDATE pilot_totp SET setup_session=NULL, setup_expires=NULL, last_counter=? WHERE user_id=?",
                   (counter, user["id"]))
        _revoke_other_sessions(db, user)
    return _state(True)


def disable(user, password, code):
    with store(write=True) as db:
        at = now()
        account = _current_account(db, user, at)
        if not verify_password(password, account["password"]):
            raise HTTPException(401, "bad_login")
        record = _record(db, user["id"])
        if not _enabled(record):
            raise HTTPException(409, "totp_not_enabled")
        _matching_counter(_seed(record), code, at, record["last_counter"])
        db.execute("DELETE FROM pilot_totp WHERE user_id=?", (user["id"],))
        _revoke_other_sessions(db, user)
    return _state(False)


def verify_login(db, user_id, code):
    """Check and consume a code in the same write transaction as session creation."""
    record = _record(db, user_id)
    provisioned = record is not None and record["setup_session"] == PROVISIONED
    if not (_enabled(record) or provisioned):
        return
    seed = _seed(record)
    if code is None:
        raise HTTPException(401, "totp_required")
    counter = _matching_counter(seed, code, now(), record["last_counter"])
    db.execute("""UPDATE pilot_totp SET last_counter=?,setup_session=NULL,setup_expires=NULL WHERE user_id=?""",
               (counter, user_id))

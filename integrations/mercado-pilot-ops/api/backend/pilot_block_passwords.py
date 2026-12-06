"""Write-only participation credentials for managed block offers."""

from typing import Annotated

from fastapi import HTTPException
from pydantic import Field, SecretStr

from .pilot_store import password_hash, verify_password

MAX_LENGTH = 128
ATTEMPT_LIMIT = 5
ATTEMPT_WINDOW = 300
ParticipationPassword = Annotated[SecretStr, Field(max_length=MAX_LENGTH)]

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_block_passwords (
        offer_id TEXT PRIMARY KEY, digest TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'block' CHECK(kind='block'),
        FOREIGN KEY(kind,offer_id) REFERENCES pilot_offer_controls(kind,id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_block_password_attempts (
        offer_id TEXT NOT NULL REFERENCES pilot_block_passwords(offer_id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES pilot_users(id) ON DELETE CASCADE,
        count INTEGER NOT NULL CHECK(count>0), expires INTEGER NOT NULL,
        PRIMARY KEY(offer_id,user_id)
    )""",
    "CREATE INDEX IF NOT EXISTS pilot_block_password_attempt_expiry ON pilot_block_password_attempts(expires)",
)


class ParticipationDenied(HTTPException):
    """The order route commits the attempt before returning the error."""


def save(db, offer_id, password):
    if password is None:
        db.execute("DELETE FROM pilot_block_passwords WHERE offer_id=?", (offer_id,))
        return
    digest = password_hash(password.get_secret_value())
    db.execute("""INSERT INTO pilot_block_passwords(offer_id,digest) VALUES (?,?)
        ON CONFLICT(offer_id) DO UPDATE SET digest=excluded.digest""", (offer_id, digest))
    db.execute("DELETE FROM pilot_block_password_attempts WHERE offer_id=?", (offer_id,))


def require(db, offer_id, user, password, timestamp):
    if password is None or not password.get_secret_value():
        raise ParticipationDenied(403, "block_password_required")
    attempt = db.execute("""SELECT count,expires FROM pilot_block_password_attempts
        WHERE offer_id=? AND user_id=? AND expires>?""", (offer_id, user, timestamp)).fetchone()
    if attempt and attempt["count"] >= ATTEMPT_LIMIT:
        raise ParticipationDenied(429, "block_password_rate_limited",
                                  headers={"Retry-After": str(attempt["expires"] - timestamp)})
    digest = db.execute("SELECT digest FROM pilot_block_passwords WHERE offer_id=?", (offer_id,)).fetchone()[0]
    if verify_password(password.get_secret_value(), digest):
        return
    db.execute("DELETE FROM pilot_block_password_attempts WHERE expires<=?", (timestamp,))
    db.execute("""INSERT INTO pilot_block_password_attempts VALUES (?,?,1,?)
        ON CONFLICT(offer_id,user_id) DO UPDATE SET count=count+1""", (offer_id, user, timestamp + ATTEMPT_WINDOW))
    raise ParticipationDenied(403, "block_password_invalid")

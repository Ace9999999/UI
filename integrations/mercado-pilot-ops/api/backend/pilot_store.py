import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from contextvars import ContextVar
from pathlib import Path

from fastapi import HTTPException
from .pilot_migrations import migrate_pilot

BASE = Path(__file__).resolve().parents[1]
MARKET_CASH = {"MX": 1_000_000, "RO": 1_000_000, "US": 1_000_000}
SESSION_TTL = 12 * 60 * 60
SESSION_ROLES = {"customer": ("tester",), "operations": ("admin", "operator", "suboperator")}
LOGIN_WINDOW = 5 * 60
LOGIN_LIMIT = 12
transaction_guard = ContextVar("pilot_transaction_guard", default=None)
IDENTITY = re.compile(r"(?:\+52[0-9]{10}|\+40[0-9]{9}|[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9.-]+\.[a-z]{2,63})", re.ASCII)

SCHEMA = """
CREATE TABLE IF NOT EXISTS pilot_invites (
  fingerprint TEXT PRIMARY KEY, region TEXT NOT NULL CHECK(region IN ('MX','RO')),
  redeemed_by INTEGER UNIQUE REFERENCES pilot_users(id)
);
CREATE TABLE IF NOT EXISTS pilot_users (
  id INTEGER PRIMARY KEY, login TEXT UNIQUE NOT NULL, password TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'tester', created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS pilot_sessions (
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires INTEGER NOT NULL,
  FOREIGN KEY (user_id) REFERENCES pilot_users(id)
);
CREATE TABLE IF NOT EXISTS pilot_attempts (fingerprint TEXT PRIMARY KEY, count INTEGER NOT NULL, start INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pilot_wallets (
  user_id INTEGER NOT NULL, route TEXT NOT NULL, market TEXT NOT NULL, initial INTEGER NOT NULL, cash INTEGER NOT NULL,
  paper_id TEXT UNIQUE, PRIMARY KEY (user_id, route, market)
);
CREATE TABLE IF NOT EXISTS pilot_positions (
  user_id INTEGER NOT NULL, route TEXT NOT NULL, market TEXT NOT NULL, symbol TEXT NOT NULL,
  quantity INTEGER NOT NULL, cost INTEGER NOT NULL, PRIMARY KEY (user_id, route, market, symbol)
);
CREATE TABLE IF NOT EXISTS pilot_orders (
  id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, route TEXT NOT NULL, market TEXT NOT NULL, symbol TEXT NOT NULL,
  side TEXT NOT NULL, kind TEXT NOT NULL, quantity INTEGER NOT NULL, limit_price INTEGER,
  reserved_price INTEGER NOT NULL, reference_price INTEGER, filled_qty INTEGER NOT NULL DEFAULT 0,
  filled_cost INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, provider_status TEXT, broker_id TEXT, reason TEXT,
  created INTEGER NOT NULL, updated INTEGER NOT NULL, archived INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS pilot_orders_owner ON pilot_orders(user_id, route, archived, market, created);
CREATE TABLE IF NOT EXISTS pilot_watchlist (
  user_id INTEGER NOT NULL, market TEXT NOT NULL, symbol TEXT NOT NULL, PRIMARY KEY (user_id, market, symbol)
);
CREATE TABLE IF NOT EXISTS pilot_equity (
  user_id INTEGER NOT NULL, route TEXT NOT NULL, bucket INTEGER NOT NULL, equity INTEGER NOT NULL,
  PRIMARY KEY (user_id, route, bucket)
);
CREATE TABLE IF NOT EXISTS pilot_audit (
  id INTEGER PRIMARY KEY, actor INTEGER NOT NULL, user_id INTEGER NOT NULL, action TEXT NOT NULL,
  market TEXT NOT NULL, amount INTEGER NOT NULL, created INTEGER NOT NULL
);
"""


def now():
    return int(time.time())


@contextmanager
def store(write=False):
    location = Path(os.environ.get("TRADING_PILOT_DB_PATH", BASE / "data" / "pilot.sqlite3"))
    location.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(location, timeout=8)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if guard := transaction_guard.get():
            guard(db, write)
        yield db


def identity(login):
    value = login.strip().lower()
    if len(value) > 190 or not IDENTITY.fullmatch(value):
        raise HTTPException(422, "invalid_identity")
    return value


def password_hash(password, salt=None):
    salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"{salt.hex()}:{digest.hex()}"


def verify_password(password, digest):
    salt = bytes.fromhex(digest.split(":")[0]) if digest else b"\0" * 16
    candidate = password_hash(password, salt)
    return digest is not None and hmac.compare_digest(candidate, digest)


def session_fingerprint(token):
    return hashlib.sha256(token.encode()).hexdigest()


def session_key(token, scope):
    # Legacy code looks up a bare SHA-256 digest and cannot read these keys.
    return f"v1:{scope}:{session_fingerprint(token)}"


def create_session(db, user_id, scope):
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM pilot_sessions WHERE expires <= ?", (now(),))
    db.execute("INSERT INTO pilot_sessions VALUES (?, ?, ?)", (session_key(token, scope), user_id, now() + SESSION_TTL))
    return token


def attempt(*keys):
    timestamp = now()
    fingerprints = [session_fingerprint(key) for key in keys]
    limited = False
    with store(write=True) as db:
        db.execute("DELETE FROM pilot_attempts WHERE start <= ?", (timestamp - LOGIN_WINDOW,))
        for fingerprint in fingerprints:
            result = db.execute("SELECT count FROM pilot_attempts WHERE fingerprint=?", (fingerprint,)).fetchone()
            if result and result["count"] >= LOGIN_LIMIT:
                limited = True
        if not limited:
            db.executemany("""INSERT INTO pilot_attempts VALUES (?, 1, ?)
                ON CONFLICT(fingerprint) DO UPDATE SET count=count+1""",
                [(fingerprint, timestamp) for fingerprint in fingerprints])
    if limited:
        raise HTTPException(429, "rate_limited")


def initialize():
    from . import pilot_ipo

    with store(write=True) as db:
        db.executescript(SCHEMA)
    with store(write=True) as db:
        migrate_pilot(db)
        pilot_ipo.seed(db, now())
    login, password = os.environ.get("PILOT_ADMIN_LOGIN"), os.environ.get("PILOT_ADMIN_PASSWORD")
    if not login or not password:
        return
    normalized = identity(login)
    if len(password) < 12 or len(password) > 128:
        raise ValueError("The pilot administrator password must have 12-128 characters")
    with store(write=True) as db:
        existing = db.execute("SELECT role FROM pilot_users WHERE login=?", (normalized,)).fetchone()
        if existing and existing["role"] != "admin":
            raise ValueError("The configured administrator login is already registered as a tester")
        if not existing:
            db.execute("INSERT INTO pilot_users (login,password,role,created) VALUES (?,?,'admin',?)",
                       (normalized, password_hash(password), now()))

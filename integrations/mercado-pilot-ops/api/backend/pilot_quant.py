from uuid import uuid4

from fastapi import HTTPException

from . import pilot_wallet_controls
from .market import MARKET_FOR
from .pilot_store import now
from .pilot_trades import funding_available


def quant_state(db, user, *, legacy_enabled=True):
    available = funding_available(db, user)
    allocated = dict(db.execute("SELECT currency,balance FROM pilot_quant_wallets WHERE user_id=?", (user,)))
    statuses = pilot_wallet_controls.customer_statuses(db, user)
    history = db.execute("""SELECT id,currency,action,amount,created FROM pilot_quant_transfers
        WHERE user_id=? ORDER BY rowid DESC LIMIT 80""", (user,))
    wallets = []
    for currency, amount in available.items():
        status = statuses.get(currency, "default")
        funds = allocated.get(currency, 0)
        wallets.append({"currency": currency, "available": amount, "allocated": funds, "status": status,
                        "can_add": pilot_wallet_controls.can_add(status, legacy_enabled), "can_remove": funds > 0})
    return {"wallets": wallets, "history": [dict(row) for row in history]}


def customer_has_wallet_access(db, user, *, legacy_enabled):
    statuses = pilot_wallet_controls.customer_statuses(db, user)
    if any(pilot_wallet_controls.can_add(statuses.get(currency, "default"), legacy_enabled)
           for currency in MARKET_FOR):
        return True
    return db.execute("""SELECT 1 FROM pilot_quant_wallets w
        JOIN pilot_wallet_controls c ON c.user_id=w.user_id AND c.currency=w.currency
        WHERE w.user_id=? AND c.status='restricted' AND w.balance>0 LIMIT 1""", (user,)).fetchone() is not None


def balance(db, user, currency):
    row = db.execute("SELECT balance FROM pilot_quant_wallets WHERE user_id=? AND currency=?", (user, currency)).fetchone()
    return row["balance"] if row else 0


def record(db, identifier, user, currency, action, amount, actor=None):
    db.execute("INSERT INTO pilot_quant_transfers VALUES (?,?,?,?,?,?,?)",
               (identifier, user, currency, action, amount, now(), actor))


def transfer(db, user, payload, *, legacy_enabled=True):
    identifier = str(payload.id)
    existing = db.execute("SELECT user_id,currency,action,amount FROM pilot_quant_transfers WHERE id=?", (identifier,)).fetchone()
    currency, action, amount = payload.currency, payload.action, payload.amount
    if existing:
        if tuple(existing) != (user, currency, action, amount):
            raise HTTPException(409, "transfer_conflict")
        return quant_state(db, user, legacy_enabled=legacy_enabled)
    allocated = balance(db, user, currency)
    if action == "add":
        pilot_wallet_controls.require_add(db, user, currency, legacy_enabled=legacy_enabled)
        if amount > funding_available(db, user)[currency]:
            raise HTTPException(409, "insufficient_cash")
        change = amount
    else:
        if amount > allocated:
            raise HTTPException(409, "insufficient_allocation")
        change = -amount
    cash = db.execute("UPDATE pilot_wallets SET cash=cash-? WHERE user_id=? AND route='local' AND market=?",
                      (change, user, MARKET_FOR[currency]))
    if cash.rowcount != 1:
        raise HTTPException(409, "quant_wallet_unavailable")
    db.execute("""INSERT INTO pilot_quant_wallets VALUES (?,?,?)
        ON CONFLICT(user_id,currency) DO UPDATE SET balance=excluded.balance""", (user, currency, allocated + change))
    record(db, identifier, user, currency, action, amount)
    return quant_state(db, user, legacy_enabled=legacy_enabled)


def reset(db, user, currency, actor):
    allocated = balance(db, user, currency)
    if allocated:
        db.execute("UPDATE pilot_quant_wallets SET balance=0 WHERE user_id=? AND currency=?", (user, currency))
        record(db, str(uuid4()), user, currency, "reset", allocated, actor)

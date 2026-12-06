from fastapi import HTTPException

from . import pilot_block_passwords, pilot_offer_controls as controls
from .market import MARKETS
from .pilot_store import now

CONFIRM_SECONDS = 90
OFFERS = {
    "block-us": {"market": "US", "symbol": "AAPL", "price": 19_000, "lot": 10, "max_quantity": 1_000},
    "block-ro": {"market": "RO", "symbol": "TLV", "price": 3_800, "lot": 10, "max_quantity": 1_000},
}


def reserved(db, user, currency):
    return db.execute("""SELECT COALESCE(SUM(price*quantity),0) FROM pilot_block_orders o
        WHERE user_id=? AND currency=? AND status='pending' AND (expires>? OR EXISTS (
            SELECT 1 FROM pilot_offer_applications a WHERE a.kind='block' AND a.id=o.id
        ))""", (user, currency, now())).fetchone()[0]


def public(row, review_status=None):
    fields = ("id", "offer_id", "market", "symbol", "currency", "quantity", "price", "status", "created", "expires", "updated")
    result = {key: row[key] for key in fields} | {"total": row["price"] * row["quantity"]}
    if "review_status" in row.keys() and review_status is None:
        review_status = row["review_status"]
    if review_status is not None:
        result.update(review_required=True, review_status=review_status, expires=None)
    if "lock_days" in row.keys() and row["lock_days"] is not None:
        result.update(holding_days=row["lock_days"], locked_until=row["locked_until"])
    return result


def state(db, user, available, timestamp=None, *, legacy_enabled=True):
    timestamp = now() if timestamp is None else timestamp
    offers = controls.visible_offers(db, "block", user, timestamp)
    if legacy_enabled:
        offers += [{"id": key, **offer, "currency": MARKETS[offer["market"]]["currency"], "confirm_seconds": CONFIRM_SECONDS}
                   for key, offer in OFFERS.items()]
    orders = db.execute("""SELECT o.*,t.days AS lock_days,CASE WHEN t.released IS NULL THEN t.locked_until END AS locked_until
        FROM pilot_block_orders o LEFT JOIN pilot_block_terms t ON t.order_id=o.id WHERE o.user_id=?
        ORDER BY CASE WHEN o.status='pending' THEN 0 ELSE 1 END,o.rowid DESC LIMIT 100""", (user,))
    ledger = db.execute("""SELECT e.order_id,e.event,e.cash_delta,e.hold_delta,e.created,o.currency,o.symbol
        FROM pilot_block_events e JOIN pilot_block_orders o ON o.id=e.order_id
        WHERE o.user_id=? ORDER BY e.rowid DESC LIMIT 100""", (user,))
    reviews = controls.reviews_for(db, "block", user)
    return {"offers": offers, "available": available, "orders": [public(row, reviews.get(row["id"])) for row in orders],
            "ledger": [dict(row) for row in ledger]}


def event(db, identifier, kind, timestamp, *, cash=0, hold=0, actor=None):
    db.execute("INSERT INTO pilot_block_events VALUES (?,?,?,?,?,?)", (identifier, kind, cash, hold, timestamp, actor))


def create(db, user, offer_id, identifier, quantity, price, timestamp, available, *,
           legacy_enabled=True, participation_password=None):
    existing = db.execute("SELECT * FROM pilot_block_orders WHERE id=?", (identifier,)).fetchone()
    if existing:
        if (existing["user_id"], existing["offer_id"], existing["quantity"], existing["price"]) != (user, offer_id, quantity, price):
            raise HTTPException(409, "block_order_conflict")
        return public(existing, controls.review_status(db, "block", identifier))
    managed = controls.offer_for_application(db, "block", offer_id, user, timestamp,
                                             "block_offer_unavailable", "block_window_closed")
    if managed is None and not legacy_enabled:
        raise HTTPException(403, "stocks_only")
    offer = managed or OFFERS.get(offer_id)
    if not offer:
        raise HTTPException(404, "block_offer_unavailable")
    if managed and managed["participation_password_required"]:
        pilot_block_passwords.require(db, offer_id, user, participation_password, timestamp)
    if price != offer["price"]:
        raise HTTPException(409, "block_quote_changed")
    currency = MARKETS[offer["market"]]["currency"]
    if quantity < offer["lot"] or quantity > offer["max_quantity"] or quantity % offer["lot"]:
        raise HTTPException(422, "invalid_block_quantity")
    if managed and quantity > managed["remaining"]:
        raise HTTPException(409, "offer_capacity_exceeded")
    total = price * quantity
    if total > available[currency]:
        raise HTTPException(409, "insufficient_cash")
    db.execute("INSERT INTO pilot_block_orders VALUES (?,?,?,?,?,?,?,?,'pending',?,?,?)",
               (identifier, user, offer_id, offer["market"], offer["symbol"], currency, quantity, price,
                timestamp, managed["closes"] if managed else timestamp + CONFIRM_SECONDS, timestamp))
    if managed:
        controls.add_application(db, "block", identifier, managed, user, quantity, timestamp)
        if managed.get("holding_days"):
            db.execute("INSERT INTO pilot_block_terms(order_id,days) VALUES (?,?)", (identifier, managed["holding_days"]))
    event(db, identifier, "freeze", timestamp, hold=total)
    return public(db.execute("SELECT * FROM pilot_block_orders WHERE id=?", (identifier,)).fetchone(),
                  "pending" if managed else None)


def finish(db, row, status, kind, timestamp, *, actor=None, cancel_review=True):
    total = row["price"] * row["quantity"]
    review_status = controls.review_status(db, "block", row["id"])
    if status == "filled" and actor is None and review_status is not None:
        raise HTTPException(409, "block_review_required")
    db.execute("UPDATE pilot_block_orders SET status=?,updated=? WHERE id=?", (status, timestamp, row["id"]))
    event(db, row["id"], kind, timestamp, cash=-total if status=="filled" else 0, hold=-total, actor=actor)
    if cancel_review and kind in {"cancel", "reset"} and review_status is not None:
        controls.cancel_review(db, "block", row["id"], timestamp, actor)
        review_status = "cancelled"
    return public(row, review_status) | {"status": status, "updated": timestamp}


def require_self_confirm(db, order):
    if controls.review_status(db, "block", order["id"]) is not None:
        raise HTTPException(409, "block_review_required")


def review(db, identifier, approved, _allocated, actor, timestamp):
    from .pilot_trades import apply_fill

    row = db.execute("SELECT * FROM pilot_block_orders WHERE id=? AND status='pending'", (identifier,)).fetchone()
    if row is None:
        raise HTTPException(409, "offer_application_closed")
    if approved:
        total = row["price"] * row["quantity"]
        controls.require_cash(db, row["user_id"], row["market"], total)
        fill = dict(row) | {"route": "local", "side": "buy", "filled_qty": 0, "filled_cost": 0}
        apply_fill(db, fill, row["quantity"], total)
        finish(db, row, "filled", "fill", timestamp, actor=actor)
        db.execute("UPDATE pilot_block_terms SET locked_until=?+days*86400 WHERE order_id=?", (timestamp, identifier))
    else:
        finish(db, row, "cancelled", "cancel", timestamp, actor=actor, cancel_review=False)


def expire(db, timestamp, user=None):
    query = """SELECT * FROM pilot_block_orders o WHERE status='pending' AND expires<=?
        AND NOT EXISTS (SELECT 1 FROM pilot_offer_applications a WHERE a.kind='block' AND a.id=o.id)"""
    args = (timestamp,)
    if user is not None:
        query += " AND user_id=?"
        args += (user,)
    for row in db.execute(query, args).fetchall():
        finish(db, row, "expired", "expire", timestamp)


def find_order(db, user, identifier):
    order = db.execute("""SELECT o.*, a.status AS review_status FROM pilot_block_orders o
        LEFT JOIN pilot_offer_applications a ON a.kind='block' AND a.id=o.id
        WHERE o.id=? AND o.user_id=?""", (identifier, user)).fetchone()
    if order is None:
        raise HTTPException(404, "block_order_unavailable")
    return order


def reset(db, user, currency, actor, timestamp):
    expire(db, timestamp, user)
    db.execute("""UPDATE pilot_block_terms SET released=? WHERE released IS NULL AND locked_until>?
        AND order_id IN (SELECT id FROM pilot_block_orders WHERE user_id=? AND currency=?)""",
               (timestamp, timestamp, user, currency))
    for row in db.execute("""SELECT * FROM pilot_block_orders
        WHERE user_id=? AND currency=? AND status='pending'""", (user, currency)).fetchall():
        finish(db, row, "cancelled", "reset", timestamp, actor=actor)


def locked_shares(db, user, market, symbol, timestamp):
    return db.execute("""SELECT COALESCE(SUM(o.quantity),0) FROM pilot_block_terms t
        JOIN pilot_block_orders o ON o.id=t.order_id
        WHERE o.user_id=? AND o.market=? AND o.symbol=? AND o.status='filled'
        AND t.released IS NULL AND t.locked_until>?""", (user, market, symbol, timestamp)).fetchone()[0]

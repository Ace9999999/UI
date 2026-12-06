from fastapi import HTTPException

from . import pilot_offer_controls as controls
from .market import MARKET_FOR

OFFER_ID = "ipo-example"
WINDOW_SECONDS = 7 * 24 * 60 * 60
ALLOCATION_DELAY = 60
DELIVERY_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_ipo_stock_deliveries (
        subscription_id TEXT PRIMARY KEY REFERENCES pilot_ipo_subscriptions(id),
        market TEXT NOT NULL CHECK(market IN ('MX','RO','US')), symbol TEXT NOT NULL)""",
)
SUBSCRIPTIONS = """SELECT s.*,d.market,d.symbol FROM pilot_ipo_subscriptions s
    LEFT JOIN pilot_ipo_stock_deliveries d ON d.subscription_id=s.id"""


def seed(db, timestamp):
    closing = timestamp + WINDOW_SECONDS
    db.execute("""INSERT OR IGNORE INTO pilot_ipo_offers
        (id,title_es,title_ro,currency,price,supply,max_quantity,opens,closes,allocates)
        VALUES (?,'Emisor A','Emitent A','USD',1200,1000,1000,?,?,?)""",
               (OFFER_ID, timestamp, closing, closing + ALLOCATION_DELAY))


def reserved(db, user, currency):
    return db.execute("""SELECT COALESCE(SUM(price*quantity),0) FROM pilot_ipo_subscriptions
        WHERE user_id=? AND currency=? AND status='pending'""", (user, currency)).fetchone()[0]


def values(db, user):
    return dict(db.execute("""SELECT s.currency,SUM(s.price*s.allocated) FROM pilot_ipo_subscriptions s
        LEFT JOIN pilot_ipo_stock_deliveries d ON d.subscription_id=s.id
        WHERE s.user_id=? AND s.status='settled' AND d.subscription_id IS NULL GROUP BY s.currency""", (user,)))


def public(row, review_status=None):
    fields = ("id", "offer_id", "currency", "quantity", "price", "allocated", "status", "created", "updated")
    result = {key: row[key] for key in fields} | {"requested_amount": row["quantity"] * row["price"],
                                                 "paid": row["allocated"] * row["price"]}
    if review_status is not None:
        result.update(review_required=True, review_status=review_status)
    if row["status"] == "settled" and "symbol" in row.keys() and row["symbol"]:
        result.update(market=row["market"], symbol=row["symbol"])
    return result


def state(db, user, available, timestamp, *, legacy_enabled=True):
    sql = """SELECT * FROM pilot_ipo_offers o WHERE NOT EXISTS (
        SELECT 1 FROM pilot_offer_controls c WHERE c.kind='ipo' AND c.id=o.id) ORDER BY opens DESC,id"""
    offers = controls.visible_offers(db, "ipo", user, timestamp)
    if legacy_enabled:
        offers += [{**dict(row), "title": {"es-MX": row["title_es"], "ro-RO": row["title_ro"]},
                    "open": row["opens"] <= timestamp < row["closes"] and row["settled_at"] is None}
                   for row in db.execute(sql)]
    rows = db.execute(SUBSCRIPTIONS + " WHERE s.user_id=? ORDER BY s.rowid DESC LIMIT 100", (user,))
    ledger = db.execute("""SELECT e.subscription_id,e.event,e.cash_delta,e.hold_delta,e.shares_delta,e.created,s.currency,s.offer_id
        FROM pilot_ipo_events e JOIN pilot_ipo_subscriptions s ON s.id=e.subscription_id
        WHERE s.user_id=? ORDER BY e.rowid DESC LIMIT 100""", (user,))
    reviews = controls.reviews_for(db, "ipo", user)
    return {"offers": offers, "offer_titles": controls.applied_offer_titles(db, "ipo", user), "available": available,
            "subscriptions": [public(row, reviews.get(row["id"])) for row in rows],
            "ledger": [dict(row) for row in ledger]}


def event(db, identifier, kind, timestamp, *, cash=0, hold=0, shares=0, actor=None):
    db.execute("INSERT INTO pilot_ipo_events VALUES (?,?,?,?,?,?,?)",
               (identifier, kind, cash, hold, shares, timestamp, actor))


def subscribe(db, user, offer_id, identifier, quantity, price, timestamp, available, *, legacy_enabled=True):
    existing = db.execute(SUBSCRIPTIONS + " WHERE s.id=?", (identifier,)).fetchone()
    if existing:
        if (existing["user_id"], existing["offer_id"], existing["quantity"], existing["price"]) != (user, offer_id, quantity, price):
            raise HTTPException(409, "ipo_conflict")
        return public(existing, controls.review_status(db, "ipo", identifier))
    managed = controls.offer_for_application(db, "ipo", offer_id, user, timestamp,
                                             "ipo_unavailable", "ipo_window_closed")
    if managed is None and not legacy_enabled:
        raise HTTPException(403, "stocks_only")
    offer = db.execute("SELECT * FROM pilot_ipo_offers WHERE id=?", (offer_id,)).fetchone()
    if offer is None:
        raise HTTPException(404, "ipo_unavailable")
    if offer["settled_at"] is not None or not offer["opens"] <= timestamp < offer["closes"]:
        raise HTTPException(409, "ipo_window_closed")
    if price != offer["price"]:
        raise HTTPException(409, "ipo_price_changed")
    if not 1 <= quantity <= offer["max_quantity"]:
        raise HTTPException(422, "invalid_ipo_quantity")
    if managed and managed["remaining"] < 1:
        raise HTTPException(409, "offer_capacity_exceeded")
    active = db.execute("""SELECT 1 FROM pilot_ipo_subscriptions WHERE offer_id=? AND user_id=?
        AND status IN ('pending','settled')""", (offer_id, user)).fetchone()
    if active:
        raise HTTPException(409, "ipo_already_subscribed")
    total, currency = price * quantity, offer["currency"]
    if total > available[currency]:
        raise HTTPException(409, "insufficient_cash")
    db.execute("""INSERT INTO pilot_ipo_subscriptions
        (id,offer_id,user_id,currency,quantity,price,status,created,updated) VALUES (?,?,?,?,?,?,'pending',?,?)""",
               (identifier, offer_id, user, currency, quantity, price, timestamp, timestamp))
    if managed:
        controls.add_application(db, "ipo", identifier, managed, user, quantity, timestamp)
    event(db, identifier, "freeze", timestamp, hold=total)
    return public(db.execute("SELECT * FROM pilot_ipo_subscriptions WHERE id=?", (identifier,)).fetchone(),
                  "pending" if managed else None)


def allocate(rows, capacity):
    demand = sum(row["quantity"] for row in rows)
    if demand <= capacity:
        return [row["quantity"] for row in rows]
    quotas = [divmod(row["quantity"] * capacity, demand) for row in rows]
    shares = [whole for whole, _ in quotas]
    # Rows are already in submission order, which breaks ties between equal remainders.
    priority = sorted(range(len(rows)), key=lambda index: -quotas[index][1])
    for index in priority[:capacity - sum(shares)]:
        shares[index] += 1
    return shares


def settle_subscription(db, row, shares, timestamp, actor=None):
    paid = row["price"] * shares
    released = row["price"] * (row["quantity"] - shares)
    if paid:
        market = MARKET_FOR[row["currency"]]
        if actor is not None:
            controls.require_cash(db, row["user_id"], market, paid)
        offer = controls.offer_row(db, "ipo", row["offer_id"])
        symbol = controls.offer_item(offer).get("symbol") if offer else None
        if symbol:
            from .pilot_trades import apply_fill

            fill = {"user_id": row["user_id"], "route": "local", "market": market, "symbol": symbol,
                    "filled_qty": 0, "filled_cost": 0, "side": "buy"}
            apply_fill(db, fill, shares, paid)
            db.execute("INSERT INTO pilot_ipo_stock_deliveries VALUES (?,?,?)", (row["id"], market, symbol))
        else:
            db.execute("UPDATE pilot_wallets SET cash=cash-? WHERE user_id=? AND route='local' AND market=?",
                       (paid, row["user_id"], market))
    db.execute("UPDATE pilot_ipo_subscriptions SET status='settled',allocated=?,updated=? WHERE id=?",
               (shares, timestamp, row["id"]))
    event(db, row["id"], "allocate", timestamp, cash=-paid, hold=-paid, shares=shares, actor=actor)
    if released:
        event(db, row["id"], "release", timestamp, hold=-released, actor=actor)


def settle(db, timestamp):
    offers = db.execute("""SELECT * FROM pilot_ipo_offers o WHERE settled_at IS NULL AND allocates<=?
        AND NOT EXISTS (SELECT 1 FROM pilot_offer_controls c WHERE c.kind='ipo' AND c.id=o.id)""",
                        (timestamp,)).fetchall()
    for offer in offers:
        rows = db.execute("""SELECT * FROM pilot_ipo_subscriptions WHERE offer_id=? AND status='pending'
            ORDER BY created,rowid""", (offer["id"],)).fetchall()
        for row, shares in zip(rows, allocate(rows, offer["supply"]), strict=True):
            settle_subscription(db, row, shares, timestamp)
        db.execute("UPDATE pilot_ipo_offers SET settled_at=? WHERE id=?", (timestamp, offer["id"]))


def release(db, row, timestamp, actor=None):
    db.execute("UPDATE pilot_ipo_subscriptions SET status='reset',updated=? WHERE id=?", (timestamp, row["id"]))
    event(db, row["id"], "release", timestamp, hold=-(row["price"] * row["quantity"]), actor=actor)


def review(db, identifier, approved, allocated, actor, timestamp):
    row = db.execute("SELECT * FROM pilot_ipo_subscriptions WHERE id=? AND status='pending'", (identifier,)).fetchone()
    if row is None:
        raise HTTPException(409, "offer_application_closed")
    if approved:
        settle_subscription(db, row, allocated, timestamp, actor)
    else:
        release(db, row, timestamp, actor)


def cancel(db, user, identifier, timestamp):
    row = db.execute("SELECT * FROM pilot_ipo_subscriptions WHERE user_id=? AND id=?", (user, identifier)).fetchone()
    if row is None:
        raise HTTPException(404, "ipo_subscription_unavailable")
    review_status = controls.review_status(db, "ipo", identifier)
    if review_status == "cancelled":
        return public(row, review_status)
    if review_status != "pending" or row["status"] != "pending":
        raise HTTPException(409, "ipo_subscription_closed")
    release(db, row, timestamp)
    controls.cancel_review(db, "ipo", identifier, timestamp)
    return public(db.execute("SELECT * FROM pilot_ipo_subscriptions WHERE id=?", (identifier,)).fetchone(), "cancelled")


def reset(db, user, currency, actor, timestamp):
    rows = db.execute("""SELECT * FROM pilot_ipo_subscriptions
        WHERE user_id=? AND currency=? AND status IN ('pending','settled')""", (user, currency)).fetchall()
    for row in rows:
        db.execute("UPDATE pilot_ipo_subscriptions SET status='reset',updated=? WHERE id=?", (timestamp, row["id"]))
        pending = row["status"] == "pending"
        event(db, row["id"], "reset", timestamp, hold=-(row["quantity"] * row["price"]) if pending else 0,
              shares=-row["allocated"], actor=actor)
        if pending:
            controls.cancel_review(db, "ipo", row["id"], timestamp, actor)

from fastapi import HTTPException

from . import pilot_offer_controls as controls
from .pilot_fx import MARKET_FOR
from .pilot_store import now

UNIT_SCALE = controls.FUND_UNIT_SCALE
CATALOG = {"diversified": {"id": "diversified", "title": {"es-MX": "Cartera diversificada", "ro-RO": "Portofoliu diversificat"},
                           "currency": "MXN", "min_amount": 10_000, "max_amount": 1_000_000,
                           "nav": 1_000, "confirm_seconds": 60}}


def reserved(db, user, currency):
    return db.execute("""SELECT COALESCE(SUM(amount),0) FROM pilot_fund_subscriptions
        WHERE user_id=? AND currency=? AND status='pending'""", (user, currency)).fetchone()[0]


def values(db, user):
    return dict(db.execute("""SELECT s.currency,SUM(s.amount - COALESCE((SELECT SUM(r.cash)
        FROM pilot_fund_redemptions r WHERE r.subscription_id=s.id),0)) FROM pilot_fund_subscriptions s
        WHERE s.user_id=? AND s.status='confirmed' AND NOT EXISTS (
            SELECT 1 FROM pilot_fund_terms t WHERE t.subscription_id=s.id AND t.matured IS NOT NULL)
        GROUP BY s.currency""", (user,)))


def subscriptions(db, user, limit=-1):
    return db.execute("""SELECT s.*,t.days AS term_days,t.profit AS term_profit,t.due AS term_due,t.matured AS term_matured,
        CASE WHEN s.status='confirmed' AND t.matured IS NULL THEN s.units-COALESCE((
        SELECT SUM(r.units) FROM pilot_fund_redemptions r WHERE r.subscription_id=s.id),0)
        ELSE 0 END AS remaining_units FROM pilot_fund_subscriptions s
        LEFT JOIN pilot_fund_terms t ON t.subscription_id=s.id WHERE s.user_id=?
        ORDER BY CASE WHEN s.status='pending' THEN 0 ELSE 1 END,s.rowid DESC LIMIT ?""", (user, limit))


def public(subscription, review_status=None):
    result = {key: subscription[key] for key in ("id", "fund_id", "currency", "amount", "nav", "units", "status",
                                                "created", "confirm_at", "updated")}
    if review_status is not None:
        result.update(review_required=True, review_status=review_status, confirm_at=None)
    if "remaining_units" in subscription.keys():
        result["remaining_units"] = subscription["remaining_units"]
    if "term_days" in subscription.keys() and subscription["term_days"] is not None:
        result["term"] = {key: subscription[f"term_{key}"] for key in ("days", "profit", "due", "matured")}
    return result


def state(db, user, available, timestamp=None, *, legacy_enabled=True):
    timestamp = now() if timestamp is None else timestamp
    records = subscriptions(db, user).fetchall()
    events = db.execute("""WITH events(subscription_id,event,cash_delta,hold_delta,units_delta,created,currency,id,
        redemption,sequence) AS (SELECT e.subscription_id,e.event,e.cash_delta,e.hold_delta,e.units_delta,e.created,s.currency,
        (s.id || ':' || e.event),0,e.rowid
        FROM pilot_fund_events e JOIN pilot_fund_subscriptions s ON s.id=e.subscription_id
        WHERE s.user_id=? UNION ALL SELECT s.id,'redeem',r.cash,0,-r.units,r.created,s.currency,r.id,1,r.rowid
        FROM pilot_fund_redemptions r JOIN pilot_fund_subscriptions s ON s.id=r.subscription_id
        WHERE s.user_id=? UNION ALL
        SELECT s.id,'mature',s.amount+t.profit,0,-s.units,t.matured,s.currency,s.id || ':mature',1,t.rowid
        FROM pilot_fund_terms t JOIN pilot_fund_subscriptions s ON s.id=t.subscription_id
        WHERE s.user_id=? AND t.matured IS NOT NULL)
        SELECT subscription_id,event,cash_delta,hold_delta,units_delta,created,currency,id FROM events
        ORDER BY created DESC,redemption DESC,sequence DESC LIMIT 100""", (user, user, user))
    reviews = controls.reviews_for(db, "fund", user)
    products = controls.visible_offers(db, "fund", user, timestamp)
    if legacy_enabled:
        products += CATALOG.values()
    titles = {key: item["title"] for key, item in CATALOG.items()} | controls.applied_offer_titles(db, "fund", user)
    return {"products": products, "offer_titles": titles, "unit_scale": UNIT_SCALE, "available": available,
            "subscriptions": [public(row, reviews.get(row["id"])) for row in records], "ledger": [dict(row) for row in events]}


def event(db, identifier, kind, timestamp, *, cash=0, hold=0, units=0, actor=None):
    db.execute("INSERT INTO pilot_fund_events VALUES (?,?,?,?,?,?,?)", (identifier, kind, cash, hold, units, timestamp, actor))


def subscribe(db, user, fund_id, identifier, amount, timestamp, available, *, legacy_enabled=True, tier=None):
    existing = db.execute("SELECT * FROM pilot_fund_subscriptions WHERE id=?", (identifier,)).fetchone()
    if existing:
        prior = db.execute("SELECT tier FROM pilot_fund_terms WHERE subscription_id=?", (identifier,)).fetchone()
        if (existing["user_id"], existing["fund_id"], existing["amount"], prior["tier"] if prior else None) != (
                user, fund_id, amount, tier):
            raise HTTPException(409, "subscription_conflict")
        return public(existing, controls.review_status(db, "fund", identifier))
    managed = controls.offer_for_application(db, "fund", fund_id, user, timestamp,
                                             "fund_unavailable", "fund_window_closed")
    if managed is None and not legacy_enabled:
        raise HTTPException(403, "stocks_only")
    product = managed or CATALOG.get(fund_id)
    if product is None:
        raise HTTPException(404, "fund_unavailable")
    tiers = product.get("tiers", [])
    if ((tiers and (tier is None or tier >= len(tiers) or amount != tiers[tier]["principal"]))
            or (not tiers and tier is not None)):
        raise HTTPException(422, "invalid_fund_tier")
    currency, nav = product["currency"], product["nav"]
    units, remainder = divmod(amount * UNIT_SCALE, nav)
    if not product["min_amount"] <= amount <= product["max_amount"] or remainder or not units:
        raise HTTPException(422, "invalid_fund_amount")
    if managed and amount > managed["remaining"]:
        raise HTTPException(409, "offer_capacity_exceeded")
    if amount > available[currency]:
        raise HTTPException(409, "insufficient_cash")
    confirm_at = managed["closes"] if managed else timestamp + product["confirm_seconds"]
    db.execute("""INSERT INTO pilot_fund_subscriptions VALUES (?,?,?,?,?,?,?,'pending',?,?,?)""",
               (identifier, user, fund_id, currency, amount, nav, units, timestamp, confirm_at, timestamp))
    if managed:
        controls.add_application(db, "fund", identifier, managed, user, amount, timestamp)
    if tiers:
        terms = tiers[tier]
        profit = (amount * terms["profit_bps"] + 5000) // 10000
        db.execute("INSERT INTO pilot_fund_terms(subscription_id,tier,days,profit) VALUES (?,?,?,?)",
                   (identifier, tier, terms["days"], profit))
    event(db, identifier, "freeze", timestamp, hold=amount)
    return public(db.execute("SELECT * FROM pilot_fund_subscriptions WHERE id=?", (identifier,)).fetchone(),
                  "pending" if managed else None)


def confirm(db, row, timestamp, actor=None):
    market = MARKET_FOR[row["currency"]]
    if actor is not None:
        controls.require_cash(db, row["user_id"], market, row["amount"])
    db.execute("UPDATE pilot_wallets SET cash=cash-? WHERE user_id=? AND route='local' AND market=?",
               (row["amount"], row["user_id"], market))
    db.execute("UPDATE pilot_fund_subscriptions SET status='confirmed',updated=? WHERE id=?", (timestamp, row["id"]))
    db.execute("UPDATE pilot_fund_terms SET due=?+days*86400 WHERE subscription_id=?", (timestamp, row["id"]))
    event(db, row["id"], "confirm", timestamp, cash=-row["amount"], hold=-row["amount"], units=row["units"], actor=actor)


def settle(db, timestamp, user=None):
    query = """SELECT * FROM pilot_fund_subscriptions s WHERE status='pending' AND confirm_at<=?
        AND NOT EXISTS (SELECT 1 FROM pilot_offer_applications a WHERE a.kind='fund' AND a.id=s.id)"""
    args = (timestamp,)
    if user is not None:
        query += " AND user_id=?"
        args += (user,)
    for row in db.execute(query + " ORDER BY confirm_at,rowid", args).fetchall():
        confirm(db, row, timestamp)
    settle_maturities(db, timestamp, user)


def settle_maturities(db, timestamp, user):
    rows = db.execute("""SELECT s.id,s.user_id,s.currency,s.amount,t.profit FROM pilot_fund_terms t
        JOIN pilot_fund_subscriptions s ON s.id=t.subscription_id WHERE t.matured IS NULL AND t.due<=?
        AND s.status='confirmed' AND (? IS NULL OR s.user_id=?) ORDER BY t.due,s.id""", (timestamp, user, user)).fetchall()
    for row in rows:
        cash = row["amount"] + row["profit"]
        updated = db.execute("UPDATE pilot_wallets SET cash=cash+? WHERE user_id=? AND market=? AND route='local'",
                             (cash, row["user_id"], MARKET_FOR[row["currency"]]))
        if updated.rowcount != 1:
            raise HTTPException(409, "fund_wallet_unavailable")
        db.execute("UPDATE pilot_fund_terms SET matured=? WHERE subscription_id=?", (timestamp, row["id"]))


def release(db, row, timestamp, actor=None):
    db.execute("UPDATE pilot_fund_subscriptions SET status='cancelled',updated=? WHERE id=?", (timestamp, row["id"]))
    event(db, row["id"], "cancel", timestamp, hold=-row["amount"], actor=actor)


def review(db, identifier, approved, _allocated, actor, timestamp):
    row = db.execute("SELECT * FROM pilot_fund_subscriptions WHERE id=? AND status='pending'", (identifier,)).fetchone()
    if row is None:
        raise HTTPException(409, "offer_application_closed")
    if approved:
        confirm(db, row, timestamp, actor)
    else:
        release(db, row, timestamp, actor)


def cancel(db, user, identifier, timestamp):
    row = db.execute("SELECT * FROM pilot_fund_subscriptions WHERE id=? AND user_id=?", (identifier, user)).fetchone()
    if row is None:
        raise HTTPException(404, "subscription_unavailable")
    review = controls.review_status(db, "fund", identifier)
    if row["status"] == "cancelled":
        return public(row, review)
    if row["status"] != "pending" or (review is None and row["confirm_at"] <= timestamp):
        raise HTTPException(409, "subscription_closed")
    release(db, row, timestamp)
    if review is not None:
        controls.cancel_review(db, "fund", identifier, timestamp)
    return public(db.execute("SELECT * FROM pilot_fund_subscriptions WHERE id=?", (identifier,)).fetchone(),
                  "cancelled" if review is not None else None)


def redeem(db, user, subscription, identifier, units, timestamp):
    row = db.execute("SELECT * FROM pilot_fund_subscriptions WHERE id=? AND user_id=?", (subscription, user)).fetchone()
    if row is None:
        raise HTTPException(404, "subscription_unavailable")
    existing = db.execute("SELECT * FROM pilot_fund_redemptions WHERE id=?", (identifier,)).fetchone()
    if existing:
        if (existing["subscription_id"], existing["units"]) != (subscription, units):
            raise HTTPException(409, "redemption_conflict")
        return dict(existing)
    if db.execute("SELECT 1 FROM pilot_fund_terms WHERE subscription_id=?", (subscription,)).fetchone():
        raise HTTPException(409, "fund_term_locked")
    redeemed, credited = db.execute("""SELECT COALESCE(SUM(units),0),COALESCE(SUM(cash),0)
        FROM pilot_fund_redemptions WHERE subscription_id=?""", (subscription,)).fetchone()
    if row["status"] != "confirmed" or units > row["units"] - redeemed:
        raise HTTPException(409, "insufficient_fund_units")
    # Round from the cumulative amount so splitting cannot create or lose cents.
    cash = (redeemed + units) * row["nav"] // UNIT_SCALE - credited
    if cash < 1:
        raise HTTPException(422, "redemption_below_minimum")
    updated = db.execute("UPDATE pilot_wallets SET cash=cash+? WHERE user_id=? AND market=? AND route='local'",
                         (cash, user, MARKET_FOR[row["currency"]]))
    if updated.rowcount != 1:
        raise HTTPException(409, "fund_wallet_unavailable")
    db.execute("INSERT INTO pilot_fund_redemptions VALUES (?,?,?,?,?)", (identifier, subscription, units, cash, timestamp))
    return {"id": identifier, "subscription_id": subscription, "units": units, "cash": cash, "created": timestamp}


def reset(db, user, currency, actor, timestamp):
    rows = [row for row in subscriptions(db, user) if row["currency"] == currency and row["status"] in ("pending","confirmed")]
    for row in rows:
        db.execute("UPDATE pilot_fund_subscriptions SET status='reset',updated=? WHERE id=?", (timestamp, row["id"]))
        pending = row["status"] == "pending"
        event(db, row["id"], "reset", timestamp, hold=-row["amount"] if pending else 0,
              units=-row["remaining_units"], actor=actor)
        if pending:
            controls.cancel_review(db, "fund", row["id"], timestamp, actor)

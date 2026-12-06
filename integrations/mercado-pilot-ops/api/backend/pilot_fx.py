"""Order-bound funding for local simulated stock buys. All amounts are minor units."""
import json
import os
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from uuid import uuid4

from fastapi import HTTPException

from .market import MARKET_FOR, MARKETS
from .pilot_data import _zone, data, local_market
from .pilot_store import now

FUNDING_ORDER = ("USD", "MXN", "RON")


def enabled():
    return os.environ.get("PILOT_AUTO_FX") == "1"


def transfer_units(amount, from_currency, to_currency, rates, rounding):
    return int((Decimal(amount) * rates[to_currency] / rates[from_currency]).to_integral_value(rounding=rounding))


def plan_funding(total, target, available, rates):
    direct = min(total, available[target])
    remaining = total - direct
    legs = [{"currency": target, "reserved": direct, "target_budget": direct}] if direct else []
    if not remaining:
        return legs
    if rates is None:
        raise HTTPException(409, "fx_rate_unavailable")
    others = [currency for currency in FUNDING_ORDER if currency != target and available[currency]]
    single = next((currency for currency in others
                   if transfer_units(remaining, target, currency, rates, ROUND_CEILING) <= available[currency]), None)
    for currency in [single] if single else others:
        target_budget = min(remaining, transfer_units(available[currency], currency, target, rates, ROUND_FLOOR))
        if target_budget:
            reserved = transfer_units(target_budget, target, currency, rates, ROUND_CEILING)
            legs.append({"currency": currency, "reserved": reserved, "target_budget": target_budget})
            remaining -= target_budget
        if not remaining:
            return legs
    raise HTTPException(409, "insufficient_cash")


def day_expiry(market, asset, timestamp):
    if local_market(market):
        end = asset.get("session_end")
        if not isinstance(end, int) or not asset.get("session_start", end) <= timestamp < end:
            raise HTTPException(409, "quote_unavailable")
        return end
    zone = _zone(market)
    tomorrow = datetime.fromtimestamp(timestamp, zone).date() + timedelta(days=1)
    return int(datetime.combine(tomorrow, time.min, zone).timestamp())


def fingerprint(payload):
    return json.dumps(payload.model_dump(mode="json", exclude={"funding_quote_id"}), sort_keys=True)


def create_quote(db, user, payload, asset, price, available, timestamp, session_end=None):
    expires = timestamp + 30
    day_end = (session_end or day_expiry(payload.market, asset, timestamp)) if payload.kind == "limit" else None
    if session_end or day_end:
        expires = min(expires, session_end or day_end)
    target = MARKETS[payload.market]["currency"]
    total = payload.quantity * price
    rates, source, asof = data.fx()
    plan = plan_funding(total, target, available, rates if source == "ecb" else None)
    if all(leg["currency"] == target for leg in plan):
        rates, source, asof = {}, None, None
    rate_snapshot = {currency: str(rate) for currency, rate in rates.items()}
    quote = str(uuid4())
    db.execute("DELETE FROM pilot_fx_quotes WHERE used_order IS NULL AND expires<=?", (timestamp,))
    db.execute("""INSERT INTO pilot_fx_quotes
        (id,user_id,order_id,fingerprint,total,plan,rates,rate_source,rate_date,created,expires,order_expires)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
               (quote, user, str(payload.id), fingerprint(payload), total, json.dumps(plan),
                json.dumps(rate_snapshot), source, asof, timestamp, expires, day_end))
    return {"quote_id": quote, "target_currency": target, "total": total, "price": price,
            "quoted_at": timestamp, "expires_at": expires, "order_expires_at": day_end, "legs": plan,
            "rates": rate_snapshot, "rate_source": source, "rate_date": asof}


def checked_quote(db, user, payload, price, available, timestamp):
    quote = db.execute("SELECT * FROM pilot_fx_quotes WHERE id=? AND user_id=?",
                       (str(payload.funding_quote_id), user)).fetchone()
    if not quote or quote["used_order"] or quote["expires"] <= timestamp or quote["fingerprint"] != fingerprint(payload):
        raise HTTPException(409, "funding_quote_invalid")
    legs = json.loads(quote["plan"])
    if price * payload.quantity > quote["total"] or any(leg["reserved"] > available[leg["currency"]] for leg in legs):
        raise HTTPException(409, "funding_quote_changed")
    return quote, legs


def audit(db, order, kind, entries, *, actor=None, fill_quantity=None):
    key = f"{order['id']}:{kind}"
    if fill_quantity is not None:
        key += f":{fill_quantity}"
    event = db.execute("""INSERT INTO pilot_ledger_events (event_key,user_id,order_id,kind,created,actor)
        VALUES (?,?,?,?,?,?)""", (key, order["user_id"], order["id"], kind, now(), actor)).lastrowid
    db.executemany("""INSERT INTO pilot_ledger_entries (event_id,line,currency,cash_delta,hold_delta,component)
        VALUES (?,?,?,?,?,?)""",
                   [(event, i, *entry) for i, entry in enumerate(entries)])


def freeze(db, order, quote, legs):
    db.execute("UPDATE pilot_fx_quotes SET used_order=? WHERE id=?", (order["id"], quote["id"]))
    db.execute("INSERT INTO pilot_order_funding VALUES (?,?,?,?)",
               (order["id"], quote["id"], quote["order_expires"], MARKETS[order["market"]]["currency"]))
    db.executemany("""INSERT INTO pilot_order_funding_legs
        (order_id,priority,currency,reserved,target_budget) VALUES (?,?,?,?,?)""",
                   [(order["id"], i, leg["currency"], leg["reserved"], leg["target_budget"])
                    for i, leg in enumerate(legs)])
    audit(db, order, "freeze", [(leg["currency"], 0, leg["reserved"], "reservation") for leg in legs])


def funding_legs(db, order_id):
    return db.execute("SELECT * FROM pilot_order_funding_legs WHERE order_id=? ORDER BY priority", (order_id,)).fetchall()


def release(db, order, kind, *, actor=None):
    entries = []
    for leg in funding_legs(db, order["id"]):
        remaining = leg["reserved"] - leg["spent"] - leg["released"]
        if remaining:
            db.execute("UPDATE pilot_order_funding_legs SET released=released+? WHERE order_id=? AND currency=?",
                       (remaining, order["id"], leg["currency"]))
            entries.append((leg["currency"], 0, -remaining, "reservation"))
    if entries:
        audit(db, order, kind, entries, actor=actor)


def book_fx(db, order, cost, quantity):
    funding = db.execute("""SELECT f.target,q.rates FROM pilot_order_funding f
        JOIN pilot_fx_quotes q ON q.id=f.quote_id WHERE f.order_id=?""", (order["id"],)).fetchone()
    if funding is None:
        return
    target = funding["target"]
    rates = {name: Decimal(value) for name, value in json.loads(funding["rates"]).items()}
    remaining, converted, entries = cost, 0, []
    previous = order["filled_cost"]
    for leg in funding_legs(db, order["id"]):
        currency = leg["currency"]
        units = min(remaining, leg["target_budget"])
        previous_units = min(previous, leg["target_budget"])
        spent = (units if currency == target or units == 0 else
                 transfer_units(units, target, currency, rates, ROUND_CEILING))
        delta = spent - leg["spent"]
        if spent > leg["reserved"] or delta < 0 or leg["released"]:
            raise RuntimeError("Invalid stock funding reservation")
        db.execute("UPDATE pilot_order_funding_legs SET spent=? WHERE order_id=? AND currency=?",
                   (spent, order["id"], currency))
        if delta:
            entries.append((currency, -delta if currency != target else 0, -delta,
                            "fx_source" if currency != target else "trade_reservation"))
        if currency != target and delta:
            db.execute("UPDATE pilot_wallets SET cash=cash-? WHERE user_id=? AND route='local' AND market=?",
                       (delta, order["user_id"], MARKET_FOR[currency]))
        if currency != target:
            converted += units - previous_units
        remaining -= units
        previous -= previous_units
    if remaining:
        raise RuntimeError("Stock funding did not cover fill")
    if converted:
        db.execute("UPDATE pilot_wallets SET cash=cash+? WHERE user_id=? AND route='local' AND market=?",
                   (converted, order["user_id"], order["market"]))
        entries.append((target, converted, 0, "fx_target"))
    entries.append((target, -(cost - order["filled_cost"]), 0, "trade"))
    audit(db, order, "fill", entries, fill_quantity=quantity)


def order_funding(db, order):
    funding = db.execute("""SELECT f.target,f.expires,q.rate_source,q.rate_date,q.rates
        FROM pilot_order_funding f JOIN pilot_fx_quotes q ON q.id=f.quote_id WHERE f.order_id=?""",
                         (order["id"],)).fetchone()
    if funding is None:
        return None
    ledger = db.execute("""SELECT e.kind,e.created,l.currency,l.cash_delta,l.hold_delta,l.component
        FROM pilot_ledger_events e JOIN pilot_ledger_entries l ON l.event_id=e.id
        WHERE e.order_id=? ORDER BY e.id,l.line""", (order["id"],))
    return dict(funding) | {"rates": json.loads(funding["rates"]),
                            "legs": [dict(leg) for leg in funding_legs(db, order["id"])],
                            "ledger": [dict(row) for row in ledger]}

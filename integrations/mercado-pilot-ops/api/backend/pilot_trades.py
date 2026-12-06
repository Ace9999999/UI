import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from random import Random
from uuid import UUID

from fastapi import HTTPException

from .market import MARKETS
from . import pilot_blocks, pilot_funds, pilot_fx, pilot_ipo, pilot_session, pilot_stock_controls
from .paper import BrokerError, price_units
from .pilot_data import data, local_market, market_source
from .pilot_twelve import SOURCE as TWELVE_DATA
from .pilot_store import now, store

LIVE_STATES = ("pending", "submitting", "working", "partial", "cancel_pending", "unconfirmed")
TERMINAL = ("filled", "cancelled", "expired", "rejected")
FILLED_STATUS = {"filled": "filled", "partially_filled": "partial", "pending_cancel": "cancel_pending",
                 "canceled": "cancelled", "expired": "expired", "rejected": "rejected"}
MARKET_CURRENCY = {market: meta["currency"] for market, meta in MARKETS.items()}
RESERVE_STATES = ",".join("?" for _ in LIVE_STATES)


def replay(market, timestamp=None, *, db=None):
    if timestamp is None:
        timestamp = now()
    if db is None:
        with store() as reader:
            assets = pilot_stock_controls.stocks(reader, market)
    else:
        assets = pilot_stock_controls.stocks(db, market)
    for asset in assets:
        if local_market(market):
            if asset.get("operator_added"):
                asset.update(price=None, bid=None, ask=None, match_price=None, asof=None, stale=True, source="disabled")
            else:
                asset.update(data.quote(market, asset["symbol"], timestamp))
            continue
        radius = max(1, int(asset["price"] * 0.0022))
        movement = Random(f"pilot:{market}:{asset['symbol']}:{timestamp // 4}").randint(-radius, radius)
        for key in ("price", "ask", "bid", "change"):
            asset[key] += movement
        asset["bid"] = max(1, asset["bid"])
        asset.update(source="demo_replay", asof=timestamp, stale=False)
    return assets


def find_quote(market, symbol):
    for asset in replay(market):
        if asset["symbol"] == symbol:
            return asset
    raise HTTPException(404, "invalid_order")


def _exit_symbols(db, user, market):
    rows = db.execute(f"""SELECT symbol FROM pilot_positions WHERE user_id=? AND market=? AND quantity>0
        UNION SELECT symbol FROM pilot_orders
        WHERE user_id=? AND market=? AND archived=0 AND status IN ({RESERVE_STATES})""",
                      (user, market, user, market, *LIVE_STATES))
    return {row["symbol"] for row in rows}


def filter_stock_catalog(db, user, market, assets):
    statuses = pilot_stock_controls.market_statuses(db, market)
    exit_symbols = _exit_symbols(db, user, market) if "delisted" in statuses.values() else set()
    listed, exits = [], []
    for asset in assets:
        symbol = asset["symbol"]
        status = statuses.get(symbol, "listed")
        item = {**asset, "listing_status": status, "buy_enabled": status == "listed"}
        if status != "delisted":
            listed.append(item)
        elif symbol in exit_symbols:
            exits.append(item)
    return listed, exits


def require_chart_access(db, user, market, symbol):
    if pilot_stock_controls.status_for(db, market, symbol) == "delisted" and symbol not in _exit_symbols(db, user, market):
        raise HTTPException(404, "stock_delisted")


def convert(cents, origin, destination, rates):
    return int((Decimal(cents) / rates[origin] * rates[destination]).to_integral_value(rounding=ROUND_HALF_UP))


def match_price(asset, side):
    if "match_price" in asset:
        return asset["match_price"]
    return asset["ask"] if side == "buy" else asset["bid"]


def wallet(db, user, route, market):
    return db.execute("SELECT * FROM pilot_wallets WHERE user_id=? AND route=? AND market=?",
                      (user, route, market)).fetchone()


def order_row(db, user, identifier, *, include_archived=False):
    order = db.execute("SELECT * FROM pilot_orders WHERE user_id=? AND id=? AND (? OR archived=0)",
                       (user, identifier, include_archived)).fetchone()
    if not order:
        raise HTTPException(404, "invalid_order")
    return order


def cancel_local_order(db, order, timestamp, *, actor=None):
    if order["status"] in ("cancelled", "cancel_pending"):
        return order
    if order["status"] in TERMINAL:
        raise HTTPException(409, "already_done")
    pilot_fx.release(db, order, "cancel", actor=actor)
    db.execute("UPDATE pilot_orders SET status='cancelled',updated=? WHERE id=?", (timestamp, order["id"]))
    return order_row(db, order["user_id"], order["id"])


def reserved_cash(db, user, route, market):
    legacy = db.execute(f"""SELECT COALESCE(SUM((quantity - filled_qty) * reserved_price), 0) FROM pilot_orders o
        WHERE user_id=? AND route=? AND market=? AND archived=0 AND side='buy' AND status IN ({RESERVE_STATES})
        AND NOT EXISTS (SELECT 1 FROM pilot_order_funding f WHERE f.order_id=o.id)""",
                        (user, route, market, *LIVE_STATES)).fetchone()[0]
    if route != "local":
        return legacy
    funded = db.execute(f"""SELECT COALESCE(SUM(l.reserved-l.spent-l.released),0)
        FROM pilot_order_funding_legs l JOIN pilot_orders o ON o.id=l.order_id
        WHERE o.user_id=? AND o.route='local' AND o.archived=0 AND l.currency=? AND o.status IN ({RESERVE_STATES})""",
                        (user, MARKET_CURRENCY[market], *LIVE_STATES)).fetchone()[0]
    currency = MARKET_CURRENCY[market]
    withdrawals = db.execute("""SELECT COALESCE(SUM(amount),0) FROM pilot_customer_requests
        WHERE user_id=? AND kind='withdrawal' AND status='pending' AND currency=?""",
                             (user, currency)).fetchone()[0]
    return (legacy + funded + pilot_funds.reserved(db, user, currency) + pilot_blocks.reserved(db, user, currency)
            + pilot_ipo.reserved(db, user, currency) + withdrawals)


def funding_available(db, user):
    balances = {}
    for market, currency in MARKET_CURRENCY.items():
        account = wallet(db, user, "local", market)
        balances[currency] = max(0, account["cash"] - reserved_cash(db, user, "local", market)) if account else 0
    return balances


def available_shares(db, user, route, market, symbol, timestamp):
    key = (user, route, market, symbol)
    position = db.execute("SELECT quantity FROM pilot_positions WHERE user_id=? AND route=? AND market=? AND symbol=?",
                          key).fetchone()
    reserved = db.execute(f"""SELECT COALESCE(SUM(quantity - filled_qty), 0) FROM pilot_orders
        WHERE user_id=? AND route=? AND market=? AND symbol=? AND archived=0 AND side='sell' AND status IN ({RESERVE_STATES})""",
                          (*key, *LIVE_STATES)).fetchone()[0]
    locked = pilot_blocks.locked_shares(db, user, market, symbol, timestamp) if route == "local" else 0
    return (position["quantity"] if position else 0) - reserved - locked


def public_order(order):
    quantity, cost, reference = (order[name] for name in ("filled_qty", "filled_cost", "reference_price"))
    average = Decimal(cost) / quantity if quantity else None
    slip = None
    if average is not None and reference:
        price = average * 10000
        adverse = (price - reference) if order["side"] == "buy" else (reference - price)
        slip = float((adverse * 10000 / reference).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return {**{key: order[key] for key in ("id", "route", "market", "symbol", "side", "kind", "quantity",
            "limit_price", "status", "provider_status", "broker_id", "reason", "created", "updated", "filled_qty")},
            "fill_price": int(average.to_integral_value(rounding=ROUND_HALF_UP)) if average is not None else None,
            "slippage_bps": slip}


def apply_fill(db, order, quantity, cost):
    shares, amount = quantity - order["filled_qty"], cost - order["filled_cost"]
    if shares <= 0:
        return
    keys = (order["user_id"], order["route"], order["market"])
    match = (*keys, order["symbol"])
    row = db.execute("SELECT quantity, cost FROM pilot_positions WHERE user_id=? AND route=? AND market=? AND symbol=?",
                     match).fetchone()
    held, basis = tuple(row) if row else (0, 0)
    if order["side"] == "buy":
        new_quantity, new_cost = held + shares, basis + amount
        cash_delta = -amount
    else:
        if held < shares:
            raise HTTPException(409, "paper_unready")
        new_quantity = held - shares
        new_cost = (basis * new_quantity + held // 2) // held
        cash_delta = amount
    db.execute("UPDATE pilot_wallets SET cash=cash+? WHERE user_id=? AND route=? AND market=?", (cash_delta, *keys))
    if new_quantity:
        db.execute("""INSERT INTO pilot_positions VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (user_id, route, market, symbol) DO UPDATE SET quantity=excluded.quantity, cost=excluded.cost""",
                   (*match, new_quantity, new_cost))
    else:
        db.execute("DELETE FROM pilot_positions WHERE user_id=? AND route=? AND market=? AND symbol=?", match)


def book_local(db, order, price, shares=None):
    if shares is None:
        shares = order["quantity"] - order["filled_qty"]
    quantity = order["filled_qty"] + shares
    filled_cost = order["filled_cost"] + shares * price
    complete = quantity == order["quantity"]
    if order["side"] == "buy":
        pilot_fx.book_fx(db, order, filled_cost, quantity)
        if complete:
            pilot_fx.release(db, order, "price_improvement")
    apply_fill(db, order, quantity, filled_cost)
    db.execute("UPDATE pilot_orders SET filled_qty=?, filled_cost=?, status=?, updated=? WHERE id=?",
               (quantity, filled_cost, "filled" if complete else "partial", now(), order["id"]))


def record_local_order(db, order, quote, session):
    fields = ("asof", "source", "price", "bid", "ask", "stale")
    recorded = {field: quote.get(field) for field in fields}
    if market_source(order["market"]) == TWELVE_DATA:
        recorded["market_feed"] = TWELVE_DATA
    db.execute("INSERT INTO pilot_local_orders VALUES (?,?,?,?)", (order["id"], *session, json.dumps(recorded)))


def local_order_snapshot(db, order):
    recorded = db.execute("SELECT * FROM pilot_local_orders WHERE order_id=?", (order["id"],)).fetchone()
    if not recorded:
        return None
    fills = db.execute("""SELECT quote_at,quantity,price,source,created FROM pilot_local_fills
        WHERE order_id=? ORDER BY quote_at""", (order["id"],))
    return {"session_start": recorded["session_start"], "session_end": recorded["session_end"],
            "quote": json.loads(recorded["quote"]), "fills": [dict(fill) for fill in fills]}


def eligible_price(order, quote):
    price = match_price(quote, order["side"])
    limit = order["limit_price"]
    if price is not None and (limit is None or (price <= limit if order["side"] == "buy" else price >= limit)):
        return price


def match_with_session(db, order, quote, session, timestamp):
    tick = pilot_session.execution_tick(quote, timestamp, *session)
    price = eligible_price(order, quote) if tick is not None else None
    if price is None:
        return 0
    latest = db.execute("SELECT MAX(quote_at) FROM pilot_local_fills WHERE order_id=?", (order["id"],)).fetchone()[0]
    if latest is not None and latest >= tick:
        return 0
    quantity = order["quantity"] - order["filled_qty"]
    if quote["source"] == "demo_replay":
        used = db.execute("""SELECT COALESCE(SUM(f.quantity),0) FROM pilot_local_fills f
            JOIN pilot_orders o ON o.id=f.order_id WHERE o.user_id=? AND o.market=? AND o.symbol=?
            AND o.side=? AND f.quote_at=? AND f.source='demo_replay'""",
                          (order["user_id"], order["market"], order["symbol"], order["side"], tick)).fetchone()[0]
        quantity = min(quantity, max(0, pilot_session.REPLAY_DEPTH - used))
    if quantity:
        book_local(db, order, price, quantity)
        db.execute("INSERT INTO pilot_local_fills VALUES (?,?,?,?,?,?)",
                   (order["id"], tick, quantity, price, quote["source"], timestamp))
    return quantity


def settle_local_limits(db, user=None, *, market=None, symbol=None, quote=None, timestamp=None):
    query = """SELECT o.*, f.expires AS funding_expires, s.session_start, s.session_end, s.quote AS quote_basis FROM pilot_orders o
        LEFT JOIN pilot_order_funding f ON f.order_id=o.id
        LEFT JOIN pilot_local_orders s ON s.order_id=o.id
        WHERE o.route='local' AND o.archived=0 AND o.kind='limit' AND o.status IN ('pending','partial')"""
    scope = ()
    if user is None:
        markets = tuple(market for market in MARKET_CURRENCY if local_market(market))
        query += " AND (f.order_id IS NOT NULL OR s.order_id IS NOT NULL"
        if markets:
            query += " OR o.market IN (" + ",".join("?" for _ in markets) + ")"
            scope = markets
        query += ")"
    else:
        query += " AND o.user_id=?"
        scope = (user,)
    if market is not None:
        query += " AND o.market=? AND o.symbol=? AND s.order_id IS NOT NULL"
        scope += (market, symbol)
    scoped = db.execute(query + " ORDER BY o.created, o.rowid", scope).fetchall()
    if not scoped:
        return
    if timestamp is None:
        timestamp = now()
    prices = {market: {symbol: quote}} if market is not None else {
        code: {asset["symbol"]: asset for asset in replay(code, timestamp, db=db)} for code in {o["market"] for o in scoped}}
    for order in scoped:
        deadlines = [order[key] for key in ("funding_expires", "session_end") if order[key] is not None]
        if deadlines and min(deadlines) <= timestamp:
            pilot_fx.release(db, order, "expire")
            db.execute("UPDATE pilot_orders SET status='expired',updated=? WHERE id=?", (timestamp, order["id"]))
            continue
        quote = prices[order["market"]][order["symbol"]]
        recorded_twelve = bool(order["quote_basis"] and json.loads(order["quote_basis"]).get("market_feed") == TWELVE_DATA)
        if recorded_twelve != (market_source(order["market"]) == TWELVE_DATA):
            continue
        if order["session_end"] is not None:
            match_with_session(db, order, quote, (order["session_start"], order["session_end"]), timestamp)
            continue
        price = eligible_price(order, quote)
        if price is not None:
            book_local(db, order, price)


def match_local_books():
    with store(write=True) as db:
        settle_local_limits(db)
        pilot_funds.settle(db, now())
        pilot_blocks.expire(db, now())
        pilot_ipo.settle(db, now())


def apply_remote(user, identifier, event):
    with store(write=True) as db:
        order = order_row(db, user, identifier)
        if order["status"] in TERMINAL:
            return public_order(order)
        try:
            broker_id = str(UUID(event["id"]))
            if (event["client_order_id"] != order["id"] or event["symbol"] != order["symbol"]
                    or event["side"] != order["side"] or Decimal(event["qty"]) != order["quantity"]
                    or (order["broker_id"] is not None and order["broker_id"] != broker_id)):
                raise BrokerError()
            units = Decimal(event["filled_qty"])
            if not units.is_finite() or not (0 <= units <= order["quantity"]) or units != units.to_integral_value():
                raise BrokerError()
            if units < order["filled_qty"]:
                return public_order(order)
            provider = event["status"]
            if not isinstance(provider, str) or len(provider) > 50:
                raise BrokerError()
            status = FILLED_STATUS.get(provider, "partial" if units else "working")
            if status == "filled" and units != order["quantity"]:
                raise BrokerError()
            if order["status"] == "cancel_pending" and status not in TERMINAL:
                status = "cancel_pending"
            filled_cost = order["filled_cost"]
            if units > order["filled_qty"]:
                average = Decimal(str(event["filled_avg_price"]))
                filled_cost = price_units(average * units)
                if filled_cost is None or filled_cost <= order["filled_cost"]:
                    raise BrokerError()
                apply_fill(db, order, int(units), filled_cost)
        except (KeyError, TypeError, ValueError, InvalidOperation, HTTPException):
            raise BrokerError() from None
        db.execute("""UPDATE pilot_orders SET status=?, provider_status=?, broker_id=?, filled_qty=?, filled_cost=?,
            reason=?, updated=? WHERE id=?""", (status, provider, broker_id, int(units), filled_cost,
                                                 "broker_rejected" if status == "rejected" else None, now(), identifier))
        return public_order(order_row(db, user, identifier))


def send_paper(user, order, broker):
    identifier = order["id"]
    try:
        return apply_remote(user, identifier, broker.place(order))
    except BrokerError as failure:
        value, reason = ("rejected", failure.reason) if failure.reason == "broker_rejected" else ("unconfirmed", None)
        with store(write=True) as db:
            db.execute("""UPDATE pilot_orders SET status=?, reason=?, updated=?
                WHERE id=? AND user_id=? AND status='submitting'""", (value, reason, now(), identifier, user))
            return public_order(order_row(db, user, identifier))


def sync_paper(user, order, broker):
    if order["status"] in TERMINAL:
        return public_order(order)
    try:
        return apply_remote(user, order["id"], broker.lookup(order["id"]))
    except BrokerError:
        return public_order(order)


def snapshot(db, user, route, currency, paper_marks=None):
    prices = {market: {asset["symbol"]: asset["price"] for asset in replay(market, db=db)} for market in MARKETS}
    rates, fx_source, fx_asof = data.fx()
    positions = []
    wallet_values = {}
    for row in db.execute("SELECT * FROM pilot_positions WHERE user_id=? AND route=? ORDER BY market, symbol", (user, route)):
        market = row["market"]
        mark = (paper_marks or {}).get(row["symbol"]) if route == "paper" else prices[market][row["symbol"]]
        holding = row["quantity"] * mark if mark is not None else row["cost"]
        wallet_values[market] = wallet_values.get(market, 0) + holding
        positions.append({"market": market, "symbol": row["symbol"], "quantity": row["quantity"],
                          "cost": row["cost"], "value": holding,
                          "pnl": holding - row["cost"] if mark is not None else None})
    wallets, total, baseline = [], 0, 0
    quant = dict(db.execute("SELECT currency,balance FROM pilot_quant_wallets WHERE user_id=?", (user,))) if route == "local" else {}
    fund_values = pilot_funds.values(db, user) if route == "local" else {}
    ipo_values = pilot_ipo.values(db, user) if route == "local" else {}
    loan_debt = dict(db.execute("""SELECT currency,SUM(remaining) FROM pilot_loans
        WHERE user_id=? AND remaining>0 GROUP BY currency""", (user,))) if route == "local" else {}
    for row in db.execute("SELECT * FROM pilot_wallets WHERE user_id=? AND route=? ORDER BY market", (user, route)):
        market = row["market"]
        unit = MARKET_CURRENCY[market]
        assets = (row["cash"] + wallet_values.get(market, 0) + quant.get(unit, 0) + fund_values.get(unit, 0)
                  + ipo_values.get(unit, 0) - loan_debt.get(unit, 0))
        total += convert(assets, unit, "USD", rates)
        baseline += convert(row["initial"], unit, "USD", rates)
        wallets.append({"market": market, "currency": unit, "cash": row["cash"],
                        "available": row["cash"] - reserved_cash(db, user, route, market)})
    if wallets:
        minute = now() // 60
        db.execute("""INSERT INTO pilot_equity VALUES (?, ?, ?, ?)
            ON CONFLICT (user_id, route, bucket) DO UPDATE SET equity=excluded.equity""", (user, route, minute, total))
        db.execute("""DELETE FROM pilot_equity WHERE user_id=? AND route=? AND bucket < ?""",
                   (user, route, minute - 60 * 24 * 14))
    timeline = db.execute("""SELECT bucket, equity FROM pilot_equity WHERE user_id=? AND route=? ORDER BY bucket DESC LIMIT 36""",
                          (user, route)).fetchall()
    orders = db.execute("""SELECT * FROM pilot_orders WHERE user_id=? AND route=? AND archived=0 ORDER BY created DESC, rowid DESC LIMIT 80""",
                        (user, route)).fetchall()
    favorites = db.execute("SELECT market, symbol FROM pilot_watchlist WHERE user_id=? ORDER BY market, symbol", (user,)).fetchall()
    return {"equity": convert(total, "USD", currency, rates) if wallets else None,
            "pnl": convert(total - baseline, "USD", currency, rates) if wallets else None,
            "wallets": wallets, "positions": positions, "orders": [public_order(order) for order in orders],
            "watchlist": [dict(row) for row in favorites],
            "valuation_source": ("paper_positions" if paper_marks else "cost_basis") if route == "paper"
            else "mixed" if any(map(local_market, MARKETS)) else "demo_replay",
            "fx_source": fx_source, "fx_asof": fx_asof, "display_currency": currency, "route": route,
            "history": [{"time": row["bucket"] * 60, "value": convert(row["equity"], "USD", currency, rates),
                         "pnl": convert(row["equity"] - baseline, "USD", currency, rates)}
                        for row in reversed(timeline)]}

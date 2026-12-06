"""Operational listing status and administrator-added simulated instruments."""

import re

from fastapi import HTTPException

from .market import MARKETS, listings
from .pilot_data import local_market

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_stock_controls (
        market TEXT NOT NULL CHECK(market IN ('MX','RO','US')),
        symbol TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('listed','paused','delisted')),
        actor INTEGER NOT NULL REFERENCES pilot_users(id),
        updated INTEGER NOT NULL,
        PRIMARY KEY(market,symbol)
    )""",
)
ACTIONS = {"publish": "listed", "pause": "paused", "withdraw": "delisted"}
EXTRA_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_stock_catalog (
        market TEXT NOT NULL CHECK(market IN ('MX','RO','US')),symbol TEXT NOT NULL,name TEXT NOT NULL,
        exchange TEXT NOT NULL,price INTEGER NOT NULL CHECK(price>0),
        PRIMARY KEY(market,symbol),FOREIGN KEY(market,symbol) REFERENCES pilot_stock_controls(market,symbol)
    )""",
)
ETF_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_commodity_etfs (
        market TEXT NOT NULL,symbol TEXT NOT NULL,
        PRIMARY KEY(market,symbol),FOREIGN KEY(market,symbol) REFERENCES pilot_stock_catalog(market,symbol)
    )""",
)
ASSET_TYPES = ("stock", "commodity_etf")
CREATE_FIELDS = {"market", "symbol", "name", "exchange", "price"}
CLASSIFY_FIELDS = {"market", "symbol", "asset_type"}


def stocks(db, market):
    extra = db.execute("""SELECT c.symbol,c.name,c.exchange,c.price,
        CASE WHEN e.symbol IS NULL THEN 'stock' ELSE 'commodity_etf' END AS asset_type
        FROM pilot_stock_catalog c LEFT JOIN pilot_commodity_etfs e USING (market,symbol)
        WHERE c.market=? ORDER BY c.symbol""", (market,))
    return [asset | {"asset_type": "stock"} for asset in listings(market)] + [
        dict(row) | {"change": 0, "bid": max(1, row["price"] - 1), "ask": row["price"] + 1,
                     "operator_added": True} for row in extra
    ]


def status_for(db, market, symbol):
    row = db.execute("SELECT status FROM pilot_stock_controls WHERE market=? AND symbol=?",
                     (market, symbol)).fetchone()
    return row["status"] if row else "listed"


def market_statuses(db, market):
    return dict(db.execute("SELECT symbol,status FROM pilot_stock_controls WHERE market=?", (market,)))


def require_buyable(db, market, symbol):
    status = status_for(db, market, symbol)
    if status != "listed":
        raise HTTPException(409, f"stock_{status}")


def require_new_order(db, _user, order):
    # The order handler applies the owner- and route-scoped share limit to every sell.
    if order.side == "buy":
        require_buyable(db, order.market, order.symbol)
    if (order.route != "local" or local_market(order.market)) and db.execute(
        "SELECT 1 FROM pilot_stock_catalog WHERE market=? AND symbol=?", (order.market, order.symbol)
    ).fetchone():
        raise HTTPException(409, "stock_demo_only")


def require_watchable(db, market, symbol):
    if status_for(db, market, symbol) == "delisted":
        raise HTTPException(404, "stock_delisted")


def _item(market, asset, control):
    status = control["status"] if control else "listed"
    return {"market": market, "symbol": asset["symbol"], "name": asset["name"], "exchange": asset["exchange"],
            "asset_type": asset["asset_type"], "status": status, "buy_enabled": status == "listed",
            "operator_added": asset.get("operator_added", False),
            "actor": control["actor"] if control else None, "updated": control["updated"] if control else None}


def operations_list(db, kind, *, owner=None, offset=0):
    if kind != "stock":
        raise HTTPException(404, "unknown_product_control")
    controls = {(row["market"], row["symbol"]): row for row in db.execute("SELECT * FROM pilot_stock_controls")}
    return [_item(market, asset, controls.get((market, asset["symbol"])))
            for market in MARKETS for asset in stocks(db, market)]


def add_stock(db, payload, actor, timestamp):
    market, symbol = payload["market"], payload["symbol"]
    asset_type = payload.get("asset_type", "stock")
    name, exchange, price = payload["name"], payload["exchange"], payload["price"]
    if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 80
            or not isinstance(exchange, str) or not 1 <= len(exchange.strip()) <= 32
            or type(price) is not int or not 100 <= price <= 100_000_000):
        raise HTTPException(422, "invalid_stock_control")
    if any(asset["symbol"] == symbol for asset in stocks(db, market)):
        raise HTTPException(409, "stock_already_exists")
    db.execute("INSERT INTO pilot_stock_controls VALUES (?,?,'delisted',?,?)", (market, symbol, actor, timestamp))
    db.execute("INSERT INTO pilot_stock_catalog VALUES (?,?,?,?,?)", (market, symbol, name.strip(), exchange.strip(), price))
    if asset_type == "commodity_etf":
        db.execute("INSERT INTO pilot_commodity_etfs VALUES (?,?)", (market, symbol))
    return _item(market, {"symbol": symbol, "name": name.strip(), "exchange": exchange.strip(),
                          "operator_added": True, "asset_type": asset_type},
                 {"status": "delisted", "actor": actor, "updated": timestamp})


def classify_stock(db, market, asset, asset_type, actor, timestamp):
    if not asset.get("operator_added"):
        raise HTTPException(409, "stock_classification_unavailable")
    keys = (market, asset["symbol"])
    if asset_type != asset["asset_type"]:
        if asset_type == "commodity_etf":
            db.execute("INSERT INTO pilot_commodity_etfs VALUES (?,?)", keys)
        else:
            db.execute("DELETE FROM pilot_commodity_etfs WHERE market=? AND symbol=?", keys)
        db.execute("UPDATE pilot_stock_controls SET actor=?,updated=? WHERE market=? AND symbol=?",
                   (actor, timestamp, *keys))
    control = db.execute("SELECT status,actor,updated FROM pilot_stock_controls WHERE market=? AND symbol=?",
                         keys).fetchone()
    return _item(market, asset | {"asset_type": asset_type}, control)


def operations_apply(db, kind, action, payload, actor, timestamp):
    if kind != "stock":
        raise HTTPException(404, "unknown_product_control")
    admin = db.execute("SELECT 1 FROM pilot_users WHERE id=? AND role='admin'", (actor,)).fetchone()
    if not admin:
        raise HTTPException(403, "admin_required")
    fields = set(payload)
    if action == "save":
        if (fields not in (CREATE_FIELDS, CREATE_FIELDS | {"asset_type"}, CLASSIFY_FIELDS)
                or payload.get("asset_type", "stock") not in ASSET_TYPES):
            raise HTTPException(422, "invalid_stock_control")
    elif action not in ACTIONS or fields != {"market", "symbol"}:
        raise HTTPException(422, "invalid_stock_control")
    market, symbol = payload["market"], payload["symbol"]
    if not isinstance(market, str) or not isinstance(symbol, str) or market not in MARKETS:
        raise HTTPException(422, "invalid_stock_control")
    if action == "save":
        if not re.fullmatch(r"[A-Z0-9]{1,12}", symbol):
            raise HTTPException(422, "invalid_stock_control")
        if fields != CLASSIFY_FIELDS:
            return add_stock(db, payload, actor, timestamp)
    asset = next((row for row in stocks(db, market) if row["symbol"] == symbol), None)
    if asset is None:
        raise HTTPException(404, "unknown_stock")
    if action == "save":
        return classify_stock(db, market, asset, payload["asset_type"], actor, timestamp)
    if action == "publish" and asset.get("operator_added") and local_market(market):
        raise HTTPException(409, "stock_demo_only")
    if action == "pause" and status_for(db, market, symbol) == "delisted":
        raise HTTPException(409, "stock_delisted")
    status = ACTIONS[action]
    db.execute("""INSERT INTO pilot_stock_controls(market,symbol,status,actor,updated) VALUES (?,?,?,?,?)
        ON CONFLICT(market,symbol) DO UPDATE SET status=excluded.status,actor=excluded.actor,updated=excluded.updated
        WHERE pilot_stock_controls.status<>excluded.status""", (market, symbol, status, actor, timestamp))
    control = db.execute("SELECT status,actor,updated FROM pilot_stock_controls WHERE market=? AND symbol=?",
                         (market, symbol)).fetchone()
    return _item(market, asset, control)

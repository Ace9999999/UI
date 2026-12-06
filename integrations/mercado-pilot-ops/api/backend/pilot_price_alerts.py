"""One-shot customer alerts over the pilot's existing quote feed."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints

from .pilot import Market
from .pilot_stock_controls import market_statuses
from .pilot_store import now, store
from .pilot_trades import replay, require_chart_access

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_price_alerts (
        owner INTEGER NOT NULL REFERENCES pilot_users(id), id TEXT NOT NULL,
        market TEXT NOT NULL, symbol TEXT NOT NULL, threshold INTEGER NOT NULL CHECK(threshold>0),
        direction TEXT NOT NULL CHECK(direction IN ('above','below')),
        created INTEGER NOT NULL, triggered INTEGER, observed_price INTEGER,
        PRIMARY KEY(owner,id)
    )""",
    """CREATE INDEX IF NOT EXISTS pilot_price_alerts_pending
        ON pilot_price_alerts(market,symbol) WHERE triggered IS NULL""",
)

MAX_ALERTS = 30
FIELDS = "id,market,symbol,threshold,direction,created,triggered,observed_price"


class PriceAlertInput(BaseModel):
    id: UUID
    market: Market
    symbol: Annotated[str, StringConstraints(min_length=1, max_length=32)]
    threshold: Annotated[int, Field(strict=True, gt=0, le=1_000_000_000)]
    direction: Literal["above", "below"]


def list_alerts(owner):
    with store() as db:
        rows = db.execute(f"""SELECT {FIELDS} FROM pilot_price_alerts
            WHERE owner=? ORDER BY created DESC, id""", (owner,)).fetchall()
    return {"items": [dict(row) for row in rows], "limit": MAX_ALERTS}


def add_alert(owner, alert):
    identifier = str(alert.id)
    with store(write=True) as db:
        existing = db.execute(f"SELECT {FIELDS} FROM pilot_price_alerts WHERE owner=? AND id=?",
                              (owner, identifier)).fetchone()
        if existing:
            if any(existing[key] != getattr(alert, key) for key in ("market", "symbol", "threshold", "direction")):
                raise HTTPException(409, "alert_conflict")
            return dict(existing)

        require_chart_access(db, owner, alert.market, alert.symbol)
        if not any(asset["symbol"] == alert.symbol for asset in replay(alert.market, db=db)):
            raise HTTPException(404, "invalid_order")
        count = db.execute("SELECT count(*) FROM pilot_price_alerts WHERE owner=?", (owner,)).fetchone()[0]
        if count >= MAX_ALERTS:
            raise HTTPException(409, "alert_limit")
        row = db.execute(f"""INSERT INTO pilot_price_alerts(owner,id,market,symbol,threshold,direction,created)
            VALUES (?,?,?,?,?,?,?) RETURNING {FIELDS}""",
            (owner, identifier, alert.market, alert.symbol, alert.threshold, alert.direction, now())).fetchone()
        return dict(row)


def remove_alert(owner, identifier):
    with store(write=True) as db:
        db.execute("DELETE FROM pilot_price_alerts WHERE owner=? AND id=?", (owner, str(identifier)))
    return {"removed": True}


def refresh_alerts(emit_notification):
    timestamp = now()
    with store() as db:
        pending = {(row["market"], row["symbol"]) for row in db.execute("""SELECT DISTINCT market,symbol
            FROM pilot_price_alerts WHERE triggered IS NULL""")}
        quotes = {}
        for market in {market for market, _ in pending}:
            statuses = market_statuses(db, market)
            for row in replay(market, timestamp, db=db):
                symbol = row["symbol"]
                if ((market, symbol) in pending and statuses.get(symbol) != "delisted"
                        and row.get("price") and not row.get("stale")):
                    quotes[market, symbol] = row["price"]
    if not quotes:
        return

    with store(write=True) as db:
        for (market, symbol), price in quotes.items():
            rows = db.execute("""UPDATE pilot_price_alerts SET triggered=?, observed_price=?
                WHERE triggered IS NULL AND created<=? AND market=? AND symbol=?
                AND ((direction='above' AND threshold<=?) OR (direction='below' AND threshold>=?))
                RETURNING owner,id,threshold,direction""",
                (timestamp, price, timestamp, market, symbol, price, price)).fetchall()
            for row in rows:
                emit_notification(db, row["owner"], key=f"price_alert:{row['id']}", kind="price_alert",
                                  subject=symbol, body="triggered", timestamp=timestamp,
                                  details={"market": market, "price": price,
                                           "threshold": row["threshold"], "direction": row["direction"]})

import os
import sqlite3
from contextlib import asynccontextmanager, closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator

from .market import MARKETS, candles, listings
from .pilot import router as pilot_router
from .pilot_data import market_refresh
from .pilot_store import initialize as initialize_pilot
from .pilot_trades import match_local_books

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.environ.get("TRADING_DB_PATH", ROOT / "data" / "simulation.sqlite3"))
INITIAL_CASH = {"RO": 1_000_000, "US": 1_000_000, "MX": 1_000_000}
Market = Literal["RO", "US", "MX"]


@contextmanager
def database(write=False):
    with closing(sqlite3.connect(DB_PATH, timeout=5)) as db, db:
        db.row_factory = sqlite3.Row
        if write:
            db.execute("BEGIN IMMEDIATE")
        else:
            db.execute("BEGIN")
        yield db


@asynccontextmanager
async def lifespan(_app):
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with database(write=True) as db:
        db.execute("CREATE TABLE IF NOT EXISTS wallet (market TEXT PRIMARY KEY, cash INTEGER NOT NULL)")
        db.execute("""CREATE TABLE IF NOT EXISTS positions (
            market TEXT NOT NULL, symbol TEXT NOT NULL, quantity INTEGER NOT NULL, cost INTEGER NOT NULL,
            PRIMARY KEY (market, symbol)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY, market TEXT NOT NULL, symbol TEXT NOT NULL,
            side TEXT NOT NULL, kind TEXT NOT NULL, quantity INTEGER NOT NULL,
            limit_price INTEGER, fill_price INTEGER, status TEXT NOT NULL, created_at TEXT NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS orders_market ON orders (market, created_at DESC)")
        db.executemany("INSERT OR IGNORE INTO wallet VALUES (?, ?)", INITIAL_CASH.items())
    initialize_pilot()
    async with market_refresh(match_local_books):
        yield


app = FastAPI(title="股票交易台 · 模拟 API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8081", "http://127.0.0.1:8081"],
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(pilot_router)


class OrderRequest(BaseModel):
    id: UUID
    market: Market
    symbol: str = Field(min_length=1, max_length=12, pattern=r"^[A-Z0-9]+$")
    side: Literal["buy", "sell"]
    kind: Literal["market", "limit"]
    quantity: int = Field(strict=True, ge=1, le=1_000_000)
    limit_price: int | None = Field(default=None, strict=True, ge=1, le=100_000_000)

    @model_validator(mode="after")
    def validate_price(self):
        if (self.kind == "limit") != (self.limit_price is not None):
            raise ValueError("限价单需要有效限价，市价单无需限价")
        return self


def find_asset(market, symbol):
    for asset in listings(market):
        if asset["symbol"] == symbol:
            return asset
    raise HTTPException(404, "该市场没有此股票")


def cash_reserved(db, market):
    return db.execute(
        "SELECT COALESCE(SUM(quantity * limit_price), 0) FROM orders "
        "WHERE market = ? AND side = 'buy' AND status = 'pending'", (market,)
    ).fetchone()[0]


def shares_reserved(db, market, symbol):
    return db.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM orders "
        "WHERE market = ? AND symbol = ? AND side = 'sell' AND status = 'pending'", (market, symbol)
    ).fetchone()[0]


def cash_balance(db, market):
    return db.execute("SELECT cash FROM wallet WHERE market = ?", (market,)).fetchone()[0]


@app.get("/api/health")
def health():
    return {"status": "ok", "mode": "simulation"}


@app.get("/api/markets")
def markets():
    return [
        {"code": market, **meta, "assets": listings(market)}
        for market, meta in MARKETS.items()
    ]


@app.get("/api/chart/{market}/{symbol}")
def chart(market: Market, symbol: str, interval: Literal["5M", "15M", "1H", "4H", "1D", "1W"] = "1H"):
    asset = find_asset(market, symbol)
    return {"candles": candles(market, asset, interval), "interval": interval}


@app.get("/api/portfolio/{market}")
def portfolio(market: Market):
    with database() as db:
        cash = cash_balance(db, market)
        reserved = cash_reserved(db, market)
        assets = {asset["symbol"]: asset for asset in listings(market)}
        positions = [
            {**dict(row),
             "price": assets[row["symbol"]]["price"],
             "available": row["quantity"] - shares_reserved(db, market, row["symbol"])}
            for row in db.execute("SELECT symbol, quantity, cost FROM positions WHERE market = ?", (market,))
        ]
        orders = [
            dict(row) for row in db.execute("SELECT * FROM orders WHERE market = ? ORDER BY created_at DESC", (market,))
        ]
        return {"cash": cash, "reserved": reserved, "available": cash - reserved, "positions": positions, "orders": orders}


@app.post("/api/orders")
def submit_order(order: OrderRequest):
    asset = find_asset(order.market, order.symbol)
    identifier = str(order.id)
    quote = asset["ask"] if order.side == "buy" else asset["bid"]
    marketable = order.kind == "market" or (
        quote <= order.limit_price if order.side == "buy" else quote >= order.limit_price
    )
    fill_price = quote if marketable else None
    status = "filled" if marketable else "pending"
    required = order.quantity * (quote if marketable else order.limit_price)

    with database(write=True) as db:
        existing = db.execute("SELECT * FROM orders WHERE id = ?", (identifier,)).fetchone()
        if existing:
            if any(existing[key] != getattr(order, key) for key in ("market", "symbol", "side", "kind", "quantity", "limit_price")):
                raise HTTPException(409, "订单编号已用于另一笔订单")
            return dict(existing)

        key = (order.market, order.symbol)
        position = db.execute("SELECT quantity, cost FROM positions WHERE market = ? AND symbol = ?", key).fetchone()
        held, cost = tuple(position) if position else (0, 0)
        if order.side == "buy":
            if required > cash_balance(db, order.market) - cash_reserved(db, order.market):
                raise HTTPException(409, "可用模拟资金不足")
            cash_delta = -required
            new_quantity, new_cost = held + order.quantity, cost + required
        else:
            if order.quantity > held - shares_reserved(db, *key):
                raise HTTPException(409, "可卖出的模拟持仓不足")
            cash_delta = required
            new_quantity = held - order.quantity
            new_cost = (cost * new_quantity + held // 2) // held

        if marketable:
            db.execute("UPDATE wallet SET cash = cash + ? WHERE market = ?", (cash_delta, order.market))
            if new_quantity:
                db.execute(
                    "INSERT INTO positions VALUES (?, ?, ?, ?) ON CONFLICT (market, symbol) "
                    "DO UPDATE SET quantity = excluded.quantity, cost = excluded.cost",
                    (*key, new_quantity, new_cost),
                )
            else:
                db.execute("DELETE FROM positions WHERE market = ? AND symbol = ?", key)

        db.execute("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            identifier, *key, order.side, order.kind, order.quantity, order.limit_price,
            fill_price, status, datetime.now(timezone.utc).isoformat(),
        ))
        return dict(db.execute("SELECT * FROM orders WHERE id = ?", (identifier,)).fetchone())


@app.post("/api/orders/{identifier}/cancel")
def cancel_order(identifier: UUID):
    with database(write=True) as db:
        order = db.execute("SELECT * FROM orders WHERE id = ?", (str(identifier),)).fetchone()
        if not order:
            raise HTTPException(404, "未找到该订单")
        if order["status"] == "filled":
            raise HTTPException(409, "已成交的订单无法撤销")
        db.execute("UPDATE orders SET status = 'cancelled' WHERE id = ?", (str(identifier),))
        return {**dict(order), "status": "cancelled"}

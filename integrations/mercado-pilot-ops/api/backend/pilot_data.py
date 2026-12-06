"""Read-only inputs for the pilot. Public preview uses simulated equity quotes."""

import asyncio
import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import lru_cache
from threading import Lock
from urllib.error import URLError
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from .market import INTERVALS, LISTINGS, MARKETS
from .paper import BrokerError, paper_for
from . import pilot_twelve

LOG = logging.getLogger(__name__)
DEMO_FX = {"USD": Decimal("1"), "RON": Decimal("4.45"), "MXN": Decimal("18.65")}
ECB = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/"
MATCH_MAX_AGE = 30 * 60
CHART_MAX_AGE = 180
CHART_PARAMS = {
    "5M": ("5d", "5m"), "15M": ("5d", "15m"), "1H": ("1mo", "60m"),
    "4H": ("3mo", "60m"), "1D": ("6mo", "1d"), "1W": ("2y", "1wk"),
}
ALPACA_DELAYED = "alpaca_delayed_sip"
ALPACA_DELAY_SECONDS = 15 * 60
SESSION_QUOTE_MAX_AGE = 25 * 60
ALPACA_CHARTS = {"5M": (14, "5Min"), "15M": (21, "15Min"), "1H": (45, "1Hour"),
                 "4H": (90, "1Hour"), "1D": (200, "1Day"), "1W": (750, "1Week")}


def market_source(market):
    configured = os.environ.get(f"PILOT_{market}_DATA_SOURCE", "").strip()
    if configured:
        return {"twelve_data": pilot_twelve.SOURCE, "twelve_eod": pilot_twelve.DAILY_SOURCE,
                "demo": "demo_replay", "disabled": "disabled"}.get(configured, "disabled")
    if os.environ.get("PILOT_MARKET_MODE") == "twelve_data":
        return pilot_twelve.SOURCE
    if (market == "US" and os.environ.get("PILOT_US_DELAYED_ALPACA") == "1"
            and not os.environ.get("PILOT_TUNNEL_MODE")):
        return ALPACA_DELAYED
    if market in {"MX", "RO"} and os.environ.get("PILOT_MARKET_MODE") == "yahoo_local":
        return "yahoo_delayed"
    return "demo_replay"


def local_market(market):
    return market_source(market) != "demo_replay"


def offline_demo():
    return os.environ.get("PILOT_ECB_FX") != "1" and not any(map(local_market, MARKETS))


def _read(url, maximum):
    req = Request(url, headers={"User-Agent": "ThreeMarketDesk/0.3 (local quote reader)"})
    with urlopen(req, timeout=7) as response:
        data = response.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("Provider response too large")
    return data


def _price(value):
    if value is None:
        return None
    try:
        amount = Decimal(str(value))
        return amount if amount.is_finite() and 0 < amount < 1_000_000 else None
    except InvalidOperation:
        return None


def _cents(amount):
    return int((amount * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)) if amount is not None else None


def _symbol_allowed(market, symbol):
    return any(row[0] == symbol for row in LISTINGS[market])


def _alpaca_timestamp(value):
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


def _alpaca_bars(symbol, interval):
    broker = paper_for("paper-es@example.test")
    if not broker:
        return {}, []
    days, timeframe = ALPACA_CHARTS[interval]
    end = datetime.now(timezone.utc) - timedelta(minutes=16)
    start = end - timedelta(days=days)
    rows = broker.delayed_stock_bars(symbol, timeframe, start.isoformat(), end.isoformat()) or []
    bars = [{
        "time": _alpaca_timestamp(item["t"]), "open": item["o"], "high": item["h"],
        "low": item["l"], "close": item["c"], "volume": item["v"],
    } for item in reversed(rows)]
    return {}, _four_hour(bars, "US") if interval == "4H" else bars


def _fetch_series(market, symbol, interval):
    if not local_market(market) or not _symbol_allowed(market, symbol):
        raise ValueError("Unconfigured instrument")
    if market_source(market) == ALPACA_DELAYED:
        return _alpaca_bars(symbol, interval)
    source = market_source(market)
    if source == "disabled" or (source == pilot_twelve.DAILY_SOURCE and interval not in {"1D", "1W"}):
        return {}, []
    if source in {pilot_twelve.SOURCE, pilot_twelve.DAILY_SOURCE}:
        return {}, pilot_twelve.series(market, symbol, interval)
    external = f"{symbol}.{market}"
    span, provider_interval = CHART_PARAMS[interval]
    raw = _read(f"{YAHOO}{external}?range={span}&interval={provider_interval}&includePrePost=false", 750_000)
    result = json.loads(raw)["chart"]["result"][0]
    meta = result["meta"]
    exchange = {"RO": "BVB", "MX": "MEX"}[market]
    if meta["symbol"] != external or meta["currency"] != MARKETS[market]["currency"] or meta["exchangeName"] != exchange:
        raise ValueError("Unexpected market identity")
    indicators = result["indicators"]["quote"][0]
    bars = []
    times = result.get("timestamp", [])
    for index, ts in enumerate(times):
        values = [_price(indicators[key][index]) for key in ("open", "high", "low", "close")]
        if not all(values):
            continue
        op, hi, lo, close = values
        if not (lo <= min(op, close) <= max(op, close) <= hi):
            continue
        volume = indicators.get("volume", [])
        bars.append({"time": ts, "open": float(op), "high": float(hi), "low": float(lo),
                     "close": float(close), "volume": int(volume[index] or 0) if index < len(volume) else 0})
    if interval == "4H":
        bars = _four_hour(bars, market)
    return meta, bars


@lru_cache(maxsize=3)
def _zone(market):
    return ZoneInfo(MARKETS[market]["timezone"])


def _four_hour(bars, market):
    local_zone = _zone(market)
    grouped = {}
    day = None
    session_start = 0
    for bar in bars:
        local_day = datetime.fromtimestamp(bar["time"], local_zone).date()
        if day != local_day:
            day, session_start = local_day, bar["time"]
        bucket = session_start + ((bar["time"] - session_start) // INTERVALS["4H"]) * INTERVALS["4H"]
        if bucket not in grouped:
            grouped[bucket] = {**bar, "time": bucket}
            continue
        current = grouped[bucket]
        current["high"] = max(current["high"], bar["high"])
        current["low"] = min(current["low"], bar["low"])
        current["close"] = bar["close"]
        current["volume"] += bar["volume"]
    return list(grouped.values())


def _fetch_ecb():
    root = ElementTree.fromstring(_read(ECB, 100_000))
    day = next(node for node in root.iter() if "time" in node.attrib)
    rates = {node.attrib.get("currency"): _price(node.attrib.get("rate")) for node in day}
    if any(rates.get(unit) is None for unit in DEMO_FX):
        raise ValueError("ECB rates unavailable")
    asof = date.fromisoformat(day.attrib["time"])
    if not 0 <= (datetime.now(timezone.utc).date() - asof).days <= 7:
        raise ValueError("ECB rates expired")
    return {unit: rates[unit] / rates["USD"] for unit in DEMO_FX}, asof.isoformat()


PROVIDER_FAILURES = (BrokerError, OSError, URLError, ValueError, KeyError, TypeError, IndexError, ElementTree.ParseError)


class MarketData:
    def __init__(self):
        self._lock = Lock()
        self._quotes = {}
        self._health = {}
        self._charts = {}
        self._chart_locks = {}
        self._fx = None
        self._twelve_next = 0
        self._twelve_intraday_retry = {}
        self._twelve_daily_retry = {}
        self._twelve_daily = {}

    def refresh(self):
        if any(market_source(market) in {pilot_twelve.SOURCE, pilot_twelve.DAILY_SOURCE} for market in MARKETS):
            self._refresh_twelve()
        universe = [(market, row[0]) for market in ("MX", "RO") if market_source(market) == "yahoo_delayed"
                    for row in LISTINGS[market]]
        with ThreadPoolExecutor(max_workers=4) as executor:
            for _ in executor.map(lambda item: self._refresh_quote(*item), universe):
                pass
        if market_source("US") == ALPACA_DELAYED:
            self._refresh_alpaca()
        if not offline_demo():
            self._refresh_fx()

    def _refresh_twelve(self):
        from .pilot_session import regular_session

        timestamp = int(time.time())
        slot = self._twelve_next
        self._twelve_next += 1
        for market, listings in LISTINGS.items():
            if market_source(market) not in {pilot_twelve.SOURCE, pilot_twelve.DAILY_SOURCE}:
                continue
            symbol = listings[slot % len(listings)][0]
            key = (market, symbol)
            session = regular_session(market, timestamp)
            with self._lock:
                cached = self._quotes.get(key)
            closed = not session or not session[0] <= timestamp < session[1] + pilot_twelve.DELAY[market]
            if (closed and cached and timestamp - cached["asof"] < 3 * 24 * 3600):
                continue
            try:
                series = self._twelve_quote_series(key, timestamp)
                if not series:
                    self._observe(market, symbol, failure="no_prices")
                    continue
                bars, source = series
                row = bars[-1]
                asof = row["asof"]
                # Calendar lookup uses the candle opening so a close exactly on the
                # exchange boundary is attributed to its actual session.
                opening, closing = regular_session(market, row["time"]) or (0, 0)
                previous_closes = [bar["close"] for bar in self._twelve_daily.get(key, ()) if bar["asof"] < opening]
                price = _cents(_price(row["close"]))
                previous_close = _cents(_price(previous_closes[-1])) if previous_closes else None
                quote = {"price": price, "quote_price": str(row["close"]),
                         "asof": asof, "change": price - previous_close if price and previous_close else None,
                         "bid": None, "ask": None,
                         "session_start": opening, "session_end": closing, "source": source}
                if not quote["price"]:
                    self._observe(market, symbol, failure="invalid_price")
                    continue
                with self._lock:
                    previous = self._quotes.get(key)
                    if not previous or asof >= previous["asof"]:
                        self._quotes[key] = quote
            except PROVIDER_FAILURES as failure:
                self._observe(market, symbol, failure=self._failure_code(failure))
                LOG.info("Twelve Data quote currently unavailable for %s:%s", market, symbol)

    def _twelve_quote_series(self, key, timestamp):
        market, symbol = key
        intraday = []
        if market_source(market) == pilot_twelve.SOURCE and timestamp >= self._twelve_intraday_retry.get(key, 0):
            try:
                intraday = pilot_twelve.series(market, symbol, "1M", timestamp=timestamp, count=5)
                if intraday:
                    self._observe(market, symbol, success=True)
            except pilot_twelve.DataError as failure:
                if failure.code not in {400, 403, 404}:
                    raise
                self._observe(market, symbol, failure=self._failure_code(failure))
            if not intraday:
                self._twelve_intraday_retry[key] = timestamp + 3600
        if timestamp >= self._twelve_daily_retry.get(key, 0):
            self._twelve_daily_retry[key] = timestamp + 1800
            try:
                bars = pilot_twelve.series(market, symbol, "1D", timestamp=timestamp, count=5)
                if bars:
                    self._twelve_daily[key] = bars
                    self._observe(market, symbol, success=True)
            except PROVIDER_FAILURES as failure:
                self._observe(market, symbol, failure=self._failure_code(failure))
                if not intraday and not self._twelve_daily.get(key):
                    raise
                LOG.info("Twelve Data daily prices currently unavailable for %s:%s", market, symbol)
        if intraday:
            return intraday, pilot_twelve.SOURCE
        if self._twelve_daily.get(key):
            return self._twelve_daily[key], pilot_twelve.DAILY_SOURCE

    def _refresh_quote(self, market, symbol):
        try:
            meta, bars = _fetch_series(market, symbol, "5M")
            if not bars:
                raise ValueError("No valid trade bars")
            precise_price = _price(meta["regularMarketPrice"])
            last = _cents(precise_price)
            asof = int(meta["regularMarketTime"])
            regular = meta.get("currentTradingPeriod", {}).get("regular", {})
            current_day = datetime.fromtimestamp(asof, _zone(market)).date()
            earlier = [item["close"] for item in bars if datetime.fromtimestamp(item["time"], _zone(market)).date() < current_day]
            prior = _cents(_price(earlier[-1] if earlier else meta.get("chartPreviousClose")))
            if not last or asof <= 0:
                raise ValueError("No valid last price")
            record = {"price": last, "quote_price": str(precise_price), "change": last - prior if prior else None, "bid": None, "ask": None,
                      "asof": asof, "session_start": int(regular.get("start") or 0),
                      "session_end": int(regular.get("end") or 0), "source": "yahoo_delayed"}
            with self._lock:
                previous = self._quotes.get((market, symbol))
                if not previous or previous["asof"] <= asof:
                    self._quotes[(market, symbol)] = record
                self._charts[(market, symbol, "5M")] = (time.monotonic(), bars)
            self._observe(market, symbol, success=True)
        except PROVIDER_FAILURES as failure:
            self._observe(market, symbol, failure=self._failure_code(failure))
            LOG.info("Quote currently unavailable for %s:%s", market, symbol)

    def _refresh_alpaca(self):
        from .pilot_session import regular_session

        broker = paper_for("paper-es@example.test")
        if not broker:
            self._observe("US", "*", failure="not_configured")
            return
        symbols = [row[0] for row in LISTINGS["US"]]
        try:
            snapshots = broker.delayed_stock_snapshots(symbols)
        except PROVIDER_FAILURES as failure:
            self._observe("US", "*", failure=self._failure_code(failure))
            LOG.info("Alpaca delayed snapshots currently unavailable")
            return
        for symbol in symbols:
            try:
                snapshot = snapshots[symbol]
                trade = snapshot["latestTrade"]
                asof = _alpaca_timestamp(trade["t"])
                precise = _price(trade["p"])
                last = _cents(precise)
                if last is None or asof > time.time() - ALPACA_DELAY_SECONDS:
                    continue
                opening, closing = regular_session("US", asof) or (0, 0)
                prior = _cents(_price((snapshot.get("prevDailyBar") or {}).get("c")))
                quote = {"price": last, "quote_price": str(precise), "asof": asof,
                         "change": last - prior if prior else None, "bid": None, "ask": None,
                         "session_start": opening, "session_end": closing, "source": ALPACA_DELAYED}
                with self._lock:
                    previous = self._quotes.get(("US", symbol))
                    if not previous or previous["asof"] <= asof:
                        self._quotes[("US", symbol)] = quote
                self._observe("US", symbol, success=True)
            except PROVIDER_FAILURES as failure:
                self._observe("US", symbol, failure=self._failure_code(failure))
                LOG.info("Alpaca delayed quote unavailable for %s", symbol)

    @staticmethod
    def _failure_code(failure):
        code = getattr(failure, "code", None)
        if code in {401, 403}:
            return "permission"
        if code == 429:
            return "rate_limited"
        return "provider_error"

    def _observe(self, market, symbol, *, success=False, failure=None):
        timestamp = int(time.time())
        with self._lock:
            key = (market, symbol)
            last_success = timestamp if success else self._health.get(key, (None, None, None))[0]
            self._health[key] = (last_success, timestamp, failure)

    def market_health(self, timestamp):
        from .pilot_session import regular_session

        with self._lock:
            health = self._health.copy()
        known = []
        for market, listings in LISTINGS.items():
            source = market_source(market)
            session = regular_session(market, timestamp)
            opened = bool(session and session[0] <= timestamp < session[1])
            quotes = [self.quote(market, row[0], timestamp) for row in listings]
            latest = max((quote["asof"] for quote in quotes if quote["asof"] is not None), default=None)
            observations = [value for key, value in health.items() if key[0] == market]
            success = max((row[0] for row in observations if row[0] is not None), default=None)
            failure = max(observations, key=lambda row: row[1])[2] if observations else None
            if source == "demo_replay":
                status, latest, success = "demo", timestamp, timestamp
            elif source == "disabled" or latest is None:
                status = "unavailable"
                failure = failure or ("disabled" if source == "disabled" else "no_prices")
            elif not opened:
                status = "closed"
            elif any(quote["match_price"] is not None for quote in quotes):
                status = "available"
            elif all(quote["source"] in {pilot_twelve.DAILY_SOURCE, "unavailable"} for quote in quotes):
                status = "eod"
            else:
                status = "stale"
            known.append((market, source, status, latest, timestamp, success, failure))
        return known

    def _refresh_fx(self):
        now = time.monotonic()
        with self._lock:
            if self._fx and now - self._fx[0] < 900:
                return
        try:
            values, day = _fetch_ecb()
            with self._lock:
                self._fx = (now, values, day)
        except PROVIDER_FAILURES:
            LOG.info("ECB reference rates currently unavailable")

    def quote(self, market, symbol, timestamp):
        with self._lock:
            record = self._quotes.get((market, symbol))
        if record is None:
            return {"price": None, "change": None, "bid": None, "ask": None, "asof": None,
                    "source": "unavailable", "stale": True, "match_price": None}
        age = timestamp - record["asof"]
        is_current = record["session_start"] <= record["asof"] <= timestamp < record["session_end"]
        if record["source"] == ALPACA_DELAYED:
            can_match = is_current and ALPACA_DELAY_SECONDS <= age <= SESSION_QUOTE_MAX_AGE
        elif record["source"] == pilot_twelve.SOURCE:
            delay = pilot_twelve.DELAY[market]
            can_match = is_current and delay <= age <= delay + 10 * 60
        else:
            can_match = record["source"] != pilot_twelve.DAILY_SOURCE and is_current and 0 <= age <= MATCH_MAX_AGE
        return {key: record[key] for key in ("price", "quote_price", "change", "bid", "ask", "asof", "source")} | {
            "stale": not can_match, "match_price": record["price"] if can_match else None,
            "session_start": record["session_start"], "session_end": record["session_end"],
        }

    def chart(self, market, symbol, interval):
        key = (market, symbol, interval)
        with self._lock:
            guard = self._chart_locks.setdefault(key, Lock())
        with guard:
            with self._lock:
                record = self._charts.get(key)
            if record and time.monotonic() - record[0] < CHART_MAX_AGE:
                return record[1][-100:]
            try:
                _, data = _fetch_series(market, symbol, interval)
                if data:
                    with self._lock:
                        self._charts[key] = (time.monotonic(), data)
                    return data[-100:]
            except PROVIDER_FAILURES:
                LOG.info("Chart currently unavailable for %s:%s %s", market, symbol, interval)
            return record[1][-100:] if record else []

    def fx(self):
        with self._lock:
            record = self._fx
        if record and 0 <= (datetime.now(timezone.utc).date() - date.fromisoformat(record[2])).days <= 7:
            return record[1], "ecb", record[2]
        return DEMO_FX, "demo_fixed", None


data = MarketData()


@asynccontextmanager
async def market_refresh(after_refresh=None):
    offline = offline_demo()

    def update():
        if not offline:
            data.refresh()
        if after_refresh:
            after_refresh()

    async def poll():
        while True:
            try:
                await asyncio.to_thread(update)
            except Exception:
                LOG.exception("Could not refresh pilot quotes and local orders")
            await asyncio.sleep(60)

    if offline and not after_refresh:
        yield
        return
    task = asyncio.create_task(poll())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

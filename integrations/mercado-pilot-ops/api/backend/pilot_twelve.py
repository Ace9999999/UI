"""Twelve Data time series for delayed prices and read-only entitlement checks."""

import json
import os
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from threading import Lock
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from .market import INTERVALS, MARKETS
from .paper import NoRedirect

SOURCE = "twelve_data_delayed"
DAILY_SOURCE = "twelve_data_eod"
DELAY = {"US": 15 * 60, "MX": 20 * 60, "RO": 15 * 60}
INTERVAL = {"1M": "1min", "5M": "5min", "15M": "15min", "1H": "1h",
            "4H": "4h", "1D": "1day", "1W": "1week"}
MIC = {"MX": "XMEX", "RO": "XBSE"}
NASDAQ_SYMBOLS = {"AAPL", "AMZN", "MSFT", "NVDA"}
ORIGIN = "https://api.twelvedata.com"
_opener = build_opener(NoRedirect())
_lock = Lock()
_requests = deque()


class DataError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(f"Twelve Data request error ({code})")


def _claim_credit():
    now = time.monotonic()
    try:
        limit = max(1, min(10000, int(os.environ.get("PILOT_TWELVE_REQUESTS_PER_MINUTE", "8"))))
    except ValueError:
        limit = 8
    with _lock:
        while _requests and now - _requests[0] >= 60:
            _requests.popleft()
        if len(_requests) >= limit:
            raise DataError(429)
        _requests.append(now)


def _request(params):
    key = os.environ.get("TWELVE_DATA_API_KEY", "").strip()
    if not key:
        raise DataError(401)
    _claim_credit()
    request = Request(f"{ORIGIN}/time_series?{urlencode(params)}", headers={
        "Authorization": f"apikey {key}", "Accept": "application/json",
    })
    try:
        with _opener.open(request, timeout=8) as result:
            content = result.read(750_001)
            if len(content) > 750_000:
                raise DataError(502)
            payload = json.loads(content)
    except HTTPError as error:
        with error:
            raise DataError(error.code) from None
    if payload.get("status") == "error":
        raise DataError(int(payload.get("code", 502)))
    return payload


def series(market, symbol, period, *, timestamp=None, count=100):
    from .pilot_data import _price, _zone
    from .pilot_session import regular_session

    intraday = period not in {"1D", "1W"}
    now = int(time.time()) if timestamp is None else timestamp
    cutoff = now - DELAY[market]
    mic = MIC.get(market, "XNGS" if symbol in NASDAQ_SYMBOLS else "XNYS")
    params = {"symbol": symbol, "mic_code": mic, "interval": INTERVAL[period],
              "outputsize": count, "order": "desc", "prepost": "false"}
    zone = timezone.utc if intraday else _zone(market)
    if intraday:
        seconds = 60 if period == "1M" else INTERVALS[period]
        params["timezone"] = "UTC"
        params["end_date"] = datetime.fromtimestamp(cutoff - seconds, zone).strftime("%Y-%m-%d %H:%M:%S")
    payload = _request(params)
    meta = payload["meta"]
    allowed_mics = {mic, "XNAS"} if mic == "XNGS" else {mic}
    if (meta["symbol"].upper() != symbol or meta["currency"] != MARKETS[market]["currency"]
            or meta["mic_code"] not in allowed_mics or meta["interval"] != INTERVAL[period]):
        raise DataError(422)
    bars = []
    for row in reversed(payload.get("values") or []):
        start = int(datetime.fromisoformat(row["datetime"]).replace(tzinfo=zone).timestamp())
        if intraday:
            asof = start + seconds
            if asof > cutoff:
                continue
        elif period == "1D":
            session = regular_session(market, start)
            if not session or session[1] > cutoff:
                continue
            asof = session[1]
        else:
            # A weekly candle is available for display once its exchange week has ended.
            if int((datetime.fromtimestamp(start, zone) + timedelta(days=7)).timestamp()) > cutoff:
                continue
            asof = start
        prices = [_price(row.get(field)) for field in ("open", "high", "low", "close")]
        if not all(prices):
            continue
        op, hi, lo, close = prices
        if lo <= min(op, close) <= max(op, close) <= hi:
            bars.append({"time": start, "asof": asof, "open": float(op), "high": float(hi),
                         "low": float(lo), "close": float(close), "volume": int(row.get("volume") or 0)})
    return bars


def _probe(market, symbol, period):
    try:
        bars = series(market, symbol, period, count=7)
        return ("available" if bars else "empty", bars[-1]["asof"] if bars else None)
    except DataError as failure:
        return (f"HTTP {failure.code}", None)
    except (OSError, KeyError, TypeError, ValueError):
        return ("unavailable", None)


if __name__ == "__main__":
    available = False
    for market, symbol in (("US", "AAPL"), ("MX", "AMXB"), ("RO", "TLV")):
        results = []
        for period in ("1M", "1D"):
            result, asof = _probe(market, symbol, period)
            available |= result == "available"
            timestamp = f" ({datetime.fromtimestamp(asof, timezone.utc):%Y-%m-%d %H:%M UTC})" if asof else ""
            results.append(f"{period}: {result}{timestamp}")
        print(f"{market} {symbol} | {' | '.join(results)}")
    raise SystemExit(0 if available else 1)

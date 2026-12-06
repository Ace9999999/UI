import json
import os
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID


class BrokerError(Exception):
    def __init__(self, status=0, reason=None):
        self.status = status
        self.reason = reason


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def price_units(value, factor=100):
    try:
        number = Decimal(str(value))
        if number.is_finite() and 0 < number <= 1_000_000_000:
            return int((number * factor).to_integral_value(rounding=ROUND_HALF_UP))
    except (ValueError, InvalidOperation):
        pass
    return None


class AlpacaPaper:
    # Order transport is fixed to the Paper host. The data host is used only for quotes.
    origin = "https://paper-api.alpaca.markets"
    data_origin = "https://data.alpaca.markets"

    def __init__(self, account_id, key, secret):
        self.account_id = account_id
        self._headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret, "Accept": "application/json"}
        self._opener = build_opener(NoRedirect())

    def _request(self, path, method="GET", body=None, *, data=False):
        payload = None if body is None else json.dumps(body).encode()
        headers = self._headers if payload is None else {**self._headers, "Content-Type": "application/json"}
        request = Request((self.data_origin if data else self.origin) + path, data=payload, headers=headers, method=method)
        try:
            with self._opener.open(request, timeout=5) as response:
                content = response.read(1_000_001)
                if len(content) > 1_000_000:
                    raise BrokerError()
                return json.loads(content) if content else None
        except HTTPError as error:
            status = error.code
            with error:
                try:
                    payload = json.loads(error.read(12_000))
                    reason = str(payload.get("message", "")).casefold()
                except (ValueError, OSError, AttributeError):
                    reason = ""
            # Unknown outcomes and possible duplicate IDs must be reconciled by client ID.
            definitive = status in (401, 403) or (status in (400, 422) and reason
                                                and "client_order_id" not in reason and "duplicate" not in reason)
            raise BrokerError(status, "broker_rejected" if definitive else None) from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise BrokerError() from None

    def account(self):
        response = self._request("/v2/account")
        if (not isinstance(response, dict) or response.get("id") != self.account_id
                or response.get("status") != "ACTIVE" or response.get("trading_blocked")
                or response.get("account_blocked") or response.get("currency") != "USD"):
            raise BrokerError(reason="paper_unready")
        return response

    def empty(self):
        positions = self._request("/v2/positions")
        orders = self._request("/v2/orders?status=open&limit=1")
        return positions == [] and orders == []

    def position_marks(self):
        response = self._request("/v2/positions")
        if not isinstance(response, list):
            raise BrokerError()
        result = {}
        for position in response:
            if isinstance(position, dict) and position.get("asset_class") == "us_equity":
                symbol = position.get("symbol")
                price = price_units(position.get("current_price"))
                if isinstance(symbol, str) and price:
                    result[symbol] = price
        return result

    def quote(self, symbol, side):
        try:
            data = self._request(f"/v2/stocks/{symbol}/quotes/latest?feed=iex", data=True)["quote"]
            timestamp = datetime.fromisoformat(data["t"].replace("Z", "+00:00"))
            age = (datetime.now(timezone.utc) - timestamp).total_seconds()
            value = price_units(data["ap" if side == "buy" else "bp"], factor=1_000_000)
            return value if -5 <= age <= 90 else None
        except (BrokerError, KeyError, TypeError, ValueError, AttributeError):
            return None

    def delayed_stock_snapshots(self, symbols):
        query = urlencode({"symbols": ",".join(symbols), "feed": "delayed_sip"})
        return self._request(f"/v2/stocks/snapshots?{query}", data=True)

    def delayed_stock_bars(self, symbol, timeframe, start, end):
        query = urlencode({"timeframe": timeframe, "start": start, "end": end, "feed": "sip",
                           "adjustment": "split", "limit": 1000, "sort": "desc"})
        return self._request(f"/v2/stocks/{symbol}/bars?{query}", data=True)["bars"]

    def place(self, order):
        body = {"client_order_id": order["id"], "symbol": order["symbol"],
                "side": order["side"], "type": order["kind"], "qty": str(order["quantity"]),
                "time_in_force": "day"}
        if order["limit_price"] is not None:
            body["limit_price"] = str(Decimal(order["limit_price"]) / 100)
        return self._request("/v2/orders", method="POST", body=body)

    def lookup(self, identifier):
        return self._request("/v2/orders:by_client_order_id?" + urlencode({"client_order_id": identifier}))

    def cancel(self, broker_id):
        return self._request(f"/v2/orders/{UUID(broker_id)}", method="DELETE")


@lru_cache(maxsize=2)
def _mappings(path):
    if not path:
        return {}
    result = {}
    ids, keys = set(), set()
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Expected a paper account mapping object")
    for login, entry in raw.items():
        identifier = str(UUID(entry["account_id"]))
        key = os.environ.get(entry["key_env"])
        secret = os.environ.get(entry["secret_env"])
        if not key or not secret or identifier in ids or key in keys or login.lower() in result:
            raise ValueError("Paper accounts must have distinct IDs and dedicated configured keys")
        result[login.lower()] = AlpacaPaper(identifier, key, secret)
        ids.add(identifier)
        keys.add(key)
    return result


def paper_for(login):
    if os.environ.get("PILOT_MARKET_MODE") == "twelve_data":
        return None
    try:
        return _mappings(os.environ.get("PILOT_ALPACA_MAP")).get(login)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def mapping_valid():
    try:
        _mappings(os.environ.get("PILOT_ALPACA_MAP"))
        return True
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False

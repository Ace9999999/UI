import os
from datetime import date, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

from dateutil.easter import EASTER_ORTHODOX, easter
from fastapi import HTTPException

from .market import MARKETS
from .pilot_data import ALPACA_DELAYED, ALPACA_DELAY_SECONDS, SESSION_QUOTE_MAX_AGE, _zone, market_source
from .pilot_twelve import DAILY_SOURCE, SOURCE as TWELVE_DATA

REPLAY_DEPTH = 100
CALENDARS = {"US": "XNYS", "RO": "XBSE", "MX": "XMEX"}
NEW_YORK = ZoneInfo("America/New_York")
BVB_EXTRA_CLOSURES = {date(2026, 12, 24), date(2026, 12, 31)}


def enabled():
    return os.environ.get("PILOT_STOCK_SESSIONS") == "1" or any(
        market_source(market) in {ALPACA_DELAYED, TWELVE_DATA, DAILY_SOURCE} for market in MARKETS)


def require_fresh_quotes(market):
    return market_source(market) in {TWELVE_DATA, DAILY_SOURCE, "disabled"} or (
        os.environ.get("PILOT_REQUIRE_FRESH_QUOTES") == "1" and market_source(market) != "demo_replay")


@lru_cache(maxsize=12)
def calendar(market, year):
    import exchange_calendars as xcals

    start, end = f"{year - 1}-01-01", f"{year + 1}-12-31"
    if market != "RO":
        return xcals.get_calendar(CALENDARS[market], start=start, end=end)

    # Compute Orthodox offsets as dates for pandas versions that cannot apply
    # the upstream OrthodoxEaster offset to a DatetimeIndex.
    from pandas import Timestamp
    from pandas.tseries.holiday import Holiday
    from exchange_calendars.exchange_calendar_xbse import XBSEExchangeCalendar, HolidayCalendar

    class BucharestCalendar(XBSEExchangeCalendar):
        @property
        def regular_holidays(self):
            fixed = [rule for rule in super().regular_holidays.rules if rule.offset is None]
            return HolidayCalendar(fixed + [Holiday("Epiphany", month=1, day=6),
                                            Holiday("Saint John", month=1, day=7)])

        @property
        def adhoc_holidays(self):
            holidays = set(BVB_EXTRA_CLOSURES)
            for related_year in range(year - 1, year + 2):
                sunday = easter(related_year, EASTER_ORTHODOX)
                holidays.update(sunday + timedelta(days=offset) for offset in (-2, 1, 50))
            return [Timestamp(day) for day in sorted(holidays)]

    return BucharestCalendar(start=Timestamp(start), end=Timestamp(end))


def regular_session(market, timestamp):
    day = datetime.fromtimestamp(timestamp, _zone(market)).date()
    exchange = calendar(market, day.year)
    label = day.isoformat()
    if not exchange.is_session(label):
        return None
    opening = int(exchange.session_open(label).timestamp())
    closing = int(exchange.session_close(label).timestamp())
    if market == "MX" and day.year >= 2023 and datetime.fromtimestamp(opening, NEW_YORK).dst():
        opening -= 3600
        closing -= 3600
    return opening, closing


def active_session(market, timestamp):
    session = regular_session(market, timestamp)
    if not session or not session[0] <= timestamp < session[1]:
        raise HTTPException(409, "market_closed")
    return session


def execution_tick(quote, timestamp, opening, closing):
    asof = quote.get("asof")
    if quote.get("stale") or not isinstance(asof, int) or not opening <= asof <= timestamp < closing:
        return None
    if quote.get("source") == "demo_replay":
        return asof // 4 * 4
    source = quote.get("source")
    age = timestamp - asof
    if source == TWELVE_DATA and quote.get("match_price") is not None:
        return asof
    if source == ALPACA_DELAYED and age < ALPACA_DELAY_SECONDS:
        return None
    if source in {"yahoo_delayed", ALPACA_DELAYED} and 0 <= age <= SESSION_QUOTE_MAX_AGE:
        if quote.get("session_start", closing) <= asof and timestamp < quote.get("session_end", opening):
            return asof
    return None

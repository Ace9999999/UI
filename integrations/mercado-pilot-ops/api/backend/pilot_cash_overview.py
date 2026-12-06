"""Booked customer cash movements for the operations home page."""

import json
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException

from . import pilot_activity, pilot_review_policy, pilot_suboperators
from .pilot_store import now, store


BOOKED = """WITH activity_owners(id) AS (
    SELECT u.id FROM pilot_users u WHERE u.role='tester'
    AND (:scope IS NULL OR EXISTS (SELECT 1 FROM pilot_suboperator_customers sc
        JOIN pilot_suboperators s ON s.user_id=sc.operator_id AND s.enabled=1
        WHERE sc.customer_id=u.id AND sc.operator_id=:scope))
), """ + pilot_activity.EVENTS + """,
booked AS (
    SELECT * FROM events e WHERE e.cash_delta<>0 AND e.currency=:currency
    AND e.created>=:start AND e.created<:end
    AND CASE :category
        WHEN 'funding' THEN e.source IN ('deposit','withdrawal')
        WHEN 'loan' THEN e.source='loan'
        WHEN 'trading' THEN e.source IN ('stock','fx','quant','fund','block','ipo')
        WHEN 'capital' THEN e.source='capital'
        ELSE 1 END
)
"""


def overview(user, *, currency, days, offset, operator_id, timezone, category="all"):
    try:
        zone = ZoneInfo(timezone)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise HTTPException(422, "invalid_timezone") from error
    today = datetime.fromtimestamp(now(), zone).date()
    dates = [today - timedelta(days=days-1-index) for index in range(days)]
    start = int(datetime.combine(dates[0], time.min, zone).timestamp())
    end = int(datetime.combine(today + timedelta(days=1), time.min, zone).timestamp())
    with store() as db:
        primary = pilot_review_policy.is_primary(db, user)
        scope = operator_id if primary else user["id"]
        if not primary and (operator_id is not None or user["role"] != "suboperator"
                            or not pilot_suboperators.enabled(db, user["id"])
                            or "funding" not in pilot_suboperators.permissions_for(db, user["id"])):
            raise HTTPException(403, "cash_overview_forbidden")
        params = dict(currency=currency, start=start, end=end, scope=scope, offset=offset, category=category,
                      **pilot_activity.MARKET_PARAMS)
        db.create_function("posting_day", 1, lambda stamp: datetime.fromtimestamp(stamp, zone).date().isoformat(),
                           deterministic=True)
        daily = db.execute(BOOKED + """SELECT posting_day(e.created) AS day,
                SUM(MAX(e.cash_delta,0)) AS inbound,SUM(MAX(-e.cash_delta,0)) AS outbound
                FROM booked e GROUP BY day""", params).fetchall()
        rows = db.execute(BOOKED + """SELECT e.id,e.created,e.cash_delta,e.reference AS request_id,
                e.owner AS user_id,e.source AS kind,e.event,u.login,
                (SELECT a.login FROM pilot_users a WHERE a.id=e.actor) AS approver,
                (SELECT json_group_array(o.login) FROM pilot_suboperator_customers sc
                    JOIN pilot_users o ON o.id=sc.operator_id
                    JOIN pilot_suboperators s ON s.user_id=sc.operator_id AND s.enabled=1
                    WHERE sc.customer_id=e.owner AND (:primary OR sc.operator_id=:scope)) AS operators
                FROM booked e JOIN pilot_users u ON u.id=e.owner
                ORDER BY e.created DESC,e.id DESC LIMIT 21 OFFSET :offset""", params | {"primary": primary}).fetchall()
        operators = [dict(row) for row in db.execute("""SELECT u.id,u.login FROM pilot_suboperators s
            JOIN pilot_users u ON u.id=s.user_id WHERE s.enabled=1 ORDER BY u.login""")] if primary else []
    values = {row["day"]: (row["inbound"], row["outbound"]) for row in daily}
    trend = []
    for date in dates:
        day = date.isoformat()
        inbound, outbound = values.get(day, (0,0))
        trend.append(dict(day=day, inbound=inbound, outbound=outbound))
    return {"primary": primary, "currency": currency, "trend": trend, "operators": operators,
            "items": [dict(row) | {"operators": json.loads(row["operators"])} for row in rows[:20]],
            "next_offset": offset + 20 if len(rows) > 20 else None}

from fastapi import HTTPException

BASIS = 10_000
ANNUAL_RATE_BPS = 1_200
MAINTENANCE_BPS = 3_000
COLLATERAL_MULTIPLE = 2
DAYS_PER_YEAR = 365


def eligibility(available):
    return {
        "wallets": [{"currency": currency, "available": cash, "limit": cash // COLLATERAL_MULTIPLE}
                    for currency, cash in available.items()],
        "annual_rate_bps": ANNUAL_RATE_BPS, "maintenance_bps": MAINTENANCE_BPS,
        "collateral_multiple": COLLATERAL_MULTIPLE, "max_days": DAYS_PER_YEAR,
    }


def estimate(currency, principal, days, drop_bps, available):
    cash = available[currency]
    collateral = principal * COLLATERAL_MULTIPLE
    if collateral > cash:
        raise HTTPException(409, "margin_limit_exceeded")
    interest_denominator = DAYS_PER_YEAR * BASIS
    numerator = principal * ANNUAL_RATE_BPS * days
    interest = (numerator + interest_denominator - 1) // interest_denominator
    exposure = collateral + principal
    repayment = principal + interest
    stressed_value = exposure * (BASIS - drop_bps) // BASIS
    stressed_equity = stressed_value - repayment
    below_threshold = stressed_value == 0 or stressed_equity * BASIS < stressed_value * MAINTENANCE_BPS
    return {
        "currency": currency, "principal": principal, "days": days, "drop_bps": drop_bps,
        "available": cash, "limit": cash // COLLATERAL_MULTIPLE,
        "annual_rate_bps": ANNUAL_RATE_BPS, "maintenance_bps": MAINTENANCE_BPS,
        "collateral": collateral, "exposure": exposure, "interest": interest, "repayment": repayment,
        "stressed_value": stressed_value, "stressed_equity": stressed_equity,
        "stressed_equity_bps": stressed_equity * BASIS // stressed_value if stressed_value else None,
        "below_threshold": below_threshold,
    }

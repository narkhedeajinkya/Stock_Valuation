"""Checks that flag suspicious data. Only unreliable operating income is removed."""
from __future__ import annotations

from datetime import date
from typing import Any, Optional


OPERATING_TOLERANCE = 0.10


def _value(records: dict, name: str):
    return records.get(name, {}).get("value")


def check_balance_sheet(periods: dict, label: str) -> list[str]:
    warnings = []
    for period, records in periods.items():
        assets = _value(records, "total_assets")
        debts = _value(records, "total_liabilities")
        equity = _value(records, "total_equity")
        if None not in (assets, debts, equity) and abs(assets - debts - equity) > 0.01 * abs(assets):
            warnings.append(f"{label} {period}: assets differ from liabilities + equity")
    return warnings


def check_free_cash_flow(periods: dict, label: str) -> list[str]:
    warnings = []
    for period, records in periods.items():
        ocf = _value(records, "operating_cash_flow")
        capex = _value(records, "capital_expenditure")
        fcf = _value(records, "free_cash_flow")
        if None not in (ocf, capex, fcf) and abs(ocf - capex - fcf) > 0.01 * max(abs(ocf), 1):
            warnings.append(f"{label} {period}: reported free cash flow differs from "
                            "operating cash flow - capex")
    return warnings


def drop_bad_operating_income(periods: dict, label: str) -> list[str]:
    """EBIT adds other income to operating income, so operating income well above
    EBIT points to costs missing from the provider's operating figure. It is
    removed rather than shown."""
    bad = []
    for period, records in periods.items():
        operating, ebit = _value(records, "operating_income"), _value(records, "ebit")
        if None not in (operating, ebit) and operating - ebit > OPERATING_TOLERANCE * abs(ebit):
            del records["operating_income"]
            bad.append(period)
    if not bad:
        return []
    return [f"{label}: operating income is far above EBIT, so it was treated as unreliable "
            f"and left out ({', '.join(bad)})"]


def check_gaps(periods: dict, label: str, max_days: int) -> list[str]:
    dates = [date.fromisoformat(p) for p in periods]
    return [f"{label}: period missing between {a} and {b}"
            for a, b in zip(dates, dates[1:]) if (b - a).days > max_days]


def check_price_age(prices: Any, valuation_date: Optional[str]) -> list[str]:
    if prices is None:
        return ["No usable price data"]
    target = date.fromisoformat(valuation_date) if valuation_date else date.today()
    age = (target - prices.index[-1].date()).days
    return [f"Latest price is {age} days older than the valuation date"] if age > 7 else []

"""Converts statement figures into the share-price currency.

Balance-sheet figures use the rate at the period end; income and cash-flow
figures use the average rate over the period. A figure with no usable rate is
left out, never kept in the old currency beside converted ones.
"""
from __future__ import annotations

from datetime import date, timedelta
from statistics import mean, median
from typing import Any, Optional

import pandas as pd

MIN_DAYS = {"annual": 200, "quarterly": 50}   # rates needed for a period average
LENGTH = {"annual": {"years": 1}, "quarterly": {"months": 3}}
MAX_GAP = 10                                   # days allowed before a period end
BAD_TICK = (0.8, 1.25)                         # ignored: far from the window median


def daily_rates(frame: Any) -> dict[date, float]:
    """{day: closing rate} from a price table, or {} if there is none."""
    if frame is None or getattr(frame, "empty", True) or "Close" not in frame:
        return {}
    return {stamp.date(): float(value) for stamp, value in frame["Close"].items()
            if pd.notna(value) and value > 0}


def _clean(values: list) -> list:
    if not values:
        return []
    middle = median(values)
    return [v for v in values if BAD_TICK[0] * middle <= v <= BAD_TICK[1] * middle]


def closing_rate(rates: dict, end: date) -> Optional[float]:
    nearby = [(d, v) for d, v in rates.items() if end - timedelta(days=MAX_GAP) <= d <= end]
    good = set(_clean([v for _, v in nearby]))
    usable = [(d, v) for d, v in nearby if v in good]
    return max(usable)[1] if usable else None


def average_rate(rates: dict, end: date, basis: str) -> Optional[float]:
    start = (pd.Timestamp(end) - pd.DateOffset(**LENGTH[basis])).date()
    window = _clean([v for d, v in rates.items() if start < d <= end])
    return mean(window) if len(window) >= MIN_DAYS[basis] else None


def convert_statements(statements: dict, rates: dict, source: str,
                       target: str) -> tuple[int, dict]:
    """Changes the records in place. Returns (figures left out, rates used)."""
    dropped, used = 0, {}
    for basis, tables in statements.items():
        for statement, periods in tables.items():
            at_end = statement == "balance_sheet"
            for period, records in periods.items():
                end = date.fromisoformat(period)
                rate = closing_rate(rates, end) if at_end else average_rate(rates, end, basis)
                how = "rate at period end" if at_end else "average rate over the period"
                for name in list(records):
                    record = records[name]
                    if not record["unit"].startswith(source):
                        continue            # share counts stay as they are
                    if rate is None:
                        del records[name]
                        dropped += 1
                        continue
                    records[name] = {
                        **record, "value": record["value"] * rate,
                        "unit": record["unit"].replace(source, target, 1),
                        "status": "approximate", "confidence": "medium",
                        "notes": [*record["notes"],
                                  f"Converted from {source} at {rate:.2f}, {how}"]}
                if rate is not None:
                    key = "closing" if at_end else "average"
                    used.setdefault(f"{basis} {period}", {})[key] = round(rate, 4)
    return dropped, used


PLAUSIBLE_PE = (3.0, 300.0)


def _close(value: float, expected: float) -> bool:
    return 0.4 <= value / expected <= 2.5


def already_in_price_currency(eps: Optional[float], price: Optional[float],
                              trailing_eps: Optional[float],
                              rate: Optional[float]) -> Optional[bool]:
    """Checks the provider's currency label against the figures themselves.

    True: the statements are already in the share-price currency. False: they
    really are foreign. None: the figures cannot settle it. 'eps' is the latest
    annual EPS as delivered, 'rate' the latest exchange rate.
    """
    if not eps or not rate or rate <= 0 or 0.4 <= rate <= 2.5:
        return None  # the two readings are too close to tell apart
    eps = abs(eps)
    if price:
        low, high = PLAUSIBLE_PE
        as_delivered = low <= price / eps <= high
        converted = low <= price / (eps * rate) <= high
        if as_delivered != converted:
            return as_delivered
    if trailing_eps:
        if _close(abs(trailing_eps), eps):
            return True
        if _close(abs(trailing_eps), eps * rate):
            return False
    return None

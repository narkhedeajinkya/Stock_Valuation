"""Turn raw yfinance tables into {period: {metric: record}}."""
from __future__ import annotations

from typing import Any

from math import isfinite

import pandas as pd

from helpers.data_recovery.recovery_engine import make_metric


def normalize_statement(frame: Any, aliases: dict, unit: str) -> dict[str, dict]:
    """Periods are ISO period-end dates, oldest first. Blank cells are left out."""
    if frame is None or frame.empty:
        return {}
    periods: dict[str, dict] = {}
    for column in sorted(frame.columns):
        period = str(pd.Timestamp(column).date())
        values = frame[column]
        records = periods.get(period, {})
        for name, labels in aliases.items():
            for label in labels:
                if label not in values.index or name in records:
                    continue
                raw = values[label]
                if isinstance(raw, pd.Series):  # duplicated row label
                    raw = raw.dropna().iloc[0] if raw.notna().any() else None
                number = pd.to_numeric(raw, errors="coerce")
                if pd.isna(number):
                    continue
                number, notes = float(number), []
                if name == "capital_expenditure" and number < 0:
                    number, notes = -number, ["Sign changed: stored as a positive outflow"]
                metric_unit = {"eps": f"{unit}_PER_SHARE",
                               "diluted_shares": "SHARES"}.get(name, unit)
                records[name] = make_metric(number, metric_unit, period, "reported",
                                            "yfinance", "high", notes=notes)
        if records:
            periods[period] = records
    return periods


def normalize_prices(frame: Any) -> Any:
    """Oldest first, one row per date, only positive closing prices."""
    if frame is None or frame.empty:
        return None
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    frame = frame[frame["Close"] > 0]
    return None if frame.empty else frame


def price_ranges(full_history: Any, recent_history: Any) -> dict:
    """Daily intraday extremes. Only the maximum-history fetch supplies all-time values."""
    def extremes(frame: Any) -> dict:
        result = {}
        if frame is None or frame.empty:
            return result
        for label, column, find in (("high", "High", "idxmax"), ("low", "Low", "idxmin")):
            if column not in frame:
                continue
            values = pd.to_numeric(frame[column], errors="coerce").dropna()
            values = values[(values > 0) & values.map(isfinite)]
            if not values.empty:
                day = getattr(values, find)()
                result[label] = {"price": float(values.loc[day]), "date": day.date().isoformat()}
        if result:
            result["from"] = frame.index[0].date().isoformat()
            result["through"] = frame.index[-1].date().isoformat()
        return result

    full = normalize_prices(full_history)
    recent = recent_history if recent_history is not None else full
    trailing = None
    if recent is not None:
        end = recent.index[-1]
        trailing = recent[recent.index > end - pd.DateOffset(weeks=52)]
    return {"all_time": extremes(full), "last_52_weeks": extremes(trailing)}

"""Works out which valuation assumptions apply to one stock, and where each came from.

Order of preference: the stock's own entry under "stocks" in assumptions.json,
then the general defaults. Capital spending has no general default: unless set
for the stock, it comes from the company's own accounts.
"""
from __future__ import annotations

from typing import Optional

SCENARIO_KEYS = ("growth", "wacc", "terminal_growth")
SINGLE_KEYS = ("tax_rate", "weights", "weights_financial")
CAPEX_KEYS = ("capex_start", "capex_end")
OPTIONAL_KEYS = ("terminal_roic",)
CAPEX_YEARS = 3


def capex_history(metrics: dict, years: int = CAPEX_YEARS) -> tuple[Optional[float], int]:
    """(capital spending / revenue over the latest years, number of years used)."""
    spend = metrics.get("capital_expenditure", {}).get("annual", {})
    sales = metrics.get("revenue", {}).get("annual", {})
    periods = []
    for period in sorted(set(spend) & set(sales), reverse=True)[:years]:
        capex, revenue = spend[period].get("value"), sales[period].get("value")
        if capex is not None and revenue and revenue > 0:
            periods.append((abs(capex), revenue))
    if not periods:
        return None, 0
    return sum(c for c, _ in periods) / sum(r for _, r in periods), len(periods)


def resolve(settings: dict, ticker: str, metrics: dict,
            da_ratio: Optional[float]) -> tuple[dict, dict, list]:
    """Returns (assumptions, source of each, warnings)."""
    stock = settings.get("stocks", {}).get(ticker, {})
    own = stock.get("overrides", stock)
    defaults = settings.get("defaults", settings)
    values: dict = {}
    sources: dict = {}
    warnings: list = []

    for key in SCENARIO_KEYS:             # one scenario may be changed on its own
        values[key] = {**defaults[key], **own.get(key, {})}
        sources[key] = "stock_specific" if key in own else "default"
    for key in SINGLE_KEYS:
        values[key] = own.get(key, defaults[key])
        sources[key] = "stock_specific" if key in own else "default"

    for key in OPTIONAL_KEYS:
        if key in own:
            values[key], sources[key] = own[key], "stock_specific"

    unknown = sorted(set(own) - set(SCENARIO_KEYS + SINGLE_KEYS + CAPEX_KEYS + OPTIONAL_KEYS))
    if unknown:
        warnings.append(f"Unknown assumptions for {ticker} ignored: {', '.join(unknown)}")

    average, years = capex_history(metrics)
    for key in CAPEX_KEYS:
        if key in own:
            values[key], sources[key] = own[key], "stock_specific"
        else:
            values[key], sources[key] = None, "unavailable"
    if values["capex_start"] is None and average is not None:
        values["capex_start"], sources["capex_start"] = round(average, 4), "company_history"
    if values["capex_end"] is None and values["capex_start"] is not None:
        # held level, but never below depreciation: assets still need replacing
        values["capex_end"] = round(max(values["capex_start"], da_ratio or 0.0), 4)
        sources["capex_end"] = "company_history"
    if "company_history" in sources.values():
        warnings.append(f"Capital spending is based on the last {years} year(s) of accounts "
                        f"({values['capex_start']:.1%} of revenue at the start, "
                        f"{values['capex_end']:.1%} by year 5)")

    general = [k for k in SCENARIO_KEYS if sources[k] == "default"]
    if general:
        names = ", ".join(k.replace("_", " ") for k in general)
        warnings.append(f"General defaults, not chosen for {ticker}: {names}")
    return values, sources, warnings

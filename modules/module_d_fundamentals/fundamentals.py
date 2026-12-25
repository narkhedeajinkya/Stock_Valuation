"""Module D: Fundamental Analysis (growth, margins, consistency).

Uses only the normalized metrics from Module C. All results are percentages
with a period and formula; anything that cannot be calculated is 'unavailable'
with the reason.
"""
from __future__ import annotations

from datetime import date
from statistics import stdev
from typing import Optional

from helpers.data_recovery.recovery_engine import make_metric
from shared.schemas import ModuleResult, utc_now

TREND_BAND = 2.0           # growth must move by more than this (points) to change trend
SHARE_JUMP = 0.20          # a bigger change in share count makes EPS not comparable
OPERATING = ("operating_income", "ebitda")  # not meaningful for financial companies


def _unavailable(period: Optional[str], reason: str) -> dict:
    return make_metric(None, "PERCENT", period, "unavailable", None, "none", notes=[reason])


def _percent(value: float, period: str, formula: str) -> dict:
    return make_metric(round(value, 2), "PERCENT", period, "derived",
                       "derived_from_available_data", "medium", formula=formula)


def _years_before(periods, end: str, years: int) -> Optional[str]:
    """The period about 'years' years before 'end', if there is one."""
    target = date.fromisoformat(end)
    for period in periods:
        if abs((target - date.fromisoformat(period)).days - 365.25 * years) <= 45:
            return period
    return None


def growth(series: dict, end: Optional[str], years: int = 1) -> dict:
    """Year-on-year growth (years=1) or CAGR, ending at 'end'."""
    if end is None or end not in series:
        return _unavailable(end, "No value for the latest period")
    start = _years_before(series, end, years)
    if start is None:
        return _unavailable(end, f"No comparable period {years} year(s) earlier")
    first, last = series[start], series[end]
    if first["status"] != last["status"]:
        return _unavailable(end, "Periods are defined differently (reported vs derived)")
    old, new = first["value"], last["value"]
    if old <= 0 or (years > 1 and new <= 0):
        return _unavailable(end, "Growth is not meaningful from or to a loss or zero")
    if years == 1:
        return _percent((new / old - 1) * 100, end, f"value / value at {start} - 1")
    return _percent(((new / old) ** (1 / years) - 1) * 100, end,
                    f"{years}-year CAGR from {start}")


def growth_history(series: dict) -> dict:
    """{period: YoY growth %} wherever it can be calculated, oldest first."""
    results = {p: growth(series, p) for p in sorted(series)}
    return {p: r["value"] for p, r in results.items() if r["value"] is not None}


def trend(history: dict) -> str:
    values = list(history.values())
    if not values:
        return "unknown"
    if values[-1] < 0:
        return "declining"
    if len(values) < 2:
        return "growing"
    change = values[-1] - values[-2]
    if change > TREND_BAND:
        return "accelerating"
    if change < -TREND_BAND:
        return "decelerating"
    return "steady"


def streak(history: dict) -> dict:
    """Consecutive latest periods of growth or decline."""
    values = list(history.values())
    if not values:
        return {"direction": "unknown", "periods": 0}
    up = values[-1] >= 0
    count = 0
    for value in reversed(values):
        if (value >= 0) != up:
            break
        count += 1
    return {"direction": "growth" if up else "decline", "periods": count}


def volatility(history: dict) -> dict:
    values = list(history.values())
    if len(values) < 3:
        return _unavailable(None, "Needs at least 3 yearly growth figures")
    return _percent(stdev(values), list(history)[-1],
                    "standard deviation of yearly growth")


def margin(profit: dict, revenue: dict, period: Optional[str]) -> dict:
    if period is None or period not in profit or period not in revenue:
        return _unavailable(period, "Profit or revenue missing for this period")
    if revenue[period]["value"] <= 0:
        return _unavailable(period, "Revenue is zero or negative")
    return _percent(profit[period]["value"] / revenue[period]["value"] * 100, period,
                    "profit / revenue")


def _share_count_jumped(shares: dict, end: Optional[str]) -> bool:
    start = _years_before(shares, end, 1) if end in shares else None
    if start is None:
        return False
    return abs(shares[end]["value"] / shares[start]["value"] - 1) > SHARE_JUMP


def analyze_fundamentals(processed: ModuleResult) -> ModuleResult:
    """Run Module D on the result of Module C."""
    started = utc_now()
    run_id = processed.execution_metadata.get("run_id")

    def result(status: str, **kwargs) -> ModuleResult:
        return ModuleResult(
            module_id="D", status=status,
            execution_metadata={"run_id": run_id, "started_at": started,
                                "completed_at": utc_now()},
            **kwargs)

    if processed.status in ("failed", "skipped") or "metrics" not in processed.data:
        return result("skipped", errors=["Module C did not provide any data"])

    metrics = processed.data["metrics"]
    financial = processed.data["company"].get("sector") == "Financial Services"
    annual = {name: metrics.get(name, {}).get("annual", {}) for name in
              ("revenue", "operating_income", "ebitda", "net_income", "eps",
               "diluted_shares")}
    if financial:
        for name in OPERATING:
            annual[name] = {}
    revenue, income = annual["revenue"], annual["net_income"]
    if not revenue and not income:
        return result("failed", errors=["No annual revenue or net income"])

    # every figure is measured at the same year end
    end = max({*revenue, *income})
    warnings: list[str] = []
    histories = {name: growth_history(annual[name]) for name in
                 ("revenue", "net_income", "eps")}

    revenue_analysis = {
        "latest_revenue": revenue.get(end),
        "growth_1y": growth(revenue, end),
        "cagr_3y": growth(revenue, end, 3),
        "cagr_5y": growth(revenue, end, 5),
        "growth_history": histories["revenue"],
        "trend": trend(histories["revenue"]),
        "streak": streak(histories["revenue"]),
    }
    profit_analysis = {
        "latest_net_income": income.get(end),
        "growth_1y": growth(income, end),
        "cagr_3y": growth(income, end, 3),
        "operating_income_growth_1y": growth(annual["operating_income"], end),
        "ebitda_growth_1y": growth(annual["ebitda"], end),
        "operating_margin": margin(annual["operating_income"], revenue, end),
        "ebitda_margin": margin(annual["ebitda"], revenue, end),
        "net_profit_margin": margin(income, revenue, end),
        "net_margin_history": {p: margin(income, revenue, p)["value"]
                               for p in sorted(income)
                               if margin(income, revenue, p)["value"] is not None},
        "trend": trend(histories["net_income"]),
        "streak": streak(histories["net_income"]),
    }

    eps_growth = growth(annual["eps"], end)
    eps_volatility = volatility(histories["eps"])
    eps_trend = trend(histories["eps"])
    shares = annual["diluted_shares"]
    if any(_share_count_jumped(shares, period) for period in annual["eps"]):
        reason = ("Share count changed sharply (bonus, split or issue); "
                  "EPS may not be comparable")
        warnings.append(reason)
        eps_growth, eps_volatility = _unavailable(end, reason), _unavailable(end, reason)
        eps_trend = "unknown"
    earnings_analysis = {"eps_growth": eps_growth, "earnings_volatility": eps_volatility,
                         "trend": eps_trend}

    quality: list[str] = []
    sales = revenue_analysis["growth_1y"]["value"]
    profit = profit_analysis["growth_1y"]["value"]
    if sales is not None and profit is not None:
        if profit > sales + TREND_BAND:
            quality.append("Profit grew faster than revenue (margins expanding)")
        elif profit < sales - TREND_BAND:
            quality.append("Profit grew slower than revenue (margins under pressure)")
        else:
            quality.append("Profit grew broadly in line with revenue")
    for label, block in (("Revenue", revenue_analysis), ("Net income", profit_analysis)):
        run = block["streak"]
        if run["periods"] >= 2:
            quality.append(f"{label}: {run['periods']} consecutive years of {run['direction']}")

    core = {
        "revenue_growth_1y": revenue_analysis["growth_1y"],
        "revenue_cagr_3y": revenue_analysis["cagr_3y"],
        "net_income_growth_1y": profit_analysis["growth_1y"],
        "net_income_cagr_3y": profit_analysis["cagr_3y"],
        "net_profit_margin": profit_analysis["net_profit_margin"],
        "eps_growth": eps_growth,
    }
    if not financial:
        core["operating_margin"] = profit_analysis["operating_margin"]
    for name, metric in core.items():
        if metric["value"] is None:
            warnings.append(f"{name} unavailable: {metric['notes'][0]}")
    available = sum(metric["value"] is not None for metric in core.values())
    if revenue_analysis["cagr_5y"]["value"] is None:
        warnings.append("5-year revenue CAGR unavailable: not enough years of data")
    if financial:
        warnings.append("Financial company: operating and EBITDA figures are not used")

    coverage = {"available": available, "planned": len(core), "annual_periods": len(revenue)}
    data = {"revenue_analysis": revenue_analysis, "profit_analysis": profit_analysis,
            "earnings_analysis": earnings_analysis, "quality_indicators": quality,
            "warnings": warnings, "coverage": coverage}
    return result("completed" if available == len(core) else "partial", data=data,
                  warnings=warnings, input_coverage=coverage)

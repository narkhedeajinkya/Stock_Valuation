"""Module F: Historical Valuation (today's multiples against the company's own past).

Each month-end price is paired with the latest annual figures that would have been
public then (year end + PUBLICATION_LAG). Today's figures are never applied to
old prices.

  P/E        price / diluted EPS
  P/B        price / (book value / diluted shares)
  EV/EBITDA  (price * diluted shares + debt - cash) / EBITDA
  FCF yield  free cash flow / (price * diluted shares), in percent

Assumes Yahoo's 'Close' and the statement share counts are both restated for
splits and bonus issues; a sharp change in share count or a recent split stops that.
"""
from __future__ import annotations

from datetime import date, timedelta
from statistics import mean, median, quantiles
from typing import Any, Optional

from shared.schemas import ModuleResult, utc_now

PUBLICATION_LAG = timedelta(days=60)
US_PUBLICATION_LAG = timedelta(days=90)
MAX_AGE = timedelta(days=460)          # older figures mean a year is missing
MIN_OBSERVATIONS = 12
MIN_YEARS = 2
SHARE_JUMP = 0.20
HIGH, LOW = 75.0, 25.0                 # percentiles that count as outside the usual range


def _value(series: dict, period: str) -> Optional[float]:
    return series.get(period, {}).get("value")


def _month_ends(prices: Any) -> list[tuple[date, float]]:
    """Last close of each month, oldest first. The final item is the latest price."""
    months: dict[tuple[int, int], tuple[date, float]] = {}
    for stamp, close in prices["Close"].items():
        day = stamp.date()
        months[(day.year, day.month)] = (day, float(close))
    return [months[key] for key in sorted(months)]


def _public_period(periods: list[str], day: date, lag: timedelta = PUBLICATION_LAG) -> Optional[str]:
    """The newest year end already published on 'day'."""
    known = [p for p in periods if date.fromisoformat(p) + lag <= day]
    if not known or day - date.fromisoformat(max(known)) > MAX_AGE:
        return None
    return max(known)


def _multiples(annual: dict, cash_name: str) -> dict:
    """{ratio: function(price, period) -> value, or None if not meaningful}."""
    def get(name: str, period: str) -> Optional[float]:
        return _value(annual[name], period)

    def positive_ratio(top, bottom) -> Optional[float]:
        return None if top is None or bottom is None or bottom <= 0 else top / bottom

    def pe(price, p):
        return positive_ratio(price, get("eps", p))

    def pb(price, p):
        book, shares = get("book_value", p), get("diluted_shares", p)
        if book is None or not shares:
            return None
        return positive_ratio(price, book / shares)

    def ev_ebitda(price, p):
        parts = (get("diluted_shares", p), get("total_debt", p), get(cash_name, p))
        if None in parts:
            return None
        return positive_ratio(price * parts[0] + parts[1] - parts[2], get("ebitda", p))

    def fcf_yield(price, p):
        fcf, shares = get("free_cash_flow", p), get("diluted_shares", p)
        if fcf is None or not shares:
            return None
        return fcf / (price * shares) * 100

    return {"historical_pe": pe, "historical_pb": pb,
            "historical_ev_ebitda": ev_ebitda, "historical_fcf_yield": fcf_yield}


def _summarise(key: str, current: Optional[float], points: list) -> dict:
    """points = [(day, period, value)]."""
    values = [v for _, _, v in points]
    years = len({period for _, period, _ in points})
    block = {"current": None if current is None else round(current, 2),
             "average": None, "median": None, "low": None, "high": None,
             "p25": None, "p75": None,
             "percentile": None, "premium_discount": None,
             "observations": len(values), "financial_years": years,
             "from": str(points[0][0]) if points else None,
             "to": str(points[-1][0]) if points else None,
             "assessment": "insufficient_data"}
    if values:
        block.update(average=round(mean(values), 2), median=round(median(values), 2),
                     low=round(min(values), 2), high=round(max(values), 2))
    if len(values) > 1:
        lower, _, upper = quantiles(values, n=4, method="inclusive")
        block.update(p25=round(lower, 2), p75=round(upper, 2))
    if current is None or len(values) < MIN_OBSERVATIONS or years < MIN_YEARS:
        return block
    percentile = sum(v < current for v in values) / len(values) * 100
    block["percentile"] = round(percentile, 1)
    middle = median(values)
    if middle > 0:
        block["premium_discount"] = round((current / middle - 1) * 100, 1)
    if LOW < percentile < HIGH:
        block["assessment"] = "in_line_with_history"
    else:
        # for a yield, a high value means the shares are cheap
        expensive = (percentile >= HIGH) != (key == "historical_fcf_yield")
        block["assessment"] = "expensive_vs_history" if expensive else "cheap_vs_history"
    return block


def _overall(blocks: list[dict]) -> str:
    views = [b["assessment"] for b in blocks if b["assessment"] != "insufficient_data"]
    if not views:
        return "insufficient_data"
    for view in ("cheap_vs_history", "expensive_vs_history", "in_line_with_history"):
        if views.count(view) * 2 > len(views):
            return view
    return "mixed"


def analyze_historical_valuation(processed: ModuleResult) -> ModuleResult:
    """Run Module F on the result of Module C."""
    started = utc_now()
    run_id = processed.execution_metadata.get("run_id")

    def result(status: str, **kwargs) -> ModuleResult:
        return ModuleResult(
            module_id="F", status=status,
            execution_metadata={"run_id": run_id, "started_at": started,
                                "completed_at": utc_now()},
            **kwargs)

    if processed.status in ("failed", "skipped") or "metrics" not in processed.data:
        return result("skipped", errors=["Module C did not provide any data"])
    prices = processed.data["market_data"].get("historical_prices")
    if prices is None:
        return result("failed", errors=["No historical prices"])
    statements = processed.data.get("financial_statements", {}).get("currency")
    traded = (processed.data["market_data"].get("market_cap") or {}).get("unit")
    if statements and traded and statements != traded:
        return result("partial", data={"assessment": "insufficient_data"}, warnings=[
            f"Statements are in {statements} and share prices in {traded}; "
            "historical multiples cannot be calculated"])

    metrics = processed.data["metrics"]
    annual = {name: metrics.get(name, {}).get("annual", {}) for name in
              ("eps", "book_value", "diluted_shares", "ebitda", "total_debt",
               "cash_and_equivalents", "cash_and_investments", "free_cash_flow")}
    periods = sorted({p for series in annual.values() for p in series})
    if not periods:
        return result("failed", errors=["No annual financial figures"])
    warnings: list[str] = []

    shares = annual["diluted_shares"]
    ordered = sorted(shares)
    jumps = [later for earlier, later in zip(ordered, ordered[1:])
             if abs(shares[later]["value"] / shares[earlier]["value"] - 1) > SHARE_JUMP]
    if jumps:
        warnings.append(f"Share count changed sharply in {max(jumps)}; "
                        "earlier years are left out")
        periods = [p for p in periods if p >= max(jumps)]
    if "Stock Splits" in prices:
        recent = [s.date() for s, ratio in prices["Stock Splits"].items()
                  if ratio and str(s.date()) > periods[-1]]
        if recent:
            return result("partial", warnings=[
                f"Split or bonus on {max(recent)} is after the latest accounts; "
                "per-share figures cannot be matched to prices"],
                data={"assessment": "insufficient_data"})

    # one cash definition for every year
    cash_name = ("cash_and_investments"
                 if all(p in annual["cash_and_investments"] for p in annual["total_debt"])
                 and annual["total_debt"] else "cash_and_equivalents")
    # EBITDA must be defined the same way in every year compared
    ebitda = annual["ebitda"]
    if ebitda:
        def kind(metric: dict) -> tuple:  # a converted figure keeps its formula
            return metric.get("status"), metric.get("formula")

        latest_kind = kind(ebitda[max(ebitda)])
        same = {p: m for p, m in ebitda.items() if kind(m) == latest_kind}
        if len(same) < len(ebitda):
            warnings.append("Years with a differently defined EBITDA are left out")
        annual["ebitda"] = same

    multiples = _multiples(annual, cash_name)
    if processed.data["company"].get("sector") == "Financial Services":
        del multiples["historical_ev_ebitda"], multiples["historical_fcf_yield"]
        warnings.append("Financial company: EV/EBITDA and FCF yield are not used")

    month_ends = _month_ends(prices)
    (today, price_now), past = month_ends[-1], month_ends[:-1]
    exchange = processed.data["company"].get("exchange")
    lag = US_PUBLICATION_LAG if exchange in ("NYSE", "NASDAQ") else PUBLICATION_LAG
    period_now = _public_period(periods, today, lag)

    blocks: dict[str, dict] = {}
    for key, ratio in multiples.items():
        points = []
        for day, price in past:
            period = _public_period(periods, day, lag)
            value = None if period is None else ratio(price, period)
            if value is not None:
                points.append((day, period, value))
        current = None if period_now is None else ratio(price_now, period_now)
        blocks[key] = _summarise(key, current, points)
        if blocks[key]["assessment"] == "insufficient_data":
            warnings.append(f"{key}: not enough comparable history "
                            f"({blocks[key]['observations']} months, "
                            f"{blocks[key]['financial_years']} financial years)")

    years = max(b["financial_years"] for b in blocks.values())
    warnings.append(f"History covers only {years} financial years; monthly points are "
                    "not independent observations")
    warnings.append(f"Accounts may include later restatements; a {lag.days}-day publication "
                    "delay is assumed")

    usable = sum(b["assessment"] != "insufficient_data" for b in blocks.values())
    coverage = {"available": usable, "planned": len(blocks), "financial_years": years}
    data = {**blocks, "assessment": _overall(list(blocks.values())),
            "current_figures_period": period_now, "price_as_of": str(today),
            "cash_definition": cash_name, "warnings": warnings, "coverage": coverage}
    return result("completed" if usable == len(blocks) else "partial", data=data,
                  warnings=warnings, input_coverage=coverage)

"""Module G: Industry & Peer Comparison. No provider calls here.

Each company is passed in already processed by Modules C, D and E, so every
figure has the same definition:
  P/E        market cap / net income
  P/B        market cap / book value
  EV/EBITDA  (market cap + debt - cash) / (EBIT + depreciation and amortisation)
Using totals instead of per-share figures avoids split and bonus mismatches.
Minority interests are not added to enterprise value.
"""
from __future__ import annotations

from statistics import mean, median
from typing import NamedTuple, Optional

from shared.schemas import ModuleResult, utc_now

MULTIPLES = ("pe", "pb", "ev_ebitda")
# outside these, a multiple is more likely a data error than a valuation
PLAUSIBLE = {"pe": (1.0, 500.0), "pb": (0.1, 100.0), "ev_ebitda": (1.0, 200.0)}
METRICS = MULTIPLES + ("revenue_growth", "net_income_growth", "operating_margin",
                       "net_profit_margin", "roe", "roce", "debt_equity")
MIN_PEERS = 3       # fewer than this is not a usable median
BAND = 15.0         # premium or discount (%) that counts as different
OUTLIER = 3.0       # a multiple this many times above or below the median is flagged


class Package(NamedTuple):
    """One company's results from Modules C, D and E."""
    processed: ModuleResult
    fundamentals: ModuleResult
    health: ModuleResult


def _annual(metrics: dict, name: str, period: str) -> Optional[float]:
    return metrics.get(name, {}).get("annual", {}).get(period, {}).get("value")


def _ratio(top: Optional[float], bottom: Optional[float]) -> Optional[float]:
    if top is None or bottom is None or bottom <= 0 or top <= 0:
        return None  # a loss or negative equity makes the multiple meaningless
    return round(top / bottom, 2)


def _pick(result: ModuleResult, section: str, name: str) -> Optional[float]:
    return result.data.get(section, {}).get(name, {}).get("value")


def profile(package: Package, cash_name: str) -> dict:
    """Comparable figures for one company."""
    data = package.processed.data
    metrics = data["metrics"]
    periods = metrics.get("net_income", {}).get("annual", {})
    period = max(periods) if periods else None
    cap_record = data["market_data"].get("market_cap") or {}
    cap = cap_record.get("value")
    if data["financial_statements"]["currency"] != cap_record.get("unit"):
        cap = None  # statements and share price are in different currencies
    company = data["company"]

    def get(name: str) -> Optional[float]:
        return None if period is None else _annual(metrics, name, period)

    ebit, depreciation = get("ebit"), get("depreciation_amortization")
    ebitda = None if None in (ebit, depreciation) else ebit + abs(depreciation)
    debt, cash = get("total_debt"), get(cash_name)
    value = None if None in (cap, debt, cash) else cap + debt - cash
    financial = company.get("sector") == "Financial Services"
    fundamentals, health = package.fundamentals, package.health
    return {
        "ticker": company["ticker"], "industry": company.get("industry"),
        "financial": financial, "period": period,
        "pe": _ratio(cap, get("net_income")),
        "pb": _ratio(cap, get("book_value")),
        "ev_ebitda": None if financial else _ratio(value, ebitda),
        "revenue_growth": _pick(fundamentals, "revenue_analysis", "growth_1y"),
        "net_income_growth": _pick(fundamentals, "profit_analysis", "growth_1y"),
        "operating_margin": _pick(fundamentals, "profit_analysis", "operating_margin"),
        "net_profit_margin": _pick(fundamentals, "profit_analysis", "net_profit_margin"),
        "roe": _pick(health, "returns", "roe"),
        "roce": _pick(health, "returns", "roce"),
        "debt_equity": _pick(health, "debt_analysis", "debt_equity"),
    }


def _statistics(peers: list[dict]) -> dict:
    stats = {}
    for name in METRICS:
        values = [p[name] for p in peers if p[name] is not None]
        stats[f"median_{name}"] = round(median(values), 2) if values else None
        stats[f"average_{name}"] = round(mean(values), 2) if values else None
        stats[f"count_{name}"] = len(values)
    return stats


def _premium(target: dict, stats: dict, name: str) -> Optional[float]:
    middle = stats[f"median_{name}"]
    if target[name] is None or not middle or middle <= 0 or stats[f"count_{name}"] < MIN_PEERS:
        return None
    return round((target[name] / middle - 1) * 100, 1)


def _assessment(premiums: list[Optional[float]]) -> str:
    views = ["cheaper_than_peers" if p <= -BAND else
             "more_expensive_than_peers" if p >= BAND else "in_line_with_peers"
             for p in premiums if p is not None]
    if not views:
        return "insufficient_data"
    for view in views:
        if views.count(view) * 2 > len(views):
            return view
    return "mixed"


def compare_peers(target: Package, peers: list[Package]) -> ModuleResult:
    """Run Module G."""
    started = utc_now()
    run_id = target.processed.execution_metadata.get("run_id")

    def result(status: str, **kwargs) -> ModuleResult:
        return ModuleResult(
            module_id="G", status=status,
            execution_metadata={"run_id": run_id, "started_at": started,
                                "completed_at": utc_now()},
            **kwargs)

    def usable(package: Package) -> bool:
        return package.processed.status not in ("failed", "skipped") \
            and "metrics" in package.processed.data

    if not usable(target):
        return result("skipped", errors=["Module C did not provide any data"])
    if not peers:
        return result("skipped", errors=["No peers were given"])

    ticker = target.processed.data["company"]["ticker"]
    warnings: list[str] = []
    candidates: dict[str, Package] = {}
    for package in peers:
        if usable(package):
            name = package.processed.data["company"]["ticker"]
            if name != ticker:
                candidates[name] = package
        else:
            warnings.append("A peer had no usable data and was left out")

    everyone = [target, *candidates.values()]
    # one cash definition for all companies
    has_investments = all(
        package.processed.data["metrics"].get("cash_and_investments", {}).get("annual")
        for package in everyone)
    cash_name = "cash_and_investments" if has_investments else "cash_and_equivalents"

    for package in everyone:
        figures = package.processed.data
        reported = figures["financial_statements"]["currency"]
        traded = (figures["market_data"].get("market_cap") or {}).get("unit")
        if reported != traded:
            warnings.append(f"{figures['company']['ticker']}: P/E, P/B and EV/EBITDA left "
                            f"out, statements are in {reported} and price in {traded}")

    mine = profile(target, cash_name)
    others = [profile(package, cash_name) for package in candidates.values()]
    for package in everyone:
        label = package.processed.data["financial_statements"].get("mislabelled_currency")
        if label:
            warnings.append(f"{package.processed.data['company']['ticker']}: provider labels "
                            f"the statements {label}; the figures were not converted")
    for figures in (mine, *others):
        for name, (low, high) in PLAUSIBLE.items():
            if figures[name] is not None and not low <= figures[name] <= high:
                warnings.append(f"{figures['ticker']}: {name} of {figures[name]} is "
                                "implausible and was left out")
                figures[name] = None
    mismatched = [p["ticker"] for p in others if p["financial"] != mine["financial"]]
    if mismatched:
        warnings.append(f"Left out, financial and non-financial companies are not "
                        f"comparable: {', '.join(mismatched)}")
    others = [p for p in others if p["financial"] == mine["financial"]]
    if not others:
        return result("failed", errors=["No comparable peer data"], warnings=warnings)

    same = [p for p in others if p["industry"] and p["industry"] == mine["industry"]]
    different = [p["ticker"] for p in others if p not in same]
    if different:
        warnings.append(f"Different industry from the target: {', '.join(different)}")
    off_period = [p["ticker"] for p in others if p["period"] != mine["period"]]
    if off_period:
        warnings.append(f"Different financial year end: {', '.join(off_period)}")

    stats = _statistics(others)
    for name in MULTIPLES:
        middle = stats[f"median_{name}"]
        for peer in others:
            if middle and peer[name] and not 1 / OUTLIER <= peer[name] / middle <= OUTLIER:
                warnings.append(f"Outlier: {peer['ticker']} {name} {peer[name]} "
                                f"against a median of {middle}")
        if stats[f"count_{name}"] < MIN_PEERS:
            warnings.append(f"{name}: only {stats[f'count_{name}']} peers, "
                            "too few for a median comparison")

    premiums = {f"{n}_premium_discount": _premium(mine, stats, n) for n in MULTIPLES}
    rankings = {}
    for name in METRICS:
        values = [p[name] for p in others if p[name] is not None]
        if mine[name] is not None and len(values) >= MIN_PEERS:
            rankings[name] = {"rank": 1 + sum(v > mine[name] for v in values),
                              "of": len(values) + 1}

    same_stats = _statistics(same)
    coverage = {"available": sum(v is not None for v in premiums.values()),
                "planned": len(MULTIPLES), "peers": len(others)}
    data = {
        "target_ticker": ticker,
        "peers_analyzed": [p["ticker"] for p in others],
        "companies": [mine, *others],
        "peer_statistics": stats,
        "same_industry_statistics": same_stats,
        "target_vs_peers": premiums,
        "target_vs_same_industry": {f"{n}_premium_discount": _premium(mine, same_stats, n)
                                    for n in MULTIPLES},
        "rankings": rankings,
        "assessment": _assessment(list(premiums.values())),
        "cash_definition": cash_name,
        "warnings": warnings, "coverage": coverage,
    }
    status = "completed" if coverage["available"] == len(MULTIPLES) else "partial"
    return result(status, data=data, warnings=warnings, input_coverage=coverage)

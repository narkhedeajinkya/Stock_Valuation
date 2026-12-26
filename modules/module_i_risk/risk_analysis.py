"""Module I: Risk Analysis.

Each check is a rule with a fixed severity (1 low, 2 medium, 3 high). A category
score is the points triggered as a share of the points its evaluated checks could
reach (0-100, higher = more risk). A check without data is 'not assessed'; it
never counts as safe. Thresholds are screening rules, not industry standards.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from shared.schemas import ModuleResult, utc_now

CATEGORIES = ("financial", "business", "ownership", "valuation", "data")
SCORED = ("financial", "business", "valuation", "data")
MIN_ASSESSED = 0.5                       # share of checks needed to score a category
CYCLICAL = ("Energy", "Basic Materials", "Consumer Cyclical", "Real Estate")
MAX_PRICE_AGE, MAX_ACCOUNTS_AGE = 7, 460  # days


class _Checks:
    def __init__(self) -> None:
        self.found = {c: [] for c in CATEGORIES}
        self.points = {c: 0 for c in CATEGORIES}
        self.possible = {c: 0 for c in CATEGORIES}
        self.done = {c: 0 for c in CATEGORIES}
        self.total = {c: 0 for c in CATEGORIES}
        self.not_assessed: list[str] = []

    def add(self, category: str, name: str, value: Any, severity: int, rule,
            message: str) -> None:
        """rule(value) returns False/0, True (= severity) or a lower severity."""
        self.total[category] += 1
        if value is None:
            self.not_assessed.append(f"{category}: {name}")
            return
        self.done[category] += 1
        self.possible[category] += severity
        hit = rule(value)
        if not hit:
            return
        level = severity if hit is True else int(hit)
        self.points[category] += level
        shown = f" ({value:,.2f})" if isinstance(value, float) else ""
        self.found[category].append(
            {"check": name, "severity": {1: "low", 2: "medium", 3: "high"}[level],
             "message": message + shown})

    def score(self, category: str) -> Optional[int]:
        if not self.total[category] or self.done[category] < MIN_ASSESSED * self.total[category]:
            return None
        return round(100 * self.points[category] / self.possible[category])


def _value(result: Optional[ModuleResult], section: str, name: str) -> Optional[float]:
    if result is None:
        return None
    return result.data.get(section, {}).get(name, {}).get("value")


def _ownership(acquired: Optional[ModuleResult]) -> dict:
    """Yahoo's snapshot only. 'Insiders' is not the same as promoter holding."""
    table = acquired.data.get("major_holders") if acquired else None
    snapshot: dict = {}
    if table is not None and "Value" in getattr(table, "columns", ()):
        for label, key in (("insiders", "insidersPercentHeld"),
                           ("institutions", "institutionsPercentHeld")):
            if key in table.index:
                snapshot[f"{label}_percent"] = round(float(table.loc[key, "Value"]) * 100, 2)
    return snapshot


def analyze_risk(processed: ModuleResult, fundamentals: ModuleResult,
                 health: ModuleResult, history: Optional[ModuleResult],
                 comparison: Optional[ModuleResult], valuation: Optional[ModuleResult],
                 acquired: Optional[ModuleResult] = None) -> ModuleResult:
    """Run Module I."""
    started = utc_now()
    run_id = processed.execution_metadata.get("run_id")

    def result(status: str, **kwargs) -> ModuleResult:
        return ModuleResult(
            module_id="I", status=status,
            execution_metadata={"run_id": run_id, "started_at": started,
                                "completed_at": utc_now()},
            **kwargs)

    if processed.status in ("failed", "skipped") or "metrics" not in processed.data:
        return result("skipped", errors=["Module C did not provide any data"])

    data = processed.data
    sector = data["company"].get("sector")
    financial = sector == "Financial Services"
    checks = _Checks()
    d, e = fundamentals.data or {}, health.data or {}
    v = valuation.data if valuation and "final_valuation" in valuation.data else {}

    bank = e.get("bank_health", {})
    # --- financial ---
    if not financial:
        checks.add("financial", "leverage", _value(health, "debt_analysis", "debt_equity"),
                   3, lambda x: 3 if x > 2 else 2 if x > 1 else 0, "High debt to equity")
        checks.add("financial", "interest cover",
                   _value(health, "debt_analysis", "interest_coverage"),
                   3, lambda x: 3 if x < 1.5 else 2 if x < 3 else 0, "Weak interest coverage")
        trend = e.get("debt_analysis", {}).get("debt_trend")
        checks.add("financial", "debt trend", None if trend in (None, "unknown") else trend,
                   1, lambda x: x == "rising", "Debt is rising")
        checks.add("financial", "liquidity", _value(health, "liquidity", "current_ratio"),
                   2, lambda x: x < 1, "Current liabilities exceed current assets")
        checks.add("financial", "free cash flow",
                   _value(health, "cash_flow", "free_cash_flow"),
                   2, lambda x: x < 0, "Negative free cash flow in the latest year")
        years = e.get("cash_flow", {}).get("positive_free_cash_years", {})
        checks.add("financial", "cash consistency",
                   years if years.get("of") else None,
                   1, lambda x: x["positive"] < x["of"], "Free cash flow was not positive every year")
        checks.add("financial", "cash conversion",
                   _value(health, "cash_flow", "cash_conversion"),
                   2, lambda x: x < 0.8, "Profit is not turning into cash")
    if bank:
        checks.add("financial", "CET1 capital buffer", bank.get("cet1_buffer_pp"),
                   3, lambda x: 3 if x < 0 else 1 if x < 1 else 0,
                   "CET1 capital is close to or below its disclosed requirement")
        checks.add("financial", "liquidity coverage buffer", bank.get("lcr_buffer_pp"),
                   3, lambda x: 3 if x < 0 else 1 if x < 5 else 0,
                   "Liquidity coverage is close to or below its disclosed requirement")
        checks.add("financial", "net charge-off rate", bank.get("net_charge_off_percent"),
                   2, lambda x: 2 if x >= 2 else 1 if x >= 1 else 0,
                   "Annualized net charge-offs are elevated")
    else:
        checks.add("financial", "operating cash flow",
                   _value(health, "cash_flow", "operating_cash_flow"),
                   3, lambda x: x < 0, "Negative operating cash flow")
        wacc = (v.get("assumptions") or {}).get("wacc", {}).get("base")
        roe = _value(health, "returns", "roe")
        checks.add("financial", "return on equity",
                   None if roe is None or wacc is None else roe,
                   2, lambda x: x < wacc * 100, "Return on equity is below the discount rate")

    # --- business ---
    checks.add("business", "revenue decline",
               _value(fundamentals, "revenue_analysis", "growth_1y"),
               2, lambda x: x < 0, "Revenue fell")
    checks.add("business", "profit decline",
               _value(fundamentals, "profit_analysis", "growth_1y"),
               2, lambda x: x < 0, "Net income fell")
    margins = list(d.get("profit_analysis", {}).get("net_margin_history", {}).values())
    checks.add("business", "margin change",
               float(margins[-1] - margins[-2]) if len(margins) > 1 else None,
               2, lambda x: x < -2, "Net margin fell (points)")
    checks.add("business", "earnings volatility",
               _value(fundamentals, "earnings_analysis", "earnings_volatility"),
               2, lambda x: x > 25, "Earnings growth is volatile")
    checks.add("business", "cyclicality", sector, 1, lambda x: x in CYCLICAL,
               "Cyclical sector")

    # --- ownership: a single snapshot cannot show changes or pledging ---
    checks.add("ownership", "promoter holding changes", None, 2, bool, "")
    checks.add("ownership", "promoter pledging", None, 3, bool, "")
    checks.add("ownership", "institutional ownership changes", None, 1, bool, "")

    # --- valuation ---
    final = v.get("final_valuation", {})
    checks.add("valuation", "margin of safety", final.get("margin_of_safety"),
               3, lambda x: 3 if x < -30 else 2 if x < -10 else 1 if x < 0 else 0,
               "Price is above the estimated fair value; margin of safety %")
    dcf = v.get("method_results", {}).get("dcf", {})
    checks.add("valuation", "terminal value dependence", dcf.get("terminal_share"),
               2, lambda x: x > 0.75, "Most of the DCF comes after year 5; share")
    bases = [v["method_results"][n]["value_per_share"]
             for n in v.get("method_weights", {})]
    checks.add("valuation", "method disagreement",
               max(bases) / min(bases) if len(bases) > 1 else None,
               2, lambda x: x > 1.5, "Valuation methods disagree; highest / lowest")
    grid = v.get("sensitivity", {}).get("wacc_vs_terminal_growth", {})
    cells = [value for row in grid.values() for value in row.values()]
    checks.add("valuation", "assumption sensitivity",
               (max(cells) - min(cells)) / dcf["value_per_share"]
               if cells and dcf.get("value_per_share") else None,
               2, lambda x: x > 0.3, "DCF moves widely with discount and growth rates; range / base")
    peers = comparison.data.get("assessment") if comparison and comparison.data else None
    checks.add("valuation", "peer comparison",
               None if peers in (None, "insufficient_data") else peers,
               1, lambda x: x == "more_expensive_than_peers",
               "Priced above peers (check how comparable they are)")

    # --- data ---
    quality = data.get("data_quality", {})
    checks.add("data", "reporting basis", data["financial_statements"].get("basis_verified"),
               1, lambda x: not x, "Consolidated or standalone basis is unverified")
    missing = quality.get("missing_fields")
    if bank and missing is not None:
        # The bank score and the P/E and P/B valuation do not depend on capex.
        missing = [item for item in missing if not item.startswith("capital_expenditure ")]
    checks.add("data", "missing figures", missing,
               2, lambda x: bool(x), "Some required figures are missing")
    today = date.today()
    price_date = data["market_data"].get("price_as_of")
    checks.add("data", "price age",
               None if not price_date else (today - date.fromisoformat(price_date)).days,
               2, lambda x: x > MAX_PRICE_AGE, "Share price is stale")
    periods = data["metrics"].get("net_income", {}).get("annual", {})
    checks.add("data", "accounts age",
               (today - date.fromisoformat(max(periods))).days if periods else None,
               2, lambda x: x > MAX_ACCOUNTS_AGE, "Annual accounts are old")
    checks.add("data", "history length",
               history.data.get("coverage", {}).get("financial_years")
               if history and history.data else None,
               1, lambda x: x < 5, "Short valuation history")
    ebitda = data["metrics"].get("ebitda", {}).get("annual", {})
    checks.add("data", "calculated figures",
               ebitda[max(ebitda)].get("status") if ebitda else None,
               1, lambda x: x != "reported", "Latest EBITDA is calculated, not reported")

    if data["financial_statements"].get("converted_from"):
        checks.add("data", "currency conversion", True, 1, bool,
                   "Statement figures are converted from another currency")

    scores: dict = {c: checks.score(c) for c in CATEGORIES}
    known = [scores[c] for c in SCORED if scores[c] is not None]
    critical = [r["message"] for c in CATEGORIES for r in checks.found[c]
                if r["severity"] == "high"]
    if scores["financial"] is None or scores["business"] is None:
        scores["overall"], classification = None, "undetermined"
    else:
        scores["overall"] = round(sum(known) / len(known))
        classification = ("high" if scores["overall"] >= 50 else
                          "moderate" if scores["overall"] >= 25 or critical else "low")

    warnings = ["Ownership and governance risk is unknown, not low: no holding history "
                "or pledge data"]
    unscored = [c for c in SCORED if scores[c] is None]
    if unscored:
        warnings.append(f"Not enough data to score: {', '.join(unscored)}")
    coverage = {c: f"{checks.done[c]}/{checks.total[c]}" for c in CATEGORIES}
    out = {**{f"{c}_risks": checks.found[c] for c in CATEGORIES},
           "risk_scores": scores, "risk_classification": classification,
           "critical_warnings": critical, "ownership_snapshot": _ownership(acquired),
           "not_assessed": checks.not_assessed, "coverage": coverage}
    return result("partial" if unscored else "completed", data=out,
                  warnings=warnings, input_coverage=coverage)

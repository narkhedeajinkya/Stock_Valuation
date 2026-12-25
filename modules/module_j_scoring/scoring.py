"""Module J: Scoring & Classification.

Each figure is scored 0-100 on a straight line between a 'worst' and a 'best'
level. Missing figures are left out and the remaining weights are re-scaled.
The levels and weights are screening choices, not industry standards.
"""
from __future__ import annotations

from typing import Optional

from shared.schemas import ModuleResult, utc_now

# score name -> dimension -> (weight, {figure: (worst, best)})
QUALITY = {
    "growth": (0.30, {"revenue_cagr_3y": (0, 15), "profit_cagr_3y": (0, 15)}),
    "returns": (0.25, {"roe": (5, 20), "roce": (5, 20)}),
    "consistency_and_cash": (0.25, {"earnings_volatility": (40, 5),
                                    "cash_conversion": (0.5, 1.2),
                                    "free_cash_years_share": (0.5, 1.0)}),
    "margins": (0.20, {"net_margin": (0, 15), "operating_margin": (0, 20)}),
}
HEALTH = {
    "debt": (0.30, {"debt_equity": (2.0, 0.0)}),
    "cash_flow": (0.30, {"cash_flow_to_debt": (0.0, 0.5), "free_cash_flow_positive": (0, 1)}),
    "interest_cover": (0.20, {"interest_coverage": (1.5, 8.0)}),
    "liquidity": (0.20, {"current_ratio": (0.8, 2.0), "quick_ratio": (0.5, 1.5)}),
}
MIN_SCORE_COVERAGE = 0.5   # below this a score is not given
MIN_COVERAGE = 0.7         # below this there is no classification
VALUE_BAND = 15.0          # margin of safety, %
WEAK = 40
STRONG = 70


def scale(value: float, worst: float, best: float) -> float:
    return max(0.0, min(100.0, 100.0 * (value - worst) / (best - worst)))


def _score(plan: dict, figures: dict) -> tuple[Optional[int], float, dict]:
    """Returns (score, share of planned weight covered, score per dimension)."""
    total, covered, dimensions = 0.0, 0.0, {}
    for name, (weight, metrics) in plan.items():
        points = [scale(figures[m], *levels) for m, levels in metrics.items()
                  if figures.get(m) is not None]
        dimensions[name] = round(sum(points) / len(points)) if points else None
        if points:
            share = weight * len(points) / len(metrics)
            total += share * sum(points) / len(points)
            covered += share
    score = round(total / covered) if covered >= MIN_SCORE_COVERAGE - 1e-9 else None
    return score, round(covered, 2), dimensions


def _figures(fundamentals: ModuleResult, health: ModuleResult) -> dict:
    def get(result: ModuleResult, section: str, name: str):
        return (result.data or {}).get(section, {}).get(name, {}).get("value")

    d, e = fundamentals, health
    years = (e.data or {}).get("cash_flow", {}).get("positive_free_cash_years", {})
    fcf = get(e, "cash_flow", "free_cash_flow")
    ocf = get(e, "cash_flow", "operating_cash_flow")
    debt = get(e, "debt_analysis", "total_debt")
    if ocf is None or debt is None:
        cash_to_debt = None
    else:
        cash_to_debt = ocf / debt if debt > 0 else (0.5 if ocf > 0 else 0.0)
    return {
        "revenue_cagr_3y": get(d, "revenue_analysis", "cagr_3y"),
        "profit_cagr_3y": get(d, "profit_analysis", "cagr_3y"),
        "net_margin": get(d, "profit_analysis", "net_profit_margin"),
        "operating_margin": get(d, "profit_analysis", "operating_margin"),
        "earnings_volatility": get(d, "earnings_analysis", "earnings_volatility"),
        "roe": get(e, "returns", "roe"),
        "roce": get(e, "returns", "roce"),
        "cash_conversion": get(e, "cash_flow", "cash_conversion"),
        "free_cash_years_share": years["positive"] / years["of"] if years.get("of") else None,
        "debt_equity": get(e, "debt_analysis", "debt_equity"),
        "cash_flow_to_debt": cash_to_debt,
        "free_cash_flow_positive": None if fcf is None else float(fcf > 0),
        "interest_coverage": get(e, "debt_analysis", "interest_coverage"),
        "current_ratio": get(e, "liquidity", "current_ratio"),
        "quick_ratio": get(e, "liquidity", "quick_ratio"),
    }


def classify(margin: Optional[float], quality: Optional[int], health: Optional[int],
             coverage: float) -> str:
    if margin is None or quality is None or health is None or coverage < MIN_COVERAGE:
        return "insufficient_evidence"
    if margin >= VALUE_BAND:
        weak = quality < WEAK or health < WEAK
        return "potential_value_trap" if weak else "potentially_undervalued"
    if margin <= -VALUE_BAND:
        return "potentially_overvalued"
    return "fairly_valued"


def _confidence(coverage: float, valuation_risk, data_risk) -> str:
    if coverage < MIN_COVERAGE or valuation_risk is None or data_risk is None:
        return "low"
    worst = max(valuation_risk, data_risk)
    return "low" if worst >= 50 else "medium" if worst >= 25 else "high"


def score_company(processed: ModuleResult, fundamentals: ModuleResult,
                  health: ModuleResult, valuation: Optional[ModuleResult],
                  risk: Optional[ModuleResult]) -> ModuleResult:
    """Run Module J."""
    started = utc_now()
    run_id = processed.execution_metadata.get("run_id")

    def result(status: str, **kwargs) -> ModuleResult:
        return ModuleResult(
            module_id="J", status=status,
            execution_metadata={"run_id": run_id, "started_at": started,
                                "completed_at": utc_now()},
            **kwargs)

    if processed.status in ("failed", "skipped") or "metrics" not in processed.data:
        return result("skipped", errors=["Module C did not provide any data"])

    warnings = ["Screening result based on chosen rules; not a prediction or advice"]
    figures = _figures(fundamentals, health)
    quality, quality_cover, quality_parts = _score(QUALITY, figures)
    if processed.data["company"].get("sector") == "Financial Services":
        strength, strength_cover, strength_parts = None, 0.0, {}
        warnings.append("Financial company: no financial health rules are defined for it yet")
    else:
        strength, strength_cover, strength_parts = _score(HEALTH, figures)

    v = valuation.data if valuation and "final_valuation" in valuation.data else {}
    final = v.get("final_valuation", {})
    margin = final.get("margin_of_safety")
    valuation_score = None if margin is None else round(scale(margin, -50, 50))

    risks = risk.data.get("risk_scores", {}) if risk and risk.data else {}
    business_risks = [risks.get("financial"), risks.get("business")]
    risk_score = None if None in business_risks else round(sum(business_risks) / 2)

    coverage = {"business_quality": quality_cover, "financial_health": strength_cover,
                "valuation": 0.0 if margin is None else 1.0}
    overall = sum(coverage.values()) / len(coverage)
    label = classify(margin, quality, strength, overall)
    confidence = _confidence(overall, risks.get("valuation"), risks.get("data"))

    parts = {**quality_parts, **strength_parts}
    strengths = [n for n, s in parts.items() if s is not None and s >= STRONG]
    weaknesses = [n for n, s in parts.items() if s is not None and s < WEAK]

    reasoning = []
    if margin is None:
        reasoning.append("No fair value could be estimated")
    else:
        side = "above" if margin < 0 else "below"
        reasoning.append(f"Price is {abs(margin):.1f}% {side} the estimated fair value "
                         f"(band: {VALUE_BAND:.0f}%)")
    reasoning.append(f"Business quality {quality if quality is not None else 'unknown'}, "
                     f"financial health {strength if strength is not None else 'unknown'}")
    if confidence != "high":
        shown = {name: "unknown" if risks.get(name) is None else risks[name]
                 for name in ("valuation", "data")}
        reasoning.append(f"Confidence is {confidence}: valuation risk {shown['valuation']}, "
                         f"data risk {shown['data']} (out of 100)")

    missing = sorted(k for k, value in figures.items() if value is None)
    data = {
        "scores": {"business_quality": quality, "financial_health": strength,
                   "valuation": valuation_score, "risk": risk_score},
        "dimension_scores": {"business_quality": quality_parts,
                             "financial_health": strength_parts},
        "current_price": v.get("current_price"),
        "estimated_fair_value": final.get("fair_value_mid"),
        "margin_of_safety": margin,
        "final_classification": label,
        "data_confidence": confidence,
        "metric_coverage": coverage,
        "missing_figures": missing,
        "reasoning": reasoning,
        "strengths": strengths,
        "weaknesses": weaknesses,
        "critical_warnings": risk.data.get("critical_warnings", []) if risk and risk.data else [],
    }
    complete = None not in data["scores"].values()
    return result("completed" if complete else "partial", data=data,
                  warnings=warnings, input_coverage=coverage)

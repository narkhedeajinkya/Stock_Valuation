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
# Screening ranges, with zero capital/liquidity headroom anchored to the filing.
BANK_HEALTH = {
    "capital_adequacy": (0.35, {"cet1_buffer_pp": (0, 3)}),
    "credit_quality": (0.25, {"net_charge_off_percent": (2.0, 0.25)}),
    "bank_liquidity": (0.25, {"lcr_buffer_pp": (0, 25)}),
    "bank_profitability": (0.15, {"rotce_percent": (5, 20)}),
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


def price_signal(margin: Optional[float]) -> str:
    """Compare price with model fair value using the existing valuation band."""
    if margin is None:
        return "unavailable"
    if margin >= VALUE_BAND:
        return "potentially_undervalued"
    if margin <= -VALUE_BAND:
        return "potentially_overvalued"
    return "fairly_valued"


def classify(margin: Optional[float], quality: Optional[int], health: Optional[int],
             coverage: float) -> str:
    if margin is None or quality is None or health is None or coverage < MIN_COVERAGE:
        return "insufficient_evidence"
    signal = price_signal(margin)
    if signal == "potentially_undervalued" and (quality < WEAK or health < WEAK):
        return "potential_value_trap"
    return signal


def _confidence(coverage: float, valuation: dict, risk: dict) -> tuple[str, list[str], dict]:
    """Assess evidence and estimate stability independently of the price comparison."""
    final = valuation.get("final_valuation", {})
    fair_value = final.get("fair_value_mid")
    methods = valuation.get("method_results", {})
    bases = [methods.get(name, {}).get("base")
             for name, weight in valuation.get("method_weights", {}).items() if weight > 0]
    bases = [value for value in bases if value is not None]
    ranges = {
        "scenario_low": final.get("fair_value_low"),
        "scenario_high": final.get("fair_value_high"),
        "method_base_low": min(bases, default=None),
        "method_base_high": max(bases, default=None),
    }

    factors = [
        ("low" if coverage < MIN_COVERAGE else "high",
         f"Business and financial evidence covers {coverage:.0%} of planned metrics "
         f"(minimum {MIN_COVERAGE:.0%})"),
    ]
    if fair_value is None:
        factors.append(("low", "No fair value estimate is available"))

    data_risk = risk.get("risk_scores", {}).get("data")
    if data_risk is None:
        factors.append(("low", "Data-quality risk could not be assessed"))
    else:
        severity = "low" if data_risk >= 50 else "medium" if data_risk >= 25 else "high"
        details = "; ".join(item["message"] for item in risk.get("data_risks", []))
        description = f"Data-quality risk is {data_risk}/100"
        factors.append((severity, f"{description} ({details})" if details else description))

    if len(bases) >= 2:
        # Compare the spread with the blended base, including when a method is near zero.
        spread = (max(bases) - min(bases)) / abs(fair_value) if fair_value else None
        if spread is not None:
            severity = "low" if spread > 0.70 else "medium" if spread > 0.30 else "high"
            factors.append((severity, f"Base estimates across {len(bases)} weighted methods "
                            f"span {spread:.0%} of blended fair value "
                            "(medium above 30%, low above 70%)"))
    elif fair_value is not None:
        factors.append(("medium", "Fewer than two weighted methods have a base estimate"))

    grid = valuation.get("sensitivity", {}).get("wacc_vs_terminal_growth", {})
    cells = [value for row in grid.values() for value in row.values() if value is not None]
    dcf_base = methods.get("dcf", {}).get("base")
    if len(cells) >= 2 and dcf_base:
        spread = (max(cells) - min(cells)) / abs(dcf_base)
        severity = "low" if spread > 0.50 else "medium" if spread > 0.30 else "high"
        factors.append((severity, f"DCF sensitivity range spans {spread:.0%} of its base "
                        "estimate (medium above 30%, low above 50%)"))

    order = ("low", "medium", "high")
    factors.sort(key=lambda factor: order.index(factor[0]))
    return factors[0][0], [f"{rating.title()}: {reason}" for rating, reason in factors], ranges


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
    bank = health.data.get("bank_health", {})
    financial = processed.data["company"].get("sector") == "Financial Services"
    if bank:
        strength, strength_cover, strength_parts = _score(BANK_HEALTH, bank)
        warnings.append("Bank health uses filing ratios and screening thresholds; only the "
                        "capital and liquidity floors come from disclosed requirements")
    elif financial:
        strength, strength_cover, strength_parts = None, 0.0, {}
        warnings.append("Financial company: bank health score unavailable without recent filing data")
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
    risk_data = risk.data if risk and risk.data else {}
    confidence, confidence_drivers, valuation_range = _confidence(
        (quality_cover + strength_cover) / 2, v, risk_data)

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

    planned = {name for _, plan in QUALITY.values() for name in plan}
    health_plan = BANK_HEALTH if bank else {} if financial else HEALTH
    planned.update(name for _, plan in health_plan.values() for name in plan)
    missing = sorted(name for name in planned if {**figures, **bank}.get(name) is None)
    data = {
        "scores": {"business_quality": quality, "financial_health": strength,
                   "valuation": valuation_score, "risk": risk_score},
        "dimension_scores": {"business_quality": quality_parts,
                             "financial_health": strength_parts},
        "current_price": v.get("current_price"),
        "estimated_fair_value": final.get("fair_value_mid"),
        "margin_of_safety": margin,
        "final_classification": label,
        "price_signal": price_signal(margin),
        "data_confidence": confidence,
        "confidence_drivers": confidence_drivers,
        "valuation_range": valuation_range,
        "metric_coverage": coverage,
        "missing_figures": missing,
        "reasoning": reasoning,
        "strengths": strengths,
        "weaknesses": weaknesses,
        "critical_warnings": risk.data.get("critical_warnings", []) if risk and risk.data else [],
    }
    if bank:
        data["bank_health_scoring"] = {
            "filing_period": bank["period"], "source": bank["source"],
            "criteria": [
                {"dimension": dimension, "metric": name, "weight_percent": 100 * weight,
                 "value": bank.get(name), "zero_score_at": levels[0], "full_score_at": levels[1]}
                for dimension, (weight, plan) in BANK_HEALTH.items()
                for name, levels in plan.items()
            ],
        }
    complete = None not in data["scores"].values()
    return result("completed" if complete else "partial", data=data,
                  warnings=warnings, input_coverage=coverage)

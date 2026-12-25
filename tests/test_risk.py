from datetime import date

import pandas as pd

from modules.module_i_risk.risk_analysis import analyze_risk
from shared.schemas import ModuleResult


def m(value):
    return {"value": value}


def run(sector="Healthcare", status="completed", debt_equity=0.3, growth=10.0,
        health_data=True, valuation=None, acquired=None):
    today = str(date.today())
    processed = ModuleResult("C", status, data={
        "company": {"sector": sector},
        "metrics": {"net_income": {"annual": {today: m(1)}},
                    "ebitda": {"annual": {today: {"value": 1, "status": "reported"}}}},
        "market_data": {"price_as_of": today},
        "financial_statements": {"basis_verified": False},
        "data_quality": {"missing_fields": []}})
    fundamentals = ModuleResult("D", "completed", data={
        "revenue_analysis": {"growth_1y": m(growth)},
        "profit_analysis": {"growth_1y": m(growth), "net_margin_history": {"a": 10, "b": 10}},
        "earnings_analysis": {"earnings_volatility": m(5.0)}})
    health = ModuleResult("E", "completed", data={
        "debt_analysis": {"debt_equity": m(debt_equity), "interest_coverage": m(8.0),
                          "debt_trend": "stable"},
        "liquidity": {"current_ratio": m(1.5)},
        "cash_flow": {"free_cash_flow": m(5.0), "operating_cash_flow": m(9.0),
                      "cash_conversion": m(1.2),
                      "positive_free_cash_years": {"positive": 4, "of": 4}},
        "returns": {"roe": m(18.0)}} if health_data else {})
    return analyze_risk(processed, fundamentals, health, None, None, valuation, acquired)


def valuation(margin_of_safety):
    return ModuleResult("H", "completed", data={
        "final_valuation": {"margin_of_safety": margin_of_safety},
        "assumptions": {"wacc": {"base": 0.12}}, "method_weights": {"dcf": 0.5, "pe": 0.5},
        "method_results": {"dcf": {"value_per_share": 100, "terminal_share": 0.8},
                           "pe": {"value_per_share": 200}},
        "sensitivity": {"wacc_vs_terminal_growth": {"a": {"x": 80, "y": 130}}}})


def test_healthy_company_is_low_risk():
    result = run(valuation=valuation(20.0))
    assert result.data["risk_scores"]["financial"] == 0
    assert result.data["risk_scores"]["business"] == 0


def test_ownership_is_unknown_not_zero():
    assert run().data["risk_scores"]["ownership"] is None


def test_high_leverage_is_critical():
    result = run(debt_equity=3.0)
    assert result.data["critical_warnings"]
    assert result.data["risk_classification"] != "low"


def test_no_health_data_is_undetermined():
    result = run(health_data=False)
    assert result.data["risk_scores"]["financial"] is None
    assert result.data["risk_classification"] == "undetermined"
    assert result.status == "partial"


def test_valuation_risks():
    names = {r["check"] for r in run(valuation=valuation(-40.0)).data["valuation_risks"]}
    assert names == {"margin of safety", "terminal value dependence",
                     "method disagreement", "assumption sensitivity"}


def test_ownership_snapshot():
    table = pd.DataFrame({"Value": [0.5]}, index=["insidersPercentHeld"])
    acquired = ModuleResult("B", "completed", data={"major_holders": table})
    assert run(acquired=acquired).data["ownership_snapshot"] == {"insiders_percent": 50.0}


def test_skipped_when_processing_failed():
    assert run(status="failed").status == "skipped"

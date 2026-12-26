from modules.module_j_scoring.scoring import classify, scale, score_company
from shared.schemas import ModuleResult


def m(value):
    return {"value": value}


def run(sector="Energy", margin=-11.4, roe=9.25, health_data=True, status="completed",
        valuation_risk=90, dcf_base=1000, bank=None):
    processed = ModuleResult("C", status, data={"company": {"sector": sector}, "metrics": {}})
    fundamentals = ModuleResult("D", "completed", data={
        "revenue_analysis": {"cagr_3y": m(6.47)},
        "profit_analysis": {"cagr_3y": m(6.59), "net_profit_margin": m(7.51),
                            "operating_margin": m(11.28)},
        "earnings_analysis": {"earnings_volatility": m(8.24)}})
    health = ModuleResult("E", "completed", data={
        "debt_analysis": {"total_debt": m(398.0), "debt_equity": m(0.44),
                          "interest_coverage": m(6.12)},
        "returns": {"roe": m(roe), "roce": m(9.4)},
        "liquidity": {"current_ratio": m(1.10), "quick_ratio": m(0.79)},
        "cash_flow": {"operating_cash_flow": m(192.0), "free_cash_flow": m(69.0),
                      "cash_conversion": m(2.38),
                      "positive_free_cash_years": {"positive": 3, "of": 4}}}
        if health_data else {})
    if bank:
        health.data["bank_health"] = bank
    valuation = None if margin is None else ModuleResult("H", "completed", data={
        "current_price": 1103 * (1 - margin / 100),
        "method_results": {"dcf": {"base": dcf_base}, "pe": {"base": 1206},
                           "pb": {"base": 3500}},
        "method_weights": {"dcf": 0.5, "pe": 0.5, "pb": 0},
        "final_valuation": {"margin_of_safety": margin, "fair_value_mid": 1103,
                            "fair_value_low": 900, "fair_value_high": 1300}})
    risk = ModuleResult("I", "completed", data={
        "risk_scores": {"financial": 21, "business": 11, "valuation": valuation_risk, "data": 33}})
    return score_company(processed, fundamentals, health, valuation, risk)


def test_scale_is_clipped_and_can_run_downwards():
    assert scale(30, 0, 15) == 100
    assert scale(-5, 0, 15) == 0
    assert scale(0.5, 2.0, 0.0) == 75


def test_full_case():
    result = run()
    assert result.status == "completed"
    assert result.data["final_classification"] == "fairly_valued"
    assert result.data["data_confidence"] == "medium"
    assert result.data["scores"]["risk"] == 16
    assert result.data["scores"]["valuation"] == 39


def test_price_gap_changes_signal_without_changing_confidence():
    cheaper = run(margin=20, valuation_risk=10).data
    dearer = run(margin=-40, valuation_risk=95).data
    assert cheaper["final_classification"] == "potentially_undervalued"
    assert dearer["final_classification"] == "potentially_overvalued"
    assert cheaper["data_confidence"] == dearer["data_confidence"] == "medium"
    assert cheaper["confidence_drivers"] == dearer["confidence_drivers"]
    assert dearer["valuation_range"] == {
        "scenario_low": 900, "scenario_high": 1300,
        "method_base_low": 1000, "method_base_high": 1206,
    }


def test_wide_method_spread_lowers_confidence():
    result = run(dcf_base=300).data
    assert result["data_confidence"] == "low"
    assert result["confidence_drivers"][0].startswith("Low: Base estimates")


def test_classification_bands():
    assert classify(20, 60, 60, 1.0) == "potentially_undervalued"
    assert classify(20, 30, 60, 1.0) == "potential_value_trap"
    assert classify(-20, 60, 60, 1.0) == "potentially_overvalued"
    assert classify(0, 60, 60, 1.0) == "fairly_valued"
    assert classify(20, 60, 60, 0.6) == "insufficient_evidence"


def test_no_fair_value_means_no_classification():
    result = run(margin=None)
    assert result.data["final_classification"] == "insufficient_evidence"
    assert result.data["scores"]["valuation"] is None
    assert result.status == "partial"


def test_missing_figure_is_left_out_not_scored_zero():
    result = run(roe=None)
    assert result.data["scores"]["business_quality"] is not None
    assert result.data["metric_coverage"]["business_quality"] < 1
    assert "roe" in result.data["missing_figures"]


def test_missing_health_is_unknown():
    result = run(health_data=False)
    assert result.data["scores"]["financial_health"] is None
    assert result.data["final_classification"] == "insufficient_evidence"


def test_financial_company_is_not_scored_on_industrial_ratios():
    result = run(sector="Financial Services")
    assert result.data["scores"]["financial_health"] is None


def test_skipped_when_processing_failed():
    assert run(status="failed").status == "skipped"


def test_bank_filing_enables_health_score_and_classification():
    bank = {"period": "2026-09-30", "source": "SEC filing",
            "cet1_buffer_pp": 2.5, "lcr_buffer_pp": 13,
            "net_charge_off_percent": 0.59, "rotce_percent": 20}
    result = run(sector="Financial Services", bank=bank).data
    assert result["scores"]["financial_health"] == 77
    assert result["final_classification"] == "fairly_valued"
    assert result["data_confidence"] == "medium"
    assert result["metric_coverage"]["financial_health"] == 1.0
    assert "interest_coverage" not in result["missing_figures"]
    assert result["bank_health_scoring"]["filing_period"] == bank["period"]

import json
from pathlib import Path

import pytest

from modules.module_h_intrinsic_valuation.dcf import run_dcf
from modules.module_h_intrinsic_valuation.valuation_engine import value_company
from shared.schemas import ModuleResult

YEAR = "2025-03-31"
ASSUMPTIONS = json.loads(Path(__file__).parents[1].joinpath("assumptions.json").read_text())


def test_dcf_by_hand():
    # no growth, no capex, tax or D&A: a level flow of 10 discounted at 10%
    run = run_dcf(revenue=100, margin=0.1, da_ratio=0, wc_ratio=0, growth=0, wacc=0.1,
                  terminal_growth=0, tax_rate=0, capex_start=0, capex_end=0)
    assert run["enterprise_value"] == pytest.approx(100)


def test_terminal_growth_requires_net_reinvestment():
    inputs = dict(revenue=100, margin=0.2, da_ratio=0, wc_ratio=0, growth=0,
                  wacc=0.10, terminal_growth=0.03, tax_rate=0.25,
                  capex_start=0, capex_end=0)
    run = run_dcf(**inputs, terminal_roic=0.20)
    terminal_flow = 100 * 1.03 * 0.2 * 0.75 * (1 - 0.03 / 0.20)
    assert run["terminal_reinvestment_rate"] == pytest.approx(0.15)
    assert run["terminal_cash_flow"] == pytest.approx(terminal_flow)
    assert run["enterprise_value"] == pytest.approx(
        sum(15 / 1.10**year for year in range(1, 6)) + terminal_flow / 0.07 / 1.10**5)
    assert run["enterprise_value"] < run_dcf(**inputs)["enterprise_value"]
    with pytest.raises(ValueError, match="Terminal ROIC"):
        run_dcf(**inputs, terminal_roic=0.03)


def test_dcf_rejects_growth_above_discount_rate():
    with pytest.raises(ValueError):
        run_dcf(100, 0.1, 0, 0, 0, 0.05, 0.06, 0, 0, 0)


def run(sector="Energy", status="completed", assumptions=ASSUMPTIONS, **overrides):
    values = {"revenue": 1000, "net_income": 100, "ebit": 160,
              "depreciation_amortization": 40, "total_debt": 200,
              "cash_and_equivalents": 50, "cash_and_investments": 100,
              "book_value": 500, "total_equity": 550, "operating_income": 140,
              "diluted_shares": 10, "capital_expenditure": 60, **overrides}
    data = {
        "company": {"ticker": "T.NS", "sector": sector},
        "metrics": {n: {"annual": {YEAR: {"value": v}}}
                    for n, v in values.items() if v is not None},
        "market_data": {"current_price": {"value": 100.0},
                        "market_cap": {"value": 1000, "unit": "INR"},
                        "shares_outstanding": {"value": 10},
                        "price_as_of": "2025-09-30"},
        "financial_statements": {"currency": "INR"}}
    block = {"p25": 8, "median": 10, "p75": 12, "assessment": "in_line_with_history"}
    history = ModuleResult("F", "completed", data={
        "historical_pe": block, "historical_pb": block, "historical_ev_ebitda": block,
        "cash_definition": "cash_and_investments"})
    empty = ModuleResult("E", "completed", data={})
    return value_company(ModuleResult("C", status, data=data), empty, empty, history,
                         None, assumptions)


def test_multiple_methods():
    methods = run().data["method_results"]
    assert methods["pe"]["value_per_share"] == 100          # EPS 10 x 10
    assert methods["pb"]["value_per_share"] == 500          # 50 per share x 10
    assert methods["ev_ebitda"]["value_per_share"] == 190   # (10 x 200 - 100) / 10
    assert methods["pe"]["bear"] < methods["pe"]["bull"]


def test_blend_uses_agreed_weights():
    result = run()
    methods = result.data["method_results"]
    expected = (0.4 * methods["dcf"]["base"] + 0.3 * 100 + 0.3 * 190)
    assert result.status == "completed"
    assert result.data["final_valuation"]["fair_value_mid"] == pytest.approx(expected, abs=0.02)


def test_one_off_gain_is_removed():
    assumptions = {**ASSUMPTIONS, "one_off_gains": {"T.NS": {YEAR: 20}}}
    assert run(assumptions=assumptions).data["method_results"]["pe"]["value_per_share"] == 80


def test_missing_ebit_leaves_pe():
    result = run(ebit=None)
    assert result.status == "partial"
    assert result.data["method_weights"] == {"pe": 1.0}


def test_loss_has_no_pe():
    methods = run(net_income=-10).data["method_results"]
    assert methods["pe"]["status"] == "not_applicable"


def test_financial_company_uses_pe_and_pb():
    result = run(sector="Financial Services")
    assert set(result.data["method_weights"]) == {"pe", "pb"}


def test_skipped_when_processing_failed():
    assert run(status="failed").status == "skipped"


def test_capex_comes_from_company_accounts():
    result = run()
    assert result.data["assumptions"]["capex_start"] == 0.06        # 60 / 1000
    assert result.data["assumption_sources"]["capex_start"] == "company_history"
    assert result.data["assumption_sources"]["growth"] == "default"
    assert any("General defaults" in w for w in result.warnings)


def test_capex_end_is_not_below_depreciation():
    values = run(capital_expenditure=10).data["assumptions"]
    assert (values["capex_start"], values["capex_end"]) == (0.01, 0.04)


def test_stock_entry_overrides_defaults():
    settings = {**ASSUMPTIONS, "stocks": {"T.NS": {"growth": {"base": 0.2}, "capex_start": 0.05,
                                                   "typo": 1}}}
    result = run(assumptions=settings)
    assert result.data["assumptions"]["growth"] == {"bear": 0.05, "base": 0.2, "bull": 0.10}
    assert result.data["assumptions"]["capex_start"] == 0.05
    assert result.data["assumption_sources"]["growth"] == "stock_specific"
    assert any("typo" in w for w in result.warnings)


def test_filing_review_checks_components_and_period():
    from modules.module_h_intrinsic_valuation.valuation_engine import _filing_review

    args = (ASSUMPTIONS, "AAPL", "2026-09-30", "USD")
    verified = _filing_review(*args, 158063e6, 13423e6)
    assert verified["ebitda_check"] == "matched_filing_components"
    assert verified["operating_ebitda_usd_millions"] == 171486
    assert "could not be verified" in verified["interest_expense_disclosure"]
    assert _filing_review(*args, 158063e6, None)["ebitda_check"] == "components_missing_or_different"
    assert not _filing_review(ASSUMPTIONS, "AAPL", "2027-09-30", "USD", 158063e6, 13423e6)


def test_no_capex_history_means_no_dcf():
    methods = run(capital_expenditure=None).data["method_results"]
    assert methods["dcf"]["reason"] == "No capital spending history"


def test_discount_rate_below_long_term_growth_is_reported():
    settings = {**ASSUMPTIONS, "stocks": {"T.NS": {"wacc": {"base": 0.03}}}}
    methods = run(assumptions=settings).data["method_results"]
    assert methods["dcf"]["value_per_share"] is None


def test_reliance_keeps_its_agreed_assumptions():
    from modules.module_h_intrinsic_valuation.assumptions import resolve
    values, sources, warnings = resolve(ASSUMPTIONS, "RELIANCE.NS", {}, 0.05)
    assert (values["capex_start"], values["capex_end"]) == (0.11, 0.09)
    assert values["growth"]["base"] == 0.08 and values["wacc"]["base"] == 0.12
    assert sources["growth"] == "default" and sources["capex_start"] == "stock_specific"
    assert ASSUMPTIONS["stocks"]["RELIANCE.NS"]["one_off_gains"]["2026-03-31"] == 89_240_000_000
    assert len(warnings) == 1

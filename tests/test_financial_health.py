import pytest

from modules.module_a_registry.models import StockRequest
from modules.module_a_registry.registry import register_stock
from modules.module_c_processing.processor import process_data
from modules.module_e_financial_health.financial_health import analyze_financial_health
from shared.schemas import ModuleResult
from tests.test_processing import raw_data

YEARS = ["2024-03-31", "2025-03-31"]
VALUES = {
    "total_debt": [100, 200], "net_debt": [80, 150], "cash_and_equivalents": [20, 50],
    "cash_and_investments": [60, 120], "book_value": [300, 500],
    "total_assets": [700, 900], "current_assets": [200, 300],
    "current_liabilities": [100, 200], "inventory": [50, 100], "receivables": [40, 50],
    "payables": [30, 40], "revenue": [600, 730], "net_income": [40, 80],
    "ebit": [60, 120], "interest_expense": [10, 20],
    "operating_cash_flow": [50, 100], "free_cash_flow": [-10, 40],
}


def run(sector="Energy", status="completed", **overrides):
    metrics = {name: {"annual": {y: {"value": v, "unit": "INR", "notes": []}
                                 for y, v in zip(YEARS, values) if v is not None}}
               for name, values in {**VALUES, **overrides}.items()}
    data = {"company": {"sector": sector}, "metrics": metrics}
    return analyze_financial_health(ModuleResult("C", status, data=data))


def value(result, section, name):
    return result.data[section][name]["value"]


def test_ratios():
    result = run()
    assert result.status == "completed"
    expected = {
        ("debt_analysis", "debt_equity"): 0.4,
        ("debt_analysis", "interest_coverage"): 6,
        ("debt_analysis", "net_debt"): 150,
        ("debt_analysis", "net_debt_adjusted"): 80,
        ("returns", "roe"): 20,
        ("returns", "roa"): 10,
        ("returns", "roce"): 18.46,
        ("liquidity", "current_ratio"): 1.5,
        ("liquidity", "quick_ratio"): 1,
        ("cash_flow", "cash_conversion"): 1.25,
        ("working_capital", "receivables_days_of_sales"): 25,
    }
    for (section, name), number in expected.items():
        assert value(result, section, name) == pytest.approx(number), name
    assert result.data["debt_analysis"]["debt_trend"] == "rising"
    assert result.data["cash_flow"]["positive_free_cash_years"] == {"positive": 1, "of": 2}


def test_missing_cash_flow_keeps_debt_and_returns():
    result = run(operating_cash_flow=[None, None], free_cash_flow=[None, None])
    assert result.status == "partial"
    assert value(result, "returns", "roe") == 20
    assert value(result, "cash_flow", "cash_conversion") is None


def test_missing_liabilities_are_not_zero():
    result = run(current_liabilities=[None, None])
    assert value(result, "liquidity", "current_ratio") is None
    assert value(result, "returns", "roce") is None


def test_negative_equity():
    result = run(book_value=[-10, -20])
    assert value(result, "debt_analysis", "debt_equity") is None
    assert value(result, "returns", "roe") is None
    assert any("Equity" in w for w in result.warnings)


def test_returns_need_an_opening_balance():
    result = run(book_value=[None, 500])
    assert value(result, "returns", "roe") is None


def test_financial_company():
    result = run(sector="Financial Services")
    assert result.status == "completed"
    assert value(result, "liquidity", "current_ratio") is None
    assert value(result, "returns", "roa") == 10
    assert result.data["working_capital"] == {}


def test_no_balance_sheet_fails():
    assert run(total_assets=[None, None]).status == "failed"


def test_skipped_when_processing_failed():
    assert run(status="failed").status == "skipped"


def test_no_inventory_line_counts_as_zero_only_for_service_sectors():
    for sector, available in (("Technology", True), ("Energy", False)):
        registry = register_stock(StockRequest("X", "NSE"),
                                  lambda t: {"longName": "X", "sector": sector, "industry": "I"})
        raw = raw_data()
        for key in [k for k in raw if k.startswith("balance_sheet")]:
            raw[key].loc["Current Assets"] = [300.0, 250.0]
            raw[key].loc["Current Liabilities"] = [200.0, 180.0]
        health = analyze_financial_health(
            process_data(registry, ModuleResult("B", "completed", data=raw)))
        assert (health.data["liquidity"]["quick_ratio"]["value"] is not None) is available


def test_bank_filing_respects_availability_date_and_recency():
    from modules.module_e_financial_health.financial_health import _bank_health

    filing = {"filed_on": "2026-11-03", "source": "SEC filing", "basis": "Consolidated",
              "cet1_percent": 14, "cet1_requirement_percent": 11.5,
              "lcr_percent": 113, "lcr_requirement_percent": 100}
    filings = {"2026-09-30": filing}
    assert _bank_health(filings, "2026-11-02") == {}
    assert _bank_health(filings, "2027-04-01") == {}
    bank = _bank_health(filings, "2026-12-24")
    assert bank["cet1_buffer_pp"] == 2.5 and bank["lcr_buffer_pp"] == 13
    assert bank["net_charge_off_percent"] is None

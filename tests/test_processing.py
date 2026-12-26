import pandas as pd

from modules.module_c_processing.normalizer import normalize_prices, price_ranges

from modules.module_a_registry.models import StockRequest
from modules.module_a_registry.registry import register_stock
from modules.module_c_processing.processor import process_data
from shared.schemas import ModuleResult

YEARS = ["2025-03-31", "2024-03-31"]  # newest first, like yfinance
QUARTERS = ["2025-03-31", "2024-12-31", "2024-09-30", "2024-06-30"]


def table(columns, rows):
    return pd.DataFrame({pd.Timestamp(c): [v[i] for v in rows.values()]
                         for i, c in enumerate(columns)}, index=list(rows))


def raw_data():
    return {
        "company_info": {"currency": "INR", "financialCurrency": "INR",
                         "marketCap": 1000.0, "sharesOutstanding": 10},
        "historical_prices": pd.DataFrame(
            {"Close": [99.0, 100.0]}, index=pd.to_datetime(["2025-04-01", "2025-04-02"])),
        "income_statement_annual": table(YEARS, {
            "Total Revenue": [500.0, 400.0], "Net Income": [50.0, 40.0],
            "Pretax Income": [70.0, 60.0], "Interest Expense": [10.0, 8.0],
            "Reconciled Depreciation": [20.0, 18.0],
            "Diluted Average Shares": [10.0, 10.0]}),
        "income_statement_quarterly": table(QUARTERS, {"Total Revenue": [4.0, 3.0, 2.0, 1.0]}),
        "balance_sheet_annual": table(YEARS, {
            "Total Assets": [900.0, 800.0], "Total Equity Gross Minority Interest": [500.0, 450.0],
            "Stockholders Equity": [480.0, 430.0], "Total Debt": [200.0, 180.0],
            "Cash And Cash Equivalents": [50.0, float("nan")]}),
        "cash_flow_annual": table(YEARS, {
            "Operating Cash Flow": [90.0, 80.0], "Capital Expenditure": [-30.0, -25.0]}),
    }


def run(raw=None, sector="Energy", request=None, status="completed"):
    registry = register_stock(request or StockRequest("X", "NSE"),
                              lambda t: {"longName": "X", "sector": sector, "industry": "I"})
    return process_data(registry, ModuleResult("B", status, data=raw or raw_data()))


def latest(result, name):
    annual = result.data["metrics"][name]["annual"]
    return annual[max(annual)]


def test_completed_and_derived_values():
    result = run()
    assert result.status == "completed"
    assert latest(result, "revenue")["status"] == "reported"
    for name, value in {"ebit": 80, "ebitda": 100, "eps": 5, "free_cash_flow": 60,
                        "total_liabilities": 400, "net_debt": 150}.items():
        assert latest(result, name)["value"] == value
        assert latest(result, name)["status"] == "derived"


def test_periods_sorted_and_capex_positive():
    result = run()
    assert list(result.data["metrics"]["revenue"]["annual"]) == ["2024-03-31", "2025-03-31"]
    assert latest(result, "capital_expenditure")["value"] == 30


def test_blank_is_missing_not_zero():
    cash = run().data["metrics"]["cash_and_equivalents"]["annual"]
    assert "2024-03-31" not in cash


def test_ttm_needs_four_quarters():
    assert run().data["metrics"]["revenue"]["ttm"]["value"] == 10
    raw = raw_data()
    raw["income_statement_quarterly"] = raw["income_statement_quarterly"].iloc[:, :3]
    assert run(raw).data["metrics"]["revenue"]["ttm"] is None


def test_enterprise_value():
    assert run().data["market_data"]["enterprise_value"]["value"] == 1150


def test_currency_mismatch_blocks_enterprise_value():
    raw = raw_data()
    raw["company_info"]["financialCurrency"] = "USD"
    assert run(raw).data["market_data"]["enterprise_value"]["value"] is None


def test_missing_cash_flow_is_partial():
    raw = raw_data()
    raw["cash_flow_annual"] = None
    result = run(raw)
    assert result.status == "partial"
    assert latest(result, "revenue")["value"] == 500
    assert any("free_cash_flow" in m for m in result.data["data_quality"]["missing_fields"])


def test_financial_company_skips_ebitda():
    result = run(sector="Financial Services")
    assert result.data["metrics"]["ebitda"]["annual"] == {}
    assert result.status == "completed"


def test_valuation_date_drops_later_periods():
    result = run(request=StockRequest("X", "NSE", valuation_date="2024-12-31"))
    assert max(result.data["metrics"]["revenue"]["annual"]) == "2024-03-31"


def test_skipped_when_acquisition_failed():
    assert run(status="failed").status == "skipped"


def test_operating_income_far_above_ebit_is_left_out():
    for operating, kept in ((120.0, False), (84.0, True), (60.0, True)):
        raw = raw_data()
        raw["income_statement_annual"].loc["Operating Income"] = [operating, operating]
        raw["income_statement_annual"].loc["EBIT"] = [80.0, 80.0]
        registry = register_stock(StockRequest("X", "NSE"),
                                  lambda t: {"longName": "X", "sector": "Energy",
                                             "industry": "I"})
        result = process_data(registry, ModuleResult("B", "completed", data=raw))
        assert bool(result.data["metrics"]["operating_income"]["annual"]) is kept
        assert any("unreliable" in w for w in result.warnings) is not kept


def test_price_ranges_use_intraday_extremes_and_keep_full_history_separate():
    full = pd.DataFrame({"Close": [35, 12, 15], "High": [40, 15, 19], "Low": [5, 8, 9]},
                        index=pd.to_datetime(["2023-01-02", "2026-03-01", "2026-12-24"]))
    recent = normalize_prices(full.iloc[1:])
    ranges = price_ranges(full, recent)
    assert ranges["all_time"]["high"] == {"price": 40, "date": "2023-01-02"}
    assert ranges["all_time"]["low"]["price"] == 5
    assert ranges["last_52_weeks"]["high"]["price"] == 19
    assert price_ranges(None, recent)["all_time"] == {}

import pandas as pd

from modules.module_a_registry.models import StockRequest
from modules.module_a_registry.registry import register_stock
from modules.module_b_acquisition.acquisition import CATEGORIES, acquire_data

TABLE = pd.DataFrame({pd.Timestamp("2025-03-31"): [1.0]}, index=["Total Revenue"])
PRICES = pd.DataFrame({"Close": [1.0, 2.0]},
                      index=pd.to_datetime(["2025-01-01", "2025-01-02"]))


class FakeTicker:
    """Stands in for yfinance.Ticker. Override any item; exceptions are raised."""

    def __init__(self, **overrides):
        self.values = {"info": {"longName": "X Ltd"}, "history": PRICES,
                       "get_shares_full": pd.Series([100]), **overrides}
        self.calls = []

    def _get(self, name):
        value = self.values.get(name, TABLE)
        if isinstance(value, Exception):
            raise value
        return value

    def __getattr__(self, name):
        return self._get(name)

    def history(self, **kwargs):
        self.calls.append(kwargs)
        return self._get("history")

    def get_shares_full(self, **kwargs):
        return self._get("get_shares_full")


def run(ticker, request=None, **kwargs):
    registry = register_stock(request or StockRequest("X", "NSE"))
    return acquire_data(registry, lambda symbol: ticker, delay=0, **kwargs)


def status_of(result, name):
    return result.data["retrieval_metadata"]["field_status"][name]


def test_completed():
    result = run(FakeTicker())
    assert result.status == "completed"
    assert result.input_coverage == {"fetched": len(CATEGORIES), "requested": len(CATEGORIES)}


def test_one_failure_keeps_the_rest():
    result = run(FakeTicker(cashflow=ConnectionError("dns")))
    assert result.status == "partial"
    assert result.data["cash_flow_annual"] is None
    assert result.data["income_statement_annual"] is not None
    assert status_of(result, "cash_flow_annual")["attempts"] == 3


def test_empty_optional_data_is_not_a_failure():
    result = run(FakeTicker(splits=pd.Series(dtype=float)))
    assert result.status == "completed"
    assert status_of(result, "splits") == {"status": "empty", "attempts": 1}


def test_empty_core_data_is_partial():
    result = run(FakeTicker(balance_sheet=pd.DataFrame()))
    assert result.status == "partial"
    assert status_of(result, "balance_sheet_annual")["status"] == "empty"


def test_invalid_ticker_fails():
    empty = pd.DataFrame()
    nothing = FakeTicker(**{name: empty for name in (
        "history", "get_shares_full", "financials", "quarterly_financials",
        "balance_sheet", "quarterly_balance_sheet", "cashflow", "quarterly_cashflow",
        "dividends", "splits", "major_holders", "institutional_holders",
        "mutualfund_holders", "recommendations")}, info={"trailingPegRatio": None})
    assert run(nothing).status == "failed"


def test_retry_recovers():
    replies = [ConnectionError("dns"), FakeTicker()]

    def factory(symbol):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    result = acquire_data(register_stock(StockRequest("X", "NSE")), factory,
                          categories=["income_statement_annual"], delay=0)
    assert result.status == "completed"
    assert status_of(result, "income_statement_annual")["attempts"] == 2


def test_max_history_is_separate_from_analysis_window():
    ticker = FakeTicker()
    run(ticker, categories=["historical_prices", "full_price_history"])
    assert [call["period"] for call in ticker.calls] == ["5y", "max"]
    ticker = FakeTicker()
    run(ticker, StockRequest("X", "NSE", analysis_period="max"),
        categories=["historical_prices", "full_price_history"])
    assert [call["period"] for call in ticker.calls] == ["max"]


def test_valuation_date_limits_prices():
    ticker = FakeTicker()
    run(ticker, StockRequest("X", "NSE", valuation_date="2025-01-02"),
        categories=["historical_prices"])
    assert str(ticker.calls[0]["start"]) == "2020-01-02"
    assert str(ticker.calls[0]["end"]) == "2025-01-03"


def test_skipped_when_module_a_failed():
    assert run(FakeTicker(), StockRequest("", "NSE")).status == "skipped"


def test_unknown_category_fails():
    assert run(FakeTicker(), categories=["nonsense"]).status == "failed"


def test_missing_quarterly_cash_flow_is_not_partial():
    result = run(FakeTicker(quarterly_cashflow=pd.DataFrame()))
    assert result.status == "completed"
    assert status_of(result, "cash_flow_quarterly")["status"] == "empty"

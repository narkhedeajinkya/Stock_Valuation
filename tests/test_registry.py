import pytest

from modules.module_a_registry.models import StockRequest
from modules.module_a_registry.registry import normalize_ticker, register_stock

INFO = {"longName": "Reliance Industries Limited", "sector": "Energy",
        "industry": "Oil & Gas Refining & Marketing"}


@pytest.mark.parametrize("symbol,exchange,expected", [
    ("reliance", "nse", "RELIANCE.NS"),
    (" RELIANCE.NS ", "NSE", "RELIANCE.NS"),
    ("500325", "BSE", "500325.BO"),
    ("M&M", "NSE", "M&M.NS"),
    ("BAJAJ-AUTO", "NSE", "BAJAJ-AUTO.NS"),
    (" aapl ", "nasdaq", "AAPL"),
    ("BRK.B", "NYSE", "BRK-B"),
    ("BRK-B", "NYSE", "BRK-B"),
])
def test_normalize(symbol, exchange, expected):
    assert normalize_ticker(symbol, exchange) == expected


@pytest.mark.parametrize("symbol,exchange", [
    ("", "NSE"), ("REL IANCE", "NSE"), ("RELIANCE", "LSE"), ("RELIANCE.NS", "NYSE"),
    ("RELIANCE.BO", "NSE"), ("500325", "NSE"),
])
def test_invalid_symbol_or_exchange(symbol, exchange):
    assert register_stock(StockRequest(symbol, exchange)).status == "failed"


@pytest.mark.parametrize("kwargs", [
    {"analysis_period": "7y"}, {"financial_basis": "mixed"},
    {"currency": "RUPEES"}, {"valuation_date": "01-01-2025"},
    {"valuation_date": "2999-01-01"}, {"peer_tickers": "ONGC"},
])
def test_invalid_config(kwargs):
    assert register_stock(StockRequest("RELIANCE", "NSE", **kwargs)).status == "failed"


def test_completed():
    result = register_stock(StockRequest("RELIANCE", "NSE"), lambda t: INFO)
    assert result.status == "completed"
    assert result.data["company"]["ticker"] == "RELIANCE.NS"
    assert result.data["company"]["sector"] == "Energy"
    assert result.data["run_id"] == result.execution_metadata["run_id"]


def test_us_exchange_validation_and_currency():
    lookup = lambda _: {**INFO, "exchange": "NMS"}
    result = register_stock(StockRequest("AAPL", "NASDAQ"), lookup)
    assert result.status == "completed"
    assert result.data["analysis_config"]["currency"] == "USD"
    assert register_stock(StockRequest("AAPL", "NYSE"), lookup).status == "failed"


def test_lookup_failure_is_partial():
    def broken(ticker):
        raise ConnectionError("offline")

    result = register_stock(StockRequest("RELIANCE", "NSE"), broken)
    assert result.status == "partial"
    assert result.data["company"]["sector"] is None
    assert any("offline" in w for w in result.warnings)


def test_peers_are_cleaned():
    request = StockRequest("RELIANCE", "NSE",
                           peer_tickers=("ongc", "ONGC.NS", "RELIANCE", "500104.BO"))
    result = register_stock(request)
    assert result.data["analysis_config"]["peer_tickers"] == ("ONGC.NS", "500104.BO")

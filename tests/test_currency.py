from datetime import date

import pandas as pd
import pytest

from modules.module_a_registry.models import StockRequest
from modules.module_a_registry.registry import register_stock
from modules.module_b_acquisition.acquisition import acquire_data
from modules.module_c_processing.currency import (already_in_price_currency, average_rate,
                                                 closing_rate, daily_rates)
from modules.module_c_processing.processor import process_data
from modules.module_e_financial_health.financial_health import analyze_financial_health
from modules.module_f_historical_valuation.historical_valuation import analyze_historical_valuation
from shared.schemas import ModuleResult
from tests.test_processing import raw_data


def rate_table():
    # 80 up to 31 March 2024, 90 afterwards
    index = pd.date_range("2022-01-01", "2025-04-02", freq="B")
    return pd.DataFrame({"Close": [80.0 if d <= pd.Timestamp("2024-03-31") else 90.0
                                   for d in index]}, index=index)


def usd(rates=True):
    raw = raw_data()
    raw["company_info"]["financialCurrency"] = "USD"
    if rates:
        raw["fx_rates"] = rate_table()
    # a rupee price that fits dollar earnings of 5 a share (P/E 20)
    raw["historical_prices"] = raw["historical_prices"] * 90
    registry = register_stock(StockRequest("X", "NSE"),
                              lambda t: {"longName": "X", "sector": "Energy", "industry": "I"})
    return process_data(registry, ModuleResult("B", "completed", data=raw))


def figure(result, name, period="2025-03-31"):
    return result.data["metrics"][name]["annual"][period]


def test_period_end_and_average_rates():
    rates = daily_rates(rate_table())
    assert closing_rate(rates, date(2024, 3, 31)) == 80
    assert average_rate(rates, date(2025, 3, 31), "annual") == pytest.approx(90)
    assert average_rate(rates, date(2015, 3, 31), "annual") is None


def test_one_bad_tick_is_ignored():
    rates = daily_rates(rate_table())
    rates[date(2025, 3, 31)] = 0.9
    assert closing_rate(rates, date(2025, 3, 31)) == 90


def test_statements_are_converted_and_labelled():
    result = usd()
    assert result.data["financial_statements"]["currency"] == "INR"
    assert result.data["financial_statements"]["converted_from"] == "USD"
    revenue = figure(result, "revenue")
    assert (revenue["value"], revenue["unit"], revenue["status"]) == (500 * 90, "INR",
                                                                      "approximate")
    assert figure(result, "revenue", "2024-03-31")["value"] == 400 * 80
    assert figure(result, "eps")["unit"] == "INR_PER_SHARE"
    assert figure(result, "diluted_shares")["value"] == 10
    assert result.data["market_data"]["enterprise_value"]["value"] is not None
    assert any("converted from USD to INR" in w for w in result.warnings)


def test_without_rates_nothing_is_mixed():
    result = usd(rates=False)
    assert figure(result, "revenue")["unit"] == "USD"
    history = analyze_historical_valuation(result)
    assert history.data == {"assessment": "insufficient_data"}
    health = analyze_financial_health(result)
    assert health.data["working_capital"] == {} or all(
        m["unit"] != "INR" for m in health.data["working_capital"].values())
    assert health.data["debt_analysis"]["net_debt_adjusted"]["unit"] == "USD"


class Ticker:
    info = {"longName": "X", "currency": "INR", "financialCurrency": "USD"}

    def history(self, **kwargs):
        return rate_table()


def test_rates_are_fetched_only_when_currencies_differ():
    registry = register_stock(StockRequest("X", "NSE"), lambda t: Ticker.info)
    asked = []

    def factory(symbol):
        asked.append(symbol)
        return Ticker()

    result = acquire_data(registry, factory, categories=["company_info"], delay=0)
    assert "USDINR=X" in asked and result.data["fx_rates"] is not None

    same = Ticker()
    same.info = {**Ticker.info, "financialCurrency": "INR"}
    result = acquire_data(registry, lambda s: same, categories=["company_info"], delay=0)
    assert "fx_rates" not in result.data


@pytest.mark.parametrize("eps,price,trailing,expected", [
    (64.0, 1600.0, None, True),     # rupee figures labelled USD
    (0.75, 1083.0, None, False),    # real dollar figures
    (0.5, 20000.0, 45.0, False),    # price cannot settle it, trailing EPS can
    (0.5, 20000.0, None, None),
    (None, 1600.0, 64.0, None),
])
def test_currency_label_is_checked_against_figures(eps, price, trailing, expected):
    assert already_in_price_currency(eps, price, trailing, 90.0) is expected


def test_mislabelled_rupee_statements_are_not_converted():
    raw = raw_data()
    raw["company_info"].update(financialCurrency="USD", trailingEps=None)
    raw["fx_rates"] = rate_table()
    registry = register_stock(StockRequest("X", "NSE"),
                              lambda t: {"longName": "X", "sector": "Energy", "industry": "I"})
    result = process_data(registry, ModuleResult("B", "completed", data=raw))
    statements = result.data["financial_statements"]
    assert statements["mislabelled_currency"] == "USD" and statements["converted_from"] is None
    assert figure(result, "revenue")["value"] == 500
    assert figure(result, "revenue")["unit"] == "INR"
    assert figure(result, "eps")["unit"] == "INR_PER_SHARE"

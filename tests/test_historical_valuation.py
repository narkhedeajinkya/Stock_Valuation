import pandas as pd
import pytest

from modules.module_f_historical_valuation.historical_valuation import (
    analyze_historical_valuation)
from shared.schemas import ModuleResult

YEARS = ["2022-03-31", "2023-03-31", "2024-03-31"]


def series(values):
    return {"annual": {y: {"value": v, "status": "reported"}
                       for y, v in zip(YEARS, values) if v is not None}}


def run(last_price=100.0, sector="Energy", status="completed", splits=None, **overrides):
    index = pd.date_range("2022-01-31", "2024-12-31", freq="ME")
    closes = [100.0] * len(index)
    closes[-1] = last_price
    prices = pd.DataFrame({"Close": closes, "Stock Splits": 0.0}, index=index)
    if splits:
        prices.loc[splits, "Stock Splits"] = 2.0
    metrics = {
        "eps": series([10, 10, 10]), "book_value": series([500, 500, 500]),
        "diluted_shares": series([10, 10, 10]), "ebitda": series([200, 200, 200]),
        "total_debt": series([300, 300, 300]),
        "cash_and_equivalents": series([100, 100, 100]),
        "free_cash_flow": series([50, 50, 50]), **overrides}
    data = {"company": {"sector": sector}, "metrics": metrics,
            "market_data": {"historical_prices": prices}}
    return analyze_historical_valuation(ModuleResult("C", status, data=data))


def test_values_and_coverage():
    result = run()
    pe = result.data["historical_pe"]
    assert result.status == "completed"
    assert (pe["current"], pe["median"]) == (10, 10)
    assert pe["financial_years"] == 3
    assert result.data["historical_pb"]["current"] == 2
    assert result.data["historical_ev_ebitda"]["current"] == 6
    assert result.data["historical_fcf_yield"]["current"] == 5


def test_no_figures_before_publication():
    # FY2022 is treated as public from 30 May 2022
    assert run().data["historical_pe"]["from"] == "2022-05-31"


def test_cheap_and_expensive():
    assert run(last_price=50).data["assessment"] == "cheap_vs_history"
    assert run(last_price=200).data["assessment"] == "expensive_vs_history"
    assert run(last_price=200).data["historical_pe"]["premium_discount"] == pytest.approx(100)


def test_losses_are_not_used_for_pe():
    result = run(eps=series([-5, -5, 10]))
    assert result.data["historical_pe"]["assessment"] == "insufficient_data"
    assert result.data["historical_pb"]["assessment"] != "insufficient_data"
    assert result.status == "partial"


def test_share_jump_drops_earlier_years():
    result = run(diluted_shares=series([10, 20, 20]))
    assert result.data["historical_pb"]["financial_years"] == 2


def test_split_after_latest_accounts():
    assert run(splits="2024-10-31").data["assessment"] == "insufficient_data"


def test_financial_company():
    result = run(sector="Financial Services")
    assert "historical_ev_ebitda" not in result.data
    assert result.status == "completed"


def test_skipped_when_processing_failed():
    assert run(status="failed").status == "skipped"

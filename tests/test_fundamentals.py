import pytest

from modules.module_d_fundamentals.fundamentals import analyze_fundamentals
from shared.schemas import ModuleResult

YEARS = ["2022-03-31", "2023-03-31", "2024-03-31", "2025-03-31"]


def series(values, status="reported"):
    return {"annual": {y: {"value": v, "status": status}
                       for y, v in zip(YEARS, values) if v is not None}}


def run(sector="Energy", status="completed", **overrides):
    metrics = {
        "revenue": series([100, 110, 121, 133.1]),
        "operating_income": series([20, 22, 24.2, 26.62]),
        "ebitda": series([25, 27.5, 30.25, 33.275]),
        "net_income": series([10, 11, 12.1, 13.31]),
        "eps": series([1, 1.1, 1.21, 1.331]),
        "diluted_shares": series([10, 10, 10, 10]),
        **overrides,
    }
    data = {"company": {"sector": sector}, "metrics": metrics}
    return analyze_fundamentals(ModuleResult("C", status, data=data))


def test_growth_cagr_and_margins():
    result = run()
    revenue = result.data["revenue_analysis"]
    profit = result.data["profit_analysis"]
    assert result.status == "completed"
    assert revenue["growth_1y"]["value"] == pytest.approx(10)
    assert revenue["cagr_3y"]["value"] == pytest.approx(10)
    assert revenue["cagr_5y"]["value"] is None
    assert revenue["trend"] == "steady"
    assert revenue["streak"] == {"direction": "growth", "periods": 3}
    assert profit["operating_margin"]["value"] == pytest.approx(20)
    assert profit["net_profit_margin"]["value"] == pytest.approx(10)


def test_loss_base_gives_no_growth_figure():
    result = run(net_income=series([10, 11, -5, 8]))
    assert result.data["profit_analysis"]["growth_1y"]["value"] is None
    assert result.status == "partial"


def test_decline_is_detected():
    result = run(revenue=series([100, 120, 110, 99]))
    assert result.data["revenue_analysis"]["trend"] == "declining"
    assert result.data["revenue_analysis"]["streak"] == {"direction": "decline", "periods": 2}


def test_bonus_issue_blocks_eps_growth():
    result = run(diluted_shares=series([10, 10, 10, 20]))
    assert result.data["earnings_analysis"]["eps_growth"]["value"] is None
    assert result.data["revenue_analysis"]["growth_1y"]["value"] is not None


def test_missing_eps_keeps_revenue_growth():
    result = run(eps={"annual": {}})
    assert result.status == "partial"
    assert result.data["revenue_analysis"]["growth_1y"]["value"] is not None


def test_latest_year_is_not_replaced_by_an_older_one():
    result = run(net_income=series([10, 11, 12, None]))
    assert result.data["profit_analysis"]["latest_net_income"] is None
    assert result.data["profit_analysis"]["growth_1y"]["value"] is None


def test_mixed_reported_and_derived_ebitda_is_not_compared():
    mixed = series([25, 27.5, 30.25, 33.275])
    mixed["annual"]["2025-03-31"]["status"] = "derived"
    assert run(ebitda=mixed).data["profit_analysis"]["ebitda_growth_1y"]["value"] is None


def test_financial_company():
    result = run(sector="Financial Services")
    assert result.data["profit_analysis"]["operating_margin"]["value"] is None
    assert result.status == "completed"


def test_skipped_when_processing_failed():
    assert run(status="failed").status == "skipped"

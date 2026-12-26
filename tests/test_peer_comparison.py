from modules.module_g_peer_comparison.peer_comparison import Package, compare_peers
from shared.schemas import ModuleResult

YEAR = "2025-03-31"


def company(ticker, cap=1000.0, income=100.0, industry="Oil", sector="Energy",
            status="completed", currency="INR"):
    values = {"net_income": income, "book_value": 500.0, "ebit": 150.0,
              "depreciation_amortization": 50.0, "total_debt": 300.0,
              "cash_and_equivalents": 100.0}
    data = {
        "company": {"ticker": ticker, "sector": sector, "industry": industry},
        "metrics": {n: {"annual": {YEAR: {"value": v}}} for n, v in values.items()},
        "market_data": {"market_cap": {"value": cap, "unit": "INR"}},
        "financial_statements": {"currency": currency}}
    empty = ModuleResult("D", "completed", data={})
    return Package(ModuleResult("C", status, data=data), empty, empty)


PEERS = [company("P1.NS", cap=2000), company("P2.NS", cap=2000),
         company("P3.NS", cap=2000, industry="Telecom")]


def test_multiples_median_and_assessment():
    result = compare_peers(company("T.NS"), PEERS)
    mine = result.data["companies"][0]
    assert result.status == "completed"
    assert (mine["pe"], mine["pb"], mine["ev_ebitda"]) == (10, 2, 6)
    assert result.data["peer_statistics"]["median_pe"] == 20
    assert result.data["target_vs_peers"]["pe_premium_discount"] == -50
    assert result.data["assessment"] == "cheaper_than_peers"
    assert result.data["rankings"]["pe"] == {"rank": 4, "of": 4}
    assert any("P3.NS" in w for w in result.warnings)


def test_same_industry_needs_three_peers():
    result = compare_peers(company("T.NS"), PEERS)
    assert result.data["same_industry_statistics"]["count_pe"] == 2
    assert result.data["target_vs_same_industry"]["pe_premium_discount"] is None


def test_one_peer_is_not_a_median():
    result = compare_peers(company("T.NS"), PEERS[:1])
    assert result.status == "partial"
    assert result.data["assessment"] == "insufficient_data"


def test_loss_making_peer_has_no_pe():
    result = compare_peers(company("T.NS"), PEERS + [company("L.NS", income=-5)])
    assert result.data["peer_statistics"]["count_pe"] == 3
    assert result.data["peer_statistics"]["count_pb"] == 4


def test_financial_and_failed_peers_are_left_out():
    extra = [company("BANK.NS", sector="Financial Services"),
             company("X.NS", status="failed")]
    result = compare_peers(company("T.NS"), PEERS + extra)
    assert result.data["peers_analyzed"] == ["P1.NS", "P2.NS", "P3.NS"]


def test_currency_mismatch_has_no_multiples():
    result = compare_peers(company("T.NS", currency="USD"), PEERS)
    assert result.data["companies"][0]["pe"] is None


def test_no_peers():
    assert compare_peers(company("T.NS"), []).status == "skipped"


def test_implausible_multiple_is_left_out():
    bad = company("BAD.NS", cap=20)  # P/E 0.2, P/B 0.04
    result = compare_peers(company("T.NS"), PEERS + [bad])
    assert result.data["peer_statistics"]["count_pe"] == 3
    assert result.data["peer_statistics"]["count_pb"] == 3
    assert any("BAD.NS" in w and "implausible" in w for w in result.warnings)

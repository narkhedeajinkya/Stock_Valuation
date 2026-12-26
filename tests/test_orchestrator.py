import json
from datetime import date

import pandas as pd
import pytest

from modules.module_l_orchestration import orchestrator
from modules.module_l_orchestration.dependency_manager import Step, execute, order
from modules.module_l_orchestration.orchestrator import Services, peers_for, run_analysis
from shared.schemas import ModuleResult

YEARS = [pd.Timestamp(f"{y}-03-31") for y in (2026, 2025, 2024, 2023)]


def table(rows):
    return pd.DataFrame({y: list(rows.values()) for y in YEARS}, index=list(rows))


class FakeTicker:
    info = {"longName": "Test Co", "sector": "Energy", "industry": "Oil", "currency": "INR",
            "financialCurrency": "INR", "marketCap": 1e12, "sharesOutstanding": 1e9}
    financials = quarterly_financials = table({
        "Total Revenue": 9e11, "Net Income": 8e10, "EBIT": 1e11, "Diluted EPS": 80.0,
        "Reconciled Depreciation": 4e10, "Operating Income": 9e10})
    balance_sheet = quarterly_balance_sheet = table({
        "Total Assets": 2e12, "Stockholders Equity": 9e11, "Total Debt": 4e11,
        "Cash And Cash Equivalents": 1e11})
    cashflow = quarterly_cashflow = table({
        "Operating Cash Flow": 1.5e11, "Capital Expenditure": -9e10})
    dividends = splits = pd.Series(dtype=float)
    major_holders = institutional_holders = mutualfund_holders = recommendations = None

    def history(self, **kwargs):
        index = pd.date_range("2022-01-01", date.today())
        return pd.DataFrame({"Close": 1000.0, "Stock Splits": 0.0}, index=index)

    def get_shares_full(self, **kwargs):
        return pd.Series([1e9], index=[pd.Timestamp("2026-01-01")])


def services(tmp_path, peers=None):
    peers_file = tmp_path / "peers.json"
    peers_file.write_text(json.dumps({"T.NS": peers or []}))
    assumptions = tmp_path / "assumptions.json"
    assumptions.write_text(orchestrator.Path("assumptions.json").read_text())
    return Services(lambda t: FakeTicker.info, lambda s: FakeTicker(), peers_file,
                    assumptions, tmp_path / "reports")


def step(name, status="completed", **kwargs):
    return Step(name, lambda r: ModuleResult(name, status), **kwargs)


def test_dependencies_decide_the_order():
    steps = [step("C", requires=("B",)), step("B", requires=("A",)), step("A")]
    assert [s.module_id for s in order(steps)] == ["A", "B", "C"]


def test_circular_and_unknown_dependencies_are_rejected():
    with pytest.raises(ValueError):
        order([step("A", requires=("B",)), step("B", requires=("A",))])
    with pytest.raises(ValueError):
        order([step("A", after=("Z",))])


def test_crash_is_contained_and_only_dependants_are_skipped():
    def crash(results):
        raise RuntimeError("boom")

    results, _ = execute([step("A"), Step("B", crash, requires=("A",)),
                          step("C", requires=("B",)), step("D", after=("B",))])
    assert results["B"].status == "failed" and "boom" in results["B"].errors[0]
    assert results["C"].status == "skipped"
    assert results["D"].status == "completed"


def test_full_run(tmp_path):
    run = run_analysis("T", "NSE", services(tmp_path))
    assert list(run.data["module_status"]) == list("ABCDEFGHIJK")
    assert run.data["ticker"] == "T.NS" and run.data["run_id"]
    assert run.status == "partial"       # no peers listed for this company
    assert run.data["module_status"]["K"] in ("completed", "partial")
    assert run.data["final_report"]["generated_artifacts"]["html_path"]


@pytest.mark.parametrize("exchange,code,peer_code", [
    ("NYSE", "NYQ", "NMS"), ("NASDAQ", "NMS", "NYQ"),
])
def test_us_report_with_cross_exchange_peer(tmp_path, exchange, code, peer_code):
    base = services(tmp_path)
    base.peers_file.write_text(json.dumps({"T": ["P"]}))
    info = {key: value for key, value in FakeTicker.info.items()
            if key not in ("currency", "financialCurrency")}
    base.lookup = lambda ticker: {**info, "exchange": code if ticker == "T" else peer_code}

    class USTicker(FakeTicker):
        def __init__(self, ticker):
            self.info = base.lookup(ticker)

    base.ticker_factory = USTicker
    run = run_analysis("T", exchange, base)
    results = run.data["results"]
    assert run.data["ticker"] == "T"
    assert results["C"].data["market_data"]["current_price"]["unit"] == "USD_PER_SHARE"
    assert any("90-day publication" in note for note in results["F"].warnings)
    assert [company["ticker"] for company in results["G"].data["companies"]] == ["T", "P"]
    files = run.data["final_report"]["generated_artifacts"]
    page = orchestrator.Path(files["html_path"]).read_text(encoding="utf-8")
    assert "USD_PER_SHARE" in page and " Cr" not in page
    assert orchestrator.Path(files["json_path"]).is_file()


@pytest.mark.parametrize("name, module", [
    ("analyze_fundamentals", "D"), ("analyze_financial_health", "E"),
    ("analyze_historical_valuation", "F"), ("compare_peers", "G"),
    ("value_company", "H"), ("analyze_risk", "I"), ("score_company", "J")])
def test_one_broken_module_does_not_stop_the_report(tmp_path, monkeypatch, name, module):
    def crash(*args, **kwargs):
        raise KeyError("broken")

    monkeypatch.setattr(orchestrator, name, crash)
    run = run_analysis("T", "NSE", services(tmp_path))
    statuses = run.data["module_status"]
    assert statuses[module] == "failed"
    # others may report that they lack inputs, but none may crash or be skipped
    assert [e for e in run.data["errors"] if "Unexpected error" in e] == [
        f"{module}: Unexpected error: KeyError: 'broken'"]
    assert "skipped" not in [s for m, s in statuses.items() if m != "G"]
    assert statuses["K"] in ("completed", "partial")
    assert run.data["final_report"]["generated_artifacts"]["html_path"]


def test_invalid_symbol_skips_everything(tmp_path):
    run = run_analysis("!!", "NSE", services(tmp_path))
    assert run.status == "failed"
    assert set(list(run.data["module_status"].values())[1:]) == {"skipped"}


def test_bad_peer_is_left_out(tmp_path, monkeypatch):
    def crash(ticker, services):
        raise RuntimeError("no data")

    monkeypatch.setattr(orchestrator, "load_peer", crash)
    run = run_analysis("T", "NSE", services(tmp_path, peers=["P.NS"]))
    assert any("Peer P.NS not loaded" in w for w in run.data["warnings"])


def test_unreadable_peers_file_is_a_warning(tmp_path):
    path = tmp_path / "peers.json"
    path.write_text("{not json")
    peers, warnings = peers_for("T", "NSE", path)
    assert peers == () and warnings

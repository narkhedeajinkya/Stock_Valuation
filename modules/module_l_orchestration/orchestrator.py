"""Module L: Orchestration. Coordinates the modules; it calculates nothing."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Optional

from modules.module_a_registry.models import StockRequest
from modules.module_a_registry.registry import normalize_ticker, register_stock, yahoo_us_exchange
from modules.module_b_acquisition.acquisition import acquire_data
from modules.module_b_acquisition.sec_bank_filings import BANK_CIKS, fetch_bank_filings
from modules.module_c_processing.processor import process_data
from modules.module_d_fundamentals.fundamentals import analyze_fundamentals
from modules.module_e_financial_health.financial_health import analyze_financial_health
from modules.module_f_historical_valuation.historical_valuation import analyze_historical_valuation
from modules.module_g_peer_comparison.peer_comparison import Package, compare_peers
from modules.module_h_intrinsic_valuation.valuation_engine import value_company
from modules.module_i_risk.risk_analysis import analyze_risk
from modules.module_j_scoring.scoring import score_company
from modules.module_k_reporting.report_generator import generate_report
from modules.module_l_orchestration.dependency_manager import UNUSABLE, Step, execute
from shared.schemas import ModuleResult, utc_now

PEER_CATEGORIES = ("company_info", "historical_prices", "income_statement_annual",
                   "balance_sheet_annual", "cash_flow_annual", "shares_history")


@dataclass
class Services:
    """Everything that reaches outside the program."""
    lookup: Callable            # company information, for Module A
    ticker_factory: Callable    # provider object, for Module B
    peers_file: Path
    assumptions_file: Path
    reports_dir: Path


def peers_for(symbol: str, exchange: str, peers_file: Path) -> tuple[tuple, list]:
    """Returns (peer tickers, warnings). A bad symbol is left for Module A."""
    try:
        ticker = normalize_ticker(symbol, exchange)
    except ValueError:
        return (), []
    if not peers_file.exists():
        return (), [f"{peers_file.name} not found; no peer comparison"]
    try:
        return tuple(json.loads(peers_file.read_text()).get(ticker, ())), []
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        return (), [f"{peers_file.name} could not be read: {exc}"]


def load_peer(ticker: str, services: Services) -> Package:
    """Modules A to E for one peer."""
    lookup = services.lookup
    if ticker.endswith((".NS", ".BO")):
        exchange = "BSE" if ticker.endswith(".BO") else "NSE"
    else:
        info = lookup(ticker) or {}
        exchange = yahoo_us_exchange(info)
        if exchange is None:
            raise ValueError(f"Yahoo did not identify a NYSE or NASDAQ listing for {ticker}")
        lookup = lambda _: info
    registry = register_stock(StockRequest(ticker, exchange), lookup)
    acquired = acquire_data(registry, services.ticker_factory, categories=PEER_CATEGORIES)
    processed = process_data(registry, acquired)
    return Package(processed, analyze_fundamentals(processed),
                   analyze_financial_health(processed))


def build_steps(symbol: str, exchange: str, services: Services,
                progress: Callable[[str], None]) -> list:
    peers, peer_notes = peers_for(symbol, exchange, services.peers_file)

    def a(r):
        request = StockRequest(symbol, exchange, peer_tickers=peers)
        return register_stock(request, services.lookup)

    def b(r):
        return acquire_data(r["A"], services.ticker_factory, progress=progress)

    def g(r):
        loaded, failures = [], []
        for ticker in r["A"].data["analysis_config"]["peer_tickers"]:
            progress(f"peer {ticker}")
            try:
                loaded.append(load_peer(ticker, services))
            except Exception as exc:   # one bad peer must not lose the others
                failures.append(f"Peer {ticker} not loaded: {type(exc).__name__}: {exc}")
        outcome = compare_peers(Package(r["C"], r["D"], r["E"]), loaded)
        outcome.warnings.extend(peer_notes + failures)
        return outcome

    def e(r):
        company = r["C"].data.get("company", {})
        if company.get("sector") != "Financial Services":
            return analyze_financial_health(r["C"])
        ticker = company["ticker"]
        try:
            settings = json.loads(services.assumptions_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            settings = {}
        configured = settings.get("stocks", {}).get(ticker, {}).get("bank_filings", {})
        valuation_date = r["A"].data["analysis_config"].get("valuation_date")
        as_of = valuation_date or date.today().isoformat()
        auto, notes = {}, []
        if ticker in BANK_CIKS:
            progress(f"{ticker} SEC bank filings")
            try:
                auto, notes = fetch_bank_filings(ticker, as_of,
                                                 include_supplemental=valuation_date is None)
            except (OSError, ValueError, KeyError) as exc:
                notes = [f"Automatic SEC filing retrieval unavailable: {exc}"]
        outcome = analyze_financial_health(r["C"], {**configured, **auto}, bank_as_of=as_of)
        if not auto and outcome.data.get("bank_health"):
            notes.append("Used locally configured bank filing")
        outcome.warnings.extend(notes)
        return outcome

    def h(r):
        assumptions = json.loads(services.assumptions_file.read_text())
        return value_company(r["C"], r["D"], r["E"], r["F"], r["G"], assumptions)

    return [
        Step("A", a),
        Step("B", b, requires=("A",)),
        Step("C", lambda r: process_data(r["A"], r["B"]), requires=("A", "B")),
        Step("D", lambda r: analyze_fundamentals(r["C"]), requires=("C",)),
        Step("E", e, requires=("C",)),
        Step("F", lambda r: analyze_historical_valuation(r["C"]), requires=("C",)),
        Step("G", g, requires=("C",), after=("D", "E")),
        Step("H", h, requires=("C",), after=("D", "E", "F", "G")),
        Step("I", lambda r: analyze_risk(r["C"], r["D"], r["E"], r["F"], r["G"], r["H"], r["B"]),
             requires=("C",), after=("D", "E", "F", "G", "H")),
        Step("J", lambda r: score_company(r["C"], r["D"], r["E"], r["H"], r["I"]),
             requires=("C",), after=("D", "E", "H", "I")),
        Step("K", lambda r: generate_report(
                 r["A"], {k: v for k, v in r.items() if k in "CDEFGHIJ"}, services.reports_dir),
             requires=("A",), after=("B", "C", "D", "E", "F", "G", "H", "I", "J")),
    ]


def _overall(results: dict) -> str:
    if any(results[m].status in UNUSABLE for m in "ABC"):
        return "failed"
    return "completed" if all(r.status == "completed" for r in results.values()) else "partial"


def run_analysis(symbol: str, exchange: str, services: Services,
                 on_result: Optional[Callable] = None,
                 progress: Callable[[str], None] = lambda text: None) -> ModuleResult:
    """Run Module L: the whole analysis for one stock."""
    started = utc_now()
    results, seconds = execute(build_steps(symbol, exchange, services, progress), on_result)
    company = results["A"].data.get("company", {})
    status = _overall(results)
    data = {
        "run_id": results["A"].data.get("run_id"),
        "ticker": company.get("ticker"),
        "execution_status": status,
        "module_status": {m: r.status for m, r in results.items()},
        "duration_seconds": seconds,
        "warnings": [f"{m}: {text}" for m, r in results.items() for text in r.warnings],
        "errors": [f"{m}: {text}" for m, r in results.items() for text in r.errors],
        "final_report": results["K"].data,
        "results": results,
    }
    return ModuleResult(
        "L", status, data=data,
        execution_metadata={"run_id": data["run_id"], "started_at": started,
                            "completed_at": utc_now()})

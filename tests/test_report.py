import json

import pandas as pd

from modules.module_k_reporting.report_generator import generate_report, to_plain
from shared.schemas import ModuleResult

RECORD = {"value": 500_000_000.0, "unit": "INR", "period": "2026-03-31",
          "status": "reported", "source": "yfinance", "confidence": "high", "formula": None}


def registry():
    return ModuleResult("A", "completed", data={
        "company": {"ticker": "T.NS", "company_name": "<Test & Co>"},
        "analysis_config": {}, "run_id": "analysis_1"})


def results():
    processed = ModuleResult("C", "completed", data={
        "market_data": {"current_price": RECORD, "historical_prices": pd.DataFrame({"a": [1]})},
        "financial_statements": {"basis_verified": False, "currency": "INR"},
        "data_quality": {}, "metrics": {"revenue": {"annual": {"2026-03-31": RECORD}}}})
    final = ModuleResult("J", "completed", data={
        "scores": {"risk": 16}, "reasoning": ["Because"], "data_confidence": "low",
        "final_classification": "fairly_valued", "margin_of_safety": float("nan"),
        "confidence_drivers": ["Low: Method spread > threshold"],
        "valuation_range": {"scenario_low": 100, "scenario_high": 200,
                            "method_base_low": 80, "method_base_high": 210}})
    out = {"C": processed, "J": final}
    out.update({k: ModuleResult(k, "completed", data={"a": 1}) for k in "DEFGHI"})
    return out


def test_writes_both_files(tmp_path):
    result = generate_report(registry(), results(), tmp_path)
    assert result.status == "completed"
    paths = result.data["generated_artifacts"]
    saved = json.loads(open(paths["json_path"], encoding="utf-8").read())
    assert saved["generated_artifacts"]["html_path"] == paths["html_path"]
    assert paths["pdf_path"] is None and paths["excel_path"] is None
    assert saved["generated_artifacts"]["concise_html_path"] == paths["concise_html_path"]
    concise = json.loads(open(paths["concise_json_path"], encoding="utf-8").read())
    assert concise["current_price"] == RECORD["value"]
    assert concise["price_signal"] == "unavailable"
    page = open(paths["concise_html_path"], encoding="utf-8").read()
    assert "All-time high" in page and "52-week low" in page and "Valuation unavailable" in page


def test_html_shows_result_period_and_source_and_is_escaped(tmp_path):
    path = generate_report(registry(), results(), tmp_path).data["generated_artifacts"]["html_path"]
    page = open(path, encoding="utf-8").read()
    assert "Fairly valued" in page and "confidence: low" in page
    assert "What drives confidence" in page and "Method spread &gt; threshold" in page
    assert "Blended scenario range" in page and "Base estimates across weighted methods" in page
    assert "2026-03-31" in page and "yfinance" in page and "50 Cr" in page
    assert "&lt;Test &amp; Co&gt;" in page and "<Test & Co>" not in page


def test_missing_module_is_reported(tmp_path):
    only = results()
    del only["G"]
    result = generate_report(registry(), only, tmp_path)
    assert result.status == "partial"
    assert result.data["sections"]["peer_comparison"]["status"] == "unavailable"


def test_tables_and_nan_are_not_written():
    plain = to_plain({"historical_prices": 1, "t": pd.DataFrame(), "n": float("nan")})
    assert plain == {"t": None, "n": None}


def test_unwritable_folder_fails_cleanly(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    result = generate_report(registry(), results(), blocker)
    assert result.status == "failed"
    assert result.data["generated_artifacts"]["html_path"] is None


def test_skipped_without_company():
    assert generate_report(ModuleResult("A", "failed"), {}).status == "skipped"

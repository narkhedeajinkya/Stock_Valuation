"""Module K: Report Generation (HTML and JSON).

Presents what the other modules produced; it calculates no new figures.
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime
from html import escape
from pathlib import Path
from typing import Any

from shared.schemas import ModuleResult, utc_now

SECTIONS = {  # section -> module letter
    "fundamental_analysis": "D", "financial_health": "E", "historical_valuation": "F",
    "peer_comparison": "G", "intrinsic_valuation": "H", "risk_analysis": "I",
    "final_assessment": "J",
}
LIMITATIONS = [
    "This is an analytical screening, not a forecast or investment advice.",
    "Data comes from yfinance, which is not an authoritative or complete source. "
    "Check important figures against company filings.",
    "Scores, risk thresholds and valuation assumptions are chosen rules, not "
    "industry standards.",
    "Missing information is shown as unavailable or unknown, never as zero.",
]
RECORD_KEYS = ("value", "unit", "period", "status", "source", "confidence", "formula")
SKIP = ("historical_prices",)   # price table: too large for a report


def to_plain(value: Any) -> Any:
    """Turns results into JSON-safe values. Tables are left out."""
    if isinstance(value, dict):
        return {str(k): to_plain(v) for k, v in value.items() if k not in SKIP}
    if isinstance(value, (list, tuple)):
        return [to_plain(v) for v in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "columns") or hasattr(value, "index") and hasattr(value, "dtype"):
        return None
    if hasattr(value, "item"):          # numpy scalar
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _section(result) -> dict:
    if result is None:
        return {"status": "unavailable", "data": {}, "warnings": [],
                "errors": ["This module did not run"]}
    return {"status": result.status, "data": to_plain(result.data),
            "warnings": list(result.warnings), "errors": list(result.errors)}


def build_report(registry: ModuleResult, results: dict) -> dict:
    """results: module letter -> ModuleResult."""
    company = registry.data.get("company", {})
    processed = results.get("C")
    data = processed.data if processed else {}
    overview = _section(processed)
    overview["data"] = to_plain({"company": company,
                                 "analysis_config": registry.data.get("analysis_config", {}),
                                 "market_data": data.get("market_data", {})})
    quality = _section(processed)
    overview["warnings"] = []          # listed once, under data quality
    quality["data"] = to_plain({
        "limitations": LIMITATIONS,
        "statement_basis_verified": data.get("financial_statements", {}).get("basis_verified"),
        "currency": data.get("financial_statements", {}).get("currency"),
        "converted_from": data.get("financial_statements", {}).get("converted_from") or "none",
        "exchange_rates": data.get("financial_statements", {}).get("exchange_rates", {}),
        "data_quality": data.get("data_quality", {}),
        "metrics": data.get("metrics", {}),
    })
    sections = {"company_overview": overview}
    sections.update({name: _section(results.get(letter))
                     for name, letter in SECTIONS.items()})
    sections["data_quality_and_limitations"] = quality
    return {
        "report_metadata": {
            "ticker": company.get("ticker"), "company_name": company.get("company_name"),
            "run_id": registry.execution_metadata.get("run_id") or registry.data.get("run_id"),
            "analysis_date": date.today().isoformat()},
        "sections": sections,
        "generated_artifacts": {"pdf_path": None, "excel_path": None,
                                "json_path": None, "html_path": None,
                                "concise_json_path": None, "concise_html_path": None},
    }


def build_concise_report(report: dict) -> dict:
    sections = report["sections"]
    overview = sections["company_overview"]["data"]
    company = overview.get("company", {})
    market = overview.get("market_data", {})
    final = sections["final_assessment"]["data"]
    price = market.get("current_price") or {}
    return {
        "report_metadata": {**report["report_metadata"], "exchange": company.get("exchange")},
        "price_as_of": market.get("price_as_of"),
        "current_price": price.get("value"),
        "price_unit": price.get("unit"),
        "price_signal": final.get("price_signal", "unavailable"),
        "analysis_classification": final.get("final_classification"),
        "confidence": final.get("data_confidence"),
        "bank_health_score": (final.get("scores", {}).get("financial_health")
                              if final.get("bank_health_scoring") else None),
        "estimated_fair_value": final.get("estimated_fair_value"),
        "margin_of_safety_percent": final.get("margin_of_safety"),
        "price_ranges": market.get("price_ranges", {}),
        "price_history_basis": "Yahoo Finance daily intraday prices, split-adjusted and "
                               "without dividend adjustments. All-time means the history Yahoo returned.",
    }


# --- HTML ---------------------------------------------------------------

def _title(key: str) -> str:
    text = str(key).replace("_", " ")
    return text[:1].upper() + text[1:]


def _text(value: Any, unit: str | None = None) -> str:
    if value is None:
        return '<span class="na">unavailable</span>'
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        if unit == "INR":
            return f"{value / 1e7:,.0f} Cr"
        shown = f"{value:,}" if isinstance(value, int) else f"{value:,.2f}"
        return shown + (f" {escape(unit)}" if unit else "")
    return escape(str(value))


def _is_record(value: Any) -> bool:
    return isinstance(value, dict) and "value" in value and "status" in value


def _cell(value: Any) -> str:
    if _is_record(value):
        return _text(value["value"], value.get("unit"))
    if isinstance(value, dict):
        return "; ".join(f"{escape(_title(k))}: {_cell(v)}" for k, v in value.items()) or "none"
    if isinstance(value, list):
        return ", ".join(_cell(v) for v in value) or "none"
    return _text(value)


def _table(head: list, rows: list) -> str:
    top = "".join(f"<th>{escape(_title(h))}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><tr>{top}</tr>{body}</table></div>'


def _record_table(records: list) -> str:
    """records: (name, record) pairs, shown with period, status and source."""
    head = ["figure", *RECORD_KEYS[:1], *RECORD_KEYS[2:]]
    rows = [[escape(_title(name)), _text(r.get("value"), r.get("unit")),
             *[escape(str(r.get(k) or "-")) for k in RECORD_KEYS[2:]]]
            for name, r in records]
    return _table(head, rows)


def _is_grid(data: dict) -> bool:
    """Two or more small dictionaries that mostly share the same keys."""
    rows = list(data.values())
    if len(rows) < 2 or not all(isinstance(r, dict) and r and not _is_record(r) for r in rows):
        return False
    if any(isinstance(v, dict) and any(isinstance(x, (dict, list)) for x in v.values())
           for r in rows for v in r.values()):
        return False
    shared = set(rows[0]).intersection(*rows[1:])
    return bool(shared) and len(set().union(*rows)) <= 12


def _render(data: Any, level: int = 3) -> str:
    if isinstance(data, list):
        if not data:
            return "<p>None.</p>"
        if all(isinstance(v, dict) for v in data):
            head = list(dict.fromkeys(k for row in data for k in row))
            return _table(head, [[_cell(row.get(k)) for k in head] for row in data])
        return "<ul>" + "".join(f"<li>{_cell(v)}</li>" for v in data) + "</ul>"
    if not isinstance(data, dict):
        return f"<p>{_text(data)}</p>"
    if _is_grid(data):              # similar entries side by side in one table
        head = list(dict.fromkeys(k for row in data.values() for k in row))
        return _table(["item", *head],
                      [[escape(_title(name)), *[_cell(row[k]) if k in row else "-" for k in head]]
                       for name, row in data.items()])
    records = [(k, v) for k, v in data.items() if _is_record(v)]
    scalars = [(k, v) for k, v in data.items() if not isinstance(v, (dict, list))]
    nested = [(k, v) for k, v in data.items()
              if isinstance(v, (dict, list)) and not _is_record(v)]
    out = _record_table(records) if records else ""
    if scalars:
        out += _table(["item", "value"], [[escape(_title(k)), _text(v)] for k, v in scalars])
    for key, value in nested:
        heading = min(level, 5)
        out += f"<h{heading}>{escape(_title(key))}</h{heading}>{_render(value, level + 1)}"
    return out or "<p>None.</p>"


def _metrics_table(metrics: dict) -> str:
    """Latest annual figure for each metric; every period is in the JSON file."""
    records = [(name, periods["annual"][max(periods["annual"])])
               for name, periods in metrics.items() if periods.get("annual")]
    return _record_table(records) if records else "<p>No metrics available.</p>"


def _summary(sections: dict) -> str:
    final = sections["final_assessment"]["data"]
    if not final:
        return ('<div class="box"><h2>Result</h2><p>No classification: the scoring step '
                "did not produce a result.</p></div>")
    scores = _table(["score", "out of 100"],
                    [[escape(_title(k)), _text(v)] for k, v in final["scores"].items()])
    market = sections["company_overview"]["data"].get("market_data", {})
    price_unit = (market.get("current_price") or {}).get("unit")
    reasons = "".join(f"<li>{escape(r)}</li>" for r in final["reasoning"])
    confidence = "".join(f"<li>{escape(r)}</li>" for r in final.get("confidence_drivers", []))
    confidence_section = f"<h3>What drives confidence</h3><ul>{confidence}</ul>" if confidence else ""
    ranges = final.get("valuation_range", {})
    range_section = ""
    for label, low, high in (
        ("Blended scenario range", "scenario_low", "scenario_high"),
        ("Base estimates across weighted methods", "method_base_low", "method_base_high"),
    ):
        if ranges.get(low) is not None and ranges.get(high) is not None:
            range_section += (f"<p>{label}: {_text(ranges[low], price_unit)} to "
                              f"{_text(ranges[high], price_unit)}</p>")
    return (f'<div class="box"><h2>{escape(_title(final["final_classification"]))} '
            f'&middot; confidence: {escape(final["data_confidence"])}</h2>'
            f'<p>Current price: {_text(final.get("current_price"), price_unit)} | '
            f'Estimated fair value: {_text(final.get("estimated_fair_value"), price_unit)} | '
            f'Margin of safety %: {_text(final.get("margin_of_safety"))}</p>'
            f"{range_section}<ul>{reasons}</ul>{confidence_section}{scores}<p>Higher risk score means higher risk.</p></div>")


CSS = """body{font-family:system-ui,sans-serif;max-width:960px;margin:auto;padding:16px;
color:#1b1b1b;background:#fff;line-height:1.45}
table{border-collapse:collapse;margin:8px 0;font-size:14px}
th,td{border:1px solid #ccc;padding:4px 8px;text-align:left;vertical-align:top}
th{background:#f0f0f0}.scroll{overflow-x:auto}.na{color:#888}
.box{border:2px solid #444;border-radius:6px;padding:0 16px}
.warn{background:#fff6dc;border-left:4px solid #d9a400;padding:6px 12px}
h2{border-bottom:1px solid #ddd;padding-bottom:4px}"""


def _html_page(title: str, body: str) -> str:
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{escape(title)}</title><style>{CSS}</style></head>"
            f"<body>{body}</body></html>")


def render_concise_html(summary: dict) -> str:
    meta = summary["report_metadata"]
    name = meta.get("company_name") or meta.get("ticker") or "Unknown company"
    unit = summary["price_unit"]
    signal = {
        "potentially_undervalued": "Potentially cheap",
        "potentially_overvalued": "Potentially expensive",
        "fairly_valued": "Near estimated fair value",
    }.get(summary["price_signal"], "Valuation unavailable")
    rows = []
    for key, label in (("all_time", "All-time"), ("last_52_weeks", "52-week")):
        window = summary["price_ranges"].get(key, {})
        for end in ("high", "low"):
            point = window.get(end, {})
            rows.append([f"{label} {end}", _text(point.get("price"), unit),
                         _text(point.get("date"))])
    coverage = summary["price_ranges"].get("all_time", {})
    window = ""
    if coverage:
        window = (f" Provider history runs from {escape(coverage['from'])} "
                  f"through {escape(coverage['through'])}.")
    classification = summary["analysis_classification"]
    note = ""
    if classification in ("potential_value_trap", "insufficient_evidence") and summary["price_signal"] != "unavailable":
        note = f"<p>Broader assessment: {escape(_title(classification))}.</p>"
    if summary.get("bank_health_score") is not None:
        note += f"<p>Bank financial health: {_text(summary['bank_health_score'])}/100.</p>"
    body = (
        f"<h1>{escape(name)}</h1><p>{_text(meta.get('ticker'))} | {_text(meta.get('exchange'))}</p>"
        f"<div class='box'><h2>{signal}</h2>"
        f"<p>Current price: {_text(summary['current_price'], unit)} "
        f"(as of {_text(summary['price_as_of'])})</p>"
        f"<p>Estimated fair value: {_text(summary['estimated_fair_value'], unit)} | "
        f"Margin of safety (%): {_text(summary['margin_of_safety_percent'])} | "
        f"Confidence: {_text(summary['confidence'])}</p>{note}</div>"
        f"<h2>Price history</h2>{_table(['range', 'price', 'date'], rows)}"
        f"<p>{escape(summary['price_history_basis'])}{window}</p>"
    )
    return _html_page(f"{name} concise stock report", body)


def render_html(report: dict) -> str:
    meta, sections = report["report_metadata"], report["sections"]
    name = meta.get("company_name") or meta.get("ticker") or "Unknown company"
    parts = [f"<h1>{escape(name)}</h1><p>{escape(str(meta.get('ticker')))} | "
             f"Analysis date: {meta['analysis_date']} | Run: {escape(str(meta['run_id']))}</p>",
             _summary(sections),
             f'<p class="warn">{escape(LIMITATIONS[0])}</p>']
    for key, section in sections.items():
        parts.append(f"<h2>{escape(_title(key))}</h2><p>Status: {section['status']}</p>")
        notes = section["errors"] + section["warnings"]
        if notes:
            parts.append('<div class="warn"><ul>' +
                         "".join(f"<li>{escape(n)}</li>" for n in notes) + "</ul></div>")
        # warnings are already listed above; coverage stays in the JSON file
        data = {k: v for k, v in section["data"].items()
                if k not in ("warnings", "coverage")}
        metrics = data.pop("metrics", None)
        if data:
            parts.append(_render(data))
        else:
            parts.append("<p>This section is unavailable.</p>")
        if metrics is not None:
            parts.append("<h3>Latest annual figures</h3>" + _metrics_table(metrics))
    return _html_page(f"{name} valuation report", "".join(parts))


def generate_report(registry: ModuleResult, results: dict,
                    out_dir: Path | str = "reports") -> ModuleResult:
    """Run Module K."""
    started = utc_now()
    run_id = registry.execution_metadata.get("run_id") or registry.data.get("run_id")

    def result(status: str, **kwargs) -> ModuleResult:
        return ModuleResult(
            module_id="K", status=status,
            execution_metadata={"run_id": run_id, "started_at": started,
                                "completed_at": utc_now()},
            **kwargs)

    if "company" not in registry.data:
        return result("skipped", errors=["Module A did not identify a company"])

    report = build_report(registry, results)
    meta = report["report_metadata"]
    stem = f"{meta['ticker']}_{meta['analysis_date']}_{run_id}".replace(".", "_")
    folder = Path(out_dir)
    artifacts = report["generated_artifacts"]
    errors = []
    summary = build_concise_report(report)
    # Write the detailed JSON last so it can record all successful artifacts.
    for kind, suffix, make in (
        ("html", ".html", lambda: render_html(report)),
        ("concise_html", "_concise.html", lambda: render_concise_html(summary)),
        ("concise_json", "_concise.json", lambda: json.dumps(summary, indent=2, ensure_ascii=False)),
        ("json", ".json", lambda: json.dumps(report, indent=2, ensure_ascii=False)),
    ):
        path = folder / f"{stem}{suffix}"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            artifacts[f"{kind}_path"] = str(path)
            path.write_text(make(), encoding="utf-8")
        except (OSError, TypeError, ValueError) as exc:
            artifacts[f"{kind}_path"] = None
            errors.append(f"{kind.upper()} report not written: {type(exc).__name__}: {exc}")

    missing = [k for k, s in report["sections"].items()
               if s["status"] in ("unavailable", "failed", "skipped")]
    warnings = [f"Sections unavailable: {', '.join(missing)}"] if missing else []
    written = [v for v in artifacts.values() if v]
    status = "failed" if not written else "partial" if errors or missing else "completed"
    return result(status, data=report, warnings=warnings, errors=errors,
                  input_coverage={"sections": len(report["sections"]) - len(missing),
                                  "of": len(report["sections"])})

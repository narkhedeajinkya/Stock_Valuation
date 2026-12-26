"""Analyse one stock:  python main.py RELIANCE NSE

Module L runs the other modules; this file only prints what they return. Peers
are listed in peers.json and valuation assumptions in assumptions.json.
"""
import sys
from pathlib import Path

from modules.module_b_acquisition.yfinance_client import get_company_info, make_ticker
from modules.module_l_orchestration.orchestrator import Services, run_analysis

REPORTS_DIR = Path(__file__).with_name("reports")
ASSUMPTIONS_FILE = Path(__file__).with_name("assumptions.json")

PEERS_FILE = Path(__file__).with_name("peers.json")

SUMMARY = ("revenue", "net_income", "eps", "ebitda", "total_assets", "total_liabilities",
           "book_value", "total_debt", "cash_and_equivalents", "net_debt",
           "operating_cash_flow", "capital_expenditure", "free_cash_flow")


def show(result) -> None:
    print(f"\nModule {result.module_id}: {result.status}")
    for message in result.errors:
        print(f"  ERROR: {message}")
    for message in result.warnings:
        print(f"  WARNING: {message}")


def amount(metric) -> str:
    """Rupee totals are shown in crore; per-share and share counts as they are."""
    if not metric or metric.get("value") is None:
        return "unavailable"
    value, unit = metric["value"], metric["unit"]
    if unit == "INR":
        return f"{value / 1e7:,.0f} Cr"
    return f"{value:,.2f} {unit}"


def show_processed(data) -> None:
    market = data["market_data"]
    print(f"\n  Price as of {market['price_as_of']}")
    for name in ("current_price", "market_cap", "enterprise_value"):
        print(f"  {name:<22}{amount(market[name]):>18}")
    print(f"\n  {'metric':<22}{'latest annual':>18}  {'period':<12}{'status':<10}{'TTM':>18}")
    for name in SUMMARY:
        entry = data["metrics"][name]
        period = max(entry["annual"], default=None)
        metric = entry["annual"].get(period)
        ttm = amount(entry["ttm"]) if entry["ttm"] else "-"
        print(f"  {name:<22}{amount(metric):>18}  {period or '-':<12}"
              f"{metric['status'] if metric else '-':<10}{ttm:>18}")
    quality = data["data_quality"]
    print(f"\n  Coverage: {quality['coverage_by_category']}")
    print(f"  Recovered by Module X: {len(quality['recovered_fields'])} values")
    print(f"  Missing: {', '.join(quality['missing_fields']) or 'none'}")


def percent(metric) -> str:
    return "unavailable" if metric["value"] is None else f"{metric['value']:.2f}%"


def show_fundamentals(data) -> None:
    sections = (
        ("revenue_analysis", ("growth_1y", "cagr_3y", "cagr_5y")),
        ("profit_analysis", ("growth_1y", "cagr_3y", "operating_income_growth_1y",
                             "ebitda_growth_1y", "operating_margin", "ebitda_margin",
                             "net_profit_margin")),
        ("earnings_analysis", ("eps_growth", "earnings_volatility")),
    )
    for section, names in sections:
        block = data[section]
        print(f"\n  {section} (trend: {block['trend']})")
        for name in names:
            print(f"    {name:<30}{percent(block[name]):>14}")
    for note in data["quality_indicators"]:
        print(f"  * {note}")


def show_health(data) -> None:
    for section in ("debt_analysis", "returns", "liquidity", "cash_flow", "working_capital"):
        print(f"\n  {section}")
        for name, item in data[section].items():
            if isinstance(item, str):
                text = item
            elif "of" in item:
                text = f"{item['positive']} of {item['of']} years"
            elif item["value"] is None:
                text = "unavailable"
            elif item["unit"] == "PERCENT":
                text = f"{item['value']:.2f}%"
            elif item["unit"] in ("RATIO", "DAYS"):
                text = f"{item['value']:.2f} {item['unit'].lower()}"
            else:
                text = amount(item)
            print(f"    {name:<32}{text:>18}")


def show_history(data) -> None:
    def text(value) -> str:
        return "-" if value is None else f"{value:,.2f}"

    columns = ("current", "median", "low", "high", "percentile", "premium_discount")
    print(f"\n  {'multiple':<14}{'now':>8}{'median':>8}{'low':>8}{'high':>8}"
          f"{'pctile':>8}{'vs med %':>10}{'months':>8}{'years':>6}  view")
    for key in ("historical_pe", "historical_pb", "historical_ev_ebitda",
                "historical_fcf_yield"):
        block = data.get(key)
        if block:
            cells = "".join(f"{text(block[c]):>{10 if c == 'premium_discount' else 8}}"
                            for c in columns)
            print(f"  {key.replace('historical_', ''):<14}{cells}"
                  f"{block['observations']:>8}{block['financial_years']:>6}  "
                  f"{block['assessment']}")
    print(f"  Overall: {data['assessment']}")


def show_peers(data) -> None:
    columns = ("pe", "pb", "ev_ebitda", "revenue_growth", "operating_margin", "roe",
               "debt_equity")
    labels = ("P/E", "P/B", "EV/EBITDA", "rev gr %", "op mgn %", "ROE %", "debt/eq")

    def row(name, values) -> None:
        cells = "".join(f"{'-' if v is None else format(v, ',.2f'):>11}" for v in values)
        print(f"  {name:<22}{cells}")

    print(f"\n  {'company':<22}" + "".join(f"{label:>11}" for label in labels))
    for company in data["companies"]:
        row(company["ticker"], [company[c] for c in columns])
    for title, key in (("median, all peers", "peer_statistics"),
                       ("median, same industry", "same_industry_statistics")):
        row(title, [data[key][f"median_{c}"] for c in columns])
    for title, key in (("vs all peers %", "target_vs_peers"),
                       ("vs same industry %", "target_vs_same_industry")):
        row(title, [data[key][f"{c}_premium_discount"] for c in columns[:3]])
    print(f"  Overall: {data['assessment']}")


def show_valuation(data) -> None:
    def text(value) -> str:
        return "-" if value is None else f"{value:,.0f}"

    print(f"\n  {'method':<12}{'bear':>9}{'base':>9}{'bull':>9}{'weight':>9}")
    for name, method in data["method_results"].items():
        if method["status"] == "screening_only":
            print(f"  {name:<12}ratio {method['ratio']} (screening only)")
        elif method["value_per_share"] is None:
            print(f"  {name:<12}{method['status']}: {method['reason']}")
        else:
            weight = data["method_weights"].get(name, 0)
            print(f"  {name:<12}" + "".join(f"{text(method[s]):>9}"
                  for s in ("bear", "base", "bull")) + f"{weight:>9.0%}")
    print(f"  {'blended':<12}" + "".join(f"{text(v):>9}" for v in data["scenarios"].values()))
    final = data["final_valuation"]
    print(f"\n  Current price {data['current_price']:,.2f} | base fair value "
          f"{final['fair_value_mid']:,.0f} | margin of safety {final['margin_of_safety']}%")
    if "dcf" in data["method_results"] and data["sensitivity"]:
        print("\n  DCF per share: discount rate (rows) vs long-term growth")
        for rate, row in data["sensitivity"]["wacc_vs_terminal_growth"].items():
            print(f"    {rate:<6}" + "".join(f"{g}: {v:>6,}   " for g, v in row.items()))
        print("  DCF per share by year-5 capex: " + ", ".join(
            f"{k}: {v:,}" for k, v in data["sensitivity"]["year5_capex"].items()))
        if data["sensitivity"].get("terminal_roic"):
            print("  DCF per share by terminal return on invested capital: " + ", ".join(
                f"{rate}: {value:,.2f}" for rate, value in data["sensitivity"]["terminal_roic"].items()))
        for key in ("strict_net_debt", "operating_profit_only"):
            if key in data["sensitivity"]:
                print(f"  DCF with {key}: {data['sensitivity'][key]:,}")
    print("  Assumptions used:")
    for name, source in data["assumption_sources"].items():
        if not name.startswith("weights"):
            print(f"    {name:<18}{str(data['assumptions'][name]):<45}{source}")
    for name, check in data["cross_checks"].items():
        print(f"  Cross-check {name}: {check['value_per_share']:,.0f} "
              f"(multiple {check['multiple']})")


def show_risk(data) -> None:
    scores = data["risk_scores"]
    print(f"\n  {'category':<12}{'score':>8}{'checked':>9}")
    for name, checked in data["coverage"].items():
        score = "unknown" if scores[name] is None else scores[name]
        print(f"  {name:<12}{score:>8}{checked:>9}")
        for risk in data[f"{name}_risks"]:
            print(f"      [{risk['severity']}] {risk['message']}")
    overall = "unknown" if scores["overall"] is None else f"{scores['overall']}/100"
    print(f"  Overall risk: {overall} ({data['risk_classification']})")
    if data["ownership_snapshot"]:
        print(f"  Ownership today (Yahoo): {data['ownership_snapshot']}")


def show_scores(data) -> None:
    print()
    for name, score in data["scores"].items():
        print(f"  {name:<20}{'unknown' if score is None else score:>8}")
    for group, parts in data["dimension_scores"].items():
        print(f"  {group}: {parts}")
    print(f"\n  RESULT: {data['final_classification']} "
          f"(confidence: {data['data_confidence']})")
    ranges = data.get("valuation_range", {})
    for label, low, high in (
        ("Blended scenario range per share", "scenario_low", "scenario_high"),
        ("Base estimates across weighted methods per share", "method_base_low", "method_base_high"),
    ):
        if ranges.get(low) is not None and ranges.get(high) is not None:
            print(f"  {label}: {ranges[low]:,.2f} to {ranges[high]:,.2f}")
    for line in data.get("confidence_drivers", []):
        print(f"  Confidence factor: {line}")
    for line in data["reasoning"]:
        print(f"  - {line}")
    print(f"  Strengths: {', '.join(data['strengths']) or 'none'}")
    print(f"  Weaknesses: {', '.join(data['weaknesses']) or 'none'}")


def show_company(result) -> None:
    company = result.data.get("company")
    if company:
        print(f"  {company['ticker']} | {company['company_name']} | {company['sector']}\n")


def show_acquired(result) -> None:
    statuses = result.data.get("retrieval_metadata", {}).get("field_status", {})
    if not statuses:
        return
    print(f"\n  {'category':<28}{'status':<8}{'rows':>6}  latest")
    for name, info in statuses.items():
        frame = result.data[name]
        latest = ""
        if name == "historical_prices" and frame is not None:
            latest = str(frame.index[-1].date())
        elif name.startswith(("income", "balance", "cash")) and frame is not None:
            latest = str(max(frame.columns).date())  # statement columns are period ends
        rows = info.get("rows")
        print(f"  {name:<28}{info['status']:<8}{'' if rows is None else rows:>6}  {latest}")


def show_saved(result) -> None:
    for path in result.data.get("generated_artifacts", {}).values():
        if path:
            print(f"  Saved: {path}")


# module -> (printer, data key that must be present)
PRINTERS = {
    "A": (show_company, "company"), "B": (show_acquired, "retrieval_metadata"),
    "C": (show_processed, "metrics"), "D": (show_fundamentals, "revenue_analysis"),
    "E": (show_health, "debt_analysis"), "F": (show_history, "assessment"),
    "G": (show_peers, "companies"), "H": (show_valuation, "final_valuation"),
    "I": (show_risk, "risk_scores"), "J": (show_scores, "scores"),
    "K": (show_saved, "generated_artifacts"),
}


def show_module(result) -> None:
    show(result)
    printer, needed = PRINTERS[result.module_id]
    if needed in result.data:
        try:
            printer(result if result.module_id in "ABK" else result.data)
        except Exception as exc:   # a display problem must not end the run
            print(f"  (could not display Module {result.module_id}: "
                  f"{type(exc).__name__}: {exc})")


def show_run(run) -> None:
    data = run.data
    print(f"\nModule L: {run.status}")
    for module, status in data["module_status"].items():
        print(f"  {module}  {status:<10}{data['duration_seconds'][module]:>8.2f} s")
    print(f"  Run {data['run_id']}: {len(data['warnings'])} warnings, "
          f"{len(data['errors'])} errors")


def main() -> int:
    if len(sys.argv) != 3:
        print("Usage: python main.py SYMBOL NSE|BSE|NYSE|NASDAQ")
        return 2

    services = Services(get_company_info, make_ticker, PEERS_FILE, ASSUMPTIONS_FILE,
                        REPORTS_DIR)
    run = run_analysis(sys.argv[1], sys.argv[2], services, on_result=show_module,
                       progress=lambda name: print(f"  fetching {name}..."))
    show_run(run)
    # a skipped peer comparison (no peers listed) is not an error
    bad = any(status == "failed" or (status == "skipped" and module != "G")
              for module, status in run.data["module_status"].items())
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

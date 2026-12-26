"""Module H: Intrinsic Valuation. A screening estimate, not a forecast or advice.

Assumptions come from assumptions.json and, for capital spending, the company's
own accounts; see assumptions.py.
Balance-sheet items are those at the latest annual year end.
  DCF        equity = enterprise value - net debt - minority interest
  EV/EBITDA  equity = multiple * EBITDA - net debt, matching how Module F
             builds the historical multiple (which ignores minority interest)
"""
from __future__ import annotations

from datetime import date
from math import isclose
from typing import Optional

from shared.schemas import ModuleResult, utc_now

from .assumptions import resolve
from .dcf import run_dcf

SCENARIOS = ("bear", "base", "bull")
MULTIPLE_POINT = {"bear": "p25", "base": "median", "bull": "p75"}
DISAGREEMENT = 1.5


def _method(values: Optional[dict], reason: str = "", status: str = "unavailable",
            **extra) -> dict:
    if values is None or any(v is None or v <= 0 for v in values.values()):
        if values is not None:
            reason = "Implied value is zero or negative"
        return {"value_per_share": None, "status": status, "reason": reason, **extra}
    rounded = {k: round(v, 2) for k, v in values.items()}
    return {"value_per_share": rounded["base"], **rounded, "status": "estimated", **extra}


def _filing_review(settings: dict, ticker: str, period: str, currency: str,
                   operating: Optional[float], depreciation: Optional[float]) -> dict:
    """Check matching provider annual figures at the filing's USD-million precision."""
    stock = settings.get("stocks", {}).get(ticker, {})
    filing = stock.get("filing_reviews", {}).get(period)
    if filing is None:
        legacy = settings.get("filing_reviews", {}).get(ticker, {})
        filing = legacy if legacy.get("provider_period") == period else {}
    if filing.get("currency") != currency:
        return {}
    expected_operating = filing["operating_income_usd_millions"]
    expected_da = filing["depreciation_amortization_usd_millions"]
    matched = all(
        actual is not None and isclose(actual, expected * 1e6, rel_tol=0, abs_tol=0.5e6)
        for actual, expected in ((operating, expected_operating), (depreciation, expected_da))
    )
    return {**filing, "provider_period": period, "operating_ebitda_usd_millions": expected_operating + expected_da,
            "ebitda_formula": "Operating income plus cash-flow depreciation and amortization",
            "ebitda_check": "matched_filing_components" if matched else "components_missing_or_different"}


def value_company(processed: ModuleResult, fundamentals: ModuleResult,
                  health: ModuleResult, history: ModuleResult,
                  comparison: Optional[ModuleResult], assumptions: dict) -> ModuleResult:
    """Run Module H."""
    started = utc_now()
    run_id = processed.execution_metadata.get("run_id")

    def result(status: str, **kwargs) -> ModuleResult:
        return ModuleResult(
            module_id="H", status=status,
            execution_metadata={"run_id": run_id, "started_at": started,
                                "completed_at": utc_now()},
            **kwargs)

    if processed.status in ("failed", "skipped") or "metrics" not in processed.data:
        return result("skipped", errors=["Module C did not provide any data"])

    data = processed.data
    metrics, market = data["metrics"], data["market_data"]
    ticker = data["company"]["ticker"]
    financial = data["company"].get("sector") == "Financial Services"
    price = (market.get("current_price") or {}).get("value")
    if price is None:
        return result("failed", errors=["No current price"])
    if data["financial_statements"]["currency"] != market["market_cap"]["unit"]:
        return result("failed", errors=["Statements and share price use different currencies"])

    period = max(metrics.get("net_income", {}).get("annual", {}), default=None)
    if period is None:
        return result("failed", errors=["No annual net income"])

    def get(name: str) -> Optional[float]:
        return metrics.get(name, {}).get("annual", {}).get(period, {}).get("value")

    shares = (market.get("shares_outstanding") or {}).get("value") or get("diluted_shares")
    if not shares:
        return result("failed", errors=["No share count"])

    warnings = ["Estimates depend on the assumptions shown; this is not advice"]
    stock = assumptions.get("stocks", {}).get(ticker, {})
    gains = stock.get("one_off_gains", assumptions.get("one_off_gains", {}).get(ticker, {}))
    one_off = gains.get(period, 0)
    if one_off:
        warnings.append(f"One-off gain of {one_off / 1e7:,.0f} Cr removed from earnings "
                        "and EBITDA (no tax adjustment, so this is the most it can remove)")

    income, revenue = get("net_income"), get("revenue")
    eps = None if income is None else (income - one_off) / shares
    ebit, depreciation = get("ebit"), get("depreciation_amortization")
    ebitda = None if None in (ebit, depreciation) else ebit + abs(depreciation) - one_off
    da_ratio = abs(depreciation) / revenue if depreciation is not None and revenue else None
    used_values, sources, notes = resolve(assumptions, ticker, metrics, da_ratio)
    warnings.extend(notes)
    references = stock.get("references",
                           assumptions.get("assumption_references", {}).get(ticker, {}))
    operating = get("operating_income")
    filing = _filing_review(assumptions, ticker, period, data["financial_statements"]["currency"],
                            operating, depreciation)
    filing_verified = filing.get("ebitda_check") == "matched_filing_components"
    if filing and not filing_verified:
        warnings.append("Provider operating income or depreciation and amortization could not "
                        "be reconciled to the filing")
    dcf_ebitda = filing["operating_ebitda_usd_millions"] * 1e6 if filing_verified else ebitda

    hist = history.data if history and history.data else {}
    cash_name = hist.get("cash_definition", "cash_and_investments")
    debt, cash = get("total_debt"), get(cash_name)
    net_debt = None if None in (debt, cash) else debt - cash
    strict = None if None in (debt, get("cash_and_equivalents")) else \
        debt - get("cash_and_equivalents")

    def multiples(key: str) -> Optional[dict]:
        block = hist.get(key)
        if not block or block.get("assessment") == "insufficient_data":
            return None
        return {s: block[MULTIPLE_POINT[s]] for s in SCENARIOS}

    methods: dict[str, dict] = {}

    pe = multiples("historical_pe")
    if eps is None or eps <= 0:
        methods["pe"] = _method(None, "No positive maintainable earnings", "not_applicable")
    elif pe is None:
        methods["pe"] = _method(None, "No usable P/E history")
    else:
        methods["pe"] = _method({s: eps * pe[s] for s in SCENARIOS},
                                multiples=pe, maintainable_eps=round(eps, 2))

    book = get("book_value")
    pb = multiples("historical_pb")
    methods["pb"] = (_method({s: book / shares * pb[s] for s in SCENARIOS}, multiples=pb)
                     if pb and book and book > 0
                     else _method(None, "No usable book value or P/B history"))

    ev = multiples("historical_ev_ebitda")
    if financial:
        methods["ev_ebitda"] = _method(None, "Not used for financial companies",
                                       "not_applicable")
    elif ev is None or ebitda is None or ebitda <= 0 or net_debt is None:
        methods["ev_ebitda"] = _method(None, "Missing EBITDA, net debt or history")
    else:
        methods["ev_ebitda"] = _method(
            {s: (ev[s] * ebitda - net_debt) / shares for s in SCENARIOS}, multiples=ev)

    sensitivity: dict = {}
    terminal_roic = used_values.get("terminal_roic")
    equity, book_value = get("total_equity"), get("book_value")
    if financial:
        methods["dcf"] = _method(None, "Not used for financial companies", "not_applicable")
    elif dcf_ebitda is None or not revenue or net_debt is None:
        methods["dcf"] = _method(None, "Missing revenue, EBITDA or net debt")
    elif used_values["capex_start"] is None:
        methods["dcf"] = _method(None, "No capital spending history")
    elif min(used_values["wacc"].values()) <= max(used_values["terminal_growth"].values()):
        methods["dcf"] = _method(None, "Discount rate must be higher than long-term growth")
    elif terminal_roic is not None and not (
        0 <= min(used_values["terminal_growth"].values())
        and max(used_values["terminal_growth"].values()) < terminal_roic
    ):
        methods["dcf"] = _method(None, "Terminal ROIC must exceed nonnegative terminal growth")
    else:
        if None in (equity, book_value):
            minority = 0.0
            warnings.append("Minority interest unknown; DCF may be too high")
        else:
            minority = max(equity - book_value, 0.0)
        days = (health.data or {}).get("working_capital", {})
        parts = [days.get(f"{n}_days_of_sales", {}).get("value")
                 for n in ("receivables", "inventory", "payables")]
        if None in parts:
            wc_ratio = 0.0
            warnings.append("Working capital missing; its effect is ignored in the DCF")
        else:
            wc_ratio = (parts[0] + parts[1] - parts[2]) / 365
        as_of = date.fromisoformat(market["price_as_of"])
        fiscal_end = filing["filing_period"] if filing_verified else period
        elapsed = min(max((as_of - date.fromisoformat(fiscal_end)).days / 365, 0.0), 1.0)
        margin = dcf_ebitda / revenue

        def dcf_value(scenario: str = "base", debt_used: float = net_debt, **change):
            inputs = dict(
                revenue=revenue, margin=margin, da_ratio=da_ratio,
                wc_ratio=wc_ratio, elapsed=elapsed,
                growth=used_values["growth"][scenario],
                wacc=used_values["wacc"][scenario],
                terminal_growth=used_values["terminal_growth"][scenario],
                tax_rate=used_values["tax_rate"],
                capex_start=used_values["capex_start"],
                capex_end=used_values["capex_end"], terminal_roic=terminal_roic)
            inputs.update(change)
            run = run_dcf(**inputs)
            return (run["enterprise_value"] - debt_used - minority) / shares, run

        base_run = dcf_value()[1]
        methods["dcf"] = _method(
            {s: dcf_value(s)[0] for s in SCENARIOS},
            terminal_share=base_run["terminal_share"], ebitda_margin=round(margin, 4))
        sensitivity["wacc_vs_terminal_growth"] = {
            f"{w:.0%}": {f"{g:.0%}": round(dcf_value(wacc=w, terminal_growth=g)[0])
                         for g in used_values["terminal_growth"].values()}
            for w in used_values["wacc"].values()}
        around = [round(used_values["capex_end"] + step / 100, 4) for step in range(-2, 3)]
        sensitivity["year5_capex"] = {
            f"{round(c * 100, 1):g}%": round(dcf_value(capex_end=c)[0])
            for c in around if c >= 0}
        if terminal_roic is not None:
            methods["dcf"]["terminal_reinvestment_rate"] = base_run["terminal_reinvestment_rate"]
            base_growth = used_values["terminal_growth"]["base"]
            sensitivity["terminal_roic"] = {
                f"{rate:.1%}": round(dcf_value(terminal_roic=rate)[0], 2)
                for rate in (terminal_roic * 0.75, terminal_roic, terminal_roic * 1.25)
                if rate > base_growth
            }
        if strict is not None:
            sensitivity["strict_net_debt"] = round(dcf_value(debt_used=strict)[0])
        if filing_verified:
            warnings.append("DCF uses operating EBITDA reconciled to the annual filing")
        elif operating is not None:
            sensitivity["operating_profit_only"] = round(
                dcf_value(margin=(operating + abs(depreciation)) / revenue)[0])
            warnings.append("The EBITDA margin includes other income; the DCF "
                            "without it is shown under sensitivity")
        if base_run["terminal_share"] and base_run["terminal_share"] > 0.75:
            warnings.append(f"{base_run['terminal_share']:.0%} of the DCF value comes "
                            "from the period after year 5")

    growth = (fundamentals.data or {}).get("profit_analysis", {}).get(
        "cagr_3y", {}).get("value")
    if eps and eps > 0 and growth and growth > 0:
        methods["peg"] = {"value_per_share": None, "status": "screening_only",
                          "ratio": round(price / eps / growth, 2),
                          "reason": "P/E divided by 3-year profit growth"}
    else:
        methods["peg"] = _method(None, "Needs positive earnings and growth",
                                 "not_applicable")

    weights = used_values["weights_financial" if financial else "weights"]
    used = {n: w for n, w in weights.items() if methods[n]["value_per_share"]}
    total = sum(used.values())
    used = {n: round(w / total, 3) for n, w in used.items()} if total else {}
    if not used:
        return result("failed", errors=["No valuation method could run"],
                      data={"method_results": methods}, warnings=warnings)
    for name in set(weights) - set(used):
        warnings.append(f"{name} unavailable: {methods[name]['reason']}")

    blended = {s: round(sum(methods[n][s] * w for n, w in used.items()), 2)
               for s in SCENARIOS}
    bases = [methods[n]["base"] for n in used]
    if max(bases) > DISAGREEMENT * min(bases):
        warnings.append(f"Methods disagree widely ({min(bases):,.0f} to {max(bases):,.0f} "
                        "per share); treat the blended value with caution")

    cross_checks = {}
    peers = comparison.data if comparison and comparison.data else {}
    middle = peers.get("same_industry_statistics", {}).get("median_pe")
    if middle and eps and eps > 0:
        cross_checks["same_industry_peer_pe"] = {"multiple": middle,
                                                 "value_per_share": round(eps * middle, 2)}

    low, high = min(blended.values()), max(blended.values())
    out = {
        "current_price": price,
        "method_results": methods,
        "scenarios": {f"{s}_value": blended[s] for s in SCENARIOS},
        "final_valuation": {
            "fair_value_low": low, "fair_value_mid": blended["base"],
            "fair_value_high": high,
            "margin_of_safety": round((blended["base"] - price) / blended["base"] * 100, 1),
        },
        "assumptions": used_values, "assumption_sources": sources,
        "one_off_gain_removed": one_off, "method_weights": used,
        "sensitivity": sensitivity, "cross_checks": cross_checks,
        "financial_period": period, "warnings": warnings,
        "coverage": {"available": len(used), "planned": len(weights)},
    }
    if references:
        out["assumption_references"] = references
    if filing:
        out["filing_review"] = filing
    return result("completed" if len(used) == len(weights) else "partial", data=out,
                  warnings=warnings, input_coverage=out["coverage"])

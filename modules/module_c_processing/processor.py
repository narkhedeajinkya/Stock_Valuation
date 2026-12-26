"""Module C: Data Processing & Validation.

Values are in full currency units (rupees, not crore). Periods are never mixed:
annual, quarterly and TTM are kept apart, and a formula only uses inputs from
one period. Recovery goes through the 'recover' argument (Module X).
"""
from __future__ import annotations

from datetime import date
from typing import Callable, Optional

from helpers.data_recovery.formula_registry import FORMULAS
from helpers.data_recovery.recovery_engine import make_metric, recover as recover_x
from shared.metric_definitions import (NOT_FOR_FINANCIALS, REQUIRED, STATEMENTS,
                                       TTM_METRICS)
from shared.schemas import ModuleResult, utc_now

from .currency import already_in_price_currency, convert_statements, daily_rates
from .normalizer import normalize_prices, normalize_statement, price_ranges
from .validator import (check_balance_sheet, check_free_cash_flow, check_gaps,
                        check_price_age, drop_bad_operating_income)

# metrics Module X is asked for, by statement
DERIVABLE = {
    "income_statement": ("ebit", "ebitda", "eps"),
    "balance_sheet": ("total_debt", "total_liabilities", "net_debt"),
    "cash_flow": ("free_cash_flow",),
}


def _fill_gaps(periods: dict, statement: str, unit: str, sector: Optional[str],
               recover: Callable, recovered: list, label: str) -> None:
    for period, records in periods.items():
        for name in DERIVABLE[statement]:
            if name in records:
                continue
            metric_unit = f"{unit}_PER_SHARE" if name == "eps" else unit
            metric = recover(name, records, period, metric_unit, sector)
            if metric["value"] is not None:
                records[name] = metric
                recovered.append(f"{name} ({label} {period})")


def _relabel(statements: dict, old: str, new: str) -> None:
    """Change the currency unit of every record without changing any value."""
    for basis in statements.values():
        for periods in basis.values():
            for records in periods.values():
                for record in records.values():
                    if record["unit"] == old:
                        record["unit"] = new
                    elif record["unit"] == f"{old}_PER_SHARE":
                        record["unit"] = f"{new}_PER_SHARE"


def _ttm(quarters: dict, name: str) -> Optional[dict]:
    """Sum of the last four consecutive quarters, or None."""
    periods = list(quarters)[-4:]
    if len(periods) < 4:
        return None
    dates = [date.fromisoformat(p) for p in periods]
    if any(not 80 <= (b - a).days <= 100 for a, b in zip(dates, dates[1:])):
        return None
    items = [quarters[p].get(name) for p in periods]
    if any(item is None for item in items):
        return None
    converted = any(i["status"] == "approximate" for i in items)
    return make_metric(sum(i["value"] for i in items), items[-1]["unit"], periods[-1],
                       "approximate" if converted else "derived", "derived_from_available_data", "medium",
                       formula="sum of last 4 quarters")


def _latest(statements: dict, name: str) -> dict:
    """Most recent balance-sheet record from quarterly or annual data."""
    found = [(p, records[name]) for basis in statements.values()
             for p, records in basis.items() if name in records]
    return max(found, key=lambda item: item[0])[1] if found else {}


def _market_data(info: dict, raw_shares, prices, balance: dict, config: dict,
                 currency: str, price_currency: str, sector, recover) -> dict:
    valuation_date = config["valuation_date"]
    empty = {"current_price": None, "shares_outstanding": None, "market_cap": None,
             "enterprise_value": None, "price_as_of": None, "historical_prices": prices}
    if prices is None:
        return empty
    as_of = str(prices.index[-1].date())
    price = make_metric(float(prices["Close"].iloc[-1]), f"{price_currency}_PER_SHARE",
                        as_of, "reported", "yfinance", "high")

    shares = None
    if not valuation_date and info.get("sharesOutstanding"):
        shares = info["sharesOutstanding"]
    elif raw_shares is not None and len(raw_shares.dropna()):
        shares = raw_shares.dropna().sort_index().iloc[-1]
    shares_metric = {} if shares is None else make_metric(
        float(shares), "SHARES", as_of, "reported", "yfinance", "medium")

    inputs = {"current_price": price, "shares_outstanding": shares_metric}
    if not valuation_date and info.get("marketCap"):
        market_cap = make_metric(float(info["marketCap"]), price_currency, as_of,
                                 "reported", "yfinance", "high")
    else:
        market_cap = recover("market_cap", inputs, as_of, price_currency, sector)

    if currency != price_currency:
        value = make_metric(None, price_currency, as_of, "unavailable", None, "none",
                            notes=["Statements and share price use different currencies"])
    else:
        inputs = {"market_cap": market_cap,
                  "total_debt": _latest(balance, "total_debt"),
                  "cash_and_equivalents": _latest(balance, "cash_and_equivalents")}
        value = recover("enterprise_value", inputs, as_of, currency, sector)
        if value["value"] is not None:
            value["notes"] = [f"Debt as of {inputs['total_debt']['period']}, "
                              f"cash as of {inputs['cash_and_equivalents']['period']}"]
    return {"current_price": price, "shares_outstanding": shares_metric or None,
            "market_cap": market_cap, "enterprise_value": value,
            "price_as_of": as_of, "historical_prices": prices}


def process_data(registry: ModuleResult, acquired: ModuleResult,
                 recover: Callable = recover_x) -> ModuleResult:
    """Run Module C on the results of Modules A and B."""
    started = utc_now()
    run_id = registry.execution_metadata.get("run_id")

    def result(status: str, **kwargs) -> ModuleResult:
        return ModuleResult(
            module_id="C", status=status,
            execution_metadata={"run_id": run_id, "started_at": started,
                                "completed_at": utc_now()},
            **kwargs)

    if acquired.status in ("failed", "skipped"):
        return result("skipped", errors=["Module B did not provide any data"])

    company, config = registry.data["company"], registry.data["analysis_config"]
    raw, sector = acquired.data, company.get("sector")
    info = raw.get("company_info") or {}
    price_currency = info.get("currency") or config["currency"]
    currency = info.get("financialCurrency") or price_currency
    warnings: list[str] = []
    recovered: list[str] = []

    if not info.get("financialCurrency"):
        warnings.append(f"Statement currency not stated; assumed {currency}")
    if sector == "Financial Services":
        warnings.append("Financial company: EBITDA, free cash flow and net debt "
                        "are not derived")

    statements: dict[str, dict] = {"annual": {}, "quarterly": {}}
    cutoff = config["valuation_date"]
    for basis, gap_days in (("annual", 400), ("quarterly", 100)):
        for statement, aliases in STATEMENTS.items():
            periods = normalize_statement(raw.get(f"{statement}_{basis}"), aliases, currency)
            if cutoff:  # drop periods that end after the valuation date
                periods = {p: r for p, r in periods.items() if p <= cutoff}
            label = f"{basis} {statement}"
            _fill_gaps(periods, statement, currency, sector, recover, recovered, basis)
            warnings += check_gaps(periods, label, gap_days)
            if statement == "income_statement":
                warnings += drop_bad_operating_income(periods, label)
            statements[basis][statement] = periods
        warnings += check_balance_sheet(statements[basis]["balance_sheet"], basis)
        warnings += check_free_cash_flow(statements[basis]["cash_flow"], basis)

    converted_from, rates_used, mislabelled = None, {}, None
    prices = normalize_prices(raw.get("historical_prices"))
    if currency != price_currency:
        rates = daily_rates(raw.get("fx_rates"))
        income = statements["annual"]["income_statement"]
        dated = [p for p in income if "eps" in income[p]]
        same = already_in_price_currency(
            income[max(dated)]["eps"]["value"] if dated else None,
            None if prices is None else float(prices["Close"].iloc[-1]),
            info.get("trailingEps"), rates[max(rates)] if rates else None)
        if same:
            mislabelled, currency = currency, price_currency
            _relabel(statements, mislabelled, currency)
            warnings.append(f"The provider labels the statements {mislabelled}, but the "
                            f"figures match {currency}; they were not converted")
        elif same is None:
            warnings.append(f"Could not confirm that the statements really are in {currency}")
    if currency != price_currency:
        if rates:
            dropped, rates_used = convert_statements(statements, rates, currency,
                                                     price_currency)
            converted_from, currency = currency, price_currency
            latest_year = max((k for k in rates_used if k.startswith("annual")), default=None)
            shown = ", ".join(f"{k} {v:.2f}" for k, v in rates_used.get(latest_year, {}).items())
            warnings.append(f"Statements converted from {converted_from} to {currency}; "
                            f"figures are approximate and growth rates include exchange-rate "
                            f"movement ({latest_year}: {shown})")
            if dropped:
                warnings.append(f"{dropped} figures left out: no exchange rate for their period")
        else:
            warnings.append(f"Statements are in {currency} but the share price is in "
                            f"{price_currency}, and no exchange rates are available; "
                            "price-based measures are unavailable")

    warnings += check_price_age(prices, cutoff)
    if cutoff:
        warnings.append("Statements are filtered by period end, not publication date")

    metrics: dict[str, dict] = {}
    for statement, aliases in STATEMENTS.items():
        names = list(aliases) + [n for n in DERIVABLE[statement] if n not in aliases]
        for name in names:
            entry = {basis: {p: r[name] for p, r in statements[basis][statement].items()
                             if name in r}
                     for basis in ("annual", "quarterly")}
            entry["ttm"] = (_ttm(statements["quarterly"][statement], name)
                            if name in TTM_METRICS else None)
            metrics[name] = entry

    # A required metric is resolved only if the latest annual period has it
    coverage, missing, unresolved = {}, [], []
    for statement, names in REQUIRED.items():
        periods = statements["annual"][statement]
        latest = max(periods) if periods else None
        applicable = [n for n in names
                      if not (sector == "Financial Services" and n in NOT_FOR_FINANCIALS)]
        found = 0
        for name in applicable:
            if latest and name in periods[latest]:
                found += 1
                continue
            missing.append(f"{name} (annual {latest or 'none'})")
            formula = FORMULAS.get(name)
            unresolved.append({"metric": name, "period": latest,
                               "needs": list(formula.inputs) if formula else [name]})
        coverage[statement] = round(found / len(applicable), 2)

    balance = {b: statements[b]["balance_sheet"] for b in statements}
    market = _market_data(info, raw.get("shares_history"), prices, balance, config,
                          currency, price_currency, sector, recover)

    if prices is None and not any(statements["annual"].values()):
        return result("failed", errors=["No usable prices or statements"],
                      warnings=warnings)

    market["price_ranges"] = price_ranges(raw.get("full_price_history"), prices)
    data = {
        "company": company,
        "market_data": market,
        "financial_statements": {**statements, "basis": config["financial_basis"],
                                 "basis_verified": False, "currency": currency,
                                 "converted_from": converted_from,
                                 "mislabelled_currency": mislabelled,
                                 "exchange_rates": rates_used},
        "metrics": metrics,
        "data_quality": {"coverage_by_category": coverage, "missing_fields": missing,
                         "recovered_fields": recovered, "warnings": warnings,
                         "unresolved_dependencies": unresolved},
    }
    status = "partial" if missing or prices is None else "completed"
    return result(status, data=data, warnings=warnings, input_coverage=coverage)

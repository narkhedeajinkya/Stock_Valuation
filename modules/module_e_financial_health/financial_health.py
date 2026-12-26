"""Module E: Financial Health (leverage, returns, liquidity, cash, working capital).

Conventions, all measured at the latest annual balance-sheet date:
  debt/equity        total debt / shareholders' equity
  interest coverage  EBIT / interest expense
  ROE, ROA           net income (owners' share) / average equity or assets
  ROCE (pre-tax)     EBIT / average (total assets - current liabilities)
  net debt           strict: debt - cash; adjusted: debt - cash and short-term investments
"""
from __future__ import annotations

from datetime import date
from math import isfinite
from typing import Optional

from helpers.data_recovery.recovery_engine import make_metric
from shared.schemas import ModuleResult, utc_now

DEBT_BAND = 0.05      # smaller changes in debt count as stable
THIN_EQUITY = 0.05    # equity below this share of assets distorts ratios
NOT_APPLICABLE = "Not applicable to financial companies"
NAMES = ("total_debt", "net_debt", "cash_and_equivalents", "cash_and_investments",
         "book_value", "total_assets", "current_assets", "current_liabilities",
         "inventory", "receivables", "payables", "revenue", "net_income", "ebit",
         "interest_expense", "operating_cash_flow", "free_cash_flow")


NO_INVENTORY_SECTORS = ("Technology", "Communication Services")


def _unavailable(period: Optional[str], reason: str, unit: str = "RATIO") -> dict:
    return make_metric(None, unit, period, "unavailable", None, "none", notes=[reason])


def _derived(value: float, unit: str, period: str, formula: str) -> dict:
    return make_metric(round(value, 2), unit, period, "derived",
                       "derived_from_available_data", "medium", formula=formula)


def _previous(series: dict, end: str) -> Optional[str]:
    """The period about one year before 'end'."""
    target = date.fromisoformat(end)
    for period in series:
        if 320 <= (target - date.fromisoformat(period)).days <= 410:
            return period
    return None


class _Data:
    def __init__(self, metrics: dict, end: str):
        self.end = end
        self.series = {n: metrics.get(n, {}).get("annual", {}) for n in NAMES}

    def get(self, name: str, period: Optional[str] = None) -> Optional[float]:
        return self.series[name].get(period or self.end, {}).get("value")

    def average(self, name: str) -> Optional[float]:
        start = _previous(self.series[name], self.end)
        if start is None or self.get(name) is None:
            return None
        return (self.get(name) + self.get(name, start)) / 2

    def reported(self, name: str) -> dict:
        record = self.series[name].get(self.end)
        return record or _unavailable(self.end, f"{name} is missing", self.currency)

    def ratio(self, top, bottom, formula: str, unit: str = "RATIO",
              scale: float = 1.0) -> dict:
        if top is None or bottom is None:
            return _unavailable(self.end, f"Missing inputs for {formula}", unit)
        if bottom <= 0:
            return _unavailable(self.end, f"Not meaningful: denominator of {formula} "
                                          "is zero or negative", unit)
        return _derived(top / bottom * scale, unit, self.end, formula)


def debt_trend(series: dict) -> str:
    """Latest total debt against up to 3 years earlier."""
    periods = sorted(series)[-4:]
    if len(periods) < 2 or series[periods[0]]["value"] <= 0:
        return "unknown"
    change = series[periods[-1]]["value"] / series[periods[0]]["value"] - 1
    if change > DEBT_BAND:
        return "rising"
    return "falling" if change < -DEBT_BAND else "stable"


def _positive_years(series: dict) -> dict:
    values = [series[p]["value"] for p in sorted(series)]
    return {"positive": sum(v > 0 for v in values), "of": len(values)}


BANK_FILING_MAX_AGE_DAYS = 180


def _bank_health(filings: dict, as_of: str) -> dict:
    eligible = [period for period, filing in filings.items() if filing["filed_on"] <= as_of]
    if not eligible:
        return {}
    period = max(eligible)
    if (date.fromisoformat(as_of) - date.fromisoformat(period)).days > BANK_FILING_MAX_AGE_DAYS:
        return {}
    filing = filings[period]

    def number(key: str) -> Optional[float]:
        value = filing.get(key)
        return value if type(value) in (int, float) and isfinite(value) else None

    def buffer(actual: str, required: str) -> Optional[float]:
        value, threshold = number(actual), number(required)
        return round(value - threshold, 2) if None not in (value, threshold) else None

    return {
        "period": period, "filed_on": filing["filed_on"], "source": filing["source"],
        "basis": filing["basis"],
        **{key: filing[key] for key in ("form", "retrieved_from", "liquidity_source") if key in filing},
        "cet1_percent": number("cet1_percent"),
        "cet1_requirement_percent": number("cet1_requirement_percent"),
        "cet1_buffer_pp": buffer("cet1_percent", "cet1_requirement_percent"),
        "lcr_percent": number("lcr_percent"),
        "lcr_requirement_percent": number("lcr_requirement_percent"),
        "lcr_buffer_pp": buffer("lcr_percent", "lcr_requirement_percent"),
        "net_charge_off_percent": number("net_charge_off_percent"),
        "rotce_percent": number("rotce_percent"),
    }


def analyze_financial_health(processed: ModuleResult, bank_filings: Optional[dict] = None,
                             *, bank_as_of: Optional[str] = None) -> ModuleResult:
    """Run Module E on the result of Module C."""
    started = utc_now()
    run_id = processed.execution_metadata.get("run_id")

    def result(status: str, **kwargs) -> ModuleResult:
        return ModuleResult(
            module_id="E", status=status,
            execution_metadata={"run_id": run_id, "started_at": started,
                                "completed_at": utc_now()},
            **kwargs)

    if processed.status in ("failed", "skipped") or "metrics" not in processed.data:
        return result("skipped", errors=["Module C did not provide any data"])

    metrics = processed.data["metrics"]
    balance_dates = metrics.get("total_assets", {}).get("annual", {})
    if not balance_dates:
        return result("failed", errors=["No annual balance sheet"])
    end = max(balance_dates)
    d = _Data(metrics, end)
    currency = processed.data.get("financial_statements", {}).get("currency") or "INR"
    d.currency = currency
    financial = processed.data["company"].get("sector") == "Financial Services"
    warnings: list[str] = []

    def industrial(metric: dict) -> dict:
        return _unavailable(end, NOT_APPLICABLE, metric["unit"]) if financial else metric

    debt, equity, assets = d.get("total_debt"), d.get("book_value"), d.get("total_assets")
    if equity is not None and assets and equity < THIN_EQUITY * assets:
        warnings.append("Equity is negative or very small; leverage and ROE can mislead")

    investments = d.get("cash_and_investments")
    if debt is None or investments is None:
        adjusted = _unavailable(end, "Short-term investments not reported", currency)
    else:
        adjusted = _derived(debt - investments, currency, end,
                            "total_debt - cash_and_short_term_investments")

    interest = d.get("interest_expense")
    debt_analysis = {
        "total_debt": d.reported("total_debt"),
        "net_debt": industrial(d.reported("net_debt")),
        "net_debt_adjusted": industrial(adjusted),
        "debt_equity": industrial(d.ratio(debt, equity, "total_debt / equity")),
        "interest_coverage": industrial(d.ratio(
            d.get("ebit"), None if interest is None else abs(interest),
            "ebit / interest_expense")),
        "debt_trend": debt_trend(d.series["total_debt"]),
    }

    liabilities_now = d.get("current_liabilities")
    start = _previous(balance_dates, end)
    capital = None
    if start is not None:
        points = [(d.get("total_assets", p), d.get("current_liabilities", p))
                  for p in (start, end)]
        if all(a is not None and c is not None for a, c in points):
            capital = sum(a - c for a, c in points) / 2
    returns = {
        "roe": d.ratio(d.get("net_income"), d.average("book_value"),
                       "net_income / average equity", "PERCENT", 100),
        "roa": d.ratio(d.get("net_income"), d.average("total_assets"),
                       "net_income / average assets", "PERCENT", 100),
        "roce": industrial(d.ratio(d.get("ebit"), capital,
                                   "ebit / average capital employed", "PERCENT", 100)),
    }

    current_assets, inventory = d.get("current_assets"), d.get("inventory")
    # service companies may have no inventory line at all
    no_stock = (processed.data["company"].get("sector") in NO_INVENTORY_SECTORS
                and current_assets is not None
                and not any(metrics.get("inventory", {}).get(b) for b in ("annual", "quarterly")))
    if no_stock:
        inventory = 0.0
    quick = None if None in (current_assets, inventory) else current_assets - inventory
    liquidity = {
        "current_ratio": industrial(d.ratio(current_assets, liabilities_now,
                                            "current_assets / current_liabilities")),
        "quick_ratio": industrial(d.ratio(
            quick, liabilities_now, "(current_assets - inventory) / current_liabilities")),
    }

    income = d.get("net_income")
    cash_flow = {
        "operating_cash_flow": d.reported("operating_cash_flow"),
        "free_cash_flow": industrial(d.reported("free_cash_flow")),
        "cash_conversion": industrial(d.ratio(
            d.get("operating_cash_flow"), income, "operating_cash_flow / net_income")),
        "positive_operating_cash_years": _positive_years(d.series["operating_cash_flow"]),
        "positive_free_cash_years": _positive_years(d.series["free_cash_flow"]),
    }

    working_capital: dict = {}
    if not financial:
        revenue = d.get("revenue")
        if current_assets is not None and liabilities_now is not None:
            working_capital["net_working_capital"] = _derived(
                current_assets - liabilities_now, currency, end,
                "current_assets - current_liabilities")
        for name in ("receivables", "inventory", "payables"):
            working_capital[f"{name}_days_of_sales"] = d.ratio(
                inventory if name == "inventory" else d.get(name), revenue,
                f"{name} / revenue * 365", "DAYS", 365)
        if no_stock:
            working_capital["inventory_days_of_sales"]["notes"] = [
                "No inventory is reported; treated as zero"]

    core = {"roe": returns["roe"], "roa": returns["roa"],
            "operating_cash_flow": cash_flow["operating_cash_flow"]}
    if not financial:
        core.update({
            "debt_equity": debt_analysis["debt_equity"],
            "interest_coverage": debt_analysis["interest_coverage"],
            "roce": returns["roce"],
            "current_ratio": liquidity["current_ratio"],
            "quick_ratio": liquidity["quick_ratio"],
            "free_cash_flow": cash_flow["free_cash_flow"],
            "cash_conversion": cash_flow["cash_conversion"],
        })
    for name, metric in core.items():
        if metric["value"] is None:
            warnings.append(f"{name} unavailable: {(metric['notes'] or ['missing'])[0]}")
    as_of = (bank_as_of or processed.data.get("market_data", {}).get("price_as_of")
             or date.today().isoformat())
    bank = _bank_health(bank_filings, as_of) if financial and bank_filings else {}
    if financial and not bank:
        warnings.append("Financial company: no recent bank filing supplied; "
                        "capital, liquidity and credit quality could not be scored")
    elif not financial and adjusted["value"] is None:
        warnings.append(f"Adjusted net debt unavailable: {adjusted['notes'][0]}")

    available = sum(metric["value"] is not None for metric in core.values())
    coverage = {"available": available, "planned": len(core), "period": end}
    data = {"debt_analysis": debt_analysis, "returns": returns, "liquidity": liquidity,
            "cash_flow": cash_flow, "working_capital": working_capital,
            "warnings": warnings, "coverage": coverage}
    if bank:
        data["bank_health"] = bank
    return result("completed" if available == len(core) else "partial", data=data,
                  warnings=warnings, input_coverage=coverage)

"""Module B: Data Acquisition.

Fetches raw data category by category, so one failure does not discard the rest.
Raw tables are passed on unchanged; cleaning them is Module C's job.
The yfinance Ticker comes from yfinance_client.py, so tests can use a fake one.
"""
from __future__ import annotations

import time
from datetime import date, timedelta
from typing import Any, Callable, Iterable, NamedTuple, Optional

import pandas as pd

from shared.schemas import ModuleResult, utc_now


class Category(NamedTuple):
    fetch: Callable[[Any, dict], Any]  # (ticker, config) -> raw data
    core: bool                         # missing core data makes the run 'partial'
    retry_empty: bool                  # False where an empty reply can be genuine


def _start_date(config: dict) -> Optional[date]:
    """First date of the analysis period, or None for 'max'."""
    period = config["analysis_period"]
    if period == "max":
        return None
    end = pd.Timestamp(config["valuation_date"] or date.today())
    return (end - pd.DateOffset(years=int(period[:-1]))).date()


def _prices(ticker: Any, config: dict) -> Any:
    # auto_adjust=False keeps both 'Close' and 'Adj Close'
    valuation_date = config["valuation_date"]
    if not valuation_date:
        return ticker.history(period=config["analysis_period"], auto_adjust=False)
    end = date.fromisoformat(valuation_date) + timedelta(days=1)  # end is exclusive
    start = _start_date(config)
    if start is None:
        frame = ticker.history(period="max", auto_adjust=False)
        return frame if frame.empty else frame[[day < end for day in frame.index.date]]
    return ticker.history(start=start, end=end, auto_adjust=False)


def _full_prices(ticker: Any, config: dict) -> Any:
    return _prices(ticker, {**config, "analysis_period": "max"})


def _shares(ticker: Any, config: dict) -> Any:
    valuation_date = config["valuation_date"]
    end = (date.fromisoformat(valuation_date) + timedelta(days=1)) if valuation_date else None
    return ticker.get_shares_full(start=_start_date(config) or date(2000, 1, 1), end=end)


def _attribute(name: str) -> Callable[[Any, dict], Any]:
    return lambda ticker, config: getattr(ticker, name)


CATEGORIES: dict[str, Category] = {
    "company_info": Category(_attribute("info"), True, True),
    "historical_prices": Category(_prices, True, True),
    "full_price_history": Category(_full_prices, False, False),
    "income_statement_annual": Category(_attribute("financials"), True, True),
    "income_statement_quarterly": Category(_attribute("quarterly_financials"), True, True),
    "balance_sheet_annual": Category(_attribute("balance_sheet"), True, True),
    "balance_sheet_quarterly": Category(_attribute("quarterly_balance_sheet"), True, True),
    "cash_flow_annual": Category(_attribute("cashflow"), True, True),
    # not core: Indian listed companies need only publish cash flow half-yearly
    "cash_flow_quarterly": Category(_attribute("quarterly_cashflow"), False, True),
    "shares_history": Category(_shares, False, False),
    "dividends": Category(_attribute("dividends"), False, False),
    "splits": Category(_attribute("splits"), False, False),
    "major_holders": Category(_attribute("major_holders"), False, False),
    "institutional_holders": Category(_attribute("institutional_holders"), False, False),
    "mutualfund_holders": Category(_attribute("mutualfund_holders"), False, False),
    "recommendations": Category(_attribute("recommendations"), False, False),
}


def _rates(ticker: Any, config: dict) -> Any:
    return ticker.history(period="10y", auto_adjust=False)


# fetched only when statements and share price use different currencies
EXCHANGE_RATES = Category(_rates, True, True)


def _is_empty(name: str, data: Any) -> bool:
    if data is None:
        return True
    if name == "company_info":
        # a failed lookup can still return a few unrelated keys
        return not (data.get("longName") or data.get("shortName"))
    if isinstance(data, (pd.DataFrame, pd.Series)):
        return data.empty
    return not data


def _fetch(name: str, category: Category, symbol: str, config: dict,
           ticker_factory: Callable[[str], Any], attempts: int, delay: float):
    """Return (data, status). status['status'] is 'ok', 'empty' or 'error'."""
    for attempt in range(1, attempts + 1):
        try:
            data = category.fetch(ticker_factory(symbol), config)
        except Exception as exc:
            data = None
            status = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
        else:
            if not _is_empty(name, data):
                rows = len(data) if isinstance(data, (pd.DataFrame, pd.Series)) else None
                return data, {"status": "ok", "attempts": attempt, "rows": rows}
            data = None
            status = {"status": "empty"}
            if not category.retry_empty:
                break
        if attempt < attempts:
            time.sleep(delay * attempt)
    status["attempts"] = attempt
    return data, status


def acquire_data(registry: ModuleResult,
                 ticker_factory: Callable[[str], Any],
                 categories: Optional[Iterable[str]] = None,
                 attempts: int = 3,
                 delay: float = 2.0,
                 progress: Optional[Callable[[str], None]] = None) -> ModuleResult:
    """Run Module B using the result of Module A."""
    started = utc_now()
    run_id = registry.execution_metadata.get("run_id")

    def result(status: str, **kwargs) -> ModuleResult:
        return ModuleResult(
            module_id="B",
            status=status,
            execution_metadata={"run_id": run_id, "started_at": started,
                                "completed_at": utc_now()},
            **kwargs,
        )

    if registry.status == "failed" or "company" not in registry.data:
        return result("skipped", errors=["Module A did not produce a valid ticker"])

    selected = list(categories) if categories is not None else list(CATEGORIES)
    unknown = [name for name in selected if name not in CATEGORIES]
    if unknown or not selected:
        return result("failed", errors=[f"Unknown or missing categories: {unknown}"])

    symbol = registry.data["company"]["ticker"]
    config = registry.data["analysis_config"]
    data: dict[str, Any] = {name: None for name in CATEGORIES}
    field_status: dict[str, dict] = {}
    warnings: list[str] = []

    for name in selected:
        if progress:
            progress(name)
        if (name == "full_price_history" and config["analysis_period"] == "max"
                and field_status.get("historical_prices", {}).get("status") == "ok"):
            data[name] = data["historical_prices"]
            field_status[name] = field_status["historical_prices"]
            continue
        data[name], field_status[name] = _fetch(
            name, CATEGORIES[name], symbol, config, ticker_factory, attempts, delay)
        state = field_status[name]["status"]
        if state == "error":
            warnings.append(f"{name}: {field_status[name]['error']}")
        elif state == "empty":
            warnings.append(f"{name}: provider returned no data")

    info = data.get("company_info") or {}
    reporting, trading = info.get("financialCurrency"), info.get("currency")
    fx_needed = bool(reporting and trading and reporting != trading)
    if fx_needed:
        if progress:
            progress(f"{reporting} to {trading} exchange rates")
        data["fx_rates"], field_status["fx_rates"] = _fetch(
            "fx_rates", EXCHANGE_RATES, f"{reporting}{trading}=X", config,
            ticker_factory, attempts, delay)
        if field_status["fx_rates"]["status"] != "ok":
            warnings.append(f"fx_rates: no {reporting} to {trading} rates fetched")

    fetched = [n for n in selected if field_status[n]["status"] == "ok"]
    if fetched:
        warnings.append("yfinance does not say whether statements are consolidated "
                        "or standalone; basis is unverified")
    valuation_date = config["valuation_date"]
    if valuation_date:
        warnings.append("Only prices and share history are limited to the valuation "
                        "date; other data is as of today")
    prices = data["historical_prices"]
    if prices is not None and not valuation_date and prices.index[-1].date() == date.today():
        warnings.append("Latest price row is for today and may not be the closing price")

    data["retrieval_metadata"] = {
        "provider": "yfinance",
        "retrieved_at": utc_now(),
        "requested_period": config["analysis_period"],
        "requested_basis": config["financial_basis"],
        "basis_verified": False,
        "field_status": field_status,
    }

    incomplete = [n for n in selected
                  if field_status[n]["status"] == "error"
                  or (CATEGORIES[n].core and field_status[n]["status"] != "ok")]
    if fx_needed and field_status["fx_rates"]["status"] != "ok":
        incomplete.append("fx_rates")
    status = "failed" if not fetched else "partial" if incomplete else "completed"
    return result(
        status,
        data=data,
        warnings=warnings,
        errors=[] if fetched else ["No data could be fetched for this ticker"],
        input_coverage={"fetched": len(fetched), "requested": len(selected)},
    )

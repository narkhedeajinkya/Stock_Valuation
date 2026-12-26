"""Module A: Stock Input & Company Registry.

Validates the request, builds the Yahoo ticker and freezes the run configuration.
It never imports yfinance: the company lookup is passed in, because the README
says only Module B may talk to the provider.
"""
from __future__ import annotations

import re
import uuid
from dataclasses import asdict
from datetime import date
from typing import Any, Callable, Mapping, Optional

from shared.schemas import ModuleResult, utc_now

from .models import AnalysisConfig, Company, StockRequest

US_EXCHANGES = ("NYSE", "NASDAQ")
EXCHANGE_SUFFIX = {"NSE": ".NS", "BSE": ".BO", "NYSE": "", "NASDAQ": ""}
YAHOO_US_EXCHANGES = {
    "NYQ": "NYSE", "NYSE": "NYSE",
    "NMS": "NASDAQ", "NGM": "NASDAQ", "NCM": "NASDAQ", "NASDAQ": "NASDAQ",
}
US_SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)?$")
PERIODS = ("1y", "2y", "5y", "10y", "max")
BASES = ("consolidated", "standalone")
# Letters, digits, & and - (for example M&M, BAJAJ-AUTO, 500325)
SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9&\-]{0,19}$")

CompanyLookup = Callable[[str], Mapping[str, Any]]


def yahoo_us_exchange(info: Mapping[str, Any]) -> Optional[str]:
    return YAHOO_US_EXCHANGES.get(str(info.get("exchange", "")).upper())


def normalize_ticker(symbol: str, exchange: str) -> str:
    """'reliance', 'NSE' -> 'RELIANCE.NS'. Raises ValueError on bad input."""
    exchange = (exchange or "").strip().upper()
    if exchange not in EXCHANGE_SUFFIX:
        raise ValueError(f"Exchange must be NSE, BSE, NYSE, or NASDAQ, got {exchange!r}")

    base = (symbol or "").strip().upper()
    for other, suffix in EXCHANGE_SUFFIX.items():
        if suffix and base.endswith(suffix):
            if other != exchange:
                raise ValueError(f"Symbol {symbol!r} does not match exchange {exchange}")
            base = base[: -len(suffix)]

    pattern = SYMBOL_RE
    if exchange in US_EXCHANGES:
        base = base.replace(".", "-")  # BRK.B -> BRK-B on Yahoo
        pattern = US_SYMBOL_RE
    if len(base) > 20 or not pattern.fullmatch(base):
        raise ValueError(f"Invalid stock symbol: {symbol!r}")
    if exchange == "NSE" and base.isdigit():
        raise ValueError(f"{base} looks like a BSE scrip code; use exchange BSE")
    return base + EXCHANGE_SUFFIX[exchange]


def _normalize_peers(peers, exchange: str, target: str) -> tuple[str, ...]:
    if isinstance(peers, str):
        raise ValueError("peer_tickers must be a list, not a single string")
    result: list[str] = []
    for peer in peers:
        own = exchange
        for name, suffix in EXCHANGE_SUFFIX.items():
            if suffix and peer.strip().upper().endswith(suffix):
                own = name  # an explicit suffix wins over the target's exchange
        ticker = normalize_ticker(peer, own)
        if ticker != target and ticker not in result:
            result.append(ticker)
    return tuple(result)


def _build_config(request: StockRequest, ticker: str, exchange: str) -> AnalysisConfig:
    period = request.analysis_period.strip().lower()
    if period not in PERIODS:
        raise ValueError(f"analysis_period must be one of {PERIODS}")

    basis = request.financial_basis.strip().lower()
    if basis not in BASES:
        raise ValueError(f"financial_basis must be one of {BASES}")

    default_currency = "USD" if exchange in US_EXCHANGES else "INR"
    currency = (request.currency if request.currency is not None else default_currency).strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("currency must be a 3-letter code such as INR or USD")

    if request.valuation_date is not None:
        try:
            parsed = date.fromisoformat(request.valuation_date)
        except ValueError:
            raise ValueError("valuation_date must be in YYYY-MM-DD format") from None
        if parsed > date.today():
            raise ValueError("valuation_date cannot be in the future")

    return AnalysisConfig(
        analysis_period=period,
        financial_basis=basis,
        currency=currency,
        valuation_date=request.valuation_date,
        peer_tickers=_normalize_peers(request.peer_tickers, exchange, ticker),
        requested_sections=tuple(request.requested_sections),
    )


def register_stock(request: StockRequest,
                   lookup: Optional[CompanyLookup] = None) -> ModuleResult:
    """Run Module A.

    status: 'failed' for invalid input, 'partial' if company metadata is
    missing, otherwise 'completed'.
    """
    started = utc_now()
    run_id = f"analysis_{uuid.uuid4().hex[:12]}"

    def result(status: str, **kwargs) -> ModuleResult:
        return ModuleResult(
            module_id="A",
            status=status,
            execution_metadata={"run_id": run_id, "started_at": started,
                                "completed_at": utc_now()},
            **kwargs,
        )

    try:
        ticker = normalize_ticker(request.stock_symbol, request.exchange)
        exchange = request.exchange.strip().upper()
        config = _build_config(request, ticker, exchange)
    except ValueError as exc:
        return result("failed", errors=[str(exc)])

    warnings: list[str] = []
    info: Mapping[str, Any] = {}
    if lookup is None:
        warnings.append("No company lookup supplied; identity not confirmed")
    else:
        try:
            info = lookup(ticker) or {}
        except Exception as exc:  # a provider failure must not stop the run
            warnings.append(f"Company lookup failed: {type(exc).__name__}: {exc}")

    if exchange in US_EXCHANGES and info.get("exchange"):
        listed = yahoo_us_exchange(info)
        if listed != exchange:
            actual = listed or info["exchange"]
            return result("failed", errors=[f"{ticker} is listed on {actual}, not {exchange}"])

    fetched_name = info.get("longName") or info.get("shortName")
    company = Company(
        input_symbol=request.stock_symbol,
        ticker=ticker,
        exchange=exchange,
        company_name=fetched_name or request.company_name,
        sector=info.get("sector"),
        industry=info.get("industry"),
    )

    found = {
        "company_name": bool(fetched_name),
        "sector": bool(company.sector),
        "industry": bool(company.industry),
    }
    missing = [key for key, ok in found.items() if not ok]
    if missing:
        warnings.append(f"Provider metadata missing: {', '.join(missing)}")

    return result(
        "partial" if missing else "completed",
        data={"company": asdict(company), "analysis_config": asdict(config),
              "run_id": run_id},
        warnings=warnings,
        input_coverage=found,
    )

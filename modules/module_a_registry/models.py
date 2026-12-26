"""Data models for Module A. Frozen, so configuration cannot change mid-run."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class StockRequest:
    """Raw user input. Only symbol and exchange are required."""
    stock_symbol: str
    exchange: str
    company_name: Optional[str] = None
    analysis_period: str = "5y"
    financial_basis: str = "consolidated"
    valuation_date: Optional[str] = None  # YYYY-MM-DD
    currency: Optional[str] = None
    peer_tickers: tuple[str, ...] = ()
    requested_sections: tuple[str, ...] = ()


@dataclass(frozen=True)
class Company:
    input_symbol: str
    ticker: str
    exchange: str
    company_name: Optional[str] = None
    sector: Optional[str] = None
    industry: Optional[str] = None


@dataclass(frozen=True)
class AnalysisConfig:
    analysis_period: str
    financial_basis: str
    currency: str
    valuation_date: Optional[str]
    peer_tickers: tuple[str, ...]
    requested_sections: tuple[str, ...]

"""The only place that imports yfinance. Module B will extend this file."""
from __future__ import annotations

import time
from typing import Any


def get_company_info(ticker: str, attempts: int = 3, delay: float = 2.0) -> dict[str, Any]:
    """Fetch company metadata, retrying on errors or a reply with no company name."""
    import yfinance as yf  # imported here so tests can substitute it

    info: dict[str, Any] = {}
    for attempt in range(1, attempts + 1):
        try:
            info = dict(yf.Ticker(ticker).info or {})
            if info.get("longName") or info.get("shortName"):
                return info
        except Exception:
            if attempt == attempts:
                raise
        if attempt < attempts:
            time.sleep(delay * attempt)
    return info


def make_ticker(symbol: str) -> Any:
    """A new Ticker each time, so a retry does not reuse a cached empty reply."""
    import yfinance as yf

    # by default yfinance turns a failed request into empty data
    yf.config.debug.hide_exceptions = False
    return yf.Ticker(symbol)

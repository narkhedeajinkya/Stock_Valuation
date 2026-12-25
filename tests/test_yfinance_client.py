import sys
from types import SimpleNamespace

import pytest

from modules.module_b_acquisition.yfinance_client import get_company_info


def fake_yfinance(monkeypatch, replies):
    """Each call to Ticker() uses the next reply: a dict or an exception."""
    queue = list(replies)

    def ticker(symbol):
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(info=reply)

    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=ticker))


def test_retries_until_success(monkeypatch):
    fake_yfinance(monkeypatch, [ConnectionError("dns"), {}, {"longName": "X Ltd"}])
    assert get_company_info("X.NS", delay=0)["longName"] == "X Ltd"


def test_raises_after_last_attempt(monkeypatch):
    fake_yfinance(monkeypatch, [ConnectionError("dns")] * 3)
    with pytest.raises(ConnectionError):
        get_company_info("X.NS", delay=0)

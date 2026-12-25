"""Module X (basic): derive missing metrics from data already fetched.

No approximations, estimates or outside sources. Anything it cannot derive
exactly is returned as 'unavailable' with the reason.
"""
from __future__ import annotations

from typing import Optional

from shared.metric_definitions import NOT_FOR_FINANCIALS

from .formula_registry import FORMULAS


def make_metric(value, unit, period, status, source, confidence,
                formula=None, notes=None) -> dict:
    """Metric representation (README 3.1)."""
    return {"value": value, "unit": unit, "period": period, "status": status,
            "source": source, "as_of": period, "confidence": confidence,
            "formula": formula, "notes": notes or []}


def recover(name: str, available: dict[str, dict], period: str, unit: str,
            sector: Optional[str] = None) -> dict:
    """Derive one metric for one period from metrics of that same period."""
    def unavailable(reason: str) -> dict:
        return make_metric(None, unit, period, "unavailable", None, "none", notes=[reason])

    if sector == "Financial Services" and name in NOT_FOR_FINANCIALS:
        return unavailable("Not applicable to financial companies")
    formula = FORMULAS.get(name)
    if formula is None:
        return unavailable("Not reported, and no formula is defined")
    missing = [i for i in formula.inputs if available.get(i, {}).get("value") is None]
    if missing:
        return unavailable(f"Missing inputs: {', '.join(missing)}")
    value = formula.compute(*(available[i]["value"] for i in formula.inputs))
    if value is None:
        return unavailable("Cannot divide by zero")
    return make_metric(value, unit, period, "derived", "derived_from_available_data",
                       "medium", formula=formula.text)

"""Formulas Module X may use. Order matters: ebit is built before ebitda."""
from __future__ import annotations

from typing import Callable, NamedTuple


class Formula(NamedTuple):
    inputs: tuple[str, ...]
    compute: Callable[..., float]
    text: str


def _divide(top: float, bottom: float):
    return top / bottom if bottom else None


FORMULAS: dict[str, Formula] = {
    "total_debt": Formula(("current_debt", "long_term_debt"), lambda c, l: c + l,
                          "current_debt + long_term_debt"),
    "total_liabilities": Formula(("total_assets", "total_equity"), lambda a, e: a - e,
                                 "total_assets - total_equity"),
    "ebit": Formula(("pretax_income", "interest_expense"), lambda p, i: p + abs(i),
                    "pretax_income + interest_expense"),
    "ebitda": Formula(("ebit", "depreciation_amortization"), lambda e, d: e + abs(d),
                      "ebit + depreciation_amortization"),
    "eps": Formula(("net_income", "diluted_shares"), _divide,
                   "net_income / diluted_shares"),
    "free_cash_flow": Formula(("operating_cash_flow", "capital_expenditure"),
                              lambda o, c: o - abs(c),
                              "operating_cash_flow - capital_expenditure"),
    "net_debt": Formula(("total_debt", "cash_and_equivalents"), lambda d, c: d - c,
                        "total_debt - cash_and_equivalents"),
    "market_cap": Formula(("current_price", "shares_outstanding"), lambda p, s: p * s,
                          "current_price * shares_outstanding"),
    "enterprise_value": Formula(("market_cap", "total_debt", "cash_and_equivalents"),
                                lambda m, d, c: m + d - c,
                                "market_cap + total_debt - cash_and_equivalents"),
}

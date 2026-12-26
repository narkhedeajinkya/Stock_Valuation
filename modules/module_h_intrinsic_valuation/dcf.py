"""Five-year FCFF discounted cash flow.

FCFF = EBIT - tax on EBIT + D&A - capex - increase in operating working capital.
Capex moves in a straight line from capex_start (year 1) to capex_end (year 5).
When a terminal ROIC is specified, stable growth determines the net reinvestment
needed after year 5, covering both fixed capital and working capital.
"""
from __future__ import annotations

YEARS = 5


def run_dcf(revenue: float, margin: float, da_ratio: float, wc_ratio: float,
            growth: float, wacc: float, terminal_growth: float, tax_rate: float,
            capex_start: float, capex_end: float, elapsed: float = 0.0,
            terminal_roic: float | None = None) -> dict:
    """'elapsed' is the part of a year between the accounts date and the price date."""
    if wacc <= terminal_growth:
        raise ValueError("Discount rate must be higher than long-term growth")
    flows, present = [], 0.0
    for year in range(1, YEARS + 1):
        previous, revenue = revenue, revenue * (1 + growth)
        depreciation = revenue * da_ratio
        ebit = revenue * margin - depreciation
        capex = revenue * (capex_start + (capex_end - capex_start) * (year - 1) / (YEARS - 1))
        flow = (ebit - tax_rate * max(ebit, 0) + depreciation - capex
                - (revenue - previous) * wc_ratio)
        flows.append(flow)
        present += flow / (1 + wacc) ** (year - elapsed)
    terminal_reinvestment_rate = None
    if terminal_roic is None:
        terminal_cash_flow = flows[-1] * (1 + terminal_growth)
    else:
        if not 0 <= terminal_growth < terminal_roic:
            raise ValueError("Terminal ROIC must exceed nonnegative terminal growth")
        terminal_reinvestment_rate = terminal_growth / terminal_roic
        terminal_ebit = revenue * (1 + terminal_growth) * (margin - da_ratio)
        terminal_nopat = terminal_ebit - tax_rate * max(terminal_ebit, 0)
        terminal_cash_flow = terminal_nopat - max(terminal_nopat, 0) * terminal_reinvestment_rate
    terminal = terminal_cash_flow / (wacc - terminal_growth)
    terminal_present = terminal / (1 + wacc) ** (YEARS - elapsed)
    value = present + terminal_present
    return {"enterprise_value": value, "cash_flows": flows,
            "terminal_cash_flow": terminal_cash_flow,
            "terminal_reinvestment_rate": terminal_reinvestment_rate,
            "terminal_share": terminal_present / value if value > 0 else None}

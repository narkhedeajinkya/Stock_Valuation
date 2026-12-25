"""Metric names and the yfinance row labels they can come from (first match wins)."""

INCOME = {
    "revenue": ("Total Revenue", "Operating Revenue"),
    "operating_income": ("Operating Income",),
    "ebit": ("EBIT",),
    "ebitda": ("EBITDA",),
    "pretax_income": ("Pretax Income",),
    "interest_expense": ("Interest Expense",),
    "depreciation_amortization": ("Reconciled Depreciation",),
    "net_income": ("Net Income Common Stockholders", "Net Income"),
    "eps": ("Diluted EPS", "Basic EPS"),
    "diluted_shares": ("Diluted Average Shares",),
}
BALANCE = {
    "total_assets": ("Total Assets",),
    "total_liabilities": ("Total Liabilities Net Minority Interest",),
    "total_equity": ("Total Equity Gross Minority Interest",),  # includes minority
    "book_value": ("Stockholders Equity", "Common Stock Equity"),  # shareholders only
    "total_debt": ("Total Debt",),
    "current_debt": ("Current Debt And Capital Lease Obligation", "Current Debt"),
    "long_term_debt": ("Long Term Debt And Capital Lease Obligation", "Long Term Debt"),
    "cash_and_equivalents": ("Cash And Cash Equivalents",),
    "cash_and_investments": ("Cash Cash Equivalents And Short Term Investments",),
    "current_assets": ("Current Assets",),
    "current_liabilities": ("Current Liabilities",),
    "inventory": ("Inventory",),
    "receivables": ("Accounts Receivable", "Receivables"),
    "payables": ("Accounts Payable", "Payables"),
}
CASH_FLOW = {
    "operating_cash_flow": ("Operating Cash Flow",),
    "capital_expenditure": ("Capital Expenditure",),
    "free_cash_flow": ("Free Cash Flow",),
}
STATEMENTS = {"income_statement": INCOME, "balance_sheet": BALANCE, "cash_flow": CASH_FLOW}

# Metrics later modules depend on; a gap here makes Module C 'partial'
REQUIRED = {
    "income_statement": ("revenue", "net_income", "eps", "ebitda"),
    "balance_sheet": ("total_assets", "total_liabilities", "book_value",
                      "total_debt", "cash_and_equivalents"),
    "cash_flow": ("operating_cash_flow", "capital_expenditure", "free_cash_flow"),
}
# Period totals that can be summed into trailing twelve months
TTM_METRICS = ("revenue", "operating_income", "ebit", "ebitda", "net_income",
               "interest_expense", "operating_cash_flow", "capital_expenditure",
               "free_cash_flow")
# Not meaningful for banks, NBFCs and insurers
NOT_FOR_FINANCIALS = ("ebit", "ebitda", "free_cash_flow", "net_debt", "enterprise_value")

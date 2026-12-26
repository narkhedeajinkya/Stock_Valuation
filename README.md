# Automated Stock Valuation System
## Module Specification: Inputs, Processing and Outputs

**Stack:** Python + `yfinance`  
**Architecture:** Stateless, in-memory, dependency-driven DAG  
**Core modules:** 12  
**Separate helper:** X — Data Recovery Engine (DRE)

---

## 1. Objective and design principles

This project evaluates whether a stock appears potentially undervalued, fairly valued or potentially overvalued using fundamental analysis, financial health, historical valuation, peer comparison, intrinsic valuation and risk analysis.

Design principles:

1. No database is required initially. Modules exchange data through in-memory Python objects.
2. Modules form a directed acyclic graph (DAG), not a fixed linear pipeline.
3. Module L orchestrates execution; it does not calculate financial metrics.
4. Module B owns direct `yfinance` interactions. Other modules consume standardized data rather than making scattered provider calls.
5. Missing data should reduce the scope or confidence of analysis, not automatically stop the entire run.
6. Never silently replace missing values with zero or fabricate reported figures.
7. Preserve source, reporting period, formula, status and confidence for important metrics.
8. Keep storage optional so a database can be added later without rewriting analysis logic.

## 2. Architecture and data flow

```mermaid
flowchart TD
    A["A: Stock Input & Company Registry"]
    B["B: Data Acquisition"]
    C["C: Data Processing & Validation"]
    D["D: Fundamental Analysis"]
    E["E: Financial Health"]
    F["F: Historical Valuation"]
    G["G: Industry & Peer Comparison"]
    H["H: Intrinsic Valuation"]
    I["I: Risk Analysis"]
    J["J: Scoring & Classification"]
    K["K: Report Generation"]
    L["L: Orchestration & Scheduling"]
    X["X: Data Recovery Engine"]

    A --> B
    A --> C
    B --> C
    C -. "recovery request" .-> X
    B -. "raw data if needed" .-> X
    X -. "recovered values" .-> C
    C --> D
    C --> E
    C --> F
    C --> G
    C --> H
    C --> I
    D --> H
    E --> H
    F -. "optional evidence" .-> H
    G -. "optional evidence" .-> H
    D --> I
    E --> I
    D --> J
    E --> J
    F --> J
    G --> J
    H --> J
    I --> J
    J --> K
    D --> K
    E --> K
    F --> K
    G --> K
    H --> K
    I --> K
    L -. "controls execution" .-> A
    L -.-> B
    L -.-> C
    L -.-> X
    L -.-> D
    L -.-> E
    L -.-> F
    L -.-> G
    L -.-> H
    L -.-> I
    L -.-> J
    L -.-> K
```

### Dependency rules

- A → B → C is the initial data path.
- C invokes X when data is missing, inconsistent or insufficient. X is not a mandatory stage for every run.
- C distributes standardized data to the analysis modules.
- D and E provide business and financial inputs to H. F and G provide historical and peer evidence, but may be optional if a selected valuation method can run without them.
- J combines available results with coverage and confidence information.
- L coordinates module execution and dependency readiness.
- Recovery is coordinated during C's processing/validation stage. Avoid uncontrolled circular module calls.

---

## 3. Shared data contracts

Use Python dataclasses or Pydantic models for shared schemas. The following examples are illustrative, not guaranteed `yfinance` responses.

### 3.1 Metric representation

```python
{
    "value": 1250.0,
    "unit": "INR_CRORE",
    "period": "FY2025",
    "status": "reported",
    "source": "yfinance",
    "as_of": "2025-03-31",
    "confidence": "high",
    "formula": None,
    "notes": []
}
```

Metric status values:

| Status | Meaning |
|---|---|
| `reported` | Directly reported by a source |
| `derived` | Calculated from reported inputs |
| `approximate` | Calculated using a documented imperfect substitute |
| `estimated` | Model-based estimate with explicit assumptions |
| `unavailable` | Cannot be reliably obtained or calculated |

Use `None` for unavailable numeric values. Do not use `0` to mean missing.

### 3.2 Common module result envelope

```python
{
    "module_id": "D",
    "status": "completed",  # completed, partial, failed, skipped
    "data": {},
    "warnings": [],
    "errors": [],
    "input_coverage": {},
    "execution_metadata": {
        "run_id": "analysis_001",
        "started_at": None,
        "completed_at": None
    }
}
```

`partial` means useful work was completed but some outputs could not be calculated. Use `failed` only when the module cannot safely perform its responsibility.

### 3.3 Accounting and period conventions

- Keep annual, quarterly and TTM values separate.
- Keep consolidated and standalone statements separate; never mix them silently.
- Record the reporting period for every financial input.
- Normalize units and currency before calculations/comparisons.
- Use average opening and closing balances for ratios such as ROE/ROA when appropriate.
- P/E and PEG may be not meaningful for negative or highly unstable earnings.
- Apply sector-specific rules, especially for banks, NBFCs, insurers and cyclical businesses.

---

# 4. Core module specifications

## Module A — Stock Input & Company Registry

### Purpose
Accept the stock selected by the user, validate its identity and establish the analysis configuration.

### Inputs
Run from the repository root after installing dependencies with `python -m pip install -r requirements.txt`.

```sh
python main.py AAPL NASDAQ
python main.py JPM NYSE
python main.py BRK.B NYSE
python main.py RELIANCE NSE
```

Every run writes a detailed report and a concise report (`_concise` suffix)
to `reports/`, both as HTML and JSON. The concise report compares the price
with model fair value and shows dated 52-week and all-time intraday extremes.
All-time coverage is limited to the full history Yahoo Finance returns.
US runs default to USD and
Indian runs to INR when Yahoo does not supply a currency. Add peers using Yahoo
symbols in `peers.json`. Unsuffixed US peers can span NYSE and NASDAQ. Historical
valuation assumes a 90-day publication delay for US annual statements and 60 days
for Indian annual statements.

`assumptions.json` starts with shared `defaults`. Add a ticker to `stocks`
only when you have evidence for a company-specific input. Use its Yahoo ticker,
such as `AAPL` or `RELIANCE.NS`, and put only the changed inputs in
`overrides`. Growth, discount rate and terminal growth use the same
`bear`, `base`, `bull` order throughout. Individual scenario overrides inherit
the remaining defaults. Keep source links and rationale in `references` with
the same assumption keys. Keep `filing_reviews` and `one_off_gains` under the
same ticker, keyed by the provider's annual period. Bank health for BAC, C, JPM,
and WFC selects the newest available 10-Q or 10-K through SEC EDGAR. When EDGAR's
document server is unavailable, it can use the same filing from the issuer's
investor-relations site. BAC's live reports also check its same-quarter Pillar 3
liquidity disclosure. Reports identify the source and leave missing ratios
unavailable. Set `SEC_USER_AGENT` to your application name and contact email for
SEC requests. When capex overrides are
absent, the model estimates them from the company's own financial history.

**Required:** stock symbol and exchange (`NSE`, `BSE`, `NYSE`, or `NASDAQ`).
**Optional:** company name, analysis period, consolidated/standalone preference, valuation date, currency, peer tickers, requested analysis sections.

Example:

```python
{
    "stock_symbol": "RELIANCE",
    "exchange": "NSE",
    "analysis_period": "5y",
    "financial_basis": "consolidated",
    "currency": "INR",
    "peer_tickers": []
}
```

### Processing
1. Validate symbol and exchange.
2. Normalize the Yahoo ticker (`RELIANCE.NS` for NSE, `RELIANCE.BO` for BSE, and unsuffixed symbols for NYSE and NASDAQ). For US share classes, `BRK.B` becomes `BRK-B`.
3. Create the yfinance ticker identifier.
4. Retrieve/confirm company identity where available.
5. Capture sector and industry metadata where available.
6. Create a unique `run_id` and freeze configuration for the run.
7. Preserve both the user's original symbol and normalized ticker.

### Outputs

```python
{
    "company": {
        "input_symbol": "RELIANCE",
        "ticker": "RELIANCE.NS",
        "exchange": "NSE",
        "company_name": None,
        "sector": None,
        "industry": None
    },
    "analysis_config": {
        "analysis_period": "5y",
        "financial_basis": "consolidated",
        "currency": "INR",
        "valuation_date": None,
        "peer_tickers": []
    },
    "run_id": "analysis_001"
}
```

**Downstream:** B, C and L.  
**Partial handling:** Missing company metadata is a warning, not proof that the ticker is invalid.

---

## Module B — Data Acquisition

### Purpose
Fetch raw market, company, financial-statement and ownership data. This is the only core module that directly interacts with `yfinance`.

### Inputs
- Ticker and configuration from A
- Analysis period and financial basis
- Requested data categories
- Optional peer tickers

### Processing
Use `yfinance.Ticker` and supported properties/methods for the installed yfinance version.

| Data | Typical yfinance interface |
|---|---|
| Company information | `ticker.info` |
| Historical prices | `ticker.history(period=...)` |
| Annual income statement | `ticker.financials` |
| Quarterly income statement | `ticker.quarterly_financials` |
| Annual balance sheet | `ticker.balance_sheet` |
| Quarterly balance sheet | `ticker.quarterly_balance_sheet` |
| Annual cash flow | `ticker.cashflow` |
| Quarterly cash flow | `ticker.quarterly_cashflow` |
| Shares history | `ticker.get_shares_full()` |
| Dividends | `ticker.dividends` |
| Splits | `ticker.splits` |
| Major holders | `ticker.major_holders` |
| Institutional holders | `ticker.institutional_holders` |
| Mutual fund holders | `ticker.mutualfund_holders` |
| Recommendations | `ticker.recommendations` |

The availability and shape of these fields vary by ticker, date, exchange and yfinance version. They are requests, not guarantees.

Additional processing:
1. Fetch categories independently so one failed endpoint does not discard other results.
2. Capture exceptions and empty responses per category.
3. Preserve raw DataFrames and retrieval metadata.
4. Record retrieval time and requested period.
5. Do not calculate valuation conclusions.
6. Do not silently substitute standalone data for consolidated data or vice versa.

### Outputs

```python
{
    "company_info": {},
    "historical_prices": None,
    "income_statement_annual": None,
    "income_statement_quarterly": None,
    "balance_sheet_annual": None,
    "balance_sheet_quarterly": None,
    "cash_flow_annual": None,
    "cash_flow_quarterly": None,
    "shares_history": None,
    "dividends": None,
    "splits": None,
    "major_holders": None,
    "institutional_holders": None,
    "retrieval_metadata": {
        "provider": "yfinance",
        "retrieved_at": None,
        "requested_period": "5y",
        "field_status": {}
    }
}
```

**Downstream:** C.  
**Partial handling:** Return every successfully fetched category and a status for each field. Missing cash flow must not erase valid price or income-statement data.

---

## Module C — Data Processing & Validation

### Purpose
Normalize raw provider responses into a consistent package and coordinate Module X when data recovery is needed.

### Inputs
- Company metadata/configuration from A
- Raw data from B
- Metric definitions and validation rules
- Recovery settings

### Processing

**1. Normalize**
- Standardize field names, dates, numeric types, units and currency.
- Sort periods chronologically.
- Keep annual, quarterly and TTM data separate.
- Keep consolidated and standalone data separate.

**2. Clean and validate**
- Detect duplicate periods and records.
- Detect missing fields and periods.
- Check invalid values, inconsistent units and incompatible periods.
- Check price freshness against the requested valuation date.
- Flag suspicious/conflicting data rather than silently changing it.

**3. Build a metric dependency manifest**

For every required metric, identify whether it is present, what inputs it needs, whether it can be derived, whether an alternative source may be requested and which modules need it.

**4. Invoke Module X**
C sends X a recovery request through the recovery interface coordinated by L. X returns recovered/derived/approximate/estimated/unavailable values with provenance. C validates and incorporates accepted values.

**5. Calculate standard derived fields**
Where inputs and definitions are valid, calculate basic metrics such as market capitalization, EPS, EBITDA, enterprise value, book value, net debt and free cash flow. Keep the underlying source values too.

**6. Produce data-quality information**
Report coverage by category, unresolved gaps, recovery actions and warnings.

### Outputs

```python
{
    "company": {},
    "market_data": {
        "current_price": None,
        "market_cap": None,
        "historical_prices": None,
        "price_as_of": None
    },
    "financial_statements": {
        "annual": {},
        "quarterly": {},
        "basis": "consolidated"
    },
    "metrics": {
        "revenue": {},
        "net_income": {},
        "eps": {},
        "ebitda": {},
        "total_assets": {},
        "total_liabilities": {},
        "total_debt": {},
        "cash_and_equivalents": {},
        "operating_cash_flow": {},
        "capital_expenditure": {},
        "free_cash_flow": {},
        "book_value": {}
    },
    "data_quality": {
        "coverage_by_category": {},
        "missing_fields": [],
        "recovered_fields": [],
        "warnings": [],
        "unresolved_dependencies": []
    }
}
```

**Downstream:** D, E, F, G, H and I.  
**Partial handling:** Return a partial normalized package whenever its integrity is sufficient to identify the company and the meaning of available fields.

---

## Module D — Fundamental Analysis Engine

### Purpose
Evaluate revenue growth, earnings growth, profitability and consistency.

### Inputs
- Normalized income statements from C
- Revenue, operating profit, EBITDA, net income and EPS
- Annual/quarterly periods
- Metric provenance and status

### Processing
1. Calculate revenue year-on-year growth.
2. Calculate 3-year/5-year revenue CAGR when enough comparable periods exist.
3. Calculate net income and operating profit growth.
4. Calculate EBITDA growth when consistently defined.
5. Calculate operating, EBITDA and net profit margins.
6. Calculate EPS growth when earnings and share-count inputs are suitable.
7. Compare revenue growth with profit growth.
8. Identify acceleration, deceleration, decline and volatility.
9. Identify consecutive periods of growth or decline.
10. Attach period, formula, status and confidence to calculated metrics.

### Outputs

```python
{
    "revenue_analysis": {
        "latest_revenue": None,
        "growth_1y": None,
        "cagr_3y": None,
        "cagr_5y": None,
        "trend": "unknown"
    },
    "profit_analysis": {
        "latest_net_income": None,
        "growth_1y": None,
        "cagr_3y": None,
        "operating_margin": None,
        "net_profit_margin": None
    },
    "earnings_analysis": {
        "eps_growth": None,
        "earnings_volatility": None,
        "trend": "unknown"
    },
    "quality_indicators": [],
    "warnings": [],
    "coverage": {}
}
```

**Downstream:** H, I, J and K.  
**Partial handling:** Revenue growth can still be calculated if EPS is unavailable.

---

## Module E — Financial Health Engine

### Purpose
Evaluate leverage, liquidity, returns on capital, working capital and cash generation.

### Inputs
- Balance sheets from C
- Income statements from C
- Cash-flow statements from C
- Derived metrics and data-quality metadata

### Processing

**Debt and solvency**
- Calculate total debt and net debt when possible.
- Calculate debt/equity when equity is meaningful and non-zero.
- Calculate interest coverage when EBIT and interest expense are available.
- Examine debt trends across comparable periods.

**Returns and capital efficiency**
- Calculate ROE using net income and average equity where possible.
- Calculate ROA using net income and average assets where possible.
- Calculate ROCE only with a defined, consistent capital-employed and EBIT/tax convention.
- Flag negative or unusually small denominators.

**Liquidity**
- Calculate current and quick ratios when components exist.
- Do not assume missing liabilities are zero.

**Cash flow**
- Analyze operating cash flow.
- Calculate FCF as operating cash flow less capital expenditure, after normalizing capex sign convention.
- Compare operating cash flow with net income.
- Examine cash-flow consistency.

**Working capital**
- Analyze receivables, inventory and payables where available.

**Sector adaptation**
Use separate rules for banks, NBFCs, insurers and other financial institutions. Industrial-company leverage and liquidity ratios may not be meaningful for them.

### Outputs

```python
{
    "debt_analysis": {
        "total_debt": None,
        "net_debt": None,
        "debt_equity": None,
        "interest_coverage": None,
        "debt_trend": "unknown"
    },
    "returns": {
        "roe": None,
        "roa": None,
        "roce": None
    },
    "liquidity": {
        "current_ratio": None,
        "quick_ratio": None
    },
    "cash_flow": {
        "operating_cash_flow": None,
        "free_cash_flow": None,
        "cash_conversion": None
    },
    "working_capital": {},
    "warnings": [],
    "coverage": {}
}
```

**Downstream:** H, I, J and K.  
**Partial handling:** Missing cash-flow data should limit cash-flow analysis, not prevent valid debt or return calculations.

---

## Module F — Historical Valuation Engine

### Purpose
Compare current valuation with the company's own historical valuation range.

### Inputs
- Historical prices from C
- Historical and current financial metrics from C
- Historical shares, debt and cash where available
- Valuation date and lookback period

### Processing
1. Calculate historical P/E only where historical price, earnings and share data are time-aligned.
2. Calculate historical P/B where historical book value and market capitalization can be established.
3. Calculate historical EV/EBITDA only where historical enterprise value and EBITDA are available.
4. Calculate historical FCF yield where matching FCF and market cap are available.
5. Calculate average, median and percentiles from valid observations.
6. Compare current valuation with historical statistics.
7. Flag negative earnings and other cases where ratios are not meaningful.
8. Report observation count and time coverage.

**Critical:** Do not combine old prices with today's earnings, book value, debt or share count and label the result historical valuation. If historical fundamentals are missing, return that ratio as unavailable or clearly label a limited analysis.

### Outputs

```python
{
    "historical_pe": {
        "current": None,
        "average": None,
        "median": None,
        "percentile": None,
        "premium_discount": None,
        "observations": 0
    },
    "historical_pb": {},
    "historical_ev_ebitda": {},
    "historical_fcf_yield": {},
    "assessment": "insufficient_data",
    "warnings": [],
    "coverage": {}
}
```

**Downstream:** H, J and K.  
**Partial handling:** P/E history may be unavailable while price history or P/B history remains usable.

---

## Module G — Industry & Peer Comparison Engine

### Purpose
Compare the target company with relevant competitors on valuation, growth, profitability and financial health.

### Inputs
- Target company metadata from A/C
- Target metrics from C/D/E
- User-provided peer tickers or configurable peer-universe file
- Peer data from the provider/acquisition interface

### Processing
1. Obtain and validate the peer list.
2. Fetch peer data through the provider layer; keep provider calls out of comparison calculations.
3. Normalize peer metrics using the same definitions as the target.
4. Compare P/E, P/B and EV/EBITDA where meaningful.
5. Compare revenue/profit growth, margins, ROE/ROCE and leverage.
6. Calculate peer median/average with sample size.
7. Flag outliers and non-comparable business models.
8. Rank only metrics with sufficient comparable observations.
9. Explain when the sample is too small or incomplete.

### Outputs

```python
{
    "target_ticker": "RELIANCE.NS",
    "peers_analyzed": [],
    "peer_statistics": {
        "median_pe": None,
        "median_pb": None,
        "median_ev_ebitda": None,
        "median_revenue_growth": None,
        "median_roe": None
    },
    "target_vs_peers": {
        "pe_premium_discount": None,
        "pb_premium_discount": None,
        "ev_ebitda_premium_discount": None
    },
    "rankings": {},
    "assessment": "insufficient_data",
    "warnings": [],
    "coverage": {}
}
```

**Downstream:** H, J and K.  
**Partial handling:** Use available comparable peers and disclose sample size. One peer is not a robust industry median.

---

## Module H — Intrinsic Valuation Engine

### Purpose
Estimate a fair-value range using methods appropriate to the company's industry and available data.

### Inputs
- Standardized data from C
- Growth/profitability from D
- Financial health/cash flow from E
- Historical valuation evidence from F (optional)
- Peer valuation evidence from G (optional)
- Industry classification and assumptions
- Current price and share count where available

### Processing

**P/E**
- Estimate maintainable EPS.
- Select a justified P/E using historical/peer context, growth and quality.
- Calculate implied value per share.
- Do not use P/E with negative or unreliable earnings.

**PEG**
- Compare P/E with a defined earnings-growth rate.
- Treat PEG as a screening indicator, not standalone intrinsic value.
- Do not calculate meaningful PEG from negative or unstable growth.

**P/B**
- Calculate book value per share and apply an appropriate P/B framework.
- For banks/financial companies, consider sustainable ROE and asset quality.

**EV/EBITDA**
- Apply a suitable multiple to maintainable EBITDA.
- Convert enterprise value to equity value using net debt and relevant claims.
- Divide by an appropriate share count.

**DCF**
- Forecast revenue, margins, taxes, reinvestment and working capital.
- Consistently use FCFF or FCFE.
- Document discount rate and terminal assumptions.
- Calculate present value and implied equity value per share.
- Run bear/base/bull scenarios and sensitivity analysis.

**Method selection**
- Select methods based on industry and data suitability.
- Weight methods based on relevance and data confidence, not equal weights by default.
- Produce a fair-value range when assumptions or methods differ.
- Calculate margin of safety only when current price and defensible fair value exist.

### Outputs

```python
{
    "current_price": None,
    "method_results": {
        "pe": {"value_per_share": None, "status": "unavailable"},
        "peg": {"value_per_share": None, "status": "not_applicable"},
        "pb": {"value_per_share": None, "status": "unavailable"},
        "ev_ebitda": {"value_per_share": None, "status": "unavailable"},
        "dcf": {"value_per_share": None, "status": "unavailable"}
    },
    "scenarios": {
        "bear_value": None,
        "base_value": None,
        "bull_value": None
    },
    "final_valuation": {
        "fair_value_low": None,
        "fair_value_mid": None,
        "fair_value_high": None,
        "margin_of_safety": None
    },
    "assumptions": {},
    "method_weights": {},
    "warnings": [],
    "coverage": {}
}
```

**Downstream:** J and K.  
**Partial handling:** DCF can run without peer data if its cash-flow inputs and assumptions are adequate. If essential inputs are unavailable, mark DCF unavailable and allow other applicable methods to run.

---

## Module I — Risk Analysis Engine

### Purpose
Identify risks that could undermine the company's business, financial position or valuation.

### Inputs
- Company and sector data from A/C
- Financial and market data from C
- Fundamental results from D
- Financial-health results from E
- Ownership data where available
- Valuation assumptions/sensitivity results from H

### Processing

**Financial risks:** high/rising leverage, weak interest coverage, negative/deteriorating cash flow, weak liquidity, poor cash conversion, declining returns on capital.

**Business risks:** revenue/profit decline, margin deterioration, earnings volatility, cyclicality and concentration where data supports it.

**Ownership/governance indicators:** promoter holding changes, promoter pledging only when reliably sourced, institutional ownership changes. Missing ownership data is `unknown`, not evidence of misconduct.

**Valuation risks:** aggressive growth assumptions, terminal-value dependence, discount-rate/terminal-growth sensitivity and large disagreement between methods.

**Data risks:** missing/stale data, inconsistent reporting basis, weak historical coverage and reliance on approximations/estimates.

### Outputs

```python
{
    "financial_risks": [],
    "business_risks": [],
    "ownership_risks": [],
    "valuation_risks": [],
    "data_risks": [],
    "risk_scores": {
        "financial": None,
        "business": None,
        "ownership": None,
        "valuation": None,
        "data": None,
        "overall": None
    },
    "risk_classification": "undetermined",
    "critical_warnings": [],
    "coverage": {}
}
```

**Downstream:** J and K.  
**Partial handling:** Distinguish `low risk` from `unknown risk`. Lack of information does not prove that a risk is absent.

---

## Module J — Scoring & Classification Engine

### Purpose
Combine analysis outputs into transparent assessments of business quality, financial health, valuation and risk.

### Inputs
- D: fundamental analysis
- E: financial health
- F: historical valuation
- G: peer comparison
- H: intrinsic valuation
- I: risk analysis
- Coverage, provenance and confidence metadata

### Processing

**1. Business Quality Score (0–100)**  
Potential dimensions: revenue growth/consistency, profit growth/consistency, margins, returns on capital, cash generation and resilience indicators.

**2. Financial Health Score (0–100)**  
Potential dimensions: leverage, interest coverage, liquidity, cash flow and balance-sheet strength. Apply sector-specific rules.

**3. Valuation Score (0–100)**  
Potential dimensions: historical valuation, peer valuation, applicable multiples, DCF margin of safety and FCF yield. Unavailable/inapplicable methods must not receive fabricated scores.

**4. Risk Score (0–100)**  
Higher means higher identified risk. Keep this separate from the other scores.

**5. Missing-data-aware scoring**
- Exclude genuinely unavailable metrics from the relevant score.
- Re-normalize weights across eligible metrics.
- Report percentage of planned metrics covered.
- Reduce confidence when critical metrics are missing.
- Treat missing critical information as uncertainty where appropriate, not automatically as poor operating performance.
- Do not let a score based on a tiny subset appear high-confidence.

**6. Classification**
Possible outputs:
- Potentially undervalued
- Fairly valued
- Potentially overvalued
- Potential value trap
- Insufficient evidence

Classification must consider quality, valuation, financial health, risk and data confidence together. It is an analytical result, not a guaranteed prediction.

### Outputs

```python
{
    "scores": {
        "business_quality": None,
        "financial_health": None,
        "valuation": None,
        "risk": None
    },
    "current_price": None,
    "estimated_fair_value": None,
    "margin_of_safety": None,
    "final_classification": "insufficient_evidence",
    "data_confidence": "low",
    "metric_coverage": {},
    "reasoning": [],
    "strengths": [],
    "weaknesses": [],
    "critical_warnings": []
}
```

**Downstream:** K.

---

## Module K — Report Generation Engine

### Purpose
Present results in a clear, traceable report for a user or another application.

### Inputs
- Company overview from A
- Relevant normalized data from C
- Results from D, E, F, G, H and I
- Scores/classification from J
- Requested output format

### Processing
1. Create company overview.
2. Present fundamental and financial-health analysis.
3. Present historical and peer valuation, including unavailable sections.
4. Present valuation methods, assumptions and scenarios.
5. Present risk findings and data-quality warnings.
6. Present scores, classification and reasoning.
7. Label reported, derived, approximate and estimated values.
8. Include reporting periods, units and sources for material metrics.
9. Generate requested files.

### Outputs

```python
{
    "report_metadata": {
        "ticker": "RELIANCE.NS",
        "company_name": None,
        "run_id": "analysis_001",
        "analysis_date": None
    },
    "sections": {
        "company_overview": {},
        "fundamental_analysis": {},
        "financial_health": {},
        "historical_valuation": {},
        "peer_comparison": {},
        "intrinsic_valuation": {},
        "risk_analysis": {},
        "final_assessment": {},
        "data_quality_and_limitations": {}
    },
    "generated_artifacts": {
        "pdf_path": None,
        "excel_path": None,
        "json_path": None,
        "html_path": None
    }
}
```

**Downstream:** User interface/calling application.  
**Partial handling:** Include unavailable sections and explain why. Populate file paths only for files actually generated.

---

## Module L — Orchestration & Scheduling Engine

### Purpose
Coordinate module execution, resolve dependencies, manage partial results and return run status.

### Inputs
- User request and configuration
- Module dependency graph
- Module interfaces/schemas
- Recovery policy
- Retry and execution settings

### Processing
1. Create run context and `run_id`.
2. Invoke A to validate request.
3. Invoke B after A returns valid ticker configuration.
4. Invoke C after B returns raw data.
5. During C, coordinate calls to X when the recovery policy requires them.
6. Distribute C's normalized output to D, E, F, G, H and I.
7. Schedule modules when required inputs are ready.
8. Allow optional dependencies to be absent without blocking unrelated calculations.
9. Invoke J when its configured minimum inputs are ready.
10. Invoke K after J, passing all available analysis results.
11. Track statuses, warnings, errors, durations and skipped modules.
12. Return final run status.

Scheduling/batch analysis can be added later. Initial execution can be on-demand only.

### Outputs

```python
{
    "run_id": "analysis_001",
    "ticker": "RELIANCE.NS",
    "execution_status": "completed",
    "module_status": {
        "A": "completed",
        "B": "completed",
        "C": "completed",
        "D": "completed",
        "E": "partial",
        "F": "partial",
        "G": "completed",
        "H": "partial",
        "I": "completed",
        "J": "completed",
        "K": "completed"
    },
    "warnings": [],
    "errors": [],
    "final_report": {}
}
```

**Important:** L is a control-plane component. It coordinates all modules; it is not merely the final stage in a data-processing chain.

---

# 5. Separate helper — X: Data Recovery Engine (DRE)

## Purpose
Find, derive, approximate or estimate missing metrics so analysis can continue when reasonable. X is separate from the 12 core modules and is called during Module C's processing and validation stage.

Every returned value must disclose how it was obtained. X must never silently invent reported values.

### Inputs

```python
{
    "company": {
        "ticker": "RELIANCE.NS",
        "sector": None,
        "industry": None
    },
    "available_data": {},
    "missing_metrics": ["eps", "ebitda", "free_cash_flow"],
    "required_metrics": ["eps", "roe", "roce", "debt_equity", "free_cash_flow"],
    "recovery_config": {
        "allow_alternative_sources": False,
        "allow_derived_values": True,
        "allow_approximations": True,
        "allow_model_estimates": False
    }
}
```

### Processing

**X1. Missing-data detection**
- Identify missing fields and periods.
- Identify metrics that cannot be calculated because inputs are absent.
- Build a dependency list for each requested metric.
- Distinguish missing, zero, negative and not-applicable values.

**X2. Alternative-source lookup**
Potential future sources include company annual reports, NSE/BSE filings, user-provided Excel/CSV/PDF files and additional data providers. Initially, external lookup can remain disabled; use yfinance responses and user-provided data.

**X3. Mathematical derivation**

Use a controlled formula registry:

| Metric | Formula | Required inputs |
|---|---|---|
| EPS | Net income / weighted average shares | Net income, shares |
| Market cap | Price × shares outstanding | Price, shares |
| Enterprise value | Market cap + debt − cash | Market cap, debt, cash |
| EBITDA | EBIT + depreciation and amortization | EBIT, D&A |
| FCF | Operating cash flow − capital expenditure | CFO, capex |
| Net debt | Total debt − cash | Debt, cash |
| ROE | Net income / average equity × 100 | Net income, opening/closing equity |
| ROA | Net income / average assets × 100 | Net income, opening/closing assets |
| Debt/equity | Total debt / shareholder equity | Debt, equity |
| Interest coverage | EBIT / interest expense | EBIT, interest expense |

The formula registry must define sign conventions, period alignment, units and sector applicability. Normalize capital-expenditure sign before calculating FCF.

**X4. Approximation**
- Use only when the substitute is documented and meaningful.
- Label the result `approximate`.
- Record the substitute and limitations.
- Let the requesting module decide whether the approximation is acceptable.

Example: a point-in-time share count may be used as a proxy if weighted-average shares are unavailable, but it must not be labelled exact EPS.

**X5. Model estimation**
- Disabled by default initially.
- If enabled, require explicit assumptions.
- Label outputs `estimated`.
- Keep estimates separate from reported and derived facts.
- Include scenarios/sensitivity where appropriate.

**X6. Confidence and provenance**
For each metric, return value, unit, period, status, source, formula/method, inputs used, confidence and warnings. Confidence depends on input reliability and period alignment, not merely on the existence of a formula.

### Outputs

```python
{
    "recovered_metrics": {
        "eps": {
            "value": None,
            "unit": "INR_PER_SHARE",
            "period": None,
            "status": "derived",
            "formula": "net_income / weighted_average_shares",
            "source": "derived_from_available_data",
            "confidence": "medium",
            "warnings": []
        },
        "roce": {
            "value": None,
            "status": "unavailable",
            "reason": "Required capital-employed inputs are missing",
            "confidence": "none"
        }
    },
    "recovery_summary": {
        "reported": 0,
        "derived": 0,
        "approximate": 0,
        "estimated": 0,
        "unavailable": 0
    },
    "unresolved_dependencies": [],
    "warnings": []
}
```

### Recovery rules

1. Prefer original reported values.
2. Prefer another reliable source over an approximation.
3. Prefer exact mathematical derivation over approximation.
4. Approximate only when documented and useful.
5. Use model estimates only when explicitly enabled.
6. Otherwise return `unavailable`.
7. Never replace unavailable values with zero.
8. Never use current financial values to pretend to reconstruct historical ratios.
9. Never mix consolidated and standalone inputs in one calculation.
10. Preserve provenance and confidence through downstream modules.

---

# 6. Dependency and execution specification

The following describes typical requirements; exact dependencies vary by method and industry.

| Module | Required inputs | Optional inputs |
|---|---|---|
| A | Stock symbol, exchange | Company name, peer list |
| B | Valid ticker configuration | Optional data categories |
| C | Company configuration, raw data response | Recovered values from X |
| D | Relevant income-statement fields | Share history for EPS analysis |
| E | Relevant balance-sheet fields | Cash-flow fields for cash analysis |
| F | Historical prices and time-aligned fundamentals for each ratio | Longer lookback |
| G | Target identity and valid peer data | Larger peer universe |
| H | Inputs required by at least one selected valuation method | Historical/peer evidence |
| I | Available company and financial information | Ownership/governance information |
| J | Available analysis outputs and scoring rules | Optional analysis outputs |
| K | Available report sections and final assessment | Additional charts/tables |
| L | User request and dependency configuration | Scheduling settings |
| X | Available data and a specific recovery request | Alternative sources and estimate permission |

### Example run

1. A validates ticker and creates configuration.
2. B fetches raw data.
3. C normalizes data and identifies gaps.
4. L coordinates X for eligible recovery requests.
5. C validates recovered values and produces the normalized package.
6. D/E/F/G/H/I run as their required inputs become ready.
7. J combines completed and partial results.
8. K generates a report with limitations and confidence.
9. L returns execution status.

A failure in G must not block a DCF that has all required inputs. Missing cash flow must not prevent D from calculating revenue growth.

---

# 7. Suggested Python project structure

```text
stock_valuation/
│
├── main.py
├── requirements.txt
│
├── modules/
│   ├── module_a_registry/
│   │   ├── registry.py
│   │   └── models.py
│   ├── module_b_acquisition/
│   │   ├── acquisition.py
│   │   └── yfinance_client.py
│   ├── module_c_processing/
│   │   ├── processor.py
│   │   ├── normalizer.py
│   │   ├── validator.py
│   │   └── metric_manifest.py
│   ├── module_d_fundamentals/
│   │   └── fundamentals.py
│   ├── module_e_financial_health/
│   │   └── financial_health.py
│   ├── module_f_historical_valuation/
│   │   └── historical_valuation.py
│   ├── module_g_peer_comparison/
│   │   └── peer_comparison.py
│   ├── module_h_intrinsic_valuation/
│   │   ├── valuation_engine.py
│   │   ├── dcf.py
│   │   ├── pe_valuation.py
│   │   ├── pb_valuation.py
│   │   └── ev_ebitda.py
│   ├── module_i_risk/
│   │   └── risk_analysis.py
│   ├── module_j_scoring/
│   │   └── scoring.py
│   ├── module_k_reporting/
│   │   └── report_generator.py
│   └── module_l_orchestration/
│       ├── orchestrator.py
│       └── dependency_manager.py
│
├── helpers/
│   └── data_recovery/
│       ├── recovery_engine.py
│       ├── missing_data_detector.py
│       ├── formula_registry.py
│       ├── approximation_engine.py
│       ├── source_adapters.py
│       └── confidence.py
│
├── shared/
│   ├── schemas.py
│   ├── metric_definitions.py
│   ├── constants.py
│   ├── config.py
│   └── exceptions.py
│
└── tests/
    ├── test_registry.py
    ├── test_acquisition.py
    ├── test_processing.py
    ├── test_recovery.py
    └── ...
```

This is a proposed organization, not a requirement to create every file immediately.

---

# 8. Implementation phases

| Phase | Scope | Completion criteria |
|---|---|---|
| 1 | A, B, C, X | Fetch, normalize, validate and recover data for an NSE stock |
| 2 | D, E | Fundamental and financial-health analysis with partial-data support |
| 3 | F, G | Historical and peer comparisons with coverage reporting |
| 4 | H | Applicable valuation methods and scenarios |
| 5 | I | Risk findings and data-risk assessment |
| 6 | J | Missing-data-aware scores and classification |
| 7 | K | Complete and partial reports |
| 8 | L | Orchestrate the complete DAG |

### First milestone

Implement A, B, C and X. Test with:
- A large NSE-listed company with relatively complete data.
- A smaller company with incomplete yfinance data.
- A ticker missing cash-flow data.
- A ticker with incomplete historical information.
- An invalid or unavailable ticker.

The milestone is complete when the system can return normalized data, recover what is defensibly recoverable, identify unresolved fields and continue without pretending missing values are known.

---

# 9. Limitations and safeguards

- `yfinance` is a convenient research interface, not a guaranteed complete or authoritative feed for every Indian listed company. Validate important figures against exchange filings and company reports before relying on them.
- Provider fields, statement labels and availability can change. Pin and test the yfinance version.
- Do not assume `ticker.info` is complete or current.
- A current share count is not necessarily a valid historical weighted-average share count.
- Do not calculate historical multiples without time-aligned historical fundamentals.
- Do not compare standalone figures for one company with consolidated figures for another without flagging the mismatch.
- Do not compare financial-company ratios directly with industrial-company ratios.
- Treat missing promoter, pledge or institutional ownership data as unknown.
- A low P/E alone does not prove undervaluation.
- Clearly label the output as analytical screening and valuation, not a guaranteed forecast.

---

## Final architecture summary

| Component | Type | Main responsibility |
|---|---|---|
| A–L | 12 core modules | Stock analysis workflow |
| X | Separate helper engine | Missing-data detection, recovery and derivation |
| yfinance client | Provider adapter within B | Primary raw-data acquisition |
| Shared schemas/metric definitions | Shared infrastructure | Consistent contracts and formulas |
| In-memory execution context | Runtime infrastructure | Data transfer without a database |

**Core decision:** The 12 modules perform the analysis; X helps C prepare reliable inputs; L coordinates execution. The architecture remains stateless and database-optional, while allowing alternative data providers and persistent storage to be added later.

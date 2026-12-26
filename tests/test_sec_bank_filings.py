import pytest

from modules.module_b_acquisition import sec_bank_filings as sec


@pytest.mark.parametrize("ticker,rows,expected", [
    ("BAC", """
Common equity tier 1 capital ratio 10.9 % 12.0 % 10.0 %
Annualized net charge-offs as a percentage of average loans and leases outstanding (5) 0.44 %
Return on average tangible common shareholders' equity (1, 2) 12.60 15.29
""", (10.9, 10.0, 0.44, 12.6, None)),
    ("C", """
CET1 Capital ratio (1) 11.6 % 12.77 % 10.5 % 12.00 %
Return on tangible common equity (RoTCE) (4) 11.5 8.0
Net credit losses on loans (NCLs)
In U.S. offices $ 1,746
In offices outside the U.S. 471
Total $ 2,217
Total loans (8)
In U.S. offices $ 526,031
In offices outside the U.S. (4) 282,518
Total $ 808,549
LCR 114 % 113 %
""", (12.77, 11.6, 1.1, 11.5, 114)),
    ("JPM", """
CET1 capital ratio 14.0 % 14.6 % 11.5 % 14.0 % 14.1 % 11.5 %
Net charge-off rate 0.59 %
Return on tangible common equity ("ROTCE") (a)(b) 20
Firm Liquidity coverage ratio ("LCR") (average) (c) 113
""", (14, 11.5, 0.59, 20, 113)),
    ("WFC", """
Common Equity Tier 1 capital ratio (A)/(D) 8.50 % 10.03 * 10.61 8.50 11.78
Net loan charge-offs (annualized) as a percentage of average total loans 0.38%
Return on average tangible common equity (ROTCE) (4) 16.3
LCR 122% 119
""", (10.03, 8.5, 0.38, 16.3, 122)),
])
def test_parse_firm_level_bank_ratios(ticker, rows, expected):
    values = sec._parse(ticker, rows)
    keys = ("cet1_percent", "cet1_requirement_percent", "net_charge_off_percent",
            "rotce_percent", "lcr_percent")
    assert tuple(values.get(key) for key in keys) == expected


def test_select_latest_available_regular_filing():
    payload = {"filings": {"recent": {
        "form": ["10-Q", "8-K", "10-K", "10-Q/A"],
        "reportDate": ["2026-03-31", "2026-04-15", "2025-12-31", "2026-03-31"],
        "filingDate": ["2026-05-01", "2026-04-15", "2026-02-18", "2026-05-15"],
        "accessionNumber": ["quarter", "release", "annual", "amendment"],
        "primaryDocument": ["a.htm", "b.htm", "c.htm", "d.htm"],
    }}}
    assert sec._latest(payload, "2026-04-20")["accessionNumber"] == "annual"
    assert sec._latest(payload, "2026-05-30")["accessionNumber"] == "quarter"

"""Fetch and normalize firm-level bank metrics from public SEC filings."""
from __future__ import annotations

import json
import os
import re
from datetime import date
from io import BytesIO
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from lxml import html
from lxml.etree import ParserError
from pypdf.errors import PyPdfError

BANK_CIKS = {"BAC": 70858, "C": 831001, "JPM": 19617, "WFC": 72971}
BAC_IR = "https://investor.bankofamerica.com"
BAC_LIQUIDITY_INDEX = (f"{BAC_IR}/regulatory-and-other-filings/basel-pillar-3-disclosures/"
                       "pillar-3-regulatory-liquidity-disclosures")
PCT = r"(-?\d{1,3}(?:\.\d+)?)"
FOOTNOTES = r"(?:\s*\([^)]*\))*\s*"
MAX_BYTES = 32 * 1024 * 1024


def _download(url: str) -> bytes:
    agent = os.getenv("SEC_USER_AGENT", "Stock Valuation research")
    request = Request(url, headers={"User-Agent": agent})
    with urlopen(request, timeout=12) as response:
        content = response.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError("Filing exceeds download limit")
    return content


def _latest(submissions: dict, as_of: str) -> dict | None:
    recent = submissions["filings"]["recent"]
    columns = ("form", "reportDate", "filingDate", "accessionNumber", "primaryDocument")
    filings = (dict(zip(columns, values)) for values in zip(*(recent[k] for k in columns)))
    eligible = [entry for entry in filings
                if entry["form"] in ("10-K", "10-Q") and entry["reportDate"]
                and entry["reportDate"] <= entry["filingDate"] <= as_of]
    return max(eligible, key=lambda entry: (entry["reportDate"], entry["filingDate"]), default=None)


def _issuer_copy(ticker: str, entry: dict) -> str:
    year, month = entry["reportDate"].split("-")[:2]
    quarter = (int(month) + 2) // 3
    annual = entry["form"] == "10-K"
    quarter_name = ("first", "second", "third", "fourth")[quarter - 1]
    if ticker == "BAC":
        return (f"{BAC_IR}/regulatory-and-other-filings/select-sec-filings/content/"
                f"{entry['accessionNumber']}/{entry['primaryDocument']}")
    if ticker == "JPM":
        doc = f"corp-10k-{year}.pdf" if annual else f"corp-q{quarter}-{year}.pdf"
        ordinal = ("1st", "2nd", "3rd", "4th")[quarter - 1]
        root = "https://www.jpmorganchase.com/content/dam/jpmc/jpmorgan-chase-and-co"
        return f"{root}/investor-relations/documents/quarterly-earnings/{year}/{ordinal}-quarter/{doc}"
    if ticker == "C":
        root = "https://www.citigroup.com/rcs/citigpa/storage/public"
        file = f"Annual_Report/{year}/citi-{year}-annual-report.pdf" if annual else f"citi-{quarter}q{year[-2:]}-10-q.pdf"
        return f"{root}/{file}"
    doc = "exhibit-13.pdf" if annual else f"{quarter_name}-quarter-10q.pdf"
    return f"https://www.wellsfargo.com/assets/pdf/about/investor-relations/sec-filings/{year}/{doc}"


def _document_lines(content: bytes) -> str:
    if content.startswith(b"%PDF"):
        from pypdf import PdfReader

        lines = (line for page in PdfReader(BytesIO(content)).pages
                 for line in (page.extract_text(extraction_mode="layout") or "").splitlines())
    else:
        tree = html.fromstring(content.decode("utf-8-sig", errors="replace"))
        lines = (" ".join(cell.text_content() for cell in row.xpath("./td|./th"))
                 for row in tree.xpath("//tr[not(ancestor::tr)]"))
    return "\n".join(" ".join(line.split()) for line in lines if line.strip())


def _find(text: str, pattern: str) -> tuple[float, ...]:
    match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
    return tuple(float(value.replace(",", "")) for value in match.groups()) if match else ()


def _parse(ticker: str, lines: str, annual: bool = False) -> dict:
    rows = {
        "BAC": (
            rf"^Common equity tier 1 capital ratio {PCT}\s*%\s*{PCT}\s*%\s*{PCT}\s*%",
            rf"^Annualized net charge-offs as a percentage of average loans and leases outstanding{FOOTNOTES}{PCT}",
            rf"^Return on average tangible common shareholders[’'] equity{FOOTNOTES}{PCT}"),
        "C": (
            rf"^CET1 Capital ratio{FOOTNOTES}{PCT}\s*%\s*{PCT}\s*%",
            r"(?!)",
            rf"^Return on tangible common equity\s*\(RoTCE\){FOOTNOTES}{PCT}"),
        "JPM": (
            rf"^CET1 capital ratio {PCT}\s*%\s*{PCT}\s*%\s*{PCT}\s*%",
            rf"^Net charge-off rates?{FOOTNOTES}{PCT}\s*%",
            rf"^Return on tangible common equity\s*\([^)]*ROTCE[^)]*\){FOOTNOTES}{PCT}"),
        "WFC": (
            rf"^Common Equity Tier 1 capital ratio\s*\(A\)\s*/\s*\(D\)\s*{PCT}\s*%\s*{PCT}",
            rf"^Net loan charge-offs \(annualized\) as a percentage of average total loans {PCT}\s*%",
            rf"^Return on average tangible common equity \(ROTCE\){FOOTNOTES}{PCT}"),
    }
    capital_pattern, credit_pattern, return_pattern = rows[ticker]
    capital = _find(lines, capital_pattern)
    credit = _find(lines, credit_pattern)
    profitability = _find(lines, return_pattern)
    liquidity_patterns = {
        "JPM": rf"^Firm Liquidity coverage ratio\s*\([^)]*LCR[^)]*\){FOOTNOTES}{PCT}",
        "WFC": rf"^LCR\s+{PCT}\s*%",
    }
    # Citi's layout can place the LCR row after an adjacent column's text.
    liquidity = ()
    if ticker == "C":
        liquidity = (_find(lines, rf"\bCiti[’']s LCR\s+{PCT}\s*%")
                     or _find(lines, rf"^LCR\s+{PCT}\s*%"))
        losses = _find(lines, r"^Net credit losses on loans \(NCLs\)[^\n]*\n"
                              r"In U\.S\. offices[^\n]*\nIn offices outside the U\.S\.[^\n]*\n"
                              r"Total\s+\$?\s*([\d,]+)")
        average = _find(lines, r"^Total loans \(8\)[^\n]*\nIn U\.S\. offices[^\n]*\n"
                               r"In offices outside the U\.S\.[^\n]*\nTotal\s+\$?\s*([\d,]+)")
        if losses and average and average[0] > 0:
            credit = (round(losses[0] / average[0] * (100 if annual else 400), 2),)
    elif ticker in liquidity_patterns:
        liquidity = _find(lines, liquidity_patterns[ticker])
    output = {}
    if capital:
        actual, required = (capital[0], capital[2]) if ticker in ("JPM", "BAC") else (capital[1], capital[0])
        if 4 <= required <= 25 and 0 < actual <= 30:
            output.update(cet1_percent=actual, cet1_requirement_percent=required)
    if credit and -10 <= credit[0] <= 20:
        output["net_charge_off_percent"] = credit[0]
    if profitability and -100 <= profitability[0] <= 100:
        output["rotce_percent"] = profitability[0]
    if liquidity and 50 <= liquidity[0] <= 300:
        output.update(lcr_percent=liquidity[0], lcr_requirement_percent=100.0)
    return output


def _bac_liquidity(period: str) -> dict:
    day = date.fromisoformat(period)
    date_label = f"{day:%B} {day.day}, {day.year}"
    tree = html.fromstring(_download(BAC_LIQUIDITY_INDEX))
    for link in tree.xpath("//a[@href]"):
        url = link.get("href")
        location = urlsplit(url)
        if (location.scheme != "https" or location.hostname != "d1io3yog0oux5.cloudfront.net"
                or "/bankofamerica/" not in location.path
                or "liquidity" not in location.path.lower()
                or date_label not in link.text_content()):
            continue
        lines = _document_lines(_download(url))
        if not re.search(rf"quarter ended {re.escape(date_label)}", lines, re.IGNORECASE):
            continue
        ratio = _find(lines, rf"average daily U\.S\.\s+LCR was {PCT}\s*(?:percent|%)")
        if not ratio:
            ratio = _find(lines, rf"\bLCR was {PCT}\s*(?:percent|%)")
        if ratio and 50 <= ratio[0] <= 300:
            return {"lcr_percent": ratio[0], "lcr_requirement_percent": 100.0,
                    "liquidity_source": url}
    return {}


def fetch_bank_filings(ticker: str, as_of: str, *, include_supplemental: bool = False) -> tuple[dict, list[str]]:
    """Return the latest available regular SEC report and extraction notes."""
    cik = BANK_CIKS[ticker]
    submissions = json.loads(_download(f"https://data.sec.gov/submissions/CIK{cik:010d}.json"))
    entry = _latest(submissions, as_of)
    if not entry:
        return {}, ["SEC returned no eligible 10-Q or 10-K"]
    period = entry["reportDate"]
    if (date.fromisoformat(as_of) - date.fromisoformat(period)).days > 180:
        return {}, ["Latest eligible SEC filing is older than 180 days"]
    accession = entry["accessionNumber"]
    source = (f"https://www.sec.gov/Archives/edgar/data/{cik}/"
              f"{accession.replace('-', '')}/{entry['primaryDocument']}")
    annual = entry["form"] == "10-K"
    warnings = []
    retrieved_from = source
    try:
        metrics = _parse(ticker, _document_lines(_download(source)), annual)
    except (OSError, ParserError, PyPdfError):
        metrics = {}
    required = {"cet1_percent", "cet1_requirement_percent", "net_charge_off_percent", "rotce_percent"}
    if ticker != "BAC":
        required.add("lcr_percent")
    if not required.issubset(metrics):
        retrieved_from = _issuer_copy(ticker, entry)
        try:
            extra = _parse(ticker, _document_lines(_download(retrieved_from)), annual)
        except (OSError, ParserError, PyPdfError) as exc:
            warnings.append(f"Issuer filing copy unavailable: {exc}")
        else:
            if extra:
                metrics = {**extra, **metrics}
                warnings.append("Used the issuer-hosted copy of the SEC filing")
            else:
                warnings.append("No bank ratios could be parsed from the issuer filing copy")
                retrieved_from = source
    if ticker == "BAC" and include_supplemental and "lcr_percent" not in metrics:
        try:
            metrics.update(_bac_liquidity(period))
        except (OSError, ParserError, PyPdfError) as exc:
            warnings.append(f"BAC supplemental liquidity disclosure unavailable: {exc}")
    missing = [name for name in ("cet1_percent", "cet1_requirement_percent", "lcr_percent",
                                 "net_charge_off_percent", "rotce_percent") if name not in metrics]
    if missing:
        warnings.append("Recent filing metrics unavailable: " + ", ".join(missing))
    if not metrics:
        return {}, warnings
    basis = ("Firm-level standardized CET1, average liquidity coverage, and annualized "
             "net charge-off rate and return on tangible common equity (non-GAAP).")
    if ticker == "C" and "net_charge_off_percent" in metrics:
        basis += " Net charge-offs are calculated from firm-wide net credit losses and average loans."
    return {period: {**metrics, "source": source, "retrieved_from": retrieved_from,
                     "filed_on": entry["filingDate"], "form": entry["form"],
                     "basis": basis}}, warnings


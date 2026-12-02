"""Download annual revenue and net income from SEC company-facts XBRL data."""

from __future__ import annotations

import argparse
import csv
import json
import os
import ssl
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


COMPANIES: dict[str, dict[str, str]] = {
    "M": {"name": "Macy's, Inc.", "cik": "0000794367"},
    "DDS": {"name": "Dillard's, Inc.", "cik": "0000028917"},
    "KSS": {"name": "Kohl's Corporation", "cik": "0000885639"},
}

# Ordered from preferred broad-line concepts to legacy alternatives.
REVENUE_TAGS = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
    "Revenues",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueGoodsNet",
)
NET_INCOME_TAGS = ("NetIncomeLoss", "ProfitLoss")
ANNUAL_FORMS = {"10-K", "10-K/A"}
CSV_FIELDS = (
    "ticker",
    "company",
    "cik",
    "fiscal_year",
    "report_date",
    "latest_10k_filing_date",
    "latest_10k_accession",
    "filing_url",
    "revenue_usd",
    "revenue_tag",
    "revenue_filing_date",
    "revenue_accession",
    "net_income_usd",
    "net_income_tag",
    "net_income_filing_date",
    "net_income_accession",
    "status",
)


def _ssl_context() -> ssl.SSLContext:
    """Use Python's CA bundle, falling back to macOS's system CA bundle."""
    default_paths = ssl.get_default_verify_paths()
    if default_paths.cafile and Path(default_paths.cafile).is_file():
        return ssl.create_default_context()
    macos_bundle = Path("/etc/ssl/cert.pem")
    if sys.platform == "darwin" and macos_bundle.is_file():
        return ssl.create_default_context(cafile=str(macos_bundle))
    return ssl.create_default_context()


class SecClient:
    """Small SEC JSON client that identifies itself and spaces requests out."""

    def __init__(self, user_agent: str) -> None:
        self.user_agent = user_agent
        self.last_request_at = 0.0

    def get_json(self, url: str) -> dict[str, Any]:
        elapsed = time.monotonic() - self.last_request_at
        if elapsed < 0.12:
            time.sleep(0.12 - elapsed)
        request = Request(
            url,
            headers={
                "User-Agent": self.user_agent,
                "Accept": "application/json",
            },
        )
        try:
            with urlopen(request, timeout=30, context=_ssl_context()) as response:
                self.last_request_at = time.monotonic()
                return json.load(response)
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"SEC request failed for {url}: {exc}") from exc


def _year(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value).year
    except ValueError:
        return None


def _records_from_submissions(data: dict[str, Any]) -> list[dict[str, str]]:
    recent = data.get("filings", {}).get("recent", {})
    columns = ("form", "filingDate", "reportDate", "accessionNumber")
    records: list[dict[str, str]] = []
    for index, form in enumerate(recent.get("form", [])):
        record = {
            key: str(recent.get(key, [""] * (index + 1))[index] or "")
            for key in columns
        }
        if record["form"] in ANNUAL_FORMS and record["accessionNumber"]:
            records.append(record)
    return records


def _fiscal_years_by_accession(company_facts: dict[str, Any]) -> dict[str, int]:
    """Use XBRL's fiscal-year focus to label 10-K accessions when available."""
    counts: dict[str, dict[int, int]] = {}
    gaap_facts = company_facts.get("facts", {}).get("us-gaap", {})
    for tag in (*REVENUE_TAGS, *NET_INCOME_TAGS):
        for unit_facts in gaap_facts.get(tag, {}).get("units", {}).values():
            for fact in unit_facts:
                accession = fact.get("accn")
                fiscal_year = fact.get("fy")
                if (
                    accession
                    and fact.get("form") in ANNUAL_FORMS
                    and fact.get("fp") == "FY"
                    and isinstance(fiscal_year, int)
                ):
                    accession_counts = counts.setdefault(accession, {})
                    accession_counts[fiscal_year] = (
                        accession_counts.get(fiscal_year, 0) + 1
                    )
    return {
        accession: max(year_counts, key=lambda year: year_counts[year])
        for accession, year_counts in counts.items()
    }


def get_annual_filings(
    client: SecClient,
    cik: str,
    start_year: int,
    end_year: int,
    company_facts: dict[str, Any],
) -> dict[int, list[dict[str, str]]]:
    """Fetch eligible 10-K filings and group by XBRL fiscal-year focus."""
    submissions_url = f"https://data.sec.gov/submissions/CIK{cik}.json"
    submissions = client.get_json(submissions_url)
    records = _records_from_submissions(submissions)
    fiscal_years = _fiscal_years_by_accession(company_facts)

    # Older submission history is split into files once the recent list is full.
    for part in submissions.get("filings", {}).get("files", []):
        first = _year(part.get("filingFrom"))
        last = _year(part.get("filingTo"))
        if first is None or last is None or last < start_year or first > end_year + 1:
            continue
        history = client.get_json(
            f"https://data.sec.gov/submissions/{part['name']}"
        )
        records.extend(_records_from_submissions({"filings": {"recent": history}}))

    grouped: dict[int, dict[str, dict[str, str]]] = {}
    for record in records:
        fiscal_year = fiscal_years.get(record["accessionNumber"])
        if fiscal_year is None:
            fiscal_year = _year(record.get("reportDate"))
        if fiscal_year is None or not start_year <= fiscal_year <= end_year:
            continue
        grouped.setdefault(fiscal_year, {})[record["accessionNumber"]] = record

    return {
        fiscal_year: sorted(
            filings.values(), key=lambda item: (item["filingDate"], item["accessionNumber"]), reverse=True
        )
        for fiscal_year, filings in grouped.items()
    }


def _annual_fact(
    company_facts: dict[str, Any],
    tag: str,
    accession: str,
    report_date: str,
) -> int | float | None:
    """Return the USD duration fact for a 10-K accession and report date."""
    concept = company_facts.get("facts", {}).get("us-gaap", {}).get(tag, {})
    candidates: list[tuple[int, str, int | float]] = []
    for fact in concept.get("units", {}).get("USD", []):
        if fact.get("accn") != accession or fact.get("end") != report_date:
            continue
        if fact.get("form") not in ANNUAL_FORMS or not fact.get("start"):
            continue
        try:
            duration = (
                date.fromisoformat(report_date) - date.fromisoformat(fact["start"])
            ).days
            value = fact["val"]
        except (KeyError, TypeError, ValueError):
            continue
        # 52/53-week fiscal years are normally 364/371 days.
        if 330 <= duration <= 400 and isinstance(value, (int, float)):
            candidates.append((abs(duration - 365), fact.get("filed", ""), value))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[0][2]


def _latest_metric(
    company_facts: dict[str, Any],
    filings: list[dict[str, str]],
    tags: tuple[str, ...],
) -> tuple[int | float | None, str, str, str]:
    """Pick the preferred available tag from the latest eligible filing."""
    for filing in filings:
        report_date = filing.get("reportDate", "")
        accession = filing.get("accessionNumber", "")
        for tag in tags:
            value = _annual_fact(company_facts, tag, accession, report_date)
            if value is not None:
                return value, tag, filing.get("filingDate", ""), accession
    return None, "", "", ""


def filing_url(cik: str, accession: str) -> str:
    accession_path = accession.replace("-", "")
    return (
        f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
        f"{accession_path}/{accession}-index.htm"
    )


def collect_company(
    client: SecClient,
    ticker: str,
    company: dict[str, str],
    start_year: int,
    end_year: int,
) -> list[dict[str, Any]]:
    cik = company["cik"]
    facts_url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    company_facts = client.get_json(facts_url)
    filings_by_year = get_annual_filings(
        client, cik, start_year, end_year, company_facts
    )
    rows: list[dict[str, Any]] = []

    for fiscal_year in range(start_year, end_year + 1):
        filings = filings_by_year.get(fiscal_year, [])
        latest = filings[0] if filings else {}
        revenue, revenue_tag, revenue_date, revenue_accession = _latest_metric(
            company_facts, filings, REVENUE_TAGS
        )
        net_income, net_income_tag, net_income_date, net_income_accession = _latest_metric(
            company_facts, filings, NET_INCOME_TAGS
        )
        if not filings:
            status = "No eligible 10-K found"
        elif revenue is None and net_income is None:
            status = "No matching annual USD facts found"
        elif revenue is None or net_income is None:
            status = "One or more metrics missing"
        else:
            status = "OK"

        rows.append(
            {
                "ticker": ticker,
                "company": company["name"],
                "cik": cik,
                "fiscal_year": fiscal_year,
                "report_date": latest.get("reportDate", ""),
                "latest_10k_filing_date": latest.get("filingDate", ""),
                "latest_10k_accession": latest.get("accessionNumber", ""),
                "filing_url": filing_url(cik, latest["accessionNumber"])
                if latest
                else "",
                "revenue_usd": revenue if revenue is not None else "",
                "revenue_tag": revenue_tag,
                "revenue_filing_date": revenue_date,
                "revenue_accession": revenue_accession,
                "net_income_usd": net_income if net_income is not None else "",
                "net_income_tag": net_income_tag,
                "net_income_filing_date": net_income_date,
                "net_income_accession": net_income_accession,
                "status": status,
            }
        )
    return rows


def write_csv(rows: list[dict[str, Any]], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Pull annual revenue and net income for selected retailers from SEC XBRL."
    )
    parser.add_argument("--start-year", type=int, default=2020)
    parser.add_argument("--end-year", type=int, default=2025)
    parser.add_argument(
        "--tickers",
        nargs="+",
        choices=sorted(COMPANIES),
        default=["M", "DDS", "KSS"],
        help="Ticker symbols to collect (default: M DDS KSS).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("retail_financials_2020_2025.csv"),
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.start_year > args.end_year:
        print("--start-year must be less than or equal to --end-year", file=sys.stderr)
        return 2
    user_agent = os.environ.get("SEC_USER_AGENT", "").strip()
    if not user_agent or "@" not in user_agent:
        print(
            "Set SEC_USER_AGENT to a descriptive value containing a contact email "
            "(for example: 'AC547 research analyst name@example.edu').",
            file=sys.stderr,
        )
        return 2

    client = SecClient(user_agent)
    rows: list[dict[str, Any]] = []
    try:
        for ticker in args.tickers:
            company = COMPANIES[ticker]
            print(f"Fetching {ticker} (CIK {company['cik']})...", file=sys.stderr)
            rows.extend(
                collect_company(
                    client, ticker, company, args.start_year, args.end_year
                )
            )
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    write_csv(rows, args.output)
    print(f"Wrote {len(rows)} company-year rows to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
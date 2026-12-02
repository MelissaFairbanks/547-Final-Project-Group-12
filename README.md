# Retailer SEC XBRL annual financials

This script pulls annual revenue and net income for Macy's (M), Dillard's (DDS),
and Kohl's (KSS) from SEC EDGAR's company-facts XBRL API. The default period is
fiscal years ending in 2020–2025. It writes one CSV row per company and fiscal
year, including the selected XBRL tags, filing accessions, filing dates, and SEC
filing URL for review.

## Run

1. Use Python 3.10 or later; the script uses only the standard library.
2. Set `SEC_USER_AGENT` to a descriptive application identifier and a contact
   email, as required for responsible SEC API access. Keep the address in your
   local environment rather than committing it to the project.
3. Run `python edgar_retail_xbrl.py` from this folder.

The output defaults to `retail_financials_2020_2025.csv`. To change the output
file or ticker subset, use `--output PATH` or `--tickers M DDS KSS`. The supported
tickers are `M`, `DDS`, and `KSS`.

## Selection and limitations

- Annual filings are `10-K` and `10-K/A`; fiscal year uses the XBRL `fy` fiscal-
  year focus when available (important for retailers whose fiscal year ends in
  late January or early February), with the report-date year as a fallback.
- Revenue uses an ordered set of standard US-GAAP tags. Net income uses
  `NetIncomeLoss`, then `ProfitLoss`. Values are limited to USD facts from the
  selected filing accession and annual duration contexts of 330–400 days, which
  accommodates 52/53-week retail fiscal years.
- For each fiscal year and metric, the script chooses the newest eligible 10-K
  accession containing a matching fact, falling back to an earlier 10-K/A or
  10-K when a later amendment does not carry that fact. It does not substitute
  comparative values from a later fiscal year's filing. The metric-specific
  accession columns disclose the source used.
- Company-facts contains standardized, entity-wide facts. Company-specific
  extension tags are intentionally not used; a missing metric is left blank and
  identified in `status` rather than inferred from a similar-looking fact.
- Review the tag, accession, and filing URL columns before analysis. SEC XBRL
  tags and presentation can vary, and this extraction is not accounting advice.

## Data source

SEC EDGAR APIs: <https://www.sec.gov/search-filings/edgar-application-programming-interfaces>
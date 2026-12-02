import unittest

from edgar_retail_xbrl import _annual_fact, _fiscal_years_by_accession


class AnnualFactTests(unittest.TestCase):
    def setUp(self) -> None:
        self.facts = {
            "facts": {
                "us-gaap": {
                    "NetIncomeLoss": {
                        "units": {
                            "USD": [
                                {
                                    "accn": "annual-accession",
                                    "form": "10-K",
                                    "start": "2022-01-30",
                                    "end": "2023-02-04",
                                    "filed": "2023-03-15",
                                    "val": 125000000,
                                },
                                {
                                    "accn": "quarter-accession",
                                    "form": "10-Q",
                                    "start": "2022-10-30",
                                    "end": "2023-01-28",
                                    "filed": "2023-03-15",
                                    "val": 8000000,
                                },
                                {
                                    "accn": "annual-accession",
                                    "form": "10-K",
                                    "start": "2022-01-30",
                                    "end": "2023-02-04",
                                    "filed": "2023-03-15",
                                    "val": 125000000,
                                },
                            ]
                        }
                    }
                }
            }
        }

    def test_selects_annual_usd_fact_for_accession(self) -> None:
        self.assertEqual(
            _annual_fact(
                self.facts,
                "NetIncomeLoss",
                "annual-accession",
                "2023-02-04",
            ),
            125000000,
        )

    def test_rejects_fact_from_another_filing(self) -> None:
        self.assertIsNone(
            _annual_fact(
                self.facts,
                "NetIncomeLoss",
                "different-accession",
                "2023-02-04",
            )
        )

    def test_rejects_quarterly_fact(self) -> None:
        self.assertIsNone(
            _annual_fact(
                self.facts,
                "NetIncomeLoss",
                "quarter-accession",
                "2023-01-28",
            )
        )

    def test_uses_xbrl_fiscal_year_not_report_date_year(self) -> None:
        self.facts["facts"]["us-gaap"]["NetIncomeLoss"]["units"]["USD"][0][
            "fy"
        ] = 2022
        self.facts["facts"]["us-gaap"]["NetIncomeLoss"]["units"]["USD"][0][
            "fp"
        ] = "FY"
        self.assertEqual(
            _fiscal_years_by_accession(self.facts), {"annual-accession": 2022}
        )


if __name__ == "__main__":
    unittest.main()
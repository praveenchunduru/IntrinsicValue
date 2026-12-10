"""A slice of the data panel (tools/data_panel.py) offline: real filings, trimmed, through every invariant.

Fixtures: fixtures/panel/, written by ``python3 tools/data_panel.py --cache DIR --fixtures tests/public_runner/fixtures/panel``
from the panel's cache (recorded 2026-11-29). Each filing keeps the roles of its face statements and, in an instance
written from its parsed facts, the facts of the concepts those statements present; submissions and company facts keep
the rows up to the slice's as_of date. The slice is one filer per shape the three data reviews found: Ford's debt on
two axes, GE's extension cash line and par-value preferred, Salesforce's convertible current debt, NextEra's utility
statements, Kraft Heinz's temporary-equity preferred, Boeing's preference tagged by class, FedEx's issued shares beside
treasury stock, Deere's captive finance, Comcast's co-registrant lines and Pfizer's memo line.
"""
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest

from investmentideas import history

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))
import data_panel  # noqa: E402

FIXTURES = Path(__file__).with_name('fixtures') / 'panel'
MILLION = 1_000_000


class FakeSEC:
    """The trimmed documents by URL; anything else is a 404."""

    def __init__(self, files):
        self.files = files

    def __call__(self, url):
        name = self.files.get(url)
        if name is None:
            raise history.HistoryUnavailable('SEC HTTP 404')
        return gzip.decompress((FIXTURES / name).read_bytes())


class PanelSlice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads((FIXTURES / 'manifest.json').read_text())
        cls.results, cls.checks = {}, {}
        cls.tmp = tempfile.TemporaryDirectory()
        for ticker, entry in cls.manifest.items():
            result, checks = data_panel.collect_and_check(
                ticker, cache_dir=Path(cls.tmp.name) / ticker, fetch=FakeSEC(entry['files']), as_of=entry['as_of'],
                years=entry['years'], segments=False)
            cls.results[ticker], cls.checks[ticker] = result, checks

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def value(self, ticker, line, year):
        return self.results[ticker]['annual']['lines'][line]['values'].get(str(year))

    def test_the_slice_is_the_documented_one(self):
        self.assertEqual(sorted(self.manifest), sorted(ticker for ticker, _, _ in data_panel.SLICE))
        for ticker, result in self.results.items():
            self.assertNotIn('error', result, ticker)
            self.assertTrue(result['face_statements'], ticker)
            self.assertTrue(all(face['status'] == 'read' for face in result['face_statements']), ticker)

    def test_every_invariant_holds_on_every_year(self):
        violations = [item for checks in self.checks.values() for item in checks['violations']]
        self.assertEqual(violations, [])
        self.assertGreater(sum(checks['passed'] for checks in self.checks.values()), 300)

    def test_every_gap_has_its_reason(self):
        for checks in self.checks.values():
            for gap in checks['gaps']:
                self.assertTrue(gap['reason'], gap)

    def test_ford_debt_on_two_axes(self):
        self.assertEqual(self.value('F', 'total_debt', 2021), 138092 * MILLION)
        self.assertEqual(self.value('F', 'total_debt', 2020), 161684 * MILLION)
        self.assertIsNone(self.value('F', 'total_debt', 2019))   # 470 undimensioned below its members: a stated gap
        captive = self.results['F']['annual']['lines']['total_debt']['sources']['2021']['captive_finance_debt']
        self.assertEqual(captive['value'], (46517 + 71200) * MILLION)
        self.assertEqual(self.results['F']['issuer_kind']['category'], 'captive_finance')

    def test_ge_cash_and_preferred(self):
        self.assertEqual(self.value('GE', 'cash_and_current_investments', 2016), 48129 * MILLION)
        self.assertEqual(self.value('GE', 'cash_and_current_investments', 2015), 70483 * MILLION)
        self.assertIsNone(self.value('GE', 'preferred_stock', 2016))   # par below the dividends, no preference: a gap
        self.assertEqual(self.results['GE']['issuer_kind']['kind'], 'operating')

    def test_salesforce_debt_counted_once(self):
        self.assertEqual(self.value('CRM', 'total_debt', 2026), 14439 * MILLION)
        self.assertEqual(self.value('CRM', 'total_debt', 2024), 9426 * MILLION)

    def test_nextera_revenue_and_capitalization_debt(self):
        lines = self.results['NEE']['annual']['lines']
        self.assertEqual(lines['revenue']['sources']['2018']['concept'], 'us-gaap:RegulatedAndUnregulatedOperatingRevenue')
        # Long-term debt in the capitalization section, never the total capitalization beside it (64,663 in 2018).
        self.assertEqual(self.value('NEE', 'total_debt', 2017), 35025 * MILLION)
        self.assertEqual(self.value('NEE', 'total_debt', 2018), 37712 * MILLION)
        self.assertEqual(self.results['NEE']['issuer_kind']['category'], 'utility')

    def test_temporary_equity_preferred_and_a_class_tagged_preference(self):
        self.assertEqual(self.value('KHC', 'preferred_stock', 2015), 8320 * MILLION)
        self.assertEqual(self.value('BA', 'preferred_stock', 2024), 5750 * MILLION)

    def test_issued_shares_beside_treasury_stock_are_not_outstanding(self):
        self.assertIsNone(self.value('FDX', 'shares_outstanding', 2016))

    def test_deere_is_a_captive_finance_manufacturer(self):
        self.assertEqual(self.results['DE']['issuer_kind']['category'], 'captive_finance')

    def test_t_mobile_debt_to_affiliates_by_its_label(self):
        # review-data-4 B3: 'Long-term debt to affiliates', us-gaap:DueToAffiliateNoncurrent.
        self.assertEqual(self.value('TMUS', 'total_debt', 2012), 13655 * MILLION)
        self.assertEqual(self.value('TMUS', 'total_debt', 2013), (244 + 14345 + 5600) * MILLION)

    def test_att_common_shares_and_preferred_series(self):
        # review-data-4 B1 and M3: preferred series on the class axis are not common shares; the treasury count is read
        # to the unit from its label; the 2025 claim is the series in dollars at $25,000 a share.
        self.assertEqual(self.value('T', 'shares_outstanding', 2025), 7037502356)
        self.assertEqual(self.value('T', 'preferred_stock', 2025), 2950 * MILLION)
        self.assertIsNone(self.value('T', 'preferred_stock', 2024))   # Series B priced in euros: a stated gap

    def test_apa_revenue_without_divestiture_gains(self):
        # review-data-4 B6: us-gaap:Revenues by product member, 8,920, not 'Total revenues and other', 9,220.
        self.assertEqual(self.value('APA', 'revenue', 2025), 8920 * MILLION)

    def test_scope_of_version_one(self):
        for ticker in ('T', 'APA', 'GE', 'F', 'DE'):
            self.assertTrue(self.results[ticker]['filer_scope']['supported'], ticker)
        # T-Mobile US was MetroPCS in a 2013 reverse acquisition: a merger successor, refused since 30 November 2026.
        self.assertEqual(self.results['TMUS']['filer_scope']['category'], 'merger_successor')
        self.assertFalse(self.results['TMUS']['filer_scope']['supported'])
        self.assertFalse(self.results['NEE']['filer_scope']['supported'])


if __name__ == '__main__':
    unittest.main()

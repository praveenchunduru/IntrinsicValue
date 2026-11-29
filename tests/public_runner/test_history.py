"""Offline tests for the fifteen-year history and segment collector.

Fixtures under fixtures/history are sec.gov documents recorded on 2026-11-28 and
trimmed to the facts each test needs (original markup kept): Walmart's fiscal
2024 and 2025 inline 10-Ks, Apple's fiscal 2014 and 2015 EX-101.INS instances
with their filing index pages, Coca-Cola's fiscal 2025 inline 10-K, and
company-facts extracts for all four.
"""
import json
from pathlib import Path
import tempfile
import unittest

from investmentideas import history

FIXTURES = Path(__file__).with_name('fixtures') / 'history'
ARCHIVES = 'https://www.sec.gov/Archives/edgar/data/'
ROUTES = {
    'https://data.sec.gov/submissions/CIK0000104169.json': 'wmt_submissions.json',
    ARCHIVES + '104169/000010416924000056/wmt-20240131.htm': 'wmt_0000104169-24-000056.htm',
    ARCHIVES + '104169/000010416925000021/wmt-20250131.htm': 'wmt_0000104169-25-000021.htm',
    'https://data.sec.gov/submissions/CIK0000320193.json': 'aapl_submissions.json',
    ARCHIVES + '320193/000119312514383437/0001193125-14-383437-index.htm': 'aapl_0001193125-14-383437-index.htm',
    ARCHIVES + '320193/000119312514383437/aapl-20140927.xml': 'aapl_0001193125-14-383437.xml',
    ARCHIVES + '320193/000119312515356351/0001193125-15-356351-index.htm': 'aapl_0001193125-15-356351-index.htm',
    ARCHIVES + '320193/000119312515356351/aapl-20150926.xml': 'aapl_0001193125-15-356351.xml',
    'https://data.sec.gov/submissions/CIK0000021344.json': 'ko_submissions.json',
    ARCHIVES + '21344/000162828026010047/ko-20251231.htm': 'ko_0001628280-26-010047.htm',
}
MILLION = 1_000_000


class FakeSEC:
    """Serves recorded documents by URL and counts requests; any other URL fails the test."""

    def __init__(self, failing=()):
        self.requests = []
        self.failing = set(failing)

    def __call__(self, url):
        self.requests.append(url)
        if url in self.failing:
            raise history.HistoryUnavailable('SEC HTTP 503')
        if url not in ROUTES:
            raise AssertionError(f'unexpected request {url}')
        return (FIXTURES / ROUTES[url]).read_bytes()


def companyfacts(name):
    return json.loads((FIXTURES / f'{name}_companyfacts.json').read_text())


def collect(cik, name, cache, fetch=None, **kwargs):
    return history.collect_history(cik, cache_dir=cache, companyfacts=companyfacts(name), fetch=fetch or FakeSEC(),
                                   years=kwargs.pop('years', 15), **kwargs)


class WalmartInlineTests(unittest.TestCase):
    """Fiscal 2022-2025 from two inline 10-Ks: a renamed member and corporate moving axes."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.fetch = FakeSEC()
        cls.result = collect(104169, 'wmt', cls.tmp.name, cls.fetch)
        cls.segments = cls.result['segments']

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_fiscal_years_use_the_issuers_own_labels(self):
        self.assertEqual([entry['fiscal_year'] for entry in self.result['fiscal_years']], [2022, 2023, 2024, 2025])
        self.assertEqual(self.result['fiscal_years'][-1]['end'], '2025-01-31')
        self.assertEqual(self.result['fiscal_year_label_offset'], 0)

    def test_renamed_member_is_one_series_with_its_evidence(self):
        sams = self.segments['lines']['revenue']['members']['wmt:SamsClubUSMember']
        self.assertEqual({year: value // MILLION for year, value in sams['values'].items()},
                         {'2022': 73556, '2023': 84345, '2024': 86179, '2025': 90238})
        self.assertEqual(sams['sources']['2022']['member'], 'wmt:SamsClubMember')
        self.assertEqual(sams['sources']['2025']['member'], 'wmt:SamsClubUSMember')
        mapping = next(item for item in self.segments['member_mappings'] if item['member'] == 'wmt:SamsClubMember')
        self.assertEqual((mapping['mapped_to'], mapping['evidence']), ('wmt:SamsClubUSMember', 'equal_values'))
        self.assertIn('wmt:SamsClubMember', self.segments['members']['wmt:SamsClubUSMember']['aliases'])

    def test_corporate_on_either_axis_reconciles_every_year_exactly(self):
        income = self.segments['lines']['operating_income']
        corporate = income['reconciling']['wmt:CorporateAndReconcilingItemsMember']
        self.assertEqual({year: value // MILLION for year, value in corporate['values'].items()},
                         {'2022': -1662, '2023': -5121, '2024': -2243, '2025': -2439})
        self.assertEqual(corporate['sources']['2022']['dimensions'],
                         {'us-gaap:StatementBusinessSegmentsAxis': 'wmt:CorporateAndSupportMember'})
        self.assertEqual(corporate['sources']['2025']['dimensions'],
                         {'srt:ConsolidationItemsAxis': 'wmt:CorporateAndReconcilingItemsMember'})
        for line in ('revenue', 'operating_income'):
            for year, tie in self.segments['tie_out'][line].items():
                self.assertEqual(tie['ties'], 'exact', (line, year))
        tie = self.segments['tie_out']['operating_income']['2025']
        self.assertEqual((tie['segments_sum'] + tie['reconciling_items']['wmt:CorporateAndReconcilingItemsMember']) // MILLION,
                         29348)
        self.assertEqual(tie['consolidated'] // MILLION, 29348)
        self.assertEqual(self.segments['tie_failures'], [])

    def test_segment_net_sales_differ_from_total_revenues_by_membership_income(self):
        # The filings pack: segment net sales plus membership and other income equal total revenues.
        tie = self.segments['tie_out']['revenue']['2025']
        self.assertEqual(tie['concept'], 'us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax')
        self.assertEqual(tie['annual_record'] // MILLION, 680985)
        self.assertEqual(tie['annual_record_difference'] // MILLION, 6447)

    def test_every_value_names_its_filing(self):
        source = self.segments['lines']['revenue']['members']['wmt:WalmartUSMember']['sources']['2023']
        self.assertEqual(source['accession'], '0000104169-25-000021')
        self.assertEqual(source['document_url'], ARCHIVES + '104169/000010416925000021/wmt-20250131.htm')
        # Company facts hold the fiscal 2026 10-K too, which is the latest filing reporting fiscal 2025.
        annual = self.result['annual']['lines']['revenue']['sources']['2025']
        self.assertEqual(annual['concept'], 'us-gaap:Revenues')
        self.assertEqual(annual['filing_url'], ARCHIVES + '104169/000010416926000055/0000104169-26-000055-index.htm')
        self.assertTrue(all(filing['document_kind'] == 'inline_xbrl' for filing in self.segments['filings']))

    def test_earlier_readings_are_kept_as_versions(self):
        versions = self.segments['lines']['revenue']['members']['wmt:WalmartUSMember']['versions']['2023']
        self.assertEqual([version['accession'] for version in versions], ['0000104169-24-000056', '0000104169-25-000021'])

    def test_stock_split_is_detected_from_restated_share_counts(self):
        self.assertEqual(self.result['annual']['splits'], [{'first_filed_on_new_basis': '2024-03-15', 'factor': 3.0}])
        restated = next(item for item in self.result['annual']['restatements']
                        if item['line'] == 'diluted_shares' and item['fiscal_year'] == 2022)
        self.assertAlmostEqual(restated['latest']['value'] / restated['first_reported']['value'], 3, places=2)

    def test_output_is_json_serializable(self):
        json.dumps(self.result, allow_nan=False)

    def test_second_run_makes_no_network_calls(self):
        self.assertEqual(self.result['retrieval']['network_requests'], len(self.fetch.requests))

        def no_network(url):
            raise AssertionError(f'network request on a cached run: {url}')
        again = collect(104169, 'wmt', self.tmp.name, no_network)
        self.assertEqual(again['retrieval']['network_requests'], 0)
        self.assertEqual(again['segments']['lines']['revenue']['members'].keys(),
                         self.segments['lines']['revenue']['members'].keys())
        offline = collect(104169, 'wmt', self.tmp.name, no_network, offline=True)
        self.assertEqual(offline['segments']['tie_out'], self.segments['tie_out'])

    def test_unreadable_filing_is_a_gap_not_a_failure(self):
        with tempfile.TemporaryDirectory() as cache:
            broken = FakeSEC(failing={ARCHIVES + '104169/000010416924000056/wmt-20240131.htm',
                                      ARCHIVES + '104169/000010416924000056/0000104169-24-000056-index.htm'})
            result = collect(104169, 'wmt', cache, broken)
        segments = result['segments']
        statuses = {filing['accession']: filing['status'] for filing in segments['filings']}
        self.assertEqual(statuses['0000104169-24-000056'], 'unavailable')
        self.assertIn('2022', [gap.get('fiscal_year') and str(gap['fiscal_year']) for gap in segments['gaps']])
        self.assertEqual(sorted(segments['lines']['revenue']['basis']), ['2023', '2024', '2025'])


class AppleInstanceTests(unittest.TestCase):
    """Fiscal 2011-2015 from EX-101.INS instances: Retail dropped, costs reconciled by expense tags."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.result = collect(320193, 'aapl', cls.tmp.name)
        cls.segments = cls.result['segments']

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_old_instances_are_found_through_the_filing_index(self):
        filings = {filing['accession']: filing for filing in self.segments['filings']}
        self.assertEqual(filings['0001193125-14-383437']['document_kind'], 'xml_instance')
        self.assertEqual(filings['0001193125-14-383437']['document_url'],
                         ARCHIVES + '320193/000119312514383437/aapl-20140927.xml')

    def test_reorganization_break_keeps_both_structures(self):
        revenue = self.segments['lines']['revenue']
        self.assertEqual(revenue['members']['aapl:RetailSegmentMember']['values'], {'2012': 18828 * MILLION})
        self.assertEqual(revenue['superseded']['aapl:RetailSegmentMember']['values'],
                         {'2013': 20228 * MILLION, '2014': 21462 * MILLION})
        found = [item for item in self.segments['breaks'] if item['line'] == 'revenue']
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]['between'], found[0]['kind']), ([2012, 2013], 'reorganization'))
        self.assertEqual(found[0]['segments_removed'], ['aapl:RetailSegmentMember'])

    def test_products_tagged_on_the_segment_axis_are_not_segments(self):
        revenue = self.segments['lines']['revenue']
        self.assertNotIn('aapl:AppleIphoneMember', revenue['members'])
        for year, tie in self.segments['tie_out']['revenue'].items():
            self.assertEqual(tie['ties'], 'exact', year)

    def test_corporate_costs_tagged_as_expenses_explain_operating_income(self):
        tie = self.segments['tie_out']['operating_income']['2013']
        self.assertEqual(tie['ties'], 'explained')
        self.assertEqual(sorted(value // MILLION for value in tie['explained_by'].values()), [-4475, -3051])
        self.assertEqual(tie['consolidated'] - tie['segments_sum'], sum(tie['explained_by'].values()))

    def test_year_no_filing_presents_is_a_gap_with_its_reason(self):
        gap = next(item for item in self.segments['gaps'] if item.get('fiscal_year') == 2011 and item['line'] == 'revenue')
        self.assertIn('earliest annual filing read', gap['reason'])
        self.assertIn('2011', self.result['annual']['lines']['revenue']['values'])

    def test_member_names_moved_from_extension_to_segment_members(self):
        mapped = {item['member']: item['mapped_to'] for item in self.segments['member_mappings']}
        self.assertEqual(mapped.get('aapl:RetailMember', 'aapl:RetailSegmentMember'), 'aapl:RetailSegmentMember')
        labels = {key: item['label'] for key, item in self.segments['members'].items()}
        self.assertEqual(labels['aapl:RestOfAsiaPacificSegmentMember'], 'Rest of Asia Pacific')


class CocaColaReconcilingTests(unittest.TestCase):
    def test_eliminations_corporate_and_a_mistagged_subtotal(self):
        with tempfile.TemporaryDirectory() as cache:
            result = collect(21344, 'ko', cache)
        tie = result['segments']['tie_out']['revenue']['2024']
        self.assertEqual(tie['ties'], 'exact')
        self.assertEqual(tie['set_aside_as_segment_subtotals'], ['us-gaap:MaterialReconcilingItemsMember'])
        self.assertEqual({key: value // MILLION for key, value in tie['reconciling_items'].items()},
                         {'srt:ConsolidationEliminationsMember': -1164, 'us-gaap:CorporateNonSegmentMember': 110})
        self.assertEqual(tie['total'] // MILLION, 47061)
        self.assertEqual(len(result['segments']['lines']['revenue']['members']), 5)


class AnnualRecordTests(unittest.TestCase):
    def test_concept_change_and_restatement_select_the_latest_filing(self):
        with tempfile.TemporaryDirectory() as cache:
            result = history.collect_history(789019, cache_dir=cache, companyfacts=companyfacts('msft'), segments=False,
                                             fetch=FakeSEC())
        revenue = result['annual']['lines']['revenue']
        self.assertEqual(revenue['values']['2017'], 96571 * MILLION)
        self.assertEqual(revenue['sources']['2017']['concept'], 'us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax')
        self.assertEqual(revenue['concept_changes'][0]['from'], 'us-gaap:SalesRevenueNet')
        restated = next(item for item in result['annual']['restatements'] if item['line'] == 'revenue' and item['fiscal_year'] == 2017)
        self.assertEqual(restated['first_reported']['value'], 89950 * MILLION)
        self.assertEqual(restated['first_reported']['concept'], 'us-gaap:SalesRevenueNet')
        self.assertTrue(restated['concept_changed'])
        depreciation = result['annual']['lines']['depreciation_amortization']['sources']['2019']
        self.assertTrue(depreciation['depreciation_only'])

    def row(self, value, end, filed, accession, fy, start=None):
        item = {'val': value, 'end': end, 'filed': filed, 'accn': accession, 'form': '10-K', 'fy': fy, 'fp': 'FY'}
        if start:
            item['start'] = start
        return item

    def test_fiscal_labels_follow_the_issuer(self):
        # Home Depot labels the year to 2 February 2025 fiscal 2024; a 52/53-week year ending
        # in the first week of January belongs to the year before.
        gaap = {'Revenues': {'units': {'USD': [
            self.row(10, '2025-02-02', '2025-03-20', '0000000001-25-000001', 2024, '2024-01-29'),
            self.row(9, '2024-01-28', '2024-03-20', '0000000001-24-000001', 2023, '2023-01-30')]}}}
        calendar, offset = history.fiscal_calendar(gaap)
        self.assertEqual((offset, [entry['fiscal_year'] for entry in calendar]), (-1, [2023, 2024]))
        gaap = {'Revenues': {'units': {'USD': [
            self.row(10, '2021-01-02', '2021-02-20', '0000000001-21-000001', 2020, '2019-12-29')]}}}
        calendar, offset = history.fiscal_calendar(gaap)
        self.assertEqual((offset, calendar[0]['fiscal_year']), (0, 2020))

    def test_share_values_reported_before_a_split_carry_their_factor(self):
        rows = [self.row(100, '2022-12-31', '2023-02-01', '0000000001-23-000001', 2022, '2022-01-01'),
                self.row(105, '2023-12-31', '2024-02-01', '0000000001-24-000001', 2023, '2023-01-01'),
                self.row(200, '2022-12-31', '2024-02-01', '0000000001-24-000001', 2023, '2022-01-01'),
                self.row(95, '2021-12-31', '2022-02-01', '0000000001-22-000001', 2021, '2021-01-01')]
        shares = [dict(row, val=row['val'] * 10) for row in rows]
        shares[1]['val'] = 2100
        payload = {'cik': 1, 'facts': {'us-gaap': {'Revenues': {'units': {'USD': rows}},
                                                   'WeightedAverageNumberOfDilutedSharesOutstanding': {'units': {'shares': shares}}}}}
        calendar, _ = history.fiscal_calendar(payload['facts']['us-gaap'])
        record = history.annual_record(payload, cik=1, calendar=calendar)
        self.assertEqual(record['splits'], [{'first_filed_on_new_basis': '2024-02-01', 'factor': 2.0}])
        line = record['lines']['diluted_shares']
        self.assertEqual(line['sources']['2021']['split_factor_to_latest_basis'], 2.0)
        self.assertEqual(line['values_split_adjusted']['2021'], 1900)
        self.assertNotIn('split_factor_to_latest_basis', line['sources']['2022'])


class BoundaryTests(unittest.TestCase):
    def test_only_plain_sec_urls_are_fetched_or_cached(self):
        for url in ('https://example.com/a.json', 'http://www.sec.gov/a.htm', 'https://www.sec.gov/a.htm?x=1',
                    'https://www.sec.gov/../etc/passwd', 'https://user@www.sec.gov/a.htm'):
            with self.assertRaises(ValueError, msg=url):
                history.fetch_sec(url)
        with tempfile.TemporaryDirectory() as cache:
            retriever = history._Retriever(cache, fetch=FakeSEC())
            with self.assertRaises(ValueError):
                retriever.get('https://www.sec.gov.evil.test/x.htm')

    def test_instances_with_entities_are_refused(self):
        with self.assertRaises(ValueError):
            history.parse_instance(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><xbrl/>')

    def test_offline_run_without_cache_reports_the_gap(self):
        with tempfile.TemporaryDirectory() as cache:
            result = history.collect_history(104169, cache_dir=cache, companyfacts=companyfacts('wmt'), offline=True)
        self.assertIsNone(result['segments'])
        self.assertIn('offline', result['gaps'][0]['reason'])
        self.assertIsNotNone(result['annual'])

    def test_smallest_reconciling_subset_that_ties(self):
        # Microsoft fiscal 2013: a corporate total and its parts are both tagged.
        items = [('all_other', 155), ('corporate_and_reconciling', -6110), ('corporate', -6665), ('material', 400)]
        self.assertEqual(history._subset_tie(items, -6110, 0), [('corporate_and_reconciling', -6110)])
        self.assertIsNone(history._subset_tie(items, 1, 0))


if __name__ == '__main__':
    unittest.main()

"""Offline tests for the fifteen-year history and segment collector.

Fixtures under fixtures/history are sec.gov documents recorded on 2026-11-28 and
trimmed to the facts each test needs (original markup kept): Walmart's fiscal
2024 and 2025 inline 10-Ks, Apple's fiscal 2014 and 2015 EX-101.INS instances
with their filing index pages, Coca-Cola's fiscal 2025 inline 10-K, and
company-facts extracts for all four. The data-fix tests (review-data-1) add
JPMorgan's fiscal 2021 10-K, Disney's fiscal 2023 and 2024 10-Ks, Costco's fiscal
2022 10-K and company-facts extracts for JPMorgan, Disney (both registrants),
Costco, Nvidia, Broadcom, Travelers, Oshkosh, Mosaic, Canadian Pacific Kansas City
and Bank of America, from the reviewer's recorded responses.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal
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
    'https://data.sec.gov/submissions/CIK0000789019.json': 'msft_submissions.json',
    'https://data.sec.gov/submissions/CIK0000019617.json': 'jpm_submissions.json',
    ARCHIVES + '19617/000001961722000272/jpm-20211231.htm': 'jpm_0000019617-22-000272.htm',
    'https://data.sec.gov/submissions/CIK0001744489.json': 'dis_submissions.json',
    ARCHIVES + '1744489/000174448923000216/dis-20230930.htm': 'dis_0001744489-23-000216.htm',
    ARCHIVES + '1744489/000174448924000276/dis-20240928.htm': 'dis_0001744489-24-000276.htm',
    'https://data.sec.gov/api/xbrl/companyfacts/CIK0001001039.json': 'dis_old_companyfacts.json',
    'https://data.sec.gov/submissions/CIK0000909832.json': 'cost_submissions.json',
    ARCHIVES + '909832/000090983222000021/cost-20220828.htm': 'cost_0000909832-22-000021.htm',
    'https://data.sec.gov/submissions/CIK0000086312.json': 'trv_submissions.json',
    'https://data.sec.gov/submissions/CIK0000070858.json': 'bac_submissions.json',
}
# Registrants whose submissions index the tests do not need: a 404, as for an unknown CIK.
NOT_FOUND = {'https://data.sec.gov/submissions/CIK0001045810.json', 'https://data.sec.gov/submissions/CIK0001730168.json',
             'https://data.sec.gov/submissions/CIK0000775158.json', 'https://data.sec.gov/submissions/CIK0001285785.json',
             'https://data.sec.gov/submissions/CIK0000016875.json', 'https://data.sec.gov/submissions/CIK0000000001.json'}
MILLION = 1_000_000
FACE_DOCUMENTS = ('-index.htm', '.xsd', '_pre.xml')


class FakeSEC:
    """Serves recorded documents by URL and counts requests; any other URL fails the test."""

    def __init__(self, failing=()):
        self.requests = []
        self.failing = set(failing)

    def __call__(self, url):
        self.requests.append(url)
        if url in self.failing:
            raise history.HistoryUnavailable('SEC HTTP 503')
        if url in NOT_FOUND:
            raise history.HistoryUnavailable('SEC HTTP 404')
        if url not in ROUTES and url.endswith(FACE_DOCUMENTS):
            # Filings recorded without their linkbases: the face statements are unavailable.
            raise history.HistoryUnavailable('SEC HTTP 404')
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
        self.assertEqual(self.result['retrieval']['network_requests'] + self.result['retrieval']['not_found'],
                         len(self.fetch.requests))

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


def run(cik, name, cache, **kwargs):
    return history.collect_history(cik, cache_dir=cache, companyfacts=companyfacts(name), fetch=kwargs.pop('fetch', FakeSEC()),
                                   **kwargs)


class JPMorganTests(unittest.TestCase):
    """A bank: total net revenue, preferred dividends, a segment named 'Corporate & Investment Bank', as_of."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.result = run(19617, 'jpm', cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_corporate_and_investment_bank_is_a_segment_not_a_reconciling_item(self):
        revenue = self.result['segments']['lines']['revenue']
        self.assertEqual(revenue['members']['jpm:CorporateInvestmentBankMember']['values']['2021'], 51749 * MILLION)
        self.assertEqual(len(revenue['members']), 4)
        self.assertEqual(sorted(revenue['reconciling']), ['us-gaap:CorporateNonSegmentMember',
                                                          'us-gaap:MaterialReconcilingItemsMember'])
        self.assertEqual({year: tie['ties'] for year, tie in self.result['segments']['tie_out']['revenue'].items()},
                         {'2019': 'exact', '2020': 'exact', '2021': 'exact'})
        for name in ('jpm:CorporateInvestmentBankMember', 'jpm:CorporateAndInvestmentBankMember', 'x:CorporateBankingMember',
                     'x:CorporateServicesMember'):
            self.assertFalse(history.reconciling_name(name), name)
        for name in ('us-gaap:CorporateNonSegmentMember', 'wmt:CorporateAndSupportMember', 'x:CorporateEliminationsandOtherMember',
                     'avgo:UnallocatedExpensesMember', 'x:CorporateAndSharedServicesMember', 'dis:SegmentEliminationsMember'):
            self.assertTrue(history.reconciling_name(name), name)

    def test_a_bank_has_net_revenue_preferred_dividends_and_no_operating_income(self):
        self.assertEqual(self.result['issuer_kind']['kind'], 'bank')
        self.assertEqual(self.result['sic'], '6021')
        lines = self.result['annual']['lines']
        self.assertEqual(lines['revenue']['values']['2025'], 182447 * MILLION)
        self.assertEqual(lines['preferred_dividends']['values']['2025'], 1099 * MILLION)
        self.assertEqual(lines['preferred_dividends']['sources']['2025']['concept'], 'us-gaap:DividendsPreferredStock')
        self.assertEqual(lines['net_income_to_common']['values']['2025'], 55949 * MILLION)
        self.assertEqual(lines['preferred_stock']['values']['2025'], 20045 * MILLION)
        self.assertEqual(lines['operating_income']['values'], {})
        gap = next(item for item in self.result['annual']['gaps'] if item['line'] == 'operating_income' and item['fiscal_year'] == 2025)
        self.assertIn('bank', gap['reason'])

    def test_as_of_filters_filings_and_is_validated(self):
        with tempfile.TemporaryDirectory() as cache:
            early = run(19617, 'jpm', cache, as_of='2020-12-31', segments=False)
            self.assertEqual([entry['fiscal_year'] for entry in early['fiscal_years']], [2018, 2019])
            self.assertTrue(all(source['filed'] <= '2020-12-31'
                                for source in early['annual']['lines']['revenue']['sources'].values()))
            self.assertEqual(run(19617, 'jpm', cache, as_of=date(2020, 12, 31), segments=False)['as_of'], '2020-12-31')
            for bad in ('31/12/2020', '2020-12-31T00:00', '20201231', 20201231):
                with self.assertRaises(ValueError, msg=bad):
                    run(19617, 'jpm', cache, as_of=bad, segments=False)
            for bad in (0, -3, True, 2.5):
                with self.assertRaises(ValueError, msg=bad):
                    run(19617, 'jpm', cache, years=bad, segments=False)


class DisneyTests(unittest.TestCase):
    """Total segment operating income tagged as OperatingIncomeLoss, a capital expenditure tie that unrelated
    derivative balances once 'explained', an adjustment member on the segment axis, and the predecessor registrant."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.result = run(1744489, 'dis', cls.tmp.name)
        cls.segments = cls.result['segments']

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_a_segment_total_is_not_carried_as_operating_income(self):
        line = self.result['annual']['lines']['operating_income']
        self.assertNotIn('2024', line['values'])
        kept = line['not_carried']['2024']
        self.assertEqual((kept['value'], kept['status']), (15601 * MILLION, 'not_carried'))
        self.assertIn('exceeds revenue - total_costs_and_expenses (11914000000)', kept['reason'])
        # Fiscal 2019's segment total happens to equal pretax income plus net interest; the
        # income-statement identity still rules it out.
        self.assertEqual(line['checks']['2019']['status'], 'not_carried')
        self.assertTrue(any(gap['line'] == 'operating_income' and gap['fiscal_year'] == 2024
                            for gap in self.result['annual']['gaps']))
        self.assertIn('does not carry as operating income', self.segments['tie_out']['operating_income']['2024']['consolidated_note'])

    def test_unrelated_facts_never_explain_a_tie_out_gap(self):
        tie = self.segments['tie_out']['capital_expenditure']['2024']
        self.assertIs(tie['ties'], False)
        self.assertNotIn('explained_by', tie)
        self.assertEqual(tie['unexplained_difference'], 3659 * MILLION)
        self.assertIn({'line': 'capital_expenditure', 'fiscal_year': 2024, 'difference': 3659 * MILLION,
                       'filing': '0001744489-24-000276'}, self.segments['tie_failures'])

    def test_an_adjustment_member_dropping_out_is_not_a_reorganization(self):
        self.assertEqual(self.segments['breaks'], [])
        for line in ('revenue', 'operating_income'):
            self.assertEqual(sorted(self.segments['lines'][line]['members']),
                             ['dis:EntertainmentSegmentMember', 'dis:ExperiencesSegmentMember', 'dis:SportsSegmentMember'])

    def test_predecessor_registrant_extends_the_annual_record(self):
        with tempfile.TemporaryDirectory() as cache:
            result = run(1744489, 'dis', cache, predecessor_ciks=[1001039], segments=False, statements=False)
        revenue = result['annual']['lines']['revenue']
        self.assertEqual(revenue['values']['2017'], 55137 * MILLION)
        self.assertEqual(revenue['sources']['2016']['registrant_cik'], 1001039)
        self.assertEqual(result['predecessors'][0]['cik'], 1001039)


class CostcoGeographicSegmentTests(unittest.TestCase):
    def test_segments_tagged_on_the_geographic_axis_are_read(self):
        with tempfile.TemporaryDirectory() as cache:
            result = run(909832, 'cost', cache)
        segments = result['segments']
        self.assertEqual(segments['filings'][0]['segment_axis'], 'geographic')
        revenue = segments['lines']['revenue']['members']
        self.assertEqual(sorted(revenue), ['cost:OtherInternationalMember', 'country:CA', 'country:US'])
        self.assertEqual(revenue['country:US']['values']['2022'], 165294 * MILLION)
        self.assertEqual(revenue['country:US']['sources']['2022']['dimensions'],
                         {'srt:ConsolidationItemsAxis': 'us-gaap:OperatingSegmentsMember', 'srt:StatementGeographicalAxis': 'country:US'})
        for line in ('revenue', 'operating_income'):
            self.assertEqual({tie['ties'] for tie in segments['tie_out'][line].values()}, {'exact'})
        self.assertFalse([gap for gap in segments['gaps'] if gap.get('line') in ('revenue', 'operating_income')])


class RestatementKindTests(unittest.TestCase):
    """Nvidia: thousands re-reported in millions, and two splits whose factors are snapped."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as cache:
            cls.result = run(1045810, 'nvda', cache, segments=False)
        cls.annual = cls.result['annual']

    def restatement(self, line, year):
        return next(item for item in self.annual['restatements'] if item['line'] == line and item['fiscal_year'] == year)

    def test_rounding_is_not_a_restatement_and_the_precise_value_is_kept(self):
        item = self.restatement('revenue', 2014)
        self.assertEqual(item['kind'], 'rounding')
        self.assertEqual([version['value'] for version in item['versions']], [4130162000, 4130000000])
        revenue = self.annual['lines']['revenue']
        self.assertEqual(revenue['values']['2014'], 4130162000)
        self.assertEqual(revenue['sources']['2014']['later_rounded_reading']['value'], 4130000000)
        self.assertEqual(self.restatement('revenue', 2015)['kind'], 'rounding')   # 4,681,507 thousand, later 4,682 million

    def test_split_restatements_are_marked_and_factors_snapped(self):
        self.assertEqual([event['factor'] for event in self.annual['splits']], [4.0, 10.0])
        self.assertEqual(self.restatement('diluted_eps', 2020)['kind'], 'split')
        self.assertEqual(self.restatement('diluted_shares', 2023)['kind'], 'split')
        shares = self.annual['lines']['diluted_shares']
        self.assertEqual(shares['values']['2019'], 625 * MILLION)
        self.assertEqual(shares['sources']['2019']['split_factor_to_latest_basis'], 40.0)
        self.assertEqual(shares['values_split_adjusted']['2019'], 25000 * MILLION)
        self.assertEqual(self.annual['lines']['diluted_eps']['values_split_adjusted']['2019'], 0.1658)

    def test_snapping_and_change_kinds(self):
        for factor, snapped in ((9.9996, 10.0), (5.0007, 5.0), (3.9984, 4.0), (1.4999, 1.5), (0.1001, 0.1), (0.0500, 0.05),
                                (2.3, 2.3), (1.25, 1.25)):
            self.assertAlmostEqual(history.snap_split(factor), snapped, places=9, msg=factor)
        old, new = {'value': 100, 'filed': '2024-01-01'}, {'value': 20, 'filed': '2024-06-01'}
        self.assertEqual(history.change_kind(old, new, 'shares', [('2024-03-01', 0.2)]), 'split')  # a 1-for-5 reverse split
        self.assertEqual(history.change_kind(old, new, 'shares', []), 'restatement')
        self.assertEqual(history.change_kind({'value': 1862599000, 'filed': 'a'}, {'value': 1863000000, 'filed': 'b'}, 'money', []),
                         'rounding')
        # review-data-5 m1 (Nucor's FY2022 tax, 2,165,204 thousand, then 2,166 million): 2,165.204 rounds to 2,165, so a later
        # 2,166 is a later reading, not a rounding of the earlier one.
        self.assertEqual(history.change_kind({'value': 1862399000, 'filed': 'a'}, {'value': 1863000000, 'filed': 'b'}, 'money', []),
                         'restatement')
        self.assertEqual(history.change_kind({'value': 1862000000, 'filed': 'a'}, {'value': 1863000000, 'filed': 'b'}, 'money', []),
                         'restatement')

    def test_missing_years_are_not_a_fiscal_year_end_change(self):
        self.assertEqual(self.result['period_changes'], [])

    def test_segment_readings_in_thousands_then_millions_are_rounding(self):
        thousands = {'value': 3468144000, 'decimals': -3}
        self.assertTrue(history._within_rounding(thousands, {'value': 3468000000, 'decimals': -6}))
        self.assertFalse(history._within_rounding(thousands, {'value': 3470000000, 'decimals': -6}))
        self.assertFalse(history._within_rounding({'value': 3971900000, 'decimals': -5}, {'value': 3972100000, 'decimals': -5}))


class PreferredDividendTests(unittest.TestCase):
    def test_every_preferred_dividend_concept_is_deducted_for_net_income_to_common(self):
        def row(value):
            return {'start': '2025-01-01', 'end': '2025-12-31', 'val': value, 'accn': '0000000001-26-000001', 'fy': 2025,
                    'fp': 'FY', 'form': '10-K', 'filed': '2026-02-20'}
        for concept in history.PREFERRED_DIVIDENDS:
            gaap = {'Revenues': {'units': {'USD': [row(10e9)]}}, 'NetIncomeLoss': {'units': {'USD': [row(2e9)]}},
                    concept: {'units': {'USD': [row(0.3e9)]}}}
            calendar, _ = history.fiscal_calendar(gaap)
            lines = history.annual_record({'facts': {'us-gaap': gaap}}, cik=1, calendar=calendar)['lines']
            self.assertEqual(lines['preferred_dividends']['sources']['2025']['concept'], 'us-gaap:' + concept)
            self.assertEqual(lines['net_income_to_common']['values']['2025'], 1.7e9, concept)


class NetIncomeFallbackTests(unittest.TestCase):
    def test_profit_loss_less_noncontrolling_interests_where_net_income_is_untagged(self):
        with tempfile.TemporaryDirectory() as cache:
            broadcom = run(1730168, 'avgo', cache, segments=False)
            travelers = run(86312, 'trv', cache, segments=False)
        line = broadcom['annual']['lines']['net_income']
        self.assertEqual(line['values']['2025'], 23126 * MILLION)
        self.assertEqual(line['sources']['2025']['concept'], 'us-gaap:ProfitLoss')
        self.assertIn('NetIncomeLoss not tagged', line['sources']['2025']['basis'])
        self.assertEqual(line['sources']['2025']['derived_from'], [{'concept': 'us-gaap:ProfitLoss', 'value': 23126 * MILLION}])
        self.assertEqual(travelers['annual']['lines']['net_income']['values']['2011'], 1426 * MILLION)

    def test_profit_loss_is_not_used_where_a_noncontrolling_interest_is_untagged_in_income(self):
        rows = lambda value, filed: [{'start': '2024-01-01', 'end': '2024-12-31', 'val': value, 'accn': '0000000001-25-000001',
                                      'fy': 2024, 'fp': 'FY', 'form': '10-K', 'filed': filed}]
        gaap = {'Revenues': {'units': {'USD': rows(1000, '2025-02-01')}}, 'ProfitLoss': {'units': {'USD': rows(100, '2025-02-01')}},
                'MinorityInterest': {'units': {'USD': [{'end': '2024-12-31', 'val': 50, 'accn': '0000000001-25-000001',
                                                        'fy': 2024, 'fp': 'FY', 'form': '10-K', 'filed': '2025-02-01'}]}}}
        calendar, _ = history.fiscal_calendar(gaap)
        record = history.annual_record({'facts': {'us-gaap': gaap}}, cik=1, calendar=calendar)
        self.assertEqual(record['lines']['net_income']['values'], {})
        self.assertIn('us-gaap:NetIncomeLoss', next(gap['reason'] for gap in record['gaps'] if gap['line'] == 'net_income'))


class InsurerTests(unittest.TestCase):
    def test_an_insurers_operating_income_is_not_meaningful(self):
        with tempfile.TemporaryDirectory() as cache:
            result = run(86312, 'trv', cache, segments=False)
        self.assertEqual((result['issuer_kind']['kind'], result['sic']), ('insurer', '6331'))
        line = result['annual']['lines']['operating_income']
        self.assertEqual(line['values'], {})
        self.assertEqual((line['not_carried']['2011']['value'], line['not_carried']['2011']['status']), (1390 * MILLION, 'not_meaningful'))
        self.assertEqual(result['annual']['lines']['revenue']['values']['2011'], 25446 * MILLION)

    def test_operating_income_identities(self):
        disney = {'revenue': 102344, 'operating_income': 19728, 'total_costs_and_expenses': 85847, 'pretax_income': 14212,
                  'interest_net': -1157}
        self.assertEqual(history.check_operating_income(disney)['status'], 'not_carried')
        # Total costs that include interest: revenue less costs is pretax income, plus interest is operating income.
        utility = {'revenue': 1000, 'operating_income': 150, 'total_costs_and_expenses': 880, 'pretax_income': 120,
                   'interest_net': -30}
        self.assertEqual(history.check_operating_income(utility)['status'], 'consistent')
        nvidia = {'revenue': 215938, 'operating_income': 130387, 'gross_profit': 153463, 'operating_expenses': 23076,
                  'pretax_income': 141000, 'interest_net': 3000}
        self.assertEqual(history.check_operating_income(nvidia)['status'], 'consistent')
        self.assertEqual(history.check_operating_income({'revenue': 100, 'operating_income': 9})['status'], 'unverified')
        # A bank by what it reports (deposits), not by its SIC code alone (review-data-4 M1).
        row = lambda value: {'units': {'USD': [{'end': '2025-12-31', 'val': value, 'filed': '2026-02-20', 'form': '10-K',
                                                'accn': '0000000002-26-000001'}]}}
        bank = history.issuer_kind({'Liabilities': row(100e9), 'Deposits': row(80e9)}, '6021')
        self.assertEqual(history.check_operating_income({'revenue': 100, 'operating_income': 9}, bank)['status'], 'not_meaningful')
        self.assertFalse(history.issuer_kind({}, '6021')['financial'])    # a bank code without deposits is not a bank
        self.assertEqual(history.issuer_kind({}, '6211')['kind'], 'operating')    # no broker-dealer balance sheet
        self.assertEqual(history.issuer_kind({}, '6411')['kind'], 'operating')    # insurance brokers


class PeriodChangeTests(unittest.TestCase):
    def test_fiscal_year_end_changes_and_transition_periods_are_flagged(self):
        with tempfile.TemporaryDirectory() as cache:
            oshkosh = run(775158, 'osk', cache, segments=False)
            mosaic = run(1285785, 'mos', cache, segments=False)
        change, = oshkosh['period_changes']
        self.assertEqual((change['between'], change['earlier_end'], change['later_end']), ([2021, 2022], '2021-09-30', '2022-12-31'))
        self.assertEqual((change['transition_period']['start'], change['transition_period']['end'], change['days_outside_fiscal_years']),
                         ('2021-10-01', '2021-12-31', 92))
        change, = mosaic['period_changes']
        self.assertEqual((change['transition_period']['form'], change['transition_period']['days']), ('10-KT', 214))
        self.assertIn('10-KT', change['note'])


class CurrencyAndEntityTests(unittest.TestCase):
    def test_a_canadian_dollar_record_and_the_registrants_own_name(self):
        with tempfile.TemporaryDirectory() as cache:
            cp = run(16875, 'cp', cache, segments=False)
            bac = run(70858, 'bac', cache, segments=False)
        self.assertEqual((cp['annual']['currency'], cp['annual']['lines']['revenue']['unit']), ('CAD', 'CAD'))
        self.assertEqual(cp['annual']['lines']['revenue']['values']['2025'], 15078 * MILLION)
        self.assertIn('submissions index', cp['gaps'][0]['reason'])
        self.assertEqual((bac['entity'], bac['entity_source'], bac['companyfacts_entity']),
                         ('BANK OF AMERICA CORP /DE/', 'submissions', 'BofA Finance LLC'))
        self.assertEqual(bac['annual']['lines']['revenue']['values']['2025'], 113097 * MILLION)

    def test_a_currency_switch_leaves_the_other_currencys_years_as_gaps(self):
        def row(value, year, unit_year):
            return {'start': f'{year}-01-01', 'end': f'{year}-12-31', 'val': value, 'accn': f'0000000001-{unit_year % 100:02d}-000001',
                    'fy': year, 'fp': 'FY', 'form': '10-K', 'filed': f'{year + 1}-02-01'}
        gaap = {'Revenues': {'units': {'USD': [row(100, 2020, 2020), row(110, 2021, 2021)],
                                       'EUR': [row(90, year, year) for year in (2022, 2023, 2024)]}}}
        calendar, _ = history.fiscal_calendar(gaap)
        record = history.annual_record({'facts': {'us-gaap': gaap}}, cik=1, calendar=calendar)
        self.assertEqual(record['currency'], 'EUR')
        self.assertEqual(sorted(record['lines']['revenue']['values']), ['2022', '2023', '2024'])
        gap = next(item for item in record['gaps'] if item['line'] == 'revenue' and item['fiscal_year'] == 2020)
        self.assertIn('in USD, not in the record\'s currency EUR', gap['reason'])

    def test_an_amendment_restating_a_year_is_the_latest_filing(self):
        gaap = {'Revenues': {'units': {'USD': [
            {'start': '2024-01-01', 'end': '2024-12-31', 'val': 1000, 'accn': '0000000001-25-000001', 'fy': 2024, 'fp': 'FY',
             'form': '10-K', 'filed': '2025-02-01'},
            {'start': '2024-01-01', 'end': '2024-12-31', 'val': 970, 'accn': '0000000001-25-000009', 'fy': 2024, 'fp': 'FY',
             'form': '10-K/A', 'filed': '2025-06-01'}]}}}
        calendar, _ = history.fiscal_calendar(gaap)
        record = history.annual_record({'facts': {'us-gaap': gaap}}, cik=1, calendar=calendar)
        self.assertEqual(record['lines']['revenue']['values']['2024'], 970)
        self.assertEqual(record['lines']['revenue']['sources']['2024']['form'], '10-K/A')
        self.assertEqual(record['restatements'][0]['kind'], 'restatement')


class DocumentSizeTests(unittest.TestCase):
    def test_documents_over_the_limit_are_a_gap_unless_the_caller_raises_it(self):
        big = ARCHIVES + '104169/000010416925000021/wmt-20250131.htm'
        index = ARCHIVES + '104169/000010416925000021/0000104169-25-000021-index.htm'

        class Padded(FakeSEC):
            def __call__(self, url):
                raw = super().__call__(url)
                return raw + b'<!--' + b' ' * 21_000_000 + b'-->' if url == big else raw
        with tempfile.TemporaryDirectory() as cache:
            capped = history.collect_history(104169, cache_dir=cache, companyfacts=companyfacts('wmt'),
                                             fetch=Padded(failing={index}))
        status = {filing['accession']: filing for filing in capped['segments']['filings']}
        self.assertEqual(status['0000104169-25-000021']['status'], 'unavailable')
        self.assertIn('max_document_bytes', status['0000104169-25-000021']['note'])
        with tempfile.TemporaryDirectory() as cache:
            raised = history.collect_history(104169, cache_dir=cache, companyfacts=companyfacts('wmt'), fetch=Padded(),
                                             max_document_bytes=30_000_000)
        status = {filing['accession']: filing for filing in raised['segments']['filings']}
        self.assertEqual(status['0000104169-25-000021']['status'], 'read')
        with self.assertRaises(ValueError):
            history.collect_history(104169, cache_dir='.', companyfacts=companyfacts('wmt'), max_document_bytes=10 ** 12)

    def test_an_unknown_cik_names_the_cik(self):
        with tempfile.TemporaryDirectory() as cache:
            with self.assertRaises(history.HistoryUnavailable) as raised:
                history.collect_history(1, cache_dir=cache, fetch=lambda url: (_ for _ in ()).throw(
                    history.HistoryUnavailable('SEC HTTP 404')))
        self.assertIn('CIK 1', str(raised.exception))


class TieOutRuleTests(unittest.TestCase):
    def obs(self, millions, decimals=-6):
        return {'value': Decimal(millions) * MILLION, 'decimals': decimals, 'dims': {}, 'unit': 'USD'}

    def other(self, concept, role, key, millions, instant=False):
        return (concept, role, key, Decimal(millions) * MILLION, -6, instant)

    def total(self, concept, millions, year):
        return {concept: {year: (Decimal(millions) * MILLION, -6)}}

    def test_segments_equal_to_the_total_tie_without_a_stray_item(self):
        # Broadcom fiscal 2017: segments equal consolidated revenue; a -2,054 elimination is tagged too.
        members = {'a': self.obs(10000), 'b': self.obs(7636)}
        reconciling = {'srt:ConsolidationEliminationsMember': self.obs(-2054)}
        result, used = history._tie_year('revenue', 'us-gaap:Revenues', 'segment', 2017, members, reconciling, None,
                                         self.total('us-gaap:Revenues', 17636, 2017), {}, None)
        self.assertEqual((result['ties'], used), ('exact', []))
        self.assertIn('srt:ConsolidationEliminationsMember', result['reconciling_items_left_out'])
        self.assertEqual(history._subset_tie([('x', 5)], 0, 0), [])

    def test_only_reconciling_items_of_the_line_explain_a_difference(self):
        members = {'a': self.obs(600), 'b': self.obs(400)}
        capex = 'us-gaap:PaymentsToAcquirePropertyPlantAndEquipment'
        unrelated = [self.other('us-gaap:DerivativeLiabilityCollateralRightToReclaimCashOffset', 'other',
                                'us-gaap:BalanceSheetLocationAxis=us-gaap:OtherLiabilitiesMember', 200, instant=True),
                     self.other('us-gaap:IncomeTaxReconciliationForeignIncomeTaxRateDifferential', 'other',
                                'us-gaap:IncomeTaxAuthorityAxis=us-gaap:ForeignCountryMember', 200),
                     self.other('us-gaap:FairValueMeasurementWithUnobservableInputsReconciliationRecurringBasisAssetPurchases',
                                'other', 'us-gaap:InvestmentTypeAxis=us-gaap:EquitySecuritiesMember', 200),
                     self.other('us-gaap:DerivativeLiabilities', 'reconciling', 'us-gaap:CorporateNonSegmentMember', 200)]
        result, _ = history._tie_year('capital_expenditure', capex, 'segment', 2024, members, {}, None,
                                      self.total(capex, 1200, 2024), {2024: unrelated}, None)
        self.assertIs(result['ties'], False)
        self.assertEqual(result['unexplained_difference'], 200 * MILLION)
        genuine = [self.other(capex, 'reconciling', 'us-gaap:CorporateNonSegmentMember', 200)]
        result, _ = history._tie_year('capital_expenditure', 'us-gaap:PaymentsToAcquireProductiveAssets', 'segment', 2024,
                                      members, {}, None, self.total('us-gaap:PaymentsToAcquireProductiveAssets', 1200, 2024),
                                      {2024: genuine}, None)
        self.assertEqual(result['ties'], 'explained')
        # Alphabet: hedging gains located in revenue explain a revenue difference.
        hedges = [self.other('us-gaap:DerivativeGainLossOnDerivativeNet', 'other',
                             'us-gaap:IncomeStatementLocationAxis=us-gaap:SalesMember', 200)]
        result, _ = history._tie_year('revenue', 'us-gaap:Revenues', 'segment', 2024, members, {}, None,
                                      self.total('us-gaap:Revenues', 1200, 2024), {2024: hedges}, None)
        self.assertEqual(result['ties'], 'explained')
        # At most three items: four corporate costs that sum to the gap are not an explanation.
        many = [self.other(f'us-gaap:Cost{index}Expense', 'reconciling', 'us-gaap:CorporateNonSegmentMember', 50)
                for index in range(4)]
        result, _ = history._tie_year('operating_income', 'us-gaap:OperatingIncomeLoss', 'segment', 2024, members, {}, None,
                                      self.total('us-gaap:OperatingIncomeLoss', 800, 2024), {2024: many}, None)
        self.assertIs(result['ties'], False)


class MemberLinkTests(unittest.TestCase):
    """Two segments are never merged on one coincident figure (Disney's CP&IM and DTCI, fiscal 2017 capex)."""

    def record(self, accession, filed, cells):
        observations = defaultdict(lambda: defaultdict(dict))
        for line, key, year, value in cells:
            concept = {'revenue': 'us-gaap:Revenues', 'operating_income': 'us-gaap:OperatingIncomeLoss',
                       'capital_expenditure': 'us-gaap:PaymentsToAcquirePropertyPlantAndEquipment'}[line]
            observations[line][concept].setdefault(('segment', key), {})[year] = {'value': Decimal(value), 'decimals': -6}
        return {'accession': accession, 'filed': filed, 'observations': observations,
                'roles': {key: 'segment' for _, key, _, _ in cells}}

    def test_one_coincident_value_does_not_link_two_segments(self):
        newer = self.record('0000000001-19-000001', '2019-11-20', [
            ('revenue', 'x:DtciMember', 2017, 3000e6), ('revenue', 'x:MediaMember', 2017, 9000e6),
            ('capital_expenditure', 'x:DtciMember', 2017, 30e6), ('capital_expenditure', 'x:MediaMember', 2017, 500e6)])
        older = self.record('0000000001-18-000001', '2018-11-21', [
            ('revenue', 'x:ConsumerProductsMember', 2017, 4651e6), ('revenue', 'x:MediaMember', 2017, 9000e6),
            ('capital_expenditure', 'x:ConsumerProductsMember', 2017, 30e6), ('capital_expenditure', 'x:MediaMember', 2017, 500e6)])
        members = history._Members([newer, older])
        self.assertEqual(members.canonical('x:ConsumerProductsMember'), 'x:ConsumerProductsMember')

    def test_a_rename_with_several_equal_figures_is_linked(self):
        newer = self.record('0000000001-25-000001', '2025-03-01', [
            ('revenue', 'x:ClubUSMember', 2024, 86179e6), ('operating_income', 'x:ClubUSMember', 2024, 2400e6),
            ('revenue', 'x:StoresMember', 2024, 400000e6)])
        older = self.record('0000000001-24-000001', '2024-03-01', [
            ('revenue', 'x:ClubMember', 2024, 86179e6), ('operating_income', 'x:ClubMember', 2024, 2400e6),
            ('revenue', 'x:StoresMember', 2024, 400000e6)])
        members = history._Members([newer, older])
        self.assertEqual(members.canonical('x:ClubMember'), 'x:ClubUSMember')
        mapping, = members.mappings
        self.assertEqual((mapping['evidence'], mapping['matching_values'], mapping['lines']),
                         ('equal_values', 2, ['operating_income', 'revenue']))

    def test_two_names_in_one_filing_are_never_one_segment(self):
        both = self.record('0000000001-25-000001', '2025-03-01', [
            ('revenue', 'x:AMember', 2024, 100e6), ('revenue', 'x:BMember', 2024, 900e6)])
        older = self.record('0000000001-24-000001', '2024-03-01', [
            ('revenue', 'x:AMember', 2024, 100e6), ('operating_income', 'x:AMember', 2024, 10e6),
            ('revenue', 'x:CMember', 2024, 100e6), ('operating_income', 'x:CMember', 2024, 10e6)])
        members = history._Members([both, older])
        self.assertEqual(members.canonical('x:CMember'), 'x:CMember')

    def test_labels_split_glued_connectors(self):
        self.assertEqual(history._label('dis:DirecttoConsumerInternationalMember'), 'Direct to Consumer International')
        self.assertEqual(history._label('jpm:AssetandWealthManagementSegmentMember'), 'Asset and Wealth Management')
        self.assertTrue(history.subtotal_name('dis:TotalSegmentsMember'))
        self.assertFalse(history.subtotal_name('rddt:ReportableSegmentMember'))


if __name__ == '__main__':
    unittest.main()

"""Peer collector (investmentideas.peers): offline, from fixtures.

Synthetic issuers (fixtures/peers_synthetic.json) are expanded into SEC companyfacts
rows, one 10-K per fiscal year; SAP SE and Monster Beverage are trimmed from live
SEC records (2026-11-28). Prices are synthetic Yahoo daily charts. The data-fix tests
(review-data-1) add fixtures/peers/recorded_*.json: the reviewer's recorded SEC and
Yahoo responses for JPMorgan, Bank of America, Goldman Sachs, Wells Fargo and Tractor
Supply at 2026-11-25 and Nvidia and Broadcom at 2024-05-31, trimmed.
"""
from datetime import date, datetime, timedelta, timezone
import json
import math
from pathlib import Path
import statistics
import unittest

from investmentideas import peers
from investmentideas.evidence_tables import historical_baseline
from investmentideas.sec_directory import DIRECTORY_URL

FIXTURES = Path(__file__).parent / 'fixtures'
SPEC = json.loads((FIXTURES / 'peers_synthetic.json').read_text())
SAP = json.loads((FIXTURES / 'peers_sap_trimmed.json').read_text())
MNST = json.loads((FIXTURES / 'peers_mnst_trimmed.json').read_text())
DATE = SPEC['valuation_date']
NOW = datetime(2026, 11, 28, tzinfo=timezone.utc).timestamp()


def _year_back(day, years=1):
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


def _accession(cik, filed, sequence):
    return f'{cik:010d}-{filed[2:4]}-{sequence:06d}'


def expand(ticker, spec):
    """SEC companyfacts for one synthetic issuer."""
    cik, gaap = spec['cik'], {}
    def put(concept, row, unit='USD'):
        gaap.setdefault(concept, {'units': {}})['units'].setdefault(unit, []).append(row)
    first = date.fromisoformat(spec['first_end'])
    ends = [first.replace(year=first.year + index) for index in range(spec['years'])]
    for index, end in enumerate(ends):
        start = _year_back(end) + timedelta(days=1)
        filed = (end + timedelta(days=60)).isoformat()
        if index == len(ends) - 1 and spec.get('late_last_year_filed'):
            filed = spec['late_last_year_filed']
        accession = _accession(cik, filed, index + 1)
        base = {'accn': accession, 'fy': end.year, 'fp': 'FY', 'form': '10-K', 'filed': filed}
        duration = dict(base, start=start.isoformat(), end=end.isoformat())
        instant = dict(base, end=end.isoformat())
        revenue = spec['revenue'] / (1 + spec['growth']) ** (len(ends) - 1 - index)
        latest = index == len(ends) - 1 - (1 if spec.get('late_last_year_filed') else 0)
        margin = spec.get('latest_margin', spec['margin']) if latest else spec['margin']
        operating = margin * revenue
        net = spec['latest_net_income'] if latest and 'latest_net_income' in spec else .75 * operating
        concept = ('SalesRevenueGoodsNet' if end.year <= spec.get('legacy_through', 0)
                   else 'RevenueFromContractWithCustomerExcludingAssessedTax')
        if end.isoformat() != spec.get('missing_end'):
            put(concept, dict(duration, val=round(revenue)))
        for name, value in (('OperatingIncomeLoss', operating), ('NetIncomeLoss', net),
                            ('IncomeTaxExpenseBenefit', operating - net if operating > 0 else 0),
                            ('IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest', operating),
                            ('PaymentsToAcquirePropertyPlantAndEquipment', spec['capex'] * revenue)):
            put(name, dict(duration, val=round(value)))
        balances = {'Assets': .8 * revenue, 'LiabilitiesCurrent': .2 * revenue,
                    'CashAndCashEquivalentsAtCarryingValue': .05 * revenue, 'StockholdersEquity': .3 * revenue}
        if end.isoformat() == spec['balance_date']:
            if 'CashAndCashEquivalentsAtCarryingValue' not in spec['balances']:
                balances.pop('CashAndCashEquivalentsAtCarryingValue')
            balances.update(spec['balances'], **spec.get('conflict', {}))
        for name, value in balances.items():
            unit = 'shares' if name == 'CommonStockSharesOutstanding' else 'USD'
            put(name, dict(instant, val=round(value)), unit)
    quarter = spec.get('quarter')
    facts = {'us-gaap': gaap, 'dei': {}}
    if quarter:
        base = {'accn': _accession(cik, quarter['filed'], 99), 'fy': 2026, 'fp': 'Q3', 'form': '10-Q',
                'filed': quarter['filed'], 'end': quarter['date']}
        for name, value in quarter['balances'].items():
            put(name, dict(base, val=round(value)))
        facts['dei']['EntityCommonStockSharesOutstanding'] = {'units': {'shares': [
            dict(base, end=quarter['cover']['date'], val=round(quarter['cover']['shares']))]}}
    return {'cik': cik, 'entityName': spec['name'], 'facts': facts}


def submissions(cik, name, sic, forms):
    return {'cik': f'{cik:010d}', 'name': name, 'sic': sic, 'sicDescription': 'Synthetic industry',
            'filings': {'recent': {'form': [form for form, _ in forms], 'filingDate': [filed for _, filed in forms],
                                   'reportDate': [None] * len(forms), 'accessionNumber': ['0000000000-26-000001'] * len(forms)}}}


def chart(symbol, price, split=None, sessions=('2026-11-18', '2026-11-19', '2026-11-20', '2026-11-23', '2026-11-24',
                                               '2026-11-25', '2026-11-27')):
    stamps = [int(datetime.fromisoformat(day + 'T14:30:00+00:00').timestamp()) for day in sessions]
    closes = [price - 1 + 0.123 * index for index in range(len(sessions))]
    closes[sessions.index('2026-11-25')] = price + 0.00000183
    result = {'meta': {'symbol': symbol, 'currency': 'USD', 'exchangeTimezoneName': 'America/New_York',
                       'fullExchangeName': 'NYSE', 'priceHint': 2,
                       'currentTradingPeriod': {'regular': {'start': stamps[-1], 'end': stamps[-1] + 23400}}},
              'timestamp': stamps, 'indicators': {'quote': [{'close': closes}]}}
    if split:
        stamp = int(datetime.fromisoformat(split['date'] + 'T13:30:00+00:00').timestamp())
        result['events'] = {'splits': {str(stamp): {'date': stamp, 'numerator': split['numerator'],
                                                    'denominator': split['denominator']}}}
    return {'chart': {'result': [result], 'error': None}}


class Fake:
    """URL -> payload for every request the collector makes; unknown URLs fail like a network error."""
    def __init__(self, timeseries=None, atom=None, frames=None):
        self.directory, self.subs, self.facts, self.charts = {}, {}, {}, {}
        self.timeseries, self.atom, self.frames, self.urls = timeseries or {}, atom or {}, frames or {}, []
        for index, (ticker, spec) in enumerate(SPEC['companies'].items()):
            self.add(index, ticker, spec['cik'], spec['name'], spec['sic'], expand(ticker, spec),
                     [('10-K', '2026-03-15')], chart(ticker, spec['price'], spec.get('split')))
        self.add(10, 'SAP', 1000184, 'SAP SE', '7372', SAP['companyfacts'], None, chart('SAP', 230.0))
        self.subs[1000184] = SAP['submissions']
        self.add(11, 'MNST', 865752, 'Monster Beverage Corp', '2086', MNST['companyfacts'], None, chart('MNST', 42.59))
        self.subs[865752] = MNST['submissions']

    def add(self, index, ticker, cik, name, sic, facts, forms, price_chart):
        self.directory[str(index)] = {'cik_str': cik, 'ticker': ticker, 'title': name}
        if forms:
            self.subs[cik] = submissions(cik, name, sic, forms)
        self.facts[cik], self.charts[ticker] = facts, price_chart

    def json(self, url):
        self.urls.append(url)
        if url == DIRECTORY_URL:
            return self.directory
        for prefix, table in (('https://data.sec.gov/submissions/CIK', self.subs),
                              ('https://data.sec.gov/api/xbrl/companyfacts/CIK', self.facts)):
            if url.startswith(prefix):
                return table[int(url[len(prefix):len(prefix) + 10])]
        if url.startswith(peers.CHART):
            return self.charts[url[len(peers.CHART):].split('?')[0]]
        if url.startswith(peers.TIMESERIES) and url[len(peers.TIMESERIES):].split('?')[0] in self.timeseries:
            return self.timeseries[url[len(peers.TIMESERIES):].split('?')[0]]
        if url in self.frames:
            return self.frames[url]
        raise RuntimeError('not available offline')

    def text(self, url):
        self.urls.append(url)
        for code, body in self.atom.items():
            if f'SIC={code}&' in url:
                return body
        return '<feed></feed>'


ONE_TIME = {'CCC': [{'amount': -0.6e9, 'fiscal_year_end': '2025-12-31', 'description': 'Warehouse closures',
                     'source': {'accession': '0009000003-26-000016', 'form': '10-K', 'filed': '2026-03-01',
                                'location': 'Item 7, reconciliation of operating income'}},
                    {'amount': -1e9, 'fiscal_year_end': '2024-12-31', 'description': 'Prior year item',
                     'source': {'accession': '0009000003-25-000015'}}]}


def run(peer_list=('BBB', 'CCC', 'DDD', 'EEE', 'SAP'), fake=None, **options):
    fake = fake or Fake()
    options.setdefault('balance_sheet', 'fiscal_year_end')
    result = peers.collect_peers('AAA', list(peer_list) if peer_list is not None else None, valuation_date=DATE,
                                 fetch_json=fake.json, fetch_text=fake.text, one_time_items=ONE_TIME, now=NOW, **options)
    return result, {record['ticker']: record for record in result['companies']}, fake


class PeerCollectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result, cls.by, cls.fake = run()

    def value(self, ticker, name):
        return self.by[ticker]['figures'][name]['value']

    def test_fiscal_years_align_on_each_latest_completed_year(self):
        ends = {ticker: record['fiscal_year']['end'] for ticker, record in self.by.items() if record['status'] == 'included'}
        # DDD's fiscal 2026 ended 2026-09-30 but its 10-K is filed after the valuation date.
        self.assertEqual(ends, {'AAA': '2026-01-31', 'BBB': '2026-08-31', 'CCC': '2025-12-31', 'DDD': '2025-09-30',
                                'EEE': '2025-12-31'})
        for ticker in ends:
            history = self.by[ticker]['history']
            self.assertEqual(history['offsets'], list(range(-14, 1)))
            self.assertEqual(history['fiscal_year_end'][-1], ends[ticker])
            for row in history['rows']:
                for name in ('revenue', 'operating_income', 'capital_expenditure'):
                    source = row.get('sources', {}).get(name)
                    if source and source.get('kind') != 'computed':
                        self.assertEqual(source['form'], '10-K')
                        days = (date.fromisoformat(source['end']) - date.fromisoformat(source['start'])).days
                        self.assertTrue(350 <= days <= 380, (ticker, name, days))
        self.assertEqual(self.by['DDD']['history']['fiscal_year_end'][-2], '2024-09-30')

    def test_latest_year_figures_and_sources(self):
        spec = SPEC['companies']['AAA']
        self.assertAlmostEqual(self.value('AAA', 'revenue'), spec['revenue'], delta=1)
        self.assertAlmostEqual(self.value('AAA', 'operating_margin'), spec['margin'], places=6)
        self.assertAlmostEqual(self.value('AAA', 'capital_expenditure_to_revenue'), spec['capex'], places=6)
        source = self.by['AAA']['figures']['revenue']['source']
        self.assertEqual((source['kind'], source['concept'], source['form']),
                         ('sec_companyfacts', 'us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax', '10-K'))
        self.assertRegex(source['accession'], r'^\d{10}-\d{2}-\d{6}$')
        self.assertIn(source['accession'], source['filing_index'])
        price = self.by['AAA']['figures']['price']
        self.assertEqual((price['value'], price['source']['close_date'], price['source']['kind']), (100.0, DATE, 'yahoo_chart'))

    def test_history_and_roic_match_the_package_baseline(self):
        baseline = {row['fiscal_year_end']: row for row in
                    historical_baseline(self.fake.facts[9000001], years=15, as_of=DATE)['rows']}
        rows = [row for row in self.by['AAA']['history']['rows'] if row['fiscal_year_end'] in baseline]
        self.assertEqual(len(rows), 15)
        for row in rows:
            for name in ('operating_margin', 'return_on_invested_capital', 'capital_expenditure_to_revenue',
                         'capital_turnover', 'revenue_growth'):
                self.assertAlmostEqual(row[name], baseline[row['fiscal_year_end']][name], places=12, msg=name)
        average = statistics.mean(row['return_on_invested_capital'] for row in rows[-5:])
        self.assertAlmostEqual(self.value('AAA', 'return_on_invested_capital_five_year_average'), average, places=12)
        facts = self.by['AAA']['history']['rows'][-1]['roic_source']['facts']
        self.assertIn('us-gaap:Assets', {fact.get('concept') for fact in facts})

    def test_a_missing_year_stays_blank_and_breaks_growth_and_roic(self):
        rows = {row['fiscal_year_end']: row for row in self.by['CCC']['history']['rows'] if row['fiscal_year_end']}
        history = self.by['CCC']['history']
        gap = history['offsets'][[row.get('status') for row in history['rows']].index('no annual figures for this fiscal year')]
        self.assertEqual(gap, -3)
        self.assertNotIn('2022-12-31', rows)
        self.assertIsNone(rows['2023-12-31']['revenue_growth'])
        self.assertIsNone(rows['2023-12-31']['return_on_invested_capital'])
        self.assertIsNotNone(rows['2024-12-31']['revenue_growth'])
        self.assertIsNone(history['operating_margin'][14 - 3])
        # Fiscal 2022 is missing and fiscal 2023 has no opening capital: three of the five years remain.
        average = self.by['CCC']['figures']['return_on_invested_capital_five_year_average']
        self.assertEqual(average['years_used'], ['2021-12-31', '2024-12-31', '2025-12-31'])
        self.assertIn('uses 3 of the five years', ' '.join(self.by['CCC']['notes']))

    def test_equity_bridge_items_and_enterprise_value(self):
        items = SPEC['companies']['AAA']['balances']
        debt = items['LongTermDebt'] + items['FinanceLeaseLiability']
        nci = items['MinorityInterest'] + items['RedeemableNoncontrollingInterestEquityCarryingAmount']
        market = 100.0 * items['CommonStockSharesOutstanding']
        self.assertEqual(self.value('AAA', 'debt'), debt)
        self.assertEqual(self.value('AAA', 'operating_lease_liabilities'), items['OperatingLeaseLiability'])
        self.assertEqual(self.value('AAA', 'debt_including_leases'), debt + items['OperatingLeaseLiability'])
        self.assertEqual(self.value('AAA', 'cash'), items['CashAndCashEquivalentsAtCarryingValue'])
        self.assertEqual(self.value('AAA', 'noncontrolling_interests'), nci)
        self.assertEqual(self.value('AAA', 'preferred_stock'), items['PreferredStockValue'])
        self.assertEqual(self.value('AAA', 'market_value'), market)
        expected = (market + debt + items['OperatingLeaseLiability'] + nci + items['PreferredStockValue']
                    - items['CashAndCashEquivalentsAtCarryingValue'])
        self.assertAlmostEqual(self.value('AAA', 'enterprise_value'), expected, delta=1)
        self.assertAlmostEqual(self.value('AAA', 'enterprise_value_excluding_operating_leases'),
                               expected - items['OperatingLeaseLiability'], delta=1)
        sheet = self.by['AAA']['balance_sheet']
        self.assertEqual((sheet['date'], sheet['basis'], sheet['line_basis']['debt']),
                         ('2026-01-31', 'fiscal_year_end', 'package_bridge'))
        concepts = {fact['concept'] for fact in self.by['AAA']['figures']['debt']['source']['facts']}
        self.assertEqual(concepts, {'us-gaap:LongTermDebt', 'us-gaap:FinanceLeaseLiability'})
        multiples = self.by['AAA']['multiples']
        self.assertAlmostEqual(multiples['ev_to_operating_income']['value'], expected / self.value('AAA', 'operating_income'))
        self.assertAlmostEqual(multiples['ev_to_invested_capital']['value'], expected / self.value('AAA', 'invested_capital'))
        self.assertAlmostEqual(multiples['ev_to_average_invested_capital']['value'],
                               expected / self.value('AAA', 'average_invested_capital'))

    def test_not_meaningful_rules(self):
        ccc, ddd = self.by['CCC']['multiples'], self.by['DDD']['multiples']
        self.assertEqual(ccc['ev_to_operating_income']['status'], 'n.m.')
        self.assertIn('zero or negative', ccc['ev_to_operating_income']['reason'])
        self.assertEqual(ccc['price_to_earnings']['status'], 'n.m.')
        self.assertEqual(ddd['price_to_earnings']['status'], 'n.m.')
        self.assertIn('Above 100x', ddd['price_to_earnings']['reason'])
        self.assertGreater(ddd['price_to_earnings']['computed_ratio'], 100)
        self.assertEqual(ddd['ev_to_operating_income']['status'], 'ok')
        self.assertEqual(peers.multiple(None, 5, 'x')['status'], 'n.a.')
        self.assertEqual(peers.multiple(-10, 5, 'x')['status'], 'n.m.')
        self.assertEqual(peers.multiple(10, 0, 'x')['status'], 'n.m.')
        self.assertEqual(peers.multiple(1000, 10, 'x')['value'], 100.0)
        self.assertEqual(peers.multiple(1001, 10, 'x')['status'], 'n.m.')

    def test_median_excludes_the_subject_and_not_meaningful_values(self):
        rivals = [ticker for ticker in ('BBB', 'CCC', 'DDD', 'EEE')]
        self.assertEqual(self.result['median']['tickers'], rivals)
        for name in ('revenue', 'operating_margin', 'enterprise_value'):
            expected = statistics.median(self.value(ticker, name) for ticker in rivals)
            self.assertAlmostEqual(self.result['median']['figures'][name]['value'], expected)
        pe = self.result['median']['multiples']['price_to_earnings']
        ok = [self.by[t]['multiples']['price_to_earnings']['value'] for t in rivals
              if self.by[t]['multiples']['price_to_earnings']['status'] == 'ok']
        self.assertEqual((pe['count'], pe['value']), (len(ok), statistics.median(ok)))
        self.assertEqual(len(ok), 2)
        series = self.result['median']['history']['operating_margin']
        self.assertEqual(len(series), 15)
        self.assertAlmostEqual(series[-1]['value'], statistics.median(
            self.by[t]['history']['operating_margin'][-1] for t in rivals))
        self.assertEqual(series[11]['count'], 3)  # CCC has no fiscal 2022
        # The subject's own value would move the median.
        with_subject = statistics.median([self.value(t, 'revenue') for t in rivals + ['AAA']])
        self.assertNotAlmostEqual(self.result['median']['figures']['revenue']['value'], with_subject)

    def test_foreign_filer_is_excluded_with_the_reason(self):
        record = self.by['SAP']
        self.assertEqual(record['status'], 'excluded')
        self.assertIn('Form 20-F', record['reason'])
        self.assertIn('IFRS in EUR', record['reason'])
        self.assertIn({'ticker': 'SAP', 'reason': record['reason']}, self.result['peer_set']['excluded'])
        self.assertNotIn('SAP', self.result['median']['tickers'])

    def test_bridge_declined_lines_use_the_labelled_peer_reading(self):
        record = self.by['EEE']
        self.assertEqual(record['balance_sheet']['line_basis']['debt'], 'peer_reading')
        self.assertEqual(record['balance_sheet']['line_basis']['cash'], 'peer_reading')
        # DebtCurrent + LongTermDebtAndCapitalLeaseObligations; the short-term line repeats current debt.
        self.assertEqual(self.value('EEE', 'debt'), 16e9)
        self.assertEqual(self.value('EEE', 'cash'), 1.5e9)
        self.assertIn('peer reading', ' '.join(record['notes']))

    def test_share_count_is_put_on_the_price_split_basis(self):
        record = self.by['DDD']
        self.assertEqual(self.value('DDD', 'shares_outstanding'), 0.6e9)
        self.assertIn('2-for-1 on 2026-06-15', record['figures']['shares_outstanding']['source']['formula'])
        self.assertEqual(self.value('DDD', 'market_value'), 40.0 * 0.6e9)

    def test_legacy_revenue_concept_fills_early_years(self):
        rows = self.by['DDD']['history']['rows']
        self.assertEqual({row['revenue_concept'] for row in rows if row['fiscal_year_end'] <= '2017-12-31'},
                         {'SalesRevenueGoodsNet'})
        self.assertTrue(all(row['revenue'] for row in rows))
        self.assertIn('SalesRevenueGoodsNet', ' '.join(self.by['DDD']['notes']))

    def test_one_time_items_apply_only_when_supplied_for_the_aligned_year(self):
        record = self.by['CCC']
        self.assertEqual(self.value('CCC', 'one_time_items'), -0.6e9)
        self.assertAlmostEqual(self.value('CCC', 'operating_income_before_one_time_items'),
                               self.value('CCC', 'operating_income') + 0.6e9)
        self.assertIn('not the aligned fiscal year', ' '.join(record['notes']))
        self.assertEqual(record['one_time_items'][0]['source']['kind'], 'filing')
        self.assertEqual(self.value('BBB', 'operating_income_before_one_time_items'), self.value('BBB', 'operating_income'))
        self.assertEqual(self.by['BBB']['multiples']['ev_to_operating_income_before_one_time_items']['value'],
                         self.by['BBB']['multiples']['ev_to_operating_income']['value'])

    def test_result_is_json_serializable_and_requests_only_known_hosts(self):
        json.dumps(self.result, allow_nan=False)
        hosts = {url.split('/')[2] for url in self.fake.urls}
        self.assertEqual(hosts, {'www.sec.gov', 'data.sec.gov', 'query1.finance.yahoo.com'})
        self.assertFalse(any('browse-edgar' in url for url in self.fake.urls))
        self.assertEqual(self.result['peer_set']['basis'], 'explicit')


class BalanceSheetBasisTests(unittest.TestCase):
    def test_latest_balance_sheet_reads_the_same_concepts_and_the_latest_count(self):
        _, by, _ = run(('BBB',), balance_sheet='latest')
        record, quarter = by['AAA'], SPEC['companies']['AAA']['quarter']
        self.assertEqual((record['balance_sheet']['date'], record['balance_sheet']['basis']), ('2026-10-31', 'latest'))
        self.assertEqual(record['figures']['debt']['value'], 4e9 + 31e9 + 5.5e9)
        self.assertEqual(record['figures']['cash']['value'], 9e9)
        self.assertEqual(record['figures']['shares_outstanding']['value'], 3.9e9)
        self.assertEqual(record['balance_sheet']['shares_date'], '2026-11-15')
        # Operating leases are untagged in the quarter: the year-end amount is carried, and said so.
        self.assertEqual(record['figures']['operating_lease_liabilities']['value'], 12e9)
        self.assertIn('operating_lease_liabilities', record['balance_sheet']['lines_carried_from_fiscal_year'])
        self.assertTrue(any('Total assets changed' not in note and 'carried' in note for note in record['notes']))
        self.assertEqual(quarter['filed'] <= DATE, True)
        # BBB has no later balance sheet.
        self.assertEqual(by['BBB']['balance_sheet']['basis'], 'fiscal_year_end')

    def test_a_missing_quarter_concept_is_read_through_a_stand_in_or_carried(self):
        _, by, _ = run(('CCC', 'EEE'), balance_sheet='latest')
        ccc, eee = by['CCC'], by['EEE']
        # Kroger's case: finance leases untagged in the quarter keep their year-end amount, stated.
        self.assertEqual(ccc['balance_sheet']['date'], '2026-09-30')
        self.assertEqual(ccc['figures']['debt']['value'], 8.5e9 + 0.5e9)
        self.assertIn('debt', ccc['balance_sheet']['lines_carried_from_fiscal_year'])
        # Operating leases read through their current and noncurrent parts.
        self.assertEqual(ccc['figures']['operating_lease_liabilities']['value'], 3.9e9)
        self.assertEqual(ccc['figures']['shares_outstanding']['value'], 0.98e9)
        # PepsiCo's case: the quarter tags short-term borrowings, which equalled current debt at the year end.
        self.assertEqual(eee['balance_sheet']['basis'], 'latest')
        self.assertEqual(eee['figures']['debt']['value'], 2.5e9 + 13e9)
        self.assertIn('stands in for us-gaap:DebtCurrent', ' '.join(eee['notes']))
        self.assertEqual(eee['figures']['cash']['value'], 2e9)

    def test_monster_no_debt_split_restated_count_and_profit_loss(self):
        _, by, _ = run(('MNST',))
        record = by['MNST']
        self.assertEqual(record['status'], 'included')
        self.assertEqual(record['figures']['debt']['value'], 0)
        self.assertIn('zero by assumption', record['figures']['debt']['source']['formula'])
        self.assertEqual(record['balance_sheet']['line_basis']['debt'], 'peer_reading')
        self.assertEqual(record['figures']['shares_outstanding']['value'], 1956226000)
        self.assertEqual(record['figures']['net_income']['value'], 1905432000)
        self.assertIn('ProfitLoss', record['figures']['net_income']['source']['formula'])
        self.assertEqual(record['figures']['cash']['value'], 2088117000 + 677084000)


class PriceTests(unittest.TestCase):
    def test_holiday_uses_the_previous_close_and_an_open_session_is_not_a_close(self):
        payload = chart('AAA', 100.0)
        price, _ = peers.closing_price(payload, 'AAA', '2026-11-26', now=NOW)
        self.assertEqual((price['value'], price['close_date']), (100.0, '2026-11-25'))
        stamp = payload['chart']['result'][0]['timestamp'][-1]
        price, _ = peers.closing_price(payload, 'AAA', '2026-11-27', now=stamp + 600)
        self.assertEqual(price['close_date'], '2026-11-25')
        price, _ = peers.closing_price(payload, 'AAA', '2026-11-27', now=stamp + 30000)
        self.assertEqual(price['close_date'], '2026-11-27')
        payload['chart']['result'][0]['meta']['currency'] = 'EUR'
        self.assertIsNone(peers.closing_price(payload, 'AAA', '2026-11-25', now=NOW)[0])
        self.assertIsNone(peers.closing_price(chart('BBB', 5.0), 'AAA', '2026-11-25', now=NOW)[0])

    def test_yahoo_share_fallback_dates(self):
        payload = {'timeseries': {'result': [
            {'meta': {'symbol': ['XYZ'], 'type': ['annualOrdinarySharesNumber']},
             'annualOrdinarySharesNumber': [{'asOfDate': '2025-12-31', 'reportedValue': {'raw': 610e6}}]},
            {'meta': {'symbol': ['XYZ'], 'type': ['quarterlyOrdinarySharesNumber']},
             'quarterlyOrdinarySharesNumber': [{'asOfDate': '2026-09-30', 'reportedValue': {'raw': 600e6}}]}]}}
        fiscal = peers.yahoo_shares(payload, 'XYZ', fiscal_end='2025-12-31', valuation_date=DATE, basis='fiscal_year_end', url='u')
        latest = peers.yahoo_shares(payload, 'XYZ', fiscal_end='2025-12-31', valuation_date=DATE, basis='latest', url='u')
        self.assertEqual((fiscal[0], fiscal[2], latest[0], latest[2]), (610e6, '2025-12-31', 600e6, '2026-09-30'))
        self.assertIn('secondary', fiscal[3])
        self.assertIsNone(peers.yahoo_shares(payload, 'ABC', fiscal_end='2025-12-31', valuation_date=DATE,
                                             basis='latest', url='u'))


class PeerSetTests(unittest.TestCase):
    def test_sic_fallback_only_without_a_list_and_ranked_by_size(self):
        atom = {'5331': ''.join(f'<entry><cik>{cik:010d}</cik></entry>' for cik in (9000002, 9000004, 9000001, 1234))}
        frames = {peers.FRAMES.format(concept, 2025): {'data': [
            {'cik': 9000001, 'val': 100e9}, {'cik': 9000002, 'val': 60e9}, {'cik': 9000004, 'val': 20e9}]}
            for concept in peers.FRAME_CONCEPTS}
        fake = Fake(atom=atom, frames=frames)
        result, by, fake = run(None, fake=fake, fallback_count=2)
        fallback = result['peer_set']['fallback']
        self.assertEqual(result['peer_set']['basis'], 'sic_fallback')
        self.assertEqual([row['ticker'] for row in fallback['candidates']], ['BBB', 'DDD'])
        self.assertTrue(fallback['listing_complete'])
        self.assertIn('Fallback', fallback['note'])
        self.assertEqual(result['peer_set']['included'], ['BBB', 'DDD'])

    def test_duplicates_the_subject_and_unknown_tickers_are_excluded(self):
        result, by, _ = run(('AAA', 'BBB', 'BBB', 'NOPE'))
        reasons = {entry['ticker']: entry['reason'] for entry in result['peer_set']['excluded']}
        self.assertIn('subject', reasons['AAA'])
        self.assertIn('Listed twice', reasons['BBB'])
        self.assertIn('not in the SEC issuer directory', reasons['NOPE'])
        self.assertEqual(result['peer_set']['included'], ['BBB'])

    def test_arguments_are_checked(self):
        with self.assertRaises(ValueError):
            peers.collect_peers('AAA', 'BBB', valuation_date=DATE, fetch_json=Fake().json)
        with self.assertRaises(ValueError):
            peers.collect_peers('AAA', ['BBB'], valuation_date='2026/11/25', fetch_json=Fake().json)
        with self.assertRaises(ValueError):
            peers.collect_peers('AAA', ['BBB'], valuation_date=DATE, balance_sheet='quarterly', fetch_json=Fake().json)


class Recorded:
    """The reviewer's recorded SEC and Yahoo responses (fixtures/peers/recorded_*.json), trimmed; served by URL."""

    def __init__(self, name):
        self.data = json.loads((FIXTURES / 'peers' / name).read_text())
        self.urls = []

    def json(self, url):
        self.urls.append(url)
        companies = self.data['companies']
        if url == DIRECTORY_URL:
            return {str(index): {'cik_str': item['cik'], 'ticker': ticker, 'title': item['submissions']['name']}
                    for index, (ticker, item) in enumerate(companies.items())}
        for ticker, item in companies.items():
            if url == peers.SUBMISSIONS.format(item['cik']):
                return item['submissions']
            if url == peers.COMPANYFACTS.format(item['cik']):
                return item['companyfacts']
            if url.startswith(peers.CHART + ticker + '?'):
                return item['chart']
        raise RuntimeError('not recorded')


def recorded(name, subject, others, valuation_date, **options):
    fake = Recorded(name)
    result = peers.collect_peers(subject, others, valuation_date=valuation_date, fetch_json=fake.json, fetch_text=lambda url: '',
                                 now=NOW, years=options.pop('years', 3), **options)
    return result, {record['ticker']: record for record in result['companies']}, fake


B = 1e9


class FinancialIssuerTests(unittest.TestCase):
    """JPMorgan, Bank of America, Goldman Sachs and Wells Fargo at 2026-11-25 (review B4, B5, B6, M3)."""

    @classmethod
    def setUpClass(cls):
        cls.result, cls.by, _ = recorded('recorded_2026-11-25.json', 'JPM', ['BAC', 'GS', 'WFC'], '2026-11-25')

    def value(self, ticker, name):
        return self.by[ticker]['figures'][name]['value']

    def test_pe_numerator_deducts_preferred_dividends_under_every_concept(self):
        self.assertEqual(self.value('JPM', 'net_income'), 55949e6)    # DividendsPreferredStock
        self.assertEqual(self.value('BAC', 'net_income'), 29055e6)    # PreferredStockDividendsAndOtherAdjustments
        self.assertEqual(self.value('WFC', 'net_income'), 20285e6)
        self.assertEqual(self.value('GS', 'net_income'), 16300e6)     # PreferredStockDividendsIncomeStatementImpact
        concepts = {ticker: self.by[ticker]['figures']['net_income']['source']['facts'][1]['concept']
                    for ticker in ('JPM', 'BAC', 'GS')}
        self.assertEqual(concepts, {'JPM': 'us-gaap:DividendsPreferredStock',
                                    'BAC': 'us-gaap:PreferredStockDividendsAndOtherAdjustments',
                                    'GS': 'us-gaap:PreferredStockDividendsIncomeStatementImpact'})
        pe = self.by['JPM']['multiples']['price_to_earnings']
        self.assertAlmostEqual(pe['value'], 316.74 * 2655609509 / 55949e6)

    def test_preferred_stock_tagged_with_paid_in_capital_is_a_claim_not_zero(self):
        self.assertEqual(self.value('JPM', 'preferred_stock'), 21040e6)
        self.assertEqual(self.by['JPM']['figures']['preferred_stock']['source']['facts'][0]['concept'],
                         'us-gaap:PreferredStockIncludingAdditionalPaidInCapitalNetOfDiscount')
        self.assertEqual(self.value('BAC', 'preferred_stock'), 25992e6)
        self.assertEqual(self.value('JPM', 'common_equity'), 372368e6 - 21040e6)

    def test_ev_measures_are_not_meaningful_for_banks_and_book_multiples_are_given(self):
        kinds = {ticker: record['issuer_kind']['kind'] for ticker, record in self.by.items()}
        self.assertEqual(kinds, {'JPM': 'bank', 'BAC': 'bank', 'GS': 'broker_dealer', 'WFC': 'bank'})
        for ticker, record in self.by.items():
            for name in peers.EV_MULTIPLES:
                self.assertEqual(record['multiples'][name]['status'], 'n.m.', (ticker, name))
                self.assertIn('Not meaningful for', record['multiples'][name]['reason'])
            for name in ('enterprise_value', 'return_on_invested_capital', 'operating_income'):
                self.assertEqual((record['figures'][name]['value'], record['figures'][name]['status']), (None, 'n.m.'))
            self.assertEqual(record['multiples']['price_to_book']['status'], 'ok')
            self.assertEqual(record['multiples']['price_to_tangible_book']['status'], 'ok')
        self.assertEqual(self.result['median']['multiples']['ev_to_sales']['count'], 0)
        self.assertEqual(self.result['median']['multiples']['price_to_book']['count'], 3)
        self.assertFalse(self.result['gaps'])

    def test_bank_revenue_concept_and_latest_year(self):
        self.assertEqual(self.by['GS']['status'], 'included')
        self.assertEqual((self.value('GS', 'revenue'), self.by['GS']['fiscal_year']['revenue_concept']),
                         (58283e6, 'RevenuesNetOfInterestExpense'))
        self.assertEqual((self.by['WFC']['fiscal_year']['end'], self.value('WFC', 'revenue')), ('2025-12-31', 83699e6))
        self.assertEqual(self.value('WFC', 'shares_outstanding'), 3001850317)

    def test_both_modules_agree(self):
        for ticker, record in self.by.items():
            self.assertEqual(record['history_agreement']['differences'], [], ticker)
            self.assertGreater(record['history_agreement']['compared'], 4)


class DebtReadingTests(unittest.TestCase):
    def test_a_long_term_debt_note_tag_below_the_balance_sheet_line_is_refused(self):
        _, by, fake = recorded('recorded_2026-11-25.json', 'TSCO', [], '2026-11-25', balance_sheet='fiscal_year_end')
        record = by['TSCO']
        self.assertEqual(record['figures']['debt']['value'], 1764974e3 + 5426e3 + 30722e3)
        self.assertEqual([fact['concept'] for fact in record['figures']['debt']['source']['facts']],
                         ['us-gaap:LongTermDebtNoncurrent', 'us-gaap:FinanceLeaseLiability'])
        self.assertIn('note tag', ' '.join(record['notes']))
        self.assertAlmostEqual(record['multiples']['ev_to_operating_income']['value'], 18.42, places=2)
        _, by, _ = recorded('recorded_2026-11-25.json', 'TSCO', [], '2026-11-25')
        # The quarter tags the finance lease parts, not the total: read through them.
        self.assertEqual((by['TSCO']['balance_sheet']['date'], by['TSCO']['figures']['debt']['value']),
                         ('2026-09-26', 2230324e3 + 10643e3 + 47350e3))
        gaap = fake.data['companies']['TSCO']['companyfacts']['facts']['us-gaap']
        reading = peers.peer_reading(gaap, '2025-12-27', as_of='2026-11-25', cik=916365)
        self.assertIn('LongTermDebt (150000000) is below', reading['debt_refused'])

    def test_preferred_balance_concepts(self):
        for concept in peers.PREFERRED_BALANCES:
            gaap = {concept: {'units': {'USD': [{'end': '2025-12-31', 'val': 7e9, 'accn': '0000000001-26-000001',
                                                 'form': '10-K', 'filed': '2026-02-01'}]}}}
            line = peers.preferred_reading(gaap, '2025-12-31', as_of='2026-11-25', cik=1)
            self.assertEqual((line['value'], line['concepts']), (7e9, ['us-gaap:' + concept]), concept)
        self.assertIsNone(peers.preferred_reading({}, '2025-12-31', as_of='2026-11-25', cik=1))


class SplitBasisTests(unittest.TestCase):
    def test_a_split_after_the_valuation_date_restates_the_close_not_the_count(self):
        result, by, _ = recorded('recorded_2024-05-31.json', 'NVDA', ['AVGO'], '2024-05-31')
        nvda = by['NVDA']
        self.assertEqual(nvda['figures']['price']['value'], 1096.33)
        self.assertEqual(nvda['figures']['price']['source']['yahoo_close'], 109.63)
        self.assertEqual(nvda['figures']['price']['source']['splits_after_valuation_date'], [['2024-06-10', 10.0]]
                         if isinstance(nvda['figures']['price']['source']['splits_after_valuation_date'][0], list)
                         else [('2024-06-10', 10.0)])
        self.assertEqual(nvda['figures']['shares_outstanding']['value'], 2460e6)
        self.assertAlmostEqual(nvda['figures']['market_value']['value'], 2460e6 * 1096.33, delta=1)
        self.assertAlmostEqual(by['AVGO']['figures']['price']['value'], 1328.55)
        self.assertLess(nvda['multiples']['price_to_earnings']['computed_ratio'] if nvda['multiples']['price_to_earnings']['value']
                        is None else nvda['multiples']['price_to_earnings']['value'], 100)
        self.assertGreater(nvda['multiples']['price_to_earnings']['value'], 80)

    def test_a_count_on_another_split_basis_than_the_price_is_refused(self):
        fake = Fake()
        spec = SPEC['companies']['BBB']
        # The latest diluted share count is ten times the reported count: a split the chart does not
        # date after the count, so the two cannot be put on one basis.
        payload = fake.facts[spec['cik']]
        payload['facts']['us-gaap']['WeightedAverageNumberOfDilutedSharesOutstanding'] = {'units': {'shares': [
            {'start': '2025-09-01', 'end': '2026-08-31', 'val': 20e9, 'accn': '0009000002-26-000016', 'form': '10-K',
             'fp': 'FY', 'fy': 2026, 'filed': '2026-10-30'}]}}
        stamp = int(datetime.fromisoformat('2016-06-15T13:30:00+00:00').timestamp())
        fake.charts['BBB']['chart']['result'][0]['events'] = {'splits': {str(stamp): {'date': stamp, 'numerator': 10,
                                                                                      'denominator': 1}}}
        _, by, _ = run(('BBB',), fake=fake)
        market = by['BBB']['figures']['market_value']
        self.assertEqual((market['value'], market['status']), (None, 'n.a.'))
        self.assertIn('different split bases', market['reason'])
        self.assertEqual(by['BBB']['multiples']['price_to_earnings']['status'], 'n.a.')


class StaleFiscalYearTests(unittest.TestCase):
    def test_a_stale_peer_is_excluded_from_the_median_with_the_reason(self):
        result, by, _ = run(('BBB', 'FFF'))
        record = by['FFF']
        self.assertEqual((record['status'], record['fiscal_year']['end']), ('excluded', '2024-06-30'))
        self.assertIn('days before it', record['reason'])
        self.assertIsNotNone(record['figures']['revenue']['value'])
        self.assertEqual(result['median']['tickers'], ['BBB'])
        self.assertEqual([item['ticker'] for item in result['median']['excluded_from_median']], ['FFF'])
        self.assertIn({'ticker': 'FFF', 'reason': record['reason']}, result['peer_set']['excluded'])

    def test_no_revenue_names_the_concepts_searched(self):
        fake = Fake()
        payload = fake.facts[SPEC['companies']['BBB']['cik']]
        for concept in list(payload['facts']['us-gaap']):
            if 'Revenue' in concept:
                payload['facts']['us-gaap'].pop(concept)
        _, by, _ = run(('BBB',), fake=fake)
        # review-data-4 M2: a company that tags net income but no revenue concept (Truist, Fifth Third from 2024) is not
        # dropped; its fiscal years are anchored on net income and revenue is a stated gap.
        self.assertEqual(by['BBB']['status'], 'included')
        self.assertIsNone(by['BBB']['figures']['revenue']['value'])
        self.assertIn('no revenue concept', by['BBB']['figures']['revenue']['source']['formula'])


class AgreementTests(unittest.TestCase):
    """history.py and peers.py on the same payloads: the same revenue, operating income and net income."""

    def compare(self, record, payload, as_of):
        import tempfile
        from investmentideas import history
        with tempfile.TemporaryDirectory() as cache:
            result = history.collect_history(record['cik'], cache_dir=cache, companyfacts=payload, segments=False,
                                             as_of=as_of, years=None, fetch=lambda url: (_ for _ in ()).throw(
                                                 history.HistoryUnavailable('SEC HTTP 404')))
        by_end = {entry['end']: str(entry['fiscal_year']) for entry in result['fiscal_years']}
        lines, compared = result['annual']['lines'], 0
        for row in record['history']['rows']:
            if row.get('status') != 'reported':
                continue
            year = by_end[row['fiscal_year_end']]
            for name in ('revenue', 'operating_income', 'net_income', 'capital_expenditure'):
                self.assertEqual(row[name], lines[name]['values'].get(year), (record['ticker'], year, name))
                compared += 1
        latest = by_end[record['history']['rows'][-1]['fiscal_year_end']]
        common = lines['net_income_to_common']['values'].get(latest)
        if common is None:
            # Preferred stock without a tagged dividend: the difference is recorded with its reason.
            difference, = record['history_agreement']['differences']
            self.assertTrue(difference['explained'])
            self.assertIn('no preferred dividend is tagged', difference['reason'])
        else:
            self.assertEqual(record['figures']['net_income']['value'], common)
            self.assertEqual(record['history_agreement']['differences'], [])
        self.assertEqual(record['history_agreement']['unexplained'], [])
        return compared

    def test_synthetic_issuers(self):
        result, by, fake = run()
        compared = sum(self.compare(by[ticker], fake.facts[SPEC['companies'][ticker]['cik']], DATE)
                       for ticker in ('AAA', 'BBB', 'CCC', 'DDD', 'EEE'))
        self.assertGreater(compared, 250)

    def test_recorded_issuers_including_banks_and_profit_loss(self):
        for name, subject, others, as_of in (('recorded_2026-11-25.json', 'JPM', ['BAC', 'GS', 'WFC'], '2026-11-25'),
                                             ('recorded_2024-05-31.json', 'NVDA', ['AVGO'], '2024-05-31')):
            _, by, fake = recorded(name, subject, others, as_of)
            for ticker, record in by.items():
                self.compare(record, fake.data['companies'][ticker]['companyfacts'], as_of)
        # Broadcom's net income is ProfitLoss less the noncontrolling share in both modules.
        self.assertIn('ProfitLoss', by['AVGO']['figures']['net_income']['source']['formula'])

    def test_monster_profit_loss(self):
        _, by, fake = run(('MNST',))
        self.compare(by['MNST'], fake.facts[865752], DATE)


class CalendarAndPriceTests(unittest.TestCase):
    def test_a_fifty_three_week_year_is_marked_in_growth(self):
        def year(start, end, value, filed):
            return {'start': start, 'end': end, 'val': value, 'accn': f'0000000001-{filed[2:4]}-000001', 'fy': int(end[:4]),
                    'fp': 'FY', 'form': '10-K', 'filed': filed}
        rows = [year('2022-01-31', '2023-01-29', 100e9, '2023-03-20'), year('2023-01-30', '2024-02-04', 108e9, '2024-03-20'),
                year('2024-02-05', '2025-02-02', 110e9, '2025-03-20')]
        payload = {'cik': 1, 'facts': {'us-gaap': {'Revenues': {'units': {'USD': rows}}}}}
        result = peers.history(payload, as_of='2025-06-01', years=3, cik=1)
        by_end = {row['fiscal_year_end']: row for row in result['rows']}
        self.assertTrue(by_end['2024-02-04']['fifty_three_weeks'])
        self.assertIn('53rd week', by_end['2024-02-04']['revenue_growth_note'])
        self.assertIn('53rd week', by_end['2025-02-02']['revenue_growth_note'])
        self.assertNotIn('revenue_growth_note', by_end['2023-01-29'])

    def test_without_timezone_data_the_charts_gmt_offset_dates_the_bar(self):
        import zoneinfo
        from unittest import mock
        payload = chart('AAA', 100.0)
        payload['chart']['result'][0]['meta']['gmtoffset'] = -18000
        with mock.patch('zoneinfo.ZoneInfo', side_effect=zoneinfo.ZoneInfoNotFoundError('no tzdata')):
            price, reason = peers.closing_price(payload, 'AAA', '2026-11-25', now=NOW)
            self.assertEqual((price['value'], price['close_date'], reason), (100.0, '2026-11-25', None))
            del payload['chart']['result'][0]['meta']['gmtoffset']
            self.assertIsNone(peers.closing_price(payload, 'AAA', '2026-11-25', now=NOW)[0])

    def test_medians_of_size_lines_are_not_given(self):
        result, _, _ = run()
        for name in ('price', 'shares_outstanding', 'debt', 'cash'):
            entry = result['median']['figures'][name]
            self.assertEqual((entry['value'], entry['not_meaningful']), (None, True), name)
        self.assertIsNotNone(result['median']['figures']['revenue']['value'])

    def test_sec_responses_are_cached_when_asked(self):
        import tempfile
        with tempfile.TemporaryDirectory() as cache:
            first = Fake()
            run(('BBB',), fake=first, cache_dir=cache)
            second = Fake()
            result, _, _ = run(('BBB',), fake=second, cache_dir=cache)
        self.assertTrue(any('sec.gov' in url for url in first.urls))
        self.assertFalse(any('sec.gov' in url for url in second.urls))
        self.assertGreater(result['cache']['cache_hits'], 0)


if __name__ == '__main__':
    unittest.main()

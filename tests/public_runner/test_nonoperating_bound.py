"""An omitted investment tag needs an attributable, independently replayable finding."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from investmentideas import companyfacts, inputs, research, research_inputs, valuation
from tests.public_runner.test_crit_bridge import END, IDENTITY, START, TERM, row
from tests.public_runner.test_valuation import plan


class NonoperatingBound(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.archive = self.folder / 'sources_raw'
        self.archive.mkdir()
        self.balance = dict(TERM, CashAndCashEquivalentsAtCarryingValue=10, InventoryNet=200,
                            OtherAssetsCurrent=30, AssetsCurrent=240, PropertyPlantAndEquipmentNet=450,
                            OtherAssetsNoncurrent=85, Assets=775, InvestmentsFairValueDisclosure=50)
        self.day = '2026-11-06'
        self.excerpt = 'Securities in other assets are held to pay the employee benefit obligation.'
        self.terms = dict(analyst='Reviewer', rationale='No separate credit for assets set aside for benefits.',
                          evidence=dict(facts='S8', filing='S9', excerpts=[self.excerpt]))
        self.prepare()

    def prepare(self, *, extra=None):
        tags = {k: {'units': {'USD': [row(v)]}} for k, v in self.balance.items()}
        tags['RevenueFromContractWithCustomerExcludingAssessedTax'] = {'units': {'USD': [row(1000, start=START)]}}
        for k, v in [('CommonStockSharesOutstanding', 1000), ('WeightedAverageNumberOfSharesOutstandingBasic', 950),
                     ('WeightedAverageNumberOfDilutedSharesOutstanding', 960)]:
            tags[k] = {'units': {'shares': [row(v, start=None if k == 'CommonStockSharesOutstanding' else START)]}}
        if extra:
            tags['OtherAssetsCurrent']['units']['USD'].append(extra)
        payload = dict(cik=IDENTITY['cik_str'], entityName=IDENTITY['title'], facts={'us-gaap': tags})
        facts = companyfacts.normalize_companyfacts(payload, identity=IDENTITY, source_id='S8',
                                                    as_of=self.day, entity_record_complete=True)
        raw = json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()
        (self.archive / 'S8.json').write_bytes(raw)
        facts.update(archive='sources_raw/S8.json', archive_sha256=hashlib.sha256(raw).hexdigest())
        html = '<html><body><p>' + self.excerpt + '</p></body></html>'
        (self.archive / 'S9.html').write_bytes(html.encode())
        metadata = dict(cik=IDENTITY['cik_str'], filingDate=row(0)['filed'], reportDate=END, form='10-K',
                        accessionNumber=row(0)['accn'], primaryDocument='accounts.htm')
        filing = dict(id='S9', kind='sec_filing', source_tier='regulatory_primary', archive='sources_raw/S9.html',
                      url='https://www.sec.gov/Archives/edgar/data/123456/000119312526123456/accounts.htm',
                      archive_sha256=hashlib.sha256(html.encode()).hexdigest(),
                      data=dict(metadata=metadata, cleaned_text_sha256=hashlib.sha256(
                          research.html_to_text(html).encode()).hexdigest()))
        self.sources = [facts, filing]
        self.plan, _ = inputs.pin_reported_inputs(dict(plan(), valuation_date=self.day, source_refs={}), self.sources)
        self.result = valuation.evaluate(self.plan)

    def bound(self):
        return research_inputs.nonoperating_bound(self.plan, self.result, self.sources, self.folder, **self.terms)

    def test_bound_replays_book_value_once_without_promoting_the_assumption(self):
        before = copy.deepcopy((self.plan, self.result, self.sources))
        bound = self.bound()
        self.assertEqual((self.plan, self.result, self.sources), before)
        self.assertEqual(json.loads(json.dumps(bound)), bound)
        self.assertEqual(bound['kind'], 'assumption')
        self.assertEqual(bound['sources'], ['S8', 'S9'])
        self.assertEqual(bound['upper_amount'], 115)
        self.assertEqual(bound['diluted_shares'], 1010)
        self.assertAlmostEqual(bound['upper_per_share'], 115 / 1010)
        self.assertAlmostEqual(bound['stressed_per_share'] - bound['base_per_share'], 115 / 1010)
        self.assertIn('USD 0.12', bound['statement'])
        self.assertIn('Reviewer', bound['statement'])
        trace = research_inputs.trace(self.plan, self.result, self.sources)
        self.assertEqual(len(bound['inputs']), 4)
        for pointer, value in bound['inputs'].items():
            self.assertIn(pointer, trace['unresolved'])
            self.assertEqual(value, 0)

    def test_reported_or_ambiguous_assets_cannot_be_assumed_away(self):
        original = self.balance
        for changes in ({'LongTermInvestments': 0}, {'EquityMethodInvestments': 3}, {'Assets': 785},
                        {'OtherAssetsCurrent': -5}, {'AssetsCurrent': 250}, {'InvestmentsFairValueDisclosure': 116}):
            with self.subTest(changes=changes):
                self.balance = dict(original, **changes)
                self.prepare()
                with self.assertRaises(ValueError):
                    self.bound()

    def test_trace_changes_only_the_four_aliases_on_fresh_archive_replay(self):
        self.plan['unverified'] = 0
        args = self.plan, self.result, self.sources
        before = research_inputs.trace(*args)
        self.assertNotIn('asset_review', before)
        request = dict(self.terms, folder=self.folder)
        after = research_inputs.trace(*args, asset_review=request)
        bound = self.bound()
        self.assertEqual(after['asset_review'], bound)
        self.assertEqual(json.loads(json.dumps(after)), after)
        self.assertIn('/unverified', after['unresolved'])
        self.assertEqual(set(before['unresolved']) - set(after['unresolved']), set(bound['inputs']))
        for pointer, item in before['inputs'].items():
            expected = dict(value=0, kind='assumption', sources=['S8', 'S9']) if pointer in bound['inputs'] else item
            self.assertEqual(after['inputs'][pointer], expected)
        self.assertEqual(before, research_inputs.trace(*args))
        with self.assertRaises(ValueError):
            research_inputs.trace(*args, asset_review=bound)
        (self.archive / 'S8.json').unlink()
        with self.assertRaises(ValueError):
            research_inputs.trace(*args, asset_review=request)

    def test_unselected_raw_fact_blocks_an_assumption_and_missing_lines_stay_unknown(self):
        facts = self.sources[0]
        archive = self.archive / 'S8.json'
        payload = json.loads(archive.read_bytes())
        payload['facts']['us-gaap']['OtherLongTermInvestments'] = {'units': {'USD': [row(7)]}}
        raw = json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()
        archive.write_bytes(raw)
        facts['archive_sha256'] = facts['data']['canonical_payload_sha256'] = hashlib.sha256(raw).hexdigest()
        with self.assertRaisesRegex(ValueError, 'reported investment concepts'):
            self.bound()
        del self.balance['OtherAssetsNoncurrent']
        self.balance['Assets'] -= 85
        self.prepare()
        with self.assertRaises(ValueError):
            self.bound()

    def test_later_disagreement_blocks_only_after_publication(self):
        self.prepare(extra=row(50, filed='2026-12-01', form='10-Q', accn='0001193125-26-100001'))
        self.assertEqual(self.bound()['upper_amount'], 115)
        self.prepare(extra=row(50, filed='2026-10-15', form='10-Q', accn='0001193125-26-100001'))
        with self.assertRaisesRegex(ValueError, 'conflicting'):
            self.bound()

    def test_reject_unattributed_stale_or_invented_evidence(self):
        for record, key, value in (
            (self.terms, 'analyst', ''), (self.terms, 'rationale', 'unknown'),
            (self.terms['evidence'], 'excerpts', ['Fabricated evidence about investments']),
            (self.sources[1]['data']['metadata'], 'cik', 567890),
            (self.sources[1]['data']['metadata'], 'filingDate', '2026-12-31'),
            (self.sources[1], 'source_tier', 'secondary'),
            (self.plan['reported_inputs']['actuals'], 'nonoperating_assets', 3),
            (self.plan['nonoperating_assets_bridge'], 'nonoperating_assets', False),
            (self.plan['source_refs'], 'nonoperating_assets', ['S8']),
            (self.result['scenarios']['base'], 'per_share_value', 50),
            (self.result['scenarios']['base'], 'diluted_shares', 1000),
        ):
            with self.subTest(key=key):
                old, record[key] = record[key], value
                with self.assertRaises(ValueError):
                    self.bound()
                record[key] = old
        self.sources.append(self.sources[1])
        with self.assertRaises(ValueError):
            self.bound()

    def test_missing_or_altered_archives_fail_closed(self):
        for name in ('S8.json', 'S9.html'):
            with self.subTest(name=name):
                archive = self.archive / name
                raw = archive.read_bytes()
                archive.write_bytes(raw + b' ')
                with self.assertRaises(ValueError):
                    self.bound()
                archive.unlink()
                with self.assertRaises(ValueError):
                    self.bound()
                archive.write_bytes(raw)

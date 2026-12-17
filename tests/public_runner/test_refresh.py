"""The refresh planner uses only dated, local evidence."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from investmentideas.refresh import plan_refresh
from investmentideas.backtest import edition_decision


class RefreshTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.packet = Path(temp.name)
        issued = '2024-01-01'
        self.ledger = [dict(id=str(i), issued=issued, due='2024-02-01' if i < 3 else '2025-01-01',
                            metric='Annual volume in cases', unit='cases', target=20, tolerance=1,
                            source='Annual volume report') for i in range(5)]
        owner = {'quote_date': '2023-12-29', 'valuation_date': issued,
                 'market_price': 100, 'currency': 'USD',
                 '5': {'buffered_entry': 92}, '10': {'buffered_entry': 80}}
        self.record = dict(ticker='TEST', issued_on=issued, forecasts=self.ledger, owner=owner)
        self.save()

    def save(self):
        for name, data in [('standard', self.record), ('forecast-ledger', self.ledger)]:
            (self.packet / (name + '.json')).write_text(json.dumps(data), encoding='utf-8')

    def plan(self, *events, day='2024-01-31', observations=()):
        return plan_refresh(self.packet, as_of=day, updates=dict(
            ticker='TEST', events=list(events), observations=list(observations)))

    def test_backstop_is_a_source_check_without_fabricated_results(self):
        for row in self.ledger:
            row['due'] = '2025-01-01'
        self.save()
        self.assertEqual(self.plan(day='2024-03-30')['action'], 'monitor')
        result = plan_refresh(self.packet, as_of='2024-03-31')
        self.assertTrue(result['stale'])
        self.assertEqual(result['action'], 'check_sources')
        self.assertEqual(result['triggers'], [])
        self.assertEqual(len(result['forecasts']['pending']), 5)

    def test_edition_specific_review_dates_do_not_imply_failed_tests(self):
        self.record.update(competition=None, risk=None, owner=None)
        self.record['constraints'] = dict(review_by='2024-01-31', indicator='Orders below 10')
        self.save()
        result = self.plan()
        self.assertEqual(result['action'], 'event_review')
        self.assertTrue(result['checks'][0]['due'])
        self.assertEqual(result['triggers'], [])
        with self.assertRaises(ValueError):
            self.plan(dict(kind='price', published='2024-01-31', price=120, source='Close'))

    def test_linked_prices_replace_illustrations_and_withheld_stays_withheld(self):
        def action(price):
            return self.plan(dict(kind='price', published='2024-01-16', price=price, source='Close'))['action']
        for key in ('5', '10'):
            entries = {'5': dict(entry=77), '10': dict(entry=75)}
            entries[key] = dict(entry=96)
            self.record.update(presentation=2, economic_link=dict(horizons=entries))
            self.save()
            self.assertEqual(action(96), 'price_review')
            self.assertEqual(action(95), 'price_review')
            self.assertEqual(action(96.01), 'monitor')
        self.record['economic_link']['horizons']['10']['entry'] = 76
        self.save()
        self.assertEqual(action(91), 'monitor')
        del self.record['economic_link']['horizons']['10']
        self.save()
        with self.assertRaisesRegex(ValueError, 'both computed'):
            action(91)
        self.record['economic_link'] = None
        self.save()
        self.assertEqual(action(91), 'monitor')
        self.assertEqual(action(85), 'price_review')

    def test_priority_and_price_thresholds(self):
        event = dict(published='2024-01-31', source='Issuer release')
        for fields, action in [
                (dict(kind='results'), 'quarterly_review'),
                (dict(kind='filing', form='10-Q'), 'quarterly_review'),
                (dict(kind='material'), 'event_review'),
                (dict(kind='filing', form='8-K'), 'event_review'),
                (dict(kind='price', price=114.99), 'monitor'),
                (dict(kind='price', price=115), 'price_review'),
                (dict(kind='price', price=92), 'price_review')]:
            with self.subTest(fields=fields):
                self.assertEqual(self.plan(dict(event, **fields))['action'], action)
        for form in ('10-K', '20-F', '40-F', '10-K/A'):
            result = self.plan(dict(event, kind='filing', form=form), dict(event, kind='results'))
            self.assertEqual(result['action'], 'annual_rebuild')
            self.assertEqual(len(result['triggers']), 2)

    def test_missing_link_cannot_restore_illustrative_entries(self):
        event = dict(kind='price', published='2024-01-16', source='Close', price=91)
        self.assertEqual(self.plan(event)['action'], 'price_review')
        for marker in ('owner_model', 'decision_path', 'payout_comparison', 'presentation', 'research'):
            with self.subTest(marker=marker):
                self.record[marker] = None
                self.save()
                with self.assertRaisesRegex(ValueError, 'Missing computed owner decision'):
                    self.plan(event)
                del self.record[marker]
        self.save()
        (self.packet / 'memo.md').write_text('Owner return and entry price withheld pending a reconciliation')
        with self.assertRaisesRegex(ValueError, 'Missing computed owner decision'):
            self.plan(event)

    def test_no_lookahead_mismatched_or_undocumented_events(self):
        event = dict(kind='results', published='2024-01-20', source='Filing')
        for change in [dict(published='2024-02-01'), dict(published='2024-01-01'),
                       dict(source=' '), dict(kind='unknown'), dict(kind='price', price=False),
                       dict(kind='price', price=10, currency='EUR')]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.plan(dict(event, **change))
        with self.assertRaises(ValueError):
            plan_refresh(self.packet, as_of='2024-02-01', updates={'ticker': 'OTHER'})
        with self.assertRaises(ValueError):
            self.plan(day='2023-12-31')
        self.record['owner']['quote_date'] = '2024-01-03'
        self.save()
        with self.assertRaises(ValueError):
            self.plan()

    def test_due_observations_are_scored_separately_from_frozen_targets(self):
        before = {p: p.read_bytes() for p in self.packet.iterdir()}
        observation = dict(id='0', published='2024-02-01', actual=21, unit='cases', source='Report')
        with self.assertRaises(ValueError):
            self.plan(observations=[observation])
        result = self.plan(day='2024-02-01', observations=[observation, dict(observation, id='1', actual=18)])
        queue = result['forecasts']
        self.assertEqual([r['status'] for r in queue['graded']], ['hit', 'miss'])
        self.assertEqual([r['id'] for r in queue['awaiting']], ['2'])
        self.assertEqual(len(queue['pending']), 2)
        self.assertEqual(before, {p: p.read_bytes() for p in self.packet.iterdir()})

    def test_forecasts_cannot_be_backdated_or_changed_in_one_copy(self):
        self.ledger[0]['issued'] = '2023-12-31'
        self.save()
        with self.assertRaises(ValueError):
            self.plan()
        self.ledger[0]['issued'] = '2024-01-01'
        self.record['forecasts'] = [dict(row, target=19) for row in self.ledger]
        self.save()
        with self.assertRaises(ValueError):
            self.plan()

    def test_legacy_call_cannot_use_a_later_valuation_quote_or_filing(self):
        for name in ('assumptions.json', 'valuation.json', 'input-map.json'):
            (self.packet / name).write_text('{}')
        memo = self.packet / 'memo.md'
        memo.write_text('Year-end sales rose 15% [S1].')
        source = dict(id='S1', kind='sec_filing', published_at='2023-12-31')
        register = self.packet / 'sources.json'
        register.write_text(json.dumps([source]))
        args = dict(ticker='TEST', issuer='ID-1', call='buy')
        self.assertEqual(edition_decision(self.packet, **args)['issued'], '2024-01-01')
        future = '2025-01-01'
        for name, data in [('valuation', dict(valuation_date=future)),
                           ('assumptions', dict(input_dates=dict(market_price=dict(observed_at=future)))),
                           ('sources', [dict(source, published_at=future)])]:
            path = self.packet / (name + '.json')
            old = path.read_bytes()
            path.write_text(json.dumps(data))
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'unavailable'):
                edition_decision(self.packet, **args)
            path.write_bytes(old)
        memo.write_text('Year-end sales rose 15%.')
        (self.packet / 'assumptions.json').write_text(json.dumps(dict(source_refs=dict(revenue=['S1']))))
        register.write_text(json.dumps([dict(source, published_at=future)]))
        with self.assertRaisesRegex(ValueError, 'Cited evidence'):
            edition_decision(self.packet, **args)

    def test_explicit_call_binds_the_original_edition_and_never_infers_from_prose(self):
        for name in ('memo.md', 'assumptions.json', 'sources.json', 'valuation.json', 'input-map.json'):
            (self.packet / name).write_text('{}')
        args = dict(ticker='TEST', issuer='ID-1', call='pass')
        row = edition_decision(self.packet, **args)
        self.assertEqual(row['issued'], '2024-01-01')
        self.assertEqual(row['signal'], row['issued'])
        self.assertEqual(row['call'], 'pass')
        (self.packet / 'memo.md').write_text('Revised')
        edited = edition_decision(self.packet, **args)
        self.assertNotEqual(row['evidence_sha256'], edited['evidence_sha256'])
        for changes in (dict(ticker='ABC'), dict(call='hold')):
            with self.assertRaises(ValueError):
                edition_decision(self.packet, **dict(args, **changes))
        self.record['owner']['valuation_date'] = '2024-01-02'
        self.save()
        with self.assertRaises(ValueError):
            edition_decision(self.packet, **args)

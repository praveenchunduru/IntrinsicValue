"""Offline initiation checks with a historical model and synthetic analyst decisions."""
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from investmentideas import core, initiation, memo_standard, pipeline, report_eval
from tests.public_runner.test_memo_standard import edition
from tests.public_runner.test_owner_evidence import example as owner_example
from tools import deliver_memos


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


class InitiationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        plan, result, memo = deliver_memos.example('KO')
        cls.original = {'memo.md': memo, 'assumptions.json': json.dumps(plan),
                        'valuation.json': json.dumps(result),
                        'sources.json': json.dumps(deliver_memos.load('KO', 'sources')),
                        'report-inputs/history.json': json.dumps(deliver_memos.load('KO', 'history'))}

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / 'report-inputs').mkdir()
        for name, text in self.original.items():
            (self.folder / name).write_text(text, encoding='utf-8')
        self.stage = self.folder / 'initiation-stage.json'
        fixture = edition()
        started = datetime.now(timezone.utc)
        self.thesis = dict(fixture['thesis'], ticker='KO', approved_on=(started.date()-timedelta(days=1)).isoformat())
        self.marker = dict(started_at=started.isoformat(), thesis_sha256=pipeline._digest(self.thesis))
        self.save('thesis', self.thesis)
        self.save('run-identity', self.marker)
        self.save('opposition', fixture['opposition'])
        self.save('state', dict(ticker='KO', complete=True, quality_status='needs_review', ledger=['PRIVATE_SESSION']))
        transport = patch.object(core, 'request_json', side_effect=AssertionError('Unexpected provider request'))
        self.request = transport.start()
        self.addCleanup(transport.stop)

    def save(self, name, value):
        path = self.folder / (name + '.json')
        path.write_text(json.dumps(value), encoding='utf-8')
        return path

    def prepare(self):
        return initiation.prepare(self.folder, .1, .15)

    def cli(self, expected, *options):
        with redirect_stdout(StringIO()) as out:
            code = initiation.main([str(self.folder), '--hurdle', '.1', '--buffer', '.15', *options])
        self.assertEqual(code, expected, out.getvalue())
        return out.getvalue() if code == 1 else json.loads(out.getvalue())

    def draft(self):
        # Use synthetic prose for the two actual counterfactuals in the dated KO fixture.
        draft = edition()['package']
        draft['headline'] = 'Delivery costs reduce margins'
        draft['owner'] = owner_example()[2]
        for path in draft['owner']['paths'].values():
            path['basis'] = path['basis'].replace('[S1]', '[S2]')
        for forecast in draft['forecasts']:
            forecast.pop('issued')
            forecast['due'] = (datetime.now(timezone.utc).date() + timedelta(days=365)).isoformat()
        for key in ('reported', 'cruxes', 'evidence_heading', 'ticker'):
            draft.pop(key)
        cases = ('recurring_charges_margin', 'slower_volume_growth')
        draft['sections'] = [
            dict(row, case=case, metric='operating_margin', reference_class='Regional distributors',
                 comparison='Historical margins fell by 3 points [S2].', paragraphs=['Delivery costs rose [S2].'],
                 inputs=['/scenarios/base/growth_rates/*', '/actuals/revenue'])
            for row, case in zip(draft.pop('findings'), cases)]
        return draft

    def test_dry_run_is_private_stable_and_requires_fresh_confirmation(self):
        before = set(self.folder.iterdir())
        preview = self.cli(0, '--dry-run')
        self.assertEqual(preview, self.cli(0, '--dry-run'))
        self.assertEqual(before, set(self.folder.iterdir()))
        data = self.prepare()
        self.assertEqual(preview['prompt_bytes'], len(data['prompt'].encode()))
        self.assertEqual(preview['cases'], [row['case'] for row in data['trace']['cruxes']])
        self.assertTrue(preview['has_thesis'] and preview['has_challenge'])
        for private in ('PRIVATE_SESSION', self.thesis['approved_by']):
            self.assertNotIn(private, data['prompt'])
            self.assertNotIn(private, json.dumps(preview))
        self.assertNotEqual(preview['key'], initiation.prepare(self.folder, .11, .15)['key'])
        self.assertNotEqual(preview['key'], initiation.prepare(self.folder, .1, .16)['key'])
        (self.folder / 'memo.md').write_text('Revised research.', encoding='utf-8')
        with patch.object(core, 'Router') as router:
            self.cli(1, '--budget', '2', '--confirm', preview['key'])
            self.cli(1, '--budget', '2')
            router.assert_not_called()
        self.assertFalse(self.stage.exists())

    def test_bad_policy_approval_or_challenge_stops_before_provider_access(self):
        for hurdle, buffer in ((math.nan, 0), (0, math.inf), (-.1, 0), (0, 1), (True, .1)):
            with self.subTest(hurdle=hurdle, buffer=buffer), self.assertRaises(ValueError):
                initiation.prepare(self.folder, hurdle, buffer)
        with patch.object(core, 'Router') as router:
            data = self.prepare()
            for budget in (0, -1, 101, math.nan, math.inf, True):
                with self.subTest(budget=budget), self.assertRaises(ValueError):
                    initiation._generate(self.folder, data, budget)
            for marker in ({}, dict(self.marker, thesis_sha256='changed'),
                           dict(self.marker, started_at='2020-02-08T08:00:00Z'),
                           dict(self.marker, started_at='2020-02-10T08:00:00')):
                self.save('run-identity', marker)
                with self.subTest(marker=marker), self.assertRaises(ValueError):
                    initiation._generate(self.folder, self.prepare(), 2)
            self.save('run-identity', self.marker)
            for challenge in ({}, dict(edition()['opposition'], opponent=' analyst a '),
                              dict(edition()['opposition'], opponent='Analyst  A'),
                              dict(edition()['opposition'], opponent='Analyst A\ufe0f'),
                              dict(edition()['opposition'], opponent='Analyst A\u034f'),
                              dict(edition()['opposition'], opponent='Analyst A\u200b'),
                              dict(edition()['opposition'], opponent=core.MODELS['balanced'][1]+'\u200b'),
                              dict(edition()['opposition'], opponent=core.MODELS['balanced'][1])):
                self.save('opposition', challenge)
                with self.subTest(challenge=challenge), self.assertRaises(ValueError):
                    initiation._generate(self.folder, self.prepare(), 2)
            router.assert_not_called()
        self.assertFalse(self.stage.exists())

    @patch.object(core, 'Router')
    def test_inconsistent_issuer_blocks_billing_and_offline_mislabeling(self, router):
        def rejected():
            data = self.prepare()
            with self.assertRaises(ValueError):
                initiation._generate(self.folder, data, 2)
            with self.assertRaises(ValueError):
                initiation.compose(data, self.draft())
        self.save('state', dict(ticker='AAPL', complete=True))
        rejected()
        wrong = dict(self.thesis, ticker='AAPL')
        self.save('thesis', wrong)
        self.save('run-identity', dict(self.marker, thesis_sha256=pipeline._digest(wrong)))
        rejected()  # Even a matching run and signed thesis cannot relabel KO's sources.
        router.assert_not_called()
        self.assertFalse(self.stage.exists())

    @patch.object(core, 'Router')
    def test_broken_arithmetic_replay_or_quote_stops_before_provider_access(self, router):
        for field in ('price', 'currency', 'quote'):
            value = json.loads(self.original['valuation.json'])
            plan = json.loads(self.original['assumptions.json'])
            if field == 'price':
                value['scenarios']['base']['per_share_value'] = 9999.99
            elif field == 'currency':
                value['currency'] = 'EUR'
            else:
                plan['input_dates']['market_price']['observed_at'] = '2026-11-24'
            self.save('valuation', value)
            self.save('assumptions', plan)
            data = self.prepare()
            with self.subTest(field=field), self.assertRaises(ValueError):
                initiation._generate(self.folder, data, 2)
        router.assert_not_called()
        self.assertFalse(self.stage.exists())

    @patch.object(core, 'Router')
    def test_fiscal_year_end_dcf_keeps_dates_visible_offline_and_stops_payment(self, router):
        plan = json.loads(self.original['assumptions.json'])
        plan.pop('valuation_timing')
        self.save('assumptions', plan)
        self.save('valuation', pipeline._evaluate(plan))
        data = self.prepare()
        with self.assertRaises(ValueError):
            initiation._generate(self.folder, data, 2)
        router.assert_not_called()
        self.assertFalse(self.stage.exists())
        body, _, _ = initiation.compose(data, self.draft())
        self.assertIn('KO · COCA COLA CO', body)
        self.assertIn('on 2026-11-25 · DCF as of 2025-12-31 · Model dated 2026-11-27', body)
        self.assertIn('do not support a current price comparison', body)

    def provider(self, answer):
        """Exercise the real router, replacing only the two HTTP endpoints."""
        def request(url, **kwargs):
            model = core.MODELS['balanced'][1]
            if url == core.BASE + '/models':
                return dict(data=[dict(id=model, pricing=dict(prompt='0.000001', completion='0.000002'))])
            self.assertEqual(url, core.BASE + '/chat/completions')
            self.assertEqual(kwargs['payload']['model'], model)
            row, = read(self.stage)['ledger']
            self.assertEqual((row['stage'], row['status']), ('initiation', 'pending'))
            self.assertGreater(row['charged_or_reserved_usd'], 0)
            self.assertEqual(row['reserved_usd'], row['charged_or_reserved_usd'])
            if isinstance(answer, Exception):
                raise answer
            return dict(choices=[dict(finish_reason='stop', message=dict(content=answer))], usage=dict(cost=.04))
        self.request.side_effect = request
        return patch.dict(os.environ, OPENROUTER_API_KEY='TEST_ONLY_DUMMY_KEY')

    def test_single_charge_cached_answer_and_no_reuse_after_research_changes(self):
        data, draft = self.prepare(), self.draft()
        with self.provider(json.dumps(draft)):
            with self.assertRaises(core.BudgetExceeded):
                initiation._generate(self.folder, data, .0001)
            self.assertFalse(self.stage.exists())
            self.assertEqual(self.request.call_count, 1)
            self.assertEqual(initiation._generate(self.folder, data, 2), draft)
        self.assertEqual(self.request.call_count, 3)
        self.request.reset_mock()
        self.assertEqual(initiation._generate(self.folder, data, 2), draft)
        self.assertNotIn('TEST_ONLY_DUMMY_KEY', self.stage.read_text(encoding='utf-8'))
        row, = read(self.stage)['ledger']
        self.assertEqual((row['status'], row['charged_or_reserved_usd']), ('complete', .04))
        with self.assertRaises(ValueError):
            initiation._generate(self.folder, initiation.prepare(self.folder, .11, .15), 2)
        self.request.assert_not_called()

    def test_uncertain_request_retains_hold_and_cannot_retry(self):
        data = self.prepare()
        with self.provider(TimeoutError('PRIVATE_PROVIDER_BODY')):
            args = ('--budget', '2', '--confirm', data['key'])
            self.assertNotIn('PRIVATE_PROVIDER_BODY', self.cli(1, *args))
            before = self.stage.read_bytes()
            self.cli(1, *args)
            self.assertEqual(before, self.stage.read_bytes())
        row, = read(self.stage)['ledger']
        self.assertEqual(row['status'], 'pending')
        self.assertGreater(row['charged_or_reserved_usd'], 0)
        self.assertEqual(self.request.call_count, 2)

    def test_invalid_paid_answer_is_never_rebilled_or_echoed(self):
        with self.provider('{"headline":"PRIVATE_PROVIDER_BODY","headline":"duplicate"}'):
            args = ('--budget', '2', '--confirm', self.prepare()['key'])
            for attempt in range(2):
                self.assertNotIn('PRIVATE_PROVIDER_BODY', self.cli(1, *args))
        row, = read(self.stage)['ledger']
        self.assertEqual(row['charged_or_reserved_usd'], .04)
        self.assertEqual(self.request.call_count, 2)

    def test_damaged_ledger_blocks_payment_and_survives_replay(self):
        self.stage.write_text('{"ledger":[', encoding='utf-8')
        args = ('--budget', '2', '--confirm', self.prepare()['key'])
        with patch.object(core, 'Router') as router:
            self.cli(1, *args)
            self.cli(2, '--record', str(self.save('draft', self.draft())))
            router.assert_not_called()
        self.assertEqual(self.stage.read_text(encoding='utf-8'), '{"ledger":[')

    def test_same_verified_supply_anchor_reaches_author_manuscript_and_auditor(self):
        import hashlib
        from tests.public_runner.test_supply_chain import hearing, evidence
        text = ('Opening material. '*319 + 'The Juno facility supplies all boards to the Pacific region. '
                'A single-source supplier builds the boards.')
        source = evidence()
        source['data'].update(coverage_type='investor_day',
                              excerpts=[{'text':'A fabricated supplier builds imaginary components.'}])
        source.update(id='S905', archive='sources_raw/S905.txt',
                      archive_sha256=hashlib.sha256(text.encode()).hexdigest())
        (self.folder/'sources_raw').mkdir()
        (self.folder/source['archive']).write_bytes(text.encode())
        self.save('sources',read(self.folder/'sources.json')+[source])
        data = self.prepare()
        self.assertIn(hearing()['anchor'],data['prompt'])
        self.assertNotIn('A fabricated supplier',data['prompt'])
        draft = self.draft()
        draft['supply_chain'] = json.loads(json.dumps(hearing()).replace('S21','S905'))
        target, report = initiation.build(self.folder,data,draft)
        self.assertFalse([s for s in report['risk']['issues'] if s.startswith('supply')])
        receipt = target/'supply-evidence.txt'
        self.assertEqual(receipt.read_bytes(),text.encode())
        receipt.write_bytes(text.replace('Juno','June').encode())
        changed = report_eval.evaluate(target,'operating',require_ready=True)
        self.assertNotEqual(changed['snapshot'],report['snapshot'])
        self.assertTrue(any(s.startswith('supply') for s in changed['risk']['issues']))

    def test_missing_recent_annual_and_combined_claims_hold_an_operating_edition(self):
        sources = read(self.folder / 'sources.json')
        annual = next(s for s in sources if s.get('data', {}).get('metadata', {}).get('form') == '10-K')
        annual['data']['metadata'].update(reportDate='2016-12-31', filingDate='2017-02-28')
        facts = next(s for s in sources if s.get('kind') == 'sec_facts')['data']['reported_facts']
        base = read(self.folder / 'valuation.json')['scenarios']['base']
        for tag in ('UnrecognizedTaxBenefits', 'LossContingencyEstimateOfPossibleLoss'):
            facts.append(dict(concept='us-gaap:' + tag, unit='iso4217:USD', instant='2025-12-31',
                              filing_date='2026-03-01', value=.03 * base['equity_value']))
        self.save('sources', sources)
        directory, report = initiation.build(self.folder, self.prepare(), self.draft())
        problems = {(row['area'], row['id']) for row in report['issues']}
        self.assertIn(('evidence', 'annual filing'), problems)
        self.assertIn(('risk', 'unreconciled claim'), problems)
        self.assertEqual(report['decision'], 'hold')
        self.assertEqual(read(directory / 'valuation.json')['scenarios']['base'], base)

    def test_trading_thresholds_outside_the_lead_cannot_bypass_the_hold(self):
        from investmentideas import decision_link
        data = self.prepare()
        for field in ('paragraph', 'basis'):
            draft = self.draft()
            if field == 'paragraph':
                draft['sections'][0]['paragraphs'].append('**Buy** below $21.34 per share.')
            else:
                draft['owner']['paths']['base']['basis'] += ' The entry ceiling is USD 25.11.'
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'entry prices'):
                initiation.build(self.folder, data, draft)
        from investmentideas import fieldwork
        chapters = [dict(id=topic, title='Evidence for '+topic,
                         text=f'The {topic} study shows more orders from repeat customers last year [S2]. Buy below $21.34.')
                    for topic in fieldwork.CORE]
        with self.assertRaisesRegex(ValueError, 'entry prices'):
            initiation.build(self.folder, data, self.draft(), studies=chapters)
        for text in ('Entry price — €36', 'Buy at or below 40 dollars', 'Buy KO below US$22',
                     'Reopen under £31', 'The buffered price is $15.', 'Purchase ceiling $30.',
                     'Buy KO at $30.', '| Horizon | **Entry price** |\n|---|---|\n| 5y | $30 |'):
            self.assertTrue(decision_link.entry_claim(text), text)
        self.assertFalse(decision_link.entry_claim(
            'A broker rates the stock Buy with a $45 target. Directors bought at $42 [S2]. Retailers sell cases at $25.'))
        target, _ = initiation.build(self.folder, data, self.draft())
        with (target/'memo.md').open('a',encoding='utf-8') as stream:
            stream.write('\nAn appendix. Buy below $23.45.\n')
        audit = report_eval.evaluate(target,'operating',require_ready=True)
        self.assertIn('withheld prices', [i['id'] for i in audit['issues']])

    def test_offline_edition_preserves_history_private_state_and_open_findings(self):
        draft = self.draft()
        args = ('--record', str(self.save('draft', draft)))
        result = self.cli(2, *args)
        folder = Path(result['folder'])
        self.assertEqual(folder.parent, self.folder)
        self.assertEqual(self.cli(2, *args), result)
        self.assertEqual(read(folder / 'analyst.json'), draft)
        self.assertFalse((folder / 'state.json').exists())
        self.assertFalse(self.stage.exists())
        for file in folder.iterdir():
            self.assertNotIn(b'PRIVATE_SESSION', file.read_bytes(), file.name)
        self.assertIn('<svg', (folder / 'memo.html').read_text(encoding='utf-8'))
        report = read(folder / 'evaluation.json')
        self.assertEqual(report, report_eval.evaluate(folder, 'operating', require_ready=True))
        self.assertEqual(report['decision'], 'hold')
        self.assertEqual(result['open_items'], len(report['issues']))
        self.assertTrue({'review', 'judge','risk'} <= {i['area'] for i in report['issues']})
        self.assertEqual(report['risk']['decision'],'hold')
        self.assertTrue(any(i.startswith('supply') for i in report['risk']['issues']))
        self.assertTrue(report['standard']['gates']['cruxes'])
        for gate in ('history', 'thesis', 'owner_returns', 'forecasts', 'opposing_case'):
            self.assertFalse(report['standard']['gates'][gate], gate)
        plan = read(folder / 'assumptions.json')
        record = read(folder / 'standard.json')
        self.assertEqual(record['forecasts'], read(folder / 'forecast-ledger.json'))
        self.assertEqual({f['issued'] for f in record['forecasts']}, {datetime.now(timezone.utc).date().isoformat()})
        self.assertGreaterEqual(len(record['cruxes'][0]['history']), 10)
        self.assertEqual(record['reported']['/actuals/revenue']['value'], plan['actuals']['revenue'])
        rates = plan['scenarios']['base']['growth_rates']
        mapped = {f'/scenarios/base/growth_rates/{k}': v for k, v in enumerate(rates)}
        mapped['/actuals/revenue'] = plan['actuals']['revenue']
        self.assertEqual(record['findings'][0]['inputs'], mapped)
        stored = folder / 'standard.json'
        original = stored.read_bytes()
        for field in ('decision_facts', 'decision_exhibits'):
            stored.write_text(json.dumps(dict(record, **{field: ['invented']})), encoding='utf-8')
            reviewed = report_eval.evaluate(folder, 'operating', require_ready=True)
            self.assertTrue(any(field in i['reason'] for i in reviewed['issues']))
            stored.write_bytes(original)
        extra = folder / 'state.json'
        extra.write_text('{}', encoding='utf-8')
        self.cli(1, *args)
        extra.unlink()
        (folder / 'memo.md').write_text('Manual edit.', encoding='utf-8')
        self.cli(1, *args)
        self.assertEqual((folder / 'memo.md').read_text(encoding='utf-8'), 'Manual edit.')
        self.assertEqual((self.folder / 'memo.md').read_text(encoding='utf-8'), self.original['memo.md'])

    def test_owner_policy_is_locked_and_quote_alone_cannot_support_exit(self):
        data, draft = self.prepare(), self.draft()
        draft['owner'].update(hurdle=.01, margin_of_safety=.99)
        _, record, owner = initiation.compose(data, draft)
        self.assertEqual(owner['status'], 'computed')
        for field, value in data['policy'].items():
            self.assertEqual(record['owner'][field], value)
        draft['owner']['paths']['base']['basis'] = 'Only the latest share price is available [S1].'
        _, record, owner = initiation.compose(data, draft)
        self.assertIsNone(record['owner'])
        self.assertTrue(owner['gaps'])

    def test_ticker_alone_is_not_review_and_forecasts_cannot_be_backdated(self):
        self.save('state', dict(ticker='KO'))
        data, draft = self.prepare(), self.draft()
        folder, review = initiation.build(self.folder, data, draft)
        self.assertEqual(read(folder / 'review-status.json')['review_status'], 'needs_review')
        self.assertIn('review', {i['area'] for i in review['issues']})
        draft['forecasts'][0]['issued'] = '2020-02-10'
        with self.assertRaises(ValueError):
            initiation.compose(data, draft)

    def test_unmatched_pointer_holds_even_when_every_number_is_covered(self):
        data, draft = self.prepare(), self.draft()
        first = draft['sections'][0]
        first['inputs'] = list(data['trace']['inputs'])
        def audit():
            body, record, _ = initiation.compose(data, draft)
            result = memo_standard.audit(body, data['plan'], data['result'], record, self.thesis,
                                         self.marker, data['opposition'], {s['id'] for s in data['sources']})
            return result['gates']['traceability'], record
        self.assertFalse(audit()[0])
        first['inputs'].append('/scenarios/base/*')
        errors, record = audit()
        self.assertTrue(errors)
        self.assertEqual(record['unmatched_inputs'], [dict(section=first['title'], pointer='/scenarios/base/*')])

    @patch.object(core, 'Router')
    def test_stale_evidence_is_rejected_before_billing_or_export(self, router):
        data = self.prepare()
        for name in ('report-inputs/history.json', 'report-ledger.json', 'report-sources.json', 'memo.md'):
            path = self.folder / name
            path.write_text('{}', encoding='utf-8')
            with self.subTest(name=name), self.assertRaises(ValueError):
                initiation._generate(self.folder, data, 2)
            with self.subTest(name=name), self.assertRaises(ValueError):
                initiation.build(self.folder, data, self.draft())
            if name in self.original:
                path.write_text(self.original[name], encoding='utf-8')
            else:
                path.unlink()
        router.assert_not_called()
        self.assertFalse(list(self.folder.glob('initiation-*')))

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from investmentideas import backtest, decision_record, initiation, report_eval
from tests.public_runner import test_initiation as fixture


class RecordTests(TestCase):
    def test_lost_summary_fields_do_not_turn_a_held_initiation_into_a_legacy_call(self):
        fixture.InitiationTests.setUpClass()
        t = fixture.InitiationTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        draft = fixture.read(Path(__file__).parent/'fixtures/decision/initiation-ko.json')
        draft['forecasts'] = t.draft()['forecasts']
        directory, report = initiation.build(t.folder, t.prepare(), draft)
        path = directory/'standard.json'
        record = fixture.read(path)
        self.assertTrue(record['economic_link'])
        self.assertEqual(report['decision'], 'hold')
        del record['economic_link'], record['presentation']
        path.write_text(json.dumps(record))
        args = dict(ticker='KO', issuer='ID-1', call='buy')
        with self.assertRaisesRegex(ValueError, 'panel'):
            backtest.edition_decision(directory, **args)
        # Even a minimal legacy-looking summary conflicts with the remaining
        # printed decision and the separately saved analyst inputs.
        path.write_text(json.dumps({k: record[k] for k in ('ticker','issued_on','owner','forecasts')}))
        issues = report_eval.evaluate(directory, 'operating')['issues']
        self.assertIn('decision table', {r['id'] for r in issues})
        with self.assertRaisesRegex(ValueError, 'panel'):
            backtest.edition_decision(directory, **args)
        (directory/'memo.md').write_text('Revised manuscript')
        with self.assertRaisesRegex(ValueError, 'panel'):
            backtest.edition_decision(directory, **args)
        t.request.assert_not_called()

    def test_draft_is_an_abstention_and_same_day_cannot_be_overwritten(self):
        fixture.InitiationTests.setUpClass()
        t = fixture.InitiationTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        draft = fixture.read(Path(__file__).parent/'fixtures/decision/initiation-ko.json')
        directory, report = initiation.build(t.folder,t.prepare(),draft)
        record = fixture.read(directory/'standard.json')
        actual = record['payout_comparison']
        self.assertEqual(actual['years'],['2023','2024','2025'])
        self.assertAlmostEqual(actual['share'],4830/29920)
        self.assertNotEqual(actual['horizons']['10']['entry'],record['economic_link']['governing']['entry'])
        for call in ('pass','buy'):
            with self.assertRaisesRegex(ValueError,'panel'):
                decision_record.freeze(directory,issuer='ID-1',call=call)
            with self.assertRaisesRegex(ValueError,'panel'):
                backtest.edition_decision(directory,ticker='KO',issuer='ID-1',call=call)
        r = decision_record.freeze(directory,issuer='ID-1',call='abstain')
        self.assertEqual(r['snapshot'],report['snapshot'])
        self.assertEqual(r['research_status'],'hold')
        self.assertEqual(r['decision']['call'],'abstain')
        decision = backtest.edition_decision(directory,ticker='KO',issuer='ID-1',call='abstain')
        self.assertEqual(decision,r['decision'])
        policy = dict(rule='registered policy',benchmark='INDEX',hurdle=.10,cost_bps=10,
                      material_gap=.02,years=[5,10],primary=10)
        frozen = backtest.freeze(kind='recorded',cohort='test',policy=policy,decisions=[decision])
        self.assertEqual(frozen['book']['decisions'][0]['call'],'abstain')
        with TemporaryDirectory() as ledger:
            receipt = decision_record.store(ledger,r)
            saved = (Path(ledger)/receipt['file']).read_bytes()
            self.assertEqual(hashlib.sha256(saved).hexdigest(),receipt['sha256'])
            self.assertEqual(json.loads(saved),r)
            with self.assertRaises(FileExistsError):
                decision_record.store(ledger,r)

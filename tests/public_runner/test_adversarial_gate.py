"""Regression cases where incomplete evidence previously passed the offline gates."""
from pathlib import Path
import sys
import unittest

from investmentideas import jev_review, memo_standard, report_eval

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_research_eval
from test_memo_standard import edition


class ManuscriptTests(unittest.TestCase):
    def test_invalid_receipts(self):
        for gate, change in [
                ('thesis', lambda r: r['marker'].update(started_at='unknown')),
                ('thesis', lambda r: r['package'].update(thesis=r['package']['opposition_response'])),
                ('findings', lambda r: r['package']['findings'][0].update(sources=['S1'])),
                ('findings', lambda r: r['package']['findings'][1].update(confidence='low')),
                ('cruxes', lambda r: r['package']['cruxes'][0].update(sections=[r['package']['findings'][0]['title']]*2)),
                ('forecasts', lambda r: r['package']['forecasts'][0].update(actual=42))]:
            with self.subTest(gate=gate):
                record=edition()
                change(record)
                self.assertTrue(memo_standard.audit(**record)['gates'][gate])

    def test_duplicate_sensitivities_do_not_displace_a_real_dispute(self):
        record=edition()
        record['result']['currency']='USD'
        cases=record['result']['counterfactuals']
        for name,row in cases.items():
            row['overrides']={name:1}
        cases['margin_alias']=dict(cases['margin'])
        self.assertEqual(memo_standard.audit(**record)['decision'],'review')
        record['package']['cruxes'][1].update(case='margin_alias',delta=-15)
        self.assertTrue(memo_standard.audit(**record)['gates']['cruxes'])

    def test_dates_and_sources_are_not_measurements(self):
        record=edition()
        finding=record['package']['findings'][0]
        for passage in ('No breakdown in FY2020 [S2].','No breakdown in the filing [S2].'):
            record['body']=record['body'].replace(finding['decisive'],passage)
            finding['decisive']=passage
            finding['unavailable']=passage
            self.assertTrue(memo_standard.audit(**record)['gates']['decisive_number'])

    def test_hidden_verdict_is_not_evidence(self):
        record=edition()
        text=record['package']['verdicts']['management']
        record['body']=record['body'].replace(text,'<!-- '+text+' -->')
        self.assertTrue(memo_standard.audit(**record)['gates']['verdicts'])

    def test_forecast_tolerance_accepts_decimal_boundary(self):
        forecasts=edition()['package']['forecasts']
        forecasts[0].update(target=3.35,tolerance=.04,unit='USD')
        observed=dict(id='F0',actual=3.39,unit='USD',published='2021-02-11',source='Annual report')
        rows=memo_standard.score_forecasts(forecasts,'2021-02-11',[observed])
        self.assertEqual(rows['F0']['status'],'hit')


class PackageTests(unittest.TestCase):
    def setUp(self):
        fixture=test_research_eval.PackageTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture=fixture

    def evaluate(self):
        return report_eval.evaluate(self.fixture.folder,'operating')

    def test_programmatic_and_cli_review_share_the_same_gates(self):
        self.fixture.save('standard',{})
        result=self.evaluate()
        self.assertEqual(result['standard']['decision'],'hold')
        self.assertEqual(len([i for i in result['issues'] if i['area']=='standard']),10)

    def test_stale_sensitivity_with_correct_cash_flows(self):
        self.fixture.save('valuation',dict(self.fixture.result,sensitivity=[]))
        self.assertIn('sensitivity',{i['id'] for i in self.evaluate()['issues']})

    def test_latest_material_findings_override_stale_summary(self):
        state=dict(quality_status='reviewed_draft',complete=True,
                   review_history=[dict(verdict='pass',findings=[dict(severity='major')])])
        self.fixture.save('state',state)
        result=self.evaluate()
        self.assertIn('review',{i['area'] for i in result['issues']})
        state['review_history'].append(dict(verdict='pass',findings=[]))
        self.fixture.save('state',state)
        resolved=self.evaluate()
        self.assertNotIn('review',{i['area'] for i in resolved['issues']})
        self.assertNotEqual(resolved['snapshot'],result['snapshot'])

    def test_jev_cannot_silently_drop_a_criterion(self):
        row=dict(id='TH01',status='supported')
        for rows in ([],[row,row]):
            out=dict(decision='eligible for editorial review',issues=[])
            jev_review.attach(out,dict(rows=rows),dict(grades=[dict(id='TH01',grade='met')]))
            self.assertEqual(out['decision'],'hold')

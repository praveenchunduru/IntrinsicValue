"""End-to-end offline review tests using a historical fixture and synthetic studies."""
import unittest
from copy import deepcopy
from investmentideas import complete_edition as ce, initiation, report_eval, research_inputs, review_changes
from investmentideas import owner_scenarios as oscen
from investmentideas.owner_returns import owner_return
from tests.public_runner import rubric_fixture, test_initiation as fixture


class CompleteEdition(unittest.TestCase):
    setUpClass = classmethod(fixture.InitiationTests.setUpClass.__func__)
    setUp = fixture.InitiationTests.setUp
    save = fixture.InitiationTests.save
    prepare = fixture.InitiationTests.prepare
    draft = fixture.InitiationTests.draft
    cli = fixture.InitiationTests.cli
    study = dict(id='routes', title='Lower volume hurts margins',
                 text='## Route productivity\n\nA new route requires staff before it breaks even. '
                      'The cost per shipment rose [S2]. [Release][ref]\n\n[ref]: https://example.com/docs')
    revision = dict(analyst='Analyst A', reason='Later review of delivery economics and the cost of serving fewer orders.',
                    choice=dict(primary='scale', alternative='bargaining', sources=['S2'],
                                question='Can shops switch distributors?', reason='Delivery density matters.',
                                driver='Shipments per route drive volume growth.',
                                switch='Revisit when shipments rise by 3%.', methods=['fit']),
                    tests=[dict(name='strategy_fit', source_refs=['S2'], counterfactual='slower_volume_growth',
                                review_by='2090-03-01', observation='Fewer deliveries would reduce volume.',
                                threshold='Annual volume growth below 1%', direction='lowers_value')])

    def test_all_chapters_in_print_and_review(self):
        folder, report = initiation.build(self.folder, self.prepare(), self.draft(), studies=[self.study])
        manifest = fixture.read(folder/'standard.json')['studies']
        memo = (folder/'memo.md').read_text()
        self.assertTrue(ce.verify(memo, manifest))
        self.assertIn('cost per shipment', (folder/'memo.html').read_text())
        self.assertIn('[Release](https://example.com/docs)', memo)
        (folder/'review-status.json').unlink()
        self.assertIn('parent receipt', {r['id'] for r in report_eval.evaluate(folder,'operating')['issues']})
        self.assertEqual('hold', report['decision'])
        self.assertFalse(ce.verify(memo.replace('shipment', 'order'), manifest))
        for field, value in (('title', 'Different'), ('characters', 1), ('id', '')):
            damaged = deepcopy(manifest)
            damaged['studies'][0][field] = value
            self.assertFalse(ce.verify(memo, damaged))
        self.request.assert_not_called()

    def test_displayed_cash_change_survives_rounding(self):
        from investmentideas import memo_style, strategy_effects
        row = dict(method='fit', status='measured', year=1, changes={'ebit_margin':[.14,.16]},
                   source_refs=['S2'], review_by='2090-01-01', threshold='Margin of 16%',
                   cash=[2067000000,2096000000], base=50, alternative=54)
        output = ' '.join(strategy_effects.lines({'strategy_effects':[row]},memo_style.Style('USD')))
        self.assertIn('$2.07B to $2.10B',output)

    def test_study_rejections(self):
        for changes in (dict(id='../leak'), dict(text='short'), dict(title='<x>'),
                        dict(text=self.study['text']+'<!-- hidden -->'),
                        dict(text=self.study['text'].replace('][ref]', '][missing]')),
                        dict(text='An unsupported statement without any source reference or evidence at all.')):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                ce.attach('Memo', [dict(self.study, **changes)])
        with self.assertRaises(ValueError):
            ce.attach('Memo', [self.study, self.study])
        page = self.folder/'evidence.md'
        page.write_text(self.study['text'])
        (self.folder/'link.md').symlink_to(page)
        for name in ('../evidence.md', 'link.md', str(page), 'absent.md'):
            index = self.save('index', [dict(id='routes', title='Delivery', file=name)])
            with self.assertRaises(ValueError):
                ce.read_studies(index)
        index = self.save('index', [dict(id='routes', title='Delivery', file=page.name)])
        self.assertEqual(ce.read_studies(index), [dict(self.study, title='Delivery')])
        self.cli(1, '--dry-run', '--studies', str(index))
        self.request.assert_not_called()

    def test_revision_preserves_parent_and_review(self):
        data = self.prepare()
        old = (self.folder/'valuation.json').read_bytes()
        folder, report = initiation.build(self.folder, data, self.draft(), revision=self.revision)
        self.assertEqual(old, (self.folder/'valuation.json').read_bytes())
        self.assertEqual('hold', report['decision'])
        self.assertEqual(fixture.read(folder/'valuation.json')['scenarios'], data['result']['scenarios'])
        replay = research_inputs.trace(fixture.read(folder/'assumptions.json'),fixture.read(folder/'valuation.json'),
                                       data['sources'], history=fixture.read(self.folder/'report-inputs/history.json'))
        self.assertEqual(fixture.read(folder/'input-map.json'), replay)
        with self.assertRaisesRegex(ValueError, 'original parent'):
            initiation.build(folder, data, self.draft())
        self.assertTrue(ce.verify_revision((folder/'memo.md').read_text(), fixture.read(folder/'standard.json'),
                                            fixture.read(folder/'valuation.json'), fixture.read(folder/'assumptions.json'),
                                            fixture.read(folder/'selection.json')))
        for changes in (dict(review_by='2001-01-01'), dict(threshold='Review later'),
                        dict(source_refs=['S9999']), dict(direction='raises_value')):
            bad = deepcopy(self.revision)
            bad['tests'][0].update(changes)
            with self.assertRaises(ValueError):
                initiation.build(self.folder, data, self.draft(), revision=bad)
        data['state']['strategy_selection'] = self.revision['choice']
        with self.assertRaisesRegex(ValueError, 'replace'):
            initiation.build(self.folder, data, self.draft(), revision=self.revision)

    def test_panel_preserves_dissent_and_holds(self):
        folder, _ = initiation.build(self.folder, self.prepare(), rubric_fixture.add_sections(self.draft()), studies=[self.study])
        def sheet(name):
            memo = (folder/'memo.md').read_text(encoding='utf-8')
            rows = rubric_fixture.grades(memo, f"Reader {name}. ")
            return dict(author='Researcher', reviewer=name, snapshot=report_eval.snapshot(folder,'operating','memo.md'),
                        grades=rows)
        one, two = sheet('A'), sheet('B')
        two['grades'][0]['grade'] = 'partial'
        result = ce.panel(folder, [one, two])
        self.assertEqual(result['criteria'][0]['judgments'][0]['section'], 'Opening')
        self.assertEqual(result['counts'], dict(disputed=1, met=len(one['grades'])-1))
        self.assertEqual(result['decision'], 'hold')
        self.assertTrue(any(item['area']=='review' for item in result['holds']))
        old = deepcopy(result)
        old['criteria'][0]['judgments'][0]['note'] = '<img src="https://example.com">'
        markup = review_changes.render(old, result, 'Company <test>')
        self.assertEqual(markup.count('<details '), len(one['grades']))
        self.assertIn('&lt;img', markup)
        self.assertNotIn('<img', markup)
        self.assertIn('a · Opening', markup)
        unlocated = deepcopy(result)
        del unlocated['criteria'][0]['judgments'][0]['section']
        with self.assertRaisesRegex(ValueError, 'section'):
            review_changes.render(unlocated, result, 'Title')
        self.assertIn('Company &lt;test&gt;', markup)
        for field, value in (('outcome','met'), ('question','Rubric changed')):
            invalid = deepcopy(result)
            invalid['criteria'][0][field] = value
            with self.assertRaises(ValueError):
                review_changes.render(invalid, result, 'Title')
        for changes in (dict(decision='eligible for editorial review'), dict(snapshot='invalid'),
                        dict(reviewers=['A',' a ']), dict(decisions=[])):
            with self.assertRaises(ValueError):
                review_changes.render(dict(result, **changes), result, 'Title')
        negative = sheet('C')
        for row in negative['grades']:
            row['grade'] = 'fail'
        self.assertEqual(ce.panel(folder,[one,negative])['counts'], {'disputed':len(one['grades'])})
        duplicate = deepcopy(two)
        for key in ('anchor','note'):
            duplicate['grades'][2][key] = duplicate['grades'][1][key]
        with self.assertRaisesRegex(ValueError, 'distinct evidence'):
            ce.panel(folder, [one, duplicate])
        for other in (dict(two,reviewer=' a '), dict(two,reviewer='Researcher'), dict(one,reviewer='C'),
                      dict(two,author='Anon'), dict(two,snapshot='stale'), dict(two,grades=two['grades'][1:])):
            with self.assertRaises(ValueError):
                ce.panel(folder, [one, other])
        (folder/'memo.md').write_text('Changed')
        with self.assertRaises(ValueError):
            ce.panel(folder, [one, two])


class OwnerScenarios(unittest.TestCase):
    def test_returns_include_dividends_at_the_hurdle(self):
        def path(div, sale):
            return owner_return(100, div, sale, hurdle=.1, margin_of_safety=.2)
        cases = dict(high=path([20, 0], 110), low=path([0, 0], 100))
        bounds = oscen.hurdle_bounds(cases)
        self.assertEqual('high', bounds['high'])
        self.assertAlmostEqual(21/32, bounds['raw'])
        self.assertIsNone(bounds['buffered'])
        self.assertEqual(oscen.required_weight(4,4,4), 0.)
        self.assertIsNone(oscen.required_weight(4,4,5))
        with self.assertRaises(ValueError):
            oscen.hurdle_bounds(dict(cases, wrong=path([0], 100)))
        for v in (True, float('inf'), float('nan'), -1):
            with self.assertRaises(ValueError):
                oscen.required_weight(1, v, 2)

    def test_share_and_cash_budgets(self):
        row = oscen.repurchase_year(100, 30, 20, 15, issue=1, proceeds=2, noncash_expense=3, excise=.01)
        self.assertAlmostEqual(row['retired']*row['sale']*1.01, 15)
        self.assertAlmostEqual(row['average'], (100+row['closing'])/2)
        self.assertAlmostEqual(row['sale'], 450/row['average'])
        for changes in (dict(noncash_expense=2), dict(issue=-1), dict(proceeds=3), dict(excise=-1)):
            with self.assertRaises(ValueError):
                oscen.repurchase_year(100, 30, 20, 15, **changes)
        with self.assertRaises(ValueError):
            oscen.repurchase_year(100, 30, 40, 15)

    def test_first_investment_only_grows_next_period_profit(self):
        path = oscen.investment_fade(100, .04, .2, .1, 2)
        first, second = path['schedule']
        self.assertAlmostEqual(first['cash'], 80)
        self.assertAlmostEqual(second['profit'], 104)
        self.assertAlmostEqual(second['incremental_return'], .15)
        self.assertAlmostEqual(path['residual_pv'], 104*1.04/.1/1.1**2)
        for years in (0,1,5,30):
            self.assertAlmostEqual(oscen.investment_fade(100, .04, .1, .1, years)['continuing_value'], 1000)
        for years in (True, -1, 1.5, 1000):
            with self.assertRaises(ValueError):
                oscen.investment_fade(100, .04, .2, .1, years)

    def test_gap_pricing_counts_terminal_once(self):
        pv = oscen.earnings_gap([2, 3], [.9,.8,.7], 10, .1)
        self.assertAlmostEqual(pv['expiry'], .42)
        self.assertAlmostEqual(pv['explicit'], .63)
        self.assertAlmostEqual(pv['level'], 2.73)
        self.assertLess(oscen.earnings_gap([-3], [.9], 10, .1)['level'], 0)
        for discounts in ([], [1.2], [.7,.8], [.8,-1]):
            with self.assertRaises(ValueError):
                oscen.earnings_gap([1], discounts, 1, .05)

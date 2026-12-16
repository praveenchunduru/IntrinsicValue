"""Synthetic editorial records. No provider calls or output from a real issuer."""
import copy
import unittest

from investmentideas import memo_standard as standard, pipeline


GATES = {'thesis', 'cruxes', 'findings', 'traceability', 'history', 'decisive_number',
         'opposing_case', 'owner_returns', 'verdicts', 'forecasts'}


def edition():
    day = '2020-02-10'
    titles = ['Route density protects margin', 'Higher prices slow orders', 'Fuller trucks limit investment']
    thesis = dict(ticker='TEST', thesis='Delivery costs will rise as stores place smaller orders.',
                  market_belief='The market expects stable delivery costs.',
                  why_different='New stops add fewer cases per trip.',
                  falsifier='The thesis fails if cases per stop rise above 20.',
                  cruxes=titles.copy(), approved_by='Reviewér A', approved_on='2020-02-09')
    marker = dict(thesis_sha256=pipeline._digest(thesis), started_at=day+'T08:00:00Z')
    plan = dict(market_price=100, valuation_date=day,
                assumptions={'route/margin': .20, 'sales': [.03], '~turnover': 1.5},
                reviewed=True, comment=None)
    result = dict(scenarios={'base': dict(per_share_value=100)},
                  counterfactuals={name: dict(per_share_value=100+delta)
                                   for name, delta in [('tax', 2), ('sales', 8),
                                                       ('margin', -15), ('investment', -5)]})
    opposition = dict(author='Analyst A', opponent='Analyst B',
                      text='A larger minimum order would restore margins.')
    owner = dict(hurdle=.10, margin_of_safety=.15,
                 alternative='A competing project earns ten percent annually.',
                 probability_basis='Equal weights test two arbitrary endpoints.')
    for years in (5, 10):
        # A $10 annual dividend and a $100 expected sale imply a 10% IRR at $100.
        owner[str(years)] = dict(
            scenarios=[dict(name=name, probability=.5, dividends=[10]*years, exit_price=price)
                       for name,price in [('weak',80), ('strong',120)]],
            irr=.10, buffered_entry=85,
            excerpt=f'The {years}-year expected receipts yield 10% at the quote. The buffered entry is $85.')
    forecasts = [dict(id=f'F{i}', metric=f'Orders on route {i}', target=100+i, tolerance=2,
                      unit='cases', issued=day, due='2021-02-10', source='Annual route report')
                 for i in range(5)]
    verdicts = dict(business='Repeat orders support growth.', moat='Delivery routes are difficult to copy.',
                    management='Managers invest too early.', price='The quoted price leaves little upside.')
    decision = {k:thesis[k] for k in ('thesis','market_belief','why_different','falsifier')}
    package = dict(decision, ticker='TEST', owner=owner, verdicts=verdicts, forecasts=forecasts,
                   opposition_excerpt=opposition['text'],
                   opposition_response='Minimum orders could cost the smallest stores.',
                   evidence_heading='## Supporting evidence', findings=[], cruxes=[],
                   reported={'/market_price':dict(value=100, source='S1', evidence='Shares closed at $100.')})
    body = ['# Fewer cases reduce profit', *decision.values(), *verdicts.values()]
    disputes = [
        ('margin', -15, '/assumptions/route~1margin', .20, 'Margin averaged 20% across the decade.',
         'Delivery cost limits margins to 20%.', 'Margin above 23% would reverse this conclusion.'),
        ('sales', 8, '/assumptions/sales/0', .03, 'Annual growth averaged 3% over ten years.',
         'Higher prices leave 3% growth.', 'Sales above 5% would change this.'),
        ('investment', -5, '/assumptions/~0turnover', 1.5, 'Asset turnover averaged 1.5 times.',
         'Turnover stays at 1.5 times.', 'Turnover below 1 would matter.')]
    for i, (case,delta,pointer,value,decisive,sets,changes) in enumerate(disputes):
        title = titles[i]
        comparison = f'Peers reported similar {case} economics.'
        finding = title + '.'
        package['findings'].append(dict(title=title, sources=['S2'], finding=finding, sets=sets,
                                        changes_if=changes, decisive=decisive, confidence='medium',
                                        inputs={pointer:value}))
        package['cruxes'].append(dict(case=case, sections=[title], delta=delta, comparison=comparison,
                                      history={str(y):value for y in range(2010,2020)},
                                      reference_class='Regional beverage distributors', sources=['S2']))
        body.extend(['## '+title, decisive+' [S2]', comparison, finding, 'Medium confidence.', sets, changes])
    body.extend([package['evidence_heading'], package['reported']['/market_price']['evidence'],
                 package['opposition_response'], owner['alternative'], owner['probability_basis'],
                 owner['5']['excerpt'], owner['10']['excerpt']])
    return dict(body='\n\n'.join(body), plan=plan, result=result, package=package, thesis=thesis,
                marker=marker, opposition=opposition, source_ids={'S1','S2'})


class StandardTests(unittest.TestCase):
    def assertHeld(self, record, gate):
        result = standard.audit(**record)
        self.assertEqual(result['decision'], 'hold')
        self.assertEqual({k for k,v in result['gates'].items() if v}, {gate}, result['gates'])
        return result

    def test_complete_edition_is_ready_for_review(self):
        record = edition()
        before = copy.deepcopy(record)
        result = standard.audit(**record)
        self.assertEqual(record, before)
        self.assertEqual(result['decision'], 'review', result['gates'])
        self.assertEqual(result['gates'], {k:[] for k in GATES})
        computed = result['computed']
        self.assertEqual(computed['unmapped'], [])
        self.assertEqual(computed['writing'], [])
        counts = computed['argument_word_counts']
        self.assertEqual(counts, sorted(counts, reverse=True))
        for horizon in ('5','10'):
            owner = computed[horizon]['expected_cashflow_return']
            self.assertEqual(owner['years'], int(horizon))
            self.assertAlmostEqual(owner['irr'], .10)
            self.assertAlmostEqual(owner['buffered_entry'], 85)
        self.assertEqual([f['status'] for f in computed['forecasts'].values()], ['pending']*5)

    def test_hidden_or_reformatted_opponent_does_not_count_as_independent(self):
        for alias in ('Analyst A\u200b','Analyst   A','\u200b','Analyst A\ufe0f','Analyst A\u034f','\ufe0f','Analyst A\x00'):
            data = edition()
            data['opposition']['opponent'] = alias
            self.assertHeld(data, 'opposing_case')

    def test_one_defect_holds_each_gate_independently(self):
        changes = {
            'thesis': lambda r: r['marker'].clear(),
            'cruxes': lambda r: r['package']['cruxes'][0].update(delta=15),
            'findings': lambda r: r['package']['findings'][1].update(sources=['S3']),
            'traceability': lambda r: r['plan']['assumptions'].update(sales=[.02]),
            'history': lambda r: r['package']['cruxes'][1]['history'].pop('2014'),
            'decisive_number': lambda r: r['package']['findings'][2].update(decisive='Medium confidence.'),
            'opposing_case': lambda r: r['opposition'].update(opponent=' analyst a '),
            'owner_returns': lambda r: r['package']['owner']['10'].update(irr=.12),
            'verdicts': lambda r: r['package']['verdicts'].update(price='Repeat orders support growth.'),
            'forecasts': lambda r: r['package']['forecasts'][0].update(issued='2020-02-11')}
        self.assertEqual(set(changes), GATES)
        for gate, change in changes.items():
            with self.subTest(gate=gate):
                record = edition()
                change(record)
                self.assertHeld(record, gate)

    def test_all_numeric_inputs_including_escaped_names_and_reported_values(self):
        record = edition()
        self.assertEqual(dict(standard.numeric_paths(record['plan'])), {
            '/market_price':100, '/assumptions/route~1margin':.2,
            '/assumptions/sales/0':.03, '/assumptions/~0turnover':1.5})
        record['package']['findings'][2]['inputs'].clear()
        record['package']['reported'].clear()
        result = self.assertHeld(record, 'traceability')
        self.assertEqual(result['computed']['unmapped'], ['/assumptions/~0turnover','/market_price'])
        record = edition()
        record['package']['reported']['/market_price']['value'] = 110
        self.assertHeld(record, 'traceability')
        record = edition()
        del record['plan']['assumptions']['route/margin']
        self.assertHeld(record, 'traceability')

    def test_approval_must_be_valid_unchanged_and_before_research(self):
        record = edition()
        brief = standard.brief(record['thesis'])
        self.assertNotIn('approved_by', brief)
        self.assertNotIn('approved_on', brief)
        self.assertIn(record['thesis']['market_belief'], brief)
        for field, value in [('approved_by',' '), ('approved_on','9999-12-31'), ('ticker','OTHER'),
                             ('thesis','Profit will grow. Costs will fall.'), ('cruxes',['One repeated issue']*3),
                             ('market_belief',record['thesis']['thesis']), ('falsifier','Volume might grow.')]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                standard.validate_thesis(dict(record['thesis'], **{field:value}), 'TEST')
        record['thesis']['approved_by'] = 'Another reviewer'
        self.assertHeld(record, 'thesis')
        record = edition()
        record['marker']['started_at'] = '2020-02-08T21:00:00Z'
        self.assertHeld(record, 'thesis')
        record = edition()
        record['thesis'] = None
        self.assertHeld(record, 'thesis')

    def test_history_must_be_contiguous_historical_and_sourced(self):
        for years in (range(2011,2020), range(2012,2022), [*range(2009,2014), *range(2015,2020)]):
            with self.subTest(years=years):
                record = edition()
                record['package']['cruxes'][2]['history'] = {str(y):1.5 for y in years}
                self.assertHeld(record, 'history')
        record = edition()
        record['package']['cruxes'][0]['sources'] = ['Unknown']
        self.assertHeld(record, 'history')

    def test_value_ranking_includes_unmentioned_rivals(self):
        record = edition()
        record['result']['counterfactuals']['tax']['per_share_value'] = 130
        self.assertHeld(record, 'cruxes')

    def test_extra_verdict_cannot_mask_a_duplicate_price_judgment(self):
        record = edition()
        verdicts = record['package']['verdicts']
        verdicts['other'] = verdicts['price']
        verdicts['price'] = verdicts['business'].upper()
        record['body'] += '\n\n' + verdicts['price']
        self.assertHeld(record, 'verdicts')

    def test_missing_number_needs_an_explicit_gap_in_the_same_section(self):
        record = edition()
        finding = record['package']['findings'][0]
        gap = 'No delivery cost breakdown was published.'
        bound = 'A one point cost shock would cut the margin to 19%.'
        record['body'] = record['body'].replace(finding['decisive'], gap+' '+bound)
        finding['decisive'] = gap
        self.assertHeld(record, 'decisive_number')
        finding['unavailable'] = bound
        self.assertEqual(standard.audit(**record)['decision'], 'review')

    def test_owner_reprices_both_horizons_and_checks_probabilities(self):
        for horizon in ('5','10'):
            for defect in ('price', 'weight', 'period', 'missing'):
                with self.subTest(horizon=horizon, defect=defect):
                    record = edition()
                    owner = record['package']['owner']
                    if defect == 'price':
                        owner[horizon]['buffered_entry'] += .01
                    elif defect == 'weight':
                        owner[horizon]['scenarios'][0]['probability'] = .6
                    elif defect == 'period':
                        for outcome in owner[horizon]['scenarios']:
                            outcome['dividends'].pop()
                    else:
                        del owner[horizon]
                    self.assertHeld(record, 'owner_returns')

    def test_ledger_cannot_predate_research_or_claim_future_results(self):
        record=edition()
        record['marker']['started_at']='2021-02-10T08:00:00Z'
        self.assertHeld(record,'forecasts')
        record=edition()
        record['marker']['started_at']='2999-02-10T08:00:00Z'
        gates=standard.audit(**record)['gates']
        self.assertTrue(gates['forecasts'] and gates['thesis'])
        record=edition()
        record['package']['issued_on']='2020-03-01'
        for item in record['package']['forecasts']:
            item['issued']='2020-03-01'
        self.assertEqual(standard.audit(**record)['decision'],'review')

    def test_ledger_retains_targets_and_scores_only_available_observations(self):
        forecasts = edition()['package']['forecasts']
        before = copy.deepcopy(forecasts)
        with self.assertRaises(ValueError):
            standard.score_forecasts(forecasts, '2020-02-09')
        observed = dict(id='F0', actual=102, unit='cases', published='2021-02-11', source='Route results')
        rows = standard.score_forecasts(forecasts, '2021-02-11', [observed, dict(observed,id='F1',actual=98)])
        self.assertEqual(rows['F0']['status'], 'hit')
        self.assertEqual(rows['F1']['status'], 'miss')
        self.assertEqual(rows['F1']['error'], -3)
        self.assertEqual(rows['F2']['status'], 'awaiting observation')
        self.assertEqual(forecasts, before)
        for invalid in ([observed], [dict(observed,published='2021-02-09')],
                        [dict(observed,published='2021-02-10',unit='dollars')],
                        [dict(observed,published='2021-02-10')]*2):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                standard.score_forecasts(forecasts, '2021-02-10', invalid)
        for ledger in (forecasts[:4], forecasts+[forecasts[0]], forecasts*3):
            with self.assertRaises(ValueError):
                standard.score_forecasts(ledger, '2021-02-10')

    def test_lint_cites_only_editorial_paragraphs(self):
        body = ('# Opening question?\n\n## What is changing?\n\nCheck $12.25, 3, 4 and 5.\n\n'
                'I would sell the shares.\n\n'+'A claim without a link to the conclusion. '*5+
                '\n\n| $25.34 | 3 | 4 | 5 |\n\nEvidence [S23] [S24] [S25] [S26]')
        self.assertEqual(standard.lint(body), [
            [2,'Use a finding in this heading'], [3,'Move detailed numbers to an exhibit'],
            [3,'Check whether an estimate implies false precision'],
            [3,'Replace the instruction with the result'],
            [4,'Reserve first-person decisions for the opening page'],
            [5,'Check the reasoning between claim and conclusion']])

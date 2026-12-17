"""Exercise the portable study and adjudication paths against offline records."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from investmentideas import (companyfacts, complete_edition, fieldwork, finding_review,
                             initiation, owner_evidence, report_eval, valuation)
from tests.public_runner import test_initiation as historical
from tests.public_runner.test_investment_studies import inputs
from tests.public_runner.test_valuation import plan as constant_plan


class TransferChallenges(unittest.TestCase):
    def test_short_cash_histories_use_real_fiscal_dates_and_signed_cash(self):
        for issuer, last, total in (
            ('MSFT', '| 2026 | 182,935.0 | 115,948.0 | 66,987.0 |', '272.14bn'),
            ('CRWV', '| 2025 | 3,058.0 | 10,309.0 | -7,251.0 |', '-14.31bn'),
        ):
            with self.subTest(issuer=issuer), TemporaryDirectory() as tmp:
                folder = Path(tmp)
                raw = (Path(__file__).parent / 'fixtures' /
                       f'companyfacts_{issuer.lower()}_recorded.json').read_bytes()
                payload = json.loads(raw)
                identity = dict(cik_str=payload['cik'], ticker=issuer, title=payload['entityName'])
                source = companyfacts.normalize_companyfacts(
                    payload, identity=identity, source_id='S2', as_of='2026-12-15')
                source.update(archive='sources_raw/S2.json', archive_sha256=hashlib.sha256(raw).hexdigest())
                archive = folder / source['archive']
                archive.parent.mkdir()
                archive.write_bytes(raw)
                # A historical cash record needs no quotation or owner assumptions.
                plan = dict(valuation_date='2026-12-15', currency='USD', source_refs=dict(revenue=['S2']))
                result = dict(scenarios=dict(base={}))
                rows, receipt = fieldwork.assemble(folder, plan, result, [source], {}, None)
                body, manifest = complete_edition.attach('History', rows)
                record = dict(studies=manifest, research=receipt)
                self.assertIn(last, body)
                self.assertIn(total, body)
                self.assertIn('ten consecutive', body)
                self.assertNotIn('AP / inventory', body)
                self.assertNotIn('Per store', body)
                self.assertTrue(fieldwork.verify(folder, body, plan, result, [source], record))
                archive.write_bytes(raw + b' ')
                self.assertFalse(fieldwork.verify(folder, body, plan, result, [source], record))

    def test_valid_punctuation_and_thresholds_preserve_even_small_cases(self):
        plan, sources = inputs()
        plan['counterfactuals'] = {f'tax.{i}': dict(tax_rate=i/100) for i in (19, 22, 27, 31)}
        plan['monitoring'] = [
            dict(name=f'tax {i}', observation='Effective tax rate', threshold=f'Tax rate {op} {i}%',
                 source_refs=['S1'], review_by='2027-02-17', counterfactual=f'tax.{i}')
            for i, op in ((19, '<'), (22, '<='), (27, '>='), (31, '>'))]
        result = valuation.evaluate(plan)
        with TemporaryDirectory() as tmp:
            rows, _ = fieldwork.automatic(Path(tmp), plan, result, sources)
        body, manifest = complete_edition.attach('Memo', rows)
        self.assertTrue(complete_edition.verify(body, manifest))
        text = next(row['text'] for row in rows if row['id'] == 'model-cases')
        for name, case in result['counterfactuals'].items():
            self.assertIn(f"| {name} | {case['per_share_value']:.2f} |", text)
        self.assertEqual(text.count('2027-02-17'), 4)
        self.assertIn('≥ 27%', text)
        self.assertIn('≤ 22%', text)

    def test_constant_rate_paths_and_scalar_source_ids(self):
        quoted, sources = inputs()
        plan = constant_plan()
        plan.update(valuation_date=quoted['valuation_date'], input_dates=quoted['input_dates'],
                    market_price=quoted['market_price'],
                    source_refs={k: ids[0] for k, ids in quoted['source_refs'].items()},
                    counterfactuals={'rate': {'wacc': .12}, 'tax': {'tax_rate': .22},
                                     'return': {'terminal_roic': .12}})
        result = valuation.evaluate(plan)
        base = result['scenarios']['base']
        self.assertNotIn('discount_rate', base['cashflows'][0])
        with TemporaryDirectory() as folder:
            chapters, _ = fieldwork.automatic(Path(folder), plan, result, sources)
        self.assertTrue({'model-price-hurdle', 'model-cases'} <= {c['id'] for c in chapters})
        for key, case in result['counterfactuals'].items():
            body = fieldwork.comparison(base, case, 'USD')
            self.assertIn(f"{case['per_share_value']:.2f}", body)
            if key == 'tax':
                # 3 percentage points on 20% of $1.05bn in year one.
                self.assertIn('-6.30m', body)
                self.assertIn('+6.30m', body)

    def test_notebook_never_prints_a_stale_counterfactual_as_a_new_equity_claim(self):
        plan, sources = inputs()
        plan['counterfactuals'] = {'tax': {'tax_rate': .27}}
        result = valuation.evaluate(plan)
        with TemporaryDirectory() as name:
            folder = Path(name)
            notebook = folder / 'research-studies.md'
            fieldwork.write_notebook(folder, plan, result, sources)
            self.assertIn('| tax |', notebook.read_text(encoding='utf-8'))
            result['counterfactuals']['tax']['per_share_value'] = 12345678
            fieldwork.write_notebook(folder, plan, result, sources)
            self.assertNotIn('12,345,678', notebook.read_text(encoding='utf-8'))

    def test_fieldwork_rejects_missing_dates_duplicate_disclosures_and_search_only_leads(self):
        plan, sources = inputs()
        plan['counterfactuals'] = {'stress': {'tax_rate': .28}, 'unchanged': {'tax_rate': .20}}
        result = valuation.evaluate(plan)
        sources[1].update(url='https://example.test/annual', published_at='2026-03-12')
        second = dict(id='S4', kind='sec_filing', source_tier='regulatory_primary',
                      url='https://example.test/quarter', published_at='2026-02-01')
        answers = {k: dict(gap=f'No independent evidence on {k}.',
                           consequence=f'This limits confidence in the {k} test.') for k in fieldwork.TOPICS}
        answers['accounts'] = dict(title='Tax credits shield current profits',
                                   observation='Tax credits cut the 2025 effective rate by 8 points [S2].',
                                   challenge='New equipment may qualify for another credit in 2026 [S4].',
                                   implication='Losing the credits raises the effective tax rate.',
                                   case='stress', changes_if='The next reported tax rate falls below 20%.')
        studies, _ = fieldwork.compile_topics(answers, sources + [second], plan, result)
        self.assertEqual([item['id'] for item in studies], ['field-accounts'])
        for change in (dict(published_at=None), dict(published_at='2027-01-31'), dict(url=sources[1]['url']),
                       dict(kind='search_excerpt', source_tier='search_excerpt_unverified')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                fieldwork.compile_topics(answers, sources + [dict(second, **change)], plan, result)
        answers['accounts']['case'] = 'unchanged'
        with self.assertRaises(ValueError):
            fieldwork.compile_topics(answers, sources + [second], plan, result)

    def test_native_review_hold_and_opening_numbers_survive_a_derivative(self):
        # Use the public KO memo and synthetic prior verdict. No model access.
        fixture = historical.InitiationTests()
        fixture.setUpClass()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        folder = fixture.folder
        fixture.save('run-identity', dict(fixture.marker, id='transfer-test'))
        (folder / 'revisions').mkdir()
        text = (folder / 'memo.md').read_bytes()
        (folder / 'revisions' / 'memo-1.md').write_bytes(text)
        plan, result, sources = (json.loads(fixture.original[key + '.json'])
                                 for key in ('assumptions', 'valuation', 'sources'))
        manifest = dict(memo_sha256=hashlib.sha256(text).hexdigest(),
                        sources_sha256=report_eval._hash(sources), valuation_sha256=report_eval._hash(result))
        review = dict(iteration=1, verdict='revise', manifest=manifest,
                      findings=[dict(id='B1', severity='major', issue='The estimate omits delivery costs.')])
        fixture.save('state', dict(ticker='KO', complete=False, quality_status='needs_review',
                                   plan=plan, valuation=result, sources=sources, review_history=[review]))
        target, initial = initiation.build(folder, fixture.prepare(), fixture.draft())
        docket = finding_review.docket(folder, target)
        self.assertEqual({r['id'] for r in docket['items']}, {'B1'} | {'case/'+k for k in result['counterfactuals']})
        state = historical.read(folder / 'state.json')
        for flag in (dict(review_invalidated=True), dict(external_notes_digest='new'),
                     dict(report=dict(status='collecting', open_findings=['cost'])),
                     dict(artifact_blocked_observed_hashes=['stale'])):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                fixture.save('state', dict(state, **flag))
                finding_review.docket(folder, target)
        fixture.save('state', state)
        self.assertIn('prior findings', {i['id'] for i in initial['issues']})
        self.assertIn('decision table', {i['id'] for i in initial['issues']})
        owner = historical.read(target / 'standard.json')['owner']
        path = target / 'memo.md'
        body = path.read_text(encoding='utf-8')
        raw = owner_evidence.decision_table(owner)
        table = owner_evidence.hold_prices(raw)
        self.assertNotIn(raw, body)
        self.assertIn('Withheld', table)
        for before, after in ((table, table.splitlines()[0] + '\n|---|---:|---:|\n| 10 years | 9999% | $99,999 |'),
                              (owner_evidence.range_line(result), 'Base value is USD 999.')):
            with self.subTest(before=before):
                self.assertIn(before, body)
                path.write_text(body.replace(before, after, 1), encoding='utf-8')
                changed = report_eval.evaluate(target, 'operating', require_ready=True)
                self.assertIn('decision table', {i['id'] for i in changed['issues']})
        self.assertEqual((folder / 'memo.md').read_bytes(), text)

    def test_an_attributed_revision_cannot_hide_an_incomplete_or_altered_original(self):
        fixture = historical.InitiationTests()
        fixture.setUpClass()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        path = dict(study='customer', dividends=[0.5]*10,
                    exit_pe={'5':14, '10':12}, exit_price={'5':101, '10':123})
        chapters = [dict(id=topic, title='New evidence on '+topic,
                         text='The revised '+topic+' estimate assumes 14× for $101.00 in year five '
                         'and 12× for $123.00 in year ten. The annual statements support the starting point [S2].')
                    for topic in fieldwork.CORE]
        draft = dict(fixture.draft(), decision_path=path, study_topics={k:k for k in fieldwork.CORE})
        folder, evaluation = initiation.build(fixture.folder, fixture.prepare(), draft, studies=chapters)
        self.assertIn('decision table', {issue['id'] for issue in evaluation['issues']})
        self.assertNotIn('operating research', {issue['id'] for issue in evaluation['issues']})
        record = historical.read(folder/'standard.json')
        result = historical.read(folder/'valuation.json')
        memo = (folder/'memo.md').read_text(encoding='utf-8')
        front, appendix = memo.split('## Evidence\n')
        self.assertNotIn('| My forecast |', front)
        self.assertIn('| My forecast |', appendix)
        self.assertIn('Operating scenarios range', front)
        self.assertIn('Operating scenarios range', appendix)
        for old in ('$101.00', '12× earnings', owner_evidence.range_line(result), '### New evidence on customer'):
            self.assertIn(old, memo)
            self.assertFalse(owner_evidence.verify_opening(memo.replace(old, 'changed', 1), record, result))
        for bad in ['114×', '1.14×', '-14×', '1\u200b14×', '1**14×**', '[source](https://example.com/14×)']:
            self.assertFalse(owner_evidence.verify_opening(front+'## Evidence\n'+appendix.replace('14×',bad), record, result))
        self.assertFalse(owner_evidence.verify_opening(front+'## Evidence\n'+appendix.replace('$101.00','$101.009'), record, result))
        for bad in [dict(record, study_topics={k:'customer' for k in fieldwork.CORE}),
                    {k:v for k,v in record.items() if k!='fieldwork_method'},dict(record,research='invalid')]:
            (folder/'standard.json').write_text(json.dumps(bad), encoding='utf-8')
            problems = {i['id'] for i in report_eval.evaluate(folder,'operating')['issues']}
            self.assertIn('operating research', problems)
        fixture.request.assert_not_called()


class PairedOperations(unittest.TestCase):
    def test_named_base_margins_do_not_override_actual_cost_paths(self):
        from investmentideas import memo_style
        from copy import deepcopy
        plan,sources = inputs()
        sales = dict(growth_rates=[.08]*10)
        margin = dict(ebit_margins=[.29]*10)
        key = 'new_sales_base_margins'
        plan['counterfactuals']={key:dict(**sales,**margin,tax_rate=.10),
                                 'both':dict(**sales,**margin),
                                 'sales_base_margins':sales,'costs':margin}
        result = valuation.evaluate(plan)
        original = deepcopy((plan,result))
        cases = result['counterfactuals']
        bridge = fieldwork._isolate_operations(plan,cases)
        self.assertEqual(set(bridge),{key,'both'})
        for k,name in [('sales','sales_base_margins'),('margin','costs'),('joint','both')]:
            self.assertAlmostEqual(bridge[key][k],cases[name]['per_share_value'])
        self.assertAlmostEqual(bridge[key]['joint']+bridge[key]['other'],cases[key]['per_share_value'])
        self.assertNotAlmostEqual(bridge[key]['other'],0)
        text = fieldwork.casebook(plan,result,sources)['text']
        corrected = memo_style.dispute_name(key,result)
        self.assertNotIn('base margins',corrected)
        self.assertIn('29.00%',corrected)
        self.assertEqual(text.count(corrected),2)
        self.assertIn('| sales base margins |',text)
        self.assertIn('Sales path alone',text)
        self.assertNotIn('| -0.00 |',text)
        self.assertEqual(original,(plan,result))

    def test_unchanged_final_margin_can_conceal_changes_along_the_way(self):
        from investmentideas import memo_style
        plan,_ = inputs()
        margins = plan['scenarios']['base']['ebit_margins'][:]
        margins[3] += .03
        plan['counterfactuals']={'same_operating_margin':dict(ebit_margins=margins)}
        result = valuation.evaluate(plan)
        label = memo_style.dispute_name('same_operating_margin',result)
        self.assertIn('changed operating margin',label)
        self.assertIn(f"{margins[-1]:.2%}",label)
        self.assertEqual(fieldwork._isolate_operations(plan,result['counterfactuals']),{})

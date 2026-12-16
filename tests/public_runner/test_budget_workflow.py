"""Offline full-contract budget simulations, never provider-cost measurements.

The large archived example supplies realistic evidence, forecast and memo shapes.
A clearly synthetic disclosure completes its short-term financing scope for this
fixture. Collection and HTTP are mocked; actual pipeline prompts, valuation,
diagnostics, reservations, checkpoints and resume behavior are exercised.
"""
import contextlib
import copy
import io
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from investmentideas import core, pipeline
from investmentideas import __main__ as cli
from investmentideas import runs as saved_runs


# These tests describe the memo path; runs here write the memo only. The report stage, the default
# since 2026-11-29, has its own tests (test_report_stage.py).
_MEMO_ONLY = None
_SCOPE = []


def setUpModule():
    global _MEMO_ONLY
    from unittest import mock as _mock
    from investmentideas import pipeline as _pipeline
    _MEMO_ONLY = _mock.patch.dict(_pipeline.DEFAULT_OUTPUTS, {'memo': True, 'report': False})
    _MEMO_ONLY.start()
    import offline_scope
    _SCOPE.extend(offline_scope.patches())
    for _patch in _SCOPE:
        _patch.start()


def tearDownModule():
    for _patch in _SCOPE:
        _patch.stop()
    _SCOPE.clear()
    if _MEMO_ONLY is not None:
        _MEMO_ONLY.stop()


EXAMPLE = Path(__file__).resolve().parents[2]/'examples'/'AAPL-2026-11-06-revised'
EASY, STRONG = core.MODELS['balanced']
REVIEWER = core.REVIEWERS['balanced']
RATES = {EASY:(.09e-6,.30e-6), STRONG:(3e-6,15e-6), REVIEWER:(2.5e-6,15e-6)}


def instructions(payload):
    """The stage's own text: the last content part when the evidence travels as a cached prefix."""
    content = payload['messages'][1]['content']
    return content[-1]['text'] if isinstance(content, list) else content


def prefix_text(payload):
    """The cached prefix: a second system block for models that take cache markers."""
    system = payload['messages'][0]['content']
    return ''.join(part['text'] for part in system[1:]) if isinstance(system, list) else ''


def full_text(payload):
    content = payload['messages'][1]['content']
    return prefix_text(payload) + (''.join(part['text'] for part in content) if isinstance(content, list) else content)


class FullContractTransport:
    def __init__(self, *, revisions=0, timeout_once=False):
        self.sources=json.loads((EXAMPLE/'sources.json').read_text())
        primary=next(s for s in self.sources if s['id']=='S4')
        disclosure='SYNTHETIC TEST DISCLOSURE: commercial paper exhausts short-term financing in this fixture.'
        primary['data']['excerpts'].append(disclosure)
        primary['data']['reported_input_classifications']={'short_term_financing_total':{
            'reviewed':True,'concept':'us-gaap:CommercialPaper','instant':'2026-09-26',
            'source_excerpt':disclosure}}
        primary['title']='Synthetic full-workflow fixture, based on archived filing structure'
        proposal=json.loads((EXAMPLE/'assumptions.json').read_text())
        proposal['entry_policy']={'basis':'weighted','margin_of_safety':0,
            'label':'Synthetic test entry policy',
            'rationale':'Use the disclosed weighted value without an additional discount in this software fixture.'}
        # The archived bear case starts 5.4 points below the reported operating
        # margin, so the fixture states its basis as a plan must.
        proposal['margin_continuity_basis']={'bear':'Synthetic fixture basis: the archived bear case assumes '
            'memory and component cost inflation compresses year-1 gross margin [S4].'}
        proposal['repurchase_tests']=[{'name':'synthetic_cash_case','amount':1000000000,'price':300,
            'source_refs':['S4'],'label':'Synthetic one-period cash-funded illustration',
            'interpretation':'forward_conditional_illustration'}]
        pinned={'reported_inputs','actuals','net_debt_bridge','other_claims_bridge','input_dates',
                'market_price','currency','amount_unit','share_unit','valuation_date','source_refs'}
        self.proposal=json.dumps({k:v for k,v in proposal.items() if k not in pinned},separators=(',',':'))
        self.memo=(EXAMPLE/'memo-body.md').read_text()
        self.excerpt=next(p.strip() for p in self.memo.split('\n\n')
                          if len(p.strip())>200 and not p.strip().startswith(('#','|','*')))[:150]
        self.revisions,self.timeout_once=revisions,timeout_once
        self.review_count=0
        self.requests=[]

    def transport(self,url,*,key=None,payload=None,timeout=90):
        if url.endswith('/models'):
            return {'data':[{'id':model,'pricing':{'prompt':str(pin),'completion':str(pout)},
                'supported_parameters':['max_tokens','temperature','response_format']}
                for model,(pin,pout) in RATES.items()]}
        if url!=core.BASE+'/chat/completions':
            raise AssertionError('Unexpected network request in offline fixture')
        prompt=instructions(payload)
        self.requests.append(copy.deepcopy(payload))
        annotations=[]
        if prompt.startswith('Research '):
            content='Synthetic external research notes. '*100
            lane=len(self.requests)
            annotations=[{'url_citation':{'url':f'https://example.invalid/synthetic-lane-{lane}',
                'title':'Synthetic search growth fixture','content':'Synthetic external source excerpt. '*60}}]
        elif prompt.startswith('Build a dated evidence table'):
            content=('Dated synthetic synthesis: trace reported revenue, category margins, debt and '
                     'share count to the archived primary evidence. Forward growth and required returns '
                     'remain house judgments; compare competing explanations and missing evidence. [S4]\n')*50
        elif prompt.startswith('Build an investment valuation plan'):
            content=self.proposal
        elif prompt.startswith(pipeline.WRITER_OPENING):
            if self.timeout_once:
                self.timeout_once=False
                raise RuntimeError('Synthetic uncertain transport interruption')
            content=self.memo
        elif prompt.startswith('Review this equity memo'):
            self.review_count+=1
            findings=[]
            if self.review_count<=self.revisions:
                findings=[{'id':'F1','severity':'major','issue':'Synthetic fixture needs an explicit monitoring clarification',
                    'source_refs':['S4'],'current_excerpt':self.excerpt,'fix':'Clarify the dated monitoring condition'}]
            content=json.dumps({'verdict':'revise' if findings else 'pass','findings':findings})
        elif prompt.startswith('Check each review finding'):
            content=json.dumps({'checks':[]})
        elif prompt.startswith('Correct only the problems listed below'):
            content=json.dumps({'edits':[]})
        elif prompt.startswith('Investigate '):
            content='Synthetic targeted research: existing evidence supports a prose clarification. '*50
        elif prompt.startswith('Address these review findings'):
            # Exercise the complete forecast contract and recomputation, rather
            # than allowing a tiny canned response to hide prompt growth.
            content=self.proposal
        elif prompt.startswith('Revise the complete memo'):
            content=self.memo+'\nSynthetic fixture revision: monitoring conditions remain dated house judgments. [S4]\n'
        else:
            raise AssertionError('Unexpected full-workflow stage')
        # Explicit simulation assumptions: input bytes/3.05 approximates the
        # audited large-review ratio; prose/JSON outputs use bytes/4. Neither
        # assumption changes Router's conservative byte-based reservations.
        prompt_tokens=math.ceil(len((core.SYSTEM+full_text(payload)).encode())/3.05)
        completion_tokens=math.ceil(len(content.encode())/4)
        if completion_tokens>payload['max_tokens']:
            raise AssertionError('Fixture response exceeds its actual stage output contract')
        pin,pout=RATES[payload['model']]
        cost=prompt_tokens*pin+completion_tokens*pout+(.007 if payload.get('plugins') else 0)
        return {'choices':[{'finish_reason':'stop','message':{'content':content,'annotations':annotations}}],
            'model':payload['model'],'usage':{'prompt_tokens':prompt_tokens,'completion_tokens':completion_tokens,
                'cost':cost,'prompt_tokens_details':{'cached_tokens':0}}}

    @contextlib.contextmanager
    def installed(self):
        with contextlib.ExitStack() as stack:
            collected=stack.enter_context(patch.object(core,'collect',return_value=(self.sources,[])))
            stack.enter_context(patch.object(pipeline,'gather_primary',return_value=([],[])))
            stack.enter_context(patch.object(pipeline,'gather_us_calibration',return_value=([],[])))
            stack.enter_context(patch.object(pipeline,'gather_weekly_beta',return_value=([],[])))
            stack.enter_context(patch.object(core,'request_json',side_effect=self.transport))
            yield collected


class BudgetWorkflowTests(unittest.TestCase):
    def test_low_provider_limit_stops_before_first_call_and_preserves_authorized_budget(self):
        fixture=FullContractTransport()
        with tempfile.TemporaryDirectory() as directory,fixture.installed():
            with self.assertRaisesRegex(core.BudgetExceeded,'remaining OpenRouter key limit') as stopped:
                pipeline.run('AAPL','synthetic-key',directory=directory,budget=20,provider_remaining=1.23456)
            folder=stopped.exception.folder
            before=(folder/'budget-preflight.json').read_text()
            self.assertNotIn('1.23456',before)
            preflight=json.loads(before)
            self.assertFalse(preflight['passed'])
            self.assertEqual(preflight['budget_usd'],20)
            self.assertTrue(preflight['provider_limit_insufficient'])
            self.assertEqual(fixture.requests,[])
            self.assertEqual(json.loads((folder/'state.json').read_text())['ledger'],[])

    def test_two_dollars_is_rejected_after_free_collection_before_any_paid_research(self):
        fixture=FullContractTransport()
        with tempfile.TemporaryDirectory() as directory,fixture.installed() as collected:
            with self.assertRaisesRegex(core.BudgetExceeded,'before paid research') as stopped:
                pipeline.run('AAPL','synthetic-key',directory=directory,budget=2)
            folder=stopped.exception.folder
            state=json.loads((folder/'state.json').read_text())
            preflight=json.loads((folder/'budget-preflight.json').read_text())
            collected.assert_called_once_with('AAPL',include_archives=True)
            self.assertEqual(fixture.requests,[])
            self.assertEqual(state['ledger'],[])
            self.assertEqual(state['quality_status'],'budget_paused')
            self.assertGreater(preflight['known_context_reservation_floor_usd'],2)
            self.assertEqual(next(row['max_completion_tokens'] for row in preflight['stages']
                                  if row['stage'] == 'valuation_plan'), pipeline.FORECAST_TOKENS)
            self.assertEqual(pipeline.FORECAST_TOKENS, 18000)
            self.assertIn('not a completion guarantee',preflight['basis'])
            self.assertIn('--budget 20',str(stopped.exception))

    def test_default_allowance_completes_fresh_ticker_draft_review_and_bounded_revision(self):
        # The default is one draft, the free checks and their fix call, one review
        # and at most one revision.
        for revisions in (0,1):
            fixture=FullContractTransport(revisions=revisions)
            with self.subTest(revisions=revisions),tempfile.TemporaryDirectory() as directory,fixture.installed() as collected:
                folder=pipeline.run('AAPL','synthetic-key',directory=directory)
                state=json.loads((folder/'state.json').read_text())
                collected.assert_called_once_with('AAPL',include_archives=True)
                self.assertTrue(state['complete'])
                self.assertEqual(state['quality_status'],'reviewed_draft')
                self.assertEqual(state['iteration'],revisions)
                stages=[row['stage'] for row in state['ledger']]
                self.assertEqual(stages[:4],['web_business','web_challenge','web_expectations','web_claims'])
                self.assertIn('valuation_plan',stages)
                self.assertIn('full_draft',stages)
                self.assertIn('review_0',stages)
                self.assertIn('draft_check_fix_0',stages)
                if revisions:
                    # The fixture's finding names no rule, so the forecast response runs and the
                    # recomputed plan takes the rewrite. The fix call is not repeated: the rewrite
                    # left the problems its first call already answered in place.
                    self.assertEqual(stages[-4:],[f'targeted_research_{revisions}',f'model_response_{revisions}',
                        f'revise_{revisions}',f'review_{revisions}'])
                prompts=[full_text(p) for p in fixture.requests]
                self.assertGreater(len(pipeline._evidence_context(state["sources"]).encode()),100000)
                self.assertGreater(max(len(p.encode()) for p in prompts),500000)
                self.assertTrue(any('IMMUTABLE reported inputs' in p for p in prompts))
                self.assertTrue(any(pipeline.UNDERWRITING_GUIDANCE in p for p in prompts))
                spent,peak=0,0
                for row in state['ledger']:
                    peak=max(peak,spent+row['reserved_usd'])
                    spent+=row['charged_or_reserved_usd']
                    self.assertEqual(row['usage']['prompt_tokens_details']['cached_tokens'],0)
                self.assertGreater(peak,2)
                self.assertLessEqual(peak,pipeline.DEFAULT_BUDGET)
                self.assertLess(spent,pipeline.DEFAULT_BUDGET)
                before=len(fixture.requests)
                pipeline.run('AAPL','synthetic-key',directory=directory)
                self.assertEqual(len(fixture.requests),before)

    def test_uncertain_request_remains_charged_and_resuming_uses_same_total_allowance(self):
        fixture=FullContractTransport(timeout_once=True)
        with tempfile.TemporaryDirectory() as directory,fixture.installed():
            with self.assertRaisesRegex(RuntimeError,'uncertain'):
                pipeline.run('AAPL','synthetic-key',directory=directory)
            folder=next(Path(directory).glob('AAPL/full-*'))
            initial=json.loads((folder/'state.json').read_text())
            uncertain=initial['ledger'][-1]
            self.assertEqual(uncertain['stage'],'full_draft')
            self.assertEqual(uncertain['status'],'pending')
            self.assertEqual(uncertain['charged_or_reserved_usd'],uncertain['reserved_usd'])
            paid=len(fixture.requests)
            with self.assertRaises(core.BudgetExceeded):
                pipeline.run('AAPL','synthetic-key',directory=directory,budget=2)
            self.assertEqual(len(fixture.requests),paid)
            pipeline.run('AAPL','synthetic-key',directory=directory)
            final=json.loads((folder/'state.json').read_text())
            self.assertTrue(final['complete'])
            self.assertEqual(final['ledger'][:len(initial['ledger'])],initial['ledger'])
            self.assertEqual([row['stage'] for row in final['ledger'][len(initial['ledger']):]],['full_draft','draft_check_fix_0','review_0'])

    def test_unavailable_final_reviewer_stops_before_all_paid_research(self):
        fixture=FullContractTransport()
        with tempfile.TemporaryDirectory() as directory,fixture.installed():
            with self.assertRaisesRegex(ValueError,'Model unavailable'):
                pipeline.run('AAPL','synthetic-key',directory=directory,review_model='synthetic/missing-reviewer')
            self.assertEqual(fixture.requests,[])
            state=json.loads(next(Path(directory).glob('AAPL/full-*/state.json')).read_text())
            self.assertEqual(state['ledger'],[])

    def test_unsupported_selected_model_pricing_stops_before_all_paid_research(self):
        fixture=FullContractTransport()
        original=fixture.transport
        def unsupported(url,**kwargs):
            result=original(url,**kwargs)
            if url.endswith('/models'):
                result['data'][1]['pricing']['request']='.01'
            return result
        fixture.transport=unsupported
        with tempfile.TemporaryDirectory() as directory,fixture.installed():
            with self.assertRaisesRegex(ValueError,'token-only pricing'):
                pipeline.run('AAPL','synthetic-key',directory=directory)
            self.assertEqual(fixture.requests,[])

    def test_missing_primary_input_fails_before_paid_search_or_synthesis(self):
        fixture=FullContractTransport()
        primary=next(s for s in fixture.sources if s['id']=='S4')
        primary['data'].pop('reported_input_classifications')
        with tempfile.TemporaryDirectory() as directory,fixture.installed():
            with self.assertRaisesRegex(RuntimeError,'net_debt') as stopped:
                pipeline.run('AAPL','synthetic-key',directory=directory)
            state=json.loads((stopped.exception.folder/'state.json').read_text())
            self.assertEqual(state['ledger'],[])
            self.assertEqual(fixture.requests,[])
            self.assertEqual(state['quality_status'],'missing_valuation')

    def test_retry_after_missing_primary_input_collects_again_and_preserves_old_sources(self):
        fixture=FullContractTransport()
        primary=next(s for s in fixture.sources if s['id']=='S4')
        classification=primary['data'].pop('reported_input_classifications')
        with tempfile.TemporaryDirectory() as directory,fixture.installed() as collected:
            with self.assertRaisesRegex(RuntimeError,'net_debt') as stopped:
                pipeline.run('AAPL','synthetic-key',directory=directory)
            folder=stopped.exception.folder
            before=json.loads((folder/'state.json').read_text())
            self.assertEqual(fixture.requests,[])
            primary['data']['reported_input_classifications']=classification
            self.assertEqual(pipeline.run('AAPL','synthetic-key',directory=directory),folder)
            after=json.loads((folder/'state.json').read_text())
            self.assertEqual(collected.call_count,2)
            self.assertTrue(after['complete'])
            self.assertEqual(after['sources'][:len(before['sources'])],before['sources'])
            self.assertGreater(len(after['sources']),len(before['sources']))
            self.assertNotIn('coverage_preflight_failed',after)
            self.assertEqual(after['collection_history'][0]['reason'],'Retry free collection after incomplete primary inputs')

    def test_dry_retry_replaces_the_old_coverage_stop_in_the_saved_preview(self):
        fixture = FullContractTransport()
        primary = next(source for source in fixture.sources if source['id'] == 'S4')
        classification = primary['data'].pop('reported_input_classifications')
        with tempfile.TemporaryDirectory() as directory, fixture.installed(), \
                patch.dict(os.environ, {'SEC_CONTACT_EMAIL': 'fixture@example.org'}, clear=True), \
                patch.object(sys, 'argv', ['intrinsicvalue', 'AAPL', '--dry-run', '--output', directory]), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as stopped:
                cli.main()
            self.assertEqual(stopped.exception.code, 1)
            folder = next(Path(directory).glob('AAPL/full-*'))
            preview = folder / 'memo.html'
            self.assertIn('financial input coverage incomplete', preview.read_text())

            primary['data']['reported_input_classifications'] = classification
            cli.main()
            self.assertIn('Dry run finished', out.getvalue())
            self.assertIn('inputs checked', preview.read_text())
            self.assertNotIn('financial input coverage incomplete', preview.read_text())
            self.assertEqual(saved_runs.summarize(folder)['label'], 'Evidence collected, no memo yet')
            self.assertEqual(json.loads((folder / 'usage.json').read_text()), [])
            self.assertEqual(fixture.requests, [])

    def test_market_only_failed_collection_can_retry_with_primary_access(self):
        fixture=FullContractTransport()
        market=next(s for s in fixture.sources if s['kind']=='market_snapshot')
        with tempfile.TemporaryDirectory() as directory,fixture.installed() as collected, \
                patch.object(pipeline,'yahoo_financials',side_effect=RuntimeError('Synthetic secondary retrieval unavailable')):
            collected.side_effect=[([market],[]),(fixture.sources,[])]
            with self.assertRaisesRegex(RuntimeError,'revenue') as stopped:
                pipeline.run('AAPL','synthetic-key',directory=directory)
            self.assertEqual(fixture.requests,[])
            before=json.loads((stopped.exception.folder/'state.json').read_text())
            self.assertTrue(before['coverage_preflight_failed'])
            folder=pipeline.run('AAPL','synthetic-key',directory=directory)
            after=json.loads((folder/'state.json').read_text())
            self.assertTrue(after['complete'])
            self.assertEqual(collected.call_count,2)
            self.assertEqual(after['sources'][0],before['sources'][0])


if __name__=='__main__':
    unittest.main()


class IncompleteFixTransport(FullContractTransport):
    """The pre-review fix call ends at its output limit, as a live AAPL run did (2026-11-14)."""

    def transport(self, url, *, key=None, payload=None, timeout=90):
        response = super().transport(url, key=key, payload=payload, timeout=timeout)
        if url.endswith('/chat/completions') and instructions(payload).startswith('Correct only the problems listed below'):
            response['choices'][0]['finish_reason'] = 'length'
            response['choices'][0]['message']['content'] = '```json\n{"edits":[{"quote":"cut'
        return response


class FixStageTests(unittest.TestCase):
    def test_an_incomplete_fix_response_is_recorded_and_the_review_still_runs(self):
        fixture = IncompleteFixTransport(revisions=1)
        with tempfile.TemporaryDirectory() as directory, fixture.installed():
            folder = pipeline.run('AAPL', 'synthetic-key', directory=directory)
            state = json.loads((folder/'state.json').read_text())
        self.assertTrue(state['complete'])
        rows = {row['stage']: row for row in state['ledger']}
        self.assertEqual(rows['draft_check_fix_0']['status'], 'incomplete')
        self.assertIn('review_0', rows)
        self.assertIn('review_1', rows)
        records = list(state['prereview_fixes'].values())
        self.assertTrue(records and all(record['edits_skipped'] == ['the fix response was incomplete and was not used']
                                        for record in records))

    def test_the_revision_is_told_the_current_length_and_the_shared_standard(self):
        fixture = FullContractTransport(revisions=1)
        with tempfile.TemporaryDirectory() as directory, fixture.installed():
            pipeline.run('AAPL', 'synthetic-key', directory=directory)
        revise = next(instructions(p) for p in fixture.requests
                      if instructions(p).startswith('Revise the complete memo'))
        self.assertRegex(revise, r'The current prose is \d+ words; the revision must not be longer')
        self.assertIn(pipeline.RUBRIC, revise)
        self.assertNotIn('Recompute any reviewer-proposed number', revise)

    def test_length_alone_does_not_buy_a_fix_call(self):
        from investmentideas import quality
        body = '# T\n\n## (1) Conclusion\n' + ('Apple sells phones and services to consumers worldwide. ' * 700)
        self.assertEqual([issue['id'] for issue in quality.prereview_checks(body, [], ())], ['length'])
        length_only = [{'id': 'length', 'severity': 'minor', 'issue': 'long', 'fix': 'cut', 'source_refs': [], 'items': []}]
        fixture = FullContractTransport()
        with tempfile.TemporaryDirectory() as directory, fixture.installed(), \
                patch.object(pipeline, 'prereview_checks', return_value=length_only):
            folder = pipeline.run('AAPL', 'synthetic-key', directory=directory)
            state = json.loads((folder/'state.json').read_text())
        self.assertTrue(state['complete'])
        self.assertFalse(any(instructions(p).startswith('Correct only the problems listed below')
                             for p in fixture.requests))
        self.assertNotIn('draft_check_fix_0', [row['stage'] for row in state['ledger']])


class RefutingCheckTransport(FullContractTransport):
    """The finding check refutes the reviewer's only major."""

    def transport(self, url, *, key=None, payload=None, timeout=90):
        response = super().transport(url, key=key, payload=payload, timeout=timeout)
        if url.endswith('/chat/completions') and instructions(payload).startswith('Check each review finding'):
            response['choices'][0]['message']['content'] = json.dumps({'checks': [
                {'id': 'C1', 'upheld': False, 'reason': 'The draft already states the dated monitoring condition.'}]})
        return response


class FindingCheckTests(unittest.TestCase):
    def test_a_refuted_major_costs_no_revision_and_is_shown_to_the_reader(self):
        fixture = RefutingCheckTransport(revisions=1)
        with tempfile.TemporaryDirectory() as directory, fixture.installed():
            folder = pipeline.run('AAPL', 'synthetic-key', directory=directory)
            state = json.loads((folder/'state.json').read_text())
            memo = (folder/'memo.md').read_text()
            notes_file = (folder/pipeline.METHOD_NOTES_FILE).read_text()
        stages = [row['stage'] for row in state['ledger']]
        self.assertIn('finding_check_0', stages)
        self.assertNotIn('revise_1', stages)
        self.assertTrue(state['complete'])
        record = state['review_history'][-1]
        self.assertEqual(record['verdict'], 'pass')
        self.assertEqual([f['id'] for f in record['finding_check']['refuted']], ['F1'])
        self.assertIn('not upheld on a second check', notes_file)

    def test_an_upheld_major_still_drives_the_revision(self):
        fixture = FullContractTransport(revisions=1)
        with tempfile.TemporaryDirectory() as directory, fixture.installed():
            folder = pipeline.run('AAPL', 'synthetic-key', directory=directory)
            state = json.loads((folder/'state.json').read_text())
        stages = [row['stage'] for row in state['ledger']]
        self.assertLess(stages.index('finding_check_0'), stages.index('revise_1'))


class IncompleteCheckTransport(FullContractTransport):
    def transport(self, url, *, key=None, payload=None, timeout=90):
        response = super().transport(url, key=key, payload=payload, timeout=timeout)
        if url.endswith('/chat/completions') and instructions(payload).startswith('Check each review finding'):
            response['choices'][0]['finish_reason'] = 'length'
            response['choices'][0]['message']['content'] = '{"checks":[{"id":"C1","upheld":fal'
        return response


class CollidingIdTransport(FullContractTransport):
    """The reviewer reuses the assessment finding's ID for its own major; the check refutes only the assessment."""

    def transport(self, url, *, key=None, payload=None, timeout=90):
        prompt = instructions(payload) if url.endswith('/chat/completions') else ''
        response = super().transport(url, key=key, payload=payload, timeout=timeout)
        if prompt.startswith('Review this equity memo') and self.review_count == 1:
            review = json.loads(response['choices'][0]['message']['content'])
            review['findings'][0]['id'] = 'central-weakness-unhandled'
            review['central_weakness'] = {'claim': 'Terminal returns', 'computed_effect': 'USD -69', 'memo_handles_it': 'no'}
            review['gap_explained'] = 'no'
            response['choices'][0]['message']['content'] = json.dumps(review)
        if prompt.startswith('Check each review finding'):
            response['choices'][0]['message']['content'] = json.dumps({'checks': [
                {'id': 'C1', 'upheld': True, 'reason': 'The finding is correct.'},
                {'id': 'C2', 'upheld': False, 'reason': 'The memo handles the weakness.'}]})
        return response


class FindingCheckRobustnessTests(unittest.TestCase):
    def test_an_incomplete_check_keeps_every_finding_and_the_run_continues(self):
        fixture = IncompleteCheckTransport(revisions=1)
        with tempfile.TemporaryDirectory() as directory, fixture.installed():
            folder = pipeline.run('AAPL', 'synthetic-key', directory=directory)
            state = json.loads((folder/'state.json').read_text())
        first = state['review_history'][0]
        self.assertEqual(first['verdict'], 'revise')
        self.assertIn('incomplete', first['finding_check']['note'])
        self.assertIn('revise_1', [row['stage'] for row in state['ledger']])

    def test_a_reviewer_id_equal_to_the_assessment_id_cannot_pass_the_draft(self):
        fixture = CollidingIdTransport(revisions=1)
        with tempfile.TemporaryDirectory() as directory, fixture.installed():
            folder = pipeline.run('AAPL', 'synthetic-key', directory=directory, max_revisions=0)
            state = json.loads((folder/'state.json').read_text())
        first = state['review_history'][0]
        self.assertEqual(first['verdict'], 'revise')
        self.assertIn('central-weakness-unhandled-reviewer',
                      [f['id'] for f in first['findings'] if f['severity'] == 'major'])
        self.assertEqual(state['quality_status'], 'unresolved_findings')


class TracedM3Transport(FullContractTransport):
    """The reviewer's only major is an M3 accusation about figures Python can trace."""

    def transport(self, url, *, key=None, payload=None, timeout=90):
        prompt = instructions(payload) if url.endswith('/chat/completions') else ''
        response = super().transport(url, key=key, payload=payload, timeout=timeout)
        if prompt.startswith('Review this equity memo') and self.review_count == 1:
            review = json.loads(response['choices'][0]['message']['content'])
            review['findings'][0]['rule'] = 'M3'
            response['choices'][0]['message']['content'] = json.dumps(review)
        return response


class TracedM3Tests(unittest.TestCase):
    def test_python_refutes_an_m3_finding_whose_figures_trace_without_a_paid_check(self):
        fixture = TracedM3Transport(revisions=1)
        with tempfile.TemporaryDirectory() as directory, fixture.installed(), \
                patch.object(pipeline, 'untraced_figures', return_value=[]):
            folder = pipeline.run('AAPL', 'synthetic-key', directory=directory)
            state = json.loads((folder/'state.json').read_text())
        stages = [row['stage'] for row in state['ledger']]
        self.assertNotIn('finding_check_0', stages)
        self.assertNotIn('revise_1', stages)
        refuted = state['review_history'][0]['finding_check']['refuted']
        self.assertEqual([f['id'] for f in refuted], ['F1'])
        self.assertIn('Python traced every figure', refuted[0]['check_reason'])


class SharedPrefixTests(unittest.TestCase):
    def test_review_and_check_share_one_cached_prefix_and_claude_stages_another(self):
        fixture = FullContractTransport(revisions=1)
        with tempfile.TemporaryDirectory() as directory, fixture.installed():
            pipeline.run('AAPL', 'synthetic-key', directory=directory)
        def prefix_of(start):
            payload = next(p for p in fixture.requests if instructions(p).startswith(start))
            return prefix_text(payload) or None
        review, check = prefix_of('Review this equity memo'), prefix_of('Check each review finding')
        self.assertIsNotNone(review)
        self.assertEqual(review, check)
        # The cached block is evidence then valuation; the draft follows the instructions, uncached.
        self.assertNotIn('<<<DRAFT', review)
        self.assertIn('\nValuation:\n', review)
        payload = next(p for p in fixture.requests if instructions(p).startswith('Review this equity memo'))
        self.assertTrue(instructions(payload).rstrip().endswith('DRAFT>>>'))
        self.assertEqual(prefix_of(pipeline.WRITER_OPENING), prefix_of('Build an investment valuation plan'))


class PrefilterPipelineTests(unittest.TestCase):
    def test_a_b2_finding_without_trading_terms_is_refuted_without_a_paid_check(self):
        class B2Transport(FullContractTransport):
            def transport(self, url, *, key=None, payload=None, timeout=90):
                prompt = instructions(payload) if url.endswith('/chat/completions') else ''
                response = super().transport(url, key=key, payload=payload, timeout=timeout)
                if prompt.startswith('Review this equity memo') and self.review_count == 1:
                    review = json.loads(response['choices'][0]['message']['content'])
                    review['findings'][0].update(severity='blocker', rule='B2')
                    response['choices'][0]['message']['content'] = json.dumps(review)
                return response
        fixture = B2Transport(revisions=1)
        with tempfile.TemporaryDirectory() as directory, fixture.installed():
            folder = pipeline.run('AAPL', 'synthetic-key', directory=directory)
            state = json.loads((folder/'state.json').read_text())
        excerpt = state['review_history'][0]['finding_check']['refuted'][0]
        self.assertIn('trading-layer terms', excerpt['check_reason'])
        self.assertNotIn('finding_check_0', [row['stage'] for row in state['ledger']])

"""Local transport only. Synthetic decisions validate the wiring, not Jev accuracy."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from investmentideas import jev, jev_review as audit, report_eval as ev


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        self.text=('New units lose $10 per sale. The renewal price must rise 8%.\n\n'*930).strip()
        self.bundle=audit.preview(self.text,ev.criteria(),'snap')
        self.requests=[]
        self.answer='supported'
        self.confidence=1.
        self.model=jev.MODEL+'-20261014'

    def fake(self,request,timeout):
        self.assertEqual(request.full_url,'https://openrouter.ai/api/v1/decisions')
        body=json.loads(request.data)
        self.requests.append(body)
        self.assertTrue((self.folder/'ledger.json').exists())
        answers={}
        for name,spec in body['questions'].items():
            choice=self.answer if name.startswith('assessment_') else 'p000000'
            answers[name]=dict(type='choice',choice=choice,confidence=self.confidence,probabilities={choice:1.})
        return io.BytesIO(json.dumps(dict(model=self.model,answers=answers,usage=dict(cost=.0001))).encode())

    def run_review(self,**overrides):
        kwargs=dict(bundle=self.bundle,public_digest=self.bundle['public_digest'],budget=.25,cache=self.folder,
                    environ={jev.API_KEY_ENV:'mock'},transport=self.fake)
        kwargs.update(overrides)
        return audit.review(**kwargs)

    def test_complete_context_all_criteria_privacy_and_billing(self):
        response=self.run_review()
        self.assertEqual(len(response['rows']),len(ev.criteria()))
        self.assertEqual(len(self.requests),len({r['domain'] for r in ev.criteria()}))
        self.assertAlmostEqual(response['additional_usd'],len(self.requests)*.0001)
        for body in self.requests:
            self.assertEqual(set(body),{'model','state','questions'})
            self.assertEqual(set(body['state']),{'excerpts'})
            self.assertEqual(''.join(body['state']['excerpts'].values()),self.text)
            self.assertFalse(any(term in json.dumps(body) for term in ['reviewer_notes','ledger.json','"grades"']))
        for row in response['rows']:
            self.assertEqual(row['status'],'supported')
            self.assertEqual(self.text[row['start']:row['end']],self.requests[0]['state']['excerpts']['p000000'])
        self.requests.clear()
        self.assertEqual(self.run_review()['additional_usd'],0)
        self.assertFalse(self.requests)

    def test_only_confirmed_public_text(self):
        changed=audit.preview(self.text+' edited',ev.criteria(),'snap')
        for override in (dict(public_digest=''),dict(bundle=changed),dict(environ={}),dict(budget=0),
                         dict(budget=float('nan')),dict(budget=True),dict(cache=None)):
            with self.assertRaises(ValueError):
                self.run_review(**override)
        audit.preview('risk-free-assumptions wearables/home/technology',ev.criteria(),'snap')
        for token in ['Bearer redacted','user@example.com','/Users/test','secret=private','sk-or-x'+'X'*20]:
            with self.assertRaises(ValueError):
                audit.preview(self.text+' '+token,ev.criteria(),'snap')
        with self.assertRaises(ValueError):
            audit.preview(self.text*4,ev.criteria(),'snap')
        (self.folder/'review.lock').touch()
        with self.assertRaises(ValueError):
            self.run_review()
        self.assertFalse(self.requests)

    def test_failures_cannot_become_support(self):
        short=audit.preview('one short passage',ev.criteria()[:2],'snapshot')
        def check(reason,**kwargs):
            result=self.run_review(bundle=short,public_digest=short['public_digest'],
                                   cache=self.folder/reason,**kwargs)
            self.assertEqual({r['status'] for r in result['rows']},{'abstain'})
            self.assertEqual({r['reason'] for r in result['rows']},{reason})
        check('cap_exceeded',budget=1e-7)
        self.assertFalse(self.requests)
        check('invalid_response',transport=lambda *a,**kw:io.BytesIO(b'{}'))
        def timeout(*a,**kw):
            raise TimeoutError('private')
        check('transport_error',transport=timeout)
        ledger=json.loads((self.folder/'transport_error'/'ledger.json').read_text())
        self.assertGreater(ledger[0]['charged_or_reserved_usd'],0)
        self.assertNotIn('private',json.dumps(ledger))
        # Fake transport requires this file before responding.
        (self.folder/'ledger.json').write_text('[]')
        self.confidence=.7
        check('uncertain')
        self.confidence=1.
        self.answer='unresolved'
        check('insufficient_context')
        for model in ('other',None,'bad model'):
            self.model=model
            check('invalid_response')

    def test_truncated_or_missing_provenance_in_cache_is_invalid(self):
        packet=self.bundle['packets'][0]
        questions=packet['questions']
        answers={k:dict(type='choice',choice=next(iter(q['criteria'])),confidence=1.,
                        probabilities={next(iter(q['criteria'])):1.}) for k,q in questions.items()}
        valid=dict(model=jev.MODEL,answers=answers)
        self.assertIsNotNone(audit._PublicReview._sanitize(valid,questions))
        for invalid in [dict(answers=answers),dict(valid,truncated=True),dict(valid,model='')]:
            self.assertIsNone(audit._PublicReview._sanitize(invalid,questions))

    def test_model_never_approves_or_replaces_a_reader(self):
        rows=[dict(id='TH01',status='supported')]
        out=dict(decision='hold',issues=[{'area':'math'}])
        audit.attach(out,dict(rows=rows),dict(grades=[dict(id='TH01',grade='met')]))
        self.assertEqual(out['decision'],'hold')
        self.assertEqual(out['issues'],[{'area':'math'}])
        out=dict(decision='hold',issues=[],judgment=dict(missing=['TH01']))
        audit.attach(out,dict(rows=rows),dict(grades=[dict(id='TH01',grade='met')]))
        self.assertEqual(out['jev']['comparison']['unverified']['supported'],1)
        self.assertEqual(out['decision'],'hold')
        for grade,status in [('fail','supported'),('met','abstain'),('met','incomplete'),('met','contradicted')]:
            out=dict(decision='eligible for editorial review',issues=[])
            audit.attach(out,dict(rows=[dict(id='TH01',status=status)]),dict(grades=[dict(id='TH01',grade=grade)]))
            self.assertEqual(out['decision'],'hold')
            self.assertEqual(out['jev']['comparison'][grade][status],1)

    def test_changed_rubric_and_invalid_grades_block_before_billing(self):
        rows=ev.criteria()
        for change in [dict(question='Easier?'),dict(grade={}),dict(critical=1)]:
            with self.assertRaises(ValueError):
                ev.score(rows,'',dict(snapshot='x',grades=[dict(id=rows[0]['id'],**change)]),
                         'x',lambda *a:None)

    def test_cli_default_and_preview_cannot_spend(self):
        (self.folder/'memo.md').write_text('Public text. No outside calls.')
        for args in [[],['--jev-preview'],['--jev-prose','--jev-preview']]:
            stdout=io.StringIO()
            with patch('sys.argv',['report_eval',str(self.folder),'--require-ready']+args), \
                    patch('sys.stdout',stdout),patch.object(audit,'review') as live, \
                    self.assertRaises(SystemExit) as exit_status:
                ev.main()
            live.assert_not_called()
            self.assertEqual(exit_status.exception.code,2)
            result=json.loads(stdout.getvalue())
            self.assertEqual('jev_preview' in result,bool(args))
            if '--jev-prose' in args:
                self.assertEqual([len(p['ids']) for p in result['jev_preview']['packets']],[3,7])

    def test_prose_public_example_is_two_independent_readings_even_in_cache(self):
        from investmentideas import editorial
        example=Path(__file__).resolve().parents[2]/'examples'/'AAPL-2026-11-06-revised'
        self.bundle=editorial.preview((example/'memo.md').read_text(encoding='utf-8'), 'snap')
        result=self.run_review()
        self.assertEqual(len(result['rows']),10)
        self.assertEqual(len(self.requests),2)
        lead, argument = [r['state']['excerpts'] for r in self.requests]
        opening=''.join(lead.values())
        full=''.join(argument.values())
        self.assertIn('House decision at the snapshot quote',opening)
        self.assertNotIn('## Business economics',opening)
        self.assertIn('## Business economics',full)
        for heading in ('## Executable valuation','## Source register','## Review status'):
            self.assertNotIn(heading,full)
        self.assertEqual(self.run_review()['additional_usd'],0)
        self.assertEqual(len(self.requests),2)

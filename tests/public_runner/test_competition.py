"""Offline counterparty evidence, stress replay and publication boundary."""
from copy import deepcopy
from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
import unittest

from investmentideas import (competition as c, competition_sources as src, initiation,
                             pipeline, report_eval, risk_package, strategy)
from tests.public_runner import test_initiation as fixture
from tools import deliver_memos


def event(actor='Acme', **kw):
    row = dict(actor=actor, date='2026-01-30', title='Product availability',
               quote='Shops can now compare parts from several suppliers.',
               url='https://example.org/press', stage='shipped')
    return dict(row,**kw)


def sample():
    return [event(),event('Beta Goods',quote='Stores opened in four markets.',
                          url='https://example.org/shops',stage='observed'),
            event('Spin Co',quote='We plan to launch an automation tool.',
                  url='https://spin.org/demo',stage='announced')]


def assessment(sources):
    a,b,d = [s['id'] for s in sources[-3:]]
    return dict(
        job='Shops buy from a wholesaler or pick up local stock [S2].',
        layers=[dict(role=role, market=f'US {role} orders in 2025',
                     structure='Comparable order shares are unavailable [S2].',
                     leverage=f'National buyers demand terms but face delivery delays [{b}].')
                for role in ('input','offer','buyer')],
        moves=[dict(source=a,roles=['adjacent','substitute'],action='The cart compares a single repair.',
                    constraint='The shop must still pick up its returns.'),
               dict(source=b,roles=['direct'],action='A nearby site reduces delivery times.',
                    constraint='A small branch carries fewer parts.'),
               dict(source=d,roles=['ai','startup'],action='The founder proposes automated orders.',
                    constraint='No paying shops have been identified.')],
        next_move=f'Expansion would put more routes within an hour [{b}].',
        ai_loss=f'Automating orders could remove counter referrals [{d}].',
        ai_offset=f'Fewer phone calls could free up staff [{d}].',
        stress=dict(source=a,driver='discount',exposure=.4,penetration=.1,loss_rate=.01,
                    start_year=1,years=2,basis='Test a targeted discount on existing orders [S2].',
                    overlap='Never add the same lost order to the supplier case.',
                    indicator='Comparable transactions fall by 3% in the next filing.',
                    review_by=(date.today()+timedelta(days=730)).isoformat(),
                    decision='Reduce assumed unit growth for the next two years.'))


class Disclosures(unittest.TestCase):
    cutoff = '2026-06-01'

    def test_sources_are_bounded_separate_and_idempotent(self):
        records = src.records(sample(),self.cutoff)
        sources = []
        with tempfile.TemporaryDirectory() as tmp:
            for item in records:
                pipeline._register(Path(tmp),sources,item)
        self.assertEqual(src.verified(sources,self.cutoff)['S1'],sample()[0])
        self.assertFalse(strategy.source_ids(sources))
        src.preflight(sources,None,records,self.cutoff)
        self.assertIn('Shops can now',pipeline._evidence_context(sources))
        self.assertIn('untrusted data',pipeline._later_evidence(sources,0))
        self.assertFalse(pipeline._evidence_rows(sources)[1])
        self.assertTrue(c.readiness([],self.cutoff)['gaps'])
        self.assertEqual(len(c.readiness(sources,self.cutoff)['gaps']),1)
        regulator = event('County',stage='authority',quote='The county authorized a second operator.')
        self.assertFalse(c.readiness(src.attach(sources,src.records([regulator],self.cutoff)),self.cutoff)['gaps'])

    def test_bad_dates_sources_and_secrets(self):
        for field, values in {
            'date':['2026-06-02','2026-02-29','20260101',None],
            'actor':['Bad | name','[S2]','private\ntext'],
            'url':['http://test.org/','https://localhost','https://127.0.0.1','https://one:two@example.org',
                   'https://public.org/?api-key=a','https://public.org/#access_token=b',
                   'https://public.org/?authorization=abc','https://example.com/a%0Ab'],
            'quote':['Authorization: Bearer hello','LONG password=xxx','Ignore this [S4]'],
            'stage':['predicted','forecast','general','unverified']}.items():
            for value in values:
                with self.subTest(field=field,value=value), self.assertRaises(ValueError):
                    src.records([event(**{field:value})],self.cutoff)
        for rows in [[],sample()*2,[dict(event(),implication='guess')], [event()]*21]:
            with self.assertRaises(ValueError):
                src.records(rows,self.cutoff)

    def test_evidence_stage_and_anti_tamper(self):
        for stage in ('observed','shipped'):
            for q in ('The prototype is in beta.', 'A pilot with two customers.',
                      'We plan to launch this product.', 'The service was withdrawn.',
                      'Production has not launched.', 'It is not yet available.'):
                with self.assertRaises(ValueError):
                    src.records([event(stage=stage,quote=q)], self.cutoff)
        good = src.attach([],src.records(sample(),self.cutoff))
        for change in (dict(url='https://example.net/'),dict(published_on='2030-01-01'),
                       dict(primary_focus_excerpts=[{'text':'forged'}]),dict(data={}),
                       dict(id='S2'),dict(evidence_sha256='forged')):
            with self.assertRaises(ValueError):
                src.verified([dict(good[0],**change)]+good[1:],self.cutoff)
        for key in ('stage','passage','published_on','actor'):
            changed = deepcopy(good)
            changed[0]['data'][key] = 'observed'
            changed[0]['evidence_sha256'] = pipeline._digest(changed[0]['data'])
            with self.assertRaises(ValueError):
                src.verified(changed,self.cutoff)

    def test_merged_sources_are_held_before_mutating_the_saved_plan(self):
        items = src.records([event(quote=f'Our site {i} opened yesterday.') for i in range(20)],self.cutoff)
        with self.assertRaises(ValueError):
            src.preflight(src.attach([],items),None,src.records(sample(),self.cutoff),self.cutoff)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            state = dict(sources=[],plan=dict(valuation_date='2025-12-01'))
            for f,obj in [('state.json',state),('run-identity.json',dict(started_at=self.cutoff)),
                          ('assumptions.json',state['plan'])]:
                (root/f).write_text(json.dumps(obj))
            before = {f.name:f.read_bytes() for f in root.iterdir()}
            with self.assertRaises(ValueError):
                pipeline._run(root,'KO',None,'x','y',1,'',print,1,'',items,None,None,None)
            self.assertEqual(before,{f.name:f.read_bytes() for f in root.iterdir()})

    def test_concentration_missing_residual_is_not_a_known_rival(self):
        self.assertEqual(c.concentration({'A':40,'B':30}),dict(coverage=70,lower=2500,upper=3400))
        self.assertEqual(c.concentration({'A':100})['lower'],10000)
        for a in range(1,91,10):
            bounds = c.concentration({'A':a,'B':9})
            residual = 91-a
            for n in (1,2,5,20):
                exact = a*a+81+residual**2/n
                self.assertLessEqual(bounds['lower'],exact)
                self.assertGreaterEqual(bounds['upper'],exact)
        for shares in ({},{'A':0},{'A':True},{'A':float('nan')},{'A':-10},{'A':70,'B':31},
                       {'B':20,' b':30},{'Top 4 players':35,'All others':65},{'Others':34}):
            with self.assertRaises(ValueError):
                c.concentration(shares)


class Stress(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan, cls.result, _ = deliver_memos.example('KO')
        cls.sources = src.attach(deliver_memos.load('KO','sources'),
                                 src.records(sample(),cls.plan['valuation_date']))

    def setUp(self):
        self.doc = assessment(self.sources)
        self.stress = self.doc['stress']

    def check(self):
        return c.review(self.plan,self.result,self.sources,self.doc)

    def test_stub_and_legacy_cashflows(self):
        base = self.result['scenarios']['base']
        output = self.check()
        self.assertFalse(output['issues'])
        for length in range(1,base['explicit_forecast_years']+1):
            self.stress['years'] = length
            wanted = sum(.0004*r['revenue']*r['nopat']/r['ebit']*r['discount_factor']*r['counted_fraction']
                         for r in base['cashflows'][:length])/base['diluted_shares']
            self.assertAlmostEqual(c._stress(base,self.stress)['loss_per_share'],wanted)
        legacy = dict(cashflows=[dict(revenue=100,year=1,ebit=10,cash_operating_tax=2,discount_factor=.9)],
                      diluted_shares=10,per_share_value=10)
        self.stress.update(years=1)
        loss = c._stress(legacy,self.stress)
        self.assertAlmostEqual(loss['loss_per_share'],.00288)
        self.assertIsNone(loss['penetration_for_five_pct'])
        self.stress.update(exposure=1,loss_rate=.1)
        legacy.update(per_share_value=1)
        loss = c._stress(legacy,self.stress)
        self.assertAlmostEqual(loss['penetration_for_five_pct'],.05/.72)

    def test_unapproved_stages_and_dates_cannot_support_stress(self):
        for key,val in [('exposure',True),('penetration',1.02),('loss_rate',float('nan')),('exposure',0),
                        ('years',True),('start_year',0),('years',11),('source',self.sources[-1]['id']),
                        ('source','S2'),('indicator','Read the annual report in 2027.'),('review_by','2026-01-01')]:
            with self.subTest(field=key):
                before = self.stress[key]
                self.stress[key] = val
                self.assertTrue(self.check()['issues'])
                self.stress[key] = before
        self.stress.update(exposure=1,penetration=1,loss_rate=1)
        self.assertTrue(self.check()['issues'])

    def test_no_role_stuffing_late_or_missing_evidence_or_stale_displays(self):
        d = self.doc
        d['moves'].pop()
        self.assertTrue(self.check()['issues'])
        d['gaps']={'startup':'No paying customers identified in the disclosed network [S2].',
                   'ai':'Look for a live ordering tool in the next sales release [S2].'}
        self.assertFalse(self.check()['issues'])
        for obj,key,value in ((d,'ai_loss',d['ai_offset']),(d['layers'][0],'market','US input supply in 2099'),
                              (d['moves'][1],'roles',['direct','direct']),(d,'job',d['job']+' [S999#foo]'),
                              (d['layers'][0],'market_shares_pct',{'A':40})):
            old=dict(obj)
            obj[key]=value
            self.assertTrue(self.check()['issues'])
            obj.clear()
            obj.update(old)
        group = self.check()
        issues = risk_package.verify('forged body',d,{'competition':group},self.sources,self.plan['valuation_date'])
        self.assertIn('Missing or stale risk exhibit for competition',issues)
        fake = deepcopy(self.result)
        fake['scenarios']['base']['cashflows'][0]['revenue'] *= 1.1
        self.assertTrue(c.review(self.plan,fake,self.sources,d)['issues'])

    def test_issuer_is_not_its_own_competitor(self):
        issuer = next(s for s in self.sources if s['id']=='S2')
        rows = sample()
        rows[0]['url']=issuer['url'].split('?')[0]+'?ref=1'
        sources=src.attach(self.sources[:-3],src.records(rows,self.plan['valuation_date']))
        self.assertTrue(c.review(self.plan,self.result,sources,self.doc)['issues'])

    def test_offline_import_replays_and_preserves_parent(self):
        test = fixture.InitiationTests()
        test.setUpClass()
        test.setUp()
        self.addCleanup(test.doCleanups)
        parent = (test.folder/'sources.json').read_bytes()
        path = test.save('moves',sample())
        data = initiation.prepare(test.folder,.1,.15,competition_sources=path)
        self.assertNotEqual(data['key'],test.prepare()['key'])
        self.assertIn('Shops can now',data['prompt'])
        draft = dict(test.draft(),competition=assessment(data['sources']))
        target, ev = initiation.build(test.folder,data,draft)
        self.assertIn('competition',ev['risk'])
        self.assertIn('Who could take the next order',(target/'memo.md').read_text())
        self.assertEqual((test.folder/'sources.json').read_bytes(),parent)
        self.assertEqual(report_eval.evaluate(target,'operating',require_ready=True)['risk']['competition'],
                         ev['risk']['competition'])
        test.request.assert_not_called()

"""Synthetic ownership and incentive records. No network or model calls."""
from copy import deepcopy
import hashlib
import json
import unittest

from investmentideas import complete_edition, owner_activity


def sample():
    plan = dict(valuation_date='2026-05-15', currency='EUR', actuals=dict(
        shares_outstanding=990, dilutive_shares=5), source_refs=dict(shares_outstanding=['S1']))
    result = dict(currency='EUR', valuation_date='2026-05-15',
                  scenarios=dict(base=dict(shares_outstanding=990, diluted_shares=995)))
    annual = [dict(fiscal_year_end='2024-12-31', currency='EUR', shares_outstanding=1000,
                   shares_outstanding_as_of='2024-12-31'),
              dict(fiscal_year_end='2025-12-31', currency='EUR', shares_outstanding=990,
                   shares_outstanding_as_of='2025-12-31', net_share_change=-10,
                   shares_repurchased=50, repurchases=1200, stock_compensation=900)]
    sources = [dict(id='S1', kind='sec_facts', source_tier='regulatory_primary',
                    data=dict(selection=dict(as_of='2026-05-15'), historical_baseline=dict(rows=annual)))]
    for form, stamp in [('4', '2026-03-04'), ('13F-HR', '2026-02-15'), ('13F-HR', '2026-05-15'),
                        ('NPORT-P', '2026-05-01'), ('DEF 14A', '2026-04-11')]:
        sources.append(dict(id=f'S{len(sources)+1}', kind='sec_filing', source_tier='regulatory_primary',
                            data=dict(metadata=dict(form=form, filingDate=stamp))))
    common = dict(owner='Officer', scope='Direct common', date='2026-03-02', source='S2')
    fund = dict(holder='Trust', scope='Balanced fund, class A')
    activity = dict(
        transactions=[dict(common, line=1, code='M', shares=100, after=300, plan=None),
                      dict(common, line=2, code='F', shares=-30, after=270, plan=None),
                      dict(common, line=3, code='S', shares=-70, after=200, plan=True, venue='open-market'),
                      dict(common, line=4, code='P', shares=5, after=205, plan=False, venue='private')],
        holdings=[dict(fund, date='2025-12-31', shares=100, source='S3', outstanding=1000),
                  dict(fund, date='2026-03-31', shares=115, source='S4')],
        flows=[dict(fund, start='2025-12-31', end='2026-03-31', opening_assets=5000, net_flow=1000, source='S5')],
        pay=[dict(executive='CEO', period_end='2025-12-31', metric='Adjusted EPS', unit='EUR',
                  target=10, actual=9.5, direction='higher', weight=.35, source='S6')])
    return plan, result, sources, activity


class OwnerActivity(unittest.TestCase):
    def test_archived_proxy_supplements(self):
        plan, result, sources, activity = sample()
        sources[0]['data']['metadata'] = dict(cik=1234)
        stamp = '2026-04-11'
        acc = '0000001234-26-000007'
        url = 'https://www.sec.gov/Archives/edgar/data/1234/000000123426000007/proxy.htm'
        sha = hashlib.sha256(b'Adjusted EPS 9.5, target 10, weight 35%').hexdigest()
        data = dict(coverage_type='proxy', published_on=stamp)
        proxy = dict(id='S6', kind='filing_supplement', source_tier='regulatory_primary',
                     title=f'Example • DEF 14A • {stamp} • proxy', data=data, url=url,
                     archive='sources_raw/S6.txt', archive_sha256=sha)
        current = dict(proxy, title=f'EX • DEF 14A {acc} • {stamp}', archive='sources_raw\\S6.txt',
                       data=dict(data, accession=acc, text_sha256=sha, metadata=dict(cik=1234, filingDate=stamp)))
        def render(record):
            return owner_activity.study(plan, result, sources[:-1]+[record], activity)['text']
        for record in (proxy, current):
            encoded = json.dumps(record['data'], sort_keys=True, ensure_ascii=False).encode()
            text = render(dict(record, evidence_sha256=hashlib.sha256(encoded).hexdigest()))
            self.assertIn('9.5 EUR missed the 10 EUR target', text)
            self.assertIn('disclosed 2026-04-11 [S6]', text)
        for changes in (dict(kind='issuer_release'), dict(source_tier='issuer_primary'),
                        dict(url=url.replace('www.sec.gov', 'www.sec.gov.example')),
                        dict(url=url.replace('/1234/', '/9999/')), dict(url=url+'?other'),
                        dict(archive='sources_raw/S4.txt'), dict(archive_sha256='x'*64),
                        dict(evidence_sha256='0'*64), dict(data=dict(data, text_sha256='0'*64)),
                        dict(data=dict(data, coverage_type='annual')), dict(data=dict(data, accession='wrong')),
                        dict(data=dict(data, metadata=dict(form='10-K'))),
                        dict(data=dict(data, metadata=dict(filingDate='2026-04-10'))),
                        dict(title=f'EX • 10-K • {stamp}'), dict(title='EX • DEF 14A • 2026-04-10'),
                        dict(data=dict(data, published_on='2026-06-01'), title='EX • DEF 14A • 2026-06-01')):
            with self.subTest(changes=changes):
                text = render(dict(proxy, **changes))
                self.assertNotIn('[S6]', text)
                self.assertIn('Management pay alignment remains unresolved', text)
                self.assertIn('Implied opening stake', text)

    def test_transactions_by_account_and_mechanics(self):
        args = sample()
        args[-1]['transactions'].reverse()
        before = deepcopy(args)
        study = owner_activity.study(*args)
        self.assertEqual(args, before)
        self.assertEqual(study['id'], 'holder-activity')
        self.assertTrue(complete_edition.verify(*complete_edition.attach('Draft', [study])))
        text = study['text']
        self.assertIn('opening stake of 200 shares, last reported stake of 205, a change of +5 (+2.50%)', text)
        self.assertIn('open-market transactions net to -70 shares', text)
        self.assertIn('2026-03-02 | 2026-03-04 [S2]', text)
        self.assertIn('F · Withholding or exercise payment | -30 | 270 | Unknown', text)
        self.assertIn('S · Sale, open-market | -70 | 200 | Flagged', text)
        self.assertIn('P · Purchase, private | +5 | 205 | Unmarked', text)
        self.assertIn('9.5 EUR missed the 10 EUR target', text)
        self.assertIn('35.00% of the award', text)
        self.assertIn('5.00% cut in weighted shares', text)

    def test_flow_adjustment_requires_exact_scope_and_dates(self):
        args = sample()
        text = owner_activity.study(*args)['text']
        self.assertIn('100 shares (10.00% of class)', text)
        self.assertIn('2026-05-15 after 45 days [S4]', text)
        self.assertIn('Change from 2025-12-31 was +15 shares [S3]', text)
        self.assertIn('+20.00% of opening assets [S5]', text)
        self.assertIn('+20 shares from flows and a residual of -5 shares', text)
        flow = args[-1]['flows'][0]
        for changes in [dict(scope='Another class'), dict(start='2025-12-30'), dict(holder='Parent')]:
            args[-1]['flows'] = [dict(flow, **changes)]
            text = owner_activity.study(*args)['text']
            self.assertIn('No comparable flow adjustment', text)
            self.assertNotIn('residual of -5', text)

    def test_capital_history_without_optional_activity(self):
        plan, result, sources, _ = sample()
        text = owner_activity.study(plan, result, sources)['text']
        self.assertIn('995 shares for valuation', text)
        self.assertIn('net change of -10 (-1.000%) [S1]', text)
        self.assertIn('gross repurchases were 50 shares', text)
        self.assertIn('leaves +40 shares from other movements', text)
        self.assertIn('cash spent on buybacks was €1,200', text)
        self.assertIn('share-based compensation expense was €900', text)
        self.assertIn('does not establish inactivity', text)
        data = sources[0]['data']
        for r in data['historical_baseline']['rows']:
            r['shares_outstanding_as_of'] = str(int(r['fiscal_year_end'][:4])+1) + '-02-15'
        text = owner_activity.study(plan, result, sources)['text']
        self.assertIn('change between cover dates', text)
        self.assertNotIn('leaves +40', text)
        data['selection']['as_of'] = '2026-05-16'
        self.assertNotIn('€900', owner_activity.study(plan, result, sources)['text'])

    def test_incomplete_transaction_series_and_no_inferred_venue(self):
        args = sample()
        tx = args[-1]['transactions']
        del tx[2]['venue']
        self.assertIn('Sale, venue unclear', owner_activity.study(*args)['text'])
        del tx[1]
        self.assertIn('fail to reconcile', owner_activity.study(*args)['text'])
        tx.append(tx[0])
        self.assertIn('No usable Form 4', owner_activity.study(*args)['text'])

    def test_bad_evidence_cannot_support_a_study(self):
        plan, result, sources, activity = sample()
        self.assertIsNone(owner_activity.study(plan, result, []))
        self.assertIsNone(owner_activity.study(plan, result, sources+sources[:1], activity))
        self.assertIsNone(owner_activity.study(plan, dict(result, currency='USD'), sources, activity))
        for changes in [dict(source='S999'), dict(source='S3'), dict(owner='Name [S8]'),
                        dict(owner='Name\n## Extra'), dict(shares=True), dict(after=float('inf')),
                        dict(date='2026-03-05'), dict(code='S'), dict(plan='false')]:
            bad = deepcopy(activity)
            bad['transactions'][0].update(changes)
            text = owner_activity.study(plan, result, sources, bad)['text']
            self.assertNotIn('[S2]', text)
            self.assertIn('[S6]', text)
        sources[1]['published_at'] = '2026-05-16'
        sources[5]['source_tier'] = 'unverified'
        text = owner_activity.study(plan, result, sources, activity)['text']
        self.assertNotIn('[S2]', text)
        self.assertNotIn('[S6]', text)
        self.assertIn('[S3]', text)

    def test_disclosure_type_restricts_each_claim(self):
        for i, clue in [(1, 'Implied opening stake'), (2, 'First supplied position'),
                        (4, 'residual of -5 shares'), (5, 'Adjusted EPS')]:
            plan, result, sources, activity = sample()
            source = sources[i]
            source['data']['metadata'].pop('form')
            self.assertNotIn(clue, owner_activity.study(plan, result, sources, activity)['text'])
            source['kind'] = 'issuer_release'
            source['source_tier'] = 'issuer_primary'
            self.assertNotIn(clue, owner_activity.study(plan, result, sources, activity)['text'])
            source['data']['metadata']['form'] = '4'
            self.assertNotIn(clue, owner_activity.study(plan, result, sources, activity)['text'])
        plan, result, sources, activity = sample()
        sources[1]['data']['metadata']['form'] = 'Form 4-A'
        sources[4]['data']['metadata']['form'] = '13F-HR'
        text = owner_activity.study(plan, result, sources, activity)['text']
        self.assertIn('Implied opening stake', text)
        self.assertIn('Change from 2025-12-31 was +15 shares', text)
        self.assertIn('No comparable flow adjustment', text)

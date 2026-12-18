"""Historical tests must keep growth, margin and the owner payoff on one dated basis."""
from copy import deepcopy
from datetime import date
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from investmentideas import (fieldwork, investment_studies, operating_precedents as record,
                             owner_cash, valuation)
from tests.public_runner.test_growth_budget import example, OWNER, pin


def archive():
    p, s = example()
    s[0]['data']['historical_baseline']['rows'].insert(0, dict(
        fiscal_year_start='2021-01-01', fiscal_year_end='2021-12-31', currency='USD',
        revenue=634, operating_income=70, invested_capital=350))
    tags = {}
    for y in range(2010, 2026):
        sales = 1000 - (2025-y)*100 if y >= 2022 else 480+(y-2010)*14
        profit = 200 - (2025-y)*25 if y >= 2022 else 70
        capital = 700 - (2025-y)*100 if y >= 2022 else 350
        for tag, value in [('Revenues', sales), ('OperatingIncomeLoss', profit),
                           ('Assets', capital+80), ('LiabilitiesCurrent', 80)]:
            row = dict(val=value, form='10-K', filed=f'{y+1}-02-01', end=f'{y}-12-31',
                       accn=f'0000000032-{(y+1)%100:02d}-001234')
            if tag not in ('Assets', 'LiabilitiesCurrent'):
                row['start'] = f'{y}-01-01'
            tags.setdefault(tag, dict(units=dict(USD=[])))['units']['USD'].append(row)
    raw = dict(cik=32, facts={'us-gaap': tags})
    link(p, s, raw)
    return p, s, raw


def link(p, s, raw):
    packed = json.dumps(raw, sort_keys=True, separators=(',', ':')).encode()
    digest = hashlib.sha256(packed).hexdigest()
    s[0]['data']['canonical_payload_sha256'] = digest
    s[0].update(archive='sources_raw/S1.json', archive_sha256=digest, url='https://data.sec.gov/api/xbrl/companyfacts/CIK0000000032.json')
    pin(p, s)
    return packed


def reported(raw):
    return record.annual(raw, 'USD', date(2026,3,31))


def exhibits(p, s, raw, owner=OWNER):
    result = valuation.evaluate(p)
    return {row['id']:row['text'] for row in investment_studies.studies(
        p, result, s, owner=owner, raw_facts=raw)}


class OperatingPrecedents(unittest.TestCase):
    def test_joint_hits_never_combine_the_best_sales_and_best_margin_from_separate_years(self):
        pairs = [(.12,.09), (.01,.19), (.08,.11)]
        self.assertEqual(record.counts(pairs, .10, .15), (1,1,0))
        self.assertEqual(record.counts(pairs, .08, .11), (2,2,1))
        self.assertEqual(record.counts([], .07, .16), (0,0,0))

    def test_pairs_are_same_filing_exact_horizon_with_a_complete_middle(self):
        p, s, raw = archive()
        rows = reported(raw)
        self.assertEqual((len(rows), rows[0]['start']), (15,date(2011,1,1)))
        g, m = list(record.windows(rows,8))[-1]
        self.assertAlmostEqual((1+g)**8, 1000/(480+7*14))
        self.assertAlmostEqual(m, .20)
        self.assertEqual(len(list(record.windows(rows,8))),7)
        for span in [0, -1, True, 2.5]:
            with self.assertRaises(ValueError):
                list(record.windows(rows,span))
        for patch in [dict(accn='0000000032-19-001235'), dict(filed='2027-02-01'), dict(form='8-K')]:
            bad = deepcopy(raw)
            bad['facts']['us-gaap']['OperatingIncomeLoss']['units']['USD'][8].update(patch)
            self.assertEqual(list(record.windows(reported(bad),8)), [])

    def test_later_conflicts_and_future_comparatives_never_rewrite_prior_margins(self):
        p, s, raw = archive()
        ops = raw['facts']['us-gaap']['OperatingIncomeLoss']['units']['USD']
        prior = reported(raw)
        ops.append(dict(ops[8], filed='2026-04-01', val=-10))
        self.assertEqual(reported(raw),prior)
        ops.append(dict(ops[8], val=100))
        self.assertFalse(list(record.windows(reported(raw),8)))
        ops.reverse()
        self.assertFalse(list(record.windows(reported(raw),8)))

    def test_loss_years_are_included_and_currencies_stay_separate(self):
        p, s, raw = archive()
        flows = raw['facts']['us-gaap']['OperatingIncomeLoss']['units']
        flows['USD'][-1]['val'] = -20
        flows['CAD'] = [dict(flows['USD'][-1],val=300)]
        rows = reported(raw)
        self.assertEqual(list(record.windows(rows,8))[-1][1],-.02)
        self.assertEqual(len(rows),15)
        self.assertFalse(reported(dict(raw, facts={'us-gaap':{}})))

    def test_replayed_study_reprices_and_excludes_the_initial_stub(self):
        p, s, raw = archive()
        before = deepcopy((p,s,raw))
        text = exhibits(p,s,raw)['model-operating-precedents']
        self.assertIn('| Base | 8 |',text)
        self.assertIn(' of 7 |',text)
        self.assertIn('peak of 20.00%',text)
        self.assertIn('ten-year annual resale return',text)
        self.assertNotIn('ten-year annual resale return',exhibits(p,s,raw,None)['model-operating-precedents'])
        self.assertEqual(before,(p,s,raw))

    def test_no_other_issuer_untied_origin_later_selection_or_edited_evidence(self):
        for change in ('cik','date','data','digest','period'):
            p, s, raw = archive()
            if change == 'cik':
                raw['cik'] = 123
                link(p,s,raw)
            elif change == 'date':
                s[0]['data']['selection']['as_of'] = '2026-04-30'
                link(p,s,raw)
            elif change == 'data':
                raw['facts']['us-gaap']['OperatingIncomeLoss']['units']['USD'][2]['val'] = 300
            elif change == 'digest':
                s[0]['evidence_sha256'] = '1'*64
            else:
                p['reported_inputs']['operating_reference']['period']['end_date'] = '2025-12-30'
            with self.subTest(change=change):
                self.assertNotIn('model-operating-precedents',exhibits(p,s,raw))

    def test_unchanged_first_full_year_higher_and_lower_terminal_income_and_owner_price(self):
        p, s, raw = archive()
        c = valuation.evaluate(p)['scenarios']['base']
        original = deepcopy(c)
        paths = [record.margin_case(c,1,k) for k in (.12,.24)]
        for test, expected in zip(paths,(.12,.24)):
            self.assertEqual(test['cashflows'][:2],c['cashflows'][:2])
            self.assertAlmostEqual(test['cashflows'][-1]['ebit_margin'],expected)
            for a,b in zip(test['cashflows'],c['cashflows']):
                for field in ('revenue','net_reinvestment','discount_factor'):
                    self.assertEqual(a[field],b[field])
            pv = sum((r['nopat']-r['net_reinvestment'])*r['discount_factor']*r['counted_fraction']
                     for r in test['cashflows'])
            last = c['cashflows'][-1]['ebit_margin']
            self.assertAlmostEqual(test['enterprise_value'],pv+c['pv_terminal_value']*expected/last)
        prices = [owner_cash.price(owner_cash.assumptions(p,k),OWNER)['horizons']['10']['entry'] for k in paths]
        self.assertGreater(prices[1],prices[0])
        self.assertEqual(original,c)
        for bad in (-.1,0,1.1,True,float('nan')):
            with self.assertRaises(ValueError):
                record.margin_case(c,1,bad)

    def test_preserves_tax_basis_and_research_outlays(self):
        p, s, raw = archive()
        for case in p['scenarios'].values():
            case.update(terminal_tax_rate=.25, rnd_share_path=[.1]*10, rnd_basis='reported_share')
        base = valuation.evaluate(p)['scenarios']['base']
        changed = record.margin_case(base,1,.22,[.1]*10)
        expected = base['cashflows'][-1]['revenue']*.22*.75+base['terminal_rnd_net_investment']
        self.assertAlmostEqual(changed['terminal_nopat'],expected)
        with self.assertRaises(ValueError):
            record.margin_case(base,1,.92,[.1]*10)

    def test_archived_path_attaches_once_and_rejects_tampering(self):
        p, s, raw = archive()
        with TemporaryDirectory() as temp:
            root=Path(temp)
            (root/'sources_raw').mkdir()
            f=root/'sources_raw/S1.json'
            f.write_bytes(link(p,s,raw))
            result=valuation.evaluate(p)
            studies, receipt=fieldwork.automatic(root,p,result,s,OWNER)
            self.assertEqual(receipt,'sources_raw/S1.json')
            self.assertEqual([r['id'] for r in studies].count('model-operating-precedents'),1)
            f.write_bytes(f.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'changed'):
                fieldwork.automatic(root,p,result,s,OWNER)

    def test_conflicting_total_cannot_promote_a_component_or_double_the_margin(self):
        p, s, raw = archive()
        tags = raw['facts']['us-gaap']
        revenue = tags['Revenues']['units']['USD']
        same = revenue[7]
        component = dict(same, val=same['val']/2)
        revenue.append(dict(same, val=same['val']+1))
        tags['RevenueFromContractWithCustomerExcludingAssessedTax'] = {'units':{'USD':[component]}}
        for _ in range(2):
            link(p,s,raw)
            self.assertNotIn('model-operating-precedents',exhibits(p,s,raw))
            self.assertNotIn(same['end'],[str(row['end']) for row in reported(raw)])
            revenue.reverse()

    def test_revenue_basis_switch_needs_equal_recast_observation(self):
        p, s, raw = archive()
        tags = raw['facts']['us-gaap']
        revenue = tags['Revenues']['units']['USD']
        tags['SalesRevenueNet'] = {'units':{'USD':revenue[:9]}}
        del revenue[:9]
        self.assertEqual(len(reported(raw)),7)
        tags['SalesRevenueNet']['units']['USD'].append(dict(revenue[0]))
        self.assertEqual(len(reported(raw)),15)
        tags['SalesRevenueNet']['units']['USD'][-1]['val'] -= 10
        self.assertEqual(len(reported(raw)),7)

    def test_flat_sales_still_have_a_record_without_a_reinvestment_ratio(self):
        p, s, raw = archive()
        for r in raw['facts']['us-gaap']['Revenues']['units']['USD']:
            r['val'] = 1000
        for r in s[0]['data']['historical_baseline']['rows']:
            r['revenue'] = 1000
        link(p,s,raw)
        p.pop('reinvestment_reference',None)
        text = exhibits(p,s,raw)
        self.assertNotIn('model-growth-budget',text)
        self.assertIn('model-operating-precedents',text)

    def test_conflicting_fiscal_anchors_and_uncited_issuers_do_not_get_a_price(self):
        for reason in ['timing','instant','issuer','security']:
            p, s, raw = archive()
            if reason == 'timing':
                p['valuation_timing']['anchor_date']='2025-05-01'
            elif reason == 'instant':
                p['input_dates']['net_debt']={'instant':'2025-05-01'}
            elif reason == 'issuer':
                p['ticker']='NVDA'
                s[0]['data']['metadata'].update(ticker='AAPL',cik=320193)
                raw['cik']=320193
                link(p,s,raw)
            else:
                p['ticker']='GOOG'
                s[2]['data']['symbol']='GOOGL'
            with self.subTest(reason=reason):
                self.assertFalse(exhibits(p,s,raw))

    def test_full_year_without_a_phase_field_preserves_all_nine_intervals(self):
        p,s,raw = archive()
        p.pop('valuation_timing')
        v=valuation.evaluate(p)
        for c in v['scenarios'].values():
            for flow in c['cashflows']:
                flow.pop('phase',None)
        text=record.study(p,v,s,raw,'S1')['text']
        self.assertIn('| Base | 9 |', text)

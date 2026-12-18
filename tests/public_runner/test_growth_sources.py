"""The split of incremental profit is a sensitivity, never an alternative signed forecast."""
import copy
import json
import unittest

from investmentideas import growth_sources as growth, pipeline
from tools import deliver_memos as delivery


def evidence():
    quotes = ['Price per case increased by 4% on existing contracts.',
              'Investment in manufacturing capacity totaled $420 million.']
    data = dict(metadata=dict(filingDate='2025-02-01', ticker='KO'), excerpts=[quotes[0], dict(text=quotes[1])])
    sources = [dict(id='S1',kind='sec_filing',source_tier='regulatory_primary',
                    data=data,evidence_sha256=pipeline._digest(data))]
    rows = [dict(name=name, observation=quotes[i], source_ref='S1', years=4+i, share=.5, intensity=4*i,
                 mechanism='Competitors can match the contract terms once exclusive rights expire.',
                 indicator='Net sales per case rise less than 2% in both regions.', review_by='2030-02-01')
            for i,name in enumerate(('Price','New capacity'))]
    return sources,rows


class GrowthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan, result, _ = delivery.example('KO')
        cls.base = result['scenarios']['base']
        draft = json.loads((delivery.FIXTURES/'decision/initiation-ko.json').read_text())
        cls.owner = dict(draft['owner'],quote_date='2026-11-25',hurdle=.10,margin_of_safety=.15,currency='USD')

    def test_continuing_stream_with_two_expiry_dates_prices_both_horizons(self):
        sources,rows = evidence()
        before = copy.deepcopy((self.plan,self.base,self.owner))
        info,lines = growth.study(self.plan,self.base,self.owner,rows,sources,'KO')
        b = self.base
        p,r,g = b['terminal_nopat'], b['terminal_rate'], b['terminal_growth']
        # Four years split evenly, one year of the second advantage, then competition.
        flows = [p*(1+g)**i*(1-2*g) for i in range(4)]
        flows.append(p*(1+g)**4*(1-g*(2+.5/r)))
        pv = p*(1+g)**5/r
        for flow in reversed(flows):
            pv = (pv+flow)/(1+r)
        case = info['calculation']
        self.assertEqual(case['extra_years'],5)
        self.assertAlmostEqual(case['tail']/pv,1)
        diff = (pv-b['terminal_enterprise_value'])*b['cashflows'][-1]['discount_factor']/b['diluted_shares']
        self.assertAlmostEqual(case['value'],b['per_share_value']+diff)
        bound = growth.reprice(self.plan,b,self.owner)
        self.assertLess(case['value'],bound['value'])
        for h in ('5','10'):
            self.assertLess(case['owner']['returns'][h],bound['owner']['returns'][h])
        self.assertIn('[S1]', '\n'.join(lines))
        self.assertEqual((self.plan,self.base,self.owner),before)

    def test_old_ledgers_and_gliding_rates_use_the_last_discount_factor(self):
        for name in ('AAPL','KO'):
            plan, result, _ = delivery.example(name)
            b = result['scenarios']['base']
            limit = growth.reprice(plan,b,self.owner)
            pct = b['terminal_reinvestment']/b['terminal_nopat']
            expected = b['terminal_enterprise_value']/(1-pct)
            self.assertAlmostEqual(limit['tail']/expected,1)
            saving = pct*expected*b['cashflows'][-1]['discount_factor']/b['diluted_shares']
            self.assertAlmostEqual(limit['value']-b['per_share_value'],saving)
            self.assertEqual(set(limit['owner']['returns']),{'5','10'})

    def test_incoherent_or_short_forecast_cannot_produce_a_bound(self):
        for edit in (dict(terminal_growth=0.),dict(terminal_rate=.01),
                     dict(terminal_fcff=1),dict(cashflows=self.base['cashflows'][:9])):
            with self.subTest(edit=next(iter(edit))), self.assertRaises(ValueError):
                growth.reprice(self.plan,dict(self.base,**edit),self.owner)

    def test_missing_overlapping_stale_or_foreign_evidence_cannot_price_a_split(self):
        sources,rows = evidence()
        def price(data,items):
            return growth.study(self.plan,self.base,self.owner,items,data,'KO',issued_on='2028-01-01')
        for edit in (dict(source_ref=['S1']),dict(observation=rows[1]['observation']),
                     dict(observation='Revenue increased by $40 billion in the year.'),
                     dict(observation=rows[1]['observation'][11:-1]),
                     dict(name='new capacity'),dict(intensity=True),dict(intensity=-1),
                     dict(mechanism='Competitive advantage'),dict(share=.55),dict(years=False),
                     dict(years=0),dict(years=101),dict(indicator='By FY2029'),dict(review_by='2027-01-01')):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                price(sources,[dict(rows[0],**edit),rows[1]])
        for change in (dict(ticker='MSFT'),dict(filingDate='2029-01-01'),{}):
            src=copy.deepcopy(sources[0])
            src['data']['metadata'].update(change)
            src['evidence_sha256']=pipeline._digest(src['data']) if change else 'wrong'
            with self.subTest(change=change), self.assertRaises(ValueError):
                price([src],rows)

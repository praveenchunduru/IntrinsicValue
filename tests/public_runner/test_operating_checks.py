"""Independent economic checks on more than one business model. No provider access."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from investmentideas import complete_edition, fieldwork, operating_checks as oc, valuation
from tests.public_runner.test_valuation import plan as flat
from tests.public_runner.test_investment_studies import inputs


def obligation():
    return dict(cash=194,accessible=.5,line=2250,drawn=0,letters=5,rollover=1200,maturities=750,
                operating_cash=952,supplier_call=918,embedded=0,discount_rate=.0898,delay_years=1,
                payments=[dict(as_of='2026-03-31',source='S4',remaining=295),
                          dict(as_of='2026-02-27',source='S2',remaining=450)])


class Tests(unittest.TestCase):
    stamps={'S2':'2026-02-27','S4':'2026-05-01'}

    def cash(self, row):
        return oc.funding(row,self.stamps,'2026-09-30',804.958)

    def test_newest_commitment_controls_even_when_earliest_record_is_last(self):
        row=obligation()
        result=self.cash(row)
        self.assertEqual(result['after_line'],34)
        self.assertEqual(result['residual'],131)
        self.assertEqual(result['outstanding'],295)
        self.assertAlmostEqual(result['timing_per_share'],295*(1-1/1.0898)/804.958)
        self.assertAlmostEqual(result['loss_per_share'],295/804.958)
        row['payments'].reverse()
        self.assertEqual(result,self.cash(row))
        row['payments'].append(dict(as_of='2026-04-10',source='S4',remaining=0))
        self.assertEqual(self.cash(row)['incremental'],0)

    def test_earlier_supplier_payment_and_restricted_cash(self):
        row=dict(obligation(),supplier_call=1377,embedded=295)
        result=self.cash(row)
        self.assertEqual(result['after_line'],-130)
        self.assertEqual(result['residual'],-33)
        self.assertAlmostEqual(result['required_access'],130/194)
        self.assertIsNone(self.cash(dict(row,cash=0))['required_access'])
        self.assertEqual(self.cash(dict(row,accessible=1))['residual'],64)
        for key,n in [('accessible',1.2),('letters',2251),('embedded',296),('cash',False),
                      ('drawn',-1),('operating_cash',float('nan'))]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.cash(dict(row,**{key:n}))

    def test_cannot_use_late_or_conflicting_balance(self):
        for stamp in ('2026-02-01','2026-11-30'):
            with self.assertRaises(ValueError):
                oc.funding(obligation(),dict(self.stamps,S4=stamp),'2026-09-30',800)
        r=obligation()
        r['payments'].append(dict(r['payments'][0],remaining=220))
        with self.assertRaises(ValueError):
            self.cash(r)

    def test_meal_with_a_delivery_partner(self):
        row=dict(price=30,variable_cost=13,displaced=2,existing_service=1,new_service=7,
                 tax=.25,required_return=.12,investment=100_000,annual_units=1500)
        x=oc.transaction(row)
        self.assertEqual([x['existing'],x['new'],x['annual_profit'],x['required_units']],[14,8,9000,2000])
        self.assertIsNone(oc.transaction(dict(row,new_service=16))['required_units'])

    def test_healthcare_capacity_includes_retirements_and_partial_first_year(self):
        r=dict(base_year=2026,installed=5,retired=1,productivity=500,
               years=[dict(year=2027,target=2600,committed=2,opening_fraction=.5),
                      dict(year=2028,target=3000,committed=1,opening_fraction=1)])
        a,b=oc.expansion(r,2)
        self.assertEqual((a['shortfall'],a['needed'],b['shortfall']),(100,1,0))
        for horizon in (1,3):
            with self.assertRaises(ValueError):
                oc.expansion(r,horizon)
        r['years'][1]['year']=2029
        with self.assertRaises(ValueError):
            oc.expansion(r,2)

    def test_outside_comparison_respects_stub_and_expiry(self):
        flows=[dict(discount_factor=.99,counted_fraction=.1),dict(discount_factor=.9)]
        x=oc.outside(dict(after_tax_gaps=[10]),dict(cashflows=flows,diluted_shares=2,terminal_rate=.1))
        self.assertAlmostEqual(x['expiry'],.495)
        self.assertAlmostEqual(x['explicit'],4.995)
        self.assertAlmostEqual(x['level'],49.995)

    def test_legacy_fixed_rate_and_model_replay(self):
        p=flat()
        p['valuation_date']='2026-03-31'
        r=valuation.evaluate(p)
        v=dict(basis='Dated manufacturer results [S1] in 2026.',limit='Capital requirements could rise next year.')
        source=dict(id='S1',kind='sec_filing',source_tier='regulatory_primary',
                    data=dict(metadata=dict(filingDate='2026-02-20')))
        checks=dict(outside=dict(v,after_tax_gaps=[12e6,15e6]),expansion=dict(v,unit='slots',installed=12,
                  retired=1,productivity=100,base_year=2025,years=[
                  dict(year=i,target=1250,committed=2,opening_fraction=.25) for i in range(2026,2031)]))
        chapters=oc.studies(p,r,[source],checks)
        self.assertEqual(len(chapters),2)
        notes = [dict(id='S2', kind='user_evidence', data='An analyst note.'),
                 dict(id='S3', kind='sec_filing', data=dict(metadata='malformed'))]
        self.assertEqual(chapters, oc.studies(p, r, [source]+notes, checks))
        text, receipt=complete_edition.attach('Memo',chapters)
        self.assertTrue(complete_edition.verify(text,receipt))
        self.assertIn('2026',chapters[0]['title'])
        years=checks['expansion']
        years['base_year']=1900
        for item in years['years']:
            item['year']-=125
        with self.assertRaisesRegex(ValueError,'cohort'):
            oc.studies(p,r,[source],checks)

    def test_verified_calculations_enter_the_reader_copy(self):
        p,s=inputs()
        r=valuation.evaluate(p)
        s[1]['published_on']='2026-03-12'
        row=dict(unit='ticket',price=67,variable_cost=30,displaced=2,existing_service=1,new_service=7,
                 tax=.21,required_return=.10,investment=300000,annual_units=1500,
                 basis='The 2025 annual report supports the price [S2].',limit='Orders may vary in size across channels.')
        record=dict(operating_checks=dict(transaction=row))
        with TemporaryDirectory() as d:
            folder=Path(d)
            rows,record['research']=fieldwork.assemble(folder,p,r,s,record,None)
            text,record['studies']=complete_edition.attach('Thesis',rows)
            self.assertIn('USD 34.00',text)
            self.assertTrue(fieldwork.verify(folder,text,p,r,s,record))
            record=deepcopy(record)
            record['operating_checks']['transaction']['investment']=480000
            self.assertFalse(fieldwork.verify(folder,text,p,r,s,record))

"""Offline tests for joint DCF, reinvestment and resale sensitivities."""
from copy import deepcopy
import unittest

from investmentideas import complete_edition, owner_evidence, valuation
from investmentideas.investment_studies import studies
from tests.public_runner.test_market_consistency import plan, hand_value, wacc
from tests.public_runner.test_owner_evidence import example
from tools import deliver_memos


def inputs(years=10, price=32, timing=True):
    p = plan(years, timing=timing)
    p.update(market_price=price, input_dates=dict(market_price=dict(observed_at='2026-03-31')))
    p['source_refs']['market_price'] = ['S3']
    rows = [dict(currency='USD', fiscal_year_start=f'{2022+i}-01-01', fiscal_year_end=f'{2022+i}-12-31',
                 revenue=700+100*i, operating_income=125+25*i, invested_capital=400+100*i) for i in range(4)]
    sources = [
        dict(id='S1', kind='sec_facts', source_tier='regulatory_primary',
             data=dict(metadata=dict(cik=32), selection=dict(as_of='2026-03-31'), historical_baseline=dict(rows=rows))),
        dict(id='S2', kind='sec_filing', published_on='2026-02-16', source_tier='issuer_primary'),
        dict(id='S3', kind='market_snapshot', data=dict(regularMarketPrice=price, currency='USD',
                                                        quote_observed_at_utc='2026-03-31'))]
    return p, sources


def texts(chapters):
    return {item['id']: item['text'] for item in chapters}


class Studies(unittest.TestCase):
    def test_glide_and_flat_rates_account_for_the_stub_and_bridge(self):
        p, sources = inputs()
        result = valuation.evaluate(p)
        before = deepcopy((p, sources, result))
        chapters = studies(p, result, sources)
        body, manifest = complete_edition.attach('A draft', chapters)
        self.assertTrue(complete_edition.verify(body, manifest))
        self.assertEqual((p, sources, result), before)
        out = texts(chapters)
        self.assertEqual(set(out), {'model-price-hurdle', 'model-duration', 'model-reinvestment-reset'})
        self.assertIn('The price falls inside', out['model-price-hurdle'])
        study = out['model-duration']
        self.assertIn('extra years to match the quote', study)
        # 25 annual gain × 80% after tax / 100 added capital = 20%.
        for name, flat in (('Model', None), ('Flat', wacc(1.2))):
            line = next(line for line in study.splitlines()
                        if line.startswith('| '+name) and '20.00%' in line)
            floor = hand_value(p, flat=flat, terminal_roic=flat or wacc(.9))
            lasting = hand_value(p, flat=flat, terminal_roic=.20)
            self.assertIn(f'| ${floor:.2f} |', line)
            self.assertTrue(line.endswith(f'| ${lasting:.2f} |'), line)

    def test_reset_rebuilds_cash_and_earnings_together_before_fade(self):
        p, sources = inputs(price=60)
        result = valuation.evaluate(p)
        out = texts(studies(p, result, sources))
        self.assertIn('cannot close it', out['model-duration'])
        table = out['model-reinvestment-reset']
        for n in (3, 6):
            line = next(line for line in table.splitlines() if line.startswith(f'| Years {11-n}–10 |'))
            base = result['scenarios']['base']
            rows = base['cashflows']
            profit = prior = rows[-n-1]['nopat']
            pv = fixed = sum(row['pv_fcff'] for row in rows[:-n]) - 50
            for row in rows[-n:]:
                profit += .2 * row['net_reinvestment']
                pv += (profit - row['net_reinvestment']) * row['discount_factor']
                fixed += (row['nopat'] - (row['nopat'] - prior)/.2) * row['discount_factor']
                prior = row['nopat']
            factor = rows[-1]['discount_factor']
            original = factor * (1-.045/.15) / (wacc(.9)-.045)
            self.assertIn(f'| ${(pv + profit*original)/100:.2f} |', line)
            self.assertIn(f'| ${(fixed + prior*original)/100:.2f} |', line)
            # Price the finite renewal backwards from a flat stream after year 10.
            for years in (5, 10):
                end = profit * 1.045**years / wacc(.9)
                for i in reversed(range(years)):
                    ret = .2 + (wacc(.9) - .2)*i/years
                    end = (profit * 1.045**i * (1 - .045/ret) + end) / (1+wacc(.9))
                self.assertIn(f'| ${(pv + factor*end)/100:.2f} |', line)

    def test_resale_requires_supported_owner_receipts_and_credits_dividends(self):
        p, sources = inputs(price=100)
        r = valuation.evaluate(p)
        data = example()[2]
        data['paths']['base']['dividends'] = 2
        owner = owner_evidence.build_owner_evidence(p, r, data, source_ids={'S1','S2'})['owner']
        text = texts(studies(p, r, sources, owner=owner))['model-resale']
        # Base's sale target includes ten interim payouts. Apply the buffer once.
        payouts = 2 * (1.1**10-1) / .1
        raw, buffered = (entry * 1.1**10 - payouts for entry in (100, 100/.85))
        self.assertIn(f'| 10 | Base | $100.00 | ${raw:.2f} | ${buffered:.2f} | {raw/5:.2f}×', text)
        self.assertIn('| Base | 20.00× | 6.67% | 33.33% | 11.81× |', text)
        self.assertIn('break-even weight', text)
        self.assertIn('| 10 | Bear | $0.00 | $259.37 | $305.15 | — | — |', text)
        owner['10']['scenarios'][0]['exit_price'] = 5000
        out = texts(studies(p, r, sources, owner=owner))
        self.assertNotIn('model-resale', out)
        self.assertIn('model-duration', out)

    def test_short_forecasts_and_missing_history_preserve_independent_tests(self):
        p, sources = inputs(years=3)
        r = valuation.evaluate(p)
        out = texts(studies(p, r, sources))
        self.assertNotIn('model-reinvestment-reset', out)
        self.assertNotIn('| Flat', out['model-duration'])
        p, sources = inputs()
        sources[0]['data']['selection']['as_of'] = '2026-04-01'
        out = texts(studies(p, valuation.evaluate(p), sources))
        self.assertNotIn('model-reinvestment-reset', out)
        self.assertNotIn('20.00%', out['model-duration'])

    def test_stale_or_unsupported_inputs_are_withheld(self):
        p, sources = inputs()
        r = valuation.evaluate(p)
        for change in (dict(family='bank'), dict(currency='EUR'), dict(market_price=0),
                       dict(valuation_date='2026-03-30'), dict(model='other')):
            self.assertEqual(studies(p, dict(r, **change), sources), [])
        for bad in (None, [], [None], sources[:-1], sources + sources[:1]):
            self.assertEqual(studies(p, r, bad), [])
        for bad in (dict(published_at='2026-04-01'), dict(source_tier='unverified')):
            self.assertEqual(studies(p, r, [dict(sources[0], **bad), *sources[1:]]), [])
        sources[2]['data']['regularMarketPrice'] += 1
        self.assertEqual(studies(p, r, sources), [])
        sources[2]['data']['regularMarketPrice'] -= 1
        r['scenarios']['base']['cashflows'][-1]['fcff'] *= 2
        self.assertEqual(studies(p, r, sources), [])

    def test_archived_quote_dates_and_monitoring(self):
        for ticker in ('AAPL', 'KO'):
            plan_ = deliver_memos.load(ticker, 'assumptions')
            sources = deliver_memos.load(ticker, 'sources')
            result = valuation.evaluate(plan_)
            items = studies(plan_, result, sources)
            if ticker == 'AAPL':
                self.assertLess(result['effective_valuation_date'], plan_['input_dates']['market_price']['observed_at'])
                self.assertEqual(items, [])
            else:
                price = texts(items)['model-price-hurdle']
                self.assertIn('linked case gives', price)
                self.assertIn('[S1]', price)
                self.assertTrue(complete_edition.verify(*complete_edition.attach('Historical test', items)))

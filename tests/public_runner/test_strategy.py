"""Strategy must survive the writer handoff. An attractive terminal case needs a clock."""
import json
import math
import unittest

from investmentideas import decision_memo, pipeline, quality, report_writer, strategy, valuation
from tools import deliver_memos


class StrategySelectionTests(unittest.TestCase):
    def setUp(self):
        self.choice = dict(primary='bargaining', alternative='brand', sources=['S4'],
                           question='Who pays for cooler installations?',
                           reason='Distribution expanded while route profits fell.',
                           driver='Support could lower the operating margin.',
                           switch='Higher same-store prices with steady unit sales next June.')

    def test_primary_and_rival_are_hypotheses(self):
        line = 'STRATEGY ' + json.dumps(self.choice)
        item = strategy.selection('Channel evidence [S4].\n' + line, {'S4'})
        self.assertEqual(item, self.choice)
        brief = strategy.brief('Channel evidence [S4].\n' + line, item)
        self.assertIn('Channel evidence [S4].', brief)
        self.assertIn('Try to disprove', brief)
        self.assertEqual(brief.count('Who pays'), 1)
        self.assertNotIn('STRATEGY ', brief)

    def test_reject_unusable_choices_without_relaying_raw_records(self):
        tag = 'STRATEGY '
        line = tag + json.dumps(self.choice)
        bad = ['', tag + '{', tag + '[]', line+'\n '+line]
        for overrides in (dict(sources=['S5']), dict(sources=['S4', 'S21']), dict(sources=[{}]),
                          dict(sources=[]), dict(alternative='bargaining'), dict(primary='invalid'),
                          dict(driver='   '), dict(question=9), dict(reason='x'*351), dict(extra=True)):
            bad.append(tag + json.dumps(dict(self.choice, **overrides)))
        for record in bad:
            with self.subTest(record=record[:70]):
                self.assertIsNone(strategy.selection(record, {'S4'}))
                fallback = strategy.brief(record, None)
                self.assertIn('credible rival', fallback)
                self.assertNotIn('Who pays', fallback)
                self.assertNotIn('STRATEGY ', fallback)

    def test_both_reviewers_challenge_mechanism_without_counting_frameworks(self):
        self.assertEqual(quality.RULE_SEVERITY['M8'], 'major')
        self.assertEqual(report_writer.REPORT_RULE_SEVERITY['RM14'], 'major')
        for rubric in (quality.RUBRIC, report_writer.REPORT_RUBRIC):
            self.assertIn(strategy.REVIEW, rubric)

    def test_companion_keeps_argument_without_exhibit_placeholders(self):
        opening = 'Why the quote is hard to reach [S2].\n\n**Key takeaways:**\n\n- A stray bullet.'
        for tag, sentence in [('business', 'Follow the case.'), ('industry', 'Retailers take a cut.'),
                              ('advantage', 'Does density help?'), ('management', 'Where did cash go?'),
                              ('valuation', 'Other analysis.')]:
            opening += f'\n\n## 1. Heading {{#{tag}}}\n\n{sentence}\n\nLater paragraph.'
        opening += '\n\n## 2. Other {#business}\n\nExhibit {debate} reports the range.'
        opening += '\n\n## 3. Again {#business}\n\nFollow the case.'
        self.assertEqual(decision_memo.report_opening(opening),
                         'Why the quote is hard to reach.\n\nFollow the case.\n\nRetailers take a cut.'
                         '\n\nDoes density help?\n\nWhere did cash go?')

    def test_argument_precedes_index_math(self):
        plan, result, _ = deliver_memos.example('KO')
        lead = pipeline.computed_summary(plan, result, 'Who pays for the next cooler?')
        self.assertLess(lead.index('Who pays'), lead.index('stylized S&P'))


class DurationTests(unittest.TestCase):
    def test_exact_crossing_and_unreachable_quotes(self):
        def solve(price):
            return valuation._advantage_duration(40, 90, .08, .04, price)
        self.assertEqual(solve(40)['additional_years_at_price'], 0)
        self.assertAlmostEqual(solve(65)['additional_years_at_price'], math.log(.5)/math.log(1.04/1.08))
        self.assertAlmostEqual(solve(65)['half_premium_years'], solve(65)['additional_years_at_price'])
        for price, status in [(39, 'below_at_cost'), (91, 'above_perpetual'), (90, 'perpetual_only')]:
            self.assertEqual(solve(price)['status'], status)
            self.assertIsNone(solve(price)['additional_years_at_price'])
        for last, growth in [(40,.04),(39,.04),(90,0),(90,.09),(90,.08)]:
            self.assertIsNone(valuation._advantage_duration(40,last,.08,growth,65))

    def test_against_explicit_payments_including_stub_and_equity_bridge(self):
        _, result, _ = deliver_memos.example('KO')
        b = result['scenarios']['base']
        rows = [r for r in result['durable_returns_test']['rows'] if 'duration' in r]
        self.assertEqual(len(rows), 4)
        for row in rows:
            k, ret, g = row['terminal_rate'], row['terminal_return'], b['terminal_growth']
            for sample in row['duration']['values']:
                pv = 0
                factor = (1+b['initial_rate'])**b['stub_years']
                for year in b['cashflows']:
                    factor /= 1 + (k if row['discount_path']=='flat' else year['discount_rate'])
                    pv += factor * year['fcff'] * year['counted_fraction']
                profit = b['terminal_nopat']
                for _ in range(sample['additional_years']):
                    factor /= 1+k
                    pv += profit*(1-g/ret)*factor
                    profit *= 1+g
                pv += profit*factor/k
                equity = pv-b['net_debt']-b['other_equity_claims']+b['nonoperating_assets']
                self.assertAlmostEqual(sample['per_share'], equity/b['diluted_shares'], places=8)

    def test_short_plans_with_intermediate_rate_changes_skip_annuity(self):
        p = deliver_memos.load('KO', 'assumptions')
        for name in ('monitoring', 'counterfactuals', 'calibration_comparisons'):
            p.pop(name)
        for scenario in p['scenarios'].values():
            for key in ('growth_rates', 'ebit_margins', 'sales_to_capital_path', 'sales_to_capital'):
                if isinstance(scenario.get(key), list):
                    scenario[key] = scenario[key][:3]
        r = pipeline._evaluate(p)
        self.assertLess(r['durable_returns_test']['years'], valuation.GLIDE_END_YEAR)
        self.assertFalse(any('duration' in row for row in r['durable_returns_test']['rows']))

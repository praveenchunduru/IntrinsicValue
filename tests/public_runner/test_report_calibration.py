"""The free checks calibrated on the first real draft (Walmart, a paid run): each of the 14 classes of false alarm, as the real sentence
cut down to a fixture, and the same sentence with a wrong figure, which the check must still refuse. A figure passes only when it
matches a fact of the run, a figure derived from two of them as the sentence says, or a cited document within the printed precision."""
import unittest

from investmentideas import quality as Q
from investmentideas import report_trace as T


def status(pool, text, **kw):
    return [row['status'] for row in T.trace_text(pool, text, **kw)]


def pool(**kw):
    out = T.Pool('Walmart', 2026, peers=kw.get('peers', ("Costco Wholesale", "BJ's Wholesale Club Holdings", 'Target')),
                 segments=kw.get('segments', ('Walmart U.S.', 'Walmart International')), fye_month=1)
    return out


# ---------------------------------------------------------------- 1. case and method tokens
def method_pool():
    p = pool()
    conv = 'fact convention_steps.'
    for value, change, pct in ((53.2429, 15.0227, '15%'), (61.798, 23.5778, '25%')):
        toks = {pct, 'earns', 'new capital'}
        p.add(value, 'usd_ps', subject='Walmart', noun='value per share', line='value per share', scenario='base', tokens=toks,
              origin=conv + f'new_capital_earns_{pct[:-1]}_value_per_share')
        p.add(change, 'usd_ps', subject='Walmart', kind='change_abs', scenario='base', tokens=toks | {'standard'},
              noun=f'change in value per share changing one convention of the standard method (new capital earns {pct} after the forecast)',
              line=f'change in value per share changing one convention (new capital earns {pct} after the forecast)',
              origin=conv + f'new_capital_earns_{pct[:-1]}_change_in_value_per_share')
    p.add(38.2202, 'usd_ps', subject='Walmart', noun='value per share', line='value per share', scenario='base',
          tokens={'standard', 'standard method', 'nov 2026'}, origin='fact value_steps.standard_method_value_per_share')
    for value, toks, name in ((0.1225, {'15%', 'nov 2026'}, 'nov'), (0.0947, {'15%', 'median'}, 'median'),
                              (0.0703, {'15%', 'aug 2021', 'new capital'}, 'aug'), (0.1654, {'standard method', 'nov 2026'}, 'std')):
        p.add(value, 'pct', subject='Walmart', years={2027, 2036}, noun='operating margin the price requires',
              line='operating margin the price requires', tokens=toks, origin=f'fact required_margin_steps.{name}')
    for value, toks, label in ((0.1225, {'15%', 'nov 2026'}, '15% after the forecast November 2026 rates'),
                               (0.0947, {'15%', 'median'}, '15% after the forecast Median rates, last ten years'),
                               (0.0703, {'15%', 'aug 2021'}, '15% after the forecast August 2021 rates'),
                               (0.1654, {'new capital', 'nov 2026', 'return on new capital', 'standard method'},
                                'Return on new capital equals the cost of capital (standard method) November 2026 rates')):
        p.add(value, 'pct', subject='Walmart', noun=label, line=label, tokens=toks, origin='cell required_margin_steps')
    return p.finish()


class CaseTokenTests(unittest.TestCase):
    def test_a_month_of_rates_is_no_period(self):
        self.assertEqual(T.years_of('At November 2026 rates it is 12.3%.', 1), set())
        self.assertEqual(T.years_of('At the low rates of August 2021, the value is $81.59.', 1), set())
        self.assertEqual(T.years_of('In November 2026 revenue was $1B.', 1), {(2027, 'fy')})       # a month named as a period still is one

    def test_the_method_is_carried_from_the_sentence_before(self):
        p = method_pool()
        text = ('Exhibit {convention_steps} shows the largest single change, $23.58 a share, comes from letting new capital earn 25% after the '
                'forecast. Letting it earn 15% adds $15.02, to $53.24.')
        self.assertEqual(status(p, text), ['traced'] * 5)          # the two returns are the parameters of their cases
        # the same two sentences with the figure of the other return: still refused
        wrong = ('Letting new capital earn 25% after the forecast adds $23.58. Letting it earn 15% adds $23.58, to $61.80.')
        self.assertEqual(status(p, wrong)[3:], ['untraced', 'untraced'])

    PARAGRAPH = ('Exhibit {required_margin_steps} shows the price requiring a 7.0% margin by FY2036 on that path, with new capital earning 15% and '
                 'August 2021 rates. At the median rates of the last ten years the requirement is 9.5%. At November 2026 rates it is 12.3%. '
                 'On the standard method at November 2026 rates it is 16.5%.')
    WHERE = '11. What the share price requires (p)'

    def test_the_rates_and_the_return_of_the_paragraph_are_carried_until_a_sentence_names_its_own(self):
        p = method_pool()
        rows = status(p, self.PARAGRAPH, where=self.WHERE)
        self.assertEqual(rows.count('untraced'), 0, rows)
        wrong = status(p, self.PARAGRAPH.replace('it is 12.3%', 'it is 9.5%'), where=self.WHERE)
        self.assertIn('untraced', wrong)                         # 9.5% is the median-rates path, not November's
        wrong = status(p, self.PARAGRAPH.replace('the requirement is 9.5%', 'the requirement is 12.3%'), where=self.WHERE)
        self.assertIn('untraced', wrong)

    def test_the_standard_method_and_its_date_are_implied_when_no_other_is_named(self):
        p = method_pool()
        lead = 'Exhibit {required_margin_steps} shows the price requirement. '
        self.assertEqual(status(p, lead + 'On the standard method the requirement is 16.5%.', where=self.WHERE), ['traced'])
        self.assertEqual(status(p, lead + 'The requirement is 16.5%.', where=self.WHERE), ['traced'])
        self.assertEqual(status(p, lead + 'At August 2021 rates the requirement is 16.5%.', where=self.WHERE), ['untraced'])    # another rate set is named
        self.assertEqual(status(p, lead + 'At median rates the requirement is 16.5%.', where=self.WHERE), ['untraced'])

    def test_the_opening_case_is_the_case_of_a_later_requirement(self):
        p = method_pool()
        document = T.carried_tokens(['With new capital earning 15% after the forecast and the low rates of August 2021, the price needs 7.0%.'])
        where = '8. Operating margin (p)'
        self.assertEqual(status(p, 'A rise to the 7.0% the price needs would exceed any peer.', document=document, where=where), ['traced'])
        self.assertEqual(status(p, 'A rise to the 9.5% the price needs would exceed any peer.', document=document, where=where), ['untraced'])
        self.assertEqual(status(p, 'A rise to the 7.0% the price needs would exceed any peer.', where=where), ['untraced'])      # without the opening


# ---------------------------------------------------------------- 2. cited dossier text
DOC4 = ('EPS $2.75 to $2.85 $2.80 to $2.87 $2.84 to $2.89 Capital expenditures Approximately 3.5% of net sales. '
        'Adjusted EPS is expected to be $2.84 to $2.89 for FY27 as of the November 2026 release.')
DOC1 = 'Walmart U.S. is our largest segment and operates 4,611 stores in the U.S., including all 50 states.'
DOC1_COINCIDENCE = 'Prepaid expenses and other 4,611 4,124 4,869 Total current assets 101,442.'


class CitedDocumentTests(unittest.TestCase):
    def test_a_month_and_year_is_the_fiscal_year_on_both_sides(self):
        p = pool()
        p.add_text('D4', 'Adjusted earnings per share guidance moved from $2.75 to $2.85 in February 2026 to $2.84 to $2.89 in November 2026.')
        text = 'Adjusted earnings per share guidance rose from $2.75 to $2.85 in February 2026 to $2.84 to $2.89 in November 2026.'
        self.assertEqual(status(p, text, refs=['D4']), ['cited'] * 4)
        self.assertEqual(status(p, text.replace('$2.89', '$2.99'), refs=['D4']).count('untraced'), 1)

    def test_one_word_that_sits_beside_the_figure_in_both_texts_is_enough_for_a_short_row(self):
        p = pool()
        p.add_text('D1', DOC1)
        self.assertEqual(status(p, 'Walmart U.S. runs 4,611 stores under its two names, plus walmart.com.', refs=['D1']), ['cited'])
        self.assertEqual(status(p, 'Walmart U.S. runs 4,612 stores under its two names.', refs=['D1']), ['untraced'])
        coincidence = pool()
        coincidence.add_text('D1', DOC1_COINCIDENCE)
        self.assertEqual(status(coincidence, 'Walmart U.S. runs 4,611 stores under its two names.', refs=['D1']), ['untraced'])


# ---------------------------------------------------------------- 3. subject misreads
class SubjectTests(unittest.TestCase):
    def test_median_rates_are_not_the_peer_median(self):
        p = method_pool()
        p.add(16.96, 'usd_ps', subject='Walmart', kind='change_abs', scenario='base', tokens={'median', 'rates'},
              noun='value per share step the median rates of the last ten years', line='value per share step the median rates', origin='fact value_steps.median')
        p.add(0.049, 'pct', subject='peer median', years={2026}, noun='operating margin', origin='workbook Peers median')
        p.finish()
        self.assertEqual(status(p, 'The median rates of the last ten years add $16.96.'), ['traced'])
        self.assertEqual(status(p, "The peers' median operating margin was 4.9% in FY2026."), ['traced'])
        self.assertEqual(status(p, "The peers' median adds $16.96."), ['untraced'])               # a peer median has no such step

    def test_a_segment_named_in_a_counterfactual_leaves_the_company_the_subject(self):
        p = pool()
        p.add(34.48, 'usd_ps', subject='Walmart', noun='value per share', line='value per share', scenario='base', tokens={'held', 'flat'},
              origin='fact counterfactual.gross_margin_flat')
        p.finish()
        self.assertEqual(status(p, 'With the Walmart U.S. gross margin held flat, the value is $34.48 a share.'), ['traced'])
        self.assertEqual(status(p, 'With the Walmart U.S. gross margin held flat, the value is $35.48 a share.'), ['untraced'])
        self.assertEqual(status(p, "With Target's gross margin held flat, the value is $34.48 a share."), ['untraced'])       # a peer's case is not ours


# ---------------------------------------------------------------- 4. line kinds
class LineKindTests(unittest.TestCase):
    def test_a_repurchase_price_beside_the_word_value(self):
        p = pool()
        p.add(95.13, 'usd_ps', subject='Walmart', years={2026}, noun='average repurchase price', line='average repurchase price', origin='fact buybacks.price')
        p.add(38.22, 'usd_ps', subject='Walmart', noun='value per share', line='value per share', scenario='base', tokens={'standard'},
              origin='valuation base')
        p.finish()
        text = "The FY2026 average of $95.13 was well above the base case's value on the standard method, at $38.22."
        self.assertEqual(status(p, text), ['traced', 'traced'])
        self.assertEqual(status(p, text.replace('$95.13', '$95.14')), ['untraced', 'traced'])
        self.assertEqual(status(p, 'The base case is worth $95.13 a share.'), ['untraced'])          # the price paid is no value of a case

    def test_a_per_share_step_is_a_change_and_a_value_is_a_level(self):
        p = method_pool()
        self.assertEqual(status(p, 'Letting new capital earn 15% after the forecast adds $15.02.'), ['traced', 'traced'])
        self.assertEqual(status(p, 'Letting new capital earn 15% after the forecast adds $15.03.')[-1], 'untraced')
        self.assertEqual(status(p, 'Letting new capital earn 15% after the forecast gives $53.24.'), ['traced', 'traced'])
        self.assertEqual(status(p, 'Letting new capital earn 15% after the forecast gives $15.02.')[-1], 'untraced')           # the step is no value

    def test_within_is_an_upper_bound_on_the_gap_of_two_levels(self):
        p = pool()
        for year, value in ((2026, 0.2493), (2012, 0.2498)):
            p.add(value, 'pct', subject='Walmart', years={year}, noun='gross margin', line='gross margin', origin=f'fact margin_structure.gross_{year}')
        p.finish()
        self.assertEqual(status(p, 'Gross margin ended FY2026 within 0.1 points of its FY2012 level.'), ['traced'])
        self.assertEqual(status(p, 'Gross margin ended FY2026 within 0.01 points of its FY2012 level.'), ['untraced'])     # the gap is 0.05
        self.assertEqual(status(p, 'Gross margin ended FY2026 within 0.1 points of its FY2013 level.'), ['untraced'])      # no such year

    def test_makes_up_is_a_level_and_adds_to_a_balance_is_either(self):
        p = pool()
        p.add(0.9523, 'pct', subject='Walmart', noun="equity weight Walmart's capital at market value equity", line='equity weight', origin='fact cost_of_capital.equity_weight')
        p.add(15.6e9, 'usd', subject='Walmart', years={2026}, noun='operating lease liabilities', line='operating lease liabilities', origin='fact debt.lease')
        p.finish()
        self.assertEqual(status(p, 'Debt carries little weight, since equity makes up 95.2% of the capital at market value.'), ['traced'])
        self.assertEqual(status(p, 'Debt carries little weight, since equity makes up 95.3% of the capital at market value.'), ['untraced'])
        self.assertEqual(status(p, 'Operating lease liabilities add $15.6B in FY2026.'), ['traced'])
        self.assertEqual(status(p, 'Operating lease liabilities add $15.7B in FY2026.'), ['untraced'])

    def test_a_cost_per_100_is_the_operating_expense_line(self):
        p = pool()
        p.add(20.74, 'usd', subject='Walmart', years={2026}, noun='selling, general and administrative per $100 of revenue',
              line='selling, general and administrative per $100 of revenue', origin='fact cost_per_100.sga')
        p.finish()
        self.assertEqual(status(p, 'Operating expenses were about $21 per $100 of revenue in FY2026.'), ['traced'])
        self.assertEqual(status(p, 'Operating expenses were about $22 per $100 of revenue in FY2026.'), ['untraced'])


# ---------------------------------------------------------------- 5. table unit headers
TABLE = ('Walmart U.S. net sales by merchandise category (Amounts in millions) 2026 2025 2024 Grocery $ 285,482 $ 276,003 $ 264,210 '
         'Health and wellness 69,547 62,092 54,898 Retail unit counts at period end 10,955 10,771 10,616')
NOTE = 'Performance for Incentive Plan Purposes 31,320 25,387 694,284 478,353\n\n* $ in millions\n\nFiscal 2026 ROI adjustments.'


class TableUnitTests(unittest.TestCase):
    def test_a_cell_of_a_table_in_millions_is_scaled(self):
        p = pool()
        p.add_text('D1', TABLE)
        self.assertEqual(status(p, 'Inside Walmart U.S., grocery sales were $285.5B in FY2026.', refs=['D1']), ['cited'])
        self.assertEqual(status(p, 'Inside Walmart U.S., grocery sales were $285.6B in FY2026.', refs=['D1']), ['untraced'])
        self.assertEqual(status(p, 'Inside Walmart U.S., grocery sales were $28.5B in FY2026.', refs=['D1']), ['untraced'])      # a wrong scale

    def test_a_count_in_the_same_table_is_not_an_amount(self):
        p = pool()
        p.add_text('D1', TABLE)
        self.assertEqual(status(p, 'Retail units rose to 10,955 at the end of FY2026.', refs=['D1']), ['cited'])
        self.assertEqual(status(p, 'Retail units were worth $11.0B at the end of FY2026.', refs=['D1']), ['untraced'])

    def test_a_unit_note_under_the_table_scales_it(self):
        p = pool()
        p.add_text('D6', NOTE)
        self.assertEqual(status(p, 'For FY2026, operating income for incentive purposes was $31.3B.', refs=['D6']), ['cited'])
        self.assertEqual(status(p, 'For FY2026, operating income for incentive purposes was $31.4B.', refs=['D6']), ['untraced'])

    def test_a_cell_in_the_table_that_no_word_of_the_sentence_sits_beside_does_not_cite_it(self):
        p = pool()
        p.add_text('D4', 'Condensed Statements of Income (Amounts in millions) Operating, selling, general and administrative expenses 2,850 2,610 Total revenues 188,835')
        self.assertEqual(status(p, 'The $2.9B tariff refund exceeds the rise in operating profit.', refs=['D4']), ['untraced'])


# ---------------------------------------------------------------- 6. multi-year and latest-year periods
class PeriodTests(unittest.TestCase):
    def test_a_window_ending_in_a_year(self):
        p = pool()
        for years, value, window in ((2026, 0.1866, 3), (2025, 0.1087, 3), (2026, 0.1228, 5)):
            p.add(value, 'pct', subject='Walmart', years={years}, noun='return on capital added, ' + str(window), line='return on capital added',
                  origin=f'fact peer_return_on_capital_added.w{window}_{years}', window=window)
        p.finish()
        lead = 'Exhibit {peer_return_on_capital_added} shows a return on capital added of 12% over the five fiscal years to FY2026. '
        text = lead + 'Over the three years to FY2026 the figure was 18.7%, and over the three years to FY2025 it was 10.9%.'
        self.assertEqual(status(p, text), ['traced'] * 3)
        self.assertIn('untraced', status(p, lead + 'Over the five years to FY2026 the figure was 18.7%.'))     # that is the three-year window
        self.assertIn('untraced', status(p, lead + 'Over the three years to FY2025 the figure was 18.7%.'))    # and it ends in FY2026

    def test_a_change_over_the_fiscal_years_to_the_latest(self):
        p = pool()
        e = p.add(-0.00818, 'pct', subject='Walmart', years={2016, 2026}, noun='operating margin', line='operating margin', span=True, kind='pts',
                  origin='fact peer_margins.change', window=10)
        p.finish()
        self.assertEqual(status(p, "Walmart's operating margin fell 0.8 points over the ten fiscal years to FY2026."), ['traced'])
        self.assertEqual(status(p, "Walmart's operating margin fell 0.8 points over the five fiscal years to FY2026."), ['untraced'])
        self.assertEqual(status(p, "Walmart's operating margin rose 0.8 points over the ten fiscal years to FY2026."), ['untraced'])

    def test_a_figure_binds_to_the_year_of_its_own_clause(self):
        p = pool()
        p.add(89.19, 'bp', subject='Walmart', years={2016}, noun='one-year change in the expense ratio operating expenses as a share of revenue',
              line='one-year change in the expense ratio operating expenses as a share of revenue', origin='fact expense_ratio_change.highest')
        p.finish()
        text = "From FY2013 to FY2026, Walmart's operating expenses as a share of revenue rose the most in FY2016, by 89 bp"
        self.assertEqual(status(p, text), ['traced'])
        self.assertEqual(status(p, text.replace('FY2016', 'FY2019')), ['untraced'])


# ---------------------------------------------------------------- 7. non-figures
class NonFigureTests(unittest.TestCase):
    def displays(self, text):
        return [f.display for f in T.figures(text)]

    def test_nine_months_is_not_nine_million(self):
        self.assertEqual(self.displays('9M to Oct 2025'), [])
        self.assertEqual(self.displays('revenue of $9M in Oct 2025'), ['$9M'])

    def test_doubles_as_is_not_a_multiple(self):
        self.assertEqual(self.displays('a store network that doubles as a delivery network'), [])
        self.assertEqual(self.displays('revenue doubled in the period'), ['doubled'])

    def test_a_period_of_months_is_a_period(self):
        self.assertEqual(self.displays('Year on year in the 6 months to July 31, 2026'), [])
        self.assertEqual(self.displays('a lease of 6 months'), ['6 months'])

    def test_the_company_and_its_peers_are_seven_companies(self):
        p = pool(peers=('Costco Wholesale', "BJ's Wholesale Club Holdings", 'Target', 'Kroger', 'Dollar General', 'Amazon'))
        self.assertEqual(status(p, 'Costco has the highest return of the seven companies.'), ['traced'])
        self.assertEqual(status(p, 'Costco has the highest return of the eight companies.'), ['untraced'])
        self.assertEqual(status(p, 'Costco has the highest return of the seven peers.'), ['untraced'])      # six peers, seven with Walmart


# ---------------------------------------------------------------- 8. superlatives
FACTS = [{'kind': 'extreme', 'id': 'highest_change_companies', 'noun': 'operating margin', 'which': 'highest', 'entity': 'Amazon', 'value': 0.0907,
          'runner_up': "BJ's Wholesale Club", 'runner_up_value': 0.0206, 'unit': 'pct', 'among': 'companies'},
         {'kind': 'extreme', 'id': 'highest_roic_years', 'noun': 'return on invested capital', 'which': 'highest', 'entity': 'FY2012', 'value': 0.1451,
          'unit': 'pct', 'among': 'years'},
         {'kind': 'extreme', 'id': 'lowest_rate_months', 'noun': 'Treasury rate plus equity risk premium', 'which': 'lowest', 'entity': 'August 2021',
          'value': 0.055, 'unit': 'pct', 'among': 'months', 'metric': 'rate'},
         {'kind': 'extreme', 'id': 'highest_conv', 'noun': 'change in value per share', 'which': 'highest', 'entity': 'New capital earns 25%',
          'value': 23.58, 'unit': 'usd_per_share', 'among': 'conventions'}]


def superlative_pool():
    p = pool(peers=('Costco Wholesale', "BJ's Wholesale Club Holdings", 'Amazon'))
    p.add(0.0907, 'pct', subject='Amazon', noun='operating margin', origin='fact peer.amazon')
    p.add(0.0206, 'pct', subject="BJ's Wholesale Club Holdings", noun='operating margin', origin='fact peer.bjs')
    return p.finish()


def superlatives(*sentences, refs=()):
    p = superlative_pool()
    return Q.superlative_problems([('x', 'p', ' '.join(sentences), list(refs))], {'first': 2012, 'last': 2026}, FACTS, p)


class SuperlativeTests(unittest.TestCase):
    def test_a_sentence_without_a_line_word_takes_the_line_of_the_sentence_before_when_it_states_a_figure(self):
        before = "Walmart's ROIC was 14.4% in FY2026."
        self.assertEqual(superlatives(before, 'That nearly matches the FY2012 level, which was the highest of the record.'), [])
        self.assertTrue(superlatives(before, 'That nearly matches the FY2019 level, which was the highest of the record.'))     # the peak was FY2012
        self.assertTrue(superlatives(before, 'The shares are best left alone.'))                  # no figure, no year: nothing to check

    def test_a_month_and_year_holder_is_the_fiscal_year_it_falls_in(self):
        ok = 'Exhibit {rates} shows the Treasury rate plus the equity risk premium at its lowest, 5.5%, in August 2021.'
        self.assertEqual(superlatives(ok), [])
        self.assertTrue(superlatives(ok.replace('August 2021', 'August 2020')))
        self.assertTrue(superlatives(ok.replace('5.5%', '6.5%')))

    def test_above_anything_in_the_record_is_above_the_records_highest(self):
        self.assertEqual(superlatives('A 25% return would earn well above anything in the record, return on invested capital included.'), [])
        self.assertTrue(superlatives('A 12% return would earn well above anything in the record, return on invested capital included.'))

    def test_the_runner_up_is_the_extreme_of_a_group_the_sentence_sets_apart(self):
        lead = 'Costco and BJ\'s Wholesale Club raised their margins over a decade.'
        self.assertEqual(superlatives(lead, "Among the store-based peers, the largest rise was BJ's at 2.1 points."), [])
        self.assertTrue(superlatives(lead, "The largest rise was BJ's at 2.1 points."))                 # Amazon's was larger, and none is set apart
        self.assertTrue(superlatives(lead, "Among the store-based peers, the largest rise was Costco at 2.1 points."))

    def test_the_one_company_whose_margin_rose_by_several_points_is_the_leader_standing_well_clear(self):
        self.assertEqual(superlatives('Amazon is the one company in the group whose margin rose by several points.'), [])
        self.assertTrue(superlatives("BJ's is the one company in the group whose margin rose by several points."))

    def test_a_per_share_figure_names_its_line(self):
        self.assertEqual(superlatives('Exhibit {conv} shows the largest single change, $23.58 a share, comes from letting new capital earn 25%.'), [])
        self.assertTrue(superlatives('Exhibit {conv} shows the largest single change, $13.58 a share, comes from letting new capital earn 25%.'))

    def test_a_cited_table_that_lists_the_figures_in_order_supports_a_largest(self):
        p = superlative_pool()
        p.add_text('D1', 'Walmart International net sales by market (Amounts in millions) 2026 2025 Mexico and Central America $ 52,492 $ 51,970 '
                         'China 24,623 19,975 Canada 23,724 23,035 Other 29,584 26,905')
        sentence = 'Its largest markets in FY2026 were Mexico and Central America at $52.5B, China at $24.6B and Canada at $23.7B.'
        ok = Q.superlative_problems([('x', 'p', sentence, ['D1'])], {'first': 2012, 'last': 2026}, FACTS, p)
        self.assertEqual(ok, [])
        swapped = sentence.replace('China at $24.6B and Canada at $23.7B', 'Canada at $23.7B and China at $24.6B')
        self.assertTrue(Q.superlative_problems([('x', 'p', swapped, ['D1'])], {'first': 2012, 'last': 2026}, FACTS, p))
        self.assertTrue(Q.superlative_problems([('x', 'p', sentence, [])], {'first': 2012, 'last': 2026}, FACTS, p))     # nothing cited


# ---------------------------------------------------------------- 9. regex and idiom false hits
class IdiomTests(unittest.TestCase):
    def banned(self, text):
        return [why for pattern, why in Q.REPORT_BANNED if __import__('re').search(pattern, text, __import__('re').I)]

    def test_a_credit_rating_is_no_stock_rating(self):
        self.assertEqual(self.banned("Its long-term debt is rated AA by Standard & Poor's."), [])
        self.assertEqual(self.banned('The notes are rated Baa2 by Moody\'s.'), [])
        self.assertTrue(self.banned('Analysts rated the stock a buy.'))
        self.assertTrue(self.banned('The shares are rated a buy.'))
        self.assertTrue(self.banned('The company has a rating of outperform.'))

    def test_a_percent_after_case_is_no_case_number(self):
        nav = Q.REPORT_NAVIGATION
        self.assertIsNone(nav.search('The pessimistic case assumes 2.7% a year and the optimistic case 4.8% a year.'))
        self.assertTrue(nav.search('See case 4.8 for the base.'))
        self.assertTrue(nav.search('Section 4 sets this out.'))

    def test_a_fraction_in_words_is_one_item_not_two(self):
        text = 'Less than one third of what it sells in the U.S. is imported, and the outlook was raised three times.'
        self.assertEqual(Q.number_words_in(text, [text]), ['one third of', 'three times'])
        self.assertEqual(Q.number_words_in('No figures in words here.', ['No figures in words here.']), [])

    def test_above_all_is_an_idiom(self):
        self.assertIsNone(Q._UP.search('The forecast, and above all its margin, separates the model from the price.'))
        self.assertTrue(Q._UP.search('The value is above the share price.'))


# ---------------------------------------------------------------- 10. the cited exhibit's own fact
class ExhibitPreferenceTests(unittest.TestCase):
    def test_the_cited_exhibit_is_preferred_to_another_pool_entry_of_the_same_value(self):
        p = pool()
        p.add(38.2202, 'usd_ps', subject='Walmart', noun='value per share', line='value per share', scenario='base', origin='workbook Cases Value per share')
        p.add(38.2202, 'usd_ps', subject='Walmart', noun='value per share', line='value per share', scenario='base',
              tokens={'nov 2026', 'standard method'}, origin='fact equity_bridge.base_value_per_share')
        p.finish()
        rows = T.trace_text(p, "Exhibit {equity_bridge} shows the base case's value at $38.22 a share after the step from enterprise value to equity value.")
        self.assertEqual((rows[0]['status'], rows[0].get('from_exhibit')), ('traced', True))
        rows = T.trace_text(p, "Exhibit {equity_bridge} shows the base case's value at $39.22 a share.")
        self.assertEqual(rows[0]['status'], 'untraced')

    def test_a_requirement_of_the_cited_path_needs_no_repeat_of_its_return_and_rates(self):
        p = pool()
        for value, toks in ((0.0703, {'15%', 'aug 2021', 'new capital'}), (0.0947, {'15%', 'median', 'new capital'})):
            p.add(value, 'pct', subject='Walmart', years={2036}, noun="operating margin on the price's path", line="operating margin on the price's path",
                  tokens=toks, origin='fact signposts.path_' + str(value))
        p.finish()
        text = ('Exhibit {signposts} shows the smallest gap between any two paths. The paths the price requires end at 7.0% and 9.5%, '
                'each worth the share price.')
        self.assertEqual(status(p, text, where='14. Signposts (p)'), ['traced', 'traced'])
        self.assertEqual(status(p, text.replace('9.5%', '9.6%'), where='14. Signposts (p)'), ['traced', 'untraced'])
        # a rate set or a return that the sentence names and the path was not run at still refuses it
        self.assertEqual(status(p, text.replace('end at', 'end at August 2021 rates of'), where='14. Signposts (p)')[1], 'untraced')

    def test_a_step_of_the_cited_exhibit_still_needs_the_words_that_name_it(self):
        p = pool()
        for value, label, toks in ((7.62, 'value per share step the optimistic revenue and investment', {'optimistic', 'revenue', 'investment'}),
                                   (11.96, 'value per share step the optimistic margins', {'optimistic', 'margins'})):
            p.add(value, 'usd_ps', subject='Walmart', kind='change_abs', noun=label, line=label, tokens=toks, origin='fact value_steps.' + label[-8:].replace(' ', '_'))
        p.finish()
        lead = 'Exhibit {value_steps} shows the steps. '
        self.assertEqual(status(p, lead + 'The optimistic margins add $11.96.'), ['traced'])
        self.assertEqual(status(p, lead + 'The optimistic revenue and investment add $11.96.'), ['untraced'])      # that is the margins' step


# ---------------------------------------------------------------- 11. derived ratios
D4_TABLE = ('Condensed Consolidated Statements of Income (Amounts in millions, except per share data) Three Months Ended Nine Months Ended 2026 2025 '
            'Percent Change 2026 2025 Percent Change Total revenues 188,835 179,496 5.2 % 554,523 522,507 6.1 % '
            'Operating income 7,770 6,696 16.0 % 24,646 21,117 16.7 %')


class DerivedRatioTests(unittest.TestCase):
    def test_a_margin_the_cited_table_gives_as_two_rows(self):
        p = pool()
        p.add_text('D4', D4_TABLE)
        text = 'On the reported basis, the margin ran from 4.0% in the nine months to October 2025 to 4.4% in the nine months to October 2026.'
        self.assertEqual(status(p, text, refs=['D4']), ['cited', 'cited'])
        self.assertEqual(status(p, text.replace('4.0%', '4.2%'), refs=['D4']), ['untraced', 'cited'])

    def test_double_is_the_ratio_of_two_levels(self):
        p = pool(peers=('Costco Wholesale',))
        p.add(0.294, 'pct', subject='Costco Wholesale', years={2026}, noun='return on invested capital', line='return on invested capital', origin='fact m.costco')
        p.add(0.144, 'pct', subject='Walmart', years={2026}, noun='return on invested capital', line='return on invested capital', origin='fact m.walmart')
        p.finish()
        self.assertEqual(status(p, "Costco earns double Walmart's ROIC with a lower operating margin."), ['traced'])
        self.assertEqual(status(p, "Costco earns triple Walmart's ROIC with a lower operating margin."), ['untraced'])
        self.assertEqual(status(p, "Walmart earns double Costco's ROIC with a lower operating margin."), ['untraced'])


# ---------------------------------------------------------------- 12. the price beside "price"
class PriceTests(unittest.TestCase):
    def test_a_per_share_figure_before_price_is_the_market_price(self):
        p = method_pool()
        p.add(128.96, 'usd_ps', subject='Walmart', noun='share price', origin='valuation market price')
        p.finish()
        text = "The $128.96 price needs a 7.0% margin, on the base case's margins raised by an amount that grows evenly to FY2036."
        self.assertEqual(status(p, text)[0], 'traced')                  # the 7.0% names no case here: the opening states it (see CaseTokenTests)
        self.assertEqual(status(p, text.replace('$128.96', '$127.96'))[0], 'untraced')
        self.assertEqual(status(p, 'The $38.22 price needs a 7.0% margin in FY2036.')[0], 'untraced')      # the value is no price


# ---------------------------------------------------------------- 13. "alone"
class AloneTests(unittest.TestCase):
    def pool(self, single_top):
        p = pool()
        p.add(128.96, 'usd_ps', subject='Walmart', noun='share price', origin='valuation market price')
        p.add(single_top, 'usd_ps', subject='Walmart', noun='value per share', origin='case Return on new capital at the end of the search')
        p.add(147.38, 'usd_ps', subject='Walmart', noun='value per share', origin='case Report case: 15% return on new capital, August 2021 rates, margin +2.69')
        return p.finish()

    def issues(self, pool_, sentence):
        return Q._statement_issues('', [('x', 'p', sentence, [])], pool_, None)

    def claims(self, pool_, sentence):
        out = self.issues(pool_, sentence)
        return [i for i in out if i.get('id') == 'case-claim']

    def test_a_claim_about_one_input_alone_reads_only_single_input_cases(self):
        sentence = 'No setting of the return on new capital, the capital efficiency or terminal growth alone reaches the price.'
        self.assertEqual(self.claims(self.pool(73.56), sentence), [])
        self.assertEqual(len(self.claims(self.pool(131.0), sentence)), 1)                         # a single input that does reach it
        self.assertEqual(len(self.claims(self.pool(73.56), sentence.replace(' alone', ''))), 1)    # without "alone" every case counts


# ---------------------------------------------------------------- 14. a wrong citation key
class CitationHintTests(unittest.TestCase):
    def test_a_figure_the_cited_document_does_not_print_stays_flagged_and_names_the_document_that_does(self):
        p = pool()
        p.add_text('D4', 'Adjusted operating income rose 8.0% to 8.6% in constant currency.')
        p.add_text('D2', 'During the quarter ended July 31, 2026, the Company received approximately $2.9 billion in tariff refunds, which lifted operating profit.')
        row = T.trace_text(p, 'The $2.9B tariff refund exceeds the rise in first-half operating profit.', refs=['D4'])[0]
        self.assertEqual(row['status'], 'untraced')
        self.assertIn('cite D2', row['reason'])
        right = T.trace_text(p, 'The $2.9B tariff refund exceeds the rise in first-half operating profit.', refs=['D2'])[0]
        self.assertEqual(right['status'], 'cited')


# ---------------------------------------------------------------- the rest of the rules, each with its wrong figure
class Record:
    def __init__(self, key, facts):
        self.key, self.name, self.facts, self.cells, self.data, self.args = key, key, facts, [], {}, {}


def record_pool(key, facts):
    p = pool()
    T.add_record(p, Record(key, facts), 2026)
    return p.finish()


class FactPeriodTests(unittest.TestCase):
    def test_a_change_to_the_latest_year_over_n_years_holds_both_ends_and_its_length(self):
        p = record_pool('peer_margins_ten_years', [{
            'kind': 'change', 'id': 'walmart_operating_margin_change_latest_fiscal_year', 'metric': 'operating margin', 'entity': 'Walmart',
            'from': '10 years earlier', 'to': 'latest fiscal year', 'start': 0.0500, 'end': 0.0418, 'value': -0.0082, 'unit': 'pct',
            'noun': 'operating margin', 'subject': 'Walmart', 'when': 'over the 10 fiscal years to its latest fiscal year', 'conditions': []}])
        entry = next(e for e in p.entries if e.kind == 'pts')
        self.assertEqual((sorted(entry.years), entry.window), ([2016, 2026], 10))
        self.assertEqual(status(p, "Walmart's operating margin fell 0.8 points over the ten fiscal years to FY2026."), ['traced'])

    def test_a_figure_names_its_year_in_the_words_of_its_fact(self):
        p = record_pool('ev_ebitda', [{
            'kind': 'level', 'id': 'walmart_ev_ebitda_at_the_share_price', 'metric': 'ev / ebitda', 'entity': 'Walmart', 'period': 'At the share price',
            'value': 24.54, 'unit': 'x', 'noun': 'enterprise value at the share price', 'subject': 'Walmart', 'of': 'its FY2026 EBITDA',
            'when': 'at the November 30, 2026 close', 'conditions': []}])
        self.assertEqual(status(p, 'Exhibit {ev_ebitda} shows enterprise value at the share price equal to 25x FY2026 EBITDA.'), ['traced'])
        self.assertEqual(status(p, 'Exhibit {ev_ebitda} shows enterprise value at the share price equal to 25x FY2024 EBITDA.'), ['untraced'])
        self.assertEqual(status(p, 'Exhibit {ev_ebitda} shows enterprise value at the share price equal to 26x FY2026 EBITDA.'), ['untraced'])

    def test_a_span_in_the_fact_noun_gives_its_years(self):
        p = record_pool('fcff_forecast', [{
            'kind': 'level', 'id': 'walmart_present_value_of_the_forecast_cash_flows', 'metric': 'present value of the forecast cash flows',
            'entity': 'Walmart', 'period': None, 'value': 124.97e9, 'unit': 'usd', 'basis': 'base case', 'scenario': 'base',
            'noun': 'present value of the cash flows from FY2027 to FY2036', 'subject': 'Walmart', 'when': '', 'conditions': ['in the base case']}])
        self.assertEqual(status(p, 'Exhibit {fcff_forecast} shows the cash flows from FY2027 to FY2036 worth $125.0B today in the base case.'), ['traced'])
        self.assertEqual(status(p, 'Exhibit {fcff_forecast} shows the cash flows from FY2027 to FY2036 worth $126.0B today in the base case.'), ['untraced'])

    def test_a_reported_half_year_is_an_actual_that_a_base_case_sentence_may_set_a_figure_against(self):
        p = record_pool('year_to_date', [{
            'kind': 'level', 'id': 'walmart_operating_margin_6_months_to_july_31_2026', 'metric': 'operating margin', 'entity': 'Walmart',
            'period': '6 months to July 31, 2026', 'value': 0.0461, 'unit': 'pct', 'noun': 'operating margin', 'subject': 'Walmart',
            'when': 'in the 6 months to July 31, 2026', 'conditions': []}])
        text = "The base case's first forecast year has an operating margin of 4.4%, below the first-half reading of 4.6%."
        self.assertEqual(status(p, text)[1], 'traced')
        self.assertEqual(status(p, text.replace('4.6%', '4.7%'))[1], 'untraced')


class MoreMethodTests(unittest.TestCase):
    def test_no_single_choice_moves_the_value_above_the_highest_of_them(self):
        p = method_pool()
        p.add(44.08, 'usd_ps', subject='Walmart', noun='value per share', line='value per share', scenario='base', tokens={'continues', 'reinvestment'},
              origin='fact convention_steps.reinvestment_value_per_share')
        p.finish()
        text = "No single choice of method moves the base case's value above $62 a share."
        self.assertEqual(status(p, text), ['traced'])
        self.assertEqual(status(p, text.replace('$62', '$44')), ['untraced'])          # the highest of them is $61.80, not $44.08
        self.assertEqual(status(p, "The base case's value is above $62 a share."), ['untraced'])      # no bound claim: a value

    def test_an_elided_verb_and_a_shortfall_are_steps_of_the_exhibit(self):
        p = pool()
        for value, label, toks in ((7.62, 'value per share step the optimistic revenue and investment', {'optimistic', 'revenue', 'investment'}),
                                   (11.96, 'value per share step the optimistic margins', {'optimistic', 'margins'}),
                                   (13.17, 'price not reached on this path shortfall of the value after every step from the share price', {'15%', 'aug 2021'})):
            p.add(value, 'usd_ps', subject='Walmart', kind='change_abs', noun=label, line=label, tokens=toks, origin='fact value_steps.' + label[:30].replace(' ', '_'))
        p.finish()
        text = ('Exhibit {value_steps} shows the value still $13.17 short of the price after every step taken. '
                'The optimistic revenue and investment add $7.62, and the optimistic margins $11.96.')
        self.assertEqual(status(p, text), ['traced'] * 3)
        self.assertEqual(status(p, text.replace('$11.96', '$11.97'))[-1], 'untraced')
        self.assertEqual(status(p, text.replace('$13.17', '$13.18'))[0], 'untraced')

    def test_the_parts_of_an_amount_that_was_added_are_changes_and_the_third_keeps_its_own_subject(self):
        p = pool()
        for value, label in ((14.2e9, 'gross margin effect'), (5.09e9, 'Walmart U.S. gross margin effect'), (3.04e9, 'mix effect the mix of segments growing at different rates'),
                             (2.2e9, 'operating expense effect')):
            p.add(-value if 'expense' in label else value, 'usd', subject=None, years={2036}, scenario='base', kind='change_abs', noun=label, line=label,
                  origin='fact base_case_added_profit.' + label[:20].replace(' ', '_'))
        p.finish()
        text = 'Exhibit {base_case_added_profit} shows it. Gross margin gains add $14.2B, of which Walmart U.S. supplies $5.1B and the faster growth of higher-margin lines $3.0B.'
        self.assertEqual(status(p, text), ['traced'] * 3)
        self.assertEqual(status(p, text.replace('$3.0B', '$3.5B'))[-1], 'untraced')
        self.assertEqual(status(p, 'Exhibit {base_case_added_profit} shows it. A rising expense ratio takes back $2.2B.'), ['traced'])
        self.assertEqual(status(p, 'Exhibit {base_case_added_profit} shows it. A rising expense ratio takes back $2.3B.'), ['untraced'])

    def test_a_duration_that_sets_a_case_apart_is_the_parameter_of_its_case(self):
        p = pool()
        for years, value in ((20, 40.36), (5, 34.27)):
            p.add(value, 'usd_ps', subject='Walmart', noun='value per share', line='value per share', scenario='base', tokens={'competitive', 'advantage', f'{years} years'},
                  origin=f'case Competitive advantage period of {years} years')
        p.finish()
        text = 'A competitive advantage period of 20 years gives $40.36, against $34.27 for 5 years.'
        self.assertEqual(status(p, text), ['traced'] * 4)
        self.assertIn('untraced', status(p, text.replace('20 years', '15 years')))

    def test_a_list_of_names_before_the_clause_with_the_figures_names_them_all(self):
        p = pool(peers=('Costco Wholesale', "BJ's Wholesale Club Holdings", 'Target', 'Dollar General'))
        p.add(21.95, 'x', subject="BJ's Wholesale Club Holdings", years={2026}, noun='market value / net income', line='market value / net income', origin='fact peer_multiples.bjs')
        p.add(20.4, 'x', subject='Target', years={2026}, noun='market value / net income', line='market value / net income', origin='fact peer_multiples.tgt')
        p.finish()
        self.assertEqual(status(p, "Target, BJ's Wholesale Club and Dollar General trade near 20x to 22x on net income."), ['traced', 'traced'])
        self.assertEqual(status(p, "Target, BJ's Wholesale Club and Dollar General trade near 20x to 24x on net income."), ['traced', 'untraced'])

    def test_a_component_the_sentence_names_and_a_pronoun_of_another_clause(self):
        p = pool()
        p.add(0.10, 'pct', subject='Walmart', years={2026, 2036}, scenario='base', span=True, kind='rate', noun='membership and other income revenue growth a year',
              line='membership and other income revenue growth a year', origin='fact growth_contribution.membership_growth')
        p.add(0.031, 'pct', subject='Membership and other income', years={2036}, scenario='base', noun='membership and other income share of revenue growth',
              line='membership and other income share of revenue growth', origin='fact growth_contribution.membership_share')
        p.finish()
        text = 'International supplies 27.1%, growing at 5.6% a year. Membership and other income grows fastest, at 10.0% a year, but supplies only 3.1% of revenue growth because it starts small.'
        where = '9. The forecast and its three scenarios (p)'
        self.assertEqual(status(p, 'Exhibit {growth_contribution} shows it to FY2036. ' + text, where=where)[-1], 'traced')       # not International's, not 'it' = International
        self.assertEqual(status(p, 'Exhibit {growth_contribution} shows it to FY2036. ' + text.replace('3.1%', '3.2%'), where=where)[-1], 'untraced')

    def test_a_sentence_that_points_back_is_read_with_the_last_sentence_of_the_paragraph_before(self):
        p = pool()
        p.add(0.026, 'pct', subject='Walmart', years={2024, 2026}, span=True, noun='share of the gross margin gain kept',
              line='share of the gross margin gain kept', origin='fact margin_bridge.kept')
        p.finish()
        text = 'That share kept is far above the 2.6% of FY2024 to FY2026, and the gap needs an argument.'
        lead = 'The base case thus keeps 84.7% of its gross margin gain.'
        self.assertEqual(status(p, text, lead=lead), ['traced'])
        self.assertEqual(status(p, text), ['untraced'])                                   # no line named without it
        self.assertEqual(status(p, text.replace('2.6%', '2.7%'), lead=lead), ['untraced'])

    def test_capital_spending_is_the_capital_expenditure_line_and_a_rise_takes_the_line_before(self):
        p = pool(peers=('Costco Wholesale',))
        p.add(0.037, 'pct', subject='Walmart', years={2026}, noun='capital expenditure as a share of revenue', line='capital expenditure as a share of revenue',
              origin='fact peer_capex.walmart')
        p.add(0.0418, 'pct', subject='Walmart', years={2026}, noun='operating margin', line='operating margin', origin='fact peer_margins.walmart')
        p.finish()
        self.assertEqual(status(p, "Walmart's capital spending, at 3.7% of revenue, is high."), ['traced'])
        self.assertEqual(status(p, "Walmart's capital spending, at 3.8% of revenue, is high."), ['untraced'])
        before = "Exhibit {peer_margins} shows Walmart's operating margin falling 0.8 points. "
        self.assertEqual(status(p, before + "A rise from 4.2% to the 7.0% the price needs would exceed any peer's decade.")[1], 'traced')
        self.assertEqual(status(p, before + "A rise from 4.3% to the 7.0% the price needs would exceed any peer's decade.")[1], 'untraced')

    def test_the_sum_names_the_rate_of_the_sentence_before(self):
        p = pool()
        p.add(0.094, 'pct', subject='Walmart', noun='Treasury rate plus equity risk premium', line='Treasury rate plus equity risk premium',
              origin='fact rates_history.sum', rate='rfe')
        p.finish()
        before = 'Exhibit {rates_history} shows the Treasury rate plus the equity risk premium at its lowest in August 2021. '
        self.assertEqual(status(p, before + 'The sum was 9.4% in November 2026.'), ['traced'])
        self.assertEqual(status(p, before + 'The sum was 9.5% in November 2026.'), ['untraced'])


class ExhibitSheetNames(unittest.TestCase):
    """Rule 11: an exhibit names the model sheet it draws on. Its source, note or subtitle may say so (the peer capex
    subtitle on the first real run); a title or the writer's prose may not."""

    def test_a_subtitle_may_name_the_model_sheet(self):
        text = "Capital expenditure as a share of revenue; the model's Peers sheet also gives fourteen years earlier"
        self.assertEqual(Q.code_style_problems('Exhibit peer_capex subtitle', text), [])

    def test_a_title_or_a_sentence_may_not(self):
        self.assertEqual([c for c, _ in Q.code_style_problems('Exhibit peer_capex title', 'See the Peers sheet')], ['prose-navigation'])
        self.assertEqual([c for c, _ in Q.style_problems("The model's Peers sheet gives the rest.")], ['prose-navigation'])


if __name__ == '__main__':
    unittest.main()

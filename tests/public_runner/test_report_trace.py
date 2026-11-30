"""Focused semantic-key tests for the report's typed figure trace."""
import unittest

from investmentideas import report_trace as T


def pool():
    out = T.Pool('Acme', 2025)
    out.add(36.0, 'usd_ps', subject='Acme', noun='value per share', scenario='base', origin='case base')
    out.add(21.0, 'usd_ps', subject='Acme', noun='value per share', scenario='bear', origin='case bear')
    out.add(44.0, 'usd_ps', subject='Acme', noun='value per share', scenario='bull', origin='case bull')
    out.add(0.042, 'pct', subject='Acme', years={2025}, noun='operating margin', origin='reported margin')
    out.add(0.251, 'pct', subject='Acme', years={2025}, noun='gross margin', origin='reported gross margin')
    out.add(0.057, 'pct', subject='Acme', years={2025}, noun='operating margin', scenario='bull', origin='bull margin')
    out.add(0.051, 'pct', subject='Acme', noun='operating margin', origin='yearless exhibit cell')
    return out


def status(p, text, where=''):
    return [row['status'] for row in T.trace_text(p, text, where=where)]


class ReportTraceCaseTests(unittest.TestCase):
    def test_headline_value_resolves_only_to_the_base_case(self):
        p = pool()
        self.assertEqual(status(p, 'Acme: $36 a share; value follows.', 'Opening (heading)'), ['traced'])
        self.assertEqual(status(p, 'Acme: $44 a share; value follows.', 'Opening (heading)'), ['untraced'])
        self.assertEqual(status(p, 'Our value is $36 a share.'), ['traced'])
        self.assertEqual(status(p, 'Our value is $44 a share.'), ['untraced'])

    def test_named_case_resolves_only_to_itself(self):
        p = pool()
        self.assertEqual(status(p, 'The pessimistic case is worth $21 a share.'), ['traced'])
        self.assertEqual(status(p, 'The pessimistic case is worth $44 a share.'), ['untraced'])
        self.assertEqual(status(p, 'The pessimistic and optimistic cases are worth $21 and $44 a share.'),
                         ['traced', 'traced'])

    def test_unqualified_value_per_share_is_the_base_case_on_the_standard_method(self):
        p = pool()
        self.assertEqual(status(p, 'Acme is worth $36 a share.'), ['traced'])
        self.assertEqual(status(p, 'The value is $36 a share.'), ['traced'])
        self.assertEqual(status(p, 'Acme is worth $21 a share.'), ['untraced'])      # another case's value needs its case named
        self.assertEqual(status(p, 'Acme is worth $44 a share.'), ['untraced'])
        self.assertEqual(status(p, 'The value is $38 a share.'), ['untraced'])

    def test_wrong_margin_equal_to_another_margin_is_untraced(self):
        p = pool()
        self.assertEqual(status(p, "Acme's operating margin was 25.1% in FY2025."), ['untraced'])
        self.assertEqual(status(p, "Acme's operating margin was 5.1% in FY2025."), ['untraced'])
        self.assertEqual(status(p, "Acme's base-case operating margin was 5.7% in FY2025."), ['untraced'])
        self.assertEqual(status(p, "Acme's operating margin was 4.2% in FY2025."), ['traced'])

    def test_small_fixed_wrong_value_probe_is_at_most_one_percent(self):
        p = pool()
        # Populate the kinds of coincidental facts that caused the production hole.
        for value in range(10, 100):
            if value != 36:
                p.add(float(value), 'usd_ps', subject='Acme', noun='value per share',
                      tokens={f'case {value}'}, origin=f'case {value}')
        for tenth in range(1, 301):
            value = tenth / 1000
            if tenth != 42:
                p.add(value, 'pct', subject='Acme', noun='operating margin', origin=f'other margin {tenth}')
        wrong_values = [value for value in range(10, 100) if value != 36]
        wrong_margins = [tenth / 10 for tenth in range(1, 301) if tenth != 42]
        accepted_values = sum(status(p, f'Our value is ${value} a share.') == ['traced'] for value in wrong_values)
        accepted_margins = sum(status(p, f"Acme's operating margin was {value:.1f}% in FY2025.") == ['traced']
                               for value in wrong_margins)
        self.assertLessEqual(accepted_values / len(wrong_values), 0.01)
        self.assertLessEqual(accepted_margins / len(wrong_margins), 0.01)


def growth_pool():
    out = T.Pool('Acme', 2025, peers=['Costco'], fye_month=1)
    out.add(0.040, 'pct', subject='Acme', years={2025, 2035}, noun='revenue', line='revenue growth a year, base case', scenario='base',
            origin='base growth', span=True)
    out.add(0.030, 'pct', subject='Acme', years={2025, 2035}, noun='revenue', line='revenue growth a year', scenario='bear',
            origin='pessimistic growth', span=True)
    out.add(0.046, 'pct', subject='Acme', years={2025, 2035}, noun='revenue', line='revenue growth a year', scenario='bull',
            origin='optimistic growth', span=True)
    out.add(0.030, 'pct', subject='Acme', years={2035}, noun='capex', line='capital expenditure as a share of revenue', origin='capex')
    out.add(0.170, 'pct', subject='Acme', years={2035}, noun='operating margin', line='operating margin', scenario='base',
            origin='base margin')
    out.add(0.052, 'pct', subject='Acme', noun='operating margin', line='operating margin', origin='margin with no year')
    out.add(0.087, 'pct', subject='Acme', years={2025}, noun='operating margin', line='operating margin', origin='reported margin')
    return out


class FigureTraceHardRequirementTests(unittest.TestCase):
    """B1: every attribute a sentence names (case, year, line) is a hard requirement on the fact it matches."""

    def test_a_named_case_matches_only_a_fact_typed_with_that_case(self):
        p = growth_pool()
        self.assertEqual(status(p, "Acme's revenue grows 3.0% a year from FY2025 to FY2035 in the pessimistic case."), ['traced'])
        self.assertEqual(status(p, "Acme's revenue grows 4.6% a year from FY2025 to FY2035 in the pessimistic case."), ['untraced'])
        self.assertEqual(status(p, "Acme's revenue grows 4.0% a year from FY2025 to FY2035 in the pessimistic case."), ['untraced'])
        self.assertEqual(status(p, "Acme's revenue grows 4.0% a year from FY2025 to FY2035 in the base case."), ['traced'])

    def test_one_scenarios_own_name_is_not_a_group_word(self):
        self.assertIsNone(T._SCENARIO_GROUP.search('in the pessimistic case'))
        self.assertIsNone(T._SCENARIO_GROUP.search('the optimistic path of the bear'))
        self.assertTrue(T._SCENARIO_GROUP.search('across the range of cases'))

    def test_a_named_year_matches_only_a_fact_with_that_year(self):
        p = growth_pool()
        self.assertEqual(status(p, "Acme's operating margin was 8.7% in FY2025."), ['traced'])
        self.assertEqual(status(p, "Acme's operating margin was 8.7% in FY2024."), ['untraced'])
        # a fact with no year never matches a sentence that names one, but may match one that names none
        self.assertEqual(status(p, "Acme's operating margin was 5.2% in FY2025."), ['untraced'])
        self.assertEqual(status(p, "Acme's operating margin was 5.2%."), ['traced'])

    def test_a_heading_that_names_no_year_does_not_match_a_forecast_year(self):
        p = growth_pool()
        self.assertEqual(status(p, 'Acme earns a 17.0% margin', 'Section heading'), ['untraced'])
        self.assertEqual(status(p, "Acme's operating margin reaches 17.0% in FY2035 in the base case."), ['traced'])

    def test_a_fact_is_matched_on_its_primary_line_not_a_shared_word(self):
        p = growth_pool()
        # capital expenditure as a share of revenue is the capex line, not the revenue line
        self.assertEqual(status(p, "Acme's revenue grew 3.0% in FY2035."), ['untraced'])
        self.assertEqual(status(p, "Acme's capital expenditure was 3.0% of revenue in FY2035."), ['traced'])

    def test_a_compound_rate_needs_both_ends_named(self):
        p = growth_pool()
        self.assertEqual(status(p, "Acme's revenue grew 4.0% a year from FY2025 to FY2035 in the base case."), ['traced'])
        self.assertEqual(status(p, "Acme's revenue grew 4.0% in FY2035 in the base case."), ['untraced'])

    def test_a_dated_period_is_the_fiscal_year_it_falls_in(self):
        # a fiscal year ending in January: "6 months to July 31, 2026" is in FY2027
        self.assertEqual(T.label_years('6 months to July 31, 2026', 2027, 1), {2027})
        self.assertEqual(T.label_years('6 months to January 31, 2026', 2027, 1), {2026})
        self.assertEqual(T.label_years('6 months to July 31, 2026', 2027), set())     # no year end known: no fiscal year
        self.assertEqual(T.label_years('FY2026', 2027, 1), {2026})

    def test_growth_facts_are_typed_by_their_metric(self):
        class Record:
            key, name = 'scenarios', 'scenarios'
            cells, data, args = [], {}, {}
            facts = [{'kind': 'level', 'id': 'p', 'metric': 'revenue growth a year', 'noun': 'revenue', 'unit': 'pct', 'value': 0.03,
                      'subject': 'Acme', 'span': ['FY2025', 'FY2035'], 'basis': 'compound, FY2025 to FY2035',
                      'conditions': ['in our pessimistic case']}]
        out = T.Pool('Acme', 2025)
        T.add_record(out, Record(), 2025)
        entry = next(e for e in out.entries if e.unit == 'pct')
        self.assertIn('growth', entry.metrics)
        self.assertEqual(entry.scenario, 'bear')
        self.assertTrue(entry.span)


class PeerSubjectTests(unittest.TestCase):
    """B2: a peer's facts are never the company's."""

    DOC = {'companies': [
        {'ticker': 'ACME', 'role': 'subject', 'status': 'included', 'issuer': 'ACME INC',
         'multiples': {'price_to_earnings': {'value': 20.0, 'numerator': 2.0e9}}},
        {'ticker': 'COST', 'role': 'peer', 'status': 'included', 'issuer': 'COSTCO WHOLESALE CORP /NEW',
         'multiples': {'price_to_earnings': {'value': 52.2, 'numerator': 4.8e11}}}]}

    def pool(self, name_of=None):
        out = T.Pool('Acme', 2025, peers=['Costco'])
        T.add_peers(out, self.DOC, 2025, name_of=name_of)
        return out.finish()

    def test_a_peer_figure_is_the_peers_not_the_companys(self):
        for name_of in (lambda ticker: 'Costco', None):
            p = self.pool(name_of)
            self.assertEqual(status(p, "Costco trades at 52x earnings in FY2025."), ['traced'])
            self.assertEqual(status(p, "Walmart's P/E is 52x."), ['untraced'])
            self.assertEqual(status(p, "Acme's P/E is 52x."), ['untraced'])
            self.assertEqual(status(p, "Acme trades at 52x FY2025 earnings."), ['untraced'])
            self.assertEqual(status(p, "Acme's P/E was 20x in FY2025."), ['traced'])

    def test_no_peer_entry_carries_the_company_as_its_subject(self):
        p = self.pool(lambda ticker: 'Costco')
        peer_entries = [e for e in p.entries if e.origin.startswith('peers COST')]
        self.assertTrue(peer_entries)
        self.assertTrue(all(e.subject != 'Acme' for e in peer_entries), [e.subject for e in peer_entries])

    def test_an_unresolved_subject_matches_nothing(self):
        p = T.Pool('Acme', 2025)
        p.add(0.10, 'pct', subject='Zzyzx Holdings', years={2025}, noun='operating margin', origin='unknown subject')
        self.assertEqual(status(p.finish(), "Acme's operating margin was 10.0% in FY2025."), ['untraced'])
        self.assertTrue(p.entries[0].subject.startswith(T.UNRESOLVED))

    def test_sec_suffixes_are_stripped_from_names(self):
        self.assertEqual(T._norm('COSTCO WHOLESALE CORP /NEW'), T._norm('Costco Wholesale Corp'))
        self.assertEqual(T._norm('ADOBE INC /DE/'), T._norm('Adobe Inc'))
        self.assertEqual(T._norm('KROGER CO /OH/'), T._norm('Kroger Co'))
        self.assertEqual(T._norm('Sam\'s Club U.S.'), 'sam club us')          # a name's own words are kept


class ProvenanceClaimTests(unittest.TestCase):
    """A figure code printed from a known source is read against that source alone (apply_claims)."""

    def claim(self, figure, value, unit='pct', **extra):
        return dict({'figure': figure, 'value': value, 'unit': unit, 'source': 'its fact'}, **extra)

    def test_a_figure_that_matches_its_source_is_blanked_and_the_rest_stays(self):
        text, problems = T.apply_claims('Price needs 26.8% (margin by FY2036, at least) against 5.1%', [self.claim('26.8%', 0.268)])
        self.assertEqual(problems, [])
        self.assertNotIn('26.8', text)
        self.assertIn('5.1%', text)
        self.assertEqual(len(text), len('Price needs 26.8% (margin by FY2036, at least) against 5.1%'))

    def test_a_wrong_value_a_wrong_scale_or_a_wrong_unit_is_a_problem(self):
        for printed, value, unit in (('26.8%', 0.0268, 'pct'),      # the right fact's value times ten
                                     ('26.8%', 0.183, 'pct'),       # another fact's value
                                     ('268%', 0.268, 'pct'),        # a wrong scale
                                     ('26.8%', 26.8, 'pct'),        # a percentage held as a percent, not a fraction
                                     ('$26.8', 0.268, 'usd_ps')):   # a wrong unit
            text, problems = T.apply_claims(f'Price needs {printed}', [self.claim(printed, value, unit)])
            self.assertEqual(len(problems), 1, (printed, value, unit))
            self.assertIn('does not match', problems[0])

    def test_rounding_is_the_printed_rounding(self):
        self.assertEqual(T.apply_claims('Needs 26.8%', [self.claim('26.8%', 0.26849)])[1], [])
        self.assertTrue(T.apply_claims('Needs 26.8%', [self.claim('26.8%', 0.2695)])[1])
        self.assertEqual(T.apply_claims('Is $309', [self.claim('$309', 308.6, 'usd_ps')])[1], [])

    def test_a_claim_the_text_does_not_print_is_a_problem_unless_optional(self):
        self.assertTrue(T.apply_claims('Nothing here', [self.claim('26.8%', 0.268)])[1])
        self.assertEqual(T.apply_claims('Nothing here', [self.claim('26.8%', 0.268, optional=True)])[1], [])

    def test_every_claims_each_place_the_figure_is_printed(self):
        text = 'no margin up to 95% reaches the price, and the table gives the value at 95%'
        blank, problems = T.apply_claims(text, [self.claim('95%', 0.95, every=True)])
        self.assertEqual((problems, '95' in blank), ([], False))
        blank, problems = T.apply_claims(text, [self.claim('95%', 0.95)])
        self.assertEqual((problems, blank.count('95')), ([], 1))
        self.assertEqual(len(T.apply_claims(text, [self.claim('95%', 0.59, every=True)])[1]), 2)


def classed_pool():
    """A company with a level, a change in points, a change in percent, a rate a year, a peer median and a price."""
    out = T.Pool('Acme', 2026, peers=('Bolt Corp',))
    out.add(0.042, 'pct', subject='Acme', years={2026}, noun='operating margin', origin='fact m.level')
    out.add(0.059, 'pct', subject='Acme', years={2012}, noun='operating margin', origin='fact m.level2012')
    out.add(-0.0175, 'pts', subject='Acme', years={2012, 2026}, noun='operating margin', origin='fact m.pts', span=True, kind='pts')
    out.add(-0.295, 'pct', subject='Acme', years={2012, 2026}, noun='operating margin', origin='fact m.rel', span=True, kind='relchange')
    out.add(0.034, 'pct', subject='Acme', years={2012, 2026}, noun='revenue growth a year', origin='fact r.rate', span=True, kind='rate')
    out.add(0.04, 'pct', subject='Acme', years={2026, 2036}, scenario='base', noun='revenue growth a year', origin='fact r.fcst', span=True, kind='rate')
    out.add(0.049, 'pct', subject='peer median', years={2026}, noun='operating margin', origin='workbook Peers median')
    out.add(131.94, 'usd_ps', subject='Acme', noun='share price', origin='valuation market price')
    out.add(36.0, 'usd_ps', subject='Acme', noun='value per share', scenario='base', origin='case base')
    return out


class UnitKindSubjectTests(unittest.TestCase):
    """Review 3 (B1, B2, M1): a unit and a kind are hard requirements; a sentence about a group matches only that group."""

    def test_percent_and_points_are_not_interchangeable(self):
        p = classed_pool()
        self.assertEqual(status(p, "Acme's operating margin fell 1.8 points from FY2012 to FY2026."), ['traced'])
        self.assertEqual(status(p, "Acme's operating margin fell 1.8% from FY2012 to FY2026."), ['untraced'])
        self.assertEqual(status(p, "Acme's operating margin fell 29.5% from FY2012 to FY2026."), ['traced'])
        self.assertEqual(status(p, "Acme's operating margin fell 29.5 points from FY2012 to FY2026."), ['untraced'])

    def test_a_change_goes_the_way_the_fact_went(self):
        p = classed_pool()
        self.assertEqual(status(p, "Acme's operating margin rose 1.8 points from FY2012 to FY2026."), ['untraced'])
        self.assertEqual(status(p, "Acme's operating margin had a 1.8-point rise from FY2012 to FY2026."), ['untraced'])
        self.assertEqual(status(p, "Acme's operating margin had a 1.8-point fall from FY2012 to FY2026."), ['traced'])
        self.assertEqual(status(p, "Acme's operating margin rose 29.5% from FY2012 to FY2026."), ['untraced'])
        self.assertEqual(status(p, 'In the base case, revenue grows 4.0% a year to FY2036.'), ['traced'])

    def test_a_change_matches_only_a_change_over_the_same_two_years(self):
        p = classed_pool()
        self.assertEqual(status(p, "Acme's operating margin changed by 4.2% from FY2012 to FY2026."), ['untraced'])    # a level
        self.assertEqual(status(p, "Acme's operating margin changed by 5.9 points from FY2012 to FY2026."), ['untraced'])
        self.assertEqual(status(p, "Acme's operating margin fell 1.8 points from FY2020 to FY2026."), ['untraced'])    # other years
        self.assertEqual(status(p, "Acme's operating margin was 4.2% in FY2026."), ['traced'])

    def test_a_rate_a_year_names_its_span_and_may_leave_out_the_base_year(self):
        p = classed_pool()
        self.assertEqual(status(p, 'Acme grew revenue 3.4% a year from FY2012 to FY2026.'), ['traced'])
        self.assertEqual(status(p, 'Acme grew revenue 3.4% from FY2012 to FY2026.'), ['untraced'])     # no "a year": a total
        self.assertEqual(status(p, 'In the base case, revenue grows 4.0% a year to FY2036.'), ['traced'])
        self.assertEqual(status(p, 'In the base case, revenue grows 4.0% a year.'), ['untraced'])

    def test_a_group_or_an_outside_company_matches_only_its_own_figures(self):
        p = classed_pool()
        self.assertEqual(status(p, "The peers' median operating margin was 4.9% in FY2026."), ['traced'])
        self.assertEqual(status(p, "The peers' median operating margin was 4.2% in FY2026."), ['untraced'])
        self.assertEqual(status(p, 'Rivals earned an operating margin of 4.2% in FY2026.'), ['untraced'])
        self.assertEqual(status(p, "The industry's operating margin was 4.2% in FY2026."), ['untraced'])
        self.assertEqual(status(p, "BJ's Wholesale's operating margin was 4.2% in FY2026."), ['untraced'])
        self.assertEqual(status(p, "Zenith Holdings' operating margin was 4.2% in FY2026."), ['untraced'])
        self.assertEqual(status(p, "Acme's operating margin of 4.2% in FY2026 compares with the peer median of 4.9%."), ['traced', 'traced'])

    def test_a_share_price_in_its_own_clause_is_the_price(self):
        p = classed_pool()
        self.assertEqual(status(p, 'The base case is worth $36 a share, against a share price of $131.94.'), ['traced', 'traced'])
        self.assertEqual(status(p, 'The standard method gives $36 a share in the base case, against a share price of $131.94.'),
                         ['traced', 'traced'])
        self.assertEqual(status(p, 'The base case is worth $131.94 a share.'), ['untraced'])

    def test_discount_verbs_name_the_rate(self):
        p = classed_pool()
        p.add(0.106, 'pct', subject='Acme', noun='discount rate', origin='valuation base initial_rate', rate='wacc', scenario='base')
        self.assertEqual(status(p, 'The forecast discounts FY2027 cash flow at 10.6%.'), ['traced'])


if __name__ == '__main__':
    unittest.main()


def retailer():
    """Acme with a fiscal year ending in January (FY2025 ended January 2025), annual revenue and margin for FY2024 and FY2025,
    a quarterly margin, three segments, and a peer."""
    out = T.Pool('Acme', 2025, peers=['Bolt Industries'], segments=['Acme Stores', 'Acme Online', 'Acme Club'], fye_month=1)
    out.add(713.2e9, 'usd', subject='Acme', years={2025}, noun='revenue', origin='fact a.revenue_2025')
    out.add(681.0e9, 'usd', subject='Acme', years={2024}, noun='revenue', origin='fact a.revenue_2024')
    out.add(0.042, 'pct', subject='Acme', years={2025}, noun='operating margin', origin='fact a.margin_2025')
    out.add(0.052, 'pct', subject='Acme', years={2025}, noun='operating margin', origin='fact a.margin_q3', period='quarter to October 2024')
    out.add(0.112, 'pct', subject='Bolt Industries', years={2025}, noun='operating margin', origin='fact a.bolt_2025')
    out.add(1.597, 'x', subject='Acme', years={2012, 2025}, noun='revenue', origin='fact a.revenue_multiple', kind='relchange', span=True)
    return out.finish()


class FiscalPeriodTests(unittest.TestCase):
    """B2 (review 4): a month and a year resolve with the company's own fiscal year end, and a period's length is read."""

    def test_a_month_and_year_resolve_to_the_fiscal_year(self):
        p = retailer()
        self.assertEqual(status(p, "Acme's revenue was $713.2B in the year to January 2025."), ['traced'])
        self.assertEqual(status(p, "Acme's revenue was $681.0B in the year to January 2024."), ['traced'])
        self.assertEqual(status(p, "Acme's revenue was $713.2B in fiscal 2025."), ['traced'])

    def test_the_wrong_month_year_or_length_is_untraced(self):
        p = retailer()
        for text in ("Acme's revenue was $713.2B in the year to January 2024.",         # that is FY2024
                     "Acme's revenue was $713.2B in the year to January 2026.",
                     "Acme's revenue was $713.2B in the year to December 2025.",        # not the year end: no fiscal year
                     "Acme's operating margin was 4.2% in the quarter to October 2024.",  # an annual figure is no quarter's
                     "Acme's operating margin was 4.2% in the first half of FY2025.",
                     "Acme's operating margin was 4.2% in the first nine months of FY2025."):
            self.assertEqual(status(p, text), ['untraced'], text)

    def test_a_quarterly_figure_answers_a_quarter_and_never_a_year(self):
        p = retailer()
        self.assertEqual(status(p, "Acme's operating margin was 5.2% in the quarter to October 2024."), ['traced'])
        self.assertEqual(status(p, "Acme's operating margin was 5.2% in FY2025."), ['untraced'])


class NamedSubjectTests(unittest.TestCase):
    """B3 (review 4): a company the pool cannot resolve, named with or without a possessive, takes none of the company's figures."""

    def test_an_outside_company_is_unresolved_in_every_position(self):
        p = retailer()
        for text in ("Home Depot earned an operating margin of 4.2% in FY2025.",
                     "The operating margin at Home Depot was 4.2% in FY2025.",
                     "At Zenith Holdings the operating margin was 4.2% in FY2025.",
                     "For Home Depot, revenue was $713.2B in FY2025.",
                     "In FY2025 Aldi earned an operating margin of 4.2%.",
                     "BJ Wholesale Club earned an operating margin of 4.2% in FY2025.",
                     "Acme's operating margin was 4.2% in FY2025, against 4.2% at Home Depot."):
            self.assertIn('untraced', status(p, text), text)

    def test_a_pronoun_takes_the_outside_company_before_it(self):
        p = retailer()
        self.assertEqual(status(p, "Home Depot is the largest home retailer. It earned an operating margin of 4.2% in FY2025."), ['untraced'])
        self.assertEqual(status(p, "Acme is the largest retailer. It earned an operating margin of 4.2% in FY2025."), ['traced'])
        self.assertEqual(status(p, "Bolt Industries is the closest rival. Its operating margin was 11.2% in FY2025."), ['traced'])

    def test_the_company_its_segments_and_its_peers_still_trace(self):
        p = retailer()
        self.assertEqual(status(p, "Acme earned an operating margin of 4.2% in FY2025."), ['traced'])
        self.assertEqual(status(p, "Bolt Industries earned an operating margin of 11.2% in FY2025."), ['traced'])
        self.assertEqual(status(p, "In FY2025 Acme earned an operating margin of 4.2%."), ['traced'])


class NumbersInWordsTests(unittest.TestCase):
    """M1 (review 4): fractions, multiples and counts written in words are figures like any other."""

    def test_they_are_read_as_figures(self):
        for text, unit in (('Acme supplies half of segment sales.', 'pct'), ('It earned two-thirds of the profit.', 'pct'),
                           ('The case is worth an eighth less.', 'pct'), ('Revenue doubled.', 'x'), ('Profit tripled.', 'x'),
                           ('Acme has four segments.', 'count'), ('Seven in ten.', 'pct')):
            figs = list(T.figures(text))
            self.assertEqual([f.units[0] for f in figs], [unit], text)
            self.assertTrue(figs[0].words, text)

    def test_they_are_traced(self):
        p = retailer()
        self.assertEqual(status(p, 'Acme has three segments.'), ['traced'])
        self.assertEqual(status(p, 'Acme has four segments.'), ['untraced'])
        self.assertEqual(status(p, "Acme's revenue doubled from FY2012 to FY2025."), ['untraced'])      # the fact is 1.6x
        self.assertEqual(status(p, 'Acme supplies half of segment sales.'), ['untraced'])

    def test_a_period_is_not_a_fraction(self):
        for text in ('Revenue rose in the first half of FY2025.', 'In the third quarter revenue rose.', 'The second half was weaker.'):
            self.assertEqual(list(T.figures(text)), [], text)


class ExhibitReferenceTests(unittest.TestCase):
    """M2 (review 4): a sentence that cites an exhibit takes its figures from that exhibit."""

    def test_the_figure_must_be_the_cited_exhibits(self):
        p = retailer()
        rows = T.trace_text(p, "Exhibit {a} shows an operating margin of 4.2% in FY2025.")
        self.assertTrue(rows[0]['from_exhibit'])
        rows = T.trace_text(p, "Exhibit {other} shows an operating margin of 4.2% in FY2025.")
        self.assertFalse(rows[0]['from_exhibit'])
        self.assertEqual(T.exhibit_keys('As Exhibit {a} and {b} show, and Exhibit {c} adds.'), ['a', 'b', 'c'])


def stage5_pool():
    out = T.Pool('Acme', 2026, segments=('Acme U.S.', 'Acme International'))
    out.add(446.5e9, 'usd', subject='Acme', years={2012}, noun='revenue', line='revenue', origin='fact rev12')
    out.add(713.163e9, 'usd', subject='Acme', years={2026}, noun='revenue', line='revenue', origin='fact rev26')
    out.add(29.8e9, 'usd', subject='Acme', years={2026}, noun='operating profit', line='operating profit', origin='fact op26')
    out.add(0.0593, 'pct', subject='Acme', years={2012}, noun='operating margin', line='operating margin', origin='fact m12')
    out.add(0.04182, 'pct', subject='Acme', years={2026}, noun='operating margin', line='operating margin', origin='fact m26')
    out.add(0.052, 'pct', subject='Acme U.S.', years={2026}, noun='operating margin', line='operating margin', origin='fact usm26')
    out.add(0.039, 'pct', subject='Acme International', years={2026}, noun='operating margin', line='operating margin', origin='fact intm26')
    out.add(34.0e9, 'usd', subject='Acme', years={2026}, noun='net debt', line='net debt', origin='fact nd26')
    out.add(36.0, 'usd_ps', subject='Acme', noun='value per share', scenario='base', origin='case base')
    out.add(4.2e9, 'usd', subject='Acme', years={2026}, noun='adjusted operating profit', line='adjusted operating profit', origin='fact adj26')
    return out


class Stage5Tests(unittest.TestCase):
    """Stage 5: polarity, sign, line qualifiers, direction without a figure, rounding, formulas, security classes."""

    def test_a_negated_figure_the_model_holds_is_untraced(self):
        p = stage5_pool()
        self.assertEqual(status(p, "Acme's operating margin was 4.2% in FY2026."), ['traced'])
        for text in ("Acme's FY2026 operating margin was not 4.2%.", "Acme's FY2026 operating margin wasn't 4.2%.",
                     "Acme's FY2026 revenue was anything but $713.2B.", "It is false that Acme's FY2026 revenue was $713.2B.",
                     "Neither Acme U.S. nor Acme International had a 5.2% operating margin in FY2026.",
                     "The base case is not worth $36 a share."):
            self.assertEqual(status(p, text), ['untraced'], text)
        # a comparison or a colon ends the negation
        self.assertEqual(status(p, "Acme's FY2026 operating margin did not exceed 4.2%."), ['traced'])
        self.assertEqual(status(p, "Operating profit is not revenue: it was $29.8B in FY2026."), ['traced'])

    def test_a_contrast_excludes_the_phrase_it_names(self):
        p = stage5_pool()
        self.assertEqual(status(p, 'Revenue, not operating profit, was $29.8B in FY2026.'), ['untraced'])
        self.assertEqual(status(p, 'Operating profit, not revenue, was $29.8B in FY2026.'), ['traced'])
        self.assertEqual(status(p, 'Acme International, not Acme U.S., had a 5.2% operating margin in FY2026.'), ['untraced'])
        self.assertEqual(status(p, 'Acme U.S., not Acme International, had a 5.2% operating margin in FY2026.'), ['traced'])

    def test_the_sign_of_a_figure_must_match_the_fact(self):
        p = stage5_pool()
        for text in ('Acme recorded revenue of -$713.2B in FY2026.', 'Acme recorded an operating loss of ($29.8B) in FY2026.',
                     "Acme's operating margin was negative 4.2% in FY2026.", 'Net debt was a $34.0B credit balance.',
                     "Acme's FY2026 operating margin was minus 4.2%.", 'Acme posted a $29.8B operating loss in FY2026.'):
            self.assertEqual(status(p, text), ['untraced'], text)
        self.assertEqual(status(p, 'Net debt was $34.0B in FY2026.'), ['traced'])
        p.add(-2.0e9, 'usd', subject='Acme', years={2025}, noun='free cash flow', line='free cash flow', origin='fact fcf')
        self.assertEqual(status(p, 'Free cash flow was -$2.0B in FY2025.'), ['traced'])

    def test_a_qualified_figure_traces_only_to_a_fact_with_the_qualifier(self):
        p = stage5_pool()
        for text in ("Acme's non-GAAP operating profit was $29.8B in FY2026.", "Acme's IFRS revenue was $713.2B in FY2026.",
                     'Constant-currency revenue was $713.2B in FY2026.', 'Same-store revenue was $713.2B in FY2026.',
                     'Acme U.S. e-commerce revenue was $713.2B in FY2026.', 'Membership revenue was $713.2B in FY2026.',
                     'Revenue from discontinued operations was $713.2B in FY2026.', "Acme's online operating margin was 4.2% in FY2026.",
                     'On a constant-currency basis, revenue was $713.2B in FY2026.', "Acme's organic revenue was $713.2B in FY2026."):
            self.assertEqual(status(p, text), ['untraced'], text)
        self.assertEqual(status(p, "Acme's adjusted operating profit was $4.2B in FY2026."), ['traced'])
        self.assertEqual(status(p, "Acme's revenue was $713.2B in FY2026."), ['traced'])

    def test_a_direction_claim_without_a_figure_is_checked_against_the_series(self):
        p = stage5_pool()
        for text in ('Revenue did not rise from FY2012 to FY2026.', 'Operating margin did not fall from FY2012 to FY2026.',
                     'Revenue fell between FY2012 and FY2026.', 'Operating margin rose from FY2012 to FY2026.'):
            self.assertEqual(status(p, text), ['untraced'], text)
        for text in ('Revenue rose from FY2012 to FY2026.', 'Operating margin fell from FY2012 to FY2026.',
                     'Operating margin did not rise from FY2012 to FY2026.', 'Revenue never fell from FY2012 to FY2026.'):
            self.assertEqual(status(p, text), [], text)

    def test_rounds_up_and_down_are_checked_against_the_value(self):
        p = stage5_pool()
        self.assertEqual(status(p, 'FY2026 revenue rounds up to $713.2B.'), ['traced'])         # 713.163 -> 713.2 is up
        self.assertEqual(status(p, 'FY2026 revenue rounds down to $713.2B.'), ['untraced'])
        self.assertEqual(status(p, "FY2026 operating margin rounds down to 4.2%."), ['untraced'])
        self.assertEqual(status(p, "FY2026 operating margin rounds up to 4.2%."), ['traced'])

    def test_a_formula_is_checked_as_the_formula_it_states(self):
        p = stage5_pool()
        p.add(0.037, 'pct', subject='Acme', years={2026}, noun='capital expenditure as a share of revenue',
              line='capital expenditure as a share of revenue', origin='fact capex')
        self.assertEqual(status(p, "Operating profit divided by revenue produced Acme's 4.2% operating margin in FY2026."), ['traced'])
        self.assertEqual(status(p, "Revenue divided by operating profit produced Acme's 4.2% operating margin in FY2026."), ['untraced'])
        self.assertEqual(status(p, 'Revenue divided by capital expenditure was 3.7% in FY2026.'), ['untraced'])

    def test_a_security_the_run_holds_no_figure_for_is_refused(self):
        p = stage5_pool()
        for text in ('Acme Class A common stock is worth $36 a share in the base case.',
                     "Acme's preferred shares are worth $36 a share in the base case.",
                     "Acme's depositary shares are worth $36 each in the base case."):
            self.assertEqual(status(p, text), ['untraced'], text)
        self.assertEqual(status(p, 'Acme is worth $36 a share in the base case.'), ['traced'])


def stage6_pool():
    out = T.Pool('Acme', 2026, segments=('Acme U.S.', 'Acme International'), peers=('Bolt Corp', 'Crane Inc'))
    # a forecast figure of each case, and a forecast figure no label gives a case (it inherits the case the file is saved on)
    out.add(681.3e9, 'usd', subject='Acme U.S.', years={2036}, noun='revenue', line='revenue', scenario='base', origin='workbook Inputs Base: revenue')
    out.add(690.0e9, 'usd', subject='Acme U.S.', years={2036}, noun='revenue', line='revenue', scenario='bull', origin='workbook Inputs Optimistic: revenue')
    out.add(520.4e9, 'usd', subject='Acme', years={2030}, noun='revenue', line='revenue', origin='cell forecast', inherit=True)
    # the valuation bridge
    out.add(118.5e9, 'usd', subject='Acme', noun='present value of the forecast cash flows', line='present value of the forecast cash flows',
            scenario='base', origin='fact bridge.pv')
    out.add(215.0e9, 'usd', subject='Acme', noun='present value of the terminal value', line='present value of the terminal value',
            scenario='base', origin='fact bridge.tv')
    out.add(333.5e9, 'usd', subject='Acme', noun='enterprise value', line='enterprise value', scenario='base', origin='fact bridge.ev')
    out.add(47.4e9, 'usd', subject='Acme', noun='net debt and other claims', line='net debt and other claims', scenario='base', origin='fact bridge.claims')
    out.add(286.1e9, 'usd', subject='Acme', noun='equity value', line='equity value', scenario='base', origin='fact bridge.equity')
    # shares of a line
    out.add(0.0374, 'pct', subject='Acme', years={2026}, noun='capital expenditure as a share of revenue',
            line='capital expenditure as a share of revenue', origin='fact capex')
    out.add(0.2074, 'pct', subject='Acme', years={2026}, noun='operating expenses as a share of revenue',
            line='operating expenses as a share of revenue', origin='fact opex')
    out.add(0.7507, 'pct', subject='Acme', years={2026}, noun='cost of revenue as a share of revenue',
            line='cost of revenue as a share of revenue', origin='fact cogs')
    # values per share: the three scenarios and the sensitivity cases of the run
    for case, value in (('base', 36.0), ('bear', 21.0), ('bull', 44.0)):
        out.add(value, 'usd_ps', subject='Acme', noun='value per share', scenario=case, origin=f'valuation {case} per_share_value')
    out.add(30.3, 'usd_ps', subject='Acme', noun='value per share', tokens={'discount', 'higher'}, origin='case Every discount rate 1 point higher')
    out.add(42.6, 'usd_ps', subject='Acme', noun='value per share', tokens={'discount', 'lower'}, origin='case Every discount rate 1 point lower')
    out.add(26.1, 'usd_ps', subject='Acme', noun='value per share', tokens={'+2 points', 'treasury'}, origin='case Treasury rate +2 points')
    out.add(51.3, 'usd_ps', subject='Acme', noun='value per share', tokens={'-2 points', 'treasury'}, origin='case Treasury rate -2 points')
    out.add(49.7, 'usd_ps', subject='Acme', noun='value per share', tokens={'15%', 'new capital'}, origin='case Report case: 15% return on new capital')
    # rates
    out.add(0.0563, 'pct', noun='pretax cost of debt', line='Pretax cost of debt', origin='workbook Inputs Pretax cost of debt', rate='kd')
    out.add(0.0422, 'pct', noun='after-tax cost of debt', line='after-tax cost of debt', origin='fact cost.kd', rate='kd')
    out.add(0.0867, 'pct', noun='cost of equity', line='cost of equity', origin='fact cost.coe', rate='coe')
    out.add(0.0885, 'pct', noun='discount rate', line='discount rate', origin='fact cost.wacc', rate='wacc')
    out.add(0.0494, 'pct', noun='Treasury rate', line='Treasury rate', origin='fact cost.rf', rate='rf')
    # peers and segment history
    for year, value in ((2012, 264.2e9), (2026, 483.0e9)):
        out.add(value, 'usd', subject='Acme U.S.', years={year}, noun='revenue', line='Acme U.S. revenue', origin='workbook Historicals')
    for year, value in ((2012, 0.077), (2026, 0.052)):
        out.add(value, 'pct', subject='Acme U.S.', years={year}, noun='operating margin', line='Acme U.S. operating margin', origin='workbook Historicals')
    for year, value in ((2012, 99.1e9), (2026, 303.2e9)):
        out.add(value, 'usd', subject='Bolt Corp', years={year}, noun='revenue', line='Revenue, fifteen fiscal years', origin='workbook Peers')
    # a fact that exists on a basis, and the same line on the plain basis
    out.add(0.0322, 'pct', subject='Crane Inc', years={2026}, noun='operating margin', line='operating margin', origin='fact peer.crane',
            basis='before one-time items')
    out.add(0.0128, 'pct', subject='Crane Inc', years={2026}, noun='operating margin', line='Operating margin, fifteen fiscal years Latest fiscal year',
            origin='workbook Peers Latest fiscal year')
    out.add(0.0516, 'pct', subject='Bolt Corp', years={2026}, noun='operating margin', line='operating margin', origin='fact peer.bolt',
            basis='before one-time items')
    out.add(0.0516, 'pct', subject='Bolt Corp', years={2026}, noun='operating margin', line='Operating margin, fifteen fiscal years Latest fiscal year',
            origin='workbook Peers Latest fiscal year')
    return out.finish()


class Stage6Tests(unittest.TestCase):
    """Stage 6: a case for every forecast fact, the bridge lines, shares of a line, the share basis, rate bases, the direction of a
    sensitivity, the peer panel, segment series, and a fact that exists on a basis."""

    def test_every_forecast_fact_has_a_case_and_a_named_case_must_match(self):
        p = stage6_pool()
        scenarios = {e.origin: e.scenario for e in p.entries if e.years and min(e.years) > p.base_fy}
        self.assertEqual(scenarios['cell forecast'], 'base')                    # inherited: no label gave it a case
        self.assertEqual(status(p, 'In the base case, Acme U.S. revenue is $681.3B in FY2036.'), ['traced'])
        self.assertEqual(status(p, 'In the optimistic case, Acme U.S. revenue is $681.3B in FY2036.'), ['untraced'])
        self.assertEqual(status(p, 'In the optimistic case, Acme U.S. revenue is $690.0B in FY2036.'), ['traced'])
        self.assertEqual(status(p, 'Acme revenue reaches $520.4B in FY2030.'), ['traced'])
        self.assertEqual(status(p, 'The pessimistic case puts Acme revenue at $520.4B in FY2030.'), ['untraced'])

    def test_the_lines_of_the_valuation_bridge_are_distinct(self):
        p = stage6_pool()
        for text in ('The base-case enterprise value is $118.5B.', 'The base-case enterprise value is $215.0B.',
                     'The base-case enterprise value is $286.1B.', 'The base-case equity value is $333.5B.',
                     'The base-case equity value is $47.4B.', 'The present value of the forecast years is $215.0B.',
                     'The present value after the forecast is $118.5B.'):
            self.assertEqual(status(p, text), ['untraced'], text)
        for text in ('The base-case enterprise value is $333.5B.', 'The base-case equity value is $286.1B.',
                     'The present value of the forecast years is $118.5B in the base case.',
                     'The present value after the forecast is $215.0B in the base case.',
                     'Net debt and other claims are $47.4B.',
                     'Enterprise value of $333.5B less $47.4B of net debt and other claims gives an equity value of $286.1B.'):
            self.assertNotIn('untraced', status(p, text), text)

    def test_a_share_of_a_line_is_checked_for_both_its_numerator_and_its_denominator(self):
        p = stage6_pool()
        for text in ('Capital expenditure absorbed 3.7% of operating cash flow in FY2026.',
                     'Operating expenses consumed 20.7% of gross profit in FY2026.',
                     'Cost of revenue accounted for 75.1% of operating expenses in FY2026.',
                     'Capital expenditure took 20.7% of revenue in FY2026.'):
            self.assertEqual(status(p, text), ['untraced'], text)
        for text in ('Capital expenditure was 3.7% of revenue in FY2026.', 'Operating expenses were 20.7% of revenue in FY2026.',
                     'Cost of revenue took 75.1% of revenue in FY2026.', 'Capital expenditure as a share of revenue was 3.7% in FY2026.'):
            self.assertEqual(status(p, text), ['traced'], text)

    def test_a_value_per_share_is_on_the_diluted_basis(self):
        p = stage6_pool()
        for text in ('Before dilution, the base-case value is $36.00 per share.', 'The base case is worth $36.00 per basic share.',
                     'Using undiluted shares, the standard method gives $36.00 a share.',
                     'Before employee awards are included, the base case is $36.00 a share.',
                     'On the pre-option share count, the base case is worth $36.00 a share.',
                     'Using the issued share count rather than diluted shares, value is $36.00 a share.'):
            self.assertEqual(status(p, text), ['untraced'], text)
        for text in ('Using diluted shares, the base case is worth $36.00 a share.',
                     'The diluted value per share is $36.00 in the base case.', 'The base case is worth $36.00 a share.'):
            self.assertNotIn('untraced', status(p, text), text)

    def test_a_rate_keeps_its_tax_and_inflation_basis(self):
        p = stage6_pool()
        for text, wrong in (('The after-tax cost of debt is 5.6%.', True), ('The pretax cost of debt is 4.2%.', True),
                            ('The real Treasury rate is 4.9%.', True), ('The after-tax cost of equity is 8.7%.', True),
                            ('The pretax discount rate is 8.8%.', True), ('The real discount rate is 8.8%.', True),
                            ('The pretax cost of debt is 5.6%.', False), ('The after-tax cost of debt is 4.2%.', False),
                            ('The cost of equity is 8.7%.', False), ('The nominal Treasury rate is 4.9%.', False),
                            ('The discount rate is 8.8%.', False)):
            traced = status(p, text) == ['traced']
            problems = T.rate_problems(p, text)
            self.assertEqual(not traced or bool(problems), wrong, (text, status(p, text), problems))

    def test_a_higher_or_lower_input_moves_the_value_as_the_models_cases_do(self):
        p = stage6_pool()
        for text in ('Higher discount rates increase value to $30.30 a share.', 'Lower discount rates reduce value to $42.60 a share.',
                     'Moving the Treasury rate two points higher lifts value to $26.10 a share.',
                     'Moving the Treasury rate two points lower cuts value to $51.30 a share.',
                     'A 15% return on new capital lowers value to $49.70 a share.'):
            self.assertIn('untraced', status(p, text), text)
        for text in ('Higher discount rates reduce value to $30.30 a share.', 'Lower discount rates increase value to $42.60 a share.',
                     'Moving the Treasury rate two points higher gives $26.10 a share, while moving it two points lower gives $51.30.'):
            self.assertNotIn('untraced', status(p, text), text)
        self.assertEqual(status(p, 'A 15% return on new capital increases value to $49.70 a share.')[-1], 'traced')
        # with no figure the model's own cases decide
        self.assertEqual(status(p, 'Higher discount rates raise value.'), ['untraced'])
        self.assertEqual(status(p, 'Lower Treasury rates lower the value per share.'), ['untraced'])
        self.assertEqual(status(p, 'Higher discount rates reduce value.'), [])
        self.assertEqual(status(p, 'Lower discount rates raise the value per share.'), [])

    def test_signed_points_are_read_from_words(self):
        self.assertEqual(T.signed_point_tokens('moving the Treasury rate two points higher'), {'+2 points'})
        self.assertEqual(T.signed_point_tokens('two points lower'), {'-2 points'})
        self.assertEqual(T.signed_point_tokens('moving growth one to three points a year'), {'+1 points', '+3 points'})
        self.assertEqual(T.signed_point_tokens('cutting the rate by 1.5 points'), {'-1.5 points'})
        self.assertEqual(T.signed_point_tokens('a margin of 4.2%'), set())

    def test_a_company_in_the_peer_panel_is_one_the_run_holds(self):
        p = stage6_pool()
        for text in ("BJ's Wholesale Club is included in the saved peer panel.", 'Aldi is a member of the five-company peer set.',
                     'Tesco is included among the saved comparable companies.', 'Carrefour supplies one of the peer observations.',
                     "Lowe's is part of the report's peer panel.", 'Acme U.S. is one of the companies in the peer panel.',
                     'Bolt Corp is not in the peer panel.'):
            self.assertEqual(status(p, text), ['untraced'], text)
        for text in ('Bolt Corp is one of the companies in the peer panel.', 'Crane Inc is included in the saved peer panel.',
                     'Aldi is not in the peer panel.', 'Aldi is a private company.'):
            self.assertEqual(status(p, text), [], text)

    def test_a_segment_or_a_peer_is_checked_for_a_direction_between_two_years(self):
        p = stage6_pool()
        for text in ('Acme U.S. revenue fell from FY2012 to FY2026.', 'Acme U.S. operating margin improved from FY2012 to FY2026.',
                     "Bolt Corp's revenue declined from FY2012 to FY2026."):
            self.assertEqual(status(p, text), ['untraced'], text)
        for text in ('Acme U.S. revenue rose from FY2012 to FY2026.', 'Acme U.S. operating margin fell from FY2012 to FY2026.',
                     "Bolt Corp's revenue rose from FY2012 to FY2026."):
            self.assertEqual(status(p, text), [], text)

    def test_a_fact_that_exists_on_a_basis_needs_the_basis_when_the_plain_figure_differs(self):
        p = stage6_pool()
        self.assertEqual(status(p, "Crane's operating margin was 3.2% in FY2026."), ['untraced'])
        self.assertEqual(status(p, "Crane's operating margin before one-time items was 3.2% in FY2026."), ['traced'])
        self.assertEqual(status(p, "Crane's operating margin was 1.3% in FY2026."), ['traced'])
        # both bases coincide: the unqualified sentence is true
        self.assertEqual(status(p, "Bolt's operating margin was 5.2% in FY2026."), ['traced'])

    def test_an_ebit_margin_is_the_operating_margin_and_a_standard_method_case_may_be_named(self):
        self.assertEqual(T.margin_kinds('the EBIT margin'), {'operating'})
        self.assertEqual(T.margin_kinds('the EBITDA margin'), {'ebitda'})
        p = T.Pool('Acme', 2026)
        p.add(0.044, 'pct', subject='Acme', years={2028}, noun='EBIT margin', line='EBIT margin', scenario='base', origin='workbook Inputs Base: EBIT margin')
        p.add(36.0, 'usd_ps', subject='Acme', noun='value per share', scenario='base', origin='valuation base per_share_value')
        p.add(28.2, 'usd_ps', subject='Acme', noun='value per share', tokens={'held', '4.2%'}, origin='case Report case: margin held at 4.2%')
        p.finish()
        self.assertEqual(status(p, 'The base-case operating margin is 4.4% in FY2028.'), ['traced'])
        self.assertEqual(status(p, 'On the standard method, holding the operating margin at 4.2% gives $28.20 a share.')[-1], 'traced')
        self.assertEqual(status(p, 'The standard method gives $28.20 a share.'), ['untraced'])


class Stage7Tests(unittest.TestCase):
    """Writer stage 7: a per-share figure beside "share price", "stock price" or "market price" is the price, and the price has no case;
    the report-wide ledger's two readings (a direction collected, a figure's key kept)."""

    def price_pool(self):
        out = T.Pool('Acme', 2026)
        for case, value in (('base', 36.0), ('bear', 21.0), ('bull', 44.0)):
            out.add(value, 'usd_ps', subject='Acme', noun='value per share', scenario=case, origin=f'valuation {case} per_share_value')
        out.add(131.94, 'usd_ps', subject='Acme', noun='share price', origin='valuation market price')
        return out.finish()

    def test_a_per_share_figure_beside_the_price_words_is_the_price_with_no_case(self):
        p = self.price_pool()
        for text in ('The base case is worth $36 a share against a $131.94 share price.',
                     'Against a $131.94 stock price, the base case is worth $36 a share.',
                     'The base case is worth $36 a share against a share price of $131.94.',
                     'The base case is worth $36 a share and the market price is $131.94 a share.',
                     'The optimistic case is worth $44 a share, against a stock price of $131.94.'):
            self.assertEqual(status(p, text), ['traced', 'traced'], text)
        # The price is not a value of a case: a sentence that calls it one is still refused.
        self.assertEqual(status(p, 'The base case is worth $131.94 a share.'), ['untraced'])
        self.assertEqual(status(p, 'The share price is $36 a share.'), ['untraced'])
        self.assertEqual(status(p, 'The market price is $140.00 a share.'), ['untraced'])

    def test_the_trace_hands_the_ledger_its_key(self):
        p = self.price_pool()
        rows = T.trace_text(p, 'The base case is worth $36 a share.')
        subjects, metrics, case, years, unit, number, tol, entry = rows[0]['ledger']
        self.assertEqual((case, unit, number), ('base', 'usd_ps', 36.0))
        self.assertEqual(entry.value, 36.0)

    def test_the_direction_claims_are_collected_not_judged(self):
        p = T.Pool('Acme', 2026)
        for year, value in ((2015, 100e9), (2026, 200e9)):
            p.add(value, 'usd', subject='Acme', years={year}, noun='revenue', line='revenue', origin='workbook Historicals')
        p.finish()
        found = []
        self.assertEqual(T.direction_problems(p, "Acme's revenue fell from FY2015 to FY2026.", collect=found), [])
        self.assertEqual([(c[0], c[2], c[3], c[4]) for c in found], [('Acme', (2015, 2026), -1, False)])
        self.assertEqual(len(T.direction_problems(p, "Acme's revenue fell from FY2015 to FY2026.")), 1)       # judged as before

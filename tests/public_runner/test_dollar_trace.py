"""Tracing a dollar amount written with no unit: it is dollars, never thousands, millions or billions."""
import unittest

from investmentideas.quality import trace_pools, untraced_figures

# A filing holds whole numbers of every size: counts, and amounts stated in millions.
SOURCES = [{'id': 'S1', 'source_tier': 'regulatory_primary',
            'data': {'employees': 351, 'stores': 10900, 'revenue': 351.1e9, 'operating_income': 347e6,
                     'average_price_paid': 464.42, 'dividend_per_share': 3.32}}]
COMPUTED = ({'base_per_share': 364.03, 'bear_per_share': 221.4, 'bull_per_share': 486.2, 'cross_check': 378.4},)


class DollarTrace(unittest.TestCase):
    def setUp(self):
        self.pools = trace_pools(SOURCES, COMPUTED)

    def missing(self, text):
        return untraced_figures(text, self.pools)

    def test_a_whole_dollar_value_does_not_trace_to_a_count_or_to_billions(self):
        # 351 employees, $351.1B of revenue and $347M of operating income are not a value of $351 or $347 a share.
        self.assertEqual(self.missing('The first sample valued the shares at $351 and the second at $347.'), ['$351', '$347'])
        self.assertEqual(self.missing('A third sample gave $371 a share.'), ['$371'])

    def test_a_computed_value_traces_at_the_precision_shown(self):
        self.assertEqual(self.missing('Our value is $364 a share, with stress cases of $221 and $486.'), [])
        self.assertEqual(self.missing('Our value is $364.03 a share.'), [])

    def test_a_source_price_with_cents_traces_when_rounded_to_dollars(self):
        self.assertEqual(self.missing('The company paid an average of $464 a share [S1].'), [])
        self.assertEqual(self.missing('The dividend was $3.32 a share [S1].'), [])

    def test_amounts_with_a_unit_and_plain_counts_trace_as_before(self):
        self.assertEqual(self.missing('Revenue was $351.1B and operating income $347M [S1].'), [])
        self.assertEqual(self.missing('It runs 10,900 stores [S1].'), [])
        self.assertEqual(self.missing('Revenue was $352.9B [S1].'), ['$352.9B'])

    def test_a_decimal_dollar_amount_is_not_read_as_billions(self):
        # $351.1 a share is not the $351.1B of revenue.
        self.assertEqual(self.missing('The value is $351.1 a share.'), ['$351.1'])

    def test_a_figure_that_ends_a_sentence_is_checked(self):
        self.assertEqual(self.missing('The cross-check gives $378. The base case is lower.'), [])
        self.assertEqual(self.missing('One sample gave $371. Another gave less.'), ['$371'])

    def test_a_numbered_list_marker_is_still_ignored(self):
        self.assertIsNone(self.missing('1. The memo omits the bear case.\n2. It omits the bull case.'))


if __name__ == '__main__':
    unittest.main()

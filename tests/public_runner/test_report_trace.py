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

    def test_unnamed_non_headline_value_per_share_is_untraced(self):
        self.assertEqual(status(pool(), 'Acme is worth $36 a share.'), ['untraced'])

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


if __name__ == '__main__':
    unittest.main()

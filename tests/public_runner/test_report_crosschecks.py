"""The printed financial statements, review evidence and assumptions must agree."""
from types import SimpleNamespace
import unittest

from investmentideas import report_stage as report, workbook_data


class StatementTests(unittest.TestCase):
    def test_release_of_capital_and_untagged_charges(self):
        values = {'Historicals': {(6, 'S'): 2025, (7, 'S'): 30000, (8, 'S'): -14000, (9, 'S'): 13700},
                  'Cases': {(1, 'G'): -2600, (1, 'H'): 1650, (2, 'E'): -11700}}
        keys = {'H': {'gp': 7, 'opex': 8, 'opinc': 9}, 'CK': [{'reinv': 1, 'bridge': 2}]}
        inputs = SimpleNamespace(fy=str, forecast_fy=str, horizon=2, price=50, records={})
        data = report.financial_appendix(keys, values, inputs)
        rows = {r[0]: r[1:] for t in data['tables'] for r in t['rows']}
        self.assertEqual(rows['Operating expenses'], ['(16.3)'])
        self.assertEqual(rows['Net new investment'], ['2.6', '(1.6)'])
        self.assertEqual(rows['Nonoperating assets less net debt and other claims'], ['(11.7)'])
        del values['Historicals'][(9, 'S')]
        data = report.financial_appendix(keys, values, inputs)
        self.assertNotIn('Operating expenses', [r[0] for t in data['tables'] for r in t['rows']])

    def test_debt_parts_must_reconcile_without_double_counting(self):
        lines = {name: {'values': {'2025': amount}} for name, amount in
                 [('commercial_paper', 1495), ('other_short_term_borrowings', 56),
                  ('long_term_debt_current', 1822), ('long_term_debt_noncurrent', 42119),
                  ('total_debt', 45492)]}
        h = {'annual': {'lines': lines}}
        self.assertEqual(workbook_data._short_borrowings(h), {2025: 1551})
        lines['debt_current'] = {'values': {'2025': 3370}}
        self.assertEqual(workbook_data._short_borrowings(h), {})
        lines['short_term_borrowings'] = {'values': {'2025': 1548}}
        self.assertEqual(workbook_data._short_borrowings(h), {2025: 1548})
        for key in ('short_term_borrowings', 'debt_current', 'other_short_term_borrowings'):
            del lines[key]
        self.assertEqual(workbook_data._short_borrowings(h), {})

    def test_case_labels_keep_distinct_changes_in_rates_and_growth(self):
        cases = ['Rates 1 point lower, growth after the forecast 0.5 points lower',
                 'Rates 1 point lower, growth after the forecast 1 point lower',
                 'Every discount rate 1 point higher']
        keys = {'cases': cases, 'CK': [{'vps': i} for i in range(3)]}
        rows, _, _ = report.case_rows(keys, {'Cases': {(i, 'E'): i + 23 for i in range(3)}})
        self.assertEqual([r for r in rows if r[1]], [[case, f'{i + 23}.00'] for i, case in enumerate(cases)])


class EvidenceTests(unittest.TestCase):
    def test_reviewer_sees_all_120_months_and_the_plotted_detail(self):
        record = SimpleNamespace(data={'columns': ['Month'], 'rows': [[i] for i in range(120)]},
                                 args={'spec': {'annotations': [{'text': 'Implied 1.2%'}]},
                                       'items': [{'label': 'Other expenses', 'value': 163}]},
                                 units='bp')
        text = report._text_table(record)
        self.assertIn('| 119 |', text)
        self.assertIn('Implied 1.2%', text)
        self.assertIn('Other expenses = 163 bp', text)

    def test_reviewer_receives_archived_passages_and_cited_proxy_sections(self):
        sources = [{'id': 'S4', 'primary_focus_excerpts': [{'text': 'annual tax effect'}]},
                   {'id': 'S5', 'source_tier': 'search_excerpt_unverified', 'data': {'excerpts': [{'text': 'rumor'}]}},
                   {'id': 'S6', 'data': {'excerpts': [{'text': 'uncited source'}]}}]
        proxy = {'doc_id': 'D6', 'sections': [{'key': 'ownership', 'text': 'x' * 12000 + 'Owner held 9.29%.'}]}
        material = SimpleNamespace(inputs=SimpleNamespace(records={'sources': sources}), dossier={'documents': [proxy]})
        text = report._review_evidence(material, 'Exposure [S4]. Owner at 9.29% [D6#ownership]. Also [S5].')
        self.assertIn('annual tax effect', text)
        self.assertIn('Owner held 9.29%', text)
        self.assertNotIn('rumor', text)
        self.assertNotIn('uncited source', text)
        self.assertLess(len(text), 2000)

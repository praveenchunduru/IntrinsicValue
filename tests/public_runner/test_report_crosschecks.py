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

    def test_same_rate_and_two_growth_cuts_retain_their_signs(self):
        cuts = ['Rates +0 point, growth after the forecast ' + change for change in
                ('0.5 points lower', '1 point lower', '1 point higher', '0.5 points higher')]
        keys = {'cases': cuts, 'CK': [{'vps': i} for i in range(len(cuts))]}
        rows, _, _ = report.case_rows(keys, {'Cases': {(i, 'E'): i + 12 for i in range(len(cuts))}})
        self.assertEqual([r for r in rows if r[1]],
                         [[case.replace('+0 point', 'as in the run'), f'{i + 12}.00'] for i, case in enumerate(cuts)])

    def test_market_deduction_is_named_by_its_own_facts(self):
        short = {'concept': 'us-gaap:CashCashEquivalentsAndShortTermInvestments', 'value': 13685e6}
        extra = {'concept': 'us-gaap:MarketableSecurities', 'value': 2910e6}
        cash = {'source': {'facts': [short, extra]}, 'value': 16595e6}
        self.assertEqual(sum(f['value'] for f in report._cash_facts(cash)), cash['value'])
        self.assertIn('marketable securities', report._cash_basis(cash))
        self.assertNotIn('marketable securities', report._cash_basis({'source': short}))
        self.assertNotIn('short-term investments', report._cash_basis({'source': extra}))
        self.assertNotIn('securities', report._cash_basis({}))

    def test_review_keeps_year_end_separate_from_observed_session(self):
        close = {'fiscal_year_end': '2022-12-31', 'close_date': '2022-12-30', 'value': 24.0}
        evidence = report._quote_observations({'prices': {'closes': {'2022': close}},
                                              'index_prices': {'closes': {'2022': {'value': 222}}}})
        self.assertEqual(evidence['prices']['closes']['2022'], close)
        self.assertIsNone(evidence['index_prices']['closes']['2022']['close_date'])

    def test_shared_filing_url_keeps_both_source_ids(self):
        url = 'https://www.sec.gov/example'
        docs = {'ticker': 'AAA', 'documents': [{'ticker': 'AAA', 'doc_id': 'D2', 'url': url, 'form': '10-Q'}]}
        sources = [{'id': 'S4', 'url': url, 'title': 'Interim filing'}]
        listed = [r for g in report.source_list(['D2', 'S4'], sources, docs) for r in g['items'] if r.get('url') == url]
        self.assertEqual(len(listed), 1)
        self.assertIn('D2, S4', listed[0]['text'])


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


class ReportBasisTests(unittest.TestCase):
    def test_only_matching_forecast_thresholds_are_accepted(self):
        from investmentideas import quality

        row = {'threshold': 'Gross margin below 65%', 'review_by': '2027-11-30', 'conditional_per_share_value': 42.25}
        inputs = SimpleNamespace(records={'valuation': {'monitoring': [
            row, dict(row, review_by='2027-02-31'), dict(row, conditional_per_share_value=float('nan'))]}})
        rows = report._monitoring_rows(inputs)
        self.assertEqual(rows, [['Gross margin below 65%', 'November 30, 2027', '42.25']])
        for column in range(3):
            printed = [list(rows[0])]
            table = {'number': 'F8', 'kind': 'monitoring', 'rows': printed}

            def issues():
                material = {'monitoring_table': report._monitoring_table(inputs, {'tables': [table]}),
                            'code_labels': [('F8 label', printed[0][0])]}
                return quality._code_text_issues(material, None)

            self.assertFalse(issues())
            printed[0][column] += '1'
            self.assertEqual(issues()[0]['severity'], 'major')

    def test_source_dates_use_the_document_role(self):
        rows = [
            ('annual_report', '10-K', 'KO', '2025-12-31'),
            ('proxy', 'DEF 14A', 'KO', '2026-04-29'),
            ('earnings_release', '8-K', 'KO', '2026-10-27'),
            ('peer_annual_report', '10-K', 'PEP', '2025-12-27')]
        dossier = {'ticker': 'KO', 'documents': [
            dict(doc_id='D' + str(n), role=role, ticker=ticker, form=form, period=period,
                 filing_date='2026-11-02', url='https://example.com/' + str(n))
            for n, (role, form, ticker, period) in enumerate(rows, 1)]}
        rendered = ' '.join(x['text'] for group in report.source_list([], [], dossier) for x in group['items'])
        self.assertIn('period ended 2025-12-31', rendered)
        self.assertNotIn('2026-04-29', rendered)
        self.assertIn('event date 2026-10-27', rendered)
        self.assertNotIn('2025-12-27', rendered)
        self.assertEqual(rendered.count('filed 2026-11-02'), 4)

    def test_market_shares_balance_sheet_and_dcf_have_distinct_dates_and_bases(self):
        def record(ticker):
            return {'figures': {'shares_outstanding': {'as_of': '2026-10-26'}, 'cash': {'as_of': '2026-10-02'},
                                'price': {'as_of': '2026-12-14'}},
                    'multiples': {'ev_to_operating_income': {'numerator': 431e9, 'value': 31.3}}}

        view = SimpleNamespace(num=lambda *path: {'value_to_price': .45, 'diluted_shares': 4.3e9}[path[-1]])
        text = report.market_line(SimpleNamespace(ticker='KO', v=view, peer=record, base_fy=2025, fy=str))
        self.assertIn('Outstanding shares on October 26, 2026 at the close on December 14, 2026', text)
        self.assertIn('balance sheet on October 2, 2026', text)
        self.assertIn('DCF basis. Diluted shares 4.3B', text)

    def test_review_keeps_checked_evidence_titles_and_traces_unknown_numbers(self):
        from unittest.mock import patch

        verified = SimpleNamespace(key='margin', available=True, subtitle='Quarterly figures',
                                   source='Interim results', facts=[{'id': 'q3', 'value': .334}])
        material = report.Material('.', {}, SimpleNamespace(dossier={}), SimpleNamespace(available=lambda: []), {}, {})
        info = {'placed': ['margin'], 'titles': [
            {'key': 'margin', 'ok': True, 'text': 'Margin was 33.4% versus 30.1%', 'facts': ['q3']}]}
        with patch.object(report, 'meta_line', return_value=''):
            entries = report.code_texts(material, info, None, [], [verified])
        self.assertNotIn('33.4%', entries[0][1])
        self.assertIn('30.1%', entries[0][1])
        self.assertIn(('source line of Exhibit {margin}', 'Interim results'), entries)
        verified.available = False
        with patch.object(report, 'meta_line', return_value=''):
            rejected = report.code_texts(material, info, None, [], [verified])
        self.assertIn('33.4%', rejected[0][1])

"""Code-written memo text checked line by line against the computed data (memo audits, 2026-11-27).

Four audits of the Alphabet, Coca-Cola, Microsoft and Walmart memos found labels on the
wrong basis, notes false for the company in front of them and source links broken by the
number formatter. Each test pins a general rule; saved runs named in
INTRINSICVALUE_SAVED_RUNS are re-rendered and checked against their own state.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import unittest

from investmentideas import evidence_tables, memo_style, pipeline

from tests.public_runner.test_stab_memo import saved_runs

URL = re.compile(r'https?://[^\s;,]+(?:[;,](?!\s)[^\s;,]*)*')


def rerender_tool():
    spec = importlib.util.spec_from_file_location('rerender', Path(__file__).resolve().parents[2] / 'tools' / 'rerender.py')
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def saved_state(folder):
    return json.loads((Path(folder) / 'state.json').read_text(encoding='utf-8-sig'))


class ProtectedTextTests(unittest.TestCase):
    def test_compact_leaves_web_addresses_accessions_and_timestamps_alone(self):
        text = ('https://www.sec.gov/Archives/edgar/data/1652044/000165204426000018/goog-20251231.htm; '
                'EDGAR Filing Documents for 0001628280-26-010047; retrieved 2026-11-27T09:16:58.543981+00:00; '
                'and $126,843,000,000 of cash')
        out = memo_style.compact(text, memo_style.Style('USD'))
        self.assertIn('https://www.sec.gov/Archives/edgar/data/1652044/000165204426000018/goog-20251231.htm', out)
        self.assertIn('0001628280-26-010047', out)
        self.assertIn('2026-11-27T09:16:58.543981+00:00', out)
        self.assertIn('$127B', out)

    def test_source_lines_print_the_stored_address_and_drop_a_false_disclaimer(self):
        source = {'id': 'S8', 'title': 'Damodaran US sector beta table; no issuer sector assigned',
                  'url': 'https://example.test/betas.html?id=1234567&x=1', 'retrieved_at': '2026-11-27T00:00:00Z',
                  'data': {'dataset': 'damodaran_us_sector_betas'}}
        result = {'discount_rate_calculation': {'provenance': {'unlevered_beta': {
            'sectors': [{'sector': 'Beverage (Soft)', 'weight': 1.0}], 'source_refs': ['S8']}}}}
        line = pipeline._source_line(source, plan={}, result=result)
        self.assertIn('https://example.test/betas.html?id=1234567&x=1', line)
        self.assertNotIn('no issuer sector assigned', line)
        self.assertIn('Beverage (Soft) at 100%', line)
        self.assertNotIn('no issuer sector assigned', pipeline._source_line(source, plan={}, result={}))


class SavedRunSourceTests(unittest.TestCase):
    """Every web address printed for a saved run equals the address stored for that source."""

    def test_printed_web_addresses_equal_the_stored_ones(self):
        runs = saved_runs()
        if not runs:
            self.skipTest('INTRINSICVALUE_SAVED_RUNS names no saved run')
        tool = rerender_tool()
        for folder in runs:
            state = saved_state(folder)
            stored = {source['id']: source.get('url') for source in state['sources']}
            for name, text in (('memo', tool.rerender(folder)), ('method notes', tool.method_notes(folder))):
                with self.subTest(run=Path(folder).name, file=name):
                    section = text.split('\n## Sources', 1)[1].split('\n## Run record', 1)[0].split('\n## Review', 1)[0]
                    lines = [line for line in section.split('\n') if line.startswith('- [S')]
                    self.assertTrue(lines)
                    for line in lines:
                        sid = re.match(r'- \[(S\d+)', line).group(1)
                        url = stored.get(sid)
                        if isinstance(url, str) and url.startswith('http'):
                            self.assertIn(f', {url}; retrieved', line)
                    for source in state['sources']:
                        title = str(source.get('title') or '')
                        if 'issuer' not in title:
                            # Titles are printed as stored apart from the unassigned-issuer disclaimer.
                            hit = [line for line in lines if line.startswith(f'- [{source["id"]}]') or
                                   line.startswith(f'- [{source["id"]} unverified]')]
                            for line in hit:
                                self.assertIn(title, line)
                    self.assertNotRegex(section, r'no issuer (?:sector|exposure) assigned')



class RuleTests(unittest.TestCase):
    def test_labels_distinguish_expense_ratios_from_flat_dollars(self):
        def words(**drivers):
            case={'overrides':{'operating_overrides':drivers},
                  'operating_forecast':{'earnings_mode':'gross_profit_less_expenses'}}
            return pipeline._case_words({'counterfactuals':{'ambiguous_label':case}},'ambiguous_label')
        line='selling_general_administrative'
        faster={'repair_parts':{'growth_rates':[.08,.055]}}
        self.assertIn('holding operating expense amounts at base levels',words(components=faster))
        for spec in ([.24,.21],{'year1':.24,'target':.21,'target_year':2},.24):
            text=words(components=faster,expense_shares={line:spec})
            self.assertIn('SG&A as a share of case revenue 24%',text)
            self.assertNotIn('holding operating expense',text)
        self.assertIn('currency units Y1 1,200.00',words(expenses={line:[1200,1340]}))

    def test_case_labels_come_from_the_saved_overrides(self):
        overrides = {'operating_overrides': {'components': {'membership_other_income': {
            'growth_rates': [0.12, 0.09, 0.07, 0.06, 0.05, 0.05, 0.04, 0.04, 0.035, 0.03]}}}}
        self.assertEqual(pipeline._override_words(overrides),
                         'Membership other income growth 12% in year 1, moving to 3% by year 10')
        self.assertEqual(pipeline._override_words({'growth_rates': [0.055] + [0.035] * 9}),
                         'Revenue growth 5.5% in year 1, then 3.5%')
        self.assertEqual(pipeline._override_words({'tax_rate': 0.226}), 'Tax rate 22.6% in every year')
        self.assertEqual(pipeline._override_words({'sales_to_capital': {'year1': 0.4, 'target': 0.65, 'target_year': 8}}),
                         'Sales-to-capital 0.40 in year 1, moving to 0.65 by year 8')
        result = {'counterfactuals': {'slower_fees': {'overrides': overrides}}}
        self.assertNotIn('fees', pipeline._case_words(result, 'slower_fees').lower())
        self.assertEqual(pipeline._case_words({}, None), 'not recorded')

    def test_periods_and_spans_are_named_by_their_length(self):
        self.assertEqual(pipeline._period_words({'start_date': '2026-01-01', 'end_date': '2026-09-30'}),
                         'the nine months to 2026-09-30')
        self.assertEqual(pipeline._period_words({'start_date': '2026-07-01', 'end_date': '2026-09-30'}),
                         'the three months to 2026-09-30')
        self.assertEqual(pipeline._period_words({'start_date': '2025-10-01', 'end_date': '2026-09-30'}),
                         'the twelve months to 2026-09-30')
        self.assertEqual(pipeline._compound_span('2021', '2025', 4), 'over the four years from FY2021 to FY2025')
        self.assertEqual(pipeline._ratio_text3(0.475), '0.475')
        self.assertEqual(pipeline._ratio_text3(0.6), '0.60')

    def test_the_opening_settlement_runs_the_way_the_bridge_does(self):
        style = memo_style.Style('USD')
        def result(net_debt, claims, assets, per_share):
            return {'scenarios': {'base': {'net_debt': net_debt, 'other_equity_claims': claims, 'nonoperating_assets': assets,
                                           'fixed_exit_return_at_market_price': {
                                               'opening_bridge_distribution_per_share': per_share}}}}
        cash = pipeline._opening_settlement(result(-78e9, 2.5e9, 68.7e9, 11.84), style)
        self.assertTrue(cash.startswith('net cash and non-operating investments, less other claims, are paid out'))
        debt = pipeline._opening_settlement(result(31.6e9, 2.1e9, 22.9e9, -2.52), style)
        self.assertTrue(debt.startswith('net debt and other claims exceed non-operating investments by $10.8B'))
        self.assertIn('$2.52 a share', debt)
        only = pipeline._opening_settlement(result(34e9, 13.3e9, 0, -5.91), style)
        self.assertTrue(only.startswith('net debt and other claims are added to the outlay'))

    def test_an_unmeasured_claim_is_never_nothing_to_deduct(self):
        rows = [['Less unfunded pension obligations, before tax', '0', "zero by assumption; no pension or postretirement "
                 "liability is tagged for the whole company on the date, and the filing's plan-level values were not read"],
                ['Less preferred stock', '0', 'assumption: no concept reported on the date; zero by assumption'],
                ['Plus non-operating investments', '0', 'none reported'],
                ['Less finance leases', '0', 'within net debt']]
        notes = pipeline._zero_line_notes(rows, {'additional_unidentified_claims_basis': 'assumed', 'additional_unidentified_claims': 0})
        text = ' '.join(notes)
        self.assertIn('Bridge lines with nothing to add or deduct: less finance leases (within net debt).', text)
        self.assertIn('Not measured: unfunded pension obligations, before tax.', text)
        self.assertIn('any unfunded amount would lower the value', text)
        self.assertIn('Zero by assumption, with no concept reported on the balance-sheet date: preferred stock and '
                      'non-operating investments', text)
        self.assertIn('any such investment would raise it', text)
        self.assertNotRegex(text, r'nothing to add or deduct[^.]*pension')

    def test_labels_take_the_filings_spelling_where_the_run_holds_it(self):
        text = "Sam's Club U.S. net sales grew; Walmart U.S. comparable sales rose."
        self.assertEqual(evidence_tables.filing_spelling('Grocery in Sams Club US', text), "Grocery in Sam's Club U.S.")
        self.assertEqual(evidence_tables.filing_spelling('Healthand Wellness in Walmart US', text),
                         'Health and Wellness in Walmart U.S.')
        self.assertEqual(evidence_tables.filing_spelling('Google Cloud', text), 'Google Cloud')

    def test_abbreviations_are_spelled_out_once_outside_table_headers(self):
        seen = set()
        text = '| Year | FCFF ($B) |\n|---|---:|\n| 1 | 2 |\n\nFCFF and ROIC rise; FCFF again.'
        out = pipeline._spell_out(text, seen)
        # Changed 2026-11-28 (memo audits): a table header is spelled out like any line.
        self.assertIn('| Year | FCFF (free cash flow to the firm) ($B) |', out)
        self.assertIn('FCFF and ROIC (return on invested capital) rise; FCFF again.', out)
        self.assertEqual(pipeline._spell_out('ROIC again', seen), 'ROIC again')
        self.assertEqual(pipeline._spell_out('a (reverse DCF) row', set()), 'a (reverse DCF) row')

    def test_sample_differences_are_named_from_their_structures(self):
        from investmentideas import consensus
        record = {'samples': [{'structure': {'earnings_mode': 'm', 'components': ['a', 'x1'], 'horizon': [10]}},
                              {'structure': {'earnings_mode': 'm', 'components': ['a', 'x2'], 'horizon': [10]}}]}
        words = consensus._structure_differences(record)
        self.assertEqual(words, 'the samples gave one revenue line different names (x1 and x2)')

    def test_a_copy_rendered_after_its_review_says_so(self):
        state = {'quality_status': 'reviewed_draft', 'review_history': [{
            'iteration': 1, 'manifest': {'memo_sha256': 'reviewed'}, 'review_model': 'r', 'author_model': 'a',
            'findings': [{'id': 'F1', 'severity': 'minor', 'issue': 'Gone.', 'current_excerpt': 'old words'},
                         {'id': 'F2', 'severity': 'minor', 'issue': 'Kept.', 'current_excerpt': 'kept words'}]}]}
        footer = pipeline._review_footer(state, 'the kept words stay', '')
        self.assertIn('as of the last review', footer)
        self.assertIn('the text one of them quotes has changed in this copy, which no review has read', footer)
        record = pipeline._review_record(state, 'the kept words stay', '')
        self.assertIn('Gone. (the text it quotes has changed in this copy, which no review has read)', record)
        self.assertIn('Kept. (its quoted text is still in this copy)', record)
        import hashlib
        same = hashlib.sha256('same'.encode()).hexdigest()
        state['review_history'][0]['manifest']['memo_sha256'] = same
        self.assertIn('two minor findings remain open', pipeline._review_footer(state, 'same', ''))


FORBIDDEN = ('Convention rows', 'convention rows', 'parallel shift', 'reported-input snapshot', 'Rate method:', '(split)',
             '| Member |', 'steady-state years', 'no glide', 'the S&P 500 row', 'Best reported figure', 'year to date',
             'no issuer sector assigned', 'no issuer exposure assigned', 'The same method values', 'base method',
             'Exhibit 25:', 'selected cash and investments less debt', 'debt less selected cash and investments')


class SavedRunRuleTests(unittest.TestCase):
    """The rules above hold in every saved run named in INTRINSICVALUE_SAVED_RUNS."""

    def test_saved_runs_hold_the_audit_rules(self):
        runs = saved_runs()
        if not runs:
            self.skipTest('INTRINSICVALUE_SAVED_RUNS names no saved run')
        tool = rerender_tool()
        for folder in runs:
            state = saved_state(folder)
            memo, notes = tool.rerender(folder), tool.method_notes(folder)
            result = state.get('valuation') or {}
            with self.subTest(run=Path(folder).name):
                computed = memo.split('\n## 1.')[0] + memo[memo.find('\n## Appendix A'):] if '\n## Appendix A' in memo else memo
                for phrase in FORBIDDEN:
                    self.assertNotIn(phrase, computed + notes)
                reverse = pipeline._reverse_growth(result)
                if reverse and len(reverse[0]) == 1:
                    rate = memo_style.pct(reverse[0][0])
                    first = next(line for line in memo.split('\n') if line.startswith('| Revenue growth, one constant rate'))
                    self.assertIn(f'{rate} a year', first)
                self.assertNotRegex(computed, r'nothing to add or deduct[^\n]*not read')
                claims = (state.get('plan') or {}).get('other_claims_bridge') or {}
                table = next((source['data']['financial_context_table'] for source in state['sources']
                              if isinstance(source.get('data'), dict) and source['data'].get('financial_context_table')), [])
                anchor = ((result.get('discounting') or {}).get('timing') or {}).get('anchor_date')
                later = [row for row in table if 'FinanceLease' in str(row.get('concept')) and not row.get('dimensions')
                         and str(row.get('instant') or '') > str(anchor or '9999') and row.get('status') == 'reported']
                if claims.get('finance_lease_claim') and not claims.get('finance_leases_included_in_net_debt') and later \
                        and '| Balance-sheet date |' in memo:
                    self.assertIn('Later balance: finance leases on', memo)
                for name in (result.get('counterfactuals') or {}):
                    self.assertNotIn(f'| {pipeline._plain(name)} |', memo)
                samples = {pipeline._sample_of_stage(key) for key in state.get('stages') or {}} - {None}
                if len(samples) > 1 and not (result.get('forecast_consensus') or state.get('plan_consensus')):
                    self.assertIn('This run wrote', memo)
                    self.assertNotIn('record of those samples is not available', memo + notes)


if __name__ == '__main__':
    unittest.main()

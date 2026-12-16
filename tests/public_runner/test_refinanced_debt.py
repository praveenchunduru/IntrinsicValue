"""Annual total debt must independently corroborate refinancing disclosures."""
import unittest

from investmentideas.inputs import canonical_reported_inputs
from investmentideas.primary_debt import classify_primary_debt
from investmentideas.research import html_to_text, inline_facts
from tests.public_runner.test_inputs import fact, sources


SUMMARY = '''<table>
<tr><th>Year ended September 26,</th><th colspan="2">2026</th><th colspan="2">2025</th></tr>
<tr><td>(In thousands, except per share amounts)</td></tr>
<tr><td>Selected balance sheet data</td></tr>
<tr><td>Total debt ($)</td><td colspan="2">5,123</td><td colspan="2">4,321</td></tr>
</table>'''
NOTE = '''<p>The Company may issue commercial paper notes (the “Notes”).
The Notes issued under the Program were included in “Long-term debt” on the accompanying
Consolidated Balance Sheet as of September 26, 2026 and 2025, as the Company has the
ability and intent to refinance these Notes on a long-term basis.</p>'''
DOCUMENT = '''<ix:header><xbrli:context id="now"><xbrli:entity>
<xbrli:identifier>320193</xbrli:identifier></xbrli:entity>
<xbrli:period><xbrli:instant>2026-09-26</xbrli:instant></xbrli:period></xbrli:context>
<xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
</ix:header><table><tr><td>Long-term debt</td>
<td><ix:nonFraction name="us-gaap:LongTermDebtNoncurrent" contextRef="now" unitRef="usd"
scale="3">5,123</ix:nonFraction></td></tr></table>''' + SUMMARY + NOTE


def classify(document):
    return classify_primary_debt(document, inline_facts(document), anchor='2026-09-26')


def primary_sources():
    records = sources()
    data = records[0]['data']
    data['inline_facts'] = [item for item in data['inline_facts'] if item['concept'] not in
                            ('us-gaap:CommercialPaper', 'us-gaap:LongTermDebtCurrent', 'us-gaap:LongTermDebtNoncurrent')]
    data['inline_facts'].extend(inline_facts(DOCUMENT))
    scope = classify(DOCUMENT)
    data.update(reported_input_classifications=scope['classifications'], excerpts=scope['excerpts'])
    return records


class RefinancedDebtTests(unittest.TestCase):
    def test_annual_total_counted_once_with_both_source_excerpts(self):
        records = primary_sources()
        excerpts = records[0]['data']['excerpts']
        self.assertEqual(len(excerpts), 2)
        for excerpt in excerpts:
            self.assertEqual(excerpt['text'], html_to_text(DOCUMENT)[excerpt['start_char']:excerpt['end_char']])
            self.assertEqual(excerpt['text'], html_to_text(DOCUMENT[excerpt['raw_start_char']:excerpt['raw_end_char']]))
        bridge = canonical_reported_inputs(records)['net_debt_bridge']
        self.assertEqual(bridge['debt'], 5123000)
        self.assertEqual(set(bridge['debt_components']), {'financial_debt'})
        evidence = bridge['debt_components']['financial_debt']['classification_evidence']
        self.assertEqual(evidence['source_excerpt'], excerpts[0]['text'])
        self.assertEqual(evidence['refinancing_excerpt'], excerpts[1]['text'])

    def test_ambiguous_or_unmatched_evidence_is_insufficient(self):
        for old, new in ((SUMMARY, ''), (SUMMARY, SUMMARY * 2), (NOTE, ''), (NOTE, NOTE * 2),
                         ('Total debt ($)', 'Total long-term debt ($)'), ('thousands', 'millions'),
                         ('>5,123</td>', '>5,120</td>'), ('>2026</th>', '>2025</th>'),
                         ('>5,123</td>', '>5,123 67</td>'),
                         (SUMMARY, SUMMARY + '<table><tr><td>Total debt</td><td>6000</td></tr></table>'),
                         ('September 26, 2026', 'September 26, 2025'),
                         ('Year ended September 26', 'Year ended September 25'),
                         ('colspan="2">5,123', 'colspan="1">5,123'),
                         ('were included', 'were not included'), ('ability and intent', 'intent'),
                         ('iso4217:USD', 'iso4217:CAD')):
            with self.subTest(replacement=new[:35]):
                self.assertEqual(classify(DOCUMENT.replace(old, new))['classifications'], {})

    def test_input_adapter_rejects_detached_evidence_or_other_financing(self):
        for index in (0, 1):
            records = primary_sources()
            records[0]['data']['excerpts'].pop(index)
            self.assertNotIn('net_debt', canonical_reported_inputs(records)['actuals'])
        for concept in ('LongTermDebtCurrent', 'CommercialPaper', 'ShortTermBorrowings', 'LineOfCredit'):
            records = primary_sources()
            records[0]['data']['inline_facts'].append(fact('us-gaap:' + concept, 500000))
            with self.subTest(concept=concept):
                self.assertNotIn('net_debt', canonical_reported_inputs(records)['actuals'])

    def test_rejects_limited_scope_at_collection_and_archived_replay(self):
        heading = 'Selected balance sheet data'
        for old, new in (
                (heading, heading + ' (excludes $3 million of current bank debt)'),
                (heading, heading + ' for our U.S. operations only'),
                (heading, 'International segment — ' + heading),
                (heading, heading + '</td></tr><tr><td>Excluding short-term borrowings'),
                ('4,321</td>', '4,321</td></tr><tr><td>Current bank debt is excluded.</td>'),
                ('long-term basis.', 'long-term basis. This excludes our bank debt.')):
            with self.subTest(scope=new):
                document = DOCUMENT.replace(old, new)
                self.assertFalse(classify(document)['classifications'])
                # Replaying previously classified excerpts must apply the same scope test.
                records = primary_sources()
                data = records[0]['data']
                declaration = data['reported_input_classifications']['financial_debt_total']
                for i, key in enumerate(('source_excerpt', 'refinancing_excerpt')):
                    text = html_to_text((SUMMARY, NOTE)[i].replace(old, new))
                    data['excerpts'][i]['text'] = declaration[key] = text
                self.assertNotIn('net_debt', canonical_reported_inputs(records)['actuals'])

    def test_scope_allows_full_balance_sheet_and_cash_flow_heading(self):
        document = DOCUMENT.replace('Selected balance sheet data',
                                    'SELECT BALANCE SHEET AND CASH FLOW RELATED DATA:')
        self.assertIn('financial_debt_total', classify(document)['classifications'])

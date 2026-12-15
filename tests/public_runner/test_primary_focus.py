"""Exact, bounded archive passages for primary R&D and tax evidence."""
import hashlib
import unittest

from investmentideas.research import (
    MAX_DOCUMENT_BYTES,
    archive_focus_excerpts,
    html_to_text,
)


def paragraph(value):
    return '<p>' + value + '</p>'


class PrimaryFocusTests(unittest.TestCase):
    def test_recurring_tax_impact_can_be_separate_from_the_dollar_claim(self):
        for number in ('3.8%', '3.8 percentage points'):
            doc = paragraph('The potential tax and interest liability could exceed $3 billion before any appeal.')
            doc += paragraph('Other material. ' * 170)
            doc += paragraph('Applying the disputed method in future years would increase '
                             'the effective tax rate by approximately ' + number + '.')
            excerpts = archive_focus_excerpts(doc)
            self.assert_exact(doc, excerpts)
            self.assertTrue(any('$3 billion' in e['text'] for e in excerpts))
            self.assertTrue(any(number in e['text'] and 'annual tax rate impact' in e['label'] for e in excerpts))

    def test_quantified_contingencies_and_cash_effects_survive_a_generic_risk_mention(self):
        doc = paragraph('A potential tax and interest liability may result from this dispute. '
                        'The company holds $900 million of cash and equivalents.')
        doc += paragraph('Other material. ' * 170)
        doc += paragraph('The company estimates its additional tax and interest liability could be '
                         'approximately $3 billion. The stated estimate is subject to appeal.')
        doc += paragraph('Upon approval of the transaction we will deconsolidate the business '
                         'and retain a 30% stake in the operation.')
        doc += paragraph('The company recorded other operating charges of $532 million. '
                         'These charges consisted of impairments of acquired brands.')
        doc += '<h2>Cash Flows from Operating Activities</h2>'
        doc += paragraph('The largest change reflects a final milestone payment for a former acquisition.')
        excerpts = archive_focus_excerpts(doc)
        self.assert_exact(doc, excerpts)
        text = ' '.join(e['text'] for e in excerpts)
        self.assertNotIn('$900 million', text)
        for claim in ('$3 billion', 'retain a 30% stake', 'impairments of acquired brands', 'final milestone payment'):
            self.assertIn(claim, text)
        self.assertTrue(any('change in consolidation scope' in e['label'] for e in excerpts))
        self.assertTrue(any('contingent income tax exposure' in e['label'] for e in excerpts))

    def assert_exact(self, document, excerpts):
        cleaned = html_to_text(document)
        self.assertLessEqual(sum(len(e['text']) for e in excerpts), 6000)
        for excerpt in excerpts:
            self.assertGreater(excerpt['end_char'], excerpt['start_char'])
            self.assertEqual(excerpt['text'], cleaned[excerpt['start_char']:excerpt['end_char']])
            self.assertEqual(excerpt['text_sha256'], hashlib.sha256(excerpt['text'].encode()).hexdigest())
            self.assertEqual(excerpt['cleaned_text_sha256'], hashlib.sha256(cleaned.encode()).hexdigest())
            self.assertEqual(excerpt['raw_decoded_text_sha256'], hashlib.sha256(document.encode()).hexdigest())
            self.assertEqual(excerpt['offset_basis'], 'html_to_text(document) Unicode character offsets')

    def test_unicode_exact_offsets_and_hashes_use_cleaned_text(self):
        document = '<html><head><title>Do not retain</title></head><body>'
        document += paragraph('Préface &amp; explanation with a nonbreaking&nbsp;space.')
        document += '<h2>Research &amp; Development</h2>'
        document += paragraph('Research and development expense increased primarily due to higher infrastructure costs and headcount-related expenses.')
        document += '</body></html>'
        excerpts = archive_focus_excerpts(document)
        self.assertEqual(len(excerpts), 1)
        self.assertTrue(excerpts[0]['text'].startswith('Research & Development\n'))
        self.assertNotIn('Do not retain', excerpts[0]['text'])
        self.assert_exact(document, excerpts)

    def test_repeated_heading_includes_mda_cost_drivers(self):
        document = '<h1>Contents</h1><div>Research and Development</div><div>8</div>'
        document += paragraph('contents padding ' * 200)
        document += '<h2>Research and Development</h2>'
        document += paragraph('The company develops new products and services to maintain its position in rapidly changing competitive markets.')
        document += paragraph('business detail ' * 200)
        document += '<h1>Management’s Discussion and Analysis</h1><h2>Research and Development</h2>'
        driver = ('R&D expense increased during the year primarily due to higher infrastructure-related costs, '
                  'including investments in artificial intelligence, and headcount-related expenses.')
        document += paragraph(driver)
        excerpts = archive_focus_excerpts(document)
        self.assertTrue(any(driver in e['text'] for e in excerpts))
        self.assertFalse(any(e['start_char'] == html_to_text(document).index('Research and Development') for e in excerpts))
        self.assert_exact(document, excerpts)

    def test_tax_note_covers_narrative_after_repeated_contents_heading(self):
        document = '<h1>Contents</h1><div>Income Taxes</div><div>44</div>'
        document += paragraph('contents padding ' * 200)
        document += '<h2>Note 12 — Income Taxes</h2>'
        document += paragraph('The company appealed the decision and continued the legal process before the final judgment was issued. ' * 9)
        charge = 'The final judgment resulted in a one-time income tax charge related to the disputed historical treatment.'
        document += paragraph(charge)
        excerpts = archive_focus_excerpts(document)
        self.assertEqual(len(excerpts), 1)
        self.assertIn(charge, excerpts[0]['text'])
        self.assertIn('income-tax note disclosures', excerpts[0]['label'])
        self.assert_exact(document, excerpts)

    def test_total_bound_and_no_overlapping_duplicate_windows(self):
        document = ''
        for heading, sentence in [
            ('Research and Development', 'R&D expense increased primarily due to headcount and higher costs in the research organization. '),
            ('Research and Development Expenses', 'Research and development expenses decreased due to lower costs and reduced spending in the period. '),
            ('Provision for Income Taxes', 'The effective tax rate increased primarily due to changes in geographic earnings and the valuation allowance. '),
            ('Note 7: Income Taxes', 'The company recorded a one-time tax charge after completing the relevant assessment and reviewing the available evidence. '),
        ]:
            document += '<h2>' + heading + '</h2>' + paragraph(sentence * 30)
        excerpts = archive_focus_excerpts(document)
        self.assertEqual(sum(len(e['text']) for e in excerpts), 6000)
        self.assertEqual(len(excerpts), 4)
        for first, second in zip(excerpts, excerpts[1:]):
            self.assertLessEqual(first['end_char'], second['start_char'])
        self.assert_exact(document, excerpts)

    def test_overlapping_rd_and_tax_windows_merge_with_both_labels(self):
        document = '<h2>Research and Development</h2>'
        document += paragraph('R&D expense increased primarily due to higher infrastructure costs and headcount-related expenses in the period.')
        document += '<h2>Provision for Income Taxes</h2>'
        document += paragraph('The effective tax rate increased primarily due to changes in geographic earnings and the valuation allowance.')
        excerpts = archive_focus_excerpts(document)
        self.assertEqual(len(excerpts), 1)
        self.assertIn('research and development cost drivers', excerpts[0]['label'])
        self.assertIn('income-tax provision and rate drivers', excerpts[0]['label'])
        self.assert_exact(document, excerpts)

    def test_unrelated_documents_and_contents_only_have_no_invented_evidence(self):
        self.assertEqual(archive_focus_excerpts('<p>Ordinary operating results without selected disclosure headings.</p>'), [])
        self.assertEqual(archive_focus_excerpts('<h1>Contents</h1><div>Research and Development</div><div>12</div><div>Income Taxes</div><div>43</div>'), [])
        self.assertEqual(archive_focus_excerpts(''), [])

    def test_punctuation_free_audit_input_is_not_a_prose_disclosure(self):
        document = '<h2>Income Taxes</h2>' + paragraph('a ' * 800)
        self.assertEqual(archive_focus_excerpts(document), [])

    def test_heading_split_across_html_blocks_keeps_original_offsets(self):
        sentence = 'The effective tax rate increased primarily due to a valuation allowance during the year.'
        document = '<h2>Note 12 — Income<br>Taxes</h2>' + paragraph(sentence)
        excerpts = archive_focus_excerpts(document)
        self.assertEqual(len(excerpts), 1)
        self.assertTrue(excerpts[0]['text'].startswith('Note 12 — Income\nTaxes\n'))
        self.assert_exact(document, excerpts)

    def test_large_repeated_punctuation_free_sections_do_not_create_disclosures(self):
        # Repeated headers and long word runs formerly forced the prose regex
        # to rescan overlapping partitions for each absent sentence ending.
        section = '<h2>Income Taxes</h2>' + paragraph('a ' * 800)
        document = section * 1000
        self.assertLess(len(document.encode()), MAX_DOCUMENT_BYTES)
        self.assertEqual(archive_focus_excerpts(document), [])

    def test_prose_word_runs_reject_tables_and_do_not_cross_lines(self):
        for text in ('one two three four five six seven.',
                     'one two three four\nfive six seven eight.',
                     'one 10 two 20 three 30 four 40 five 50 six 60 seven 70 eight 80.'):
            with self.subTest(text=text):
                self.assertEqual(archive_focus_excerpts('<h2>Income Taxes</h2>' + paragraph(text)), [])
        document = '<h2>Income Taxes</h2>' + paragraph(
            "The company's current-year tax provision reflects higher earnings and a valuation allowance.")
        excerpts = archive_focus_excerpts(document)
        self.assertEqual(len(excerpts), 1)
        self.assert_exact(document, excerpts)

    def test_invalid_or_oversize_archives_are_rejected(self):
        with self.assertRaises(ValueError):
            archive_focus_excerpts(None)
        with self.assertRaises(ValueError):
            archive_focus_excerpts('é' * (MAX_DOCUMENT_BYTES // 2 + 1))


if __name__ == '__main__':
    unittest.main()

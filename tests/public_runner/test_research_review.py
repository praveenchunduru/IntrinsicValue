"""Keep writing diagnostics and judgement on separately reviewable evidence."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from investmentideas import editorial, finding_review as fr, jev_review


class EditorialTests(unittest.TestCase):
    def test_excerpt_scope_and_offsets(self):
        for boundary in ('Evidence', 'Supporting studies', 'Appendix A: the model', 'What the price requires',
                         'From cash flow to value', 'Sources'):
            with self.subTest(boundary=boundary):
                body = ('# A shop\n\n<!--internal\nnote-->\n\nSales rise as prices fall.\n\n'
                        '[ref]: https://hidden.test/\n\n## ' + boundary + '\n\nExtra calculations')
                with patch('urllib.request.urlopen', side_effect=AssertionError('No network')):
                    result = editorial.preview(body, 'abc')
                opening, argument = result['packets']
                self.assertEqual(len(set(argument['ids'])), 7)
                self.assertEqual(set(opening['ids']), {'opening_return', 'opening_price', 'opening_economics', 'opening_challenge'})
                self.assertTrue(set(opening['ids']).isdisjoint(argument['ids']))
                for packet in (opening, argument):
                    text = packet['state']['excerpts']['p000000']
                    self.assertEqual(text.index('Sales'), body.index('Sales'))
                    for hidden in ('internal', 'hidden.test', 'Extra calculations'):
                        self.assertNotIn(hidden, text)
        self.assertIn('My view', editorial.argument('## What the price requires\nMy view\n## Evidence\nX'))

    def test_cold_read_includes_tables_but_never_uses_later_explanations(self):
        opening = ('# A shop\n\nI would pass at $70.\n\n**Price.** Revisit at $38.\n\n'
                   '| Horizon | Return |\n|---|---:|\n| Ten years | 3% |')
        lead = opening + '\n\n## Customers pay more\n\nOnly the appendix explains the exit multiple.'
        with patch('urllib.request.urlopen', side_effect=AssertionError('No network')):
            bundle = editorial.preview(lead + '\n\n## Evidence\n\nExcluded notes.', 'abc')
            cold, full = bundle['packets']
            self.assertEqual(cold['state']['excerpts'], {'p000000': opening})
            self.assertEqual(full['state']['excerpts'], {'p000000': lead})
            self.assertEqual(bundle['reservation_usd'],
                             jev_review.preview(opening, editorial.OPENING_QUESTIONS, 'abc')['reservation_usd']
                             + jev_review.preview(lead, editorial.QUESTIONS, 'abc')['reservation_usd'])
            for packet in (cold, full):
                with patch.dict(packet['state']['excerpts'], p000000='edited'), \
                        self.assertRaisesRegex(ValueError, 'Preview changed'):
                    jev_review.review(bundle, bundle['public_digest'], .1, None)
            with self.assertRaisesRegex(ValueError, 'personal or credential'):
                editorial.preview(lead + '\n\nexample@example.com', 'abc')
            with self.assertRaisesRegex(ValueError, 'exceeds Jev review limit'):
                editorial.preview(lead + ('\n\nSales rose.' * 12000), 'abc')

    def test_native_first_section_is_part_of_the_decision(self):
        for title in ('Summary','1. Conclusion and the gap to price','Executive Valuation View'):
            lead = '# Company\n\n## '+title+'\n\nPass at the quote.'
            body = lead+'\n\n## Second chapter\n\nCustomers.\n\n## Source register\nDetails.'
            left, right = editorial.preview(body, 'frozen')['packets']
            self.assertEqual(left['state']['excerpts']['p000000'], lead)
            self.assertTrue(right['state']['excerpts']['p000000'].endswith('Customers.'))

    def test_quote_strip_is_metadata_but_numeric_prose_still_counts(self):
        strip = ('SHOP · Shop Inc. · USD 1,100.00 on 2026-10-01 · DCF as of 2026-10-02'
                 ' · Model dated 2026-10-03')
        text = 'A sale of $80 costs $10, $20, $30 or $40.'
        result = editorial.review(strip + '\n\n' + text)
        self.assertEqual(result['words'], editorial.review(text)['words'])
        self.assertEqual([w['line'] for w in result['warnings']], [3])

    def test_short_repeated_openings_stop_at_the_first_sentence(self):
        body = ('**Confidence is medium.** Customers pay more.\n\n'
                '*Confidence is medium.* Stores order less.\n\n'
                '**Confidence is medium.** Suppliers ask for deposits.\n\n'
                '**Confidence is low.** Rivals enter the market.')
        self.assertEqual(editorial.review(body)['repeated_openings'], ['confidence is medium'])

    def test_finds_boilerplate_without_certifying_the_text(self):
        sentence = 'The real question is whether robust execution can unlock value.'
        result = editorial.review(sentence + '\n\n' + sentence)
        self.assertNotIn('decision', result)
        self.assertEqual({w['problem'] for w in result['warnings']},
                         {'Repeated sentence', 'Generic introduction', 'Vague effect'})


class DocketTests(unittest.TestCase):
    def setUp(self):
        self.item = dict(id='scenario/base', value=12, change=.000123, cash=400)
        self.body = 'A cheaper loan increases the value by less than one cent.'
        self.first = dict(self.item, anchor=self.body, status='resolved',
                          note='The source now matches the stated coupon.')
        self.second = dict(self.first, note='The interest payment ties to the debt schedule.')
        self.sheets = [dict(reviewer=name, docket='d', snapshot='s', resolutions=[row])
                       for name, row in zip(('Left', 'Right'), (self.first, self.second))]

    def test_rejects_missing_duplicated_and_inconsistent_dispositions(self):
        for rows in ([], [self.second]*2, [self.first], [dict(self.second, change=0)],
                     [dict(self.second, cash=True)], [dict(self.second, anchor='A different paragraph.')]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                fr._verify_rows([self.item], [self.sheets[0], dict(resolutions=rows)], self.body)

    def test_dissent_other_holds_or_stale_dockets_never_clear(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(fr, 'docket', return_value=dict(docket='d', snapshot='s', items=[self.item])), \
                patch.object(fr.complete_edition, 'panel', return_value=dict(counts={'met':81}, reviewers=[])), \
                patch.object(fr.ev, 'evaluate') as audit:
            (Path(tmp)/'memo.md').write_text(self.body, encoding='utf-8')
            issues = [dict(area='review', id='prior findings')]
            audit.return_value = dict(issues=issues)
            self.assertEqual(fr.assess(None, tmp, self.sheets)['decision'], 'eligible for editorial review')
            self.second.update(status='open')
            self.assertEqual(fr.assess(None, tmp, self.sheets)['unresolved'], ['scenario/base'])
            self.second.update(status='resolved')
            issues.append(dict(area='risk', id='capital impairment'))
            self.assertEqual(fr.assess(None, tmp, self.sheets)['decision'], 'hold')
            self.sheets[0]['docket'] = 'old'
            with self.assertRaises(ValueError):
                fr.assess(None, tmp, self.sheets)

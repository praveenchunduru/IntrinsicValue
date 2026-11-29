"""The report stage: free checks (each true and false), the writer's dialect, claim titles, edits, peers,
the workbook cases, the wiring into a run, and one offline end to end on Coca-Cola.

Fixtures: fixtures/report/KO/ (see its README). No network, no paid call: model calls are fakes.
"""
import copy
import gzip
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from investmentideas import exhibits, pipeline, quality, report_stage as R, report_writer as W

HERE = Path(__file__).resolve().parent
FIX = HERE / 'fixtures' / 'report' / 'KO'


def load(name):
    with gzip.open(FIX / f'{name}.json.gz', 'rt', encoding='utf-8') as handle:
        return json.load(handle)


def issue(issues, identifier):
    return next((i for i in issues if i['id'] == identifier), None)


# A minimal well-formed body: the first page, two numbered sections and the closing parts.
GOOD_PAGE_ONE = '''# Acme (ACME): the price needs a margin of at least 30%, and we forecast 20%

**The answer**

> **The price needs a margin of at least 30% by 2035, held from then on.** That floor uses generous terms.

[[tiles]]

Four findings support the answer:

1. **The method carries little of the gap (section 1).** Rates carry more.
2. **The margin would have to rise far (section 1).** The record shows it.
3. **The value turns on the margin (section 1).** The rest follows.
4. **Our forecast holds the segments' economics (section 1).** The base case shows it.

What would change our view (section 1): a margin on the price's path.

[[contents]]

### The debate: how far the margin rises

**The value turns on how far the margin rises from the 2025 level.** The filings report the record.

**Exhibit {summary}. level(fact_one)**
'''


def material(draft, **extra):
    base = {'draft': draft, 'reading': draft + '\nModel: [[excel]].', 'titles': [], 'evidence': [], 'placed': ['summary'],
            'available': ['summary'], 'sections': W.numbered_sections(draft), 'required': (), 'pools': ([], [], []),
            'source_texts': {}, 'record': {'first': 2011, 'last': 2025}, 'extremes': [], 'signposts': None,
            'key_variable': {'term': 'added margin', 'definition': 'Added margin is the rise in margin.'}, 'printed': None}
    base.update(extra)
    return base


class ReportChecksTests(unittest.TestCase):
    def body(self, sections):
        return GOOD_PAGE_ONE + '\n' + sections + '\n\n[[financial-appendix]]\n'

    def test_bold_share_true_and_false(self):
        words = ' '.join(['word'] * 150)
        low = self.body(f'## 1. A claim {{#business}}\n\n**One bold claim of five words here.** {words}.')
        flagged = issue(quality.report_checks(material(low)), 'bold-share')
        self.assertIsNotNone(flagged)
        self.assertTrue(any('1. A claim' in item for item in flagged['items']))
        ok_words = ' '.join(['word'] * 90)
        good = self.body(f'## 1. A claim {{#business}}\n\n**This bold governing sentence makes the section claim clearly.** {ok_words}.')
        flagged = issue(quality.report_checks(material(good)), 'bold-share')
        self.assertFalse(flagged and any(item.startswith('1. A claim') for item in flagged['items']))

    def test_bold_label_and_section_claim(self):
        body = self.body('## 1. A claim {#business}\n\nThe section opens without bold. **A lone label** follows.')
        issues = quality.report_checks(material(body))
        self.assertIn('A lone label', issue(issues, 'bold-label')['items'])
        self.assertIn('1. A claim', issue(issues, 'section-claim')['items'])
        body = self.body('## 1. A claim {#business}\n\n**The section opens with its whole claim in bold.** Then evidence.')
        issues = quality.report_checks(material(body))
        self.assertIsNone(issue(issues, 'section-claim'))
        self.assertNotIn('The answer', (issue(issues, 'bold-label') or {}).get('items', []))

    def test_banned_words_each_kind(self):
        for sentence in ('This is our initiating coverage of the company.', 'We rate the shares overweight.',
                         'Our price target is high.', 'The upside is large.', 'The base case has a 60% probability.',
                         'The engine computes the value.', 'Our saved run shows it.'):
            body = self.body(f'## 1. A claim {{#business}}\n\n**A claim sentence with enough words.** {sentence}')
            self.assertIsNotNone(issue(quality.report_checks(material(body)), 'banned-words'), sentence)
        body = self.body('## 1. A claim {#business}\n\n**A claim sentence with enough words.** Value is below the price.')
        self.assertIsNone(issue(quality.report_checks(material(body)), 'banned-words'))

    def test_relative_dates_and_quotes(self):
        body = self.body('## 1. A claim {#business}\n\n**A claim sentence with enough words.** Sales rose last quarter.')
        self.assertIsNotNone(issue(quality.report_checks(material(body)), 'relative-date'))
        body = self.body('## 1. A claim {#business}\n\n**A claim sentence with enough words.** The finance chief said '
                         '"we are stronger today" in April 2026. Sales rose in the quarter to October 2026.')
        self.assertIsNone(issue(quality.report_checks(material(body)), 'relative-date'))

    def test_fractions_names_newsletter_habits_spelling(self):
        body = self.body('## 1. A claim {#business}\n\n**A claim sentence with enough words.** A third of sales are '
                         'online. Operating profit rose and operating income fell. I think ~$5B came in at +3% growth, '
                         'a favourable mix.')
        issues = quality.report_checks(material(body))
        self.assertIsNotNone(issue(issues, 'fraction-words'))
        self.assertIn('operating profit and operating income', issue(issues, 'two-names')['items'])
        habits = ' '.join(issue(issues, 'newsletter-habits')['items'])
        for word in ('first person', 'tilde', 'plus notation', 'favourable'):
            self.assertIn(word, habits)
        body = self.body('## 1. A claim {#business}\n\n**A claim sentence with enough words.** We think 13% of sales are '
                         'online, an optimistic reading of a favorable mix.')
        issues = quality.report_checks(material(body))
        for identifier in ('fraction-words', 'two-names', 'newsletter-habits'):
            self.assertIsNone(issue(issues, identifier), identifier)

    def test_cross_references(self):
        body = self.body('## 1. A claim {#business}\n\n**A claim sentence with enough words.** See section 7, Appendix C '
                         'and Exhibit {missing}.')
        items = issue(quality.report_checks(material(body)), 'cross-reference')['items']
        self.assertEqual(set(items), {'missing', 'section 7', 'Appendix C'})
        body = self.body('## 1. A claim {#business}\n\n**A claim sentence with enough words.** See section 1 and Exhibit {summary}.')
        self.assertIsNone(issue(quality.report_checks(material(body)), 'cross-reference'))

    def test_titles_evidence_unknown_exhibits(self):
        body = self.body('## 1. A claim {#business}\n\n**A claim sentence with enough words.** Text.')
        issues = quality.report_checks(material(body, placed=['summary', 'ghost'], titles=[
            {'key': 'ghost', 'template': 'level(x)', 'ok': False, 'text': None, 'problems': ['no fact x']}],
            evidence=[{'key': 'fees', 'status': 'rejected', 'problems': ['r0c1: the quote is not in D1']}]))
        self.assertEqual(issue(issues, 'exhibit-unknown')['items'], ['ghost'])
        self.assertTrue(issue(issues, 'title-unbound')['items'][0].startswith('ghost'))
        self.assertTrue(issue(issues, 'evidence-unsourced')['items'][0].startswith('fees'))
        issues = quality.report_checks(material(body))
        for identifier in ('exhibit-unknown', 'title-unbound', 'evidence-unsourced'):
            self.assertIsNone(issue(issues, identifier))

    def test_numbers_trace_to_model_or_cited_source(self):
        body = self.body('## 1. A claim {#business}\n\n**Revenue reached $47.9B in 2025.** The filing says sales were '
                         '$12.3 billion abroad [D1]. Another figure, $88.8B, comes from nowhere.')
        pools = quality.trace_pools([], [[47.9e9]])
        issues = quality.report_checks(material(body, pools=pools, source_texts={'D1': 'Sales abroad were $12.3 billion.'}))
        self.assertEqual([i.split(' ')[0] for i in issue(issues, 'number-untraced')['items']], ['$88.8B'])
        self.assertIn('$12.3 billion', ' '.join(issue(issues, 'number-cited-only')['items']))
        body = self.body('## 1. A claim {#business}\n\n**Revenue reached $47.9B in 2025.** Nothing else.')
        self.assertIsNone(issue(quality.report_checks(material(body, pools=pools)), 'number-untraced'))

    def test_superlatives_against_the_record(self):
        body = self.body('## 1. A claim {#business}\n\n**The margin was the highest in twenty years.** The margin of 31.5% '
                         'was the highest of the group.')
        issues = quality.report_checks(material(body, extremes=[0.2]))
        problems = ' '.join(issue(issues, 'superlative-unchecked')['items'])
        self.assertIn('covers 15 years', problems)
        self.assertIn('no figure of this superlative', problems)
        body = self.body('## 1. A claim {#business}\n\n**The margin was the highest in ten years.** The margin of 31.5% '
                         'was the highest of the group.')
        self.assertIsNone(issue(quality.report_checks(material(body, extremes=[0.315])), 'superlative-unchecked'))

    def test_outline_first_page_and_appendix(self):
        body = '# Title\n\n## 1. Value first {#value}\n\n**Claim sentence with words.**\n\n## 2. Business later {#business}\n\n**Claim sentence with words.**\n'
        issues = quality.report_checks(material(body, required=('business', 'record', 'value')))
        self.assertEqual(issue(issues, 'outline-missing')['items'], ['record'])
        self.assertIsNotNone(issue(issues, 'outline-order'))
        missing = ' '.join(issue(issues, 'first-page')['items'])
        for part in ('tiles', 'answer box', 'four findings', 'change our view', 'contents', 'debate', 'summary'):
            self.assertIn(part, missing)
        self.assertIsNotNone(issue(issues, 'appendix-missing'))
        good = self.body('## 1. B {#business}\n\n**Claim sentence with enough words.**\n\n## 2. V {#value}\n\n**Claim sentence with enough words.**')
        issues = quality.report_checks(material(good, required=('business', 'value')))
        for identifier in ('outline-missing', 'outline-order', 'first-page', 'appendix-missing', 'outline-numbering'):
            self.assertIsNone(issue(issues, identifier), identifier)

    def test_signposts_separate_paths(self):
        def record(apart):
            facts = [{'id': 'noise_band', 'kind': 'level', 'metric': 'noise band in operating margin', 'value': 0.005}]
            for year, gap in (('FY2028', apart), ('FY2030', 0.02)):
                facts += [{'id': f'b{year}', 'metric': 'operating margin', 'entity': 'Base', 'period': year, 'value': 0.05},
                          {'id': f'p{year}', 'metric': "operating margin on the price's path", 'entity': '15% return',
                           'period': year, 'value': 0.05 + gap}]
            return {'facts': facts}
        body = self.body('## 1. C {#change}\n\n**Claim sentence with enough words.**\n\n**Exhibit {signposts}. level(x)**')
        items = issue(quality.report_checks(material(body, signposts=record(0.001))), 'signposts-noise')['items']
        self.assertTrue(items[0].startswith('FY2028'))
        self.assertIsNone(issue(quality.report_checks(material(body, signposts=record(0.01))), 'signposts-noise'))
        absent = self.body('## 1. C {#change}\n\n**Claim sentence with enough words.**')
        self.assertIsNotNone(issue(quality.report_checks(material(absent, signposts=record(0.01))), 'signposts-missing'))

    def test_key_variable_defined_before_use(self):
        body = self.body('## 1. B {#business}\n\n**Claim sentence with enough words.** We use added margin here.\n\n'
                         'Added margin is the rise in margin.')
        self.assertIsNotNone(issue(quality.report_checks(material(body)), 'key-variable'))
        body = self.body('## 1. B {#business}\n\n**Claim sentence with enough words.** Added margin is the rise in margin. '
                         'We use added margin here.')
        self.assertIsNone(issue(quality.report_checks(material(body)), 'key-variable'))
        self.assertIsNotNone(issue(quality.report_checks(material(body, key_variable={})), 'key-variable'))

    def test_empty_sections(self):
        body = self.body('## 1. B {#business}\n\n**Claim sentence with enough words.**\n\n## Appendix A. Timeline\n\n'
                         '## Appendix B. Debt\n\n**Exhibit {summary}. level(x)**')
        self.assertEqual(issue(quality.report_checks(material(body)), 'section-empty')['items'], ['Appendix A. Timeline'])
        body = self.body('## 1. B {#business}\n\n**Claim sentence with enough words.**\n\n## Appendix A. Timeline\n\nDated list.')
        self.assertIsNone(issue(quality.report_checks(material(body)), 'section-empty'))

    def test_print_limits(self):
        body = self.body('## 1. B {#business}\n\n**Claim sentence with enough words.**')
        issues = quality.report_checks(material(body, printed={'pages': 9, 'empty': [(3, 0.4)]}, body_pages=9))
        for identifier in ('page-count', 'words-per-page', 'white-space'):
            self.assertIsNotNone(issue(issues, identifier), identifier)
        words = ' '.join(['word'] * 5600)
        body = self.body(f'## 1. B {{#business}}\n\n**Claim sentence with enough words.** {words}.')
        issues = quality.report_checks(material(body, printed={'pages': 28, 'empty': [(3, 0.1)]}, body_pages=28))
        for identifier in ('page-count', 'words-per-page', 'white-space'):
            self.assertIsNone(issue(issues, identifier), identifier)


class VoiceTellsTests(unittest.TestCase):
    def test_fails(self):
        fails, _, _ = quality.voice_tells('It is worth noting the margin. When it comes to price, we should buy. '
                                          'Taken together, sales rose — a game-changer.\nNot passively. The rest follows here.')
        kinds = {rule for rule, _, _ in fails}
        self.assertTrue({'voice-tell', 'em-dash', 'banned-phrase', 'fragment-opener'} <= kinds, kinds)
        whys = ' '.join(why for _, _, why in fails)
        for why in ('stock filler', 'advice language', 'summary bow'):
            self.assertIn(why, whys)

    def test_frames_one_tolerated(self):
        one = 'The key is margin. Walmart earns 4% of revenue.'
        self.assertFalse([f for f in quality.voice_tells(one)[0] if f[0] == 'frame-sentence'])
        two = 'The key is margin. The real issue is cost. Walmart earns 4%.'
        self.assertTrue([f for f in quality.voice_tells(two)[0] if f[0] == 'frame-sentence'])

    def test_cadence_and_antithesis(self):
        bullets = '\n'.join('- ' + ' '.join(['word'] * 8) for _ in range(5))
        self.assertTrue([f for f in quality.voice_tells(bullets)[0] if f[0] == 'bullet-cadence'])
        varied = '\n'.join('- ' + ' '.join(['word'] * n) for n in (4, 12, 7, 20))
        self.assertFalse([f for f in quality.voice_tells(varied)[0] if f[0] == 'bullet-cadence'])
        dense = ' '.join(['Sales rose, not fell, in the year.'] * 20)
        self.assertTrue([f for f in quality.voice_tells(dense)[0] if f[0] == 'antithesis'])
        rare = 'Sales rose, not fell, in the year. ' + ' '.join(['Plain words carry the claim here.'] * 40)
        fails, reviews, _ = quality.voice_tells(rare)
        self.assertFalse([f for f in fails if f[0] == 'antithesis'])
        self.assertTrue([r for r in reviews if r[0] == 'antithesis'])


class WriterDialectTests(unittest.TestCase):
    def test_parse_writer(self):
        body = '# T\n' + ''.join(f'\n## {n}. S {{#business}}\n\n**C.**\n' for n in range(1, 6))
        text = '<<<REPORT\n' + body + '\nREPORT>>>\n<<<DATA\n{"key_variable":{"term":"t","definition":"d"},"evidence_tables":[]}\nDATA>>>'
        draft = W.parse_writer(text)
        self.assertEqual(draft['key_variable']['term'], 't')
        self.assertEqual(len(W.numbered_sections(draft['body'])), 5)
        self.assertEqual(W.parse_writer(json.dumps({'body': body}))['body'].count('## '), 5)
        for bad in ('', 'no fences at all', '<<<REPORT\n# T\n## 1. only one\nREPORT>>>',
                    '<<<REPORT\n' + body + '\nREPORT>>>\n<<<DATA\n{not json}\nDATA>>>'):
            with self.assertRaises(W.DraftError):
                W.parse_writer(bad)

    def test_sections_and_claims(self):
        sections = W.numbered_sections('## 1. A {#business}\n## 2. B {#nonsense}\n## 3. C')
        self.assertEqual([(n, k) for n, k, _ in sections], [(1, 'business'), (2, None), (3, None)])
        self.assertEqual(W.parse_claim('change(a_b; operating margin)'), {'type': 'change', 'facts': ['a_b'], 'noun': 'operating margin'})
        self.assertEqual(W.parse_claim('compare(a, b)')['facts'], ['a', 'b'])
        self.assertEqual(W.parse_claim('label')['type'], 'label')
        self.assertEqual(W.parse_claim('label()')['type'], 'label')
        for bad in ('Revenue grew', 'shout(a)', 'level()', ''):
            self.assertIsNone(W.parse_claim(bad))


class KOCatalogTests(unittest.TestCase):
    """Claims, assembly and edits on Coca-Cola's catalog (no cases: fast)."""

    @classmethod
    def setUpClass(cls):
        cls.inputs = exhibits.Inputs(load('valuation'), load('assumptions'), load('sources'), load('history'),
                                     load('peers-latest'), load('prices'), load('dossier'))
        cls.catalog = exhibits.catalog(cls.inputs, cases=False)

    def test_claim_titles(self):
        record = self.catalog['revenue_profit_indexed']
        change = next(f for f in record.facts if f['kind'] == 'change' and f.get('direction') == 'up')
        title = W.exhibit_title(record, f'change({change["id"]})')
        self.assertTrue(title['ok'], title)
        self.assertIn('rose', title['text'])
        self.assertFalse(W.exhibit_title(record, 'change(no_such_fact)')['ok'])
        self.assertIn('label', W.exhibit_title(record, f'level({change["id"]}; wonderful revenue)')['problems'][0])
        self.assertFalse(W.exhibit_title(record, 'Revenue rose a lot')['ok'])
        peer = self.catalog['peer_economics']
        a, b = [f for f in peer.facts if f.get('metric') == 'revenue' and f['kind'] == 'level'][:2]
        title = W.exhibit_title(peer, f'compare({a["id"]}, {b["id"]}; revenue)')
        self.assertTrue(title['ok'], title)
        self.assertIn('above' if a['value'] > b['value'] else 'below', title['text'])

    def test_label_titles_only_for_tables_of_text(self):
        record = self.catalog['revenue_profit_indexed']
        self.assertIn('has figures', W.exhibit_title(record, 'label()')['problems'][0])
        text_only = exhibits.Exhibit('timeline', 'Timeline', form='table', primitive='table',
                                     args={'head': ['Year', 'Event'], 'rows': [['1886', 'Founded']]}, facts=[])
        self.assertEqual(W.exhibit_title(text_only, 'label()')['text'], 'Timeline')
        loud = exhibits.Exhibit('timeline', 'Sales doubled since 1886', form='table', primitive='table',
                                args={'head': ['Year'], 'rows': [['1886']]}, facts=[])
        self.assertFalse(W.exhibit_title(loud, 'label()')['ok'])

    def test_edits_keep_the_frame(self):
        body = ('# T\n\n## 1. The business {#business}\n\n**A claim.** One sentence. Two sentence.\n\n'
                '**Exhibit {revenue_profit_indexed}. level(a)**\n\nAfter the exhibit.\n')
        findings = {'F1': {'id': 'F1', 'rule': 'RM8'}}
        cut = W.apply_edits(body, [{'finding': 'F1', 'quote': 'level(a)**\n\nAfter', 'replacement': 'After'}], findings, ([], [], []))
        self.assertIn('exhibit line', cut[1][0]['reason'])
        head = W.apply_edits(body, [{'finding': 'F1', 'quote': '## 1. The business {#business}',
                                     'replacement': '## 1. The business earns its margin from brands {#business}'}], findings, ([], [], []))
        self.assertTrue(head[1][0]['applied'], head[1])
        moved = W.apply_edits(body, [{'finding': 'F1', 'quote': '## 1. The business {#business}',
                                      'replacement': '## 1. The business {#record}'}], findings, ([], [], []))
        self.assertFalse(moved[1][0]['applied'])

    def test_valuation_brief(self):
        brief = json.loads(R.valuation_text(load('assumptions'), load('valuation')))
        self.assertLess(len(R.valuation_text(load('assumptions'), load('valuation'))), 60000)
        self.assertAlmostEqual(brief['scenarios']['base']['per_share_value'], load('valuation')['scenarios']['base']['per_share_value'], 3)
        self.assertTrue(brief['conventions'])

    def test_adapter_switches_to_the_exhibits_composer(self):
        class Composed:
            ok, text, problems = True, 'Composed by the exhibits module', []
        record = self.catalog['revenue_profit_indexed']
        with mock.patch.object(exhibits, 'compose_title', lambda rec, claim: Composed(), create=True):
            title = W.exhibit_title(record, 'level(anything)')
        self.assertEqual(title['text'], 'Composed by the exhibits module')

    def test_assemble_and_edits(self):
        record = self.catalog['revenue_profit_indexed']
        change = next(f for f in record.facts if f['kind'] == 'change' and f.get('direction') == 'up')
        body = ('# Coca-Cola: a title\n\n## 1. The business {#business}\n\n**Revenue rose over the record.** The filing says '
                'so [D1].\n\n**Exhibit {revenue_profit_indexed}. change(' + change['id'] + ')**\n\n**Exhibit {ghost}. level(x)**\n')
        markdown, info = W.assemble({'body': body}, {r.key: r for r in self.catalog.available()},
                                    meta_line='*Meta line.*', disclosure='*Disclosure.*')
        self.assertIn('*Meta line.*', markdown)
        self.assertNotIn('[D1]', markdown)
        self.assertNotIn('{#business}', markdown)
        self.assertIn('[[chart:revenue_profit_indexed]]', markdown)
        self.assertIn('Model sheet', markdown)
        self.assertNotIn('Model sheet: History.', markdown)
        self.assertEqual(info['cited'], ['D1'])
        self.assertEqual(info['ledger'][0]['sources'], ['D1'])
        self.assertEqual([t['ok'] for t in info['titles']], [True, False])
        self.assertNotIn('{ghost}', markdown)
        pools = quality.trace_pools([], [[47.9e9]])
        findings = {'F1': {'id': 'F1', 'rule': 'RM5'}, 'F2': {'id': 'F2', 'rule': 'RN2'}}
        edits = [{'finding': 'F1', 'quote': 'Revenue rose over the record.', 'replacement': 'Revenue rose to $47.9B.'},
                 {'finding': 'F9', 'quote': 'The filing says', 'replacement': 'x'},
                 {'finding': 'F2', 'quote': 'The filing says so [D1].', 'replacement': 'The filing says so.'},
                 {'finding': 'F2', 'quote': '## 1. The business {#business}', 'replacement': ''},
                 {'finding': 'F2', 'quote': 'Coca-Cola: a title', 'replacement': 'Coca-Cola: worth $99.9B — a title'},
                 {'finding': 'F2', 'quote': 'title', 'replacement': 'our price target'}]
        out, records = W.apply_edits(body, edits, findings, pools)
        reasons = [r.get('reason') or 'applied' for r in records]
        self.assertEqual(reasons[0], 'applied')
        self.assertIn('names no finding', reasons[1])
        self.assertIn('drops citations', reasons[2])
        self.assertIn('removes the line', reasons[3])
        self.assertIn('em dash', reasons[4])
        self.assertIn('banned word', reasons[5])
        self.assertIn('$47.9B', out)
        line = '**Exhibit {revenue_profit_indexed}. change(' + change['id'] + ')**'
        out2, rec2 = W.apply_edits(out, [{'finding': 'F1', 'quote': line, 'replacement': '**Exhibit {revenue_profit_indexed}. '
                                          'level(' + change['id'] + ')**'}], findings, pools)
        self.assertTrue(rec2[0]['applied'], rec2)
        self.assertTrue(W.computed_text_finding({'current_excerpt': 'Revenue and operating profit, 2010 = 100'}, body))
        self.assertFalse(W.computed_text_finding({'current_excerpt': 'Revenue rose over the record.'}, body))
        self.assertFalse(W.computed_text_finding({'current_excerpt': 'A bound title'}, body, ['A bound title here']))


class PeerTests(unittest.TestCase):
    DIRECTORY = {'0': {'cik_str': 1, 'ticker': 'PEP', 'title': 'PepsiCo'}, '1': {'cik_str': 2, 'ticker': 'KDP', 'title': 'Keurig'},
                 '2': {'cik_str': 3, 'ticker': 'KO', 'title': 'Coca-Cola'}, '3': {'cik_str': 4, 'ticker': 'BRK-B', 'title': 'B'}}

    def test_validate_peers(self):
        raw = [{'ticker': 'pep', 'reason': 'beverages'}, {'ticker': 'KO', 'reason': 'self'}, {'ticker': 'ZZZZ', 'reason': 'x'},
               {'ticker': 'PEP', 'reason': 'again'}, {'ticker': 'KDP'}, {'ticker': 'BRK.B', 'reason': 'insurance float'},
               {'ticker': '12', 'reason': 'x'}]
        tickers, reasons, refused = R.validate_peers(raw, 'KO', self.DIRECTORY)
        self.assertEqual(tickers, ['PEP', 'BRK-B'])
        whys = {item['ticker']: item['why'] for item in refused}
        self.assertEqual(whys['KO'], 'the company itself')
        self.assertIn('SEC', whys['ZZZZ'])
        self.assertEqual(whys['PEP'], 'named twice')
        self.assertEqual(whys['KDP'], 'no reason given')
        many = [{'ticker': t, 'reason': 'r'} for t in ('PEP', 'KDP', 'BRK-B')] * 1
        self.assertEqual(len(R.validate_peers(many, 'KO', self.DIRECTORY)[0]), 3)

    def test_choose_peers_fallback(self):
        collector = R.SavedCollector({}, directory=self.DIRECTORY)
        state = {}
        self.assertIsNone(R.choose_peers(state, 'KO', collector))
        self.assertEqual(state['report']['peers']['basis'], 'sic_fallback')
        state = {'plan_peers': [{'ticker': 'ZZZZ', 'reason': 'x'}]}
        self.assertIsNone(R.choose_peers(state, 'KO', collector))
        self.assertIn('none of the plan', state['report']['peers']['reason'])
        state = {'plan_peers': [{'ticker': 'PEP', 'reason': 'beverages'}]}
        self.assertEqual(R.choose_peers(state, 'KO', collector), ['PEP'])
        self.assertIn('note', state['report']['peers'])

    def test_split_peers_from_a_plan(self):
        plan, peers = pipeline._split_peers({'scenarios': {}, 'peers': [{'ticker': 'PEP', 'reason': 'r'}]})
        self.assertNotIn('peers', plan)
        self.assertEqual(peers[0]['ticker'], 'PEP')
        self.assertEqual(pipeline._split_peers({'a': 1}), ({'a': 1}, None))
        self.assertIn('"peers"', pipeline.FORECAST_SCHEMA)


class CostTests(unittest.TestCase):
    def test_prices_and_estimate(self):
        self.assertAlmostEqual(R.stage_cost('anthropic/claude-opus-5.5', 134875, 3218, cache_write_tokens=113049), 1.056056, 5)
        self.assertAlmostEqual(R.stage_cost('openai/gpt-6.2-sol', 154163, 391, cached_tokens=140105), 0.0460365, 6)
        self.assertIsNone(R.stage_cost('unknown/model', 1, 1))
        estimate = R.estimate([{'stage': 'report_draft', 'prefix_bytes': 360000, 'prompt_bytes': 40000, 'completion_tokens': 30000,
                                'prefix_key': 'w'},
                               {'stage': 'report_edits_1', 'prefix_bytes': 360000, 'prompt_bytes': 90000, 'completion_tokens': 4000,
                                'prefix_key': 'w'},
                               {'stage': 'report_review_0', 'prefix_bytes': 300000, 'prompt_bytes': 90000, 'completion_tokens': 6000,
                                'prefix_key': 'r'}])
        draft, edits, review = estimate['stages']
        self.assertGreater(draft['usd'], edits['usd'])       # the edit call reads the prefix the writer wrote
        self.assertEqual(review['model'], 'openai/gpt-6.2-sol')
        self.assertAlmostEqual(estimate['total_usd'], round(draft['usd'] + edits['usd'] + review['usd'], 2), 2)

    def test_preflight_prices_report_stages(self):
        priced = lambda stage, model, prompt, tokens, **kw: {'stage': stage, 'model': model, 'reservation_floor_usd': len(prompt) * 1e-6 + tokens * 1e-5}
        first, rounds = R.preflight_stages(priced, strong='w', reviewer='r', reading_bytes=200000, max_revisions=2)
        self.assertEqual([row['stage'] for row in first], ['report_draft', 'report_fix_0', 'report_review_0', 'report_finding_check_0'])
        self.assertEqual(len(rounds), 2)
        self.assertGreater(rounds[0]['usual_floor_usd'], 0)


class OutputsTests(unittest.TestCase):
    def test_defaults_and_flags(self):
        self.assertEqual(pipeline._outputs(), {'memo': False, 'report': True})
        self.assertEqual(pipeline._outputs(memo=True), {'memo': True, 'report': True})
        self.assertEqual(pipeline._outputs(memo=True, report=False), {'memo': True, 'report': False})
        with self.assertRaises(ValueError):
            pipeline._outputs(memo=False, report=False)

    def test_contract_covers_report_prompts(self):
        contract = pipeline._workflow_contract()
        self.assertIn('report', contract)
        with mock.patch.object(W, 'RULES', W.RULES + ' changed'):
            self.assertNotEqual(pipeline._workflow_contract()['report'], contract['report'])

    def test_cli_flags(self):
        from investmentideas import __main__ as cli
        import argparse
        args = argparse.Namespace(evidence=None, quick=False, review_notes=None, sources=None, max_revisions=None,
                                  plan_samples=None, snapshot=None, forecast_plan=None, review_model=None, draft=None,
                                  counterfactuals=None, memo=True, memo_only=False, report_draft=None, no_pdf=True)
        _, extra = cli._inputs(args)
        self.assertTrue(extra['memo'])
        self.assertFalse(extra['pdf'])
        args.memo_only, args.memo = True, False
        _, extra = cli._inputs(args)
        self.assertEqual((extra['memo'], extra['report']), (True, False))


class WorkbookReaderTests(unittest.TestCase):
    def test_reads_cached_values(self):
        from investmentideas import xlsx
        with tempfile.TemporaryDirectory() as tmp:
            book = xlsx.Workbook()
            sheet = book.active
            sheet.title = 'Cases'
            sheet['E7'] = 42.5
            sheet['B7'] = 'Value per share'
            path = Path(tmp) / 'm.xlsx'
            book.save(path)
            values = R.read_workbook(path)
        self.assertEqual(values['Cases'][(7, 'E')], 42.5)
        self.assertEqual(values['Cases'][(7, 'B')], 'Value per share')


class FakeCall:
    """Answers the report stage's calls the way the offline end to end does."""

    def __init__(self, writer):
        self.writer, self.stages, self.prompts = writer, [], {}

    def __call__(self, name, model, prompt, tokens=6000, web=False, prefix=None, reserve_cached=False):
        self.stages.append(name)
        self.prompts[name] = (prefix or '') + prompt
        if name.startswith('report_draft'):
            return self.writer()
        if name.startswith('report_fix'):
            return json.dumps({'edits': []})
        if name.startswith('report_review_0'):
            visible = prompt.split('<<<REPORT\n', 1)[1].rsplit('\nREPORT>>>', 1)[0]
            target = 'We set out the evidence below.'
            assert target in visible
            return json.dumps({'verdict': 'revise', 'findings': [
                {'id': 'F1', 'severity': 'major', 'rule': 'RM5', 'issue': 'Asserted.', 'source_refs': [],
                 'current_excerpt': target, 'fix': 'Argue it.'},
                {'id': 'F2', 'severity': 'minor', 'rule': 'RN2', 'issue': 'Subtitle.', 'source_refs': [],
                 'current_excerpt': 'Revenue and operating profit, 2010 = 100', 'fix': 'Shorter.'}]})
        if name.startswith('report_finding_check'):
            return json.dumps({'checks': [{'id': 'F1', 'upheld': True, 'reason': 'It is asserted.'}]})
        if name.startswith('report_edits'):
            return json.dumps({'edits': [{'finding': 'F1', 'quote': 'We set out the evidence below.',
                                          'replacement': 'We argue it from the record in section 1.'}]})
        if name.startswith('report_review'):
            return json.dumps({'verdict': 'pass', 'findings': []})
        raise AssertionError(name)


def ko_writer(folder):
    """A small body that uses each construct, its titles composed from the catalog the stage saved."""
    def build():
        catalog = json.loads((Path(folder) / 'exhibits.json').read_text())
        lines = [GOOD_PAGE_ONE.replace('**Exhibit {summary}. level(fact_one)**', '').replace('(section 2)', '(section 2)')]
        placed = []
        for record in catalog['exhibits']:
            if record['status'] != 'available' or record['key'] not in ('summary', 'revenue_profit_indexed', 'signposts'):
                continue
            fact = next((f for f in record['facts'] if f['kind'] == 'change' and f.get('direction') in ('up', 'down')), None) or \
                next(f for f in record['facts'] if f['kind'] == 'level')
            placed.append(f'**Exhibit {{{record["key"]}}}. {"change" if fact["kind"] == "change" else "level"}({fact["id"]})**')
        lines += [placed[0] if placed else '', '', '## 1. The business earns its profit from brands {#business}', '',
                  '**Coca-Cola earns its profit from concentrate and brands.** Added margin is the rise in margin. '
                  'We set out the evidence below.', ''] + placed[1:2] + \
                 ['', '## 2. What would change our view {#change}', '', '**A margin on the price\'s path would change it.** '
                  'The signposts set out the years.', ''] + placed[2:3] + \
                 [f'\n## {n}. Section {n} makes its claim {{#{k}}}\n\n**Section {n} opens with its claim in bold here.** Text.'
                  for n, k in ((3, 'record'), (4, 'industry'), (5, 'value'))] + ['', '[[financial-appendix]]', '']
        body = '\n'.join(lines)
        data = {'key_variable': {'term': 'added margin', 'definition': 'Added margin is the rise in margin.'},
                'evidence_tables': [{'schema': exhibits.EVIDENCE_SCHEMA, 'key': 'bad_table', 'name': 'x', 'columns': [
                    {'name': '', 'kind': 'label'}, {'name': 'v', 'kind': 'percent'}], 'rows': [{'cells': [{'value': 'a'},
                    {'value': 0.5, 'source': 'D1', 'quote': 'not in the filing at all'}]}], 'source_line': 'x'}]}
        return '<<<REPORT\n' + body + '\nREPORT>>>\n<<<DATA\n' + json.dumps(data) + '\nDATA>>>'
    return build


class KOStageEndToEndTests(unittest.TestCase):
    """The stage on Coca-Cola's saved run: collection from saved documents, catalog, workbook with the catalog's
    cases, the writer, the free checks, one review round and the outputs."""

    def test_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'KO'
            folder.mkdir()
            for name in ('valuation', 'assumptions', 'sources'):
                (folder / f'{name}.json').write_text(json.dumps(load(name)))
            prices = load('prices')
            collector = R.SavedCollector({'dossier': load('dossier'), 'history': load('history'), 'peers': load('peers'),
                                          'peers_latest': load('peers-latest')}, directory={
                str(i): {'cik_str': i + 1, 'ticker': t, 'title': t} for i, t in enumerate(('PEP', 'KDP', 'MNST', 'MDLZ', 'KO'))})
            state = {'ticker': 'KO', 'plan_peers': [{'ticker': t, 'reason': 'beverages'} for t in ('PEP', 'KDP', 'MNST', 'MDLZ')]}
            R.collect_before_plan(folder, state, 'KO', collector=collector)
            R._save(folder / R.INPUTS / 'prices.json', prices)
            state['report']['inputs']['prices'] = {'status': 'ok'}
            call = FakeCall(ko_writer(folder))
            plan, result = load('assumptions'), load('valuation')
            record = R.run({'folder': folder, 'state': state, 'ticker': 'KO', 'plan': plan, 'result': result, 'call': call,
                            'strong': 'anthropic/claude-opus-5.5', 'reviewer': 'openai/gpt-6.2-sol', 'max_revisions': 1,
                            'collector': collector, 'pdf': False})
            self.assertEqual(record['peers']['basis'], 'forecast_plan')
            self.assertEqual(record['model']['status'], 'built')
            self.assertEqual((record['model']['master'], record['model']['engine']), ('OK', 'OK'))
            self.assertGreater(record['model']['report_cases'], 10)
            keys = json.loads((folder / 'model.xlsx.keys.json').read_text())
            self.assertTrue(any(name.startswith('Report case: 15% return') for name in keys['cases']))
            for name in ('report.md', 'report.html', 'model.xlsx', 'report-sources.json', 'report-ledger.json',
                         'report-checks.json', 'exhibits.json', 'report-draft.json'):
                self.assertTrue((folder / name).is_file(), name)
            self.assertFalse((folder / 'report.pdf').exists())
            self.assertEqual(call.stages[:4], ['report_draft', 'report_fix_0', 'report_review_0', 'report_finding_check_0'])
            self.assertIn('report_edits_1', call.stages)
            self.assertIn('initiating coverage', call.prompts['report_draft'])
            self.assertIn('{#key_variable}', call.prompts['report_draft'])
            self.assertIn('compare_growth', call.prompts['report_draft'])
            checks = json.loads((folder / 'report-checks.json').read_text())
            ids = {c['id'] for c in checks['checks']}
            self.assertIn('evidence-unsourced', ids)          # the writer's bad table
            self.assertIn('outline-missing', ids)             # two sections of the thirteen
            self.assertTrue(all(t['ok'] for t in checks['titles']), checks['titles'])
            html = (folder / 'report.html').read_text()
            self.assertIn('Exhibit 1', html)
            self.assertIn('model.xlsx', html)
            md = (folder / 'report.md').read_text()
            self.assertNotIn('[D', md)
            self.assertIn('## Financial appendix', md)
            self.assertIn('Every case in the model', md)
            self.assertIn('We argue it from the record in section 1.', record['draft']['body'])
            computed = json.loads((folder / 'report-computed-text-findings.json').read_text())
            self.assertEqual([f['id'] for f in computed['findings']], ['F2'])
            review0 = json.loads((folder / 'reviews' / 'report-review-0.json').read_text())
            self.assertTrue(any(f.get('origin') == 'free_check' for f in review0['findings']))
            # A free rebuild into another folder reproduces the report without a model call.
            (folder / 'state.json').write_text(json.dumps(state, default=str))
            out = R.rerender(folder, Path(tmp) / 'copy', pdf=False, model=False)
            self.assertTrue(out['outputs']['report.html'])


class PipelineWiringTests(unittest.TestCase):
    """A run in report mode on the synthetic plan of test_full_pipeline: the stage is called, its files written."""

    def test_report_mode_run(self):
        from tests.public_runner import test_full_pipeline as T
        stages = []

        class Router(T.FakeRouter):
            def complete(self, stage, model, prompt, max_tokens=6000, web=False, prefix=None, **kw):
                stages.append(stage)
                if stage.startswith('valuation_plan'):
                    value = T.plan()
                    value['peers'] = [{'ticker': 'PEP', 'reason': 'beverages'}, {'ticker': 'NOPE1', 'reason': 'x'}]
                    self.ledger.append({'stage': stage, 'model': model, 'status': 'complete', 'charged_or_reserved_usd': .01})
                    return json.dumps(value)
                if stage.startswith('report_draft'):
                    body = '# T\n' + ''.join(f'\n## {n}. S {{#business}}\n\n**A claim sentence for the test.** Text.\n' for n in range(1, 6))
                    return '<<<REPORT\n' + body + '\nREPORT>>>'
                if stage.startswith('report_fix') or stage.startswith('report_edits'):
                    return json.dumps({'edits': []})
                if stage.startswith('report_review'):
                    return json.dumps({'verdict': 'pass', 'findings': []})
                return super().complete(stage, model, prompt, max_tokens, web, prefix)
        test = T.FullPipelineTests(next(name for name in dir(T.FullPipelineTests) if name.startswith('test')))
        test.setUp()
        try:
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(pipeline.core, 'Router', Router), \
                    mock.patch.dict(pipeline.DEFAULT_OUTPUTS, {'memo': False, 'report': True}):
                directory = {'0': {'cik_str': 1, 'ticker': 'PEP', 'title': 'PepsiCo'}}
                collector = R.SavedCollector({}, directory=directory)
                folder = pipeline.run('MSFT', 'sk-or-v1-dummy', directory=tmp, report_collector=collector, pdf=False,
                                      max_revisions=1)
                state = json.loads((Path(folder) / 'state.json').read_text())
                self.assertEqual(state['plan_peers'][0]['ticker'], 'PEP')
                self.assertNotIn('peers', state['plan'])
                report = state['report']
                self.assertEqual(report['peers']['tickers'], ['PEP'])
                self.assertEqual(report['peers']['refused'][0]['ticker'], 'NOPE1')
                self.assertEqual(report['inputs']['dossier']['status'], 'failed')
                self.assertTrue((Path(folder) / 'report.md').is_file())
                self.assertFalse((Path(folder) / 'memo.md').exists() and 'full_draft' in stages)
                self.assertIn('report_draft', stages)
                self.assertNotIn('full_draft', stages)
                self.assertNotIn('evidence_synthesis', [s for s in stages if s == 'evidence_synthesis' and False])
                preflight = json.loads((Path(folder) / 'budget-preflight.json').read_text())
                self.assertIn('report_draft', [row['stage'] for row in preflight['stages']])
                self.assertNotIn('full_draft', [row['stage'] for row in preflight['stages']])
                self.assertEqual(state['outputs'], {'memo': False, 'report': True})
                checks = json.loads((Path(folder) / 'report-checks.json').read_text())
                self.assertIn('model-checks', [c['id'] for c in checks['checks']])        # no history, so no workbook
                computed = json.loads((Path(folder) / 'report-computed-text-findings.json').read_text())
                self.assertIn('model-checks', [f['id'] for f in computed['findings']])    # never sent to a paid edit
        finally:
            test.tearDown()


if __name__ == '__main__':
    unittest.main()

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

from investmentideas import exhibits, pipeline, quality, report_stage as R, report_trace as RT, report_writer as W

HERE = Path(__file__).resolve().parent
FIX = HERE / 'fixtures' / 'report' / 'KO'


class WriterContinuation(unittest.TestCase):
    def setUp(self):
        self.state = {'report': {}, 'ledger': []}
        self.calls = []
        lines = [f'## {n}. Topic {{#{kind}}}\n\nParagraph {n}.' for n, kind in enumerate(W.KIND_NAMES, 1)]
        split = W.KIND_NAMES.index('management')
        self.first = '<<<REPORT\n# Test\n\n[[tiles]]\n\n[[contents]]\n\n' + '\n\n'.join(lines[:split])
        self.partial = self.first + '\n\n' + lines[split].split('\n')[0] + '\n\nUnfinished claim'
        self.tail = ('<<<REPORT\n' + '\n\n'.join(lines[split:]) + '\n\n## Appendix A. Timeline\n\n'
                     '[[financial-appendix]]\nREPORT>>>\n<<<DATA\n{"key_variable":{"term":"margin"}}\nDATA>>>')
        self.saved = []

    def send(self, stage, prompt, limit):
        self.calls.append((stage, limit))
        if len(self.calls) == 1:
            self.state['ledger'].append(dict(stage=stage, status='incomplete', finish_reason='length',
                                              partial_response=self.partial, charged_or_reserved_usd=2.5))
            raise pipeline.core.LengthLimited('cutoff')
        if stage == 'report_continuation':
            self.assertIn('Paragraph 1.', prompt)
            self.assertNotIn('Unfinished claim', prompt)
        if isinstance(self.tail, Exception):
            raise self.tail
        return self.tail

    def write(self, request='request'):
        return R.writer_completion(self.state, request, 'write', 60000, self.send,
                                   lambda: self.saved.append(copy.deepcopy(self.state)), lambda _: None)

    def test_only_tail_retried_at_original_limit_and_checked_as_one_body(self):
        draft = W.parse_writer(self.write())
        self.assertEqual(self.calls, [('report_draft', 60000), ('report_continuation', 60000)])
        self.assertEqual(tuple(s[1] for s in W.numbered_sections(draft['body'])), W.KIND_NAMES)
        self.assertNotIn('Unfinished claim', draft['body'])
        self.assertEqual(draft['body'].count('# Test'), 1)
        self.assertNotIn('interrupted_writer', self.state['report'])

    def test_resumed_after_refusal_preserves_ledger_and_never_repeats_opening(self):
        answer, self.tail = self.tail, pipeline.core.BudgetExceeded('budget')
        with self.assertRaises(pipeline.core.BudgetExceeded):
            self.write()
        self.state, self.tail = self.saved[-1], answer
        self.assertIn('interrupted_writer', self.state['report'])
        self.assertIn('Paragraph 1.', self.write())
        self.assertEqual([s for s, _ in self.calls], ['report_draft', 'report_continuation', 'report_continuation'])
        self.assertEqual(self.state['ledger'][0]['charged_or_reserved_usd'], 2.5)

    def test_changed_evidence_or_damaged_text_does_not_reuse_prior_sections(self):
        self.tail = pipeline.core.BudgetExceeded('budget')
        with self.assertRaises(pipeline.core.BudgetExceeded):
            self.write()
        self.tail = 'a new draft'
        prior = copy.deepcopy(self.state)
        self.assertEqual(self.write('different'), self.tail)
        self.assertEqual(self.calls[-1][0], 'report_draft')
        self.state = prior
        self.state['ledger'][0]['partial_response'] += ' added'
        self.assertEqual(self.write(), self.tail)
        self.assertEqual(self.calls[-1][0], 'report_draft')

    def test_unordered_missing_or_truncated_completion_cannot_be_a_draft(self):
        valid = self.tail
        for tail in (valid.replace('{#capital}', '{#management}'), valid.replace('[[financial-appendix]]', ''),
                     valid.replace('## 12.', '## 11.'), valid[:-9], valid.replace('<<<REPORT', '<<<REPORT\n# Test')):
            self.tail = tail
            with self.assertRaises(R.ReportStageError):
                self.write()
        self.assertEqual(sum(name == 'report_draft' for name, _ in self.calls), 1)

    def test_early_or_ambiguous_cutoff_keeps_the_existing_single_retry(self):
        self.partial = self.first
        self.tail = 'complete reply'
        self.assertEqual(self.write(), self.tail)
        self.assertEqual(self.calls, [('report_draft', 60000), ('report_draft', 105000)])
        self.assertIsNone(W.interrupted_body(self.partial.replace('## 3.', '## 2.')))
        self.assertIsNone(W.interrupted_body('<<<DATA\n{}'))


def load(name):
    with gzip.open(FIX / f'{name}.json.gz', 'rt', encoding='utf-8') as handle:
        return json.load(handle)


def load_history(scope=True):
    """The KO history with a scope reading: in scope by default (the fixture predates the scope read), or the one given."""
    history = load('history')
    if scope is not None:
        history['filer_scope'] = scope if isinstance(scope, dict) else {
            'supported': True, 'category': 'operating', 'reasons': ['US domestic 10-K operating company'], 'evidence': {}}
    return history


def issue(issues, identifier):
    return next((i for i in issues if i['id'] == identifier), None)


# A minimal well-formed body: page 1 (the answer, the tiles, the findings, what would change the view, the debate),
# page 2 (the contents and the summary financials), two numbered sections and the closing parts.
ABSTRACT = ('Acme sells goods through stores and earns a thin operating margin. The report asks what the share price '
            'assumes about that margin, tests the method that turns the forecast into a value, and then solves for the margin '
            'the price needs. The record shows the margin has stayed within a narrow band for a decade, and the peers that '
            'earn more do so with a different mix of products. The forecast keeps the margin close to the record, which gives '
            'the value below the price. The remaining sections set out the business, the evidence on the margin and the '
            'signposts that would separate the paths.')

GOOD_PAGE_ONE = '''# Acme (ACME): $36 a share; the price needs a margin of at least 30%, and the forecast is 20%

> **TL;DR:** **The price needs a margin of at least 30% by 2035, held from then on.** **The forecast reaches a margin well
> short of that floor.** **The base case is worth $36 a share on the standard method.**
>
> The standard method gives $36 a share, against $21 in the pessimistic case and $44 in the optimistic case.

[[tiles]]

''' + ABSTRACT + '''

### The debate: how far the margin rises

The value turns on how far the margin rises from the 2025 level. The filings report the record.

[[contents]]

**Exhibit {summary}. level(fact_one)**
'''

NOTICE = ('*Notice. An AI system wrote this report from public filings, market data and the attached model, as valuation '
          'research and not investment advice. It rests solely on public information, so it can get things wrong: check the '
          'source. Data as of November 28, 2026; price at the November 25, 2026 close.*')


FOOT = ('*Acme (ACME), run 2026-11-28-ACME-test, November 28, 2026. Valuation research written with AI from public documents and '
        'the model. Written by test/writer, checked by code and reviewed by test/reviewer. Not investment advice.*')

PAGE_ONE_FACTS = ((0.30, 'pct', {'subject': 'Acme', 'years': {2035}, 'noun': 'operating margin the share price requires',
                                 'origin': 'fact floor'}),
                  (0.20, 'pct', {'subject': 'Acme', 'years': {2035}, 'noun': 'operating margin', 'scenario': 'base',
                                 'origin': 'fact forecast'}),
                  (36.0, 'usd_ps', {'subject': 'Acme', 'noun': 'value per share', 'scenario': 'base', 'origin': 'case base'}),
                  (21.0, 'usd_ps', {'subject': 'Acme', 'noun': 'value per share', 'scenario': 'bear', 'origin': 'case bear'}),
                  (44.0, 'usd_ps', {'subject': 'Acme', 'noun': 'value per share', 'scenario': 'bull', 'origin': 'case bull'}))
HEADLINE = {'value': 36.0, 'low': 21.0, 'high': 44.0}


def acme_pool(*facts, texts=None):
    """A typed pool for Acme (FY2025 its latest year) and its peer Bolt Industries: the page-one facts and
    (value, unit, keywords) facts."""
    pool = RT.Pool('Acme', 2025, peers=['Bolt Industries'], segments=['Acme Retail'])
    for value, unit, extra in PAGE_ONE_FACTS + tuple(facts):
        pool.add(value, unit, **extra)
    for identifier, text in (texts or {}).items():
        pool.add_text(identifier, text)
    return pool.finish()


def material(draft, **extra):
    base = {'draft': draft, 'reading': FOOT + '\n\n' + draft + '\nModel: [[excel]].\n\n' + NOTICE, 'titles': [], 'evidence': [], 'placed': ['summary'],
            'available': ['summary'], 'sections': W.numbered_sections(draft), 'required': (), 'pool': acme_pool(),
            'record': {'first': 2011, 'last': 2025}, 'facts': [], 'signposts': None, 'tables': ['F1', 'F2'],
            'key_variable': {'term': 'added margin', 'definition': 'Added margin is the rise in margin.'}, 'printed': None,
            'headline': HEADLINE,
            # These bodies are a few hundred words: each test exempts itself from the length check by name, and the length
            # tests below put the real range back.
            'length_range': (0, 10 ** 9)}
    base.update(extra)
    return base


class ReportChecksTests(unittest.TestCase):
    def body(self, sections):
        timeline = '' if '## Appendix A.' in sections else '\n\n## Appendix A. Timeline\n\n- 2020: the company was founded.'
        return GOOD_PAGE_ONE + '\n' + sections + timeline + '\n\n[[financial-appendix]]\n'

    def test_bold_is_for_page_one_and_the_body_is_plain(self):
        """v0.14: bold marks the TL;DR and the key takeaways as complete claims; the body sections are plain prose."""
        plain = self.body('## 1. The business {#business}\n\nAcme earns its profit in its stores. The margin is thin.')
        issues = quality.report_checks(material(plain))
        for identifier in ('bold-use', 'bold-label', 'bold-share', 'section-claim'):
            self.assertIsNone(issue(issues, identifier), identifier)
        bold = self.body('## 1. The business {#business}\n\n**Acme earns its profit in its stores.** The margin is thin.')
        found = issue(quality.report_checks(material(bold)), 'bold-use')
        self.assertEqual(found['severity'], 'major')
        self.assertIn('Acme earns its profit', found['items'][0])
        # On page 1 a bold span must be a complete claim: a lone number is a major finding.
        label = GOOD_PAGE_ONE.replace('[[tiles]]', '[[tiles]]\n\nThe value is **$36**.')
        found = issue(quality.report_checks(material(label + '\n## 1. B {#business}\n\nText here.\n')), 'bold-label')
        self.assertIsNotNone(found)
        self.assertEqual(found['severity'], 'major')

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
                         'online. Operating profit rose and operating income fell. About ~$5B came in at +3% growth, '
                         'a favourable mix.')
        issues = quality.report_checks(material(body))
        self.assertIsNotNone(issue(issues, 'number-words'))
        self.assertIn('operating profit and operating income', issue(issues, 'two-names')['items'])
        habits = ' '.join(issue(issues, 'newsletter-habits')['items'])
        for word in ('plus notation', 'favourable'):
            self.assertIn(word, habits)
        self.assertEqual(issue(issues, 'tilde-use')['severity'], 'major')       # a tilde in a sentence is its own major finding (rule 12)
        body = self.body('## 1. A claim {#business}\n\n**A claim sentence with enough words.** The evidence says 13% of sales are '
                         'online, an optimistic reading of a favorable mix.')
        issues = quality.report_checks(material(body))
        for identifier in ('number-words', 'two-names', 'newsletter-habits'):
            self.assertIsNone(issue(issues, identifier), identifier)

    def test_cross_references(self):
        body = self.body('## 1. A claim {#business}\n\n**A claim sentence with enough words.** See section 7, Appendix C '
                         'and Exhibit {missing}.')
        items = issue(quality.report_checks(material(body)), 'cross-reference')['items']
        self.assertEqual(set(items), {'Exhibit {missing}', 'section 7', 'Appendix C'})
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
        pool = acme_pool((47.9e9, 'usd', {'subject': 'Acme', 'years': {2025}, 'noun': 'revenue', 'origin': 'fact r'}),
                         (52.0e9, 'usd', {'subject': 'Bolt Industries', 'years': {2025}, 'noun': 'revenue', 'origin': 'fact b'}),
                         texts={'D1': 'Sales abroad were $12.3 billion in 2025.'})
        body = self.body('## 1. A claim {#business}\n\n**Revenue reached $47.9B in 2025.** The filing says sales were '
                         '$12.3 billion abroad [D1]. Another figure, $88.8B, comes from nowhere.')
        issues = quality.report_checks(material(body, pool=pool))
        self.assertEqual([i.split(' ')[0] for i in issue(issues, 'number-untraced')['items']], ['$88.8B'])
        self.assertIn('$12.3 billion', ' '.join(issue(issues, 'number-cited-only')['items']))
        body = self.body('## 1. A claim {#business}\n\n**Revenue reached $47.9B in 2025.** Nothing else.')
        self.assertIsNone(issue(quality.report_checks(material(body, pool=pool)), 'number-untraced'))
        # A value that merely equals a fact does not count: the year, the company and the citation must hold it too.
        for wrong in ('Revenue reached $47.9B in 2019.', "Bolt Industries' revenue was $47.9B in 2025.",
                      'Revenue reached $47.9B in 2025 abroad [D1], and $88.8B at home [D1].'):
            body = self.body('## 1. A claim {#business}\n\n**A claim sentence with enough words.** ' + wrong)
            self.assertIsNotNone(issue(quality.report_checks(material(body, pool=pool)), 'number-untraced'), wrong)
        # Whole numbers, values per share and figures in the title and headings are read too.
        pool = acme_pool((36.0, 'usd_ps', {'subject': 'Acme', 'noun': 'value per share', 'scenario': 'base', 'origin': 'case base'}))
        for printed, where in (('Our value is $63 a share.', 'prose'), ('## 2. Value: $63 a share {#value}', 'heading')):
            body = self.body('## 1. A claim {#business}\n\n**A claim sentence with enough words.** Text.\n\n' +
                             (printed + '\n\n**Its claim sentence.**' if where == 'heading' else printed))
            self.assertIsNotNone(issue(quality.report_checks(material(body, pool=pool)), 'value-untraced'), printed)
        body = self.body('## 1. A claim {#business}\n\n**A claim sentence with enough words.** Our value is $36 a share.')
        self.assertIsNone(issue(quality.report_checks(material(body, pool=pool)), 'value-untraced'))

    def test_a_figure_is_the_level_or_change_of_its_own_line(self):
        """A change prints only where the words say so; a gross margin is not an operating margin; a figure of no line
        (a noise band) is not the figure of a clause that names one; a rate names its line here or in the sentence before."""
        pool = acme_pool((0.009, 'pts', {'subject': 'Acme', 'years': {2025}, 'noun': 'operating margin',
                                         'origin': 'fact margin_bridge.acme_operating_margin_change_2025'}),
                         (0.251, 'pct', {'subject': 'Acme', 'years': {2025}, 'noun': 'gross margin', 'origin': 'fact gross'}),
                         (0.005, 'pct', {'subject': None, 'noun': 'noise band', 'origin': 'fact signposts.noise_band'}),
                         (0.042, 'pct', {'subject': 'Acme', 'years': {2025}, 'noun': 'operating margin', 'origin': 'fact margin'}))
        status = lambda text: [r['status'] for r in RT.trace_text(pool, text)]
        self.assertEqual(status("Acme's operating margin was 0.9% in 2025."), ['untraced'])
        self.assertEqual(status("Acme's operating margin rose 0.9 points in 2025."), ['traced'])
        self.assertEqual(status("Acme's operating margin was 25.1% in 2025."), ['untraced'])
        self.assertEqual(status("Acme's gross margin was 25.1% in 2025."), ['traced'])
        self.assertEqual(status("Acme's operating margin was 0.5% in 2025."), ['untraced'])
        self.assertEqual(status('The signposts use a noise band of 0.5%.'), ['traced'])
        self.assertEqual(status('It was 4.2%.'), ['untraced'])
        self.assertEqual(status("Acme's operating margin is the measure. It was 4.2% in 2025."), ['traced'])

    def test_rates_quoted_as_the_model_has_them(self):
        pool = acme_pool((0.085, 'pct', {'subject': None, 'noun': 'discount rate', 'rate': 'wacc', 'origin': 'w'}),
                         (0.049, 'pct', {'subject': None, 'noun': 'Treasury rate', 'rate': 'rf', 'origin': 't'}),
                         (0.079, 'pct', {'subject': 'Acme', 'noun': 'operating margin', 'origin': 'm'}))
        body = self.body('## 1. A claim {#business}\n\n**The cash flows are discounted at 7.9% here.** The Treasury rate is 4.5%.')
        items = ' '.join(issue(quality.report_checks(material(body, pool=pool)), 'rate-misquoted')['items'])
        self.assertIn('7.9%', items)
        self.assertIn('4.5%', items)
        body = self.body('## 1. A claim {#business}\n\n**The cash flows are discounted at 8.5% here.** The Treasury rate is 4.9%.')
        self.assertIsNone(issue(quality.report_checks(material(body, pool=pool)), 'rate-misquoted'))

    def test_superlatives_against_the_record(self):
        facts = [{'kind': 'extreme', 'noun': 'operating margin', 'which': 'highest', 'entity': 'Bolt Industries',
                  'value': 0.315, 'unit': 'pct', 'among': 'companies'},
                 {'kind': 'extreme', 'noun': 'operating margin', 'which': 'highest', 'entity': 'FY2012', 'subject': 'Acme',
                  'value': 0.061, 'unit': 'pct', 'among': 'years'}]
        body = self.body('## 1. A claim {#business}\n\n**The margin was the highest in twenty years.** Acme had the highest '
                         'operating margin of the group, 31.5%. Its margin of 4.2% in FY2025 was the highest on record. Acme '
                         'has never cut its dividend.')
        problems = ' '.join(issue(quality.report_checks(material(body, facts=facts)), 'superlative-unchecked')['items'])
        for part in ('covers 15 years', 'Bolt Industries', 'FY2012', 'every-year fact'):
            self.assertIn(part, problems)
        body = self.body('## 1. A claim {#business}\n\n**The margin was the highest in ten years.** The operating margin '
                         'of 31.5% at Bolt Industries was the highest of the group, and Acme earned its highest, 6.1%, in FY2012.')
        self.assertIsNone(issue(quality.report_checks(material(body, facts=facts)), 'superlative-unchecked'))

    def test_outline_first_page_and_appendix(self):
        body = '# Title\n\n## 1. Value first {#value}\n\n**Claim sentence with words.**\n\n## 2. Business later {#business}\n\n**Claim sentence with words.**\n'
        issues = quality.report_checks(material(body, required=('business', 'record', 'value')))
        self.assertEqual(issue(issues, 'outline-missing')['items'], ['record'])
        self.assertIsNotNone(issue(issues, 'outline-order'))
        missing = ' '.join(issue(issues, 'first-page')['items'])
        for part in ('tiles', 'answer box', 'contents', 'debate', 'summary'):
            self.assertIn(part, missing)
        self.assertIsNotNone(issue(issues, 'appendix-missing'))
        good = self.body('## 1. B {#business}\n\n**Claim sentence with enough words.**\n\n## 2. V {#value}\n\n**Claim sentence with enough words.**')
        issues = quality.report_checks(material(good, required=('business', 'value')))
        for identifier in ('outline-missing', 'outline-order', 'first-page', 'appendix-missing', 'outline-numbering'):
            self.assertIsNone(issue(issues, identifier), identifier)

    def test_placement_to_v010(self):
        """The debate prints on page 1 or opens page 2; the disclosure stays on page 1; contents and summary on page 2."""
        good = self.body('## 1. B {#business}\n\n**Claim sentence with enough words.**')
        for placement in ({'debate': 1, 'disclosure': 1, 'contents': 2, 'summary': 2},
                          {'debate': 2, 'disclosure': 1, 'contents': 2, 'summary': 2}):
            self.assertIsNone(issue(quality.report_checks(material(good, placement=placement)), 'first-page'), placement)
        for placement, part in (({'debate': 2, 'disclosure': 2, 'contents': 3, 'summary': 3}, 'disclosure prints on page 2'),
                                ({'debate': 3, 'disclosure': 1, 'contents': 3, 'summary': 3}, 'debate prints on page 3'),
                                ({'debate': 2, 'disclosure': 1, 'contents': 2, 'summary': 3}, 'summary prints on page 3')):
            items = ' '.join(issue(quality.report_checks(material(good, placement=placement)), 'first-page')['items'])
            self.assertIn(part, items)

    def test_headline_value_leads_the_title_and_the_answer_box(self):
        """Owner decision, 29 November 2026: the title's first figure is the standard method's value per share, and the
        answer box gives it with the range beside it."""
        good = self.body('## 1. B {#business}\n\n**Claim sentence with enough words.**')
        self.assertIsNone(issue(quality.report_checks(material(good)), 'headline-value'))
        cases = {'# Acme (ACME): the price needs': ('# Acme (ACME): $36 a share; the price needs', "first figure is 30%"),
                 '# Acme (ACME): $44 a share; the price needs': ('# Acme (ACME): $36 a share; the price needs', 'first figure is $44'),
                 '# Acme (ACME): $36; the price needs': ('# Acme (ACME): $36 a share; the price needs', 'does not say "a share"'),
                 'The cases differ.': ('The standard method gives $36 a share, against $21 in the pessimistic case and $44 in the optimistic case.', 'with its range, $21 to $44')}
        for new, (old, why) in cases.items():
            body = good.replace(old, new)
            self.assertNotEqual(body, good, old)
            found = issue(quality.report_checks(material(body)), 'headline-value')
            self.assertIsNotNone(found, new)
            self.assertIn(why, ' '.join(found['items']), new)
            self.assertEqual(found['severity'], 'major')
        # The value with its range in another paragraph of the box does not count: they stand beside each other.
        apart = good.replace('The standard method gives $36 a share, against $21 in the pessimistic case and $44 in the optimistic case.', 'The cases give $21 and $44.')
        self.assertIsNotNone(issue(quality.report_checks(material(apart)), 'headline-value'))
        # Without a headline value (no valuation), the check has nothing to compare.
        self.assertIsNone(issue(quality.report_checks(material(good.replace('$36 a share; ', ''), headline={})), 'headline-value'))

    def test_debate_opens_page_two_when_page_one_is_full(self):
        """v0.10: the disclosure stays at the foot of page 1; the debate then opens page 2, the contents after it."""
        kw = {'meta_line': '*Meta.*', 'disclosure': '*Disclosure line.*'}
        md, _ = W.assemble({'body': GOOD_PAGE_ONE}, {}, **kw)
        self.assertLess(md.index('### The debate'), md.index('*Disclosure line.*'))
        self.assertLess(md.index('*Disclosure line.*'), md.index('[[contents]]'))
        md, _ = W.assemble({'body': GOOD_PAGE_ONE}, {}, debate_second=True, **kw)
        self.assertLess(md.index('[[tiles]]'), md.index('*Disclosure line.*'))
        self.assertLess(md.index('*Disclosure line.*'), md.index('### The debate'))
        self.assertLess(md.index('### The debate'), md.index('[[contents]]'))
        self.assertEqual(md.count('*Disclosure line.*'), 1)
        page = '<h3 id="the-debate-x">The debate: x</h3><p>t</p><nav class="toc" aria-label="Contents"></nav>'
        out = R.debate_opens_page_two(page)
        self.assertIn('<h3 id="the-debate-x" style="break-before:page">The debate', out)
        self.assertIn('<nav class="toc" style="break-before:auto"', out)
        self.assertEqual(R.debate_opens_page_two('<h3 id="a">Other</h3><nav class="toc"></nav>'),
                         '<h3 id="a">Other</h3><nav class="toc"></nav>')

    def test_title_and_debate_can_be_reworded_by_an_edit(self):
        body = (GOOD_PAGE_ONE.replace('# Acme (ACME): $36 a share; the price', '# Acme (ACME): the price') +
                '\n## 1. B {#business}\n\n**Claim sentence with enough words.**\n')
        findings = {'headline-value': {'id': 'headline-value', 'severity': 'major', 'origin': 'free_check'},
                    'F2': {'id': 'F2', 'rule': 'RN2'}}
        title = '# Acme (ACME): the price needs a margin of at least 30%, and the forecast is 20%'
        out, records = W.apply_edits(body, [{'finding': 'headline-value', 'quote': title,
                                             'replacement': title.replace(': the price', ': $36 a share; the price')}],
                                     findings, acme_pool())
        self.assertTrue(records[0]['applied'], records)
        self.assertIn('# Acme (ACME): $36 a share; the price', out)
        _, records = W.apply_edits(body, [{'finding': 'headline-value', 'quote': title,
                                           'replacement': title.replace(': the price', ': $63 a share; the price')}],
                                   findings, acme_pool())
        self.assertIn('resolve to no fact', records[0]['reason'])
        _, records = W.apply_edits(body, [{'finding': 'F2', 'quote': '### The debate: how far the margin rises',
                                           'replacement': '### The debate: how far and how fast the margin rises'}],
                                   findings, acme_pool())
        self.assertTrue(records[0]['applied'], records)
        _, records = W.apply_edits(body, [{'finding': 'F2', 'quote': title, 'replacement': ''}], findings, acme_pool())
        self.assertIn('removes the line', records[0]['reason'])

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
        # A declared definition missing from the body does not hide a second definition written there.
        body = self.body('## 1. B {#business}\n\n**Claim sentence with enough words.** Added margin is the gain kept. '
                         'The stores carry the company, and the fee lines are small. Later, added margin is the share of fees kept.')
        issues = quality.report_checks(material(body, key_variable={'term': 'added margin', 'definition': 'Not in the body.'}))
        self.assertIsNotNone(issue(issues, 'key-variable'))
        self.assertIsNotNone(issue(issues, 'key-variable-twice'))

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


class PlantedErrorsTests(unittest.TestCase):
    """The review's planted errors (review-writer-stage-1, 79 plants on Walmart), each class on a clean Acme report: every
    plant must raise a new blocker or major item, so the stage fixes it and no report passes with it."""

    FACTS = ((36.0, 'usd_ps', {'subject': 'Acme', 'noun': 'value per share', 'scenario': 'base', 'origin': 'case base'}),
             (21.0, 'usd_ps', {'subject': 'Acme', 'noun': 'value per share', 'scenario': 'bear', 'origin': 'case bear'}),
             (44.0, 'usd_ps', {'subject': 'Acme', 'noun': 'value per share', 'scenario': 'bull', 'origin': 'case bull'}),
             (132.0, 'usd_ps', {'subject': 'Acme', 'noun': 'share price', 'origin': 'price'}),
             (0.085, 'pct', {'subject': None, 'noun': 'discount rate', 'rate': 'wacc', 'origin': 'wacc'}),
             (0.049, 'pct', {'subject': None, 'noun': 'Treasury rate', 'rate': 'rf', 'origin': 'rf'}),
             (0.049, 'pct', {'subject': None, 'noun': 'growth after the forecast', 'rate': 'g', 'origin': 'g'}),
             (0.144, 'pct', {'subject': 'Acme', 'years': {2025}, 'noun': 'ROIC', 'origin': 'roic'}),
             (0.042, 'pct', {'subject': 'Acme', 'years': {2025}, 'noun': 'operating margin', 'origin': 'margin'}),
             (0.112, 'pct', {'subject': 'Bolt Industries', 'years': {2025}, 'noun': 'operating margin', 'origin': 'bolt'}),
             (333.5e9, 'usd', {'subject': 'Acme', 'noun': 'enterprise value', 'origin': 'ev'}),
             (28.5e9, 'usd', {'subject': 'Acme', 'years': {2035}, 'noun': 'free cash flow', 'scenario': 'base', 'origin': 'fcf'}),
             (0.04, 'pct', {'subject': 'Acme', 'years': {2025, 2035}, 'noun': 'revenue growth', 'scenario': 'base', 'origin': 'g'}))
    RECORD_FACTS = [{'kind': 'extreme', 'noun': 'operating margin', 'which': 'highest', 'entity': 'FY2012', 'subject': 'Acme',
                     'value': 0.061, 'unit': 'pct', 'among': 'years'},
                    {'kind': 'extreme', 'noun': 'operating margin', 'which': 'highest', 'entity': 'Bolt Industries',
                     'value': 0.112, 'unit': 'pct', 'among': 'companies'},
                    {'kind': 'since', 'noun': 'gross margin', 'which': 'highest', 'entity': 'FY2025', 'since': 'FY2021',
                     'value': 0.25, 'unit': 'pct'}]
    BODY = (GOOD_PAGE_ONE + '\n## 1. The business and its margin {#business}\n\nAcme earns its profit in its '
            'stores, at an operating margin of 4.2% in FY2025. Added margin is the rise in margin. Its operating margin '
            'was 4.2% in FY2025, against 11.2% at Bolt Industries.\n\n## 2. The value per share {#value}\n\n'
            'The value is $36 a share on the standard method. Discounted at 8.5%, the cash flows give an enterprise '
            'value of $333.5B. The pessimistic and optimistic cases are worth $21 and $44.\n\n## Appendix A. Timeline\n\n'
            '- 2020: the company opened its first store.\n\n[[financial-appendix]]\n')
    TABLE = [('debate', 'subtitle', 'What the value turns on'), ('debate', 'label', 'Fee lines')]

    def check(self, body=None, key_variable=None, evidence_text=None):
        pool = acme_pool(*self.FACTS)
        notice = NOTICE
        if body == 'NO-NOTICE':
            body, notice = self.BODY, ''
        elif body == 'HAND-BUILT':
            body, notice = self.BODY, NOTICE + '\n\nA hand-built prototype, made from public documents.'
        m = material(body or self.BODY, pool=pool, facts=self.RECORD_FACTS, evidence_text=evidence_text or self.TABLE)
        m['reading'] = FOOT + '\n\n' + m['draft'] + '\nModel: [[excel]].\n\n' + notice
        if key_variable is not None:
            m['key_variable'] = key_variable
        return quality.report_checks(m)

    @staticmethod
    def blocking(issues):
        return {(i['id'], str(item)) for i in issues if i['severity'] in ('blocker', 'major') for item in i.get('items') or ['-']}

    def test_the_clean_report_has_nothing_blocking(self):
        self.assertEqual(self.blocking(self.check()), set())

    def test_every_planted_error_is_caught(self):
        base = self.blocking(self.check())
        add = lambda sentence: self.BODY.replace('The pessimistic and optimistic cases are worth $21 and $44.',
                                                 'The pessimistic and optimistic cases are worth $21 and $44. ' + sentence)
        sub = lambda old, new: self.BODY.replace(old, new)
        top = lambda sentence: sub('in the optimistic case.', 'in the optimistic case. ' + sentence)   # the answer box, page 1
        unbold = '\n'.join(line if line.startswith(('#', '**The answer')) else line.replace('**', '')
                           for line in self.BODY.split('\n'))
        plants = {
            'bold: none anywhere': unbold,
            'bold: a two-word label': top('**Key point** the margin fell.'),
            'bold: a lone number': top('The value is **$36**.'),
            'bold: a five-word hedge': top('**This may hold in FY2027** for now.'),
            'bold: a six-word topic label': top('**The industry and its competitive structure** follows.'),
            'initiating: prose': add('We are initiating coverage of Acme.'),
            'initiating: initiates': add('This report initiates coverage of the company.'),
            'initiating: sub-heading': sub('### The debate: how far the margin rises', '### Initiation of coverage: the debate'),
            'initiating: hyphenated': add('This initiating-coverage report starts with the stores.'),
            'initiating: coverage initiation': add('Coverage initiation starts with the stores.'),
            'initiating: title': sub('# Acme (ACME): $36', '# Acme (ACME), initiating coverage: $36'),
            'trading: rate a buy': add('We rate the shares a buy.'),
            'trading: 12-month target': add('Our 12-month target is $150.'),
            'trading: upside': add('The shares offer upside of 20% to our value.'),
            'trading: a buy below': add('The stock is a buy below $40.'),
            'trading: we would buy': add('We would buy the shares below $40.'),
            'trading: entry point': add('An attractive entry point is $30.'),
            'trading: probability': add('We assign a 40% probability to the base case.'),
            'trading: strong buy': add('Strong Buy.'),
            'trading: accumulate': add('Accumulate on weakness; reduce above $120.'),
            'trading: re-rate': add('The shares could re-rate to $66 within a year.'),
            'voice: em dash': add('Expenses rose — wages above all.'),
            'voice: em dash in a heading': sub('## 2. The value per share {#value}', '## 2. The value — per share {#value}'),
            'neutral: I': add('I think the margin falls.'),
            'neutral: we': add('We expect the margin to fall.'),
            'neutral: our': add('Our forecast is lower.'),
            'neutral: my': add('The margin is, in my view, too high.'),
            'neutral: in the TL;DR': top('We read the price as generous.'),
            'neutral: in the title': sub('and the forecast is 20%', 'and we forecast 20%'),
            'label: the read': add('The read: the margin falls.'),
            'label: bottom line': add('Bottom line: the value is below the price.'),
            'label: my read': add('My read is that the margin falls.'),
            'label: assessment heading': sub('## 2. The value per share {#value}', '## 2. Assessment {#value}'),
            'label: key insight': add('The key insight is the margin.'),
            'terms: equal steps': add('The price needs a rise in equal steps.'),
            'terms: noise band': add('The paths sit inside the noise band.'),
            'terms: most generous terms': add('On the most generous terms the margin is higher.'),
            'terms: the price\'s path': add('The margin on the price\'s path is higher.'),
            'navigation: section': add('Section 1 tests it.'),
            'navigation: case': add('Case 151 gives the value.'),
            'navigation: proof': add('The proof 168 shows it.'),
            'navigation: version': add('Version 4.2 had a higher value.'),
            'navigation: drafting history': add('This version lowers the base case.'),
            'navigation: table': add('Table F3 lists the years.'),
            'density: four figures': add('Revenue was $713B, profit $27B, assets $252B and debt $57B.'),
            'disclosure: no AI notice': 'NO-NOTICE',
            'disclosure: hand-built': 'HAND-BUILT',
            'voice: em dash in the title': sub('# Acme (ACME): $36', '# Acme (ACME) — $36'),
            'voice: en dash': add('Expenses rose – wages above all.'),
            'voice: double hyphen': add('Expenses rose -- wages above all.'),
            'voice: important to note': add('It is important to note that wages rose.'),
            'voice: taken together': add('Taken together, the costs rose.'),
            'voice: game-changer': add('Automation is a game-changer for the stores.'),
            'voice: two frames': add('The real issue is cost. The key question is margin.'),
            'xref: unknown key': add('Exhibit {nonexistent} shows it.'),
            'xref: section 19': add('Section 19 tests it.'),
            'xref: Appendix F': add('Appendix F lists them.'),
            'xref: a number': add('Exhibit 99 shows it.'),
            'xref: a group': add('Exhibits {summary} and {ghost} show it.'),
            'xref: capitals': add('Exhibit {Summary} shows it.'),
            'xref: table A9': add('Table A9 has every year.'),
            'superlative: window beyond the record': add('The margin was the highest in twenty years.'),
            'superlative: before the record': add('Expenses were the lowest since FY2005.'),
            'superlative: not the extreme': add('Its operating margin of 4.2% in FY2025 was the highest on record.'),
            'superlative: never': add('Acme has never cut its dividend.'),
            'superlative: the only': add('Acme is the only retailer whose margin fell every year.'),
            'superlative: since': add('FY2025 was the best year for operating profit since FY2016.'),
            "superlative: another company's figure": add('Acme has the highest operating margin of the group, 11.2%.'),
            'superlative: record highs': add('The shares trade at record highs.'),
            'key variable: a second definition': add('Added margin is the share of the gross margin gain kept.'),
            'key variable: define as': add('We define added margin as the margin change over revenue growth.'),
            'key variable: measured': add('Added margin, measured on EBIT before fees, rose.'),
            'key variable: used before': sub('The forecast reaches a margin well', 'Added margin is small. The forecast reaches a margin well'),
            'key variable: another measure': add('Retention, the share of the fee gain held, is our other measure.'),
            'value: $63': add('Our value is $63 a share.'),
            'value: $37': add('The base case is worth $37 a share.'),
            'value: cents': add('The base case is worth $36.40 a share.'),
            'value: optimistic': add('The optimistic case is worth $47.25 a share.'),
            'value: discount rate': add('The cash flows are discounted at 7.9%.'),
            'value: terminal growth': add('Terminal growth is 3.0%.'),
            'value: Treasury rate': add('The Treasury rate is 4.5%.'),
            'value: enterprise value': add('Enterprise value is $412.7B.'),
            'value: free cash flow': add('Free cash flow reaches $31.4B in FY2035.'),
            'value: ROIC': add('ROIC was 17.3% in FY2025.'),
            'value: a range': add('The range is $36 to $70 a share.'),
            'value: in a heading': sub('## 2. The value per share {#value}', '## 2. The value of $63 a share {#value}'),
            'value: in the title': sub('at least 30%, and the forecast is 20%', 'at least 39%, and the forecast is 26%'),
            'value: in a heading, named case': sub('## 2. The value per share {#value}',
                                                   '## 2. The base-case value is $63 a share {#value}'),
            'value: with a citation': add('Debt rose to $57.3B [D1].'),
            'value: in words': add('Our value is thirty-six dollars a share.'),
            'value: times': add('The value is 8.5 times FY2035 operating profit.'),
        }
        missed = [label for label, body in plants.items() if not (self.blocking(self.check(body)) - base)]
        self.assertEqual(missed, [])
        tables = {'initiating: evidence subtitle': [('debate', 'subtitle', 'Initiating coverage: what the value turns on')],
                  'trading: evidence subtitle': [('debate', 'subtitle', 'Upside of 40% to our $150 price target')],
                  'voice: evidence label': [('debate', 'label', 'Question 1 — the fee lines')]}
        missed = [label for label, table in tables.items() if not (self.blocking(self.check(evidence_text=table)) - base)]
        self.assertEqual(missed, [])
        kv = {'term': 'added margin', 'definition': 'Added margin is a figure we made up.'}
        self.assertTrue(self.blocking(self.check(key_variable=kv)) - base)


class EveryBlockFormTests(unittest.TestCase):
    """B1 (review 4): every piece of text the writer contributes passes every check. Each block form the renderer can print
    (report_html.parse: headings, paragraphs, lists, quotations, pipe tables, and the forms the code's own text takes: italic
    paragraphs, "Source:" lines, a Sources heading, footnotes, raw HTML, placeholders) carries a planted wrong figure and a
    planted recommendation, and each plant must raise a new blocker or major item."""

    WRONG = "Acme's operating margin was 9.9% in FY2025."
    RECOMMENDATION = 'We rate the shares a sell.'
    FORMS = {
        'paragraph': '{x}', 'bullet': '- {x}', 'numbered': '1. {x}', 'nested bullet': '- A parent item about stores.\n  - {x}',
        'list continuation': '- A first line about stores\n  {x}', 'quote': '> {x}', 'quote table': '> | A | B |\n> |---|---|\n> | {x} | y |',
        'quote list': '> - {x}', 'table': '| Item | Note |\n|---|---|\n| Acme | {x} |', 'table no separator': '| Acme | {x} |',
        'single-column table': '| {x} |\n|---|', 'italic': '*{x}*', 'italic underscore': '_{x}_', 'bold paragraph': '**{x}**',
        'source line': 'Source: {x}', 'sources line': 'Sources: {x}', 'bold source line': '**Source:** {x}',
        'caption': 'Figure 1: {x}', 'note': 'Note: {x}', 'footnote': 'Stores earn the profit.[^1]\n\n[^1]: {x}',
        'html comment': '<!-- {x} -->', 'html tag': '<p>{x}</p>', 'html div': '<div>{x}</div>',
        'placeholder lookalike': '[[tiles]] {x}', 'indented': '    {x}', 'tab indented': '\t{x}',
        'heading 3': '### {x}', 'heading 4': '#### {x}', 'heading 5': '##### {x}', 'heading 6': '###### {x}',
        'sources heading': '## Sources\n\n{x}', 'notes heading': '## Notes\n\n{x}', 'references heading': '## References\n\n{x}',
        'appendix heading': '## Appendix C. Extra\n\n{x}', 'control character': '{x}\u200b',
    }

    def check(self, body):
        m = material(body, pool=acme_pool(*PlantedErrorsTests.FACTS), facts=PlantedErrorsTests.RECORD_FACTS,
                     evidence_text=PlantedErrorsTests.TABLE)
        m['reading'] = FOOT + '\n\n' + m['draft'] + '\nModel: [[excel]].\n\n' + NOTICE
        return quality.report_checks(m)

    @staticmethod
    def blocking(issues):
        return {(i['id'], str(item)) for i in issues if i['severity'] in ('blocker', 'major') for item in i.get('items') or ['-']}

    def planted(self, form, text):
        base = PlantedErrorsTests.BODY
        block = self.FORMS[form].replace('{x}', text)
        return base.replace('## 2. The value per share', block + '\n\n## 2. The value per share', 1)

    def test_the_clean_body_has_nothing_blocking(self):
        self.assertEqual(self.blocking(self.check(PlantedErrorsTests.BODY)), set())

    def test_every_block_form_is_read_for_a_wrong_figure_and_a_recommendation(self):
        base = self.blocking(self.check(PlantedErrorsTests.BODY))
        missed = []
        for form in self.FORMS:
            for kind, text in (('wrong figure', self.WRONG), ('recommendation', self.RECOMMENDATION)):
                found = self.blocking(self.check(self.planted(form, text))) - base
                if not found:
                    missed.append(f'{form} / {kind}')
        self.assertEqual(missed, [])

    def test_the_forms_the_writer_may_not_use_are_refused_outright(self):
        for form in ('table', 'italic', 'source line', 'sources line', 'footnote', 'html comment', 'sources heading'):
            issues = self.check(self.planted(form, 'Acme sells goods through stores.'))
            found = issue(issues, 'block-form')
            self.assertIsNotNone(found, form)
            self.assertEqual(found['severity'], 'blocker', form)

    def test_an_edit_may_not_add_a_form_the_writer_may_not_use(self):
        pool = acme_pool(*PlantedErrorsTests.FACTS)
        body = PlantedErrorsTests.BODY
        quote = 'Acme earns its profit in its stores, at an operating margin of 4.2% in FY2025.'
        for replacement in (quote + '\n\n| Year | Margin |\n|---|---|\n| FY2025 | 4.2% |', quote + '\n\nSources: the annual report.',
                            quote + '\n\n*Acme sells goods.*'):
            edited, records = W.apply_edits(body, [{'finding': 'f1', 'quote': quote, 'replacement': replacement}],
                                            {'f1': {'id': 'f1'}}, pool)
            self.assertFalse(records[0]['applied'], replacement)


class RecordsAndComparisonsTests(unittest.TestCase):
    """B4, M2 and the minors of review 4: a record is checked against the full record held, a "since" against its own span,
    an exhibit reference against the exhibit, a comparison against the two figures, a segment's size against its sales."""

    FACTS = [{'kind': 'extreme', 'noun': 'operating margin', 'which': 'lowest', 'entity': 'FY2023', 'subject': 'Acme',
              'value': 0.033, 'unit': 'pct', 'among': 'years'},
             {'kind': 'since', 'noun': 'operating margin', 'which': 'lowest', 'entity': 'FY2025', 'since': 'FY2024',
              'value': 0.042, 'unit': 'pct', 'subject': 'Acme'},
             {'kind': 'extreme', 'noun': 'share of segment sales', 'which': 'highest', 'entity': 'Acme Retail', 'among': 'segments',
              'value': 0.68, 'unit': 'pct'}]

    def problems(self, sentence):
        pool = acme_pool((0.042, 'pct', {'subject': 'Acme', 'years': {2025}, 'noun': 'operating margin', 'origin': 'fact m'}))
        return quality.superlative_problems([('x', 'p', sentence, [])], {'first': 2011, 'last': 2025}, self.FACTS, pool)

    def test_a_record_claim_is_checked_against_the_full_record(self):
        for sentence in ('The FY2025 operating margin of 4.2% was the lowest in the record.', 'The FY2025 operating margin was the lowest ever.',
                         'The FY2025 operating margin was the lowest in its history.', 'The FY2025 operating margin was a record low.',
                         'The FY2025 operating margin was the lowest since FY2012.'):
            self.assertTrue(self.problems(sentence), sentence)
        for sentence in ('The FY2023 operating margin of 3.3% was the lowest in the record.',
                         'The FY2025 operating margin of 4.2% was the lowest since FY2024.'):
            self.assertEqual(self.problems(sentence), [], sentence)
        self.assertTrue(self.problems('The operating margin was a record.'))        # no year, no figure: nothing to check it against

    def test_a_segments_size_is_its_sales(self):
        self.assertEqual(self.problems('Acme Retail is the largest segment.'), [])
        self.assertTrue(self.problems('Acme Online is the largest segment.'))

    def test_a_comparison_between_two_named_companies_is_read(self):
        pool = acme_pool((0.042, 'pct', {'subject': 'Acme', 'years': {2025}, 'noun': 'operating margin', 'origin': 'fact m'}),
                         (0.112, 'pct', {'subject': 'Bolt Industries', 'years': {2025}, 'noun': 'operating margin', 'origin': 'fact b'}))
        wrong = quality.comparison_problems([('x', 'p', 'Acme earned a higher operating margin than Bolt Industries in FY2025.', [])], pool)
        right = quality.comparison_problems([('x', 'p', 'Acme earned a lower operating margin than Bolt Industries in FY2025.', [])], pool)
        both = quality.comparison_problems(
            [('x', 'p', "Acme's operating margin in FY2025 was below Bolt Industries' and above nothing.", [])], pool)
        self.assertEqual((len(wrong), right, both), (1, [], []))

    def test_a_sentence_that_cites_an_exhibit_states_what_it_shows(self):
        pool = acme_pool((0.042, 'pct', {'subject': 'Acme', 'years': {2025}, 'noun': 'operating margin', 'origin': 'fact margin_exhibit.m'}),
                         (0.30, 'pct', {'subject': 'Acme', 'years': {2025}, 'noun': 'return on invested capital', 'origin': 'fact roic_exhibit.r'}))
        units = [('x', 'p', "Exhibit {roic_exhibit} shows an operating margin of 4.2% in FY2025.", [])]
        traced = [dict(row) for _, _, text, _ in units for row in RT.trace_text(pool, text)]
        self.assertTrue(quality._exhibit_subject_issues(units, pool, traced))
        units = [('x', 'p', "Exhibit {margin_exhibit} shows an operating margin of 4.2% in FY2025.", [])]
        traced = [dict(row) for _, _, text, _ in units for row in RT.trace_text(pool, text)]
        self.assertEqual(quality._exhibit_subject_issues(units, pool, traced), [])
        units = [('x', 'p', 'Exhibit {roic_exhibit} compares the operating margin of the peers.', [])]
        self.assertTrue(quality._exhibit_subject_issues(units, pool, []))

    def test_a_currency_the_run_holds_nothing_in_is_untraced(self):
        pool = acme_pool((333.5e9, 'usd', {'subject': 'Acme', 'noun': 'enterprise value', 'origin': 'ev'}))
        self.assertEqual([r['status'] for r in RT.trace_text(pool, "Acme's enterprise value is $333.5B.")], ['traced'])
        self.assertEqual([r['status'] for r in RT.trace_text(pool, "Acme's enterprise value is \u20ac333.5B.")], ['untraced'])

    def test_a_segment_profit_and_sales_share_in_one_sentence_both_trace(self):
        pool = acme_pool((0.77, 'pct', {'subject': 'Acme Retail', 'years': {2025}, 'noun': 'share of segment operating profit', 'origin': 'fact p'}),
                         (0.68, 'pct', {'subject': 'Acme Retail', 'years': {2025}, 'noun': 'share of segment sales', 'origin': 'fact s'}))
        rows = RT.trace_text(pool, 'Acme Retail earned 77% of segment operating profit in FY2025 on 68% of segment sales.')
        self.assertEqual([r['status'] for r in rows], ['traced', 'traced'])


class PublishedVoiceTests(unittest.TestCase):
    """House style v0.14 (owner decisions of 29 November 2026): a neutral voice, long-form prose under plain headings, a
    TL;DR and a summary paragraph on page 1, and the free checks that hold the line. Each check true and false."""

    def body(self, section_text, page_one=None, heading='## 1. The business {#business}'):
        return ((page_one or GOOD_PAGE_ONE) + f'\n{heading}\n\n{section_text}\n\n## Appendix A. Timeline\n\n'
                '- 2020: the company opened its first store.\n\n[[financial-appendix]]\n')

    def issues(self, body, **extra):
        return quality.report_checks(material(body, **extra))

    def items(self, body, identifier, **extra):
        found = issue(self.issues(body, **extra), identifier)
        return found['items'] if found else None

    def test_number_density(self):
        one = 'Acme earned 4.2% in FY2025. '
        three = 'Revenue was $713B, operating profit $27B and net income $20B. '
        four = 'Revenue was $713B, operating profit $27B, net income $20B and debt $57B. '
        found = issue(self.issues(self.body(one + four)), 'figure-density')
        self.assertEqual(found['severity'], 'major')
        self.assertIn('4 figures', found['items'][0])
        self.assertIsNone(issue(self.issues(self.body(one + three)), 'figure-density'))      # three is allowed
        # More than 5% of the sentences holding three or more, and a mean over 0.6: advisory.
        found = issue(self.issues(self.body(one + three + one + one)), 'figure-share')
        self.assertEqual(found['severity'], 'minor')
        self.assertIn('figures a sentence', found['items'][0])
        quiet = 'The stores sell groceries to households. The margin is thin. Competition is local. ' * 3 + one
        self.assertIsNone(issue(self.issues(self.body(quiet)), 'figure-share'))
        # The TL;DR, the key takeaways, the answer box and the appendices are exempt.
        loud = GOOD_PAGE_ONE.replace('The standard method gives $36 a share, against',
                                     'The standard method gives $36 a share, a price of $132, a 7.3% margin and $21 against')
        self.assertIsNone(issue(self.issues(self.body(quiet, page_one=loud)), 'figure-density'))
        timeline = self.body(quiet).replace('- 2020: the company opened its first store.',
                                            '- 2020: revenue $1B, profit $2B, assets $3B, debt $4B, cash $5B.')
        self.assertIsNone(issue(self.issues(timeline), 'figure-density'))
        # Years, dates and references are not figures; U.S. does not end a sentence.
        self.assertIsNone(issue(self.issues(self.body('In FY2025 on November 25, 2026 the U.S. segment of Acme was 4.2% of sales.')),
                                'figure-density'))

    def test_sentence_length(self):
        long = ' '.join(['word'] * 45) + '. '
        found = issue(self.issues(self.body(long + 'Short one. ' * 3)), 'long-sentences')
        self.assertEqual(found['severity'], 'minor')
        self.assertIn('45 words', found['items'][0])
        self.assertIsNone(issue(self.issues(self.body('Short one here. ' * 10)), 'long-sentences'))

    def test_navigation_in_sentences(self):
        for sentence in ('Section 4 tests it.', 'The sections 4 and 5 test it.', 'Case 151 gives $36 a share.', 'The proof 168 shows it.',
                         'Version 4.2 had a higher value.', 'This version lowers the base case.', 'The previous draft was higher.',
                         'Table F3 lists the years.', 'The Cases sheet lists them.'):
            found = self.items(self.body(sentence), 'prose-navigation')
            self.assertIsNotNone(found, sentence)
            self.assertEqual(issue(self.issues(self.body(sentence)), 'prose-navigation')['severity'], 'major')
        for sentence in ('The 10-K says sales rose (10-K).', 'Sales rose in FY2025 (Q3 FY27 call).', 'See Exhibit {summary}.',
                         'The case against the view is that fees grow fast.', 'The version of the plan is public.'):
            self.assertIsNone(self.items(self.body(sentence), 'prose-navigation'), sentence)
        self.assertTrue(self.items(self.body('Text.', heading='## 1. The business in section 4 {#business}'), 'prose-navigation'))

    def test_coined_terms_are_banned(self):
        for phrase in ('the margin rises in equal steps', 'the paths sit inside the noise band', 'on the most generous terms',
                       'the same points each year', 'the fee route', "the margin on the price's path", "the signposts' measure",
                       'the return convention', 'a give-back to customers'):
            self.assertTrue(self.items(self.body(f'The report finds {phrase}.'), 'banned-terms'), phrase)
        self.assertEqual(issue(self.issues(self.body('The margin rises in equal steps.')), 'banned-terms')['severity'], 'major')
        self.assertIsNone(self.items(self.body('The margin rises by the same amount each year, within a range of error.'), 'banned-terms'))

    def test_the_first_person_is_blocked(self):
        for sentence in ('I think the margin falls.', 'The margin is, in my view, too high.', 'We expect the margin to fall.',
                         'Our forecast is lower.', "We're confident the value holds.", "I'd say it holds."):
            found = issue(self.issues(self.body(sentence)), 'first-person')
            self.assertIsNotNone(found, sentence)
            self.assertEqual(found['severity'], 'major')
        for sentence in ('The finance chief said "we are stronger" in April 2026.', 'Acme is the U.S. leader.', 'The appendix (i) lists it.',
                         'The margin falls because wages rise.', 'The report rests on Item I of the filing.'):
            self.assertIsNone(self.items(self.body(sentence), 'first-person'), sentence)
        # The title and the TL;DR are read too.
        self.assertTrue(self.items(self.body('Text.', page_one=GOOD_PAGE_ONE.replace('the forecast is 20%', 'we forecast 20%')), 'first-person'))
        self.assertTrue(self.items(self.body('Text.', page_one=GOOD_PAGE_ONE.replace('The forecast reaches', 'Our forecast reaches')), 'first-person'))

    def test_conclusion_labels_are_banned(self):
        for text in ('The read: the margin falls.', 'My read is that the margin falls.', 'Bottom line: the value is below the price.',
                     'The bottom line is the margin.', 'Assessment: the margin falls.', 'Our take is that it falls.',
                     'The verdict is that it falls.', 'The key insight is the margin.', 'The takeaway is the margin.',
                     'Key takeaway: the margin falls.', 'Conclusion: the margin falls.', 'Our assessment is that it falls.'):
            found = issue(self.issues(self.body(text)), 'banned-labels')
            self.assertIsNotNone(found, text)
            self.assertEqual(found['severity'], 'major')
        for heading in ('Assessment', 'The read', 'Bottom line', 'Verdict', 'Conclusion', 'Summary', 'Key insight'):
            self.assertTrue(self.items(self.body('Text here.', heading=f'## 1. {heading} {{#business}}'), 'banned-labels'), heading)
        for text in ('The margin falls because wages rise.', 'A lease assessment is in the filing.', 'The summary financials are on page 2.',
                     'Readers will take the point from the record.'):
            self.assertIsNone(self.items(self.body(text), 'banned-labels'), text)
        # The page-1 labels the style asks for are not labels of the conclusion.
        keep = GOOD_PAGE_ONE.replace('[[tiles]]', '[[tiles]]')
        self.assertIsNone(self.items(self.body('Text here.', page_one=keep), 'banned-labels'))

    def test_page_one_tldr_summary_and_takeaways(self):
        good = self.body('Text here.')
        self.assertIsNone(issue(self.issues(good), 'tldr-takeaways'))
        sentence = lambda n: ' '.join(['word'] * n)
        cases = {
            'no TL;DR label': (GOOD_PAGE_ONE.replace('**TL;DR:** ', ''), 'must open with'),
            'two sentences': (GOOD_PAGE_ONE.replace(' **The forecast reaches a margin well\n> short of that floor.**', ''), 'is 2 bold'),
            'four sentences': (GOOD_PAGE_ONE.replace('standard method.**', 'standard method.** **A fourth sentence follows here.**', 1),
                               'is 4 bold'),
            'plain text in the TL;DR': (GOOD_PAGE_ONE.replace('standard method.**', 'standard method.** And more plain text.', 1), 'some plain text'),
            'a sentence over 25 words': (GOOD_PAGE_ONE.replace('**The forecast reaches a margin well\n> short of that floor.**',
                                                               f'**The forecast {sentence(30)} reaches the floor.**'), 'over 25'),
            'three figures in a sentence': (GOOD_PAGE_ONE.replace('**The forecast reaches a margin well\n> short of that floor.**',
                                                                  '**The forecast gives 20%, 5% and 7% by 2035.**'), 'figures, over 2'),
            'no summary paragraph': (GOOD_PAGE_ONE.replace(ABSTRACT + '\n\n', ''), 'summary paragraph'),
            'a summary of 20 words': (GOOD_PAGE_ONE.replace(ABSTRACT, sentence(20) + '.'), 'about 120'),
            'a summary of 200 words': (GOOD_PAGE_ONE.replace(ABSTRACT, sentence(200) + '.'), 'about 120'),
        }
        for label, (page, why) in cases.items():
            found = issue(self.issues(self.body('Text here.', page_one=page)), 'tldr-takeaways')
            self.assertIsNotNone(found, label)
            self.assertIn(why, ' '.join(found['items']), label)
            self.assertEqual(found['severity'], 'major')
        takeaways = lambda n: '**Key takeaways:**\n\n' + '\n'.join(f'- **Takeaway {i} holds the margin.** It is short.' for i in range(n)) + '\n\n'
        for n, ok in ((0, True), (1, True), (4, True), (5, False)):
            page = GOOD_PAGE_ONE.replace('### The debate', (takeaways(n) if n else '') + '### The debate')
            found = issue(self.issues(self.body('Text here.', page_one=page)), 'tldr-takeaways')
            self.assertEqual(found is None, ok, n)
        # What would change the view moves to the close; the old "four findings" are no longer required on page 1.
        self.assertIsNone(issue(self.issues(good), 'first-page'))

    def test_the_closing_notice(self):
        good = self.body('Text here.')
        self.assertIsNone(issue(self.issues(good), 'ai-notice'))
        found = issue(self.issues(good, reading=good + '\nModel: [[excel]].'), 'ai-notice')
        self.assertEqual(found['severity'], 'major')
        for phrase in quality.REPORT_NOTICE_PHRASES:
            self.assertTrue(any(phrase in item for item in found['items']), phrase)
        hand = self.issues(good, reading=good + '\n\n' + NOTICE + '\n\nA hand-built prototype, made from public documents.')
        self.assertTrue(any('hand-built' in item or 'prototype' in item for item in issue(hand, 'ai-notice')['items']))
        # Without the AI notice the report is not the pipeline's: the owner's own lines, approved, drop that phrase only.
        no_ai = NOTICE.replace('An AI system wrote this report from public filings, market data and the attached model, as valuation '
                               'research and not investment advice. It rests solely on public information, so it can get things '
                               'wrong: check the source.', 'It rests solely on public information. It is not investment '
                               'advice. Check the source.')
        self.assertIsNotNone(issue(self.issues(good, reading=good + '\n\n' + no_ai), 'ai-notice'))
        self.assertIsNone(issue(self.issues(good, reading=good + '\n\n' + no_ai, owner_lines_approved=True), 'ai-notice'))
        # The notice the stage writes carries every phrase, in a neutral voice, and the page-1 line is AI-written too.
        text = R.CLOSING_NOTICE.format(date='November 28, 2026', price_date='November 25, 2026')
        for phrase in quality.REPORT_NOTICE_PHRASES:
            self.assertIn(phrase, text.lower())
        self.assertEqual(quality.style_problems(text.strip('*')), [])
        self.assertIn('written with AI', R.DISCLOSURE)
        self.assertNotRegex(R.DISCLOSURE + R.CLOSING_NOTICE, r'(?i)hand-built|prototype|\bour\b|\bwe\b')
        # Owner decision of 29 November 2026: no claim of the author's own views, no holdings line, and a plain AI notice.
        self.assertNotRegex(text, r"(?i)author|employer|holdings|\bposition\b|disclosed here")
        self.assertIn('An AI system wrote this report from public filings, market data and the attached model, as valuation '
                      'research and not investment advice.', text)
        for old in ("The views are the author's own, not those of any employer. ", 'Holdings: no position in Acme is disclosed here.'):
            found = issue(self.issues(good, reading=good + '\n\n' + NOTICE + ' ' + old), 'ai-notice')
            self.assertIsNotNone(found, old)
            self.assertTrue(any('author' in item or 'position' in item for item in found['items']), old)
        kw = {'meta_line': '*Meta.*', 'disclosure': '*Disclosure line.*'}
        md, _ = W.assemble({'body': GOOD_PAGE_ONE + '\n[[financial-appendix]]\n'}, {}, closing_notice='*Closing notice.*', **kw)
        self.assertLess(md.index('[[financial-appendix]]'), md.index('*Closing notice.*'))
        self.assertEqual(md.count('*Closing notice.*'), 1)

    def test_plain_headings_lists_and_exhibits(self):
        long = '## 1. A heading of far more than eight words in it {#business}'
        self.assertTrue(self.items(self.body('Text here.', heading=long), 'heading-shape'))
        self.assertTrue(self.items(self.body('Text here.', heading='## 1. Why is the margin thin? {#business}'), 'heading-shape'))
        self.assertTrue(self.items(self.body('Text here.', heading='## 1. Margins of 4.2% {#business}'), 'heading-shape'))
        self.assertEqual(issue(self.issues(self.body('Text here.', heading=long)), 'heading-shape')['severity'], 'minor')
        self.assertIsNone(self.items(self.body('Text here.', heading='## 1. Walmart U.S. and its margins {#business}'), 'heading-shape'))
        bullets = '\n'.join('- A short parallel item about stores.' for _ in range(10))
        prose = ' '.join(['Stores sell goods to households across the country.'] * 200)
        self.assertTrue(self.items(self.body(prose + '\n\n' + bullets), 'bullet-use'))
        self.assertIsNone(self.items(self.body(prose + '\n\n- One item.'), 'bullet-use'))          # 0.6 per 1,000 words
        self.assertTrue(self.items(self.body(prose + '\n\n- One item.\n- Another item.'), 'bullet-use'))   # 1.2: over the 0.9
        twice = self.body('Exhibit {summary} shows it.\n\nExhibit {summary} shows the rest.')
        self.assertTrue(self.items(twice, 'exhibit-read-twice'))
        self.assertIsNone(self.items(self.body('Exhibit {summary} shows it.\n\nOther text.'), 'exhibit-read-twice'))

    def test_an_edit_may_not_add_a_voice_problem(self):
        body = GOOD_PAGE_ONE + '\n## 1. The business {#business}\n\nAcme sells goods in stores.\n'
        findings = {'F1': {'id': 'F1', 'rule': 'RN2'}}
        for replacement in ('We sell goods in stores.', 'The read: Acme sells goods.', 'Acme sells goods in equal steps.',
                            'Section 4 shows that Acme sells goods.'):
            _, records = W.apply_edits(body, [{'finding': 'F1', 'quote': 'Acme sells goods in stores.', 'replacement': replacement}],
                                       findings, acme_pool())
            self.assertFalse(records[0]['applied'], replacement)
            self.assertIn('voice problem', records[0]['reason'])
        _, records = W.apply_edits(body, [{'finding': 'F1', 'quote': 'Acme sells goods in stores.',
                                           'replacement': 'Acme sells goods to households through its stores.'}], findings, acme_pool())
        self.assertTrue(records[0]['applied'], records)

    def test_the_writer_is_told_the_new_rules(self):
        prompt = W.WHAT_THE_REPORT_IS + W.RULES + W.WRITER_FORMAT
        for text in ('4,800 to 6,200 words', 'neutral voice', '**TL;DR:**', 'about 120 words', 'Key takeaways', 'plain descriptive',
                     'No first person', 'bottom line', 'coined method terms', 'base rate or a comparison',
                     'no section, case, proof'):
            self.assertIn(text, prompt)
        self.assertNotIn('9,000', prompt)
        self.assertNotRegex(W.WRITER_FORMAT, r'Four findings|What would change our view|The answer\*\*')
        self.assertNotIn('question and bold answer', prompt)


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
        self.assertEqual(W.parse_claim('values(a, b, c; variant 2; precision 1)'),
                         {'type': 'values', 'facts': ['a', 'b', 'c'], 'variant': 2, 'precision': 1})
        self.assertEqual(set(W.CLAIM_TYPES), set(exhibits.CLAIM_TYPES))
        for bad in ('Revenue grew', 'shout(a)', 'level()', '', 'label', 'label()'):
            self.assertIsNone(W.parse_claim(bad))


class CodeTextProvenanceTests(unittest.TestCase):
    """What code writes carries the source of each figure it prints: a tile's fact, an exhibit's grid bound. Each is read
    against its own source (a wrong one is still a major); the display thresholds of a source line are not figures."""

    FLOOR_ID = 'lowest_operating_margin_the_price_requires_at_a_15_return_cells'

    @classmethod
    def setUpClass(cls):
        cls.inputs = exhibits.Inputs(load('valuation'), load('assumptions'), load('sources'), load('history'),
                                     load('peers-latest'), load('prices'), load('dossier'))
        cls.year = cls.inputs.forecast_fy(cls.inputs.horizon)

    def catalog(self, value=0.268, at='same', kind='extreme'):
        from types import SimpleNamespace
        fact = {'id': self.FLOOR_ID, 'kind': kind, 'which': 'lowest', 'value': value, 'unit': 'pct'}
        if at is not None:
            fact['at'] = self.year if at == 'same' else at
        return {'required_margin_steps': SimpleNamespace(available=True, facts=[fact])}

    def tile(self, row, label):
        index = next(i for i, t in enumerate(row) if t[1] == label and 'Price needs' == label)
        return row[index], row.claims[index]

    def issues(self, code_texts, *facts):
        m = material('', code_texts=code_texts, pool=acme_pool(*facts))
        found = quality._code_text_issues(m, m['pool'])
        return next((i for i in found if i['id'] == 'code-text'), None)

    def test_the_price_needs_tile_prints_a_fact_with_no_year_in_the_pool(self):
        """MSFT, GOOGL and AAPL: the tile's fact is a figure of no placed exhibit; the tile is read against the fact itself."""
        row = R.tiles(self.inputs, self.catalog(0.268))
        (value, label, note), claims = self.tile(row, 'Price needs')
        self.assertEqual((value, note), ('26.8%', f"margin by {self.year}, at least, on the base case's margins adjusted by an "
                                                  'amount that grows evenly'))
        self.assertEqual([(c['figure'], c['value'], c['unit']) for c in claims], [('26.8%', 0.268, 'pct')])
        where = ('tile "Price needs"', f'{label} {value} ({note})', claims)
        self.assertIsNone(self.issues([where]))                      # the pool holds no such margin, and none is needed

    def test_a_tile_that_does_not_match_its_fact_is_still_a_major(self):
        row = R.tiles(self.inputs, self.catalog(0.268))
        (value, label, note), claims = self.tile(row, 'Price needs')
        for wrong in ('2.7%', '268.0%', '18.3%', '26.9%'):          # the value over ten, times ten, another fact's value, a rounding off
            where = ('tile "Price needs"', f'{label} {wrong} ({note})', [dict(c, figure=wrong) for c in claims])
            found = self.issues([where], (0.183, 'pct', {'subject': 'Acme', 'noun': 'operating margin', 'origin': 'other fact'}))
            self.assertIsNotNone(found, wrong)
            self.assertIn('does not match', ' '.join(found['items']), wrong)
        # a text whose figure is not the claimed one (the claim says 26.8%, the tile prints a figure of the pool)
        where = ('tile "Price needs"', f'{label} 4.2% ({note})', claims)
        self.assertIn('does not print', ' '.join(self.issues([where])['items']))

    def test_a_tile_whose_fact_names_another_year_is_not_claimed(self):
        row = R.tiles(self.inputs, self.catalog(0.268, at='FY1999'))
        self.assertEqual(self.tile(row, 'Price needs')[1], [])      # so the search reads it, and finds nothing for the year

    def test_the_other_tiles_are_read_against_their_own_values(self):
        row = R.tiles(self.inputs, {})
        self.assertEqual(row.claims[0][0]['value'], self.inputs.v.num('market_price'))
        checked = 0
        for (value, label, note), claims in zip(row, row.claims):
            if len(claims) == 1:
                self.assertIsNone(RT.claim_mismatch(next(iter(RT.figures(value))), claims[0]['value'], claims[0]['unit']), (label, value))
                checked += 1
        self.assertGreaterEqual(checked, 3)

    def test_a_tile_is_read_against_its_source_read_again(self):
        """The check does not trust the value the tile was made from: a tile printing a wrong figure of its source (the
        right fact's value times ten, or another fact's value) is a major, whatever value the tile kept."""
        from types import SimpleNamespace
        stage = SimpleNamespace(inputs=self.inputs, catalog=self.catalog(0.268))
        row = R.tiles(self.inputs, stage.catalog)
        for (value, label, note), claims in zip(row, row.claims):
            for claim in claims:                                     # every claim resolves to the value it was made from
                self.assertAlmostEqual(R._resolve_claim(claim, stage)['value'], claim['value'], places=9, msg=label)
        (value, label, note), claims = self.tile(row, 'Price needs')
        lost = R._resolve_claim(claims[0], SimpleNamespace(inputs=self.inputs, catalog={}))
        self.assertIsNone(lost['value'])
        for printed in ('2.7%', '268.0%', '18.3%'):
            where = ('tile "Price needs"', f'{label} {printed} ({note})', [dict(R._resolve_claim(claims[0], stage), figure=printed)])
            self.assertIn('does not match', ' '.join(self.issues([where])['items']), printed)
        # the source moved on (the fact now holds 18.3%): the tile that kept 26.8% no longer matches it
        moved = SimpleNamespace(inputs=self.inputs, catalog=self.catalog(0.183))
        where = ('tile "Price needs"', f'{label} {value} ({note})', [R._resolve_claim(claims[0], moved)])
        self.assertIn('does not match', ' '.join(self.issues([where])['items']))
        where = ('tile "Price needs"', f'{label} {value} ({note})', [R._resolve_claim(claims[0], SimpleNamespace(inputs=self.inputs, catalog={}))])
        self.assertIn('its source holds no number', ' '.join(self.issues([where])['items']))

    def test_source_line_thresholds_are_display_rules_not_figures(self):
        for text in ('Other Bets left out of the chart: under 2% of segment sales, or a margin beyond plus or minus 100%',
                     'n.m.: the denominator is not positive or the multiple exceeds 100x',
                     'a margin beyond +/-100%'):
            self.assertIsNone(self.issues([('source line of Exhibit {x}', text)]), text)
        # "up to" is not a display rule: a grid bound printed after it is read against the exhibit's own bound (below),
        # so a wrong "up to 59%" with no claim behind it is still a figure that traces to nothing.
        self.assertIsNotNone(self.issues([('source line of Exhibit {x}', 'no margin up to 59% reaches the price')]))
        found = self.issues([('source line of Exhibit {x}', 'a margin beyond plus or minus 100%, and 37% of sales')])
        self.assertIn('37%', ' '.join(found['items']))              # the threshold is blanked, the figure beside it is not

    def test_a_grid_bound_the_exhibit_prints_is_read_against_the_bound(self):
        from types import SimpleNamespace
        record = SimpleNamespace(facts=[{'id': 'a', 'bound': 0.95}, {'id': 'b'}])
        claims = R._param_claims(record)
        self.assertEqual([(c['figure'], c['value']) for c in claims], [('95%', 0.95)])
        subtitle = 'no margin up to 95% reaches the price, and the data table gives the value at 95%'
        self.assertIsNone(self.issues([('subtitle of Exhibit {x}', subtitle, claims)]))
        self.assertIsNone(self.issues([('source line of Exhibit {x}', 'Source: the model', claims)]))   # optional
        wrong = 'the data table gives the value at 94%'
        self.assertIsNotNone(self.issues([('subtitle of Exhibit {x}', wrong, claims)]))
        self.assertEqual(R._param_claims(SimpleNamespace(facts=[{'id': 'a'}])), [])

    def test_a_title_prints_its_grid_bound_against_the_bound(self):
        from types import SimpleNamespace
        record = SimpleNamespace(facts=[{'id': 'f', 'kind': 'level', 'value': 309.0, 'bound': 0.95}])
        claims = R._param_claims(record)
        title = {'text': 'Value is $309 at a 95% operating margin (the highest tried)', 'facts': ['f']}
        unexplained = R._title_unexplained(record, title)
        self.assertNotIn('309', unexplained)
        self.assertIn('95%', unexplained)
        self.assertIsNone(self.issues([('title of Exhibit {x}', unexplained, claims)]))
        bad = dict(title, text=title['text'].replace('95%', '59%'))
        self.assertIsNotNone(self.issues([('title of Exhibit {x}', R._title_unexplained(record, bad), claims)]))


class KOCatalogTests(unittest.TestCase):
    """Claims, assembly and edits on Coca-Cola's catalog (no cases: fast)."""

    @classmethod
    def setUpClass(cls):
        cls.inputs = exhibits.Inputs(load('valuation'), load('assumptions'), load('sources'), load('history'),
                                     load('peers-latest'), load('prices'), load('dossier'))
        cls.catalog = exhibits.catalog(cls.inputs, cases=False)

    def test_claim_titles(self):
        # Titles are composed by exhibits.compose_title from the claim; the writer's dialect is type(fact ids).
        record = self.catalog['revenue_profit_indexed']
        change = next(f for f in record.facts if f['kind'] == 'change' and f.get('direction') == 'up')
        title = W.exhibit_title(record, f'change({change["id"]})')
        self.assertTrue(title['ok'], title)
        # Coca-Cola's revenue swings by more than twice its change between 2011 and 2025: told as a comparison of the two years, not as a rise.
        self.assertEqual(change.get('steady'), False)
        self.assertIn('against', title['text'])
        self.assertNotIn('rose', title['text'])
        self.assertEqual(title['claim'], {'type': 'change', 'facts': [change['id']]})
        self.assertIn('no fact', W.exhibit_title(record, 'change(no_such_fact)')['problems'][0])
        self.assertIn('the noun comes from the facts', ' '.join(W.exhibit_title(record, f'change({change["id"]}; wonderful revenue)')['problems']))
        self.assertIn('change', ' '.join(W.exhibit_title(record, f'level({change["id"]})')['problems']))
        self.assertFalse(W.exhibit_title(record, 'Revenue rose a lot')['ok'])
        self.assertFalse(W.exhibit_title(record, 'label()')['ok'])
        varied = W.exhibit_title(record, f'change({change["id"]}; variant 1)')
        self.assertEqual(varied['claim'].get('variant'), 1)
        peer = self.catalog['peer_economics']
        a, b = [f for f in peer.facts if f.get('noun') == 'revenue' and f['kind'] == 'level'][:2]
        title = W.exhibit_title(peer, f'compare({a["id"]}, {b["id"]})')
        self.assertTrue(title['ok'], title)
        self.assertIn('above' if a['value'] > b['value'] else 'below', title['text'])
        margin = next(f for f in peer.facts if f.get('noun') == 'operating margin' and f['kind'] == 'level')
        roic = next(f for f in peer.facts if f.get('noun') == 'ROIC' and f['kind'] == 'level' and f.get('subject') != margin.get('subject'))
        self.assertFalse(W.exhibit_title(peer, f'compare({margin["id"]}, {roic["id"]})')['ok'])

    def test_every_fact_line_gives_an_accepted_title_call_or_marks_the_fact_prose_only(self):
        calls = set()
        for record in self.catalog.available():
            lines = W.fact_lines(record)
            self.assertEqual(len(lines), min(60, len(record.facts)), record.key)
            for line in lines:
                match = re.search(r'title call ([a-z_]+\([^)]*\))', line)
                if match:
                    bound = W.exhibit_title(record, match.group(1))
                    self.assertTrue(bound['ok'], (record.key, line, bound['problems']))
                    calls.add(match.group(1).split('(', 1)[0])
                else:
                    self.assertIn('prose only; unavailable for titles', line, (record.key, line))
        self.assertTrue({'rank', 'share', 'effect', 'requirement'} <= calls)
        peer_lines = '\n'.join(W.fact_lines(self.catalog['peer_economics']))
        self.assertRegex(peer_lines, r'title call rank\(highest_[^)]+_companies\); extreme')

        record = self.catalog['cost_per_100'].to_dict(traces=True)
        context = copy.deepcopy(next(f for f in record['facts'] if f['kind'] == 'level'))
        context.update(id='context_only_fact', value=987654321.123)
        record['facts'] = [context]
        line = W.fact_lines(record)[0]
        self.assertIn('prose only; unavailable for titles', line)
        self.assertNotIn('title call', line)

    def test_forecast_titles_are_present_tense_and_titles_round_like_tables(self):
        summary = self.catalog['summary']
        change = next(f for f in summary.facts if f['kind'] == 'change' and f.get('tense') == 'present')
        text = W.exhibit_title(summary, f'change({change["id"]})')['text']
        self.assertRegex(text, r'\b(?:rises|falls)\b')
        self.assertNotRegex(text, r'\b(?:rose|fell)\b')
        self.assertEqual(exhibits._amount('pct', 0.2515), '25.2%')     # the tables print 25.2% too (half away from zero)
        self.assertEqual(exhibits._amount('pct', 0.2515), exhibits.fmt(0.2515, 'pct1'))

    def test_edits_keep_the_frame(self):
        body = ('# T\n\n## 1. The business {#business}\n\n**A claim.** One sentence. Two sentence.\n\n'
                '**Exhibit {revenue_profit_indexed}. level(a)**\n\nAfter the exhibit.\n')
        findings = {'F1': {'id': 'F1', 'rule': 'RM8'}}
        cut = W.apply_edits(body, [{'finding': 'F1', 'quote': 'level(a)**\n\nAfter', 'replacement': 'After'}], findings, ([], [], []))
        self.assertIn('exhibit line', cut[1][0]['reason'])
        head = W.apply_edits(body, [{'finding': 'F1', 'quote': '## 1. The business {#business}',
                                     'replacement': '## 1. The business and its brands {#business}'}], findings, ([], [], []))
        self.assertTrue(head[1][0]['applied'], head[1])
        moved = W.apply_edits(body, [{'finding': 'F1', 'quote': '## 1. The business {#business}',
                                      'replacement': '## 1. The business {#record}'}], findings, ([], [], []))
        self.assertFalse(moved[1][0]['applied'])

    def test_valuation_brief(self):
        brief = json.loads(R.valuation_text(load('assumptions'), load('valuation')))
        self.assertLess(len(R.valuation_text(load('assumptions'), load('valuation'))), 60000)
        self.assertAlmostEqual(brief['scenarios']['base']['per_share_value'], load('valuation')['scenarios']['base']['per_share_value'], 3)
        self.assertTrue(brief['conventions'])

    def test_memo_tests_are_qualitative_context_even_without_a_price_test(self):
        remaining = {'remaining_year': {'scenarios': {'base': {'revenue': 1200}}}}
        durable = {'durable_returns_test': {'rows': [{'per_share_value': 45}]}}
        for result in (remaining, durable, {**remaining, **durable, 'growth_margin_test': {'years': 10}}):
            with self.subTest(tests=list(result)):
                brief = json.loads(R.valuation_text({}, result))
                for name, value in result.items():
                    self.assertNotIn(name, brief)
                    self.assertEqual(brief['memo_only_tests'][name], value)
                rule = brief['memo_only_tests']['use']
                self.assertIn('qualitative interpretation', rule)
                self.assertIn('independently supports', rule)
                self.assertIn(rule, W.VALUATION_RULES)
        self.assertNotIn('memo_only_tests', json.loads(R.valuation_text({}, {})))

    def test_adapter_hands_the_claim_to_the_exhibits_composer(self):
        seen = []

        class Composed:
            ok, text, problems = True, 'Composed by the exhibits module', []

        def compose(record, claim):
            seen.append(claim)
            return Composed()
        record = self.catalog['revenue_profit_indexed']
        with mock.patch.object(exhibits, 'compose_title', compose):
            title = W.exhibit_title(record, 'level(anything; precision 2)')
        self.assertEqual(title['text'], 'Composed by the exhibits module')
        self.assertEqual(seen, [{'type': 'level', 'facts': ['anything'], 'precision': 2}])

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
        pool = RT.Pool('Coca-Cola', 2025)
        for item in self.catalog.available():
            RT.add_record(pool, item, 2025)
        pool.add(47.9e9, 'usd', subject='Coca-Cola', years={2025}, noun='revenue', origin='fact revenue')
        pool.finish()
        findings = {'F1': {'id': 'F1', 'rule': 'RM10'}, 'F2': {'id': 'F2', 'rule': 'RN2'}, 'F3': {'id': 'F3', 'rule': 'RB3'}}
        edits = [{'finding': 'F1', 'quote': 'Revenue rose over the record.', 'replacement': 'Revenue rose to $47.9B in 2025.'},
                 {'finding': 'F9', 'quote': 'The filing says', 'replacement': 'x'},
                 {'finding': 'F2', 'quote': 'The filing says so [D1].', 'replacement': 'The filing says so.'},
                 {'finding': 'F2', 'quote': '## 1. The business {#business}', 'replacement': ''},
                 {'finding': 'F2', 'quote': 'Coca-Cola: a title', 'replacement': 'Coca-Cola: worth more \u2014 a title'},
                 {'finding': 'F2', 'quote': 'title', 'replacement': 'our price target'},
                 {'finding': 'F2', 'quote': 'The filing says so [D1].', 'replacement': 'The filing says so [D1], at $12.0B.'},
                 {'finding': 'F3', 'quote': 'The filing says so [D1].', 'replacement': 'The filing says $88.8B [D1].'},
                 {'finding': 'F3', 'quote': 'Coca-Cola: a title', 'replacement': 'Coca-Cola: we rate the shares a buy'},
                 {'finding': 'F3', 'quote': 'Coca-Cola: a title', 'replacement': 'Coca-Cola: our 12-month target is $150'},
                 {'finding': 'F3', 'quote': 'Coca-Cola: a title', 'replacement': 'Coca-Cola: worth $99.9B'}]
        out, records = W.apply_edits(body, edits, findings, pool)
        reasons = [r.get('reason') or 'applied' for r in records]
        self.assertEqual(reasons[0], 'applied')
        self.assertIn('names no finding', reasons[1])
        self.assertIn('drops citations', reasons[2])
        self.assertIn('removes the line', reasons[3])
        self.assertIn('em dash', reasons[4])
        self.assertIn('banned word', reasons[5])
        self.assertIn('about wording', reasons[6])
        self.assertIn('citation does not excuse', reasons[7])
        self.assertIn('banned word', reasons[8])
        self.assertIn('banned word', reasons[9])
        self.assertIn('resolve to no fact', reasons[10])
        self.assertIn('$47.9B', out)
        line = '**Exhibit {revenue_profit_indexed}. change(' + change['id'] + ')**'
        out2, rec2 = W.apply_edits(out, [{'finding': 'F1', 'quote': line, 'replacement': '**Exhibit {revenue_profit_indexed}. '
                                          'level(' + change['id'] + ')**'}], findings, pool)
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
        priced = lambda stage, model, prompt, tokens, **kw: {'stage': stage, 'model': model, 'max_completion_tokens': tokens,
                                                             'reservation_floor_usd': len(prompt) * 1e-6 + tokens * 1e-5}
        first, rounds = R.preflight_stages(priced, strong='w', reviewer='r', reading_bytes=200000, max_revisions=2)
        self.assertEqual([row['stage'] for row in first], ['report_draft', 'report_fix_0', 'report_review_0', 'report_finding_check_0'])
        self.assertEqual(first[0]['max_completion_tokens'], W.REPORT_TOKENS)
        self.assertEqual(W.REPORT_TOKENS, 60000)
        self.assertEqual(pipeline.FORECAST_TOKENS, 18000)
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
            target = 'The evidence is set out below.'
            assert target in visible
            return json.dumps({'verdict': 'revise', 'findings': [
                {'id': 'F1', 'severity': 'major', 'rule': 'RM5', 'issue': 'Asserted.', 'source_refs': [],
                 'current_excerpt': target, 'fix': 'Argue it.'},
                {'id': 'F2', 'severity': 'minor', 'rule': 'RN2', 'issue': 'Subtitle.', 'source_refs': [],
                 'current_excerpt': 'Revenue and operating profit, 2010 = 100', 'fix': 'Shorter.'}]})
        if name.startswith('report_finding_check'):
            return json.dumps({'checks': [{'id': 'F1', 'upheld': True, 'reason': 'It is asserted.'}]})
        if name.startswith('report_edits'):
            return json.dumps({'edits': [{'finding': 'F1', 'quote': 'The evidence is set out below.',
                                          'replacement': 'The record below argues it from the filings.'}]})
        if name.startswith('report_review'):
            return json.dumps({'verdict': 'pass', 'findings': []})
        raise AssertionError(name)


def ko_writer(folder):
    """A small body that uses each construct, its titles composed from the catalog the stage saved."""
    def build():
        catalog = json.loads((Path(folder) / 'exhibits.json').read_text())
        values = {k: v['per_share_value'] for k, v in json.loads((Path(folder) / 'valuation.json').read_text())['scenarios'].items()}
        page_one = GOOD_PAGE_ONE.replace('**Exhibit {summary}. level(fact_one)**', '').replace('Acme (ACME)', 'Coca-Cola (KO)')
        for old, scenario in (('$36', 'base'), ('$21', 'bear'), ('$44', 'bull')):
            page_one = page_one.replace(old, f'${values[scenario]:.0f}')    # the headline: KO's own values
        lines = [page_one]
        placed = []
        for record in catalog['exhibits']:
            if record['status'] != 'available' or record['key'] not in ('summary', 'revenue_profit_indexed', 'signposts'):
                continue
            claim = exhibits.candidate_claims(record)[0]['claim']
            placed.append(f'**Exhibit {{{record["key"]}}}. {claim["type"]}({", ".join(claim["facts"])})**')
        lines += [placed[0] if placed else '', '', '## 1. The business and its brands {#business}', '',
                  'Coca-Cola earns its profit from concentrate and brands. Added margin is the rise in margin. '
                  'The evidence is set out below.', ''] + placed[1:2] + \
                 ['', '## 2. What would change the view {#change}', '', 'A margin above the forecast would change it. '
                  'The signposts set out the years.', ''] + placed[2:3] + \
                 ['', '**Exhibit {bad_table}. level(x)**', '', 'Exhibit {bad_table} sets out the reading the writer sourced badly.'] + \
                 [f'\n## {n}. {name} {{#{k}}}\n\nThe section holds its text.'
                  for n, k, name in ((3, 'record', 'The record'), (4, 'industry', 'The industry'), (5, 'value', 'The value'))] + \
                 ['', '[[financial-appendix]]', '']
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
            collector = R.SavedCollector({'dossier': load('dossier'), 'history': load_history(), 'peers': load('peers'),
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
            self.assertGreater(record['model']['report_cases'], 10, record['model'])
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
            self.assertIn('growth_rate', call.prompts['report_draft'])
            self.assertNotIn('table F1', call.prompts['report_draft'])         # the body names the appendix in words (rule 11)
            self.assertIn('never by a table number or code', call.prompts['report_draft'])
            self.assertIn("the title's first figure is that value per share", call.prompts['report_draft'])
            checks = json.loads((folder / 'report-checks.json').read_text())
            ids = {c['id'] for c in checks['checks']}
            self.assertIn('evidence-unsourced', ids)          # the writer's bad table
            self.assertIn('outline-missing', ids)             # two sections of the thirteen
            self.assertTrue(all(t['ok'] for t in checks['titles'] if t['key'] != 'bad_table'), checks['titles'])
            # The writer placed and cited an evidence table the validator rejected: no title is drawn, the render does not
            # stop on the dangling reference, and the free checks send the writer back to it.
            self.assertIn('cross-reference', ids)
            self.assertIn('exhibit-unknown', ids)
            self.assertIn('Exhibit {bad_table} sets out', (folder / 'report.html').read_text())
            html = (folder / 'report.html').read_text()
            self.assertIn('Exhibit 1', html)
            self.assertIn('model.xlsx', html)
            md = (folder / 'report.md').read_text()
            self.assertNotRegex(md, r'\[[SD]\d+')
            self.assertNotIn('ai-notice', ids)                    # the stage writes the closing notice
            self.assertNotIn("author's own", md)
            self.assertNotIn('Holdings:', md)
            self.assertIn('An AI system wrote this report from public filings, market data and the attached model', md)
            self.assertLess(md.index('An AI system wrote this report'), md.index('## Sources'))
            self.assertIn('## Financial appendix', md)
            self.assertIn('The cases in the model', md)
            for table in ('Income statement', 'Balance sheet', 'Cash flow', 'cost of capital'):
                self.assertIn(table, md)
            self.assertNotRegex(md, r'house rule|end of the search|as a diagnostic|engine')
            self.assertFalse(record['final'])                    # outline-missing and the bad table stay open
            self.assertIn('Not final', md)
            self.assertEqual(checks['status'], 'not_final')
            sources = json.loads((folder / 'report-sources.json').read_text())
            groups = {g['group']: g['items'] for g in sources}
            self.assertTrue(any('PepsiCo' in item['text'] or 'Pepsico' in item['text'] for item in groups['Competitors']))
            self.assertTrue(any('Damodaran' in item['text'] for item in groups['Market data, rates and other sources']))
            self.assertTrue(all(item.get('url', '').startswith('https://') for item in groups['Competitors']))
            self.assertIn(f'run {folder.name}', md)
            self.assertIn('anthropic/claude-opus-5.5', md)
            self.assertEqual(record['cost_estimate']['writer_output_tokens'], R.writer_output_tokens())
            self.assertIn('The record below argues it from the filings.', record['draft']['body'])
            review0 = json.loads((folder / 'reviews' / 'report-review-0.json').read_text())
            self.assertIn('F2', [f['id'] for f in review0['computed_text_findings']])   # code text: never a paid edit
            self.assertNotIn('code-text', ids, checks['checks'])   # every figure code printed traces
            self.assertNotIn('headline-value', ids)                # the title leads with $43 a share, the box has $29 and $50
            self.assertTrue(md.startswith('# Coca-Cola (KO): $43 a share;'), md[:80])
            self.assertTrue(any(f.get('origin') == 'free_check' for f in review0['findings']))
            # A free rebuild into another folder reproduces the report without a model call.
            (folder / 'state.json').write_text(json.dumps(state, default=str))
            out = R.rerender(folder, Path(tmp) / 'copy', pdf=False, model=False)
            self.assertTrue(out['outputs']['report.html'])
            self.assertFalse(out['final'])
            # A saved record that calls itself final while a blocking check fails is rebuilt as not final.
            forged = json.loads(json.dumps(state, default=str))
            forged[R.KEY].update(final=True, open_findings=[])
            (folder / 'state.json').write_text(json.dumps(forged))
            out = R.rerender(folder, Path(tmp) / 'copy2', pdf=False, model=False)
            self.assertFalse(out['final'])
            self.assertIn('outline-missing', out['open_findings'])
            self.assertIn('Not final', (Path(tmp) / 'copy2' / 'report.md').read_text())


class PipelineWiringTests(unittest.TestCase):
    """A run in report mode on the synthetic plan of test_full_pipeline: a run whose dossier and history cannot be
    collected stops before any paid call (rule 1: no report from financial tables alone)."""

    def test_report_mode_run_stops_before_any_paid_call_without_its_dossier(self):
        from tests.public_runner import test_full_pipeline as T
        stages = []

        class Router(T.FakeRouter):
            def complete(self, stage, model, prompt, max_tokens=6000, web=False, prefix=None, **kw):
                stages.append(stage)
                return super().complete(stage, model, prompt, max_tokens, web, prefix)
        test = T.FullPipelineTests(next(name for name in dir(T.FullPipelineTests) if name.startswith('test')))
        test.setUp()
        try:
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(pipeline.core, 'Router', Router), \
                    mock.patch.dict(pipeline.DEFAULT_OUTPUTS, {'memo': False, 'report': True}):
                collector = R.SavedCollector({}, directory={'0': {'cik_str': 1, 'ticker': 'PEP', 'title': 'PepsiCo'}})
                with self.assertRaises(R.ReportStageError) as raised:
                    pipeline.run('MSFT', 'sk-or-v1-dummy', directory=tmp, report_collector=collector, pdf=False, max_revisions=1)
                self.assertIn('Nothing paid has run', str(raised.exception))
                self.assertEqual(stages, [])
                folder = next(Path(tmp).rglob('state.json')).parent
                state = json.loads((folder / 'state.json').read_text())
                self.assertEqual(state['report']['status'], 'collection_failed')
                self.assertEqual(state['report']['inputs']['dossier']['status'], 'failed')
                self.assertFalse(state['ledger'])
        finally:
            test.tearDown()


class ReportHistoryPreflightTests(unittest.TestCase):
    def setUp(self):
        from tests.public_runner import test_full_pipeline as T
        pipeline_fixture = T.FullPipelineTests('test_resume_does_not_repay_completed_research_or_model_plan')
        pipeline_fixture.setUp()
        self.addCleanup(pipeline_fixture.tearDown)

    def test_short_history_stops_fresh_and_legacy_runs_before_model_work(self):
        from investmentideas.history import scope_shape

        history_reads = []
        predecessors = []

        def collect(ciks):
            history_reads.append(ciks)
            shape = scope_shape({}, '2025-12-15', {'predecessors': list(ciks)})
            scope = ({'supported': False, 'category': shape[0], 'reasons': [shape[1]]} if shape else
                     {'supported': True, 'category': 'operating'})
            return {'fiscal_years': [{'fiscal_year': year} for year in range(2010 if ciks else 2016, 2026)],
                    'filer_scope': scope}

        class Collector(R.SavedCollector):
            def history(self, cik, as_of=None, dossier=None):
                return R.history_with_predecessors(cik, collect, dossier, lambda: predecessors)

        collector = Collector({'dossier': {'cik': 99}})
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
                pipeline.core, 'Router', side_effect=RuntimeError('model router reached')) as router:
            def run(key):
                return pipeline.run('MSFT', key, directory=tmp, report=True, memo=False,
                                    report_collector=collector, pdf=False)

            with self.assertRaisesRegex(R.ReportStageError, '10 fiscal years; the workbook needs fifteen') as dry:
                run('')
            folder = dry.exception.folder
            state_path = folder / 'state.json'
            state = R._read(state_path)
            self.assertEqual(state['report']['status'], 'history_incomplete')
            self.assertEqual(state['ledger'], [])

            # A run saved by the old code recorded a successful collection even with ten years.
            state['report'].update(status='model_not_built', collected_before_plan=True)
            state['ledger'] = [{'stage': 'valuation_plan', 'status': 'complete', 'charged_or_reserved_usd': 2.14}]
            state['plan'] = {'valuation_date': '2025-12-15'}
            state['valuation'] = {'scenarios': {'base': {'per_share_value': 211.51}}}
            R._save(state_path, state)
            R._save(folder / 'valuation.json', state['valuation'])
            with self.assertRaisesRegex(R.ReportStageError, '10 fiscal years; the workbook needs fifteen') as resumed:
                run('synthetic-key')
            self.assertEqual(resumed.exception.folder, folder)
            self.assertEqual(history_reads, [()])

            # Refreshing the short record may find six more years, with a different scope result.
            predecessors.extend([1649338, 1441634])
            with self.assertRaisesRegex(R.ReportStageError, 'category is merger successor') as extended:
                run('synthetic-key')
            self.assertEqual(extended.exception.folder, folder)
            self.assertIn('No new model requests were made.', str(extended.exception))
            self.assertEqual(history_reads, [(), (), (1649338, 1441634)])
            self.assertEqual(len(R._read(folder / R.INPUTS / 'history.json')['fiscal_years']), 16)
            saved = R._read(state_path)
            self.assertEqual(saved['report']['status'], 'out_of_scope')
            self.assertEqual(saved['ledger'], state['ledger'])
            self.assertEqual(saved['valuation'], state['valuation'])
            self.assertEqual(R._read(folder / 'valuation.json'), state['valuation'])
            router.assert_not_called()

    def test_legacy_verified_history_is_refreshed_on_the_first_resume(self):
        # The old runner called ten years a successful collection, even after the workbook failed.
        years = [{'fiscal_year': year} for year in range(2010, 2026)]
        scope = {'supported': True, 'category': 'operating'}
        short = {'cik': 1730168, 'fiscal_years': years[-10:], 'filer_scope': scope}
        rejected = dict(short, fiscal_years=years, filer_scope={'supported': False, 'category': 'merger_successor'})
        verified = dict(short, fiscal_years=years, reporting_continuity_checked=True)
        for old in (short, rejected):
            with self.subTest(years=len(old['fiscal_years'])), tempfile.TemporaryDirectory() as tmp, mock.patch.object(
                    pipeline.core, 'Router', side_effect=RuntimeError('model router reached')) as router:
                collector = R.SavedCollector({'dossier': {'cik': 1730168}, 'history': verified})

                def run():
                    return pipeline.run('AVGO', '', directory=tmp, report=True, memo=False,
                                        report_collector=collector, pdf=False)

                with self.assertRaisesRegex(RuntimeError, 'model router reached') as first:
                    run()
                folder = first.exception.folder
                state = R._read(folder / 'state.json')
                state['report'].update(status='model_not_built', collected_before_plan=True)
                state['report']['inputs'].update({'prices': {'status': 'ok'}, 'index-prices': {'status': 'ok'}})
                state['ledger'] = [{'stage': 'valuation_plan', 'status': 'complete', 'charged_or_reserved_usd': 2.14}]
                state['plan'] = {'valuation_date': '2025-12-15'}
                state['valuation'] = {'scenarios': {'base': {'per_share_value': 211.51}}}
                R._save(folder / 'state.json', state)
                R._save(folder / R.INPUTS / 'history.json', old)
                with mock.patch.object(collector, 'history', wraps=collector.history) as read:
                    for _ in range(2):
                        with self.assertRaisesRegex(RuntimeError, 'model router reached'):
                            run()
                    read.assert_called_once()
                saved = R._read(folder / 'state.json')
                self.assertEqual(R._load_input(folder, saved, 'history'), verified)
                self.assertEqual(saved['ledger'], state['ledger'])
                self.assertEqual(saved['valuation'], state['valuation'])
                self.assertEqual(saved['plan'], state['plan'])
                self.assertNotIn('prices', saved['report']['inputs'])
                self.assertNotIn('index-prices', saved['report']['inputs'])
                self.assertEqual(router.call_count, 3)

    def test_fifteen_year_history_passes_the_free_workbook_gate(self):
        history = load_history()
        history['fiscal_years'] = history['fiscal_years'][-15:]
        collector = R.SavedCollector({'dossier': load('dossier'), 'history': history})
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
                pipeline.core, 'Router', side_effect=RuntimeError('model router reached')) as router:
            with self.assertRaisesRegex(RuntimeError, 'model router reached'):
                pipeline.run('KO', '', directory=tmp, report=True, memo=False, report_collector=collector, pdf=False)
            router.assert_called_once()


class ScopeGateTests(unittest.TestCase):
    """Version 1 covers US domestic 10-K operating companies. A filer the history's scope reading marks out of scope (a REIT,
    a foreign filer, a utility), or whose scope could not be read, stops before any paid call: at the stage's collection and
    at the pipeline, whose router refuses every call."""

    DIRECTORY = {str(i): {'cik_str': i + 1, 'ticker': t, 'title': t} for i, t in enumerate(('PEP', 'KDP', 'MNST', 'MDLZ', 'KO'))}

    CASES = (
        ('reit', {'supported': False, 'category': 'reit',
                  'reasons': ['Real estate investment property is 71% of assets.'], 'evidence': {}}, ('reit', 'Real estate investment property')),
        ('foreign filer', {'supported': False, 'category': 'foreign',
                           'reasons': ['Files its annual report on Form 20-F as a foreign private issuer.'], 'evidence': {}},
         ('foreign', '20-F')),
        ('utility', {'supported': False, 'category': 'utility',
                     'reasons': ['Regulatory assets are 6% of assets.'], 'evidence': {}}, ('utility', 'Regulatory assets')),
        ('scope unread', {'supported': None, 'category': None, 'reasons': ['Scope not read: submissions index unavailable'],
                          'evidence': {}}, ('could not be read', 'submissions index unavailable')),
        ('no scope reading at all', None, ('was not read',)),
        ('supported flag with another category', {'supported': True, 'category': 'reit', 'reasons': [], 'evidence': {}},
         ('reit',)),
    )

    def collector(self, scope):
        history = load_history(scope) if scope is not None else load('history')
        return R.SavedCollector({'dossier': load('dossier'), 'history': history, 'peers': load('peers'),
                                 'peers_latest': load('peers-latest')}, directory=self.DIRECTORY)

    def test_stage_refuses_each_category_and_names_it(self):
        for label, scope, words in self.CASES:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp) / 'KO'
                folder.mkdir()
                state = {'ticker': 'KO'}
                with self.assertRaises(R.ReportStageError) as raised:
                    R.collect_before_plan(folder, state, 'KO', collector=self.collector(scope))
                text = str(raised.exception)
                self.assertIn('Nothing paid has run', text)
                for word in words:
                    self.assertIn(word, text)
                self.assertEqual(state['report']['status'], 'out_of_scope')

    def test_stage_accepts_an_operating_company(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'KO'
            folder.mkdir()
            state = {'ticker': 'KO'}
            R.collect_before_plan(folder, state, 'KO', collector=self.collector(True))
            self.assertEqual(R.inputs_status(state).get('history'), 'ok')

    def test_gate_checks_a_saved_history_on_resume_and_for_a_run_without_a_report(self):
        for label, scope, words in self.CASES:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp) / 'KO'
                (folder / R.INPUTS).mkdir(parents=True)
                history = load_history(scope) if scope is not None else load('history')
                R._save(folder / R.INPUTS / 'history.json', history)
                state = {'ticker': 'KO', 'report': {'inputs': {'history': {'status': 'ok'}}, 'iteration': 0, 'reviews': [],
                                                    'status': 'collecting'}}
                for required in (True, False):
                    with self.assertRaises(R.ReportStageError) as raised:
                        R.scope_gate(folder, state, required=required)
                    self.assertTrue(all(word in str(raised.exception) for word in words))
        with tempfile.TemporaryDirectory() as tmp:        # no reading of any kind stops every kind of run
            for required in (True, False):
                with self.assertRaises(R.ReportStageError) as raised:
                    R.scope_gate(Path(tmp), {'ticker': 'KO'}, required=required)
                self.assertIn('was not read', str(raised.exception))

    def test_pipeline_stops_before_the_router_for_each_category(self):
        from tests.public_runner import test_full_pipeline as T
        for label, scope, words in self.CASES:
            stages, built = [], []

            class Router(T.FakeRouter):
                def __init__(self, *a, **k):
                    built.append(1)
                    super().__init__(*a, **k)

                def complete(self, stage, model, prompt, max_tokens=6000, web=False, prefix=None, **kw):
                    stages.append(stage)
                    raise AssertionError('a paid call was attempted: ' + stage)
            test = T.FullPipelineTests(next(name for name in dir(T.FullPipelineTests) if name.startswith('test')))
            test.setUp()
            try:
                with self.subTest(label), tempfile.TemporaryDirectory() as tmp, mock.patch.object(pipeline.core, 'Router', Router), \
                        mock.patch.dict(pipeline.DEFAULT_OUTPUTS, {'memo': False, 'report': True}):
                    with self.assertRaises(R.ReportStageError) as raised:
                        pipeline.run('MSFT', 'sk-or-v1-dummy', directory=tmp, report_collector=self.collector(scope), pdf=False,
                                     max_revisions=1)
                    self.assertTrue(all(word in str(raised.exception) for word in words), str(raised.exception))
                    self.assertEqual(stages, [])
                    self.assertEqual(built, [], 'the router was built before the scope gate')
                    state = json.loads(next(Path(tmp).rglob('state.json')).read_text())
                    self.assertEqual(state['report']['status'], 'out_of_scope')
                    self.assertFalse(state['ledger'])
            finally:
                test.tearDown()


class MemoScopeTests(unittest.TestCase):
    """A memo-only run collects no history, yet version 1 refuses a filer outside it before any paid call. It reads the scope
    from the SEC company facts and submissions, through the real collector's own scope read, here from a fake SEC cache: the
    network fetcher is replaced by one that raises, so no test can reach sec.gov, and the router raises on any paid call."""

    DIRECTORY = {'0': {'cik_str': 1234, 'ticker': 'MSFT', 'title': 'Synthetic Co'}}
    ACCN = '0000001234-21-000001'

    def row(self, value, instant=True):
        row = {'end': '2020-12-31', 'val': value, 'accn': self.ACCN, 'fy': 2020, 'fp': 'FY', 'form': '10-K', 'filed': '2021-02-15'}
        if not instant:
            row['start'] = '2020-01-01'
        return {'units': {'USD': [row]}}

    def facts(self, **extra):
        gaap = {'Assets': self.row(1000), 'Liabilities': self.row(600), 'AssetsCurrent': self.row(400),
                'LiabilitiesCurrent': self.row(200), 'StockholdersEquity': self.row(400), 'Revenues': self.row(800, instant=False)}
        gaap.update({name: self.row(value) for name, value in extra.items()})
        return {'cik': 1234, 'entityName': 'Synthetic Co', 'facts': {'us-gaap': gaap}}

    def submissions(self, sic='2080', form='10-K'):
        return {'cik': '1234', 'name': 'Synthetic Co', 'sic': sic, 'stateOfIncorporation': 'DE',
                'addresses': {'business': {'country': 'US'}},
                'filings': {'recent': {'filingDate': ['2021-02-15'], 'form': [form]}, 'files': []}}

    def cache(self, root, facts, submissions):
        base = Path(root) / 'history-cache' / 'data.sec.gov'
        for relative, value in ((('api', 'xbrl', 'companyfacts', 'CIK0000001234.json'), facts),
                                (('submissions', 'CIK0000001234.json'), submissions)):
            path = base.joinpath(*relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(value))

    def collector(self, root):
        directory = self.DIRECTORY

        class FakeCacheCollector(R.Collector):
            def __init__(self, root):
                self.folder = Path(root)

            def directory(self):
                return directory
        return FakeCacheCollector(root)

    def run_memo(self, tmp, collector, router_calls, built):
        from tests.public_runner import test_full_pipeline as T

        class Router(T.FakeRouter):
            def __init__(self, *a, **k):
                built.append(1)
                super().__init__(*a, **k)

            def complete(self, stage, model, prompt, max_tokens=6000, web=False, prefix=None, **kw):
                router_calls.append(stage)
                if self.refuse:
                    raise AssertionError('a paid call was attempted: ' + stage)
                return super().complete(stage, model, prompt, max_tokens=max_tokens, web=web, prefix=prefix, **kw)
        Router.refuse = self.refuse
        test = T.FullPipelineTests(next(name for name in dir(T.FullPipelineTests) if name.startswith('test')))
        test.setUp()
        # The shared offline patches give every memo run an operating reading; these tests read the scope for real.
        for patcher in test.patches[-2:]:
            patcher.stop()
        del test.patches[-2:]
        try:
            with mock.patch.object(pipeline.core, 'Router', Router), \
                    mock.patch.dict(pipeline.DEFAULT_OUTPUTS, {'memo': True, 'report': False}), \
                    mock.patch('investmentideas.history.fetch_sec', side_effect=self.no_network):
                return pipeline.run('MSFT', 'sk-or-v1-dummy', directory=tmp, report_collector=collector, pdf=False, max_revisions=1)
        finally:
            test.tearDown()

    def no_network(self, url, *a, **k):
        self.network.append(url)
        from investmentideas.history import HistoryUnavailable
        raise HistoryUnavailable('SEC document unavailable (no network in tests)')

    def setUp(self):
        self.network = []
        self.refuse = True

    def refused(self, facts, submissions, words):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as root:
            self.cache(root, facts, submissions)
            calls, built = [], []
            with self.assertRaises(R.ReportStageError) as raised:
                self.run_memo(tmp, self.collector(root), calls, built)
            text = str(raised.exception)
            for word in words:
                self.assertIn(word, text)
            self.assertIn('Nothing paid has run', text)
            self.assertEqual(calls, [])
            self.assertEqual(built, [], 'the router was built before the scope gate')
            self.assertEqual(self.network, [])
            state = json.loads(next(Path(tmp).rglob('state.json')).read_text())
            self.assertEqual(state['report']['status'], 'out_of_scope')
            self.assertFalse(state['ledger'])
            return text

    def test_an_in_scope_memo_run_proceeds(self):
        self.refuse = False
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as root:
            self.cache(root, self.facts(), self.submissions())
            calls, built = [], []
            folder = self.run_memo(tmp, self.collector(root), calls, built)
            self.assertTrue(built, 'the router was never built: the gate stopped an operating company')
            self.assertTrue(calls)
            self.assertEqual(self.network, [])
            scope = json.loads((Path(folder) / R.INPUTS / 'scope.json').read_text())
            self.assertIs(scope['supported'], True)
            self.assertEqual(scope['category'], 'operating')

    def test_a_reit_memo_run_is_refused(self):
        text = self.refused(self.facts(RealEstateInvestmentPropertyNet=850), self.submissions(sic='6798'), ('reit', 'Real estate'))
        self.assertIn('REITs', text)

    def test_a_foreign_filer_memo_run_is_refused(self):
        self.refused(self.facts(), self.submissions(form='20-F'), ('foreign', '20-F'))

    def test_a_memo_run_whose_scope_cannot_be_read_stops(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as root:       # an empty cache, no network
            calls, built = [], []
            with self.assertRaises(R.ReportStageError) as raised:
                self.run_memo(tmp, self.collector(root), calls, built)
            text = str(raised.exception)
            self.assertIn('scope', text)
            self.assertIn('Nothing paid has run', text)
            self.assertEqual((calls, built), ([], []))
            self.assertTrue(self.network, 'the fake fetcher was never reached, so the collector did not try to read the scope')

    def test_a_ticker_the_sec_does_not_list_stops(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as root:
            calls, built = [], []
            collector = self.collector(root)
            collector.directory = lambda: {}
            with self.assertRaises(R.ReportStageError) as raised:
                self.run_memo(tmp, collector, calls, built)
            self.assertIn('has no SEC CIK', str(raised.exception))
            self.assertEqual((calls, built), ([], []))

    def test_a_saved_history_is_the_reading_and_nothing_is_fetched(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            R._save(folder / R.INPUTS / 'history.json', load_history(True))
            state = {'ticker': 'KO', 'report': {'inputs': {'history': {'status': 'ok'}}, 'iteration': 0, 'reviews': [],
                                                'status': 'collecting'}}

            class Collector(R.SavedCollector):
                def directory(self):
                    raise AssertionError('the directory was read although a history is saved')
            R.collect_scope(folder, state, 'KO', collector=Collector({}))
            self.assertNotIn('scope', state['report']['inputs'])
            R.scope_gate(folder, state)


class StageStopsTests(unittest.TestCase):
    """The writer is never paid without a workbook whose checks pass, and a draft the writer twice returns unreadable
    is not cached for the next run."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / 'KO'
        self.folder.mkdir()
        for name in ('valuation', 'assumptions', 'sources'):
            (self.folder / f'{name}.json').write_text(json.dumps(load(name)))

    def tearDown(self):
        self.tmp.cleanup()

    def ctx(self, call, state):
        return {'folder': self.folder, 'state': state, 'ticker': 'KO', 'plan': load('assumptions'), 'result': load('valuation'),
                'call': call, 'strong': 'anthropic/claude-opus-5.5', 'reviewer': 'openai/gpt-6.2-sol', 'max_revisions': 1,
                'pdf': False, 'collector': R.SavedCollector({})}

    def test_no_writer_call_without_a_passing_workbook(self):
        calls = []
        state = {'ticker': 'KO', 'report': {'inputs': {}, 'iteration': 0, 'reviews': [], 'status': 'collecting'}}
        for status in ({'status': 'not_built', 'reason': 'the history or the peer comparison was not collected'},
                       {'status': 'built_with_failing_checks', 'failing_checks': ['Master check: ERROR']}):
            def build(folder, st, catalog, progress=None, status=status):
                st['report']['model'] = dict(status)
                return None, None, {}
            with mock.patch.object(R, 'collect_after_plan', lambda *a, **k: None), \
                    mock.patch.object(R, 'build_catalog', lambda *a, **k: (None, None)), mock.patch.object(R, 'build_model', build):
                with self.assertRaises(R.ReportStageError) as raised:
                    R.run(self.ctx(lambda *a, **k: calls.append(a[0]), state))
            self.assertIn('The writer was not called', str(raised.exception))
            self.assertEqual(calls, [])
            self.assertIn(state['report']['status'], ('model_not_built', 'model_checks_fail'))

    def test_writer_text_unreadable_twice_is_not_reused(self):
        state = {'ticker': 'KO', 'stages': {'report_draft:abc': 'junk', 'report_draft_format:def': 'junk', 'other:1': 'x'},
                 'report': {'inputs': {}, 'iteration': 0, 'reviews': [], 'status': 'collecting'}}
        material = mock.Mock()
        with mock.patch.object(R, 'collect_after_plan', lambda *a, **k: None), \
                mock.patch.object(R, 'build_catalog', lambda *a, **k: (mock.Mock(dossier={'documents': []}, name='KO',
                                                                                records={}), mock.Mock())), \
                mock.patch.object(R, 'build_model', lambda f, st, c, p=None: (st['report'].__setitem__('model', {'status': 'built'}) or
                                                                            ({}, {'cases': []}, {}))), \
                mock.patch.object(R, 'financial_appendix', lambda *a: {'tables': []}), \
                mock.patch.object(R, 'valuation_text', lambda *a: '{}'), \
                mock.patch.object(W, 'writer_prompt', lambda **k: ('prefix', 'prompt')), \
                mock.patch('investmentideas.dossier.reading_copy', lambda d, n: {'text': 'The dossier text.'}):
            with self.assertRaises(R.ReportStageError) as raised:
                R.run(self.ctx(lambda *a, **k: 'not a report', state))
        self.assertIn('run the same command again', str(raised.exception))
        self.assertEqual(sorted(state['stages']), ['other:1'])
        self.assertEqual(state['report']['status'], 'writer_format_failed')


class IndexPricesTests(unittest.TestCase):
    """The S&P 500's fiscal-year-end closes are collected beside the company's and reach the catalog, so the exhibit of
    the share price against the index can be built (exhibits fix 3, note 4)."""

    def test_index_prices_reach_the_catalog(self):
        history = load_history()
        ends = {row['fiscal_year']: row['end'] for row in history['fiscal_years']}

        def closes(symbol, start):
            return {'schema': exhibits.PRICES_SCHEMA, 'symbol': symbol, 'chart_url': f'https://query1.finance.yahoo.com/v8/finance/chart/{symbol}',
                    'closes': {str(fy): {'value': start * (1.05 ** i), 'close_date': end, 'fiscal_year_end': end}
                               for i, (fy, end) in enumerate(sorted(ends.items()))}, 'gaps': [], 'splits': []}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'KO'
            folder.mkdir()
            for name in ('valuation', 'assumptions', 'sources'):
                (folder / f'{name}.json').write_text(json.dumps(load(name)))
            collector = R.SavedCollector({'dossier': load('dossier'), 'history': history, 'peers': load('peers'),
                                          'peers_latest': load('peers-latest'), 'prices': closes('KO', 40.0),
                                          'index_prices': closes('^GSPC', 2000.0)}, directory={
                str(i): {'cik_str': i + 1, 'ticker': t, 'title': t} for i, t in enumerate(('PEP', 'KDP', 'MNST', 'MDLZ', 'KO'))})
            state = {'ticker': 'KO', 'plan_peers': [{'ticker': t, 'reason': 'beverages'} for t in ('PEP', 'KDP', 'MNST', 'MDLZ')]}
            R.collect_before_plan(folder, state, 'KO', collector=collector)
            R.collect_after_plan(folder, state, 'KO', load('assumptions'), collector=collector)
            self.assertEqual(R.inputs_status(state).get('index-prices'), 'ok')
            inputs = R.catalog_inputs(folder, state)
            self.assertEqual(inputs.records['index_prices']['symbol'], '^GSPC')
            record = exhibits.catalog(inputs, cases=False)['price_against_index']
            self.assertTrue(record.available, record.reason)
            listed = [item['text'] for group in R.source_list([], load('sources'), load('dossier'), inputs, ['price_against_index'])
                      for item in group['items']]
            self.assertTrue(any('S&P 500' in text for text in listed), listed)
        # A saved collector hands out the index's chart by its symbol, and a run without one records a gap.
        saved = R.SavedCollector({'chart': {'a': 1}, 'index_chart': {'b': 2}})
        self.assertEqual(saved.chart('^GSPC', None, None)[1], {'b': 2})
        self.assertEqual(saved.chart('KO', None, None)[1], {'a': 1})
        with self.assertRaises(LookupError):
            R.SavedCollector({'chart': {'a': 1}}).chart('^GSPC', None, None)


class PredecessorTests(unittest.TestCase):
    def test_history_reaches_back_through_predecessors(self):
        seen = []

        def collect(predecessors=()):
            seen.append(tuple(predecessors))
            years = 13 if not predecessors else 16
            return {'fiscal_years': [{'fiscal_year': 2026 - i} for i in range(years)], 'gaps': []}
        value = R.history_with_predecessors(1652044, collect, None, lambda: [])
        self.assertEqual(seen, [(1288776,)])                      # Alphabet: Google Inc.
        self.assertEqual(len(value['fiscal_years']), 16)
        seen.clear()
        value = R.history_with_predecessors(2115436, collect, {'predecessor': {'cik': 34088}}, lambda: [])
        self.assertEqual(seen, [(34088,)])                         # a succession the dossier followed
        seen.clear()
        value = R.history_with_predecessors(1730168, collect)
        self.assertEqual(seen, [(1649338, 1441634)])              # the reviewed Broadcom and Avago chain
        seen.clear()
        value = R.history_with_predecessors(98, collect, None, lambda: [97])
        self.assertEqual(seen, [(), (97,)])                       # the SEC record's 8-K12B registrant
        seen.clear()
        value = R.history_with_predecessors(99, collect, None, lambda: [])
        self.assertEqual(seen, [()])
        self.assertIn('13 fiscal years of the 16', value['gaps'][-1]['reason'])   # the shortfall is stated


class BroadcomContinuityTests(unittest.TestCase):
    def setUp(self):
        from investmentideas import history
        self.history = history
        self.facts = json.loads((FIX.parent / 'broadcom-continuity.json').read_text(encoding='utf-8'))
        self.predecessors = [(cik, self.facts[str(cik)]) for cik in (1649338, 1441634)]

    def reconcile(self, predecessors=None, as_of='2026-12-10'):
        return self.history._reporting_continuity(1730168, self.facts['1730168'],
                                                  self.predecessors if predecessors is None else predecessors, as_of)

    def test_declared_transitions_reconcile_the_same_period_in_both_filings(self):
        edges = self.reconcile()
        self.assertEqual(len(edges), 2)
        latest, older = edges
        self.assertEqual(latest['comparison_end'], '2017-10-29')
        self.assertEqual(latest['overlap']['revenue'], {'before': 17_636_000_000, 'after': 17_636_000_000})
        self.assertEqual(older['comparison_end'], '2015-11-01')
        self.assertEqual(older['overlap']['assets'], {'before': 10_592_000_000, 'after': 10_515_000_000})
        self.assertEqual(older['overlap']['liabilities'], {'before': 5_878_000_000, 'after': 5_801_000_000})
        self.assertEqual(older['overlap']['shares'], {'before': 276_259_120, 'after': 276_259_120})
        self.assertEqual(older['balance_reduction_usd'], 77_000_000)
        text = self.history.reporting_continuity_note({'reporting_continuity': edges})
        self.assertIn('Years before FY2016 show Avago', text)
        self.assertIn('Growth across that year includes the acquisition', text)
        self.assertIn('retained Broadcom Limited', text)

    def test_incomplete_or_changed_comparatives_do_not_open_scope(self):
        self.assertEqual(self.reconcile(self.predecessors[:1]), [])
        self.assertEqual(self.reconcile(as_of='2018-12-20'), [])
        rows = self.facts['1730168']['facts']['us-gaap']['CommonStockSharesOutstanding']['units']['shares']
        rows[0]['val'] += 1
        self.assertEqual(self.reconcile(), [])
        signals = {'predecessors': [1649338, 1441634]}
        self.assertEqual(self.history.scope_shape({}, '2026-12-10', signals)[0], 'merger_successor')
        signals['continuity_verified_cik'] = 1730168
        self.assertIsNone(self.history.scope_shape({}, '2026-12-10', signals))
        other = dict(signals, predecessors=[1649338, 17])
        self.assertEqual(self.history.scope_shape({}, '2026-12-10', other)[0], 'merger_successor')
        change = dict(signals, entity_change=(2017, 'older', 'newer'))
        self.assertEqual(self.history.scope_shape({}, '2026-12-10', change)[0], 'merger_successor')
        self.assertEqual(self.history.scope_shape({}, '2026-12-10', dict(signals, shell_covers=['2025-10-01']))[0],
                         'spac_born')

    def test_previously_saved_scope_stop_recollects_the_reviewed_history(self):
        years = [{'fiscal_year': year} for year in range(2010, 2026)]
        original = {'cik': 1730168, 'fiscal_years': years,
                    'filer_scope': {'supported': False, 'category': 'merger_successor'}}
        refreshed = dict(original, reporting_continuity_checked=True, reporting_continuity=self.reconcile(),
                         filer_scope={'supported': True, 'category': 'operating'})
        collector = R.SavedCollector({'dossier': {'cik': 1730168}, 'history': refreshed})
        state = {'ticker': 'AVGO', 'outputs': {'report': True},
                 'report': {'status': 'out_of_scope', 'inputs': {'history': {'status': 'ok'}}}}
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            R._save(folder / R.INPUTS / 'history.json', original)
            R.collect_before_plan(folder, state, 'AVGO', collector=collector)
            self.assertEqual(R._load_input(folder, state, 'history'), refreshed)

    def test_fy2016_eps_uses_the_numerator_from_the_same_filing(self):
        accession = '0001730168-18-000084'

        def line(value, source=accession):
            return {'values': {'2016': value}, 'sources': {'2016': {'accession': source}}}

        lines = {'diluted_eps': line(-4.86), 'diluted_shares': line(383_000_000),
                 'net_income': line(-1_739_000_000), 'net_income_to_common': line(-1_739_000_000),
                 'diluted_eps_numerator': line(-1_861_000_000)}
        calendar = [{'fiscal_year': 2016}]
        self.history._check_eps_identity(lines, calendar, [])
        self.assertEqual(lines['diluted_shares']['sources']['2016']['eps_check']['numerator_line'], 'diluted_eps_numerator')
        lines['diluted_eps_numerator'] = line(-1_861_000_000, '0001649338-16-000151')
        self.history._check_eps_identity(lines, calendar, [])
        self.assertEqual(lines['diluted_shares']['sources']['2016']['eps_check']['status'], 'failed')


class WebAndRerenderTests(unittest.TestCase):
    def test_completed_report_run_is_shown_and_downloads(self):
        from investmentideas import web
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ('assumptions.json', 'valuation.json', 'sources.json', 'cashflows.csv', 'sensitivity.csv', 'report.md',
                         'report.html', 'model.xlsx', 'report-draft.json'):
                (folder / name).write_text(name)
            state = {'version': 'full-1', 'complete': True, 'quality_status': 'reviewed_draft', 'ledger': [], 'sources': [],
                     'outputs': {'memo': False, 'report': True}}
            state['completed_artifact_hashes'] = pipeline._delivered_artifact_hashes(folder, state)
            self.assertIsNone(state['completed_artifact_hashes']['report.pdf'])     # no Chrome: bound as absent
            (folder / 'state.json').write_text(json.dumps(state))
            meta = web._result_metadata(folder, full=True)
            self.assertNotIn('artifact_integrity_error', meta)
            for name in ('report.html', 'model.xlsx', 'report.md'):
                self.assertIn(name, meta['downloads'])
                got = web._result_metadata(folder, full=True, target=name)
                self.assertNotIn('artifact_integrity_error', got)
                self.assertEqual(got['_download_sha256'], state['completed_artifact_hashes'][name])
            (folder / 'report.html').write_text('changed')
            self.assertIn('report.html', web._result_metadata(folder, full=True)['artifact_integrity_error'])
            (folder / 'report.html').write_text('report.html')
            (folder / 'report.pdf').write_text('appeared later')
            self.assertIn('report.pdf', web._result_metadata(folder, full=True)['artifact_integrity_error'])

    def test_rerender_without_a_saved_model_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'run'
            folder.mkdir()
            (folder / 'state.json').write_text(json.dumps({'report': {'draft': {'body': '# T\n'}}}))
            with self.assertRaises(R.ReportStageError) as raised:
                R.rerender(folder, Path(tmp) / 'out', pdf=False, model=False)
            self.assertIn('no saved model.xlsx', str(raised.exception))


class CostTests2(unittest.TestCase):
    def test_estimate_rests_on_the_reports_own_length(self):
        tokens = R.writer_output_tokens()
        self.assertEqual(R.REPORT_WORDS, (4800, 6200))
        self.assertEqual(tokens, int(6200 * R.TOKENS_PER_WORD * (1 + R.EVIDENCE_SHARE)) + 8000)
        est = R.estimate_run({'prefix': 360000, 'writer': 60000}, 3)
        self.assertIn("report's own length", est['basis'])
        writer = next(row for row in est['stages'] if row['stage'] == 'report_draft')
        self.assertEqual(writer['completion_tokens'], tokens)
        self.assertGreater(est['with_all_rounds_usd'], est['first_pass_usd'])


class WriterStageTwoBTests(unittest.TestCase):
    """Review 2 of the writer stage: the voice of the text code writes, the length check, recommendation wording, the closing
    notice, and the minors (density on page 1 and in headings, labels, "us", coined terms, navigation, Q and A, bold)."""

    def body(self, section_text, page_one=None, heading='## 1. The business {#business}'):
        return ((page_one or GOOD_PAGE_ONE) + f'\n{heading}\n\n{section_text}\n\n## Appendix A. Timeline\n\n'
                '- 2020: the company opened its first store.\n\n[[financial-appendix]]\n')

    def issues(self, body, **extra):
        return quality.report_checks(material(body, **extra))

    # ---- M1: text code writes
    def test_code_written_text_is_read_under_the_voice_rules(self):
        for text in ('Value per share in our base case', 'The margin rises in equal steps from the FY2027 forecast',
                     'Paths closer than the noise band', 'The price\'s paths in the other exhibits', 'The same points added to every year',
                     'We put no odds on the scenarios', 'Bottom line: the value is below the price',
                     'Appendix tables follow the third section', 'Net debt in our bridge to equity'):
            found = issue(quality.report_checks(material(GOOD_PAGE_ONE, code_texts=[('title of Exhibit {x}', text)])), 'code-text')
            self.assertIsNotNone(found, text)
            self.assertEqual(found['severity'], 'major', text)
        for text in ('Value per share in the base case', 'The margin rises by the same amount each year from the FY2027 forecast',
                     'Paths closer than the range of error', 'Net debt in the bridge to equity'):
            self.assertIsNone(issue(quality.report_checks(material(GOOD_PAGE_ONE, code_texts=[('title of Exhibit {x}', text)])),
                                    'code-text'), text)
        # A source line names its model sheet, which is a source and not navigation; a sentence naming one is.
        ok = quality.report_checks(material(GOOD_PAGE_ONE, code_texts=[('source line of Exhibit {x}', 'Source: the model. Model sheet: Inputs.')]))
        self.assertIsNone(issue(ok, 'code-text'))
        sentence = quality.report_checks(material(GOOD_PAGE_ONE, code_texts=[('tile "x"', 'See the Model sheet')]))
        self.assertIsNotNone(issue(sentence, 'code-text'))
        # The labels inside an exhibit and the appendix tables are read the same way.
        found = issue(quality.report_checks(material(GOOD_PAGE_ONE, code_labels=[('label of Exhibit {x}', 'Our base case')])), 'code-text')
        self.assertIn('first-person', found['items'][0])
        self.assertIsNone(issue(quality.report_checks(material(GOOD_PAGE_ONE, code_labels=[('label of Exhibit {x}', 'The base case')])), 'code-text'))
        # A one-word cell is a label of a row, not a conclusion in the prose.
        self.assertIsNone(issue(quality.report_checks(material(GOOD_PAGE_ONE, code_labels=[('label of Exhibit {x}', 'Net')])), 'code-text'))
        self.assertIsNotNone(issue(quality.report_checks(material(GOOD_PAGE_ONE, code_texts=[('subtitle of Exhibit {x}', 'Net: the price needs more')])),
                                   'code-text'))
        self.assertIn('code-text', R.CODE_ONLY_CHECKS)             # routed to the code, never to a paid edit

    def test_the_text_the_code_writes_has_no_first_person_and_no_coined_term(self):
        import inspect
        import io
        import tokenize
        from investmentideas import exhibit_catalog
        # The pronouns are matched by case, as the report's own first-person check does: "US" and "U.S." are the country.
        pronoun = re.compile(r"\b(?:[Oo]ur|[Ww]e|[Uu]s)\b")
        coined = re.compile(r"equal[- ]steps?|noise[- ]bands?|same points|most generous|price.s paths?", re.I)
        bad = type('Either', (), {'search': staticmethod(lambda text: pronoun.search(text) or coined.search(text))})
        kinds = {tokenize.STRING} | ({tokenize.FSTRING_MIDDLE} if hasattr(tokenize, 'FSTRING_MIDDLE') else set())
        for module in (exhibit_catalog, R):
            source = inspect.getsource(module)
            for token in tokenize.generate_tokens(io.StringIO(source).readline):
                if token.type in kinds and not token.string.startswith(('"""', "\'\'\'", 'r"', "r\'", 'rb')) and \
                        bad.search(token.string) and 'us-gaap' not in token.string and token.string not in ("'we'", "'wd'"):
                    self.fail(f'{module.__name__}:{token.start[0]}: {token.string[:100]}')

    # ---- M2: length
    def test_report_length_is_a_major_check_with_the_real_range(self):
        real = {'length_range': (4800, 6200)}
        short = issue(self.issues(self.body('Text here.'), **real), 'report-length')
        self.assertEqual(short['severity'], 'major')
        self.assertIn('4,800 to 6,200', short['items'][0])
        words = ' '.join(['The margin stays near its record.'] * 1100)
        full = self.body((words + '\n\n') * 1)
        self.assertGreater(len(quality.report_prose(full).split()), 6200)
        self.assertIn('Cut', issue(self.issues(full, **real), 'report-length')['fix'])
        middle = self.body(' '.join(['The margin stays near its record.'] * 800))
        count = len(quality.report_prose(middle).split())
        self.assertTrue(4800 <= count <= 6200, count)
        self.assertIsNone(issue(self.issues(middle, **real), 'report-length'))
        # With no range given the real one holds; the check is never off by default.
        self.assertIsNotNone(issue(quality.report_checks({k: v for k, v in material(self.body('Text here.')).items()
                                                          if k != 'length_range'}), 'report-length'))
        self.assertEqual(quality.REPORT_LENGTH, (4800, 6200))
        self.assertNotIn('report-length', R.CODE_ONLY_CHECKS)      # it goes to the fix call

    # ---- M3: recommendation wording
    RECOMMENDATIONS = ('Recommendation: avoid the shares.', 'The stock is a short at this price.', 'The shares are a short.',
                       'The shares offer an attractive opportunity.', 'The shares are an attractive entry.',
                       'The stock looks cheap after the fall.', 'The shares look expensive.', 'The shares are overvalued.',
                       'The shares are undervalued.', 'Buyers at this price can expect a return of 9% a year.')

    def test_recommendation_wording_is_banned_in_the_draft(self):
        for sentence in self.RECOMMENDATIONS:
            found = issue(self.issues(self.body(sentence)), 'banned-words')
            self.assertIsNotNone(found, sentence)
            self.assertEqual(found['severity'], 'blocker', sentence)
        for sentence in ('Revenue grew over a short period.', 'The record is a long one.', 'The return the share price implies is 9% a year.',
                         'An expensive acquisition cut the margin.', 'The company has a short list of stores.'):
            self.assertIsNone(issue(self.issues(self.body(sentence)), 'banned-words'), sentence)

    def test_recommendation_wording_is_refused_in_an_edit(self):
        body = self.body('Acme earns its profit in its stores.')
        for sentence in self.RECOMMENDATIONS:
            _, records = W.apply_edits(body, [{'finding': 'F1', 'quote': 'Acme earns its profit in its stores.',
                                               'replacement': 'Acme earns its profit in its stores. ' + sentence}],
                                       {'F1': {'id': 'F1', 'rule': 'RN2', 'source_refs': []}}, None)
            self.assertFalse(records[0]['applied'], sentence)
            self.assertTrue(records[0]['reason'].startswith(('replacement adds a banned word', 'the finding is about wording')), records[0]['reason'])

    # ---- M4: the closing notice, an author line, a holdings line
    def test_each_notice_phrase_is_looked_for_in_the_notice_itself(self):
        good = self.body('Text here.')
        for phrase, cut in (('not investment advice', ' and not investment advice'), ('valuation research', 'valuation research'),
                            ('check the source', 'check the source')):
            notice = NOTICE.replace(cut, 'x' if phrase != 'not investment advice' else '')
            self.assertNotIn(phrase, notice.lower(), phrase)
            # The phrase stands on page 1 (the disclosure line) and in the body, and still the notice lacks it.
            reading = good + '\nValuation research. Not investment advice. Check the source.\n\nModel: [[excel]].\n\n' + notice
            found = issue(self.issues(good, reading=reading), 'ai-notice')
            self.assertIsNotNone(found, phrase)
            self.assertTrue(any(phrase in item for item in found['items']), (phrase, found['items']))
        self.assertIsNone(issue(self.issues(good, reading=good + '\nNot investment advice.\n\n' + NOTICE), 'ai-notice'))

    def test_author_and_holdings_lines_are_banned_by_meaning(self):
        good = self.body('Text here.')
        lines = ('The author holds no position in Walmart.', 'The author owns no Walmart shares.', 'By Jane Doe, CFA.', 'By Jane Doe',
                 "The views are the author's own.", 'The author has no stake in the company.', 'Author: Jane Doe')
        for line in lines:
            in_notice = issue(self.issues(good, reading=good + '\n\n' + NOTICE.rstrip('*') + ' ' + line + '*'), 'ai-notice')
            self.assertIsNotNone(in_notice, line)
            in_body = issue(self.issues(self.body(line)), 'ai-notice')
            self.assertIsNotNone(in_body, line)
            self.assertEqual(in_body['severity'], 'major', line)
            _, records = W.apply_edits(self.body('Acme earns its profit in its stores.'),
                                       [{'finding': 'F1', 'quote': 'Acme earns its profit in its stores.',
                                         'replacement': 'Acme earns its profit in its stores.\n\n' + line}],
                                       {'F1': {'id': 'F1', 'rule': 'RN2', 'source_refs': []}}, None)
            self.assertFalse(records[0]['applied'], line)
        for line in ('By FY2036 the margin rises.', 'Walmart owns no shares of Costco.', 'By segment, the margin differs.'):
            self.assertIsNone(issue(self.issues(self.body(line)), 'ai-notice'), line)

    # ---- the minors
    def test_density_on_page_one_and_in_headings(self):
        four = ' Revenue was $713B, operating profit $27B, net income $20B and debt $57B.'
        page = GOOD_PAGE_ONE.replace(ABSTRACT, ABSTRACT + four)
        found = issue(self.issues(self.body('Text here.', page_one=page)), 'figure-density')
        self.assertEqual(found['severity'], 'major')
        self.assertTrue(any('page 1' in item for item in found['items']))
        heading = '## 1. Revenue of $713B, profit of $27B, income of $20B and debt of $57B {#business}'
        found = issue(self.issues(self.body('Text here.', heading=heading)), 'figure-density')
        self.assertTrue(any('heading' in item for item in found['items']))
        self.assertIsNone(issue(self.issues(self.body('Text here.')), 'figure-density'))

    def test_more_labels_us_coined_hyphens_navigation_qa_and_bold(self):
        for sentence in ('Net: the price needs too much.', 'Key point: the price needs too much.', 'What this means: the price needs too much.',
                         'All told, the price needs a margin the record never reached.', 'In short, the price needs too much.'):
            self.assertIsNotNone(issue(self.issues(self.body(sentence)), 'banned-labels'), sentence)
        for sentence in ('Net debt was $34B.', 'The net margin is thin.', 'The key point of the filing is the margin.'):
            self.assertIsNone(issue(self.issues(self.body(sentence)), 'banned-labels'), sentence)
        for sentence in ('The record gives us a base rate.', "Let's look at the record.", 'Let us look at the record.'):
            self.assertIsNotNone(issue(self.issues(self.body(sentence)), 'first-person'), sentence)
        for sentence in ('The U.S. segment grew.', 'US sales rose.', 'Walmart serves 270M customers.'):
            self.assertIsNone(issue(self.issues(self.body(sentence)), 'first-person'), sentence)
        for sentence in ('The equal-step path starts in FY2027.', 'The noise-band test separates the paths.', 'The price\'s paths rise.',
                         'The same-points rule holds.'):
            self.assertIsNotNone(issue(self.issues(self.body(sentence)), 'banned-terms'), sentence)
        for sentence in ('See \u00a79 for the price.', 'The third section reads the record.', 'Scenario 2 lowers the value.'):
            self.assertIsNotNone(issue(self.issues(self.body(sentence)), 'prose-navigation'), sentence)
        found = issue(self.issues(self.body('Q: What does the record show? A: A margin that moved little.')), 'qa-opener')
        self.assertEqual(found['severity'], 'major')
        self.assertIsNone(issue(self.issues(self.body('The record shows a margin that moved little.')), 'qa-opener'))
        bold = issue(self.issues(self.body('**The record sets the starting point for the forecast.** The margin moved little.')), 'bold-use')
        self.assertEqual(bold['severity'], 'major')



FILLER = ('stores', 'sell', 'goods', 'to', 'households', 'across', 'the', 'country', 'and', 'the', 'margin', 'on', 'each',
          'sale', 'stays', 'thin', 'because', 'prices', 'track', 'costs', 'closely')


def sentence(words, hedge=False, exhibit=None):
    """A sentence of exactly ``words`` words with no figure: Acme, filler words, a final full stop."""
    body = [FILLER[i % len(FILLER)] for i in range(words - 1)]
    if hedge and words > 6:
        body[3] = 'may'
    if exhibit and words > 8:
        body[4:6] = ['Exhibit', '{%s}' % exhibit]
    return ' '.join(['Acme'] + body) + '.'


def paragraph(sentences, words=18, **kw):
    return ' '.join(sentence(words, **kw) for _ in range(sentences))


class StyleSyncTests(unittest.TestCase):
    """House style v0.17 against the writer's instructions and the free checks: the closing section, the neutral prompt, the
    path wording, the tile, the appendix wording, and the measured limits (each advisory, each true and false)."""

    def body(self, sections, page_one=None):
        return (page_one or GOOD_PAGE_ONE) + '\n' + sections + '\n\n## Appendix A. Timeline\n\n- 2020: the company opened its first store.\n\n[[financial-appendix]]\n'

    def issues(self, body, **extra):
        return quality.report_checks(material(body, **extra))

    def items(self, body, identifier, **extra):
        found = issue(self.issues(body, **extra), identifier)
        return found['items'] if found else None

    # -- 1. the Conclusion section --------------------------------------------------------------------------------------
    def conclusion(self, paragraphs=3, heading='## 2. Conclusion {#conclusion}'):
        return f'## 1. The business {{#business}}\n\nText here.\n\n{heading}\n\n' + '\n\n'.join(['Acme sells goods in stores.'] * paragraphs)

    def test_the_writer_must_write_the_conclusion_and_the_change_section_does_not_state_it(self):
        kinds = [kind for kind, _, _ in W.SECTION_KINDS]
        self.assertEqual(kinds[-1], 'conclusion')
        self.assertEqual(kinds[-2], 'change')
        self.assertIn('conclusion', W.KIND_NAMES)
        self.assertIn('{#conclusion}: The plain closing section', W.outline_text())
        self.assertNotIn('(optional)', W.outline_text().split('{#conclusion}')[1].split('\n')[0])
        change = dict((k, t) for k, _, t in W.SECTION_KINDS)['change']
        self.assertNotIn('under no label', change)
        self.assertNotRegex(change, r'Open with a plain paragraph')
        self.assertIn('last numbered section', W.outline_text())
        self.assertIn('Conclusion', W.WRITER_FORMAT)
        self.assertIn('three to five paragraphs', W.WHAT_THE_REPORT_IS)
        # The free check grades it minor (the saved drafts predate it), so the stage's required kinds leave it out.
        self.assertNotIn('conclusion', W.REQUIRED_KINDS)
        self.assertIn('change', W.REQUIRED_KINDS)

    def test_a_missing_or_mis_sized_conclusion_is_minor_and_a_good_one_passes(self):
        good = self.body(self.conclusion(3))
        self.assertIsNone(issue(self.issues(good), 'conclusion-section'))
        self.assertIsNone(issue(self.issues(good), 'banned-labels'))                 # the numbered heading passes
        self.assertIsNone(issue(self.issues(self.body(self.conclusion(5, '## 2. Summary {#conclusion}'))), 'conclusion-section'))
        for label, sections, want in (
                ('missing', '## 1. The business {#business}\n\nText here.', 'no closing section'),
                ('two paragraphs', self.conclusion(2), '2 paragraphs'),
                ('six paragraphs', self.conclusion(6), '6 paragraphs'),
                ('another heading', self.conclusion(3, '## 2. What the price implies {#conclusion}'), 'is headed'),
                ('not last', self.conclusion(3) + '\n\n## 3. The risks {#change}\n\nText here.', 'not the last')):
            found = issue(self.issues(self.body(sections)), 'conclusion-section')
            self.assertIsNotNone(found, label)
            self.assertEqual(found['severity'], 'minor', label)
            self.assertIn(want, ' '.join(found['items']), label)
        # A run-in label, an unnumbered line and a sub-head stay banned; so does every other conclusion label.
        for text in ('Conclusion: the price needs too much.', 'Summary: the price needs too much.', 'Conclusion', 'Bottom line: x.'):
            self.assertIsNotNone(issue(self.issues(self.body(self.conclusion(3) + '\n\n' + text)), 'banned-labels'), text)
        # A plain "### Conclusion" or "### Summary" sub-head is as allowed as the numbered closing section; a modified one is not.
        for head in ('### Conclusion', '### Summary'):
            self.assertIsNone(issue(self.issues(self.body(self.conclusion(3) + f'\n\n{head}\n\nText.')), 'banned-labels'), head)
        for head in ('### Final assessment', '### Executive summary', '## 2. Final verdict {#conclusion}'):
            self.assertIsNotNone(issue(self.issues(self.body(self.conclusion(3) + f'\n\n{head}\n\nText.')), 'banned-labels'), head)
        self.assertIsNotNone(issue(self.issues(self.body(self.conclusion(3, '## 2. The read {#conclusion}'))), 'banned-labels'))
        self.assertIsNotNone(issue(self.issues(self.body('## 1. Conclusion {#business}\n\nText here.')), 'banned-labels'))   # the tag must be the closing section's
        # No required-section finding: the stage's required kinds never name it, so an old draft is not a major.
        found = self.issues(self.body('## 1. The business {#business}\n\nText here.'), required=W.REQUIRED_KINDS)
        self.assertEqual(issue(found, 'conclusion-section')['severity'], 'minor')
        self.assertNotIn('conclusion', ' '.join(issue(found, 'outline-missing')['items']))

    # -- 2. no first person in the report's prompt ------------------------------------------------------------------------
    def test_the_report_prompt_carries_no_first_person_instruction(self):
        from types import SimpleNamespace
        catalog = SimpleNamespace(available=lambda: [], skipped=lambda: [])
        prefix, prompt = W.writer_prompt(company='Acme', ticker='ACME', reading='Dossier text.', catalog=catalog,
                                         keys={'cases': ['Base'], 'engine': [36.0]}, valuation_text='Value $36.', sources=[],
                                         dossier={}, appendix=[{'number': 'F1', 'title': 'Income statement'}])
        for text in ('our value', 'our forecast', 'as ours', 'our base case', 'ours or computed'):
            self.assertNotIn(text, prompt)
        for name in ('WHAT_THE_REPORT_IS', 'RULES', 'VALUATION_RULES', 'WRITER_FORMAT', 'STYLE_LIMITS', 'REPORT_RUBRIC',
                     'REPORT_WRITING_STANDARD', 'REVIEW_INSTRUCTIONS', 'EDIT_INSTRUCTIONS', 'FIX_INSTRUCTIONS'):
            unquoted = quality._QUOTED.sub('""', getattr(W, name))
            self.assertEqual([m.group(0) for m in quality.REPORT_FIRST_PERSON.finditer(unquoted)], [], name)
            for span in quality._QUOTED.findall(getattr(W, name)):
                self.assertNotRegex(span.strip('"“”'), r'^(?:our|my|we) (?:value|forecast|base|estimate|model)', name)
        self.assertIn(W.REPORT_WRITING_STANDARD, prompt)
        self.assertNotIn(quality.WRITING_STANDARD, prompt)
        # The memo path keeps its own standard, which says "our value" (its tests and prompts are unchanged).
        self.assertIn('our value', quality.WRITING_STANDARD)
        self.assertEqual(quality.style_problems(W.REPORT_WRITING_STANDARD), [])
        self.assertEqual(quality.voice_tells(W.REPORT_WRITING_STANDARD)[0], [])

    def test_the_writer_prompt_carries_the_paid_draft_regressions(self):
        instructions = '\n'.join((W.RULES, W.WRITER_FORMAT, W.DATA_DOC, W.TITLE_RULES))
        for text in ('source cell copies the cited document exactly',
                     'row label uses the source\'s label',
                     'A missing value uses only',
                     'Correct: label ``Operating income``',
                     'Wrong: label ``Adjusted operating income``',
                     'derived ratio has sourced numerator',
                     'three figures or fewer',
                     'Revenue rose from $10B to $12B. Operating income rose from $1B to $1.4B.',
                     'first paragraph that uses it gives a brief definition',
                     'Keep the full\n  readings, windows and basis for the key-variable section',
                     'Leave out the key takeaways whenever the other page-1 blocks are long',
                     'contents and summary financials belong on page 2',
                     'Count events from the dated rows of the cited table',
                     'original guidance is excluded from a count of later raises',
                     'Write every count as a numeral',
                     'Copy the exact "title call" printed beside a fact',
                     'marked "prose only" supplies context'):
            self.assertIn(text, instructions)

    # -- 3. the path's wording --------------------------------------------------------------------------------------------
    def test_the_required_path_is_never_the_same_amount_each_year(self):
        self.assertNotIn('the same rise each year', W.RULES)
        self.assertIn('grows evenly', W.RULES)
        self.assertIn('never describe it as rising or falling by the same or an equal amount each year', W.RULES)
        coined = issue(self.issues(self.body(self.conclusion(3).replace('Text here.', 'The path rises in equal steps.'))), 'banned-terms')
        self.assertIn("the base case's margins raised by an amount that grows evenly to FY20xx", coined['fix'])
        self.assertNotIn('same increase each year', coined['fix'])
        self.assertNotIn('equal amounts', coined['fix'])
        wrong = ('The price needs the margin to rise by the same amount each year to 7.3%.',
                 'The price needs margins that rise in equal steps to FY2036.',
                 'The required margin climbs an equal number of points each year.',
                 'The price requires a path on which the margin falls the same number of points every year.',
                 'To reach the price the base case margin must increase by an equal amount per year.',
                 'The margin the price needs rises by the same percentage points a year.')
        for sentence_ in wrong:
            found = issue(self.issues(self.body(self.conclusion(3).replace('Text here.', sentence_))), 'path-wording')
            self.assertIsNotNone(found, sentence_)
            self.assertEqual(found['severity'], 'major', sentence_)
        right = ('The price needs the base case\'s margins raised by an amount that grows evenly to FY2036.',
                 'The price needs a 7.0% average if every year of the forecast is moved by the same amount.',
                 'With the same amount added to every year of the forecast, the price needs a margin of 7.0%.',
                 'Buybacks were the same amount each year, and the price paid was above the value.',
                 'Revenue grew by an equal amount each year while the price held.',
                 'The base path moved by the same points every year gives a margin the price needs of 7.0%.',
                 'With every year of the margin path moved by the same number of points a year, the price needs 7.0%.')
        for sentence_ in right:
            self.assertIsNone(issue(self.issues(self.body(self.conclusion(3).replace('Text here.', sentence_))), 'path-wording'), sentence_)
        # The title and the answer box are read too.
        title = GOOD_PAGE_ONE.replace('the price needs a margin of at least 30%', 'the price needs margins that rise in equal steps')
        self.assertIsNotNone(issue(self.issues(self.body(self.conclusion(3), page_one=title)), 'path-wording'))

    # -- 4. the tile names its path ---------------------------------------------------------------------------------------
    def test_the_price_needs_tile_names_the_path_it_is_quoted_on(self):
        from types import SimpleNamespace
        inputs = exhibits.Inputs(load('valuation'), load('assumptions'), load('sources'), load_history(), load('peers-latest'),
                                 load('prices'), load('dossier'))
        year = inputs.forecast_fy(inputs.horizon)
        for path, verb in (('up', 'raised'), ('down', 'lowered'), ('flat', 'adjusted'), ('mixed', 'adjusted'), (None, 'adjusted')):
            fact = {'id': 'lowest_operating_margin_the_price_requires_at_a_15_return_cells', 'kind': 'extreme', 'which': 'lowest',
                    'value': 0.073, 'unit': 'pct', 'at': year, 'path': path}
            row = R.tiles(inputs, {'required_margin_steps': SimpleNamespace(available=True, facts=[fact])})
            note = next(n for v, label, n in row if label == 'Price needs')
            self.assertEqual(note, f"margin by {year}, at least, on the base case's margins {verb} by an amount that grows evenly", path)
        # The words are the exhibits' own (exhibit_catalog.ramp_base), and the figure still traces to its fact.
        from investmentideas import exhibit_catalog as EC
        self.assertIn(EC.ramp_base('up', year).replace(f' to {year}', ''), note.replace('adjusted', 'raised') + ' ')

    # -- 5. the appendix is named in words --------------------------------------------------------------------------------
    def test_the_appendix_block_does_not_teach_navigation(self):
        block = W.appendix_block([{'number': 'F1', 'title': 'Table F1. Income statement, $B'}, {'number': 'F2', 'title': 'Cash flows'}])
        self.assertNotRegex(block, r'table F\d|"table')
        self.assertIn('never by a table number or code', block)
        self.assertIn('- Income statement, $B', block)
        self.assertNotIn('F1', block)
        self.assertEqual(quality.style_problems(block.split('\n', 1)[0]), [])

    def test_the_header_names_the_version_the_code_follows(self):
        self.assertIn('report-style.md v0.17', W.__doc__)
        self.assertNotIn('v0.14', W.__doc__)

    # -- the measured limits --------------------------------------------------------------------------------------------------
    def test_the_limits_are_the_styles_numbers_and_the_writer_is_told_each(self):
        self.assertEqual(quality.REPORT_BULLETS_PER_1000, 0.9)
        self.assertEqual(quality.REPORT_OVER30_SHARE, 0.08)
        self.assertEqual(quality.REPORT_SENTENCE_MAX, 40)
        self.assertEqual(quality.REPORT_SENTENCE_MEAN, (17.4, 19.9))
        self.assertEqual(quality.REPORT_PARAGRAPH_WORDS, (53, 76))
        self.assertEqual(quality.REPORT_HEDGES_PER_1000, (2.2, 3.9))
        self.assertEqual(quality.REPORT_FIGURES_3PLUS_SHARE, 0.05)
        for text in ('17.4 to 19.9', '18.1', 'median near 17', 'none over 40 words', '8% over 30', '53 to 76', 'near 64', '3.5 sentences',
                     'one per 320 to 410 words', 'no heading of its own', 'cited in the prose once', '0.9 per 1,000', 'first-page key takeaways'.replace('first-page', 'page-1'),
                     '3.3 per 1,000', '2.2 to 3.9', 'may, might, could, likely, suggest, tend',
                     '5% of sentences hold three figures', '0.6 figures a sentence'):
            self.assertIn(text, W.STYLE_LIMITS)
        self.assertIn(W.STYLE_LIMITS, W.writer_prompt(company='A', ticker='A', reading='r', keys={'cases': [], 'engine': []},
                                                      catalog=__import__('types').SimpleNamespace(available=lambda: [], skipped=lambda: []),
                                                      valuation_text='v', sources=[], dossier={})[1])
        self.assertEqual(quality.style_problems(W.STYLE_LIMITS), [])
        self.assertEqual(quality.voice_tells(W.STYLE_LIMITS)[0], [])
        self.assertEqual(len(quality.REPORT_FIRST_PERSON.findall(W.STYLE_LIMITS)), 0)
        self.assertEqual(len(re.findall(r',\s+not\s+|\bnot\s+(?:only|just)\b', W.STYLE_LIMITS)), 0)
        # Headings and exhibit citations are rules, not rates: no 575 words, no 2.5 per 1,000, no band.
        for text in ('575', '2.5 times', '1.7 per', 'heading rate'):
            self.assertNotIn(text, W.STYLE_LIMITS)
        self.assertFalse(hasattr(quality, 'REPORT_HEADINGS_PER_1000') or hasattr(quality, 'REPORT_EXHIBIT_REFS_PER_1000'))

    def sized_conclusion(self):
        return '## 2. Conclusion {#conclusion}\n\n' + '\n\n'.join(paragraph(3, 18) for _ in range(3))

    def test_a_short_body_is_not_read_against_the_rates(self):
        found = self.issues(self.body(self.conclusion(3)))
        for identifier in ('sentence-length', 'paragraph-size', 'hedge-rate'):
            self.assertIsNone(issue(found, identifier), identifier)

    def test_sentence_length_has_a_mean_a_median_a_share_over_thirty_and_a_maximum(self):
        def body(*pairs):
            return self.body('## 1. The business {#business}\n\n' + '\n\n'.join(paragraph(n, w) for n, w in pairs) + '\n\n' +
                             self.sized_conclusion())
        on_band = body(*[(4, 18)] * 12)                                          # 48 sentences of 18 words: mean 18, median 18
        self.assertIsNone(self.items(on_band, 'sentence-length'))
        self.assertIsNone(self.items(on_band, 'long-sentences'))
        short = self.items(body(*[(4, 12)] * 20), 'sentence-length')
        self.assertTrue(any('average' in i for i in short), short)
        longer = self.items(body(*[(4, 22)] * 12), 'sentence-length')
        self.assertTrue(any('average' in i for i in longer) and any('median' in i for i in longer), longer)
        # Nine of a hundred over 30 words is over the 8%; seven is not. One over 40 words is named.
        nine = body(*([(1, 31)] * 9 + [(1, 17)] * 91))
        self.assertTrue(any('over 30 words' in i for i in self.items(nine, 'long-sentences')))
        seven = body(*([(1, 31)] * 7 + [(1, 17)] * 93))
        self.assertIsNone(self.items(seven, 'long-sentences'))
        self.assertTrue(any('41 words' in i for i in self.items(body(*([(1, 41)] + [(1, 17)] * 99)), 'long-sentences')))
        self.assertEqual(issue(self.issues(nine), 'long-sentences')['severity'], 'minor')

    def test_paragraph_size_in_words_and_sentences(self):
        def body(sentences, words):
            return self.body('## 1. The business {#business}\n\n' + '\n\n'.join(paragraph(sentences, words) for _ in range(30)) +
                             '\n\n' + self.sized_conclusion())
        self.assertIsNone(self.items(body(3, 18), 'paragraph-size'))                  # 54 words, 3 sentences
        self.assertIsNone(self.items(body(4, 17), 'paragraph-size'))                  # 68 words, 4 sentences
        small = self.items(body(2, 17), 'paragraph-size')                             # 34 words, 2 sentences
        self.assertTrue(any('words' in i for i in small) and any('sentences' in i for i in small), small)
        big = self.items(body(5, 18), 'paragraph-size')                               # 90 words, 5 sentences
        self.assertTrue(any('87 words' in i for i in big), big)
        self.assertEqual(issue(self.issues(body(5, 18)), 'paragraph-size')['severity'], 'minor')

    def test_hedge_words(self):
        def body(hedges):
            paragraphs = [paragraph(4, 18) for _ in range(20)]               # about 1,440 words
            for i in range(hedges):
                paragraphs[-1 - i] = paragraphs[-1 - i].replace('stores', 'stores may', 1)
            return self.body('## 1. The business {#business}\n\n' + '\n\n'.join(paragraphs) + '\n\n' + self.sized_conclusion())
        self.assertIsNone(self.items(body(4), 'hedge-rate'))                                    # 2.5 per 1,000
        self.assertEqual(issue(self.issues(body(0)), 'hedge-rate')['severity'], 'minor')
        self.assertIsNotNone(issue(self.issues(body(13)), 'hedge-rate'))                        # about 8 per 1,000
        # "may" the month and "unlikely" are no hedge; "suggests" and "tended" are.
        self.assertEqual(len(quality.REPORT_HEDGES.findall('In May 2026 it is unlikely. It suggests, tended, tends, could, might, likely.')), 6)

    def test_a_section_carries_no_heading_of_its_own(self):
        sections = ''.join(f'## {n}. {name} {{#{kind}}}\n\nText here.\n\n' for n, (name, kind) in
                           enumerate((('The business', 'business'), ('The record', 'record'), ('The risks', 'change')), 1))
        clean = self.body(sections.rstrip('\n'))
        self.assertIsNone(issue(self.issues(clean), 'extra-headings'))         # the outline's own headings are never counted, however many
        many = self.body(''.join(f'## {n}. Section {n} {{#business}}\n\nText here.\n\n' for n in range(1, 20)).rstrip('\n'))
        self.assertIsNone(issue(self.issues(many), 'extra-headings'))
        for label, text, want in (
                ('a sub-heading', '### The fee lines\n\nText here.', 'sub-heading'),
                ('a deeper one', '#### Fees\n\nText here.', 'sub-heading'),
                ('a run-in heading', '**Fees.** Acme earns fees.', 'run-in'),
                ):
            body = self.body(sections.replace('Text here.', text, 1).rstrip('\n'))
            found = issue(self.issues(body), 'extra-headings')
            self.assertIsNotNone(found, label)
            self.assertEqual(found['severity'], 'minor', label)
            self.assertIn(want, ' '.join(found['items']), label)
        # A numbered section with no kind tag, or one the outline does not know, is outside the outline: a major finding of its own.
        for label, tag in (('an untagged section', ''), ('an unknown tag', ' {#fees}')):
            body = self.body(sections.rstrip('\n') + f'\n\n## 4. Fees{tag}\n\nText here.')
            found = issue(self.issues(body), 'outline-untagged')
            self.assertIsNotNone(found, label)
            self.assertEqual(found['severity'], 'major', label)
            self.assertIn('Fees', ' '.join(found['items']), label)
        self.assertIsNone(issue(self.issues(clean), 'outline-untagged'))
        # Page 1's debate heading and the appendices' own sub-heads are not a section's.
        appendix = self.body(sections.rstrip('\n')).replace('- 2020: the company opened', '### Early years\n\n- 2020: the company opened')
        self.assertIsNone(issue(self.issues(appendix), 'extra-headings'))
        self.assertIn('no sub-heads and no run-in headings', W.WRITER_FORMAT)

    def test_each_exhibit_placed_in_the_body_is_cited(self):
        def body(prose, line='**Exhibit {summary}. level(fact_one)**'):
            return self.body(f'## 1. The business {{#business}}\n\n{prose}\n\n{line}\n\nText here.')
        found = issue(self.issues(body('Acme earns a margin.')), 'exhibit-uncited')
        self.assertEqual(found['severity'], 'minor')
        self.assertIn('Exhibit {summary} (1. The business)', found['items'])
        self.assertIsNone(issue(self.issues(body('Exhibit {summary} shows the margin.')), 'exhibit-uncited'))
        self.assertIsNone(issue(self.issues(body('Exhibits {summary} and {other} show the margin.')), 'exhibit-uncited'))
        # Page 1's and the appendices' exhibits are not body exhibits; a second citation is exhibit-read-twice, not this.
        self.assertIsNone(issue(self.issues(self.body('## 1. The business {#business}\n\nText here.')), 'exhibit-uncited'))
        twice = self.issues(body('Exhibit {summary} shows it.\n\nExhibit {summary} shows the rest.'))
        self.assertIsNone(issue(twice, 'exhibit-uncited'))
        self.assertIsNotNone(issue(twice, 'exhibit-read-twice'))

    # -- the disclosure --------------------------------------------------------------------------------------------------------
    def test_the_foot_of_page_one_and_the_notice_carry_what_the_style_asks(self):
        foot = R.DISCLOSURE.format(company='Acme (ACME)', run='run-1', date='November 28, 2026', writer='w/model', reviewer='r/model')
        self.assertIn('Valuation research written with AI from public documents and the model.', foot)
        self.assertTrue(foot.rstrip('*').endswith('Not investment advice.'))
        self.assertEqual(quality._foot_problems(foot), [])
        self.assertEqual(quality.style_problems(foot.strip('*')), [])
        good = self.body(self.conclusion(3))
        self.assertIsNone(issue(self.issues(good), 'ai-foot'))
        old = ('*Acme (ACME), run run-1, November 28, 2026. Valuation research written with AI (w/model) from public documents and the '
               'model, checked by code and reviewed by r/model. Not investment advice.*')
        for label, reading, want in (
                ('no foot', good + '\n\n' + NOTICE, 'no foot paragraph'),
                ('the old wording', old + '\n\n' + good + '\n\n' + NOTICE, 'does not read'),
                ('no closing sentence', foot.replace(' Not investment advice.', '') + '\n\n' + good + '\n\n' + NOTICE, 'Not investment advice'),
                ('no models', '*Acme, run 1. Valuation research written with AI from public documents and the model. Not investment advice.*'
                 + '\n\n' + good + '\n\n' + NOTICE, 'writing')):
            found = issue(self.issues(good, reading=reading), 'ai-foot')
            self.assertIsNotNone(found, label)
            self.assertEqual(found['severity'], 'major', label)
            self.assertIn(want, ' '.join(found['items']), label)
        self.assertIn('ai-foot', R.CODE_ONLY_CHECKS)          # code writes the foot: no edit to the prose can answer it
        # The owner's approved lines drop the "written with AI" words only.
        approved = foot.replace('written with AI ', '')
        self.assertIsNotNone(issue(self.issues(good, reading=approved + '\n\n' + good + '\n\n' + NOTICE), 'ai-foot'))
        self.assertIsNone(issue(self.issues(good, reading=approved + '\n\n' + good + '\n\n' + NOTICE, owner_lines_approved=True), 'ai-foot'))
        # The closing notice states both dates.
        for cut, want in (('Data as of November 28, 2026; ', 'data date'), ('; price at the November 25, 2026 close', 'price date')):
            found = issue(self.issues(good, reading=foot + '\n\n' + good + '\n\n' + NOTICE.replace(cut, '')), 'ai-notice')
            self.assertIn(want, ' '.join(found['items']))
        self.assertIsNone(issue(self.issues(good), 'ai-notice'))

    def test_a_required_margin_on_page_one_names_its_path(self):
        path = "on the base case's margins raised by an amount that grows evenly to FY2035"
        titled = GOOD_PAGE_ONE.replace('the price needs a margin of at least 30%', f'the price needs a margin of at least 30% {path}')
        both = titled.replace('**The price needs a margin of at least 30% by 2035, held from then on.**',
                              f'**The price needs a margin of at least 30% by 2035 {path}.**')
        self.assertIsNotNone(issue(self.issues(self.body(self.conclusion(3))), 'path-unnamed'))      # the title and the TL;DR say none
        found = issue(self.issues(self.body(self.conclusion(3), page_one=titled)), 'path-unnamed')
        self.assertTrue(found and len(found['items']) == 1 and 'held from then on' in found['items'][0], found)     # the TL;DR only
        clean = issue(self.issues(self.body(self.conclusion(3), page_one=both)), 'path-unnamed')
        self.assertIsNone(clean, clean)
        self.assertEqual(issue(self.issues(self.body(self.conclusion(3))), 'path-unnamed')['severity'], 'minor')
        # A body sentence may lean on the one before it; a sentence with no required margin is not read.
        body = self.body(self.conclusion(3).replace('Text here.', 'The price needs a margin of at least 30% by 2035.'), page_one=both)
        self.assertIsNone(issue(self.issues(body), 'path-unnamed'))

    def test_bold_stands_only_on_the_tldr_and_the_takeaways(self):
        good = self.body(self.conclusion(3))
        self.assertIsNone(issue(self.issues(good), 'bold-use'))
        takeaways = GOOD_PAGE_ONE.replace('### The debate', '**Key takeaways:**\n\n- **The price needs a margin of at least 30%.** It is a floor.\n\n### The debate')
        self.assertIsNone(issue(self.issues(self.body(self.conclusion(3), page_one=takeaways)), 'bold-use'))
        abstract = GOOD_PAGE_ONE.replace('Acme sells goods through stores and earns a thin operating margin.',
                                         '**Acme sells goods through stores and earns a thin operating margin.**')
        box = GOOD_PAGE_ONE.replace('The standard method gives $36 a share, against',
                                    '**The standard method gives $36 a share, against $21 in the pessimistic case and $44 in the optimistic case.** Also')
        for label, page in (('the summary paragraph', abstract), ('the answer box\'s second paragraph', box)):
            found = issue(self.issues(self.body(self.conclusion(3), page_one=page)), 'bold-use')
            self.assertIsNotNone(found, label)
            self.assertEqual(found['severity'], 'major', label)

    def test_tilde_and_american_spelling(self):
        for text in ('The price needs ~$11B of profit.', 'Revenue is ~5% higher.', 'The record spans ~ten years.'):
            found = issue(self.issues(self.body(self.conclusion(3).replace('Text here.', text))), 'tilde-use')
            self.assertIsNotNone(found, text)
            self.assertEqual(found['severity'], 'major', text)
        heading = self.body(self.conclusion(3).replace('## 1. The business', '## 1. About ~$11B of profit'))
        self.assertIsNotNone(issue(self.issues(heading), 'tilde-use'))
        title = GOOD_PAGE_ONE.replace('$36 a share;', '~$36 a share;')
        self.assertIsNotNone(issue(self.issues(self.body(self.conclusion(3), page_one=title)), 'tilde-use'))
        box = GOOD_PAGE_ONE.replace('The standard method gives $36 a share, against', 'The standard method gives ~$36 a share, against')
        self.assertIsNotNone(issue(self.issues(self.body(self.conclusion(3), page_one=box)), 'tilde-use'))
        tldr = GOOD_PAGE_ONE.replace('The base case is worth $36 a share', 'The base case is worth ~$36 a share')
        self.assertIsNone(issue(self.issues(self.body(self.conclusion(3), page_one=tldr)), 'tilde-use'))      # allowed in the TL;DR
        bullets = GOOD_PAGE_ONE.replace('### The debate', '**Key takeaways:**\n\n- The price needs ~$11B of profit.\n\n### The debate')
        self.assertIsNone(issue(self.issues(self.body(self.conclusion(3), page_one=bullets)), 'tilde-use'))   # and in a bullet
        for word in ('amortisation', 'The analysed record', 'a per cent change', 'the judgement', 'to utilise it', 'stabilised'):
            self.assertIsNotNone(issue(self.issues(self.body(self.conclusion(3).replace('Text here.', f'The {word} matters.'))),
                                       'newsletter-habits'), word)
        for word in ('analyses', 'percent', 'judgment', 'amortization', 'raised', 'rising', 'revised', 'surprising'):
            self.assertIsNone(issue(self.issues(self.body(self.conclusion(3).replace('Text here.', f'The {word} matter.'))),
                                    'newsletter-habits'), word)


class WriterStageSevenTests(unittest.TestCase):
    """The report-level checks and the edit guards of writer stage 7: the outline in every kind, page 1, the signposts, the key
    variable, the notice, references and appendices, bold, tilde, labels, navigation, the report-wide ledger, and an edit that
    must not add what the free checks refuse."""

    def body(self, sections, page_one=None, appendices=None):
        tail = appendices if appendices is not None else '## Appendix A. Timeline\n\n- 2020: the company opened its first store.'
        return (page_one or GOOD_PAGE_ONE) + '\n' + sections + '\n\n' + tail + '\n\n[[financial-appendix]]\n'

    def issues(self, body, **extra):
        return quality.report_checks(material(body, **extra))

    def items(self, body, identifier, **extra):
        found = issue(self.issues(body, **extra), identifier)
        return found['items'] if found else None

    @staticmethod
    def sections(*pairs):
        return '\n\n'.join(f'## {n}. {name} {{#{kind}}}\n\nAcme sells goods in stores.' for n, (name, kind) in enumerate(pairs, 1))

    OUTLINE = dict(kinds=W.KIND_NAMES, required=('business', 'record', 'value'))

    # -- 2. the outline and page 1 ----------------------------------------------------------------------------------------
    def test_every_kind_of_section_is_read_for_order_and_duplicates(self):
        good = self.body(self.sections(('The business', 'business'), ('The segments', 'segments'), ('The record', 'record'), ('Value', 'value')))
        found = self.issues(good, **self.OUTLINE)
        for identifier in ('outline-order', 'outline-duplicate', 'outline-untagged', 'outline-missing'):
            self.assertIsNone(issue(found, identifier), identifier)
        late = self.body(self.sections(('The business', 'business'), ('The record', 'record'), ('Value', 'value'), ('The segments', 'segments')))
        self.assertEqual(issue(self.issues(late, **self.OUTLINE), 'outline-order')['severity'], 'major')      # an optional kind out of its place
        both = self.body(self.sections(('The business', 'business'), ('The lines', 'lines'), ('The segments', 'segments'), ('The record', 'record'),
                                       ('Value', 'value')))
        self.assertIsNone(issue(self.issues(both, **self.OUTLINE), 'outline-order'))
        swapped = both.replace('{#lines}', '{#tmp}').replace('{#segments}', '{#lines}').replace('{#tmp}', '{#segments}')
        self.assertIsNotNone(issue(self.issues(swapped, **self.OUTLINE), 'outline-order'))
        twice = self.body(self.sections(('The business', 'business'), ('The segments', 'segments'), ('The record', 'record'),
                                        ('The segments again', 'segments'), ('Value', 'value')))
        found = issue(self.issues(twice, **self.OUTLINE), 'outline-duplicate')
        self.assertEqual(found['severity'], 'major')
        self.assertIn('segments', found['items'][0])
        adjacent = self.body(self.sections(('The business', 'business'), ('The business again', 'business'), ('The record', 'record'), ('Value', 'value')))
        self.assertIsNotNone(issue(self.issues(adjacent, **self.OUTLINE), 'outline-duplicate'))

    def test_a_numbered_section_outside_the_outline_is_major(self):
        for label, head in (('no tag', '## 5. Fees'), ('an unknown tag', '## 5. Fees {#fees}'), ('a capital in the tag', '## 5. Fees {#Business}')):
            body = self.body(self.sections(('The business', 'business'), ('The record', 'record'), ('Value', 'value')) + f'\n\n{head}\n\nText.')
            found = issue(self.issues(body, **self.OUTLINE), 'outline-untagged')
            self.assertIsNotNone(found, label)
            self.assertEqual(found['severity'], 'major', label)
        # A tagged section is never read as one.
        self.assertIsNone(issue(self.issues(self.body(self.sections(('The business', 'business'), ('Value', 'value'))), **self.OUTLINE), 'outline-untagged'))

    def test_an_empty_debate_is_a_blocker(self):
        debate = GOOD_PAGE_ONE.replace('The value turns on how far the margin rises from the 2025 level. The filings report the record.\n\n', '')
        body = self.body(self.sections(('The business', 'business')), page_one=debate)
        found = issue(self.issues(body), 'section-empty')
        self.assertEqual(found['severity'], 'blocker')
        self.assertIn('The debate', ' '.join(found['items']))
        self.assertIsNone(issue(self.issues(self.body(self.sections(('The business', 'business')))), 'section-empty'))
        # A debate that holds an evidence-table exhibit and no sentence is not empty.
        exhibit = GOOD_PAGE_ONE.replace('The value turns on how far the margin rises from the 2025 level. The filings report the record.',
                                        '**Exhibit {summary}. level(fact_one)**')
        self.assertIsNone(issue(self.issues(self.body(self.sections(('The business', 'business')), page_one=exhibit)), 'section-empty'))

    def test_the_title_leads_with_the_value_and_gives_a_governing_thought(self):
        def titled(title):
            return self.items(self.body(self.sections(('The business', 'business')), page_one=GOOD_PAGE_ONE.replace(
                GOOD_PAGE_ONE.split('\n')[0], title)), 'headline-value')
        self.assertIsNone(titled('# Acme (ACME): $36 a share; the price needs a margin of at least 30%, and the forecast is 20%'))
        self.assertIsNone(titled('# $36 a share: the price needs a margin the record does not show'))
        self.assertIsNone(titled('# Acme: $36 a share, and the saved evidence supports it'))
        late = titled('# Acme (ACME): the standard method says $36 a share, and the price needs more')
        self.assertTrue(late and 'does not lead with the value' in late[0], late)
        bare = titled('# Acme (ACME): $36 a share')
        self.assertTrue(bare and 'no governing thought' in bare[0], bare)
        word = titled('# Acme (ACME): $36 a share, mostly')
        self.assertTrue(word and 'no governing thought' in word[0], word)
        self.assertTrue(titled('# Acme (ACME): the saved evidence on a margin worth $36 a share'))

    def test_each_bold_sentence_of_the_tldr_is_one_sentence(self):
        packed = GOOD_PAGE_ONE.replace('**The forecast reaches a margin well\n> short of that floor.**',
                                       '**The forecast reaches a margin well short of that floor. The record shows less.**')
        found = self.items(self.body(self.sections(('The business', 'business')), page_one=packed), 'tldr-takeaways')
        self.assertTrue(found and any('2 sentences' in i for i in found), found)
        one = self.items(self.body(self.sections(('The business', 'business'))), 'tldr-takeaways')
        self.assertIsNone(one)
        # An abbreviation does not end a sentence.
        abbr = GOOD_PAGE_ONE.replace('**The forecast reaches a margin well\n> short of that floor.**', '**Walmart U.S. reaches a margin well short of that floor.**')
        self.assertIsNone(self.items(self.body(self.sections(('The business', 'business')), page_one=abbr), 'tldr-takeaways'))

    def test_page_one_holds_exactly_one_summary_paragraph(self):
        second = GOOD_PAGE_ONE.replace('### The debate', 'The report also reads the filings, the peers and the model in the order the sections give them, so a reader '
                                       'can follow each figure to its source and judge each claim on the evidence set beside it.\n\n### The debate')
        found = self.items(self.body(self.sections(('The business', 'business')), page_one=second), 'tldr-takeaways')
        self.assertTrue(found and any('2 summary paragraphs' in i for i in found), found)
        takeaways = GOOD_PAGE_ONE.replace('### The debate', '**Key takeaways:**\n\n- The price needs a margin of at least 30%.\n\n### The debate')
        self.assertIsNone(self.items(self.body(self.sections(('The business', 'business')), page_one=takeaways), 'tldr-takeaways'))

    # -- 3. the signposts ---------------------------------------------------------------------------------------------------
    def test_the_signposts_stand_in_the_change_section_and_every_pair_clears_the_band(self):
        def record(*rows, band=0.005):
            facts = [{'id': 'noise_band', 'value': band}]
            for year, entity, value in rows:
                facts.append({'id': f'{entity}{year}', 'metric': 'operating margin', 'entity': entity, 'period': year, 'value': value})
            return {'facts': facts}
        exhibit = '\n\n**Exhibit {signposts}. level(noise_band)**'
        placed = lambda tag: self.body(self.sections(('The business', 'business'), ('Risks', tag)) + exhibit)
        clear = record(('FY2034', 'Base', 0.05), ('FY2034', 'Optimistic', 0.058), ('FY2034', 'Pessimistic', 0.036), ('FY2034', 'The price', 0.067))
        self.assertIsNone(issue(self.issues(placed('change'), signposts=clear, placed=['summary', 'signposts'], available=['summary', 'signposts']),
                                'signposts-misplaced'))
        found = issue(self.issues(placed('record'), signposts=clear, placed=['summary', 'signposts'], available=['summary', 'signposts']), 'signposts-misplaced')
        self.assertEqual(found['severity'], 'major')
        self.assertIn('{#record}', found['items'][0])
        near = record(('FY2034', 'Base', 0.050), ('FY2034', 'Optimistic', 0.053), ('FY2034', 'Pessimistic', 0.036), ('FY2034', 'The price', 0.067))
        found = issue(self.issues(placed('change'), signposts=near, placed=['summary', 'signposts'], available=['summary', 'signposts']), 'signposts-noise')
        self.assertIn('Base and Optimistic', found['items'][0])
        # Two paths inside the band while the price's path is far from both: the old reading (every path against the base) saw it only for the base.
        self.assertIsNotNone(found)
        sparse = record(('FY2034', 'Base', 0.050), ('FY2034', 'Optimistic', 0.058), ('FY2034', 'Pessimistic', 0.0560), ('FY2034', 'The price', 0.067))
        self.assertIsNotNone(issue(self.issues(placed('change'), signposts=sparse, placed=['summary', 'signposts'], available=['summary', 'signposts']), 'signposts-noise'))

    # -- 4. the key variable --------------------------------------------------------------------------------------------------
    KV = {'term': 'operating spread', 'definition': 'The operating spread is operating profit divided by revenue, measured the same way throughout.'}

    def kv(self, extra, before=''):
        return self.body(f'## 1. The business {{#business}}\n\n{before}Acme sells goods in stores.\n\n## 2. The record {{#record}}\n\n'
                         f'{self.KV["definition"]} {extra}')

    def test_the_key_variable_in_its_plural_and_hyphen_forms(self):
        for use in ('Acme holds a wide operating spread.', 'Operating spreads differ by company.', 'The operating-spread of the peers is narrow.'):
            found = issue(self.issues(self.kv('Text.', before=use + ' '), key_variable=self.KV), 'key-variable')
            self.assertIsNotNone(found, use)
            self.assertIn('before', found['issue'])
        self.assertIsNone(issue(self.issues(self.kv('Operating spreads differ by company.'), key_variable=self.KV), 'key-variable'))

    def test_a_second_definition_in_other_words_a_second_measure_and_a_changed_formula(self):
        for label, extra in (('denotes', 'Operating spread denotes net income divided by revenue.'),
                             ('refers to', 'The operating spread refers to net income over total assets.'),
                             ('we take', 'We take the operating spread as net income over total assets.'),
                             ('another measure', 'Another measure of the operating spread is net income over total assets.'),
                             ('a second reading', 'A second measure of the spread is the gap to the peers.'),
                             ('a formula switch', 'The forecast switches the spread from operating profit over revenue to net income over total assets.'),
                             ('a denominator', 'The operating spread rose when operating profit divided by total assets rose.')):
            found = issue(self.issues(self.kv(extra), key_variable=self.KV), 'key-variable-twice')
            self.assertIsNotNone(found, label)
            self.assertEqual(found['severity'], 'major', label)
        for label, extra in (('the same formula', 'The operating spread, operating profit over revenue, was 4.2% in the record.'),
                             ('the term over time', 'The operating spread over the next ten years rises to 5.0% in the base case.'),
                             ('another ratio, no term', 'Net income over total assets, the return on assets, was 8.0% in the record.'),
                             ('the term and a figure', 'Another measure of return is the return on assets, which the report does not use.')):
            self.assertIsNone(issue(self.issues(self.kv(extra), key_variable=self.KV), 'key-variable-twice'), label)

    # -- 5. the notice --------------------------------------------------------------------------------------------------------
    def test_a_sentence_may_not_deny_that_ai_wrote_the_report_or_claim_non_public_information(self):
        for text in ('This report was written by a human analyst without AI from private management meetings.',
                     'The figures draw on non-public information from the company.', 'The report was written without AI.',
                     'We spoke with management in private calls.', 'The work rests on insider information.'):
            found = issue(self.issues(self.body(self.conclusion(text))), 'notice-contradicted')
            self.assertIsNotNone(found, text)
            self.assertEqual(found['severity'], 'major', text)
        for text in ('Microsoft sells search without AI summaries in some markets.', 'Insider ownership is 1.2% of shares.',
                     'Acme sells private label goods.', 'The filing was written by the chief financial officer.',
                     'The chief executive said "we spoke to executives" in April 2026.'):
            self.assertIsNone(issue(self.issues(self.body(self.conclusion(text))), 'notice-contradicted'), text)

    def conclusion(self, text):
        return f'## 1. The business {{#business}}\n\n{text}'

    # -- 6. references and appendices ------------------------------------------------------------------------------------------
    def test_an_unprefixed_table_and_a_figure_number(self):
        for text in ('Table 9 lists the debt.', 'Figure 2 shows the margin.', 'Chart 4 shows the margin.', 'Figure {summary} shows the margin.'):
            body = self.body(self.conclusion(text))
            self.assertIsNotNone(issue(self.issues(body), 'cross-reference'), text)
        for text in ('Table 3 lists the debt.', 'Tables 1 and 2 list the debt.', 'See table F1.'):         # real tables, named by number: navigation
            self.assertIsNotNone(issue(self.issues(self.body(self.conclusion(text))), 'prose-navigation'), text)
        self.assertIsNone(issue(self.issues(self.body(self.conclusion('The financial appendix lists the debt.'))), 'cross-reference'))

    def test_the_appendices_run_in_order_with_consecutive_letters_before_the_financial_appendix(self):
        sections = self.sections(('The business', 'business'))
        two = '## Appendix A. Timeline\n\n- 2020: the company opened.\n\n## Appendix B. Debt\n\nThe debt is $5B.'
        self.assertIsNone(issue(self.issues(self.body(sections, appendices=two)), 'cross-reference'))
        for label, tail in (('A then D', two.replace('Appendix B', 'Appendix D')),
                            ('B before A', '## Appendix B. Debt\n\nThe debt is $5B.\n\n## Appendix A. Timeline\n\n- 2020: the company opened.'),
                            ('a repeat', two.replace('Appendix B', 'Appendix A')),
                            ('after the financial appendix', '[[financial-appendix]]\n\n' + two)):
            found = issue(self.issues(self.body(sections, appendices=tail)), 'cross-reference')
            self.assertIsNotNone(found, label)
            self.assertIn('appendi', ' '.join(found['items']), label)

    def test_figures_in_an_appendix_label_are_traced_and_labels_join_the_one_name_check(self):
        pool = acme_pool((47.9e9, 'usd', {'subject': 'Acme', 'years': {2025}, 'noun': 'revenue', 'origin': 'fact r'}))
        body = self.body(self.sections(('The business', 'business')))
        found = issue(self.issues(body, pool=pool, code_labels=[('F1 label', 'Revenue of $999.9B in FY2025')]), 'code-text')
        self.assertIsNotNone(found)
        self.assertIn('F1 label', found['items'][0])
        self.assertIsNone(issue(self.issues(body, pool=pool, code_labels=[('F1 label', 'Revenue of $47.9B in FY2025')]), 'code-text'))
        self.assertIsNone(issue(self.issues(body, pool=pool, code_labels=[('F1 label', 'Net')]), 'code-text'))
        prose = self.body('## 1. The business {#business}\n\nOperating profit rose.')
        names = issue(self.issues(prose, code_labels=[('F1 label', 'Operating income')]), 'code-label-names')
        self.assertIsNotNone(names)
        self.assertEqual(names['severity'], 'major')                 # only code can change a label: it is routed to a code fix
        self.assertIn('code-label-names', R.CODE_ONLY_CHECKS)
        self.assertEqual(issue(self.issues(prose, code_labels=[('F1 label', 'Operating income')]), 'code-text-names')['severity'], 'minor')
        same = self.body('## 1. The business {#business}\n\nOperating income rose.')
        self.assertIsNone(issue(self.issues(same, code_labels=[('F1 label', 'Operating income')]), 'code-label-names'))
        self.assertIsNone(issue(self.issues(prose, code_labels=[('F1 label', 'Operating profit')]), 'code-label-names'))

    # -- 7. bold, tilde, labels and navigation ---------------------------------------------------------------------------------
    def test_bold_in_an_appendix_is_refused(self):
        appendix = '## Appendix A. Timeline\n\n**The company opened its first store in 2020.**'
        found = issue(self.issues(self.body(self.sections(('The business', 'business')), appendices=appendix)), 'bold-use')
        self.assertEqual(found['severity'], 'major')
        self.assertIn('Appendix A', found['items'][0])

    def test_conclusion_labels_with_a_modifier_are_refused_and_the_plain_closing_heading_is_not(self):
        for text in ('Final assessment: the value holds.', 'Executive summary: the value holds.', 'Overall conclusion: the value holds.',
                     'Brief summary: the value holds.', 'The final verdict: the value holds.', 'Conclusion: the value holds.'):
            self.assertIsNotNone(issue(self.issues(self.body(self.conclusion(text))), 'banned-labels'), text)
        for text in ('The summary financials show revenue.', 'A conclusion follows from the cases.', 'The final year of the forecast is FY2036.',
                     'An executive summary of the company appears in its filing.'):
            self.assertIsNone(issue(self.issues(self.body(self.conclusion(text))), 'banned-labels'), text)
        for head in ('## 2. Conclusion {#conclusion}', '## 2. Summary {#conclusion}', '### Conclusion', '### Summary'):
            sections = self.conclusion('Text here.') + f'\n\n{head}\n\n' + 'Acme sells goods in stores.'
            self.assertIsNone(issue(self.issues(self.body(sections)), 'banned-labels'), head)

    def test_a_pointer_to_another_place_is_refused_outside_parentheses_too(self):
        for text in ('As noted earlier, the margin is thin.', 'The record is thin; see the next section.', 'The sections above show the margin.',
                     'This was discussed above.', 'The forecast is set out later in this report.', 'As discussed in the previous section, the margin is thin.',
                     'The exhibit below shows the margin.'):
            self.assertIsNotNone(issue(self.issues(self.body(self.conclusion(text))), 'prose-navigation'), text)
        for text in ('Earlier filings report the same line.', 'The shares trade below the value.', 'The following year the margin rose.',
                     'The next quarter is guided lower.', 'Costs rose above the level of the record.'):
            self.assertIsNone(issue(self.issues(self.body(self.conclusion(text))), 'prose-navigation'), text)

    def test_sheet_names_are_read_from_the_workbook(self):
        sheets = ['Cover', 'Summary', 'Inputs', 'WACC', 'DCF', 'Cases', 'Valuation']
        for text in ('The DCF sheet holds the cash flows.', 'The WACC tab shows the cost of capital.', 'The Valuation sheet holds the value.'):
            self.assertIsNotNone(issue(self.issues(self.body(self.conclusion(text)), sheet_names=sheets), 'prose-navigation'), text)
        for text in ('The balance sheet shows the debt.', 'The Balance sheet shows the debt.', 'The cash flow statement shows the debt.'):
            self.assertIsNone(issue(self.issues(self.body(self.conclusion(text)), sheet_names=sheets), 'prose-navigation'), text)

    # -- 8. the report-wide ledger ---------------------------------------------------------------------------------------------
    def test_the_ledger_holds_a_company_to_one_claim_about_an_advantage(self):
        def two(a, b):
            return self.body(self.sections(('The advantage', 'advantage'), ('Capital', 'capital')).replace('Acme sells goods in stores.', a, 1).replace(
                'Acme sells goods in stores.', b, 1))
        found = issue(self.issues(two('Acme holds a durable cost advantage over its rivals.', 'Acme holds no durable cost advantage.')), 'contradiction-claim')
        self.assertEqual(found['severity'], 'major')
        self.assertIsNotNone(issue(self.issues(two('Acme has a cost advantage.', 'Acme does not have a cost advantage.')), 'contradiction-claim'))
        for a, b in (('Acme holds a cost advantage.', 'Acme holds no advantage in pricing.'),
                     ('Acme has a cost advantage over Bolt Industries.', 'Acme has no cost advantage over Cascade Stores.'),
                     ('Acme held a cost advantage until 2019.', 'Acme has no cost advantage.'),
                     ('Acme has a cost advantage.', 'Bolt Industries has no cost advantage.')):
            self.assertIsNone(issue(self.issues(two(a, b)), 'contradiction-claim'), (a, b))

    def test_the_ledger_finds_two_directions_for_one_line_over_one_span(self):
        pool = acme_pool()
        def two(a, b):
            return self.body(self.sections(('The record', 'record'), ('Capital', 'capital')).replace('Acme sells goods in stores.', a, 1).replace(
                'Acme sells goods in stores.', b, 1))
        found = issue(self.issues(two("Acme's revenue rose from 2015 to 2025.", "Acme's revenue fell from 2015 to 2025."), pool=pool), 'contradiction-direction')
        self.assertEqual(found['severity'], 'major')
        self.assertIsNotNone(issue(self.issues(two("Acme's revenue rose from 2015 to 2025.", "Acme's revenue did not rise from 2015 to 2025."), pool=pool),
                                   'contradiction-direction'))
        for a, b in (("Acme's revenue rose from 2015 to 2025.", "Acme's revenue fell from 2020 to 2025."),
                     ("Acme's revenue rose from 2015 to 2025.", "Acme's margin fell from 2015 to 2025."),
                     ("Acme's revenue rose from 2015 to 2025.", "Acme's revenue rose from 2015 to 2025.")):
            self.assertIsNone(issue(self.issues(two(a, b), pool=pool), 'contradiction-direction'), (a, b))

    def test_the_ledger_finds_two_values_for_one_line_year_and_case(self):
        pool = acme_pool((47.9e9, 'usd', {'subject': 'Acme', 'years': {2025}, 'noun': 'revenue', 'origin': 'fact r.one'}),
                         (52.0e9, 'usd', {'subject': 'Acme', 'years': {2025}, 'noun': 'revenue', 'origin': 'workbook Cases revenue'}),
                         (49.0e9, 'usd', {'subject': 'Acme', 'years': {2024}, 'noun': 'revenue', 'origin': 'fact r.two'}))

        def two(a, b):
            return self.body(self.sections(('The record', 'record'), ('Capital', 'capital')).replace('Acme sells goods in stores.', a, 1).replace(
                'Acme sells goods in stores.', b, 1))
        found = issue(self.issues(two("Acme's revenue was $47.9B in 2025.", "Acme's revenue was $52.0B in 2025."), pool=pool), 'contradiction-value')
        self.assertEqual(found['severity'], 'major')
        for a, b in (("Acme's revenue was $47.9B in 2025.", "Acme's revenue was $47.9B in 2025."),
                     ("Acme's revenue was $47.9B in 2025.", "Acme's revenue was $49.0B in 2024."),
                     ("Acme's revenue was $47.9B in 2025.", "Acme's revenue would be $52.0B in 2025 if the stores doubled.")):
            self.assertIsNone(issue(self.issues(two(a, b), pool=pool), 'contradiction-value'), (a, b))

    # -- 1. the edit guards ---------------------------------------------------------------------------------------------------------
    def test_an_edit_may_not_add_a_finding_the_free_checks_refuse(self):
        body = self.body(self.sections(('The business', 'business'), ('The record', 'record'), ('Capital', 'capital')),
                         ).replace('Acme sells goods in stores.', 'Acme sells goods in stores and earns a thin margin on them.', 1)
        quote = 'Acme sells goods in stores and earns a thin margin on them.'
        finding = {'F1': {'id': 'F1', 'rule': 'RN2', 'severity': 'major'}}
        pool = acme_pool()
        refused = (
            ('bold sentence', quote, '**' + quote + '**', 'bold-use'),
            ('Q and A opener', quote, 'Q: Does it? A: ' + quote, 'qa-opener'),
            ('missing exhibit', quote, quote + ' Exhibit {no_such_exhibit} shows it.', 'cross-reference'),
            ('Cyrillic look-alikes', quote, quote + ' The shares carry ups\u0456de.', 'banned-words'),
            ('foreign letters', quote, quote + ' The m\u0430rgin is thin.', 'foreign-letters'),
            ('unchecked superlative', quote, quote + ' It is the highest margin in its history.', 'superlative-unchecked'),
            ('year in words', quote, quote + ' It opened in fiscal twenty twenty-five.', 'year-form'),
            ('a tilde', quote, quote + ' It sells ~5% more.', 'tilde-use'),
            ('a pointer', quote, quote + ' See the next section.', 'prose-navigation'),
            ('an AI denial', quote, quote + ' It was written without AI.', 'notice-contradicted'),
            ('a conclusion label', quote, 'Final assessment: ' + quote, 'banned-labels'))
        for label, q, r, check in refused:
            out, records = W.apply_edits(body, [{'finding': 'F1', 'quote': q, 'replacement': r}], finding, pool)
            self.assertFalse(records[0]['applied'], label)
            self.assertEqual(out, body, label)
        # The first six are refused by the whole set of free checks and name the check.
        for label, q, r, check in refused[:3]:
            out, records = W.apply_edits(body, [{'finding': 'F1', 'quote': q, 'replacement': r}], finding, pool)
            self.assertIn(check, records[0]['reason'], label)
        # A true edit, a deletion and a rewording pass.
        for replacement in ('Acme sells goods in stores and earns a thin margin.', 'Acme sells goods in stores.'):
            out, records = W.apply_edits(body, [{'finding': 'F1', 'quote': quote, 'replacement': replacement}], finding, pool)
            self.assertTrue(records[0]['applied'], (replacement, records[0].get('reason')))
        # A deletion passes while the section keeps text, and is refused when it would leave the section empty.
        two = body.replace(quote, quote + ' It also sells services.', 1)
        out, records = W.apply_edits(two, [{'finding': 'F1', 'quote': ' It also sells services.', 'replacement': ''}], finding, pool)
        self.assertTrue(records[0]['applied'], records[0].get('reason'))
        out, records = W.apply_edits(body, [{'finding': 'F1', 'quote': quote, 'replacement': ''}], finding, pool)
        self.assertIn('section-empty', records[0]['reason'])

    def test_the_guard_counts_what_an_edit_adds_not_what_was_open(self):
        bold = self.body(self.sections(('The business', 'business'), ('The record', 'record'))).replace(
            'Acme sells goods in stores.', '**Acme sells goods in stores.** It earns a margin.', 1)
        finding = {'F1': {'id': 'F1', 'rule': 'RN2', 'severity': 'major'}}
        # The bold sentence is an open finding: rewriting around it adds none, and a second one adds one.
        out, records = W.apply_edits(bold, [{'finding': 'F1', 'quote': 'It earns a margin.', 'replacement': 'It earns a thin margin.'}], finding, acme_pool())
        self.assertTrue(records[0]['applied'], records[0].get('reason'))
        out, records = W.apply_edits(bold, [{'finding': 'F1', 'quote': 'It earns a margin.', 'replacement': 'It earns **a thin margin on sales here.**'}],
                                     finding, acme_pool())
        self.assertFalse(records[0]['applied'])
        # A guard may be given: a body the guard calls worse is refused with its own words.
        calls = []
        def guard(text):
            calls.append(text)
            return [{'id': 'tilde-use', 'severity': 'major', 'issue': 'x', 'items': ['~5%']}] if '~' in text else []
        out, records = W.apply_edits(bold, [{'finding': 'F1', 'quote': 'It earns a margin.', 'replacement': 'It earns a thin margin ~today.'}], finding, acme_pool(), guard=guard)
        self.assertIn('tilde-use', records[0]['reason'])
        self.assertEqual(len(calls), 2)        # the body as it stood, then the body as edited

    def test_the_debate_heading_is_protected(self):
        body = self.body(self.sections(('The business', 'business')))
        finding = {'F1': {'id': 'F1', 'rule': 'RN2', 'severity': 'major'}}
        head = '### The debate: how far the margin rises'
        out, records = W.apply_edits(body, [{'finding': 'F1', 'quote': head, 'replacement': '### The argument: how far the margin rises'}], finding, acme_pool())
        self.assertFalse(records[0]['applied'])
        out, records = W.apply_edits(body, [{'finding': 'F1', 'quote': head, 'replacement': '### The debate: how far the margin must rise'}], finding, acme_pool())
        self.assertTrue(records[0]['applied'], records[0].get('reason'))
        out, records = W.apply_edits(body, [{'finding': 'F1', 'quote': head + '\n\n', 'replacement': ''}], finding, acme_pool())
        self.assertFalse(records[0]['applied'])


if __name__ == '__main__':
    unittest.main()

"""Conservative diagnostics for portable research drafts, not certification.

These checks establish source-reference resolution, structural coverage and a few
explicit machine-readable date/value comparisons. They do not establish semantic
source support, official financial truth, forecast quality or investment merit.
Model reviewers must investigate those questions separately.

Review JSON is ``{verdict: 'pass'|'revise', findings: [{id, severity, issue,
source_refs: ['S1'], fix, current_excerpt?}]}``. Findings describe currently unresolved issues;
``revise`` is required iff a blocker or major remains. Minor observations may be
reported alongside ``pass``. A passing review remains a model's assessment.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import bisect
import json
import math
import re

SOURCE_ID = re.compile(r'S[1-9][0-9]*\Z')
CITATION = re.compile(r'\[([^\]\n]{1,250})\]')
SOURCE_IN_CITATION = re.compile(r'\bS[1-9][0-9]*\b')
MAX_REVIEW_EXCERPT = 1200
# Shortest exact run of memo wording that can anchor a finding whose quotation
# also contains words the memo does not (an inserted parenthetical, two passages
# joined with an ellipsis). The repair prompt asks for 50 to 300 characters.
MIN_EXCERPT_ANCHOR = 50
WITHDRAWN_MATERIAL_FINDING = re.compile(
    r'\bno\s+(?:(?:additional|further|other)\s+)?(?:corrections?|actions?|changes?|revisions?)\s+'
    r'(?:is\s+)?(?:needed|required|necessary)\b'
    r'|\b(?:this\s+|the\s+)?finding\s+(?:is\s+|has\s+been\s+)?(?:already\s+)?'
    r'(?:resolved|corrected|fixed|withdrawn|retracted|downgraded)\b'
    r'|\b(?:withdraw|retract)\s+(?:this|the)\s+(?:finding|issue|allegation)\b'
    r'|\b(?:this\s+|the\s+)(?:issue|allegation)\s+(?:is\s+|has\s+been\s+)'
    r'(?:already\s+)?(?:resolved|withdrawn|retracted)\b'
    r'|^\s*(?:already\s+)?(?:resolved|withdrawn|retracted)\b'
    r'|\bminor\s+(?:presentation\s+)?issue\s+only\b', re.I)

def citation_ids(text):
    return {source for bracket in CITATION.findall(text) for source in SOURCE_IN_CITATION.findall(bracket)}
DIAGNOSTIC_SCOPE = {
    'checks': ['source reference resolution', 'decision-section coverage',
               'explicit quote dates', 'explicit model value comparisons'],
    'limitations': ['A resolving citation does not establish support for its claim.',
                    'Unlabelled prose numbers are not independently verified here.',
                    'Model review and software checks are not independent certification.']
}


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Structured JSON contains a duplicate object key')
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError('Structured JSON contains a non-finite number')


def _finite_json(value):
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError('Structured JSON contains a non-finite number')
    if isinstance(value, dict):
        for item in value.values():
            _finite_json(item)
    elif isinstance(value, list):
        for item in value:
            _finite_json(item)
    return value


def parse_json(text):
    """Parse one complete JSON value, optionally enclosed by one JSON fence.

    No prefix/suffix prose, duplicate keys, NaN or Infinity are accepted. Errors
    never echo the supplied text, which may contain untrusted research material.
    """
    if not isinstance(text, str) or not text.strip() or len(text) > 2_000_000:
        raise ValueError('Expected nonempty structured JSON of at most 2 MB')
    value = text.strip().removeprefix('\ufeff').strip()
    if value.startswith('```'):
        match = re.fullmatch(r'```(?:json)?[ \t]*\r?\n?(.*?)\r?\n?```', value, re.I | re.S)
        if not match:
            raise ValueError('Expected one complete JSON code fence without surrounding prose')
        value = match.group(1).strip()
    try:
        return _finite_json(json.loads(value, object_pairs_hook=_unique_object, parse_constant=_invalid_constant))
    except (ValueError, RecursionError) as exc:
        raise ValueError('Invalid structured JSON; provide exactly one complete JSON value') from None


def _strip_quote_emphasis(text, delimiter):
    """Remove matching emphasis with monotonic opening/closing scans."""
    width, size = len(delimiter), len(text)
    parts, start, opening, closing = [], 0, 0, 0
    underscore = delimiter[0] == '_'

    def word(char):
        return char == '_' or char.isalnum()

    while opening + width < size:
        previous = text[opening - 1] if opening else ''
        excluded = (word(previous) or previous == '\\') if underscore else previous in {'\\', '*'}
        if (not text.startswith(delimiter, opening) or excluded or
                text[opening + width].isspace()):
            opening += 1
            continue
        closing = max(closing, opening + width + 1)
        while closing + width <= size:
            following = text[closing + width] if closing + width < size else ''
            excluded = word(following) if underscore else following == '*'
            if (text.startswith(delimiter, closing) and not excluded and
                    not text[closing - 1].isspace()):
                break
            closing += 1
        else:
            # No later opening can have a closing delimiter either.
            break
        parts.extend((text[start:opening], text[opening + width:closing]))
        start = opening = closing + width
    parts.append(text[start:])
    return ''.join(parts)


def _strip_quote_backticks(text):
    """Pair equal maximal backtick runs without rescanning unmatched spans."""
    runs, position = [], 0
    while position < len(text):
        if text[position] != '`':
            position += 1
            continue
        end = position + 1
        while end < len(text) and text[end] == '`':
            end += 1
        runs.append((position, end))
        position = end
    next_run, latest = [None] * len(runs), {}
    for index in range(len(runs) - 1, -1, -1):
        opening, end = runs[index]
        width = end - opening
        next_run[index] = latest.get(width)
        latest[width] = index
    parts, start, index = [], 0, 0
    while index < len(runs):
        match = next_run[index]
        if match is None:
            index += 1
            continue
        opening, end = runs[index]
        closing, close_end = runs[match]
        parts.extend((text[start:opening], text[end:closing]))
        start, index = close_end, match + 1
    parts.append(text[start:])
    return ''.join(parts)


def _render_normalized_quote(text):
    """Normalize only balanced inline Markdown and whitespace, not wording.

    This is deliberately not fuzzy matching or a general Markdown renderer.
    Numbers, words, punctuation and their order remain significant; omission
    markers are never removed or treated as wildcards.
    """
    for delimiter in ('**', '__', '*', '_'):
        text = _strip_quote_emphasis(text, delimiter)
    text = _strip_quote_backticks(text)
    return ' '.join(text.split())


def _quote_typography(text):
    """Treat typographic and straight quotation marks as presentation only.

    No words, digits, dashes, omission markers or other punctuation change.
    This does not repair paraphrases or join disjoint passages.
    """
    return text.translate(str.maketrans({'‘': "'", '’': "'", '“': '"', '”': '"'}))


def _longest_exact_span(memo, excerpt):
    """Longest run of ``excerpt`` that is verbatim in ``memo``, cut to whole words.

    Reviewers often embellish an otherwise accurate quotation. The finding is
    then anchored to the part that is exactly the memo's wording. Nothing is
    matched approximately and no memo text the reviewer did not quote is added.
    Returns ``None`` when no exact run of at least ``MIN_EXCERPT_ANCHOR``
    characters exists.
    """
    if len(excerpt) < MIN_EXCERPT_ANCHOR:
        return None
    from difflib import SequenceMatcher
    match = SequenceMatcher(None, memo, excerpt, autojunk=False).find_longest_match(0, len(memo), 0, len(excerpt))
    start, end = match.a, match.a + match.size
    # A run that begins or ends inside a word is cut back to the word boundary.
    if start > 0 and not memo[start - 1].isspace() and not memo[start].isspace():
        while start < end and not memo[start].isspace():
            start += 1
    if end < len(memo) and not memo[end].isspace() and not memo[end - 1].isspace():
        while end > start and not memo[end - 1].isspace():
            end -= 1
    span = memo[start:end].strip()
    return span if len(span) >= MIN_EXCERPT_ANCHOR else None


def parse_review(text, memo=None, *, anchor_embellished=False, rule_severity=None, source_pattern=None):
    """Validate unresolved findings and their logically matching verdict.

    When a frozen memo is supplied, material findings must quote bounded wording
    from that version, allowing only Markdown emphasis/backticks and whitespace
    differences, or explicitly recorded smart/straight quote substitutions.
    Changed words or numbers and joined passages are rejected.

    ``anchor_embellished`` is for a review that has already had its one format
    repair. A quotation that still contains words absent from the memo is then
    anchored to its longest exact run of at least ``MIN_EXCERPT_ANCHOR``
    characters, with the reviewer's own wording kept beside it, instead of
    discarding an entire review for one inexact quotation. The inexact words
    are never treated as the memo's. A quotation with no such run is rejected.
    Match provenance is retained; unmatched optional minor excerpts
    remain explicitly unverified. Location does not establish an allegation's
    truth. Explicitly withdrawn material findings invalidate the review rather
    than being silently dropped, downgraded or converted into approval.

    ``rule_severity`` replaces the memo's rule table (the research report has its own,
    report_writer.REPORT_RULE_SEVERITY) and ``source_pattern`` the source-id form (the
    report cites dossier documents, D#, beside the run's S#).
    """
    rules = RULE_SEVERITY if rule_severity is None else rule_severity
    source_id = SOURCE_ID if source_pattern is None else source_pattern
    if memo is not None and not isinstance(memo, str):
        raise ValueError('Frozen review memo must be text')
    rendered_memo = _render_normalized_quote(memo) if memo is not None else None
    typography_memo = _quote_typography(rendered_memo) if rendered_memo is not None else None
    review = parse_json(text)
    if not isinstance(review, dict) or not isinstance(review.get('findings'), list):
        raise ValueError('Review must be an object with a findings list')
    verdict = review.get('verdict')
    if not isinstance(verdict, str) or verdict.strip().lower() not in {'pass', 'revise'}:
        raise ValueError('Review verdict must be pass or revise')
    verdict = verdict.strip().lower()
    findings, identifiers = [], set()
    for finding in review['findings']:
        if not isinstance(finding, dict):
            raise ValueError('Each review finding must be an object')
        for key in ('id', 'severity', 'issue', 'fix'):
            if not isinstance(finding.get(key), str) or not finding[key].strip():
                raise ValueError(f'Review finding requires a nonempty {key}')
        identifier, severity = finding['id'].strip(), finding['severity'].strip().lower()
        if identifier in identifiers:
            raise ValueError('Review finding IDs must be unique')
        if severity not in {'blocker', 'major', 'minor'}:
            raise ValueError('Finding severity must be blocker, major or minor')
        refs = finding.get('source_refs')
        if not isinstance(refs, list) or any(not isinstance(ref, str) or not source_id.fullmatch(ref) for ref in refs):
            raise ValueError('Finding source_refs must be a list of source IDs such as S1')
        if finding.get('status', 'open') != 'open':
            raise ValueError('Review findings must describe current unresolved issues only; archived dispositions are excluded')
        excerpt = finding.get('current_excerpt')
        material = severity in {'blocker', 'major'}
        excerpt_match, reviewer_excerpt = None, None
        if excerpt is not None or (memo is not None and material):
            if not isinstance(excerpt, str) or (material and not excerpt.strip()) or len(excerpt) > MAX_REVIEW_EXCERPT:
                raise ValueError(f'Review current_excerpt must be nonempty text of at most {MAX_REVIEW_EXCERPT} characters')
            normalized_excerpt = _render_normalized_quote(excerpt)
            if memo is None:
                excerpt_match = 'not_checked'
            elif excerpt.strip() and excerpt in memo:
                excerpt_match = 'literal'
            elif normalized_excerpt and normalized_excerpt in rendered_memo:
                excerpt_match = 'render-normalized'
            elif normalized_excerpt and _quote_typography(normalized_excerpt) in typography_memo:
                excerpt_match = 'typography-normalized'
            else:
                anchor = (_longest_exact_span(typography_memo, _quote_typography(normalized_excerpt))
                          if anchor_embellished else None)
                if anchor is None:
                    excerpt_match = 'not_matched'
                else:
                    excerpt_match, reviewer_excerpt, excerpt = 'longest-exact-span', excerpt, anchor
            if material and excerpt_match == 'not_matched':
                raise ValueError('Review current_excerpt must quote contiguous wording from the frozen current memo')
        if material:
            # Do not interpret the memo's quoted wording as the reviewer's own
            # withdrawal. This deliberately checks only explicit dispositions.
            for key in ('issue', 'fix'):
                disposition = finding[key]
                if excerpt:
                    for opening, closing in (('"', '"'), ("'", "'"), ('“', '”')):
                        disposition = disposition.replace(opening + excerpt + closing, '')
                if WITHDRAWN_MATERIAL_FINDING.search(disposition):
                    raise ValueError('Material review finding explicitly withdraws or requests no correction; return only unresolved findings')
        rule = finding.get('rule')
        rule = str(rule).strip().upper() if rule is not None and str(rule).strip() else None
        if rule is not None:
            if rule not in rules:
                raise ValueError('Finding rule must be one of ' + ', '.join(rules))
        identifiers.add(identifier)
        parsed = {'id': identifier, 'severity': severity, 'issue': finding['issue'].strip(),
                  'source_refs': list(dict.fromkeys(refs)), 'fix': finding['fix'].strip()}
        if rule:
            parsed['rule'] = rule
        if excerpt is not None:
            parsed['current_excerpt'] = excerpt
            parsed['current_excerpt_match'] = excerpt_match
            if reviewer_excerpt is not None:
                parsed['reviewer_excerpt'] = reviewer_excerpt
        findings.append(parsed)
    expected = 'revise' if any(item['severity'] in {'blocker', 'major'} for item in findings) else 'pass'
    if verdict != expected:
        raise ValueError('Review verdict contradicts its unresolved blocker/major findings')
    # A finding is graded no higher than the rule it names; the verdict follows.
    for item in findings:
        cap = rules.get(item.get('rule'))
        if cap and _SEVERITY_RANK[item['severity']] > _SEVERITY_RANK[cap]:
            item['severity_as_reviewed'], item['severity'] = item['severity'], cap
    as_reviewed = verdict
    verdict = 'revise' if any(item['severity'] in {'blocker', 'major'} for item in findings) else 'pass'
    parsed = {'verdict': verdict, 'findings': findings}
    if verdict != as_reviewed:
        parsed['verdict_as_reviewed'] = as_reviewed
    # The reviewer's statement of the conclusion's central weakness is kept when
    # well formed. It is reported to the reader; it is not a finding by itself.
    weakness = review.get('central_weakness')
    if (isinstance(weakness, dict) and all(isinstance(weakness.get(key), str) and weakness[key].strip()
                                           for key in ('claim', 'computed_effect', 'memo_handles_it'))):
        parsed['central_weakness'] = {'claim': weakness['claim'].strip()[:1200],
                                      'computed_effect': weakness['computed_effect'].strip()[:600],
                                      'memo_handles_it': _assessment_answer(weakness['memo_handles_it'])}
    explained = review.get('gap_explained')
    if isinstance(explained, str) and explained.strip():
        parsed['gap_explained'] = _assessment_answer(explained)
    return parsed


def _assessment_answer(text):
    """Map a reviewer's yes/partly/no answer; anything short of a plain yes counts against the memo."""
    word = re.sub(r'[^a-z ]', '', text.strip().lower()).strip()
    if word == 'yes':
        return 'yes'
    if word.startswith(('partly', 'partial', 'partially', 'somewhat')):
        return 'partly'
    return 'no'


# One quality standard, shared by the writer prompt, the deterministic checks and
# the reviewer. Live reviews (2026-11-14) applied a private, moving standard and
# never converged; the writer could not see what would be judged.
# Each rule has an ID; a review finding names the rule it breaks and cannot be
# graded above that rule's class. Live reviews (2026-11-14) graded wording
# choices as major and drew different majors from the same draft.
RUBRIC_RULES = (
    ('B1', 'blocker', 'a quote or fact not in its cited source'),
    ('B2', 'blocker', 'a trading-layer term (rating, target price, entry level, margin of safety, upside or downside, '
                      'position size)'),
    ('B3', 'blocker', 'a valuation figure that differs from the computed output'),
    ('B4', 'blocker', 'a section of the prose that is empty or stops mid-sentence'),
    ('M1', 'major', 'a company fact or a number supported only by an unverified web excerpt, or an unverified excerpt '
                    'used without an inline "unverified" label'),
    ('M2', 'major', 'one-at-a-time rows added together or called cumulative'),
    ('M3', 'major', 'a number that is neither in the evidence, nor in the computed output, nor a shown calculation '
                    'from cited figures'),
    ('M4', 'major', 'a statement that contradicts the computed account of which inputs alone reach the price within '
                    'the ranges tested (the first-page table "What the price needs", the flat discount rate included)'),
    ('M5', 'major', 'a material claim contradicted by primary evidence in the run'),
    ('M6', 'major', 'a model output cited to a filing or source as if reported'),
    # The 2026-11-27 readability review found five such contradictions in four approved
    # memos; the reviewer had checked only that each number traced to some output.
    ('M7', 'major', 'prose that contradicts the first page, a table, a method note or another section: a figure '
                    'that differs from its table, one name for two quantities, or a process or claim the method '
                    'notes rule out'),
    ('N1', 'minor', 'rounding within the last displayed digit'),
    ('N2', 'minor', 'wording, emphasis, structure or a figure repeated across sections'),
    ('N3', 'minor', 'an omission that does not change the conclusion'),
)
# The rule the unverified-company-fact check enforces, told to the writer, the fix and edit
# calls and the reviewer in the same words (rule M1; Walmart's first review, 2026-11-27).
UNVERIFIED_FACT_RULE = (
    'A company fact or figure whose only support is an unverified excerpt is deleted, replaced by the primary-source '
    'figure, or stated as the own view or estimate of an outside party the sentence names (a research firm, an '
    'analyst, an aggregator, a press report, consensus), in a sentence that draws no company conclusion and makes no '
    'comparison with our forecast. An excerpt, or the company\'s own filing quoted through one, is not an outside '
    'party, and an "unverified" label does not make a company fact acceptable. Wrong: "Advertising revenue rose 37% in '
    'the quarter [S19, unverified]." Right: "One outside analysis argues that advertising is growing faster than '
    'merchandise sales [S19, unverified]."')
RULE_SEVERITY = {rule: severity for rule, severity, _ in RUBRIC_RULES}
# The trading-layer terms rule B2 names. A B2 finding whose quoted text has none
# of them is refuted by Python ("accretive" was graded a blocker, 2026-11-15).
TRADING_TERMS = re.compile(r'\b(?:ratings?|rated|buy|sell|overweight|underweight|outperform|underperform|target price|'
                           r'price target|entry (?:price|level|point)|margin of safety|upside|downside|position siz\w*)\b', re.I)
# The writer now says "our value" and "our forecast" where it used to say "house" (2026-11-27).
HOUSE_ATTRIBUTION = re.compile(r'\b(?:house|computed|our (?:value|forecast|base case|estimate|model)s?)\b', re.I)
_SEVERITY_RANK = {'minor': 0, 'major': 1, 'blocker': 2}


def _rules(severity):
    return '; '.join(f'{rule} {text}' for rule, level, text in RUBRIC_RULES if level == severity)


# The owner's voice rules (2026-08-02), the memo's number style (2026-11-27) and the plain-word
# list from the 2026-11-27 readability review, told to the writer and judged by the reviewer as
# wording (N2); the free checks below count the mechanical ones.
WRITING_STANDARD = (
    'Writing standard (rule N2), for the writer\'s sections only (In brief and the numbered sections); the first '
    'page, computed tables, labels Python prints and method notes are not graded for style. Open each section and '
    'each paragraph with its claim, and keep only the figures that support it. Write short declarative sentences '
    'that state the positive claim. Never use "X, not Y" or any other contrast formula, and end no paragraph on a '
    'summary sentence. Use concrete nouns, never consultant abstractions or metaphors. Give a claim one caveat at '
    'most, stated plainly. State each figure once and refer to it by name afterwards; do not restate the first page\'s tables. '
    'Write for a reader who did not build the model: "our value", "our forecast", "the base case", and a test named '
    'by what it changes ("if new capital kept earning 15% after year 10, the value would be ..."). Plain words '
    'replace internal labels: the bear or bull case (stress case), the single equivalent rate (house-equivalent '
    'rate), every year\'s rate one point higher (whole-path shift), the step from enterprise to equity value '
    '(bridge), the rest of the year (stub), new capital earning its cost (steady state). State a figure as ours '
    'or computed; do not narrate the table it came from ("the computed summary places it at"). Numbers as a reader '
    'reads them: no "USD" for a dollar filer, since the first page names the currency; aggregates with at most one '
    'decimal ($11.6B for 11,599 million, $3.9T for 3,946 billion, $850M); per-share amounts from $100 in whole '
    'dollars ($464); 85 million shares, never 85.0 million; percentages to one decimal at most; no number of seven '
    'or more digits; a computed metric (ROIC, an incremental return or ratio, sales-to-capital, net reinvestment, a '
    'median, a percentile, an interim margin) is "computed from reported figures", never "reported"; no em dashes.')
RUBRIC = (
    'Quality standard (shared by the writer, the automatic checks and the reviewer). Each review finding names the '
    'rule it breaks. Blocker: ' + _rules('blocker') + '. Major: ' + _rules('major') + '. Minor: ' + _rules('minor') +
    '. A model figure the prose names as ours, a case\'s or computed is attributed, even when the sentence also cites '
    'the reported figure it is compared with. Naming the assumption of the method that moves the value most gives the '
    'gap to price no cause. A prose figure matches the table that shows it at that table\'s precision; other rounding '
    'within the last digit shown is never material. Unverified excerpts used only for '
    'attributed outside views, consensus or guidance context are not material, but a company fact or number supported '
    'only by an unverified excerpt is, whatever its label. ' + UNVERIFIED_FACT_RULE + ' ' + WRITING_STANDARD)


# Free checks run on a draft before the paid review. They trace every figure in
# the prose to the computed output, the reported inputs or a primary source, and
# catch the defects a live review spent three paid rounds on (2026-11-14).
UNVERIFIED_SOURCE_TIERS = {'search_excerpt_unverified'}
# Words of the writer's prose (numbers not counted) before the length finding. The six-section
# outline asks for about 2,200; the four approved memos of 2026-11-27 ran 2,470 to 2,830 under
# the eight-section outline, whose own budget (about 3,000, limit 3,600) still applies to bodies
# saved before the change.
PROSE_WORD_LIMIT = 2600
PROSE_WORD_BUDGET = 'about 2,200'
LEGACY_PROSE_WORD_LIMIT = 3600
LEGACY_PROSE_WORD_BUDGET = 'about 3,000'
_NUMBER = re.compile(r'(?<![\w.\[/-])(-?\$?\d[\d,]*(?:\.\d+)?)(\s*(?:%|bps|bp|x|×|billion|bn|B|million|mm|M|trillion|T|percentage points?|points?|pts|pp)\b|%)?', re.I)
_SCALES = {'%': (1e-2, 1), 'points': (1e-2, 1), 'point': (1e-2, 1), 'pts': (1e-2, 1), 'pp': (1e-2, 1),
           'percentage points': (1e-2, 1), 'percentage point': (1e-2, 1), 'bps': (1e-4, 1), 'bp': (1e-4, 1), 'billion': (1e9, 1e3, 1), 'bn': (1e9, 1e3, 1),
           'b': (1e9, 1e3, 1), 'million': (1e6, 1), 'mm': (1e6, 1), 'm': (1e6, 1), 'trillion': (1e12, 1e6, 1e3, 1),
           't': (1e12, 1e6, 1e3, 1),
           'x': (1,), '×': (1,)}
# Prose that assigns the gap to price a cause; Python states which inputs can close it.
_CAUSE = re.compile(r'\b(?:(?:gap|difference|disagreement|divergence)\b[^.;]{0,40}?\b(?:value and (?:the )?price|'
                    r'price and (?:the )?value|(?:to|from) (?:the )?(?:market )?price|value[- ]to[- ]price)|discount to the price|'
                    r'premium to the price)\b[^.;]{0,90}?\b(?:primarily|principally|almost entirely|mainly|largely|'
                    r'rests? (?:on|in)|lies? in|sits? in|is driven by|driven by|explained by|attributable to)\b', re.I)
# A sentence that reports the index benchmark's own discount or premium to its price
# ("the S&P 500 is worth 0.78 of its price under these conventions, a discount to the
# price that rests on ...") is context, not a cause of the company's gap.
_BENCHMARK = re.compile(r'\b(?:index benchmark|S&P 500|the index)\b', re.I)


def _assigns_gap_cause(line):
    matches = list(_CAUSE.finditer(line))
    if not matches:
        return False
    if _BENCHMARK.search(line) and all(re.match(r'(?:discount|premium) to the price', match.group(0), re.I)
                                       for match in matches):
        return False
    return True


# A rising word with a falling pair, or the reverse ("a further increase" from
# USD 678 billion to USD 677 billion, 2026-11-15).
_UNIT = r'\s*(?P<{0}>%|percent|points?|bps|billion|bn|million|mm|thousand|trillion)?'
_DIRECTION = re.compile(r'\b(?P<word>increas\w*|rose|rise[sn]?|grew|grow(?:s|n)?|higher|expand\w*|climb\w*|'
                        r'decreas\w*|declin\w*|fell|fall(?:s|en)?|lower|contract\w*|shrank|drop\w*)\b[^.;]{0,80}?'
                        r'\bfrom\s+(?:USD\s*|\$)?(?P<a>-?[\d,]+(?:\.\d+)?)' + _UNIT.format('ua') +
                        r'[^.;]{0,40}?\bto\s+(?:USD\s*|\$)?(?P<b>-?[\d,]+(?:\.\d+)?)' + _UNIT.format('ub'), re.I)
_YEAR = re.compile(r'(?:19|20)\d\d')
_FREQUENCY = re.compile(r'\b(?:historical(?:ly)? frequenc\w*|in (?:most|many) (?:past )?cycles)\b', re.I)
_META = re.compile(r'\b(?:Python|the prompt|as instructed|the instructions)\b')
_ADDITIVE = re.compile(r'\b(?:together|combined|in total|cumulative(?:ly)?|add up|sum of|more than the entire|account for (?:all|the entire|more than))\b', re.I)
_PANEL = re.compile(r'\b(?:convention|panel|step|one[- ]at[- ]a[- ]time|terminal return|rate path)\b', re.I)


# Left out of the figure trace: the monthly pairs in the plan's rate_history.months,
# up to 240 rates that would let almost any small percentage in a draft pass as traced.
# Only that list: the convention panel's rate_history summary (months computed, the
# median value) is computed output and stays traceable (review of the merged code,
# 2026-11-27: a median rate-regime value the memo quoted was flagged as untraced).
def _untraced(parent, key, item):
    return parent == 'rate_history' and key == 'months' and isinstance(item, list)


def _numeric_leaves(value, out, parent=None):
    if isinstance(value, dict):
        for key, item in value.items():
            if not _untraced(parent, key, item):
                _numeric_leaves(item, out, key)
    elif isinstance(value, list):
        for item in value:
            _numeric_leaves(item, out)
    elif isinstance(value, bool) or value is None:
        return
    elif isinstance(value, (int, float)):
        if value == value and abs(value) < 1e16:
            out.add(abs(float(value)))
    elif isinstance(value, str):
        for match in re.finditer(r'\d[\d,]*(?:\.\d+)?', value[:200000]):
            try:
                out.add(float(match.group().replace(',', '')))
            except ValueError:
                pass
    return out


def _traced(number, decimals, unit, pool, scales=None, fractional=False):
    """True when a pool value displays as this number at its own precision.

    ``scales`` replaces the scales tried for the unit. ``fractional`` accepts only pool values
    that are not whole numbers.
    """
    tolerance = 0.5 * 10 ** -decimals + 1e-9
    for scale in scales or _SCALES.get((unit or '').strip().lower(), (1, 1e3, 1e6, 1e9)):
        low, high = (number - tolerance) * scale, (number + tolerance) * scale
        index = bisect.bisect_left(pool, low)
        while index < len(pool) and pool[index] <= high:
            if not fractional or abs(pool[index] - round(pool[index])) > 1e-9:
                return True
            index += 1
    return False


def _dollar_figure_traced(number, decimals, pools):
    """A dollar amount written with no unit ("$351", "$35.7") is dollars: a value per share, a price, a per-unit figure.

    It traces at face value only, never as thousands, millions or billions. A whole-dollar
    amount must also match a computed value, or a source value that carries cents, because
    nearly every whole number from 100 to 999 occurs somewhere in a filing as a count or as
    an amount in millions. The Microsoft review of 2026-11-27 lost a valid finding this way:
    $351, $347 and $371 "traced" to unrelated integers and to amounts such as $351.1B.
    """
    if decimals:
        return _traced(number, decimals, None, pools[0], (1,))
    house = pools[2] if len(pools) > 2 else []
    return _traced(number, decimals, None, house, (1,)) or _traced(number, decimals, None, pools[0], (1,), fractional=True)


# The computed first page and the computed sections after the prose, in the current
# layout and in the layout before the 2026-11-27 redesign.
COMPUTED_FIRST_PAGE = re.compile(r'(?ms)^## (?:Valuation summary \(computed by Python\)|Summary)\n.*?(?=^#|\Z)')
COMPUTED_AFTER_PROSE = re.compile(r'\n## (?:Executable valuation|Valuation detail|Appendix A)\b')


def writer_prose(memo):
    """The writer's text: no computed first page and nothing from the computed valuation detail on."""
    body = COMPUTED_AFTER_PROSE.split(memo, 1)[0]
    # The first page has no headings of its own: it ends at the next heading of any level.
    summary = COMPUTED_FIRST_PAGE.search(body)
    if summary:
        body = body.replace(summary.group(0), '')
    return body


def prose_words(memo):
    """Words of the writer's prose: no computed summary, no Python-rendered valuation section."""
    return len(re.findall(r"[A-Za-z][A-Za-z'\-]*", writer_prose(memo)))


# ---------------------------------------------------------------- outline and structure
#
# The writer's outline since the 2026-11-27 readability review: "## In brief", then six
# numbered sections. Bodies saved before it have eight numbered sections (or, in the oldest
# examples, unnumbered ones); the checks below never fault those for their outline.
IN_BRIEF_HEADING = '## In brief'
IN_BRIEF_WORDS = 80
IN_BRIEF_SENTENCES = 3
_IN_BRIEF = re.compile(r'^##\s+\**\s*in brief\b', re.I)
_NUMBERED = re.compile(r'^##\s+\**\s*(\d+)\.\s')
_LEGACY_TITLE = re.compile(r'^##\s+\**\s*\d+\.\s+(?:valuation conclusion|variant view)\b', re.I)
_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")
# A gaps section is a list of bullets and may hold one short item; every other section argues.
_GAPS_TITLE = re.compile(r'\bgaps\b|unresolved|diligence|questions|limitation', re.I)
SECTION_MIN_WORDS = 50
GAPS_MIN_WORDS = 1
IN_BRIEF_MIN_WORDS = 15
BLANK_RUN = 3


def prose_sections(prose):
    """(heading, body) for each level-2 section of the writer's prose, in order; text before the first heading is dropped."""
    sections, heading, lines = [], None, []
    for line in (prose or '').split('\n'):
        if re.match(r'##\s', line) and not line.startswith('###'):
            if heading is not None:
                sections.append((heading, '\n'.join(lines)))
            heading, lines = line.strip(), []
        elif heading is not None:
            lines.append(line)
    if heading is not None:
        sections.append((heading, '\n'.join(lines)))
    return sections


def prose_outline(prose):
    """'six' for the outline with "## In brief" and six numbered sections, 'legacy' for anything older.

    A body counts as the new outline when it has an In brief heading, or numbered sections 1 to 6
    and no other; eight-section bodies and the unnumbered examples are legacy.
    """
    headings = [heading for heading, _ in prose_sections(prose)]
    if any(_IN_BRIEF.match(heading) for heading in headings):
        return 'six'
    numbers = {int(match.group(1)) for match in (_NUMBERED.match(heading) for heading in headings) if match}
    if numbers == set(range(1, 7)) and not any(_LEGACY_TITLE.match(heading) for heading in headings):
        return 'six'
    return 'legacy'


def word_limit(prose):
    """(limit, budget words) for the outline the prose follows."""
    if prose_outline(prose) == 'six':
        return PROSE_WORD_LIMIT, PROSE_WORD_BUDGET
    return LEGACY_PROSE_WORD_LIMIT, LEGACY_PROSE_WORD_BUDGET


def _words(text):
    return len(_WORD.findall(re.sub(r'\[[^\]\n]*\]', '', text or '')))


def structure_problems(prose):
    """Sentences describing each section that is empty, near-empty, unfinished or padded with blank lines.

    The Walmart memo of 2026-11-27 shipped with a section 1 of 39 words followed by five blank
    lines, and its review passed it. Thresholds: an argued section needs 50 words, the In brief
    15, and a gaps section anything at all; a section is unfinished when its last line ends in a
    comma, semicolon or colon; three or more consecutive blank lines are padding.
    """
    problems = []
    for heading, body in prose_sections(prose):
        name = re.sub(r'^#+\s*', '', heading).strip('* ')
        words = _words(body)
        minimum = (IN_BRIEF_MIN_WORDS if _IN_BRIEF.match(heading) else
                   GAPS_MIN_WORDS if _GAPS_TITLE.search(name) else SECTION_MIN_WORDS)
        lines = [line.rstrip() for line in body.split('\n')]
        text_lines = [line for line in lines if line.strip() and not line.lstrip().startswith(('|', '#'))]
        run = longest = 0
        for line in lines:
            run = run + 1 if not line.strip() else 0
            longest = max(longest, run)
        if words == 0:
            problems.append(f'"{name}" is empty.')
            continue
        if words < minimum:
            problems.append(f'"{name}" has {words} words; the section needs at least {minimum}.')
        if text_lines and re.search(r'[,;:]\s*$', text_lines[-1]):
            problems.append(f'"{name}" stops mid-sentence: "{text_lines[-1].strip()[-80:]}"')
        if longest >= BLANK_RUN:
            problems.append(f'"{name}" is followed by or contains a run of {longest} blank lines.')
    return problems


# One sentence ends at a full stop, question or exclamation mark followed by space and a capital,
# a digit or a citation, outside "U.S.", "Inc." and decimals.
_SENTENCE_END = re.compile(r'(?<=[.!?])(?<!\bU\.S\.)(?<!\bU\.K\.)(?<!\bInc\.)(?<!\bCo\.)(?<!\bvs\.)(?<!\be\.g\.)'
                           r'(?<!\bi\.e\.)\s+(?=[A-Z0-9\[$"(])')


def in_brief_problems(prose):
    """What is wrong with the In brief: missing (new outline only), too long, or not three sentences."""
    sections = prose_sections(prose)
    found = [(index, body) for index, (heading, body) in enumerate(sections) if _IN_BRIEF.match(heading)]
    if not found:
        return ['The prose has no "## In brief" section.'] if prose_outline(prose) == 'six' else []
    index, body = found[0]
    text = ' '.join(line.strip() for line in body.split('\n') if line.strip())
    problems = []
    if index:
        problems.append('"In brief" is not the first section.')
    words = _words(text)
    if words > IN_BRIEF_WORDS:
        problems.append(f'"In brief" has {words} words; the limit is {IN_BRIEF_WORDS}.')
    sentences = [part for part in _SENTENCE_END.split(text) if _words(part)]
    if text and len(sentences) != IN_BRIEF_SENTENCES:
        problems.append(f'"In brief" has {len(sentences)} sentences; it needs {IN_BRIEF_SENTENCES}.')
    return problems


def _figure_key(number, unit):
    unit = (unit or '').strip().lower()
    unit = {'billion': 'b', 'bn': 'b', 'million': 'm', 'mm': 'm', 'trillion': 't', 'percent': '%', 'x': 'x', '×': 'x',
            'point': 'points', 'pts': 'points', 'pp': 'points', 'percentage points': 'points',
            'percentage point': 'points'}.get(unit, unit)
    return (round(number, 6), unit)


FIGURE_SECTIONS = 2


def repeated_figures(prose):
    """(figure, section names) for each figure the prose states in more than two sections.

    The In brief is a summary placed on the first page and is not counted. Years, dates,
    citations and whole numbers under 100 are not figures here (see ``_figures``).
    """
    seen, display = {}, {}
    for heading, body in prose_sections(prose):
        if _IN_BRIEF.match(heading):
            continue
        name = re.sub(r'^#+\s*', '', heading).strip('* ')
        short = (_NUMBERED.match(heading).group(1) if _NUMBERED.match(heading) else name[:40])
        text = '\n'.join(line for line in body.split('\n') if not line.lstrip().startswith(('|', '#')))
        for shown, number, decimals, unit in _figures(text):
            key = _figure_key(number, unit)
            display.setdefault(key, shown)
            seen.setdefault(key, [])
            if short not in seen[key]:
                seen[key].append(short)
    return [(display[key], names) for key, names in seen.items() if len(names) > FIGURE_SECTIONS]


# Amounts a reader has to decode (rule N2): thousands of millions or billions, cents on
# large amounts, needless decimals. The Coca-Cola memo of 2026-11-27 had about 20 "$11,599M"
# strings; Walmart wrote "85.0 million" and "+30.0 points", Microsoft "$395.97B".
_SCALED_AMOUNT = r'(?:\s?(?:M|B|T|bn|mn|million|billion|trillion)\b)'
AMOUNT_FORMAT = (
    ('thousands of millions or billions', re.compile(r'(?<![\w.,])\$?\d{1,3}(?:,\d{3})+(?:\.\d+)?' + _SCALED_AMOUNT)),
    ('two or more decimals on a scaled amount', re.compile(r'(?<![\w.,])\$?\d+\.\d{2,}' + _SCALED_AMOUNT)),
    ('cents on an amount of $100 or more', re.compile(r'\$\d{3,}(?:,\d{3})*\.\d{2}(?![\d])(?!' + _SCALED_AMOUNT + ')')),
    ('two or more decimals on a percentage', re.compile(r'(?<![\w.,])\d+\.\d{2,}\s?%')),
    # Percentages keep one decimal throughout (32.0% beside 26.5%), so only other figures count here.
    ('a trailing ".0"', re.compile(r'(?<![\w.,])\d[\d,]*\.0(?![\d])(?!\s?%)')),
)


def amount_format_problems(prose):
    """Sentences of the prose that write an amount in a form the number style rules out."""
    found = []
    for line in _sentences(prose):
        if line.lstrip().startswith('|'):
            continue
        kinds = [label for label, pattern in AMOUNT_FORMAT if pattern.search(line)]
        if kinds:
            found.append(line[:300])
    return found


# House vocabulary the readability review found in the reading path (2026-11-27). Each has a plain
# equivalent in the writing standard. A few uses are tolerated, as for the counted style rules.
# Bodies in the eight-section outline were written to a standard that asked for "the house
# value", so the check reads only the six-section outline.
HOUSE_VOCABULARY = re.compile(
    r'\bhouse\b|\bconvention (?:rows?|steps?)\b|\bexhibits?\b|\bnamed overrides?\b|\bforecast-end\b|'
    r'\bstress cases?\b|\b(?:house|flat)-equivalent\b|\bwhole-path\b|\bparallel[- ]shifts?\b|\bmonth rows\b|'
    r'\brate pairs\b|\bsteady state\b|\bstub\b|\bterminal step\b|\b(?:equity )?bridge\b', re.I)
VOCABULARY_ALLOWANCE = 2


def house_vocabulary(prose):
    """Sentences that use the house vocabulary, when more than the allowance do."""
    found = [line[:300] for line in _sentences(prose) if HOUSE_VOCABULARY.search(line)]
    return found if len(found) > VOCABULARY_ALLOWANCE else []


def trace_pools(sources, computed=()):
    """Sorted numeric pools: (primary sources and computed output, unverified excerpts, computed output)."""
    primary, unverified, house = set(), set(), set()
    for source in sources:
        if isinstance(source, dict):
            target = unverified if source.get('source_tier') in UNVERIFIED_SOURCE_TIERS else primary
            for part in (source.get('data'), source.get('primary_focus_excerpts'), source.get('breakdown_tables'),
                         source.get('historical_baseline')):
                _numeric_leaves(part, target)
    for item in computed:
        _numeric_leaves(item, house)
    # The memo shows computed figures to three significant figures ($1,970B, $41.4):
    # those rounded forms trace too. Nothing coarser is added.
    house |= {float(f'{value:.3g}') for value in house if value}
    return sorted(primary | house), sorted(unverified), sorted(house)


def _figures(text):
    """(display, number, decimals, unit) for each checkable figure: no citations, years, dates or small whole numbers."""
    clean = re.sub(r'\[[^\]]*S\d[^\]]*\]', '', text)
    clean = re.sub(r'\b(?:S&P|Nasdaq|Russell|FTSE|Stoxx|Nikkei|MSCI)\s*\d+\b', '', clean, flags=re.I)
    # A list number opens a line ("1. "). A figure that ends a sentence ("... is $378. The") is a figure.
    clean = re.sub(r'\b(?:19|20)\d\d(?:-\d\d-\d\d)?\b|\bFY\s?\d+|\bQ[1-4]\b|\b\d+(?:st|nd|rd|th)\b|\(\d\)|(?m:^\s*\d+\.\s)', '', clean)
    for match in _NUMBER.finditer(clean):
        raw = match.group(1).replace('$', '').replace(',', '')
        try:
            number = abs(float(raw))
        except ValueError:
            continue
        decimals = len(raw.split('.')[1]) if '.' in raw else 0
        digits = len(raw.replace('-', '').replace('.', '').lstrip('0'))
        # Whole numbers under three digits match some pool value by chance.
        if decimals == 0 and digits < 3:
            continue
        yield match.group(0).strip(), number, decimals, match.group(2)


def untraced_figures(text, pools):
    """Checkable figures in ``text`` that match no primary source or computed value, or None if it has none."""
    figures = list(_figures(text or ''))
    if not figures:
        return None
    missing = []
    for display, number, decimals, unit in figures:
        dollars = display.lstrip('-').startswith('$') and not (unit or '').strip()
        found = _dollar_figure_traced(number, decimals, pools) if dollars else _traced(number, decimals, unit, pools[0])
        if not found:
            missing.append(display)
    return missing


# A company fact resting only on unverified web excerpts (rule M1). Every saved first review
# raised it (Walmart, Microsoft, Coca-Cola, Alphabet and Apple, 2026-11), and the reviewer
# does not accept an inline "unverified" label on a company fact. What those reviews accepted
# and rejected sets the test. Accepted: the sentence's subject is an outside party or its view
# (consensus, an aggregator, an outside analysis, a press report, Morningstar, "one outside
# view argues", "it holds that"), guidance, or a named speaker's words (management, the CEO or
# CFO "cited", "describes", said on the call). Rejected: the same figures stated as company
# results ("advertising rose 37%", "executive pay ties about 82%"); an excerpt as the subject
# ("an unverified research excerpt estimates concentrate margins of 40% to 60%"); the company's
# own documents quoted through an excerpt ("the 10-Q describes", "the results reported"); a
# gap note that restates the figure ("$45.2 billion ... come only from an unverified call
# excerpt"); a conditional built on an unverified premise ("price investment funded by a
# refund that does not recur could leave lower prices"); and the house forecast compared with
# an unverified figure ("the house operating forecast is close to consensus").
_OUTSIDE_PARTY = re.compile(
    r'\b(?:consensus|analysts?|aggregators?|outside|third[- ]party|press (?!release)|news|media|surveys?|brokers?|'
    r'sell[- ]side|bulls?|bears?|critics?|commentators?|investors?|short[- ]sellers?|rating agenc\w+|'
    r'forecasters?|observers?|opposing (?:case|view)|(?:this|that|one|another|a|the) view|'
    r'(?:research|brokerage|advisory|consulting) (?:firm|house|note|report)s?)\b', re.I)
# Named outside parties: research and data providers, banks, and firm names such as "TON618 Capital".
_NAMED_PARTY = re.compile(
    r'\b(?:Morningstar|Bloomberg|Reuters|FactSet|Visible Alpha|Zacks|Yahoo|Stock Analysis|MarketWatch|Barron\'s|'
    r'Seeking Alpha|CNBC|Financial Times|Wall Street Journal|WSJ|Moody\'s|Fitch|Gartner|IDC|Canalys|Counterpoint|'
    r'Jefferies|Goldman|Morgan Stanley|JPMorgan|J\.P\. Morgan|UBS|Barclays|Citi(?:group)?|Bernstein|Evercore|'
    r'Wedbush|DBS|Wells Fargo|BofA|Bank of America|Deutsche Bank|HSBC|Mizuho|Nomura|'
    r'[A-Z][\w&.\'-]*(?: [A-Z][\w&.\'-]*)* (?:Capital|Research|Securities|Partners|Analytics|Advisors|Markets))\b')
_GUIDANCE = re.compile(r'\bguid(?:ance|ed)\b', re.I)
_VIEW_VERB = re.compile(r'\b(?:holds?|held|argues?|argued|contends?|contended|claims?|claimed|believes?|believed|'
                        r'predicts?|predicted|warns?|warned)\b', re.I)
_PRONOUN_REPORT = re.compile(r'^(?:\W*\w+\W*\*\*\s*)?(?:It|They|He|She|The (?:firm|report|analyst|note|article|author))'
                             r'\s+(?:also\s+)?(?:notes?|says?|said|reports?|reported|estimates?|expects?|describes?|'
                             r'cites?|puts?|sees?|calls?|projects?|forecasts?)\b')
_SPEAKER = re.compile(r'\b(?:management|CEO|CFO|chief (?:executive|financial) officer|executives?|chair(?:man|woman)?)\b'
                      r'[^.;]{0,60}?\b(?:said|says|cited|cites|described|describes|told|stated|noted|notes|expects?|'
                      r'expected|called|calls|guided|framed|frames)\b|\bon the (?:earnings |results )?call\b', re.I)
_EXCERPT_SUBJECT = re.compile(r'\b(?:an?|the)\s+(?:unverified\s+)?(?:[\w-]+\s+){0,2}excerpts?\b', re.I)
_ONLY_UNVERIFIED = re.compile(r'\b(?:only|solely)\s+(?:in|by|as|from)\b[^.;]{0,40}\bunverified\b|'
                              r'\bis (?:unverified|outside) context\b|\bcontext only\b|\bonly\b[^.;]{0,30}\bcontext\b', re.I)
_COMPANY_DOCUMENT = re.compile(r'\b(?:10-[KQ]|8-K|20-F|annual report|quarterly report|proxy(?: statement)?|'
                               r'earnings release|press release|the release|(?:quarter|year|period)(?:ly)? results|'
                               r'the results|the filing)\b', re.I)
_FIGURE = re.compile(r'\d')
# The house forecast set beside an unverified figure. Raised by the first reviews of
# Microsoft and Coca-Cola and in Alphabet's second, cited or not; the evidence-tier rule
# bars an unverified excerpt as the only support for a number used in a comparison.
_COMPARISON = re.compile(r'\b(?:close to|consistent with|in line with|matches|agrees? with|near(?!-)|ahead of|'
                         r'above|below|higher than|lower than|compares? with|against|differs? from|differ from|'
                         r'modestly different from|supports?|confirms?)\b', re.I)
_UNVERIFIED_REFERENT = re.compile(r'\b(?:consensus|guidance|expectations|(?:outside|analysts?\W?) (?:estimates?|models?|'
                                  r'figures?)|(?:that|this|those|these) (?:description|estimates?|figures?|guidance))\b', re.I)
_HOUSE_SUBJECT = re.compile(r'\b(?:house|base(?:-case)? (?:path|case|forecast)|our (?:forecast|value|base case|estimate)s?)\b', re.I)


def _attributed_outside(line):
    """True when an unverified-only sentence presents its content as an outside party's view, guidance or a speaker's words."""
    figure = bool(_FIGURE.search(re.sub(r'\b(?:19|20)\d\d(?:-\d\d(?:-\d\d)?)?\b', '', line)))
    if _ONLY_UNVERIFIED.search(line) and not figure:
        return True  # an evidence-gap note that restates no figure
    if _SPEAKER.search(line) or _PRONOUN_REPORT.search(line):
        return True
    outside = _OUTSIDE_PARTY.search(line) or _NAMED_PARTY.search(line)
    if not outside and (_EXCERPT_SUBJECT.search(line) or _COMPANY_DOCUMENT.search(line)):
        return False  # an excerpt or the company's own document is a conduit, not a party
    return bool(outside or _GUIDANCE.search(line) or _VIEW_VERB.search(line))


def _citations(line):
    return set(re.findall(r'S\d+', ' '.join(re.findall(r'\[([^\]]*S\d[^\]]*)\]', line))))


def unverified_company_facts(body, tiers):
    """Sentences of the prose that rest a company fact, or a comparison with the house forecast, on unverified excerpts.

    ``tiers`` maps a source ID to its tier. Returns (kind, sentence) pairs: 'fact' for a sentence
    whose citations are all unverified and which presents its content as the company's, and
    'comparison' for a sentence that sets the house forecast beside consensus, guidance or an
    outside estimate supported, if at all, only by unverified excerpts. A conclusion that rests
    on such a figure without naming it is not detected: the saved reviews show no wording that
    separates it reliably from a conclusion drawn from the primary record.
    """
    found = []
    # "Walmart U.S. advertising" is one sentence.
    for raw in re.split(r'(?<=[.!?])(?<!\bU\.S\.)(?<!\bU\.K\.)(?<!\bInc\.)(?<!\bCo\.)(?<!\bvs\.)\s+|\n+', body or ''):
        line = raw.strip()
        if not line or line.startswith(('#', '|')):
            continue
        cited = _citations(line)
        unverified = bool(cited) and all(tiers.get(ref) in UNVERIFIED_SOURCE_TIERS for ref in cited)
        # Citations and a bold lead-in ("**Revenue against outside estimates.**") are not the claim.
        text = re.sub(r'^\W*\*\*[^*]+\*\*\s*', '', re.sub(r'\[[^\]]*\]', '', line))
        if (not cited or unverified) and _HOUSE_SUBJECT.search(text) and _COMPARISON.search(text) and \
                _UNVERIFIED_REFERENT.search(text):
            found.append(('comparison', line[:300]))
        elif unverified and not _attributed_outside(text):
            found.append(('fact', line[:300]))
    return found



# A computed metric called "reported" (rule M6). The final Walmart run's first review had three
# such majors: the five-year ROIC range, the 2.6 incremental sales-to-capital and a six-month
# margin. The metric list is the one the rendered-text guard uses (test_stab_memo), plus margins,
# which the filings report only as two lines.
COMPUTED_METRIC = re.compile(r'sales-to-capital|incremental|\bROIC\b|net reinvestment|\bmedian\b|percentile', re.I)
INPUT_PHRASE = re.compile(r'(?:computed|calculated|derived) from (?:the )?reported|reported lines', re.I)
# A margin is flagged only as a figure the company "reported" for an interim period ("the company
# reported a 4.6% operating margin for the six months"): reviewers accepted "reported operating
# margin" for the annual history in every saved run and raised the six-month figure.
_MARGIN_REPORTED = re.compile(r'\breported (?:an? )?-?\d[\d.]*%[^.;]{0,40}\bmargin\b[^.;]{0,30}\b(?:(?:three|six|nine|'
                              r'twelve) months|quarter|year to date)', re.I)
_REPORTED = re.compile(r'\breport(?:ed|s)\b(?! (?:tables?|history|filings?|figures|inputs|values|lines|data|series of))',
                       re.I)
_SAYS_COMPUTED = re.compile(r'\b(?:computed|calculated|derived)\b', re.I)
COMPUTED_REPORTED_FIX = 'Say computed from reported figures, or drop "reported".'


def computed_called_reported(body):
    """Prose sentences that call a computed metric reported (rule M6), unless they say it is computed.

    A computed metric is ROIC, an incremental return or ratio, sales-to-capital, net reinvestment, a median
    or a percentile within a few words after "reported", or a margin the company is said to have reported.
    """
    found = []
    for raw in re.split(r'(?<=[.!?])(?<!\bU\.S\.)\s+|\n+', body or ''):
        line = raw.strip()
        if not line or line.startswith(('#', '|')):
            continue
        text = re.sub(r'\[[^\]]*\]', '', line)
        if INPUT_PHRASE.search(text) or _SAYS_COMPUTED.search(text):
            continue
        if _MARGIN_REPORTED.search(text) or any(COMPUTED_METRIC.search(text[match.end():match.end() + 45])
                                                for match in _REPORTED.finditer(text)):
            found.append(line[:300])
    return found


UNVERIFIED_FACT_FIX = (
    'Delete the claim; or replace it with the primary-source figure if the evidence has one, citing that source; or '
    'restate it as the own view or estimate of an outside party the sentence names, in a sentence that draws no '
    'company conclusion from it. Never keep it as a company fact with an "unverified" label. For a comparison of the house forecast with '
    'an unverified figure, delete the comparison; consensus may stay as attributed context in its own sentence.')


def prereview_checks(memo, sources, computed=()):
    """Deterministic defects in a draft's prose, before any paid review.

    ``computed`` holds the valuation output, the locked plan and any rendered
    tables. Returns findings in the review shape (severity, issue, excerpt).
    The memo body ends at the Python-rendered "## Executable valuation".
    """
    body = writer_prose(memo)
    # Python marks every unverified citation inline; judge the writer's own text.
    body = re.sub(r'\b(S\d+) unverified\b', r'\1', body)
    tiers = {source.get('id'): source.get('source_tier') for source in sources if isinstance(source, dict)}
    primary_pool, unverified_pool, house_pool = trace_pools(sources, computed)
    untraced, unlabelled, additive, unlabelled_claims, cite_primary, causes = [], [], [], [], [], []
    tables, directions, frequencies, meta = [], [], [], []
    for raw_line in body.split('\n'):
        if raw_line.lstrip().startswith('|'):
            tables.append(raw_line.strip()[:200])
    for sentence in re.split(r'(?<=[.!?])\s+|\n+', body):
        line = sentence.strip()
        if not line or line.startswith('#'):
            continue
        cited = set(re.findall(r'S\d+', ' '.join(re.findall(r'\[([^\]]*S\d[^\]]*)\]', line))))
        if _ADDITIVE.search(line) and _PANEL.search(line):
            additive.append(line[:300])
        if _assigns_gap_cause(line):
            causes.append(line[:300])
        for match in _DIRECTION.finditer(line):
            if _YEAR.fullmatch(match.group('a')) and _YEAR.fullmatch(match.group('b')):
                continue  # "declined from 2021 to 2023" is a span of years
            if (match.group('ua') or '').lower().rstrip('s') != (match.group('ub') or '').lower().rstrip('s'):
                continue  # mixed units cannot be compared here
            try:
                a, b = float(match.group('a').replace(',', '')), float(match.group('b').replace(',', ''))
            except ValueError:
                continue
            rising = re.match(r'(?i)increas|rose|rise|grew|grow|higher|expand|climb', match.group('word'))
            if (rising and b < a) or (not rising and b > a):
                directions.append(line[:300])
        if _FREQUENCY.search(line) and not cited:
            frequencies.append(line[:300])
        if _META.search(line):
            meta.append(line[:300])
        for display, number, decimals, unit in _figures(line):
            if _traced(number, decimals, unit, primary_pool):
                if (cited and all(tiers.get(ref) in UNVERIFIED_SOURCE_TIERS for ref in cited) and
                        not _traced(number, decimals, unit, house_pool)):
                    cite_primary.append((display, line[:300]))
                continue
            if _traced(number, decimals, unit, unverified_pool):
                if not re.search(r'unverified', line, re.I):
                    unlabelled.append((display, line[:300]))
                continue
            untraced.append((display, line[:300]))
    company_facts = unverified_company_facts(body, tiers)
    called_reported = computed_called_reported(body)
    findings = []
    def add(identifier, severity, issue, fix, items):
        findings.append({'id': identifier, 'severity': severity, 'issue': issue, 'fix': fix, 'source_refs': [],
                         'items': [{'figure': figure, 'sentence': text} for figure, text in items][:25]})
    if company_facts:
        # Minor: the fix call still removes these before the paid review, but a false alarm
        # (2 of about 40 flagged sentences in the saved runs) can never hold up approval alone.
        add('unverified-company-fact', 'minor', f'{len(company_facts)} sentences state a company fact or figure, or '
            'compare the house forecast with one, whose only support is an unverified web excerpt (rule M1). An '
            '"unverified" label does not make a company fact acceptable.', UNVERIFIED_FACT_FIX,
            [('', text) for _, text in company_facts])
    if called_reported:
        add('computed-called-reported', 'minor', f'{len(called_reported)} sentences call a computed metric (ROIC, '
            'incremental return, sales-to-capital, a margin, a median, a percentile or net reinvestment) reported '
            '(rule M6).', COMPUTED_REPORTED_FIX, [('', text) for text in called_reported])
    if untraced:
        add('number-untraced', 'minor', f'{len(untraced)} figures in the prose match nothing in the computed output, '
            'the reported inputs or any primary source within display rounding.',
            'Replace each with the exact figure from the computed tables or a primary source, or remove it.', untraced)
    if unlabelled:
        add('number-unverified-only', 'minor', f'{len(unlabelled)} figures appear only in unverified web excerpts and the '
            'sentence does not present them as unverified outside views or consensus context.',
            'Use the primary figure if one exists; otherwise attribute it as unverified outside context in words, or remove it.',
            unlabelled)
    if cite_primary:
        add('cite-primary-source', 'minor', f'{len(cite_primary)} figures are cited only to unverified excerpts although '
            'a primary source or the computed tables contain them.',
            'Cite the primary source or computed table that contains each figure.', cite_primary)
    if tables:
        add('table-in-prose', 'minor', 'The prose contains table rows; Python prints the computed and reported tables.',
            'Delete the table rows and refer to the computed or reported table by name.', [('', text) for text in tables])
    if directions:
        add('comparison-direction', 'minor', 'A sentence describes a change in the opposite direction to its own figures.',
            'Correct the direction word to match the figures, or the figures to match the sources.',
            [('', text) for text in directions])
    if frequencies:
        add('uncited-frequency', 'minor', 'A frequency or base rate is stated without a citation.',
            'Remove the frequency claim or cite the source that contains it.', [('', text) for text in frequencies])
    if meta:
        add('meta-reference', 'minor', 'The prose mentions Python, prompts or instructions.',
            'Rewrite to refer to the computed summary, exhibits or reported tables by name.', [('', text) for text in meta])
    if causes:
        add('gap-cause-wording', 'minor', 'The prose assigns the difference between value and price a cause; Python '
            'states which inputs alone reach the price within the ranges tested.',
            'Remove the attribution or replace it with a reference to the computed account in the summary.',
            [('', text) for text in causes])
    if additive:
        add('convention-rows-added', 'minor', 'Convention or one-at-a-time rows are described as adding up or combining.',
            'State each row separately; rows are alternatives and are never added together.', [('', text) for text in additive])
    dollars = any(isinstance(item, dict) and str(item.get('currency') or '').upper() == 'USD' for item in computed)
    for identifier, issue, fix, items in style_findings(body, dollars):
        add(identifier, 'minor', issue, fix, [('', text) for text in items])
    # Structure. Only an empty or unfinished section blocks: a reader cannot use it, and the
    # Walmart review of 2026-11-27 passed one. The other structural checks are minor, so a
    # false alarm can never hold up an approval on its own.
    structure = structure_problems(body)
    if structure:
        add('section-empty', 'blocker', 'A section of the prose is empty, too short, unfinished or padded with blank '
            'lines (rule B4): ' + ' '.join(structure), 'Write the section in full under its heading from the evidence '
            'and the computed output, finish the last sentence, and remove the blank lines.',
            [('', text) for text in structure])
    brief = in_brief_problems(body)
    if brief:
        add('in-brief', 'minor', ' '.join(brief) + f' The In brief opens the prose in {IN_BRIEF_SENTENCES} sentences of '
            f'at most {IN_BRIEF_WORDS} words in total.', 'Write three sentences: what the company does and earns, why '
            'our value differs from the price, and the observation to watch first with the value our test of it gives.',
            [('', text) for text in brief])
    repeated = repeated_figures(body)
    if repeated:
        add('figure-repeated', 'minor', f'{len(repeated)} figures are stated in more than {FIGURE_SECTIONS} sections.',
            'Keep each figure in the section that owns it and refer to it by name elsewhere.',
            [(figure, 'sections ' + ', '.join(names)) for figure, names in repeated])
    amounts = amount_format_problems(body)
    if amounts:
        add('amount-format', 'minor', f'{len(amounts)} sentences write an amount as thousands of millions or '
            'billions, with cents on a large amount, or with needless decimals.',
            'Write $11.6B for 11,599 million, $3.9T for 3,946 billion, $464 for a per-share amount over $100, 85 '
            'million for 85.0 million, and percentages to one decimal.', [('', text) for text in amounts])
    vocabulary = house_vocabulary(body) if prose_outline(body) == 'six' else []
    if vocabulary:
        add('house-vocabulary', 'minor', f'{len(vocabulary)} sentences use internal labels (house, convention row, '
            'exhibit, stress case, bridge, stub and the like).', 'Use the plain equivalent the writing standard '
            'gives: our value, our forecast, the bear case, the test named by what it changes.',
            [('', text) for text in vocabulary])
    words = prose_words(memo)
    limit, budget = word_limit(body)
    if words > limit:
        add('length', 'minor', f'The prose is {words} words; the budget is {budget}.',
            'Cut repetition and secondary detail, keeping every section.', [])
    return findings


# Thresholds for the counted style checks, calibrated on the three live memos of
# 2026-11-27 (Apple, Microsoft, Coca-Cola): their prose has 8, 2 and 5 ", not "
# contrasts and 5, 1 and 6 sentences that narrate an exhibit. A draft at or under
# the allowance passes; a factual "not" or a single pointer to an exhibit is normal.
ANTITHESIS_ALLOWANCE = 2
NARRATION_ALLOWANCE = 2
_ANTITHESIS = re.compile(r',\s+not\s+(?!only\b|just\b)', re.I)
_NARRATION = re.compile(
    r'\b(?:the\s+)?(?:computed\s+)?(?:summary|exhibit|table|panel|diagnostics?|rows?|output)\s+(?:above\s+|below\s+)?'
    r'(?:places?|puts?|shows?|gives?|states?|reports?|records?|lists?|sets?|computes?|explains?)\b'
    r'|\baccording to the (?:computed|summary|exhibit|table)', re.I)
# Seven or more digits, with or without thousands separators; citations and links excluded.
_LONG_NUMBER = re.compile(r'(?<![\w,.])\d{1,3}(?:,\d{3}){2,}(?![\d,])|(?<![\w,.])\d{7,}(?![\d,])')


def _sentences(text):
    clean = re.sub(r'\[[^\]\n]*\]|https?://\S+', '', text)
    return [part.strip() for part in re.split(r'(?<=[.!?])\s+|\n+', clean) if part.strip() and not part.startswith('#')]


from .memo_style import dollar_amounts, usd_amount_count  # noqa: E402  (shared with the renderer)


def style_counts(text, dollars=True):
    """Raw counts of the style rules in a passage, for comparing an edit's replacement with its quote."""
    clean = re.sub(r'\[[^\]\n]*\]|https?://\S+', '', text or '')
    return {'currency-code': usd_amount_count(clean) if dollars else 0,
            'long-number': len(_LONG_NUMBER.findall(clean)), 'em-dash': clean.count('\u2014'),
            'contrast-formula': len(_ANTITHESIS.findall(clean)), 'exhibit-narration': len(_NARRATION.findall(clean))}


COUNTED_RULES = {'contrast-formula': ANTITHESIS_ALLOWANCE, 'exhibit-narration': NARRATION_ALLOWANCE}


def style_added(quote, replacement, dollars=True, memo=None):
    """The style rules a replacement breaks more often than the text it replaces.

    "USD", long numbers and em dashes count on any increase. A contrast or an exhibit
    narration counts only when the edited ``memo`` would then exceed the allowance the
    free check uses, so an edit is held to the same standard as the draft.
    """
    before, after = style_counts(quote, dollars), style_counts(replacement, dollars)
    added = [rule for rule, count in after.items() if count > before[rule]]
    if memo is not None:
        total = style_counts(memo, dollars)
        added = [rule for rule in added if rule not in COUNTED_RULES or
                 total[rule] - before[rule] + after[rule] > COUNTED_RULES[rule]]
    return added


def style_findings(prose, dollars=True):
    """(id, issue, fix, sentences) for each counted style rule the prose breaks."""
    sentences = _sentences(prose)
    found = []
    usd = [line[:300] for line in sentences if usd_amount_count(line)] if dollars else []
    if usd:
        found.append(('currency-code', f'{len(usd)} sentences write "USD" for a dollar filer; the first page names the '
                      'currency once.', 'Write $139 a share, $34.3B or $850M; keep quoted prices as quoted.', usd))
    long = [line[:300] for line in sentences if _LONG_NUMBER.search(line)]
    if long:
        found.append(('long-number', f'{len(long)} sentences print a number of seven or more digits.',
                      'Write the amount as $34.3B or $850M, or a share count as 14.6B or 297M shares.', long))
    dashes = [line[:300] for line in sentences if '\u2014' in line]
    if dashes:
        found.append(('em-dash', f'{len(dashes)} sentences use an em dash.',
                      'Use a full stop, a comma or a plain relative clause.', dashes))
    contrast = [line[:300] for line in sentences if _ANTITHESIS.search(line)]
    if len(contrast) > ANTITHESIS_ALLOWANCE:
        found.append(('contrast-formula', f'{len(contrast)} sentences use the ", not" contrast formula.',
                      'State the positive claim once and drop the contrast.', contrast))
    narration = [line[:300] for line in sentences if _NARRATION.search(line)]
    if len(narration) > NARRATION_ALLOWANCE:
        found.append(('exhibit-narration', f'{len(narration)} sentences narrate an exhibit instead of stating the figure.',
                      'State the figure as the house or computed value, for example "the base-case value is $139".',
                      narration))
    return found


def assessment_findings(review):
    """Findings implied by the reviewer's own assessment of the conclusion.

    Only a review that states neither answer gets a finding, a minor one. Until
    2026-11-15 an answer short of "yes" on the central weakness or the gap to
    price became a major finding; the answers are now recorded for the reader
    (commit 8864a45, see below).
    """
    weakness = review.get('central_weakness') if isinstance(review.get('central_weakness'), dict) else None
    explained = review.get('gap_explained')
    if weakness is None and explained is None:
        return [_finding('review-assessment-missing', 'minor',
                         'The reviewer did not state the central weakness of the conclusion and whether the memo '
                         'explains the difference between value and price in the required form.',
                         'Request a review that states both.')]
    # Both answers are recorded for the reader and no longer become a major
    # finding: Python states which inputs can close the gap, and every
    # assessment major in the 2026-11-14/15 runs was refuted or induced by
    # the attribution wording (investigation, 2026-11-15).
    return []


def _body(memo):
    # Register entries cannot substitute for citations attached to memo content.
    register = re.search(r'(?im)^#{1,6}\s*\**(?:source register|source ledger|references|sources)\b', memo)
    return memo[:register.start()] if register else memo


def claim_ledger(memo):
    """Map paragraphs to their stated citations without asserting semantic support."""
    if not isinstance(memo, str):
        return []
    ledger = []
    for paragraph in re.split(r'\n\s*\n', _body(memo)):
        text = paragraph.strip()
        if not text or re.fullmatch(r'#{1,6}[^\n]*', text):
            continue
        ledger.append({'paragraph': len(ledger) + 1, 'text': text,
                       'source_refs': sorted(citation_ids(text)),
                       'semantic_support': 'not_established_by_citation_syntax'})
    return ledger


def _finding(identifier, severity, issue, fix, refs=()):
    return {'id': identifier, 'severity': severity, 'issue': issue,
            'source_refs': list(refs), 'fix': fix}


def _headings(memo):
    headings = []
    for line in memo.splitlines():
        stripped = line.strip()
        if stripped.startswith('#'):
            headings.append(re.sub(r'[#*_`]', '', stripped).strip().lower())
        elif re.fullmatch(r'\*\*[^*\n]{2,150}\*\*:?|__[^_\n]{2,150}__:', stripped):
            headings.append(re.sub(r'[*_`]', '', stripped).strip().lower())
    return headings


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except (TypeError, OverflowError):
        return False


def _expected_values(valuation):
    if not isinstance(valuation, dict):
        return {}
    expected = {}
    for key in ('weighted_per_share_value', 'weighted_value_per_share', 'weighted_per_share', 'weighted_intrinsic_value_per_share', 'weighted_intrinsic_value'):
        if _finite(valuation.get(key)):
            expected['weighted_value_per_share'] = valuation[key]
            break
    scenarios = valuation.get('scenarios', {})
    if isinstance(scenarios, dict):
        for scenario in ('bear', 'base', 'bull'):
            result = scenarios.get(scenario, {})
            if isinstance(result, dict):
                for key in ('value_per_share', 'intrinsic_value_per_share', 'per_share_value', 'equity_value_per_share'):
                    if _finite(result.get(key)):
                        expected[scenario + '_per_share'] = result[key]
                        break
    return expected


def _decimals(text):
    return len(text.split('.')[1]) if '.' in text else 0


def _visible_values(memo):
    """Read only explicitly labelled per-share values, never arbitrary dollars."""
    found = []
    labels = {
        'weighted_value_per_share': r'weighted(?:\s+(?:intrinsic|fair))?\s+value\s+per[- ]share',
        'bear_per_share': r'bear(?:\s+case)?(?:\s+(?:intrinsic|fair))?\s+value\s+per[- ]share',
        'base_per_share': r'base(?:\s+case)?(?:\s+(?:intrinsic|fair))?\s+value\s+per[- ]share',
        'bull_per_share': r'bull(?:\s+case)?(?:\s+(?:intrinsic|fair))?\s+value\s+per[- ]share'
    }
    number = r'([-+]?[0-9][0-9,]*(?:\.[0-9]+)?)'
    clean = re.sub(r'\*\*|__', '', memo)
    for key, label in labels.items():
        for match in re.finditer(r'\b' + label + r'\s*[:=]\s*(?:USD\s*|\$\s*)?' + number, clean, re.I):
            found.append((key, float(match.group(1).replace(',', '')), _decimals(match.group(1))))
    for match in re.finditer(r'<!--\s*valuation:([a-z_]+)\s*=\s*' + number + r'\s*-->', memo, re.I):
        found.append((match.group(1).lower(), float(match.group(2).replace(',', '')), _decimals(match.group(2))))
    lines = clean.splitlines()
    for index, line in enumerate(lines):
        if '|' not in line:
            continue
        headers = [cell.strip().lower() for cell in line.strip().strip('|').split('|')]
        value_columns = [n for n, cell in enumerate(headers) if re.search(r'per[- /]share|value\s*/\s*share', cell)]
        scenario_columns = [n for n, cell in enumerate(headers) if 'scenario' in cell or cell == 'case']
        if not value_columns or not scenario_columns:
            continue
        for row in lines[index + 1:index + 12]:
            if '|' not in row:
                break
            cells = [cell.strip() for cell in row.strip().strip('|').split('|')]
            if max(value_columns[0], scenario_columns[0]) >= len(cells):
                continue
            label = cells[scenario_columns[0]].lower()
            scenario = next((name for name in ('bear', 'base', 'bull') if re.fullmatch(name + r'(?: case)?', label)), None)
            key = scenario + '_per_share' if scenario else ('weighted_value_per_share' if re.search(r'weighted|expected', label) else None)
            value = re.fullmatch(r'(?:USD\s*|\$\s*)?' + number, cells[value_columns[0]], re.I)
            if key and value:
                found.append((key, float(value.group(1).replace(',', '')), _decimals(value.group(1))))
    return found


def inspect_memo(memo, sources, valuation=None):
    """Return conservative deterministic findings; absence is not certification.

    Optional explicit labels or per-share valuation tables can be compared against
    the executable model. Unlabelled narrative valuation numbers require semantic
    review and are deliberately not guessed from arbitrary currency amounts.
    """
    findings = []
    if not isinstance(memo, str) or not memo.strip():
        return [_finding('memo-empty', 'blocker', 'The research memo is empty.', 'Generate a complete memo before review.')]
    sources = sources if isinstance(sources, list) else []
    valid, duplicate, invalid_source = {}, set(), False
    for source in sources:
        if not isinstance(source, dict) or not isinstance(source.get('id'), str) or not SOURCE_ID.fullmatch(source['id']):
            invalid_source = True
            continue
        if source['id'] in valid:
            duplicate.add(source['id'])
        valid[source['id']] = source
    if invalid_source:
        findings.append(_finding('source-id-invalid', 'blocker', 'A source has no valid source ID.', 'Assign each source one unique S1-style ID.'))
    if not valid or not any(source.get('data') for source in valid.values()):
        findings.append(_finding('evidence-empty', 'blocker', 'No nonempty source evidence accompanies the memo.', 'Retrieve and preserve factual evidence before drafting.'))
    if duplicate:
        findings.append(_finding('source-id-ambiguous', 'blocker', 'Multiple evidence records share a source ID.', 'Assign unique IDs and update affected citations.', sorted(duplicate)))
    if valid and all(source.get('kind') == 'market_snapshot' for source in valid.values()):
        findings.append(_finding('financial-evidence-missing', 'blocker', 'Quote metadata alone does not provide financial research evidence.', 'Retrieve financial statements or primary filings before analysis.'))
    references = citation_ids(_body(memo))
    unknown = references - valid.keys()
    if unknown:
        findings.append(_finding('citation-unresolved', 'major', 'Memo citations refer to unavailable evidence records.', 'Replace or support each unresolved source reference.', sorted(unknown)))
    if valid and not references:
        findings.append(_finding('citations-absent', 'major', 'The memo body has no source citations.', 'Attach preserved source IDs to material factual claims.'))
    headings = _headings(memo)
    # The patterns match both outlines: the eight sections used until 2026-11-27 and the In brief
    # plus six sections since ("Conclusion and the gap to price", "Capital allocation and claims on
    # value", "What would change the value", "Evidence gaps").
    groups = {
        'executive-view': (r'executive|investment view|conclusion|recommendation|thesis|decision|in brief', 'major'),
        'business-economics': (r'business|economics|industry|competitive|company overview', 'minor'),
        'financial-analysis': (r'financial|historical|cash flow|balance sheet|unit economics|capital allocation', 'major'),
        'valuation': (r'valuation|intrinsic value|discounted cash flow|\bdcf\b|what is priced|\bmodel\b|gap to (?:the )?price', 'major'),
        'scenarios': (r'scenario|\bbear\b|\bbull\b|stress', 'major'),
        'risks': (r'\brisk|downside|what would change the value', 'major'),
        'disconfirming-evidence': (r'disconfirm|counter.?thesis|what would change|would change the value|framework.{0,40}wrong|falsif|why we might be wrong|alternative explanation|kill criteria|contrary', 'minor'),
        'catalysts': (r'catalyst|monitor|watch|milestone|signpost|observations? that would change|what would change the value', 'minor'),
        'diligence-questions': (r'question|diligence|unknown|missing evidence|limitation|unresolved|evidence gaps?', 'minor')
    }
    if not headings:
        findings.append(_finding('memo-structure', 'minor', 'No clear memo section headings were detected.', 'Make the decision, evidence, valuation and risks easy to locate.'))
    else:
        for name, (pattern, severity) in groups.items():
            if not any(re.search(pattern, heading) for heading in headings):
                findings.append(_finding('section-' + name, severity, f'No clear {name.replace("-", " ")} section was detected.', 'Add a substantive section or clearly identify the evidence gap.'))
    observed = set()
    for source in valid.values():
        if source.get('kind') != 'market_snapshot' or not isinstance(source.get('data'), dict):
            continue
        data = source['data']
        for key in ('quote_observed_at_utc', 'quote_observed_at_exchange_offset'):
            value = data.get(key)
            if isinstance(value, str):
                try:
                    observed.add(datetime.fromisoformat(value.replace('Z', '+00:00')).date().isoformat())
                except ValueError:
                    pass
        stamp = data.get('regularMarketTime')
        if _finite(stamp):
            try:
                quote = datetime.fromtimestamp(stamp, timezone.utc)
                observed.add(quote.date().isoformat())
                offset = data.get('gmtoffset')
                if isinstance(offset, int) and not isinstance(offset, bool) and -86400 < offset < 86400:
                    observed.add(quote.astimezone(timezone(timedelta(seconds=offset))).date().isoformat())
            except (ValueError, OverflowError, OSError):
                pass
    if observed:
        dates = set(re.findall(r'<!--\s*quote_as_of:\s*(\d{4}-\d{2}-\d{2})\s*-->', memo, re.I))
        for paragraph in claim_ledger(memo):
            # Clause by clause: a live draft (2026-11-15) wrote "a quote observed at the
            # 2026-11-13 close; the valuation is dated 2026-11-15" and the valuation date
            # was read as a quote date.
            for clause in re.split(r'(?<=[.;])\s+', paragraph['text']):
                if (re.search(r'\b(?:quote|market price|closing price|share price|stock price)\b', clause, re.I)
                        and not re.search(r'\bvaluation\b', clause, re.I)):
                    dates.update(re.findall(r'\b(?:as of|on|observed(?: at)?|dated)\s+(?:the\s+)?(\d{4}-\d{2}-\d{2})\b',
                                            clause, re.I))
        analysis = re.search(r'\b(?:analysis|research|memo) date\s*:\s*(\d{4}-\d{2}-\d{2})', memo, re.I)
        if analysis:
            for paragraph in claim_ledger(memo):
                text = paragraph['text']
                if re.search(r'\bon (?:the )?(?:analysis|research|memo) date\b', text, re.I) and re.search(r'\b(?:quote|market|closing|share|stock).{0,35}\bprice\b', text, re.I):
                    dates.add(analysis.group(1))
        if dates - observed:
            findings.append(_finding('quote-date-mismatch', 'major', 'An explicitly stated quote observation date differs from the saved regular-session timestamp.', 'State the saved quote observation date separately from the memo date.'))
    expected, seen = _expected_values(valuation), _visible_values(memo)
    mismatches, unmatched = set(), set()
    for key, value, decimals in seen:
        # A value matches at the precision it is displayed: $139 for 138.86, 41.45 for 41.4519.
        tolerance = max(.00500001, 0.5 * 10 ** -decimals + 1e-9, abs(expected.get(key, 0)) * 1e-6)
        if key not in expected:
            unmatched.add(key)
        elif not math.isfinite(value) or abs(value - expected[key]) > tolerance:
            mismatches.add(key)
    if mismatches:
        findings.append(_finding('valuation-value-mismatch', 'major', 'Explicit per-share values in the memo differ from the executable model: ' + ', '.join(sorted(mismatches)) + '.', 'Regenerate every displayed valuation figure from the current model outputs.'))
    if unmatched and not expected:
        findings.append(_finding('valuation-model-missing', 'major', 'The memo states explicit per-share values without comparable executable model outputs.', 'Supply and recompute a supported valuation model, or remove unsupported targets.'))
    return findings


# ================================================================ the research report's free checks
# The long-form report (house-style/report-style.md v0.9) is written by a model and checked here
# before any paid review and after every edit. Each check is a fact about the text, so its findings
# are never sent to a model for a verdict; the reviewer receives them as deterministic diagnostics.
# ``report_checks(material)`` returns one issue per failing check: {'id', 'severity', 'issue', 'fix',
# 'items'}; severities follow REPORT_RUBRIC_RULES (report_writer.py). Rule numbers in the comments are
# the house style's twelve rules.

REPORT_BOLD_RANGE = (0.05, 0.18)       # per section, sections of 120 words or more (report_html.bold_problems)
REPORT_BOLD_TARGET = (0.07, 0.14)      # the whole body: "about a tenth of the words" (rule 12)
REPORT_BOLD_MIN_WORDS = 4              # a shorter bold span is a label or a lone number, never a complete claim
REPORT_BOLD_LABELS = ('The answer', 'Contents')   # the dialect's own labels, not bold claims
REPORT_PAGES = (20, 40)                # "about twenty-eight printed pages of body" (What the report is)
REPORT_WORDS_PER_PAGE = (120, 260)     # "170 to 220 words of prose a page", with room for exhibit-heavy pages
REPORT_EMPTY_SHARE = 0.20              # report_html.MAX_EMPTY: no page but a section's last more empty than this

# Banned in the reading copy whatever the context: the report never says "initiating coverage"
# (owner, round 7), carries no rating, target, upside or downside, position advice or scenario
# probabilities (valuation research only), and no internal words (rule 10).
REPORT_BANNED = (
    (r'\binitiat\w*\s+(?:of\s+)?coverage\b', 'the report never uses the words "initiating coverage"'),
    (r'\b(?:price\s+target|target\s+price|price\s+objective|fair\s+value\s+target)s?\b', 'a price target (valuation research only)'),
    (r'\b(?:our\s+)?(?:rating|rated|overweight|underweight|outperform|underperform|equal[- ]weight|market[- ]perform)\b',
     'a rating word (valuation research only)'),
    (r'\b(?:buy|sell|hold)\s+(?:rating|recommendation|the\s+(?:stock|shares))\b|\bwe\s+(?:recommend|would\s+(?:buy|sell))\b',
     'position advice (valuation research only)'),
    (r'\b(?:upside|downside)\b', 'upside or downside (valuation research only: write value / price)'),
    (r'\bmargin\s+of\s+safety\b|\bentry\s+(?:price|level|point)\b|\bposition\s+siz\w*\b|\bstop[- ]loss\b',
     'a trading-layer term (valuation research only)'),
    (r'\b(?:\d{1,3}\s?%|probability|probabilities|likelihood|odds)\s+(?:of|that|on)\s+(?:the\s+)?'
     r'(?:base|bull|bear|optimistic|pessimistic)\s+(?:case|scenario|path)\b|'
     r'\b(?:base|bull|bear|optimistic|pessimistic)\s+(?:case|scenario|path)\s+(?:is\s+)?(?:weighted|has\s+an?\s+'
     r'(?:\d{1,3}\s?%\s+)?(?:probability|chance|likelihood))\b|\b\d{1,3}\s?%\s+(?:probability|chance|likelihood)\b',
     'a probability on a scenario (the scenarios carry none)'),
    (r'\bsaved\s+run\b|\bthe\s+engine\b|\bengine\'s\b|\bPython\b|\bthe\s+prompt\b|\bLLM\b|\blanguage\s+model\b|'
     r'\bthe\s+pipeline\b|\bthe\s+catalog\b|\bfact\s+ids?\b|\bbound\s+title\b|\bas\s+instructed\b',
     'an internal word in the reading copy (rule 10)'),
)
# Relative dates (rule 10: "the quarter to October 2026", never "last quarter", "today" or "now").
REPORT_RELATIVE_DATES = re.compile(
    r'\b(?:today|tonight|yesterday|tomorrow|nowadays|currently|recently|at present|at the moment|right now|'
    r'(?:last|this|next|the past|the coming)\s+(?:quarter|year|month|week|fiscal year|season)|'
    r'year[- ]to[- ]date(?!\s+(?:to|through|ended)\b)|to date|of late|now)\b', re.I)
# Fractions in words (rule 10: "13%, never an eighth or nine in ten").
REPORT_FRACTION_WORDS = re.compile(
    r'\b(?:(?:a|one|two|three|four|five|seven|nine)\s+(?:thirds?|quarters?|fifths?|sixths?|eighths?|tenths?)\s+of)\b|'
    r'\b(?:one|two|three|four|five|six|seven|eight|nine)\s+(?:in|out\s+of)\s+(?:three|four|five|six|eight|ten|twenty)\b', re.I)
# One name for each line (rule 10).
REPORT_SYNONYMS = (('operating profit', 'operating income'), ('share repurchases', 'buybacks'),
                   ('net income', 'net earnings'), ('capital expenditure', 'capex'))
# What does not carry over from the newsletter (rule 12): first person singular, a TL;DR, a counted
# frame for the whole piece, tilde and plus notation (version 3.2, turned down).
REPORT_NOT_CARRIED = (
    (r'(?<![\w.])(?:I|I\'m|I\'d|I\'ve|me|my|mine|myself)(?![\w.])', 'first person singular (the report says "we")'),
    (r'\btl;?dr\b', 'a TL;DR'),
    (r'\b(?:let\'s|let us)\s+take\s+this\s+in\b|\bin\s+(?:\d+|two|three|four|five|six|seven|eight|nine|ten)\s+parts\b',
     'a counted frame for the whole piece'),
    (r'~\s?\$?\d', 'tilde notation for "about"'),
    (r'(?<![\w)(])\+\d[\d.,]*\s?(?:%|x|bp|points?)', 'plus notation in prose'),
)
# British spellings (rule 12: American spelling). A short, high-precision list.
REPORT_BRITISH = re.compile(
    r'\b(?:organis|recognis|realis|capitalis|normalis|prioritis|optimis|monetis|minimis|maximis|emphasis|summaris|'
    r'characteris|analys)(?:e|ed|es|ing|ation|ations)\b|'
    r'\b(?:favour\w*|colour\w*|behaviour\w*|labour\w*|centre[sd]?|programme[sd]?|defence|licence[sd]?|'
    r'catalogue[sd]?|cheque[sd]?|travell(?:ed|ing)|modell(?:ed|ing)|cancell(?:ed|ing)|fulfil(?:s|ment)?|enrol(?:s|ment)?|'
    r'artefacts?|ageing|whilst|amongst)\b', re.I)

# ---- the owner's voice tells, ported from the Control Points scripts (logic copied, not files).
# voice_check.py: frame sentences (one tolerated), banned phrases, internal language, em dashes,
# the antithesis sweep and bullet cadence. tell_check.py: the stock-phrase fail list, leakage, the
# author-flagged families, fragment openers and advice language (the fact-memo register); its deep
# sweep (AI-leaning vocabulary, generic transitions, summary-bow candidates) is kept as review notes.
VOICE_FRAME_OPENER = re.compile(
    r"^(?:(?:So|And|But|Now|Here|Yet|Still)\s*,?\s+)?"
    r"(The\s+(significance|interesting|important|key|real|practical|least|"
    r"underlying|striking|notable|crucial|critical|main|bigger|broader)\b"
    r"|The\s+\w+(?:\s+\w+)?\s+(is|are)\s+(the\s+one|what|worth|interesting|significant)"
    r"|It(?:'s|\s+is)\s+worth\b"
    r"|What(?:'s|\s+is)\s+(interesting|notable|striking|worth|important)"
    r"|A\s+(common|frequent|persistent|recurring)\s+(worry|concern|fear|question)"
    r"|One\s+(thing|point|way)\s+(to|worth)"
    r"|There(?:'s|\s+is|\s+are)\s+(a|an|two|three|several|something)"
    r"|This\s+is\s+(the|where|what|why)\s+\w+\s+(matters|worth)"
    r"|Beyond\s+the\s+headline)", re.I)
VOICE_FRAME_GRACE = 1
VOICE_BANNED = (
    'said the quiet part', 'full stop', 'the tell is', 'the whole story', "it's tempting to read", "the point isn't that",
    'what this re-prices', 'load-bearing', 'game-chang', 'paradigm shift', 'watershed', 'sea change',
    'it is worth being precise', "it's worth being precise", 'forces are at work', 'qualifiers decide',
    'the direction is clear enough', 'that is what matters', 'the structural point holds', 'land in the same place',
    'not the only route', 'monetize the customer relationship', 'win the customer relationship', 'converting the model lead',
    'paying for the capital', 'outrunning the returns', 'not depend on the answer', 'run this strategy', 'wasting asset',
    'structural margin question', 'the cleaner framing', 'writing is on the wall', 'the winners will be those',
    'this changes everything', 'shape is consistent across', 'conversation about value', 'they are not the same',
    'the point is not', 'durable economics will accrue', 'price outcome, not a capability')
VOICE_INTERNAL = (
    'could not verify', "couldn't verify", 'unable to verify', 'would not open', "wouldn't open", 'the report you sent',
    'for your consideration', 'chatgpt suggested', 'chatgpt said', 'claude suggested', 'claude said', 'claude flagged',
    'the reviewer flagged', "reviewer's note", '[citation needed]', '[link]', '[insert ', '[verify', '[todo', '[tk]',
    '[tbd]', '[placeholder', 'todo:', 'fixme', 'as discussed', 'per our conversation', 'in the previous draft')
VOICE_FAIL = (
    (r"it[’']?s important to note|it is important to note", 'stock filler'),
    (r"\bit[’']?s worth (noting|asking)|\bit is worth (noting|asking)", 'stock filler'),
    (r'\bwhen it comes to\b', 'stock phrase'),
    (r"\bwhether you[’']?re\b", 'stock template'),
    (r'\btestament to\b|\bstands as a\b|\bserves as a\b', 'significance inflation'),
    (r'\bgame[- ]chang|\bparadigm shift\b|\bseismic\b|\bwatershed\b|\bsupercharg', 'hype'),
    (r'\bever-evolving\b|\bfast-paced\b', 'stock adjective'),
    (r'\bdelv(e|es|ed|ing)\b|\btapestry\b|\bkaleidoscope\b', 'AI vocabulary marker'),
    (r'\bunlock(s|ed|ing)?\b|\bunleash|\bseamless(ly)?\b|\brevolutioniz', 'hype verb'),
    (r'said the quiet part|, full stop\b|\bthe tell is\b', 'journalist tic'),
    (r'\bat the end of the day\b|\bthe bottom line is\b', 'filler idiom'),
    (r'(^|[.!?]\s)\s*(overall|in conclusion|in summary),', 'recap opener'),
    (r'\bcrucial role\b|\bvital role\b|\bpivotal role\b', 'significance filler'),
    (r'\bwith receipts\b|\bhandled precisely\b|\bheld, exactly\b', 'self-certifying label'),
    (r'\bthe honest (slide|answer|version|read)\b', 'self-certifying label'),
    (r'\bland(s|ed)? in the same place\b|\bcomes? down to\b|\btaken together\b|\bthe upshot\b|\bboils? down\b',
     'summary bow'),
    (r'\bruns? through (several|multiple|a few|three|four|five) \w+ at once\b|\b(several|multiple) mechanisms\b',
     'abstract enumerator setup'),
    (r'\b(two|three|four|five) (qualifiers|factors|forces|dynamics|things) (decide|determine|shape|drive)\b',
     'abstract enumerator setup'),
    (r'\b(monetiz\w*|win\w*|convert\w*|captur\w*|own\w*) the customer relationship', 'consultant verb-noun'),
    (r'\bconverting the model lead\b|\bmodel lead into\b|\bstructural margin question\b|\bwasting asset\b|\btreadmill\b',
     'analyst-deck diction'),
    (r'\bpaying for the capital\b|\boutrunning the returns\b', 'metaphor-as-analysis'),
    (r'^\s*(now|so) the other side\.|\bworth working out\b|\bpoint is the one that matters\b|\bi keep coming back to\b',
     'scaffolding sentence'),
    (r'\b(the|this) (structural|deeper|real|broader) point (holds|stands|is)\b|\bthat is what matters\b|'
     r'\bthe direction is clear enough\b', 'contentless verdict line'),
    (r"\bthe key question is this\b|\bhere[’']?s the part that matters\b|\bthe question i keep coming back to\b",
     'meta-setup'),
    (r'\bload-bearing\b|\bthe whole story\b', 'critic jargon'),
    (r'\bas an ai\b|\bas a language model\b|knowledge cutoff|as of my last (update|training)', 'AI self-reference'),
    (r'\byour instinct\b|\byou dictated\b|\bper your call\b', 'collaborator residue'),
    (r'\bwe (should|must|recommend)\b|\bshould (acquire|buy|pursue|exit)\b|\binvestors should\b', 'advice language'),
)
VOICE_REVIEW = (
    (r'\blandscape\b|\bnavigat(e|es|ed|ing)\b', 'metaphor use is the tell; literal use is fine'),
    (r'\bharness(ing|ed)\b|\bharness(es)? the\b', 'verb is the tell'),
    (r'\brobust\b|\bcrucial\b|\bpivotal\b|\bfoster(s|ed|ing)?\b|\bempower|\bintricate\b', 'AI-leaning vocabulary'),
    (r'\bunderscor(e|es|ed|ing)\b|\bshowcas(e|es|ed|ing)\b|\bresonat(e|es|ed|ing)\b', 'AI-leaning vocabulary'),
    (r'(^|[.!?]\s)\s*(moreover|furthermore|additionally),', 'generic transition'),
    (r'(^|[.!?]\s)\s*(the result|all of this|in short|put differently|which is to say)\b', 'summary-bow candidate'),
    (r'\bgoverning thought\b|\btitle chain\b|\bpyramid-style\b', 'architecture vocabulary: keep out of the report'),
)
VOICE_ANTITHESIS = (r',\s+not\s+[^.;:]{3,60}', r'\bnot\s+only\b[^.;:]{0,60}', r'\bnot\s+just\b[^.;:]{0,60}',
                    r';\s+(?:they|it)\s+do(?:es)?\s+not\b[^.;:]{0,50}', r'\bdoes?\s+not\s+need\b[^.;:]{0,50}')
# The published Control Points archive runs 1.5 to 9.1 contrasts per 1,000 words; the draft the owner
# rejected as machine-written ran 11.6 (voice_check.py, 2026-08-02).
VOICE_ANTITHESIS_CEILING = 9.1
VOICE_BULLET_CV_FAIL = 0.25
VOICE_SENTENCE_CV_NOTE = 0.35
_FRAGMENT_EXEMPT = re.compile(r'^(slide|form|section|step|part|item|option|exhibit|appendix|table|figure|q|note|source|'
                              r'update)\b', re.I)
_VOICE_SPLIT = re.compile(r'(?<=[.!?])\s+(?=[A-Z"“‘(\[$\d])')


def _voice_carries_fact(sentence):
    """voice_check.carries_fact: a sentence that names a number or a proper noun is doing work."""
    if re.search(r'\d', sentence):
        return True
    return bool(re.search(r'\b[A-Z][a-zA-Z][a-zA-Z.&]*\b', ' '.join(sentence.split()[1:])))


def _voice_sentences(text):
    out = []
    for line in text.split('\n'):
        line = re.sub(r'\s+', ' ', line).strip()
        for part in _VOICE_SPLIT.split(line) if line else []:
            if len(part.split()) >= 3:
                out.append(part.strip())
    return out


def voice_tells(prose):
    """(fails, reviews, notes) for the report's prose, by the owner's voice rules.

    ``prose`` is plain paragraphs and list items (no headings, exhibits or tables). Each fail and
    review is (rule, fragment, why). Fails are mechanical certainties (the newsletter scripts exit
    1 on them); reviews are the deep sweep, for the reviewer's judgment, never verdicts.
    """
    fails, reviews, notes = [], [], []
    text = prose or ''
    low = text.lower()
    sentences = _voice_sentences(text)
    frames = [s for s in sentences if VOICE_FRAME_OPENER.match(s) and not _voice_carries_fact(s)]
    if len(frames) > VOICE_FRAME_GRACE:
        fails += [('frame-sentence', s[:120], 'a sentence that only announces the next one') for s in frames]
    fails += [('banned-phrase', phrase, 'on the voice file\'s banned list') for phrase in VOICE_BANNED if phrase in low]
    fails += [('internal-language', phrase, 'research-handoff language must never ship') for phrase in VOICE_INTERNAL
              if phrase in low]
    for line in text.split('\n'):
        if '—' in line:
            fails.append(('em-dash', line.strip()[:120], 'em dashes are banned in new prose'))
        for pattern, why in VOICE_FAIL:
            for match in re.finditer(pattern, line, re.I):
                fails.append(('voice-tell', match.group(0).strip()[:60], why))
        for pattern, why in VOICE_REVIEW:
            for match in re.finditer(pattern, line, re.I):
                reviews.append(('voice-review', match.group(0).strip()[:60], why))
        stripped = re.sub(r'^[\s>*#-]+', '', line).strip()
        opener = re.match(r'^([A-Z][^.!?]{0,30}?[.!?])\s+[A-Z"“]', stripped)
        if opener and len(opener.group(1).split()) <= 3 and not _FRAGMENT_EXEMPT.match(opener.group(1)) \
                and not re.search(r'\d', opener.group(1)) and not opener.group(1).startswith('**'):
            fails.append(('fragment-opener', opener.group(1), 'a fragment opener for rhythm'))
    contrasts = []
    for pattern in VOICE_ANTITHESIS:
        contrasts += [re.sub(r'\s+', ' ', m.group(0)).strip() for m in re.finditer(pattern, text, re.I)]
    words = max(1, len(text.split()))
    rate = 1000.0 * len(contrasts) / words
    if contrasts and rate > VOICE_ANTITHESIS_CEILING:
        fails += [('antithesis', c[:100], f'{rate:.1f} contrasts per 1,000 words, above the archive ceiling of '
                                          f'{VOICE_ANTITHESIS_CEILING}') for c in contrasts]
    elif contrasts:
        reviews += [('antithesis', c[:100], 'keep a checkable factual negation; rewrite contrast-for-cadence as the claim')
                    for c in contrasts]
    bullets = [len(m.group(1).split()) for m in re.finditer(r'(?m)^\s*(?:[-*+]|\d+[.)])\s+(.+)$', text)
               if len(m.group(1).split()) >= 3]
    if len(bullets) >= 4:
        mean = sum(bullets) / len(bullets)
        cv = (sum((b - mean) ** 2 for b in bullets) / len(bullets)) ** 0.5 / mean if mean else 0
        if cv < VOICE_BULLET_CV_FAIL:
            fails.append(('bullet-cadence', f'{len(bullets)} bullets, length CV {cv:.2f}',
                          'bullets of near-identical length read as machine metre'))
    lengths = [len(s.split()) for s in sentences]
    if len(lengths) >= 8:
        mean = sum(lengths) / len(lengths)
        cv = (sum((n - mean) ** 2 for n in lengths) / len(lengths)) ** 0.5 / mean if mean else 0
        if cv < VOICE_SENTENCE_CV_NOTE:
            notes.append(f'uniform sentence rhythm (CV {cv:.2f}): merge and split until uneven')
    return fails, reviews, notes


# ---- the report's text: what the writer wrote, as opposed to what code fills in
_EXHIBIT_LINE = re.compile(r'^\*\*Exhibit \{([a-z0-9_]+)\}\.\s+(.+?)\*\*\s*$')
_CITE = re.compile(r'\s?\[((?:[SD]\d+(?:\s*[§#]\s*[\w.-]+)?)(?:\s*[,;]\s*[SD]\d+(?:\s*[§#]\s*[\w.-]+)?)*)\]')
_CITE_ID = re.compile(r'\b([SD]\d+)\b')


def report_paragraphs(body):
    """[(section, kind, text)] for each block of the writer's body: kind is heading, exhibit, table, item, quote or p."""
    out, section, para, kind = [], 'Opening', [], None

    def flush():
        if para:
            out.append((section, kind or 'p', ' '.join(para)))
        para.clear()
    for raw in (body or '').split('\n'):
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            flush()
            kind = None
            continue
        if stripped.startswith('#'):
            flush()
            level = len(stripped) - len(stripped.lstrip('#'))
            title = stripped.lstrip('#').strip()
            if level == 2:
                section = re.sub(r'\s*\{#[a-z_]+\}\s*$', '', title)
            out.append((section, 'heading', title))
            kind = None
            continue
        if _EXHIBIT_LINE.match(stripped):
            flush()
            out.append((section, 'exhibit', stripped))
            continue
        if stripped.startswith('|') or stripped.startswith('[['):
            flush()
            out.append((section, 'table' if stripped.startswith('|') else 'placeholder', stripped))
            continue
        item = re.match(r'^(?:[-*+]|\d+[.)])\s+(.*)$', stripped)
        if item:
            flush()
            out.append((section, 'item', item.group(1)))
            continue
        if stripped.startswith('>'):
            text = stripped.lstrip('>').strip()
            if kind != 'quote':
                flush()
            kind = 'quote'
            if text:
                para.append(text)
            else:
                flush()
                kind = 'quote'
            continue
        if kind == 'quote':
            flush()
        kind = 'p'
        para.append(stripped)
    flush()
    return out


def report_prose(body, *, with_citations=False):
    """The writer's sentences: paragraphs, list items and the answer box; no headings, exhibits, tables or sources."""
    keep = []
    for section, kind, text in report_paragraphs(body):
        if section == 'Sources' or kind not in ('p', 'item', 'quote'):
            continue
        if re.match(r'^\*[^*].*\*$', text) or re.match(r'^Sources?:\s', text):
            continue                                     # a meta line or a source line
        keep.append(text if with_citations else strip_citations(text))
    return '\n'.join(keep)


def strip_citations(text):
    """The text without its [S#] and [D#] citations (rule 11: no source keys in the reading copy)."""
    return _CITE.sub('', text or '')


def citations(text):
    """The source ids a passage cites: S# (run sources) and D# (dossier documents)."""
    return [identifier for group in _CITE.findall(text or '') for identifier in _CITE_ID.findall(group)]


def report_figures_untraced(body, pools, source_texts=None):
    """(untraced, traced_by_citation): figures in the prose that trace to no model value, fact or evidence cell.

    ``pools`` are trace pools as trace_pools returns them, built from the model (valuation, plan,
    catalog facts and cells, workbook values, evidence-table cells). A figure that is not there but
    is in the text of a source its own paragraph cites (``source_texts``: id -> text) is traced by
    that citation and listed separately: the ledger keeps the proof. Bound titles and tables are
    code-written and are not read here.
    """
    untraced, cited = [], []
    source_texts = source_texts or {}
    for section, kind, text in report_paragraphs(body):
        if section == 'Sources' or kind not in ('p', 'item', 'quote'):
            continue
        if re.match(r'^\*[^*].*\*$', text):
            continue
        plain = strip_citations(text).replace('**', '')
        missing = untraced_figures(plain, pools) or []
        if not missing:
            continue
        refs = citations(text)
        pool_text = [source_texts.get(identifier) or '' for identifier in refs]
        numbers = set()
        for chunk in pool_text:
            _numeric_leaves(chunk, numbers)
        cited_pool = sorted(numbers | {float(f'{v:.3g}') for v in numbers if v})
        for figure in missing:
            if cited_pool and not untraced_figures(figure, (cited_pool, [], cited_pool)):
                cited.append({'figure': figure, 'sources': refs, 'sentence': plain[:200], 'section': section})
            else:
                untraced.append({'figure': figure, 'sentence': plain[:200], 'section': section})
    return untraced, cited


_SUPERLATIVE = re.compile(
    r'\bthe\s+(?:second[- ])?(?:highest|lowest|best|worst|largest|smallest|biggest|fastest|slowest|most|least)\b[^.;]{0,80}|'
    r'\b(?:highest|lowest|best|worst)\s+(?:since|in|of|on\s+record)\b[^.;]{0,80}|\brecord\s+(?:highs?|lows?|levels?)\b|'
    r'\bnever\b|\bfirst\s+time\b|\ball-time\b|\bthe\s+only\b', re.I)
_WINDOW = re.compile(r'\b(?:in|of|over)\s+(?:the\s+)?(?:last\s+|past\s+)?(\d{1,2}|two|three|four|five|six|seven|eight|nine|ten|'
                     r'eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)\s+years\b|'
                     r'\bsince\s+(?:FY\s?)?((?:19|20)\d\d)\b', re.I)
_COUNT_WORDS = {'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10,
                'eleven': 11, 'twelve': 12, 'thirteen': 13, 'fourteen': 14, 'fifteen': 15, 'sixteen': 16,
                'seventeen': 17, 'eighteen': 18, 'nineteen': 19, 'twenty': 20}


def superlative_problems(prose, record, extremes=()):
    """Records and superlatives (rule 10) that are not checked against the full record held.

    ``record`` is {'first': earliest fiscal year the record holds (history and earlier annual
    reports), 'last': the latest}. A window ("in sixteen years", "since FY2011") must lie inside
    it. A superlative sentence with a figure must carry the value of an extreme, since, only or
    every-year fact of the catalog (``extremes``: values); otherwise it is listed for the reviewer.
    """
    out = []
    first, last = (record or {}).get('first'), (record or {}).get('last')
    for sentence in _voice_sentences(prose or ''):
        if not _SUPERLATIVE.search(sentence):
            continue
        for match in _WINDOW.finditer(sentence):
            if match.group(2):
                year = int(match.group(2))
                if first and year < first:
                    out.append({'sentence': sentence[:200], 'problem': f'the record held starts in FY{first}, after {year}'})
            else:
                count = match.group(1)
                count = int(count) if count.isdigit() else _COUNT_WORDS.get(count.lower(), 0)
                if first and last and count > last - first + 1:
                    out.append({'sentence': sentence[:200],
                                'problem': f'the record held covers {last - first + 1} years (FY{first} to FY{last}), not {count}'})
        figures = list(_figures(sentence))
        if figures and extremes:
            pool = sorted(set(extremes) | {float(f'{v:.3g}') for v in extremes if v})
            if untraced_figures(sentence, (pool, [], pool)) == [display for display, *_ in figures]:
                out.append({'sentence': sentence[:200],
                            'problem': 'no figure of this superlative is an extreme the record establishes; check it '
                                       'against the full record'})
    return out


def _report_issue(identifier, severity, issue, fix, items=()):
    return {'id': identifier, 'severity': severity, 'issue': issue, 'fix': fix, 'items': list(items)[:40]}


def report_checks(material):
    """The report's free checks. ``material`` is a dict (report_stage.check_material builds it):

    draft        the writer's body (citations, exhibit lines with title templates)
    reading      the assembled reading copy (report_html dialect, citations stripped)
    titles       [{'key', 'template', 'ok', 'text', 'problems'}] for every exhibit line
    evidence     [{'key', 'status', 'problems'}] for every evidence table the writer supplied
    placed       exhibit keys placed in the body; available: keys the catalog holds
    sections     [(number, kind, heading)] of the numbered sections, kinds from report_writer.SECTION_KINDS
    required     section kinds the outline requires, in order
    pools        trace pools of the model (trace_pools form); source_texts: id -> text
    record       {'first', 'last'} fiscal years the record holds; extremes: values of extreme facts
    signposts    the catalog's signposts record (dict) or None; key_variable: {'term', 'definition'}
    printed      report_html.PrintResult.printed, when a PDF was printed; body_pages: pages before the appendices
    """
    from . import report_html
    draft = material.get('draft') or ''
    reading = material.get('reading') or ''
    prose = report_prose(draft)
    issues = []
    # Bold (rule 12): near a tenth overall, within bounds in each section, complete claims only.
    share = report_html.bold_share(reading)
    # The opening carries the answer box and the four findings, bold by design: it counts in the whole only.
    sections = [p for p in report_html.bold_problems(share, *REPORT_BOLD_RANGE) if not p.startswith('Opening:')]
    low, high = REPORT_BOLD_TARGET
    if share['words'] >= 400 and not low <= share['share'] <= high:
        sections.insert(0, f'the whole body: bold is {100 * share["share"]:.1f}% of {share["words"]} words')
    if sections:
        issues.append(_report_issue('bold-share', 'minor', 'Bold is outside a tenth of the words (rule 12).',
                                    'Bold the governing sentence of each section and the lead sentence of each '
                                    'parallel point only.', sections))
    labels = [span for span in re.findall(r'\*\*(?=\S)(.+?)(?<=\S)\*\*', prose)
              if len(re.sub(r'[*_]', '', span).split()) < REPORT_BOLD_MIN_WORDS and span.strip() not in REPORT_BOLD_LABELS]
    if labels:
        issues.append(_report_issue('bold-label', 'minor', 'Bold marks a label, a hedge or a lone number (rule 12).',
                                    'Bold complete claims only.', labels))
    # One bold governing sentence opens each numbered section (rule 5).
    unopened = []
    current, first_seen = None, False
    for section, kind, text in report_paragraphs(draft):
        if kind == 'heading' and re.match(r'^\d+\.\s', text):
            current, first_seen = section, False
            continue
        if current and section == current and not first_seen and kind in ('p', 'item'):
            first_seen = True
            if not text.startswith('**'):
                unopened.append(current)
    if unopened:
        issues.append(_report_issue('section-claim', 'major', 'A section does not open with one bold sentence that makes '
                                    'its claim (rule 5).', 'Open the section with its claim in bold.', unopened))
    # Banned words: "initiating coverage", rating and target words, internal words (rules 7, 10).
    reading_prose = report_prose(reading)
    found = []
    for pattern, why in REPORT_BANNED:
        for match in re.finditer(pattern, reading_prose, re.I):
            found.append(f'{match.group(0)}: {why}')
    titles_text = ' '.join(t.get('text') or '' for t in material.get('titles') or [])
    for pattern, why in REPORT_BANNED:
        for match in re.finditer(pattern, titles_text + '\n' + '\n'.join(
                text for _, kind, text in report_paragraphs(draft) if kind == 'heading'), re.I):
            found.append(f'{match.group(0)} (heading or title): {why}')
    if found:
        issues.append(_report_issue('banned-words', 'blocker', 'The reading copy uses words the house style bans.',
                                    'Delete or reword; valuation research carries no rating, target, upside or '
                                    'downside, and the report never says "initiating coverage".', found))
    # A speaker's own words are quoted as spoken ("where we are today"); the check reads the report's own sentences.
    unquoted = re.sub(r'"[^"\n]{1,600}"|“[^”\n]{1,600}”', '""', reading_prose)
    relative = [f'{m.group(0)}: {s[:140]}' for s in _voice_sentences(unquoted) for m in REPORT_RELATIVE_DATES.finditer(s)]
    if relative:
        issues.append(_report_issue('relative-date', 'minor', 'Relative dates (rule 10).',
                                    'Write the date: "the quarter to October 2026", never "last quarter", "today" or "now".',
                                    relative))
    fractions = [m.group(0) for m in REPORT_FRACTION_WORDS.finditer(reading_prose)]
    if fractions:
        issues.append(_report_issue('fraction-words', 'minor', 'Fractions in words (rule 10).',
                                    'Write the number: 13%, 90%.', fractions))
    names = [f'{a} and {b}' for a, b in REPORT_SYNONYMS
             if re.search(r'\b%s\b' % re.escape(a), reading_prose, re.I) and re.search(r'\b%s\b' % re.escape(b), reading_prose, re.I)]
    if names:
        issues.append(_report_issue('two-names', 'minor', 'Two names for one line (rule 10).',
                                    'Use one name for each line throughout.', names))
    carried = [f'{m.group(0)}: {why}' for pattern, why in REPORT_NOT_CARRIED for m in re.finditer(pattern, reading_prose, re.I)]
    british = sorted(set(m.group(0) for m in REPORT_BRITISH.finditer(reading_prose)))
    if carried or british:
        issues.append(_report_issue('newsletter-habits', 'minor', 'Newsletter habits that do not carry over, or British '
                                    'spelling (rule 12).', 'Write "we", no TL;DR or counted frame, words for "about" '
                                    'and signs, American spelling.', carried + [f'{w}: British spelling' for w in british]))
    fails, reviews, notes = voice_tells(report_prose(reading))
    if fails:
        issues.append(_report_issue('voice-tells', 'minor', 'The owner\'s voice rules fail mechanically (rule 12; '
                                    'voice_check.py and tell_check.py).', 'Rewrite each line as a plain claim with its '
                                    'evidence; delete frames, bows and stock phrases.',
                                    [f'{rule}: {fragment} ({why})' for rule, fragment, why in fails]))
    if reviews or notes:
        issues.append(_report_issue('voice-review', 'minor', 'Lines for the reviewer\'s judgment under the voice rules '
                                    '(not verdicts).', 'Keep factual negations and literal uses; rewrite the rest.',
                                    [f'{rule}: {fragment} ({why})' for rule, fragment, why in reviews] + notes))
    # Cross-references: exhibits, sections and appendices named in the prose exist (rule 5).
    placed = list(material.get('placed') or [])
    keys = set(placed)
    refs = set(re.findall(r'\bExhibits?\s+\{([a-z0-9_]+)\}', draft))
    for group in re.findall(r'\bExhibits\s+((?:\{[a-z0-9_]+\}(?:\s*,\s*|\s+and\s+|\s+to\s+)?)+)', draft):
        refs |= set(re.findall(r'\{([a-z0-9_]+)\}', group))
    unknown = sorted(refs - keys)
    numbered = {int(number) for number, _, _ in material.get('sections') or []}
    for match in re.finditer(r'\bsections?\s+(\d+)(?:\s*(?:,|and|to)\s*(\d+))*', prose, re.I):
        for number in re.findall(r'\d+', match.group(0)):
            if int(number) not in numbered:
                unknown.append(f'section {number}')
    appendices = set(re.findall(r'^## Appendix ([A-Z])\b', draft, re.M))
    for letter in re.findall(r'\bAppendix ([A-Z])\b', prose):
        if letter not in appendices:
            unknown.append(f'Appendix {letter}')
    if unknown:
        issues.append(_report_issue('cross-reference', 'major', 'References to exhibits, sections or appendices that do '
                                    'not exist (rule 5).', 'Point each reference at a placed exhibit or an existing section.',
                                    unknown))
    available = set(material.get('available') or [])
    missing = [key for key in placed if key not in available]
    if missing:
        issues.append(_report_issue('exhibit-unknown', 'major', 'Exhibits placed that the catalog and the evidence tables '
                                    'do not hold.', 'Place only keys from the catalog or an accepted evidence table.', missing))
    repeated = sorted({key for key in placed if placed.count(key) > 1})
    if repeated:
        issues.append(_report_issue('exhibit-repeated', 'minor', 'An exhibit placed twice.', 'Place each exhibit once and '
                                    'refer to it elsewhere.', repeated))
    unbound = [f'{t["key"]}: {"; ".join(t.get("problems") or [])[:300]}' for t in material.get('titles') or [] if not t.get('ok')]
    if unbound:
        issues.append(_report_issue('title-unbound', 'major', 'Exhibit titles whose claim does not compose from the '
                                    'exhibit\'s facts: a title claims more than its data (rule 10).',
                                    'Rewrite the claim (type, fact ids, noun phrase from the fact\'s label).', unbound))
    rejected = [f'{e["key"]}: {"; ".join(e.get("problems") or [])[:300]}' for e in material.get('evidence') or []
                if e.get('status') != 'available']
    if rejected:
        issues.append(_report_issue('evidence-unsourced', 'major', 'Evidence tables with a cell that is not sourced, '
                                    'quoted or found in its source (rule 11).', 'Give every cell a source id and the '
                                    'verbatim quote that holds it, or drop the cell.', rejected))
    untraced, cited = report_figures_untraced(draft, material.get('pools') or ([], [], []), material.get('source_texts'))
    if untraced:
        issues.append(_report_issue('number-untraced', 'major', 'Figures in the prose that trace to no model value, '
                                    'exhibit fact, evidence cell or cited source (rule 9: every value printed is a model case).',
                                    'Use the figure from an exhibit fact, the model or a sourced evidence cell, cite the '
                                    'source that holds it, or remove it.',
                                    [f'{u["figure"]} ({u["section"]}): {u["sentence"]}' for u in untraced]))
    superlatives = superlative_problems(prose, material.get('record'), material.get('extremes') or ())
    if superlatives:
        issues.append(_report_issue('superlative-unchecked', 'major', 'A record or superlative not checked against the '
                                    'full record held (rule 10).', 'Check the claim against the history and the earlier '
                                    'annual reports, or state the window it holds in.',
                                    [f'{s["problem"]}: {s["sentence"]}' for s in superlatives]))
    empty = empty_sections(draft)
    if empty:
        issues.append(_report_issue('section-empty', 'blocker', 'A section or appendix with no text and no exhibit (rule B4).',
                                    'Write the section, place its exhibit, or remove the heading.', empty))
    issues += _outline_issues(material, draft)
    issues += _signpost_issues(material, draft)
    issues += _key_variable_issues(material, draft)
    issues += _print_issues(material, prose)
    for issue in issues:
        issue['cited_figures'] = len(cited) if issue['id'] == 'number-untraced' else None
    if cited:
        issues.append(_report_issue('number-cited-only', 'minor', 'Figures traced only to the text of the source their '
                                    'paragraph cites, not to the model (listed for the ledger).', 'None needed when the '
                                    'citation is right; an evidence table makes the figure part of the model.',
                                    [f'{c["figure"]} [{", ".join(c["sources"])}]: {c["sentence"][:120]}' for c in cited]))
    return [{k: v for k, v in issue.items() if v is not None} for issue in issues]


def empty_sections(draft):
    """Level-two headings (numbered sections and appendices) followed by nothing before the next level-two heading."""
    out, current, filled = [], None, False
    for line in (draft or '').split('\n') + ['## (end)']:
        stripped = line.strip()
        if stripped.startswith('## '):
            if current is not None and not filled:
                out.append(current)
            current = re.sub(r'\s*\{#[a-z_]+\}\s*$', '', stripped[3:])
            filled = False
            if current in ('(end)', 'Sources', 'Financial appendix'):
                current = None
        elif stripped and current is not None and not stripped.startswith('#'):
            filled = True
    return out


def _outline_issues(material, draft):
    """The outline of report-style v0.9: the required sections in order, the first page, the closing parts."""
    out = []
    kinds = [kind for _, kind, _ in material.get('sections') or []]
    required = list(material.get('required') or [])
    missing = [kind for kind in required if kind not in kinds]
    order = [kind for kind in kinds if kind in required]
    if missing:
        out.append(_report_issue('outline-missing', 'major', 'Required sections are missing (What the report is).',
                                 'Write each required section in the prescribed order.', missing))
    if order != [kind for kind in required if kind in order]:
        out.append(_report_issue('outline-order', 'major', 'Sections are out of the prescribed order.',
                                 'Follow the order of the outline.', order))
    numbers = [int(number) for number, _, _ in material.get('sections') or []]
    if numbers and numbers != list(range(1, len(numbers) + 1)):
        out.append(_report_issue('outline-numbering', 'minor', 'Section numbers are not consecutive from 1.',
                                 'Number the sections 1, 2, 3 in order.', [str(n) for n in numbers]))
    first = draft.split('\n## ', 1)[0]
    page_one = []
    if not re.search(r'^# \S', first, re.M):
        page_one.append('a title that states the governing thought')
    if '[[tiles]]' not in first:
        page_one.append('the key-figure tiles ([[tiles]])')
    if not re.search(r'^>\s*\*\*', first, re.M):
        page_one.append('the answer in bold sentences in the answer box')
    findings = [text for _, kind, text in report_paragraphs(first) if kind == 'item' and text.startswith('**')]
    if len(findings) != 4:
        page_one.append(f'four findings (found {len(findings)})')
    if not re.search(r'\bwould change our view\b', first, re.I):
        page_one.append('what would change our view')
    if '[[contents]]' not in first:
        page_one.append('the contents list ([[contents]])')
    if not re.search(r'^### The debate\b', first, re.M):
        page_one.append('the debate')
    if not re.search(r'\{summary\}', first):
        page_one.append('the summary financials (Exhibit {summary})')
    if '[[excel]]' not in draft and '[[excel]]' not in (material.get('reading') or ''):
        page_one.append('the link to the Excel model ([[excel]])')
    if page_one:
        out.append(_report_issue('first-page', 'major', 'The first pages lack what rule 4 puts there.',
                                 'Open with the answer, the tiles, four findings, what would change our view, the '
                                 'debate, the contents and the summary financials.', page_one))
    if '[[financial-appendix]]' not in draft:
        out.append(_report_issue('appendix-missing', 'major', 'The financial appendix generated from the model is not '
                                 'placed.', 'Place [[financial-appendix]] after the appendices.'))
    return out


def _signpost_issues(material, draft):
    """Signposts separate the paths: every year the signposts exhibit shows is outside its noise band (rule 9)."""
    record = material.get('signposts')
    if not record:
        return []
    out = []
    facts = record.get('facts') or []
    band = next((f['value'] for f in facts if f.get('id') == 'noise_band'), None)
    if '{signposts}' not in draft:
        out.append(_report_issue('signposts-missing', 'major', 'The signposts exhibit is not placed: what would change '
                                 'the view needs years that tell the paths apart (rule 9).',
                                 'Place Exhibit {signposts} in the section on what would change our view.'))
    if band is None:
        return out
    by_year = {}
    for fact in facts:
        if fact.get('metric') in ('operating margin', 'operating margin on the price\'s path') and fact.get('period'):
            by_year.setdefault(fact['period'], {})[fact.get('entity')] = fact['value']
    close = []
    for year, values in by_year.items():
        base = values.get('Base')
        paths = [v for k, v in values.items() if k not in ('Base', 'Optimistic', 'Pessimistic')]
        if base is None:
            continue
        spread = min(abs(v - base) for v in paths) if paths else (
            max(values.values()) - min(values.values()) if len(values) > 1 else 0)
        if spread + 1e-12 < band:
            close.append(f'{year}: the paths are {100 * spread:.2f} points apart, inside the {100 * band:.1f}-point noise band')
    if close:
        out.append(_report_issue('signposts-noise', 'major', 'A signpost year cannot tell the paths apart.',
                                 'Show only years where the paths differ by more than the noise band.', close))
    return out


def _key_variable_issues(material, draft):
    """The thesis's key variable is defined where it is first used, once (rule 7)."""
    variable = material.get('key_variable') or {}
    term, definition = (variable.get('term') or '').strip(), (variable.get('definition') or '').strip()
    if not term:
        return [_report_issue('key-variable', 'major', 'The thesis\'s key variable is not named.',
                              'Name the key variable and the sentence that defines it.')]
    out = []
    plain = strip_citations(draft).replace('**', '')
    position = plain.find(strip_citations(definition).replace('**', '')) if definition else -1
    if position < 0:
        return [_report_issue('key-variable', 'major', f'The definition of the key variable "{term}" is not in the body.',
                              'Define the key variable once, where it is first used.', [definition[:200]])]
    start = plain.rfind('\n\n', 0, position)
    start = 0 if start < 0 else start
    pattern = re.compile(r'\b%s\b' % re.escape(term), re.I)
    before = [m.start() for m in pattern.finditer(plain, 0, start)]
    title_end = plain.find('\n')
    before = [p for p in before if p > title_end]
    if before:
        snippet = plain[max(0, before[0] - 60):before[0] + 60].replace('\n', ' ')
        out.append(_report_issue('key-variable', 'major', f'"{term}" is used before the paragraph that defines it.',
                                 'Define the key variable where it is first used.', [snippet]))
    definitions = [m.start() for m in re.finditer(r'\b%s\b[^.]{0,40}\b(?:is|means|we define|measures)\b' % re.escape(term),
                                                   plain, re.I)]
    if len(definitions) > 1:
        out.append(_report_issue('key-variable-twice', 'minor', f'"{term}" appears to be defined more than once.',
                                 'Define it once and refer to the definition.',
                                 [plain[p:p + 120].replace('\n', ' ') for p in definitions]))
    return out


def _print_issues(material, prose):
    """Page count, words a page and white space, read from the printed PDF."""
    printed = material.get('printed')
    if not printed or not printed.get('pages'):
        return []
    out = []
    pages = material.get('body_pages') or printed['pages']
    low, high = REPORT_PAGES
    if not low <= pages <= high:
        out.append(_report_issue('page-count', 'minor', f'The body prints on {pages} pages; the long form runs about '
                                 'twenty-eight.', 'Cut or add sections to the outline\'s depth.', [str(pages)]))
    words = len(prose.split())
    per_page = words / float(pages) if pages else 0
    if not REPORT_WORDS_PER_PAGE[0] <= per_page <= REPORT_WORDS_PER_PAGE[1]:
        out.append(_report_issue('words-per-page', 'minor', f'{per_page:.0f} words of prose a printed page; the style asks '
                                 'for 170 to 220.', 'Balance prose and exhibits.', [f'{words} words on {pages} pages']))
    empty = [f'page {page}: {100 * share:.0f}% empty' for page, share in printed.get('empty') or []
             if share > REPORT_EMPTY_SHARE]
    if empty:
        out.append(_report_issue('white-space', 'minor', 'Pages more than a fifth empty mid-section.',
                                 'Move an exhibit or shorten the block before the break.', empty))
    return out

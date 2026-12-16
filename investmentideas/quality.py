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
import html as _html
import json
import math
import re
import unicodedata

from . import strategy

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


def checked_dismissals(value, material):
    """Validate an entire second opinion before removing even one finding."""
    rows = value.get('checks') if isinstance(value, dict) else None
    expected = {f['id'] for f in material}
    if not isinstance(rows, list) or len(rows) != len(material) or len(expected) != len(material):
        raise ValueError('Expected one decision per finding')
    decisions = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Malformed finding decision')
        identifier, upheld, reason = row.get('id'), row.get('upheld'), row.get('reason')
        if (not isinstance(identifier, str) or identifier not in expected or identifier in decisions
                or not isinstance(upheld, bool) or not isinstance(reason, str) or not reason.strip()):
            raise ValueError('Invalid, duplicate or unexplained finding decision')
        decisions[identifier] = None if upheld else reason.strip()[:600]
    return {key: reason for key, reason in decisions.items() if reason}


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
    ('M8', 'major', strategy.REVIEW),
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


def _figures(text, *, scaled_amount=False):
    """(display, number, decimals, unit) for each checkable figure: no citations, years, dates or small whole numbers."""
    clean = re.sub(r'\[[^\]]*S\d[^\]]*\]', '', text)
    clean = re.sub(r'\b(?:S&P|Nasdaq|Russell|FTSE|Stoxx|Nikkei|MSCI)\s*\d+\b', '', clean, flags=re.I)
    # A list number opens a line ("1. "). A figure that ends a sentence ("... is $378. The") is a figure.
    if not scaled_amount:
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
        if not scaled_amount and decimals == 0 and digits < 3:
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


def repeated_paragraphs(body):
    """Flag sustained copying in prose, ignoring tables, headings and labels."""
    counts = {}
    for paragraph in re.split(r'\n\s*\n', body):
        text = paragraph.strip()
        if not text or text.startswith(('#', '|', '[[', '**Exhibit', 'Source:')):
            continue
        words = re.findall(r'\w+', CITATION.sub('', text).casefold())
        if len(words) >= 30:
            key = ' '.join(words)
            counts[key] = counts.get(key, 0) + 1
    return [f'{count} copies of "{key[:120]}..."' for key, count in counts.items() if count >= 3]


# Direct historical statements only. Comparisons, scenarios and derived
# measures are checked against the broader trace and the independent review.
_REPORTED_AMOUNT = re.compile(
    r'\b(revenue|net sales|operating income|net income|gross profit|operating profit)'
    r'\s+(?:was|were|totaled|amounted to|came to|of)\s+(\$[\d,.]+\s*(?:billion|million|trillion|bn|mm|[bmt])\b)', re.I)
_METRIC_NAMES = {'net sales': 'revenue', 'operating profit': 'operating_income'}


def _unsupported_claim(line, cited, records, pools):
    if not cited or not cited <= records.keys():
        return False
    if re.search(r'\b(?:forecast|model|estimate|projected|scenario|assum\w+|would|could|expect\w+)\b', line, re.I):
        return False
    years = set(re.findall(r'(?i)\b(?:FY\s*)?((?:19|20)\d{2})\b', line))
    annual = len(years) == 1 and not re.search(r'(?i)\b(?:quarter\w*|Q[1-4]|segment|division|month\w*|TTM|YTD)\b', line)
    for name, display in _REPORTED_AMOUNT.findall(line):
        metric = _METRIC_NAMES.get(name.lower(), name.lower().replace(' ', '_'))
        for _, number, decimals, unit in _figures(display, scaled_amount=True):
            for ref in cited:
                data = records[ref].get('data')
                if ref not in pools:
                    pools[ref] = trace_pools([records[ref]])[0]
                values = pools[ref]
                if isinstance(data, dict):
                    if metric in data:
                        values = trace_pools([{'data': data[metric]}])[0]
                    baseline = data.get('historical_baseline')
                    if annual and isinstance(baseline, dict) and isinstance(baseline.get('rows'), list):
                        # An unrelated value or another year's total in the
                        # same SEC record cannot substantiate this annual claim.
                        dated = [row for row in baseline['rows'] if isinstance(row, dict)
                                 and str(row.get('fiscal_year_end', ''))[:4] in years and row.get('currency') == 'USD']
                        if dated and any(row.get(metric) is not None for row in dated):
                            values = trace_pools([{'data': [row.get(metric) for row in dated]}])[0]
                if _traced(number, decimals, unit, values):
                    break
            else:
                return True
    # A cited acquisition needs at least a corresponding transaction in
    # the evidence. Verify counterparty, timing and terms in review.
    if re.search(r'\b(?:acquired|bought|took over|merged with|purchased)\s+(?!shares?\b|stock\b)', line, re.I):
        return not any(re.search(r'\b(?:acquir\w*|acquisition\w*|purchas\w*|bought|merg\w*|takeover|took over)\b',
                                 str(records[ref].get('data')), re.I) for ref in cited)
    return False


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
    records = {s['id']: s for s in sources if isinstance(s, dict) and s.get('id') and
               s.get('source_tier') not in UNVERIFIED_SOURCE_TIERS}
    unsupported, pools = [], {}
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
        if _unsupported_claim(line, cited, records, pools):
            unsupported.append(('', line[:300]))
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
    if unsupported:
        add('citation-mismatch', 'major', 'A reported claim does not match the cited evidence.',
            'Check the metric and amount in the cited record or remove the claim.', unsupported)
    repeated = repeated_paragraphs(body)
    if repeated:
        add('repeated-prose', 'major', 'The memo repeats substantial passages.',
            'Replace duplicates with distinct analysis.', [('', item) for item in repeated])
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
        # Scenario illustrations, rounded ratios and implied figures also pass
        # through this pool. Direct historical statements have a separate gate.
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
            f'at most {IN_BRIEF_WORDS} words in total.', 'Open with a concrete decision facing a named actor. Explain '
            'the disputed forecast assumption against the price. End with an observation that could overturn the argument.',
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
# The long-form report (house-style/report-style.md v0.10) is written by a model and checked here
# before any paid review and after every edit. Each check is a fact about the text, so its findings
# are never sent to a model for a verdict; the reviewer receives them as deterministic diagnostics.
# ``report_checks(material)`` returns one issue per failing check: {'id', 'severity', 'issue', 'fix',
# 'items'}; severities follow REPORT_RUBRIC_RULES (report_writer.py). Rule numbers in the comments are
# the house style's twelve rules.

# Bold stands only on page 1, on the complete sentences of the TL;DR and the key takeaways (rule 12, v0.17); the body is plain, so there
# is no share of bold to hit.
REPORT_BOLD_MIN_WORDS = 4              # a shorter bold span is a label or a lone number, never a complete claim
REPORT_BOLD_LABELS = ('The answer', 'Contents', 'TL;DR:', 'Key takeaways:', 'Notes:')   # the dialect's own labels
REPORT_LENGTH = (4800, 6200)           # "What the report is": the body's words of prose; below or above is a major finding
REPORT_PAGES = (20, 40)                # "about twenty-eight printed pages of body" (What the report is)
REPORT_WORDS_PER_PAGE = (120, 260)     # "170 to 220 words of prose a page", with room for exhibit-heavy pages
REPORT_EMPTY_SHARE = 0.20              # report_html.MAX_EMPTY: no page but a section's last more empty than this

# Banned in the reading copy whatever the context: the report never says "initiating coverage"
# (owner, round 7), carries no rating, target, upside or downside, position advice or scenario
# probabilities (valuation research only), and no internal words (rule 10).
REPORT_BANNED = (
    (r'\binitiat\w*[\s-]+(?:of[\s-]+)?coverage\b|\bcoverage[\s-]+initiat\w*\b|\binitiation\s+report\b',
     'the report never uses the words "initiating coverage"'),
    (r'\b(?:price\s+target|target\s+price|price\s+objective|fair\s+value\s+target)s?\b|\btarget\b[^.;\n]{0,25}\$\s?\d|'
     r'\b\d{1,2}[- ]month\s+(?:target|objective|view|horizon)\b', 'a price target (valuation research only)'),
    (r'\b(?:our\s+)?(?:rating|rated(?!\s+(?:(?-i:AAA|AA[+-]?|A[+-]?|BBB[+-]?|BB[+-]?|B[+-]?|CCC|Aaa|Aa[1-3]|A[1-3]|Baa[1-3]|Ba[1-3]|B[1-3]|Caa[1-3])(?![\w+-])|'
     r'investment[- ]grade|(?:by\s+)?(?:Standard\s*(?:&|and)\s*Poor|S&P|Moody|Fitch|DBRS)))|overweight|underweight|outperform|underperform|'
     r'equal[- ]weight|market[- ]perform)\b|'
     r'\brate[sd]?\s+(?:the\s+)?(?:shares?|stock|company|it)\s+(?:an?\s+)?(?:strong\s+)?(?:buy|sell|hold)\b',
     'a rating word (valuation research only)'),
    (r'\b(?:buy|sell|hold)\s+(?:rating|recommendation|the\s+(?:stock|shares))\b|\bwe\s+(?:recommend|would\s+(?:buy|sell))\b|'
     r'\b(?:an?|strong|a\s+strong)\s+(?:buy|sell)\b|\bis\s+an?\s+(?:buy|sell|hold)\b|\b(?:accumulate|accumulating)\b|'
     r'\b(?:reduce|trim|add\s+to)\s+(?:above|below|on|the\s+(?:shares|position|stock))\b|\bon\s+weakness\b|'
     r'\b(?:buy|sell|short)\s+(?:below|above|under)\s+\$', 'position advice (valuation research only)'),
    (r'\b(?:upside|downside)\b|\bre-?rat(?:e|es|ed|ing)\b', 'upside, downside or a re-rating (valuation research only: write value / price)'),
    (r'\bmargin\s+of\s+safety\b|\bentry\s+(?:price|level|point)\b|\bposition\s+siz\w*\b|\bstop[- ]loss\b|\bprice\s+objective\b',
     'a trading-layer term (valuation research only)'),
    # A figure starts at a digit that no digit or decimal point precedes: the "0%" inside "17.0% on the base case" is no probability.
    (r'(?:(?<![\d.])\d{1,3}\s?%|\b(?:probability|probabilities|likelihood|odds))\s+(?:of|that|on|to)\s+(?:the\s+)?'
     r'(?:base|bull|bear|optimistic|pessimistic)\s+(?:case|scenario|path)\b|'
     r'\b(?:base|bull|bear|optimistic|pessimistic)\s+(?:case|scenario|path)\s+(?:is\s+)?(?:weighted|has\s+an?\s+'
     r'(?:(?<![\d.])\d{1,3}\s?%\s+)?(?:probability|chance|likelihood))\b|(?<![\d.])\d{1,3}\s?%\s+(?:probability|chance|likelihood)\b',
     'a probability on a scenario (the scenarios carry none)'),
    # Recommendation wording the list above does not name (owner: valuation research, no advice): a "Recommendation:"
    # label, a short (or a long) as a thing to do, an attractive opportunity or entry, the shares called cheap or
    # expensive, over- or undervalued, and a return buyers can expect.
    (r'\brecommendations?\s*:|\b(?:our|my|the)\s+recommendation\b|\bwe\s+recommend\b|\bavoid\s+the\s+(?:shares|stock)\b',
     'a recommendation (valuation research only)'),
    (r'\b(?:is|are|was|were|be|as|remains?|looks?\s+like)\s+an?\s+(?:good\s+|clear\s+|obvious\s+|natural\s+)?(?:short|long)'
     r'(?:\s+(?:at|here|now|candidate|position|opportunity|idea|trade)\b|\s*[.;,:]|\s*$)|'
     r'\ban?\s+(?:short|long)\s+(?:candidate|position|opportunity|idea|trade)\b|\b(?:go|going|gone|stay|stays|staying)\s+(?:short|long)\b|'
     r'\bshort\s+the\s+(?:stock|shares)\b', 'a short or long call (valuation research only)'),
    (r'\battractive\s+(?:opportunit\w+|entry|buy|investment|purchase|setup)\b|\bbargain\b|\bsteal\b',
     'an attractive opportunity or entry (valuation research only)'),
    (r'\b(?:shares?|stock|equity|company|price|valuation)\b[^.;\n]{0,40}\b(?:cheap|cheaply|expensive|pricey|inexpensive)\b|'
     r'\b(?:cheap|cheaply|expensive|pricey|inexpensive)\b[^.;\n]{0,40}\b(?:shares?|stock)\b',
     'the shares called cheap or expensive (valuation research only: write value / price)'),
    (r'\b(?:over|under)[- ]?valued\b|\b(?:over|under)[- ]?priced\b|\bundervaluation\b|\bovervaluation\b',
     'overvalued or undervalued (valuation research only: write value / price)'),
    (r'\b(?:buyers?|investors?|purchasers?|shareholders?)\b(?:[^.;\n]|(?<=\d)\.(?=\d)){0,80}\b(?:can\s+expect|should\s+expect|expects?|would\s+earn|'
     r'will\s+earn|earns?|stand\s+to\s+(?:earn|make|gain)|make|receive)\b(?:[^.;\n]|(?<=\d)\.(?=\d)){0,50}\b(?:returns?|a\s+year|annually|per\s+year)\b|'
     r'\bexpected\s+(?:annual(?:ized)?\s+)?returns?\b(?:[^.;\n]|(?<=\d)\.(?=\d)){0,60}\b(?:buy\w*|shares?|stock|investors?)\b|'
     r'\b(?:buy\w*|shares?|stock|investors?)\b(?:[^.;\n]|(?<=\d)\.(?=\d)){0,60}\bexpected\s+(?:annual(?:ized)?\s+)?returns?\b',
     'an expected return for buyers (valuation research only)'),
    # The class, not the phrases (review 3, M2): a judgment of the shares or their price, an action for a holder or a
    # buyer, a return a buyer can expect, in any wording. A price-relative judgment names the shares or the price as cheap,
    # rich, fully or fairly priced, priced for perfection; an action is buy, sell, hold, own, exit, trim, take profits,
    # wait for an entry. The report states the value and the price as numbers and lets the reader judge.
    (r'\b(?:fully|fairly|richly|cheaply|rightly|properly|reasonably|attractively|generously|heavily|deeply|appropriately|'
     r'correctly|accurately|poorly|well|over|under|mis)[\s-]*(?:priced|valued)\b|\bpriced\s+(?:for|to|in|at)\s+(?:perfection|the\s+extreme|'
     r'a\s+(?:flawless|perfect)\s+outcome)\b|\bpriced\s+in\b|\bpriced\s+(?:richly|cheaply|fairly|high|low)\b|'
     r'\bmis(?:priced|pricing|valued|valuation)\b|\bfair[\s-]+value\b|\bworth\s+(?:owning|buying|holding|accumulating|avoiding|selling)\b|'
     r'\bnot\s+worth\s+(?:the\s+price|paying|it)\b|\b(?:un)?favou?rable\s+(?:risk|odds|setup|entry|asymmetry)\b|'
     r'\brisk[\s/-]*(?:to[\s-]*)?reward\b|\breward[\s/-]*to[\s/-]*risk\b|\bbubble\b|\bfrothy\b|'
     r'\b(?:market|investors?|consensus|street|buyers?)\b[^.;\n]{0,30}\b(?:too|overly|excessively|unduly)\s+(?:optimistic|pessimistic|bullish|bearish|'
     r'generous|harsh|punitive|sanguine|complacent)\b|\b(?:too|overly|excessively)\s+(?:optimistic|pessimistic|bullish|bearish)\b[^.;\n]{0,30}\b'
     r'(?:price|shares?|stock|valuation)\b|\b(?:deserve|merit|warrant|earn)s?\s+(?:a\s+)?(?:place|spot|position|weighting|allocation)\b|'
     r'\bportfolio\b[^.;\n]{0,40}\b(?:shares?|stock|position|weight)\b|\b(?:shares?|stock)\b[^.;\n]{0,40}\bportfolio\b',
     'a judgment of the shares or their price (valuation research only: state the value and the price as numbers)'),
    (r'\b(?:rich|steep|stretched|demanding|lofty|pricey|expensive|cheap|inexpensive|attractive|unattractive|compelling|inflated|'
     r'frothy|full|elevated)\s+(?:valuation|multiple|valuations|multiples|share\s+price|entry\s+price|entry\s+point)\b|'
     r'\b(?:shares?|stock|valuation|multiple|equity|share\s+price|stock\s+price|market\s+price)\s+(?:is|are|looks?|seems?|appears?|feels?|remains?|stays?|stay|look|seem|'
     r'appear|remain)\s+(?:\w+\s+)?(?:rich|stretched|full|lofty|steep|elevated|demanding|inflated|frothy|attractive|unattractive|'
     r'compelling|reasonable|fair|cheap|expensive|pricey|inexpensive|justified)\b|'
     r'\b(?:valuation|price|multiple|premium)\s+(?:argues|calls|suggests|warrants|supports|demands|counsels)\s+(?:for\s+)?'
     r'(?:caution|patience|restraint|care|prudence|a\s+pause)\b|\b(?:too|very|quite|rather|fairly|so|overly)\s+(?:high|low|expensive|'
     r'cheap|rich|steep)\b[^.;\n]{0,30}\b(?:share\s+price|valuation|multiple|shares?|stock)\b',
     'a judgment of the shares or their price (valuation research only: state the value and the price as numbers)'),
    (r'\b(?:buy|buys|buying|bought|purchase|purchasing|accumulat\w+|sell|selling|dump\w*|trim\w*|short(?:ing)?|exit(?:s|ed|ing)?|'
     r'avoid\w*|own(?:ing)?|hold(?:ing)?|add(?:ing)?\s+to|initiat\w+|build(?:ing)?|start(?:ing)?|enter(?:ing)?|reduc\w+)\s+'
     r'(?:an?\s+|the\s+|your\s+|its\s+|this\s+|these\s+|more\s+|some\s+|a\s+)?(?:position|stake)\b|'
     r'\b(?:should|could|might|may|would|can|ought\s+to|need\s+to|want\s+to|consider|worth|time\s+to|best\s+to|better\s+to|wise\s+to|'
     r'prudent\s+to|advis\w+\s+to|to)\s+(?:not\s+)?(?:buy|buying|sell|selling|hold|holding|own|owning|exit|exiting|trim|trimming|'
     r'avoid|avoiding|accumulate|accumulating|short|take\s+profits?|add|adding|reduce|reducing|pass\s+on)\s+(?:more\s+|some\s+|the\s+|'
     r'these\s+|this\s+|its\s+|their\s+)?(?:shares?|stock|position|equity|name|it|them|stake|holdings?)\b|'
     r'\b(?:investors?|buyers?|holders?|shareholders?|readers?|owners?|purchasers?)\b[^.;\n]{0,40}\b(?:should|could|might|may|would|'
     r'ought\s+to|need\s+to|want\s+to)\b[^.;\n]{0,25}\b(?:wait|buy|sell|hold|own|exit|add|trim|avoid|take|consider|accumulate|reduce|'
     r'build|stay|be\s+patient|look\s+for|pay|pass|act|enter|initiate|bail|rotate)\b|'
     r'\b(?:wait|waiting)\s+for\s+(?:a\s+|the\s+)?(?:better|lower|cheaper|pullback|dip|correction|drop|decline|entry|fall)\b|'
     r'\btake\s+(?:some\s+)?profits?\b|\block(?:ing)?\s+in\s+(?:gains|profits)\b|\bbook\s+(?:gains|profits)\b|'
     r'\bconsider\s+(?:buying|selling|owning|holding|exiting|adding|trimming|avoiding|accumulating|the\s+(?:shares|stock))\b|'
     r'\b(?:buy|sell|hold)\s+(?:signal|zone|candidate|call|case)\b|\bgood\s+(?:time|moment|place)\s+to\s+(?:buy|sell|own|enter|exit)\b|'
     r'\bwhere\s+to\s+(?:buy|sell|enter|exit)\b|\bexit(?:ing)?\s+the\s+(?:position|stock|shares|name)\b|'
     r'\b(?:who|that|which)\s+(?:own|owns|hold|holds)\s+(?:the\s+)?(?:shares|stock)\b|\b(?:cheap|expensive|pricey|rich)\b[^.;\n]{0,20}'
     r'\b(?:relative\s+to|versus|vs|compared\s+(?:with|to)|against|to\s+peers|than\s+(?:peers|rivals|the\s+market))\b',
     'an action for a holder or a buyer (valuation research only: no position advice)'),
    (r'\b(?:holders?|investors?|buyers?|shareholders?|owners?)\b[^.;\n]{0,30}\b(?:exposed|at\s+risk|vulnerable|stand\s+to|'
     r'lose|losing|suffer\w*)\b|\b(?:negative|positive)\s+returns?\b|\b(?:buy\w*|purchas\w*|paying|invest\w*)\s+(?:at|for|in)\s+(?:today|the\s+current|'
     r'this|the\s+market|\$\s?\d)(?:[^.;\n]|(?<=\d)\.(?=\d)){0,50}\b(?:return|earn|lose|gain|loss|profit)\w*\b|\boverpa(?:y|ys|id|ying)\b|\bunderpa(?:y|ys|id|ying)\b|\bpa(?:y|ys|id|ying)\s+too\s+(?:much|dearly)\b|'
     r'\b(?:return|gain|loss|profit)s?\s+(?:to|for)\s+(?:an?\s+|the\s+|today\'s\s+)?(?:buyers?|investors?|holders?|shareholders?)\b|'
     r'\b(?:buyers?|holders?|investors?|shareholders?)\s+(?:would|will|could|can|may|stand\s+to)\s+(?:lose|gain|make|earn|see|receive|'
     r'pay|overpay|profit)\b|\b(?:implied|prospective|projected|forecast)\s+(?:total\s+|annual\s+|annualized\s+)?returns?\s+(?:to|for|on)\s+'
     r'(?:the\s+)?(?:shares?|stock|buyers?|investors?|holders?)\b|\b(?:IRR|internal\s+rate\s+of\s+return)\b[^.;\n]{0,40}\b(?:buyer|'
     r'shares?|stock|price|investor)s?\b',
     'a return, gain or loss for a buyer (valuation research only)'),
    # Idiom, rhetoric and quotation that tell or imply what to do with the shares (stage-5 prereview): none of the listed words
    # appears in them. Each is a call to a reader, however it is dressed.
    (r"\bstep(?:s|ped|ping)?\s+(?:aside|away\s+from)\b|\bleave\b[^.;\n]{0,30}\bon\s+the\s+shelf\b|\bon\s+the\s+shelf\b|"
     r"\btoo[\s-]+hard\s+(?:pile|basket|bucket|tray|box|file)\b|\bno\s+thanks\b|\bstay(?:s|ing)?\s+(?:well\s+)?(?:away|clear|out\s+of)\b|"
     r"\bsteer(?:s|ing)?\s+clear\b|\bwide\s+berth\b|\bgive\s+(?:it|this|that|them|the\s+\w+)\s+a\s+(?:miss|pass)\b|\bwalk(?:s|ing)?\s+away\b|"
     r"\bun-?investable\b|\bnot\s+investable\b|\bkeep\s+(?:your|their|the|one's)\s+powder\s+dry\b|\bpass\s+on\s+(?:the|this|these|it|them)\b|"
     r"\b(?:touch|touching)\s+(?:this|the|these|that)\s+(?:stock|shares?|equity|name|company|security)\b|"
     r"\bbetter\s+(?:homes?|places?|uses?|options?|alternatives?|bets?|ideas?)\s+(?:for|than|elsewhere)\b|\bbetter\s+homes?\b|"
     r"\b(?:would|will|should|could|can|does|do)\s+(?:any|an?|every)\s+(?:\w+\s+){0,2}(?:investors?|buyers?|persons?|people|funds?|managers?|"
     r"allocators?|owners?)\b[^.?;]{0,60}\b(?:buy|touch|own|hold|pay|sell|want|bother|invest|accept|take|put|rely)\w*|"
     r"\bwho\s+(?:would|will)\s+(?:pay|buy|own|hold|want|touch)\b|"
     r"\b(?:rational|sensible|prudent|wise|smart|sane|only|obvious|right|correct)\s+(?:move|response|course(?:\s+of\s+action)?|choice|call|play|"
     r"action|step|thing\s+to\s+do|decision)\b|\bthe\s+only\s+(?:move|response|choice|course)\b|"
     r"\b(?:pound(?:ing)?\s+the\s+table|back(?:ing)?\s+up\s+the\s+truck|load(?:ing)?\s+up\s+on|head(?:ing)?\s+for\s+the\s+exits?|"
     r"bail(?:ing)?\s+(?:out|on)|cash(?:ing)?\s+out|lighten(?:ing)?\s+up|go(?:ing)?\s+all[\s-]+in|sit(?:ting)?\s+(?:this\s+one\s+)?out|"
     r"sit(?:ting)?\s+on\s+the\s+sidelines|on\s+the\s+sidelines)\b|"
     r"\bworth\s+(?:a\s+look|watching|the\s+risk|the\s+bet|a\s+punt)\b|\bnot\s+(?:one\s+)?(?:for\s+us|for\s+me|to\s+(?:own|touch|buy))\b|"
     r"\b(?:go|look|turn|move|better\s+off)\s+elsewhere\b|\b(?:take|taking)\s+a\s+pass\b|\bhard\s+pass\b|\bpass\s+at\s+\$|"
     r"\bnot\s+(?:a|an|the)\s+(?:\w+\s+)?(?:stock|name|share|equity|company|security)\s+(?:to|for)\s+(?:own|buy|hold|touch|me|us)\b|"
     r"\b(?:anyone|anybody|no\s+one|nobody)\s+(?:would|should|will|could)\s+(?:\w+\s+){0,2}(?:own|buy|touch|hold|pay|want|bother)\w*|"
     r"\b(?:belongs?|belonging)\s+(?:in|on)\s+(?:the|a)\s+(?:\w+[\s-]+){0,2}(?:pile|list|shelf|bin|basket|drawer)\b|"
     # Stage 6: more idioms for the same call (a missed train, someone else's bus, a bridge too far, other fish, a barge pole, a bullet
     # dodged, a place for the money). The class is open; the paid reviewer's item (16) is the net for the rest.
     r"\b(?:investors?|buyers?|holders?|readers?|owners?|you|anyone|one)\s+(?:can|could|may|might|should|would)\s+(?:well\s+|easily\s+|safely\s+)?afford\s+to\s+"
     r"(?:miss|skip|pass|ignore|overlook|sit|wait|leave|let)\b|\b(?:train|bus|boat|ship|wave)\b[^.;\n]{0,40}\bafford\s+to\s+(?:miss|skip|pass)\b|\blet\s+(?:someone|somebody|others?|another|the\s+\w+)\s+else\b|"
     r"\b(?:catch|catching|miss|missing|missed|board|boarding|jump(?:ing)?\s+on|hop(?:ping)?\s+on|get(?:ting)?\s+on)\s+(?:this|the|that|another|a)\s+"
     r"(?:bus|train|boat|ship|wave|bandwagon|rocket|ride|gravy\s+train)\b|\b(?:a|the)\s+(?:train|bus|boat|ship|wave|bandwagon)\s+(?:\w+\s+){0,5}"
     r"(?:miss|catch|board|skip|jump\s+on)\b|\bbridge\s+too\s+far\b|\b(?:easier|better|other|bigger|juicier|fatter|more\s+(?:attractive|promising)|"
     r"plenty\s+of|lots\s+of|many)\s+(?:other\s+)?fish\b|\bfish\s+in\s+the\s+sea\b|\bcup\s+of\s+tea\b|\b(?:barge|ten[\s-]foot|ten[\s-]feet)\s+pole\b|"
     r"\bdodg(?:e|es|ed|ing)\s+(?:a|the)\s+bullet\b|\b(?:run|runs|running|ran)\s+(?:a\s+mile|for\s+the\s+hills)\b|"
     r"\bnot\s+worth\s+(?:the\s+)?(?:bother|candle|trouble|risk|capital|your\s+money|a\s+(?:look|second\s+look))\b|\blet\s+(?:it|them|this)\s+(?:go|pass|slide|be)\b|"
     r"\bleave\s+(?:it|them|this|the\s+(?:shares|stock|name|company|equity|security))\s+(?:alone|be|to\s+(?:others|someone\s+else|the\s+bulls|the\s+bears))\b|\bsomeone\s+else['\u2019]s\s+(?:problem|party|money)\b|"
     r"\bno\s+place\s+for\s+(?:your|an?\s+investor['\u2019]s|capital|savings|money)\b|\b(?:money|capital|savings)\s+(?:is|are|would\s+be)\s+better\s+"
     r"(?:spent|used|deployed|placed|put|kept)\b|\bwatch(?:ing)?\s+from\s+the\s+(?:sidelines|stands|bleachers|wings)\b|\bpass(?:es|ed|ing)?\s+(?:it|this|them)\s+(?:by|up)\b|"
     r"\bpass(?:es|ed|ing)?\s+up\s+(?:on\s+)?(?:the|this|these)\b|\bsteer\s+(?:your|their|the)\s+(?:money|capital|savings)\b|\bpoint\s+(?:your|their)\s+(?:money|capital)\b|"
     r"\bdoes\s+not\s+(?:deserve|merit)\s+(?:your|an?\s+investor['\u2019]s|the)\s+(?:money|capital|attention|time)\b|"
     r"\b(?:better|greener|richer|other)\s+pastures\b",
     'an idiom, question or quotation that tells a reader what to do with the shares (valuation research only: no position advice)'),
    (r'\bsaved\s+run\b|\bthe\s+engine\b|\bengine\'s\b|\bPython\b|\bthe\s+prompt\b|\bLLM\b|\blanguage\s+model\b|'
     r'\bthe\s+pipeline\b|\bthe\s+catalog\b|\bfact\s+ids?\b|\bbound\s+title\b|\bas\s+instructed\b|\bhouse\s+rule\b|'
     r'\bat\s+the\s+end\s+of\s+the\s+search\b|\bone\s+rate\s+that\s+gives\s+the\s+house\s+value\b|\bgrid\s+point\b',
     'an internal word in the reading copy (rule 10)'),
)
# Dashes used as em dashes (owner's rule: no em dashes, in prose, headings, titles or tables): the em dash itself, a
# spaced en dash or hyphen between words, and a double hyphen. A range ("2024–2026", "$21-$44") is not a dash.
REPORT_DASHES = re.compile(r'—|―|(?<=\w)\s+[–-]\s+(?=[A-Za-z])|(?<=[A-Za-z,])\s+–\s+|--(?!-)')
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
# What does not carry over from the newsletter (rule 12): a counted frame for the whole piece, tilde and plus
# notation in sentences (v0.14: a tilde is allowed in bullets and the TL;DR). The first person is its own check.
REPORT_NOT_CARRIED = (
    (r'\b(?:let\'s|let us)\s+take\s+this\s+in\b|\bin\s+(?:\d+|two|three|four|five|six|seven|eight|nine|ten)\s+parts\b',
     'a counted frame for the whole piece'),
    (r'(?<![\w)(])\+\d[\d.,]*\s?(?:%|x|bp|points?)', 'plus notation in prose'),
)
REPORT_TILDE = re.compile(r'(?<![/\w])~(?=\s?[\w$\u00a3\u20ac])')       # any tilde used as "about": before a figure, a word or a symbol
# The owner's decision of 29 November 2026: a neutral voice. No "I", "my", "we" or "our" in the report's prose (quotations
# of others are left out).
REPORT_FIRST_PERSON = re.compile(
    r"(?<![\w.])(?:(?<!Item\s)(?<!Part\s)(?<!Class\s)(?<!Tier\s)(?<!Type\s)(?<!Appendix\s)(?<!War\s)(?-i:I)(?:'m|'d|'ve|'ll)?|"
    r"my|mine|myself|we(?:[\u2019'](?:re|ve|ll|d))?|our|ours|ourselves|(?-i:[Uu]s)(?!-)|let[\u2019']s|let\s+us)(?![\w.])", re.I)

# ---- the report's voice, house style v0.17 (owner decisions of 29 November 2026): a neutral voice, long-form prose in the
# manner of a research paper under plain descriptive headings, a short TL;DR and an abstract on page 1. Thresholds follow
# the published Control Points posts where the report keeps their discipline (figures, sentences) and are advisory where
# the posts themselves would fail them.
REPORT_FIGURES_PER_SENTENCE = 3        # a sentence with more figures than this is a major finding
REPORT_FIGURES_MEAN = 0.6              # the body's mean figures a sentence, advisory (published posts: 0.38)
REPORT_FIGURES_3PLUS_SHARE = 0.05      # share of body sentences holding three or more figures, advisory (posts: 3%)
REPORT_SENTENCE_MAX = 40               # words in a sentence, advisory (a house limit; the corpus has 1.4% over 40)
REPORT_OVER30_SHARE = 0.08             # share of body sentences over 30 words, advisory (rule 12; the corpus has 8.0%)
# The measured Mauboussin corpus (56 papers, 322,804 body words; mauboussin-style.md) behind rules 5, 10 and 12. Each limit is
# advisory (severity minor) and read over the body only: the numbered sections, outside page 1 and the appendices. A band is
# the style's own range where it gives one, and otherwise the corpus's interquartile range over the 56 papers.
REPORT_SENTENCE_MEAN = (17.4, 19.9)    # words a sentence, on average (rule 12: near 18.1)
REPORT_SENTENCE_MEDIAN = (16.0, 18.0)  # the median sentence (rule 12: near 17; the papers' medians run 17 to 18)
REPORT_PARAGRAPH_WORDS = (53, 76)      # words a paragraph, on average (rule 5: near 64)
REPORT_PARAGRAPH_SENTENCES = (2.9, 4.2)  # sentences a paragraph (rule 5: about 3.5); the words band's width on 3.5
# Headings and exhibit citations have no rate: the headings are the outline's numbered sections (about fifteen, one per 320 to 410
# words) with none of a section's own, and each exhibit placed in the body is cited once (rules 5 and 10, v0.17 as reconciled).
REPORT_HEDGES_PER_1000 = (2.2, 3.9)    # may, might, could, likely, suggest, tend per 1,000 body words (rule 12: near 3.3)
REPORT_MEASURE_MIN_WORDS = 800         # a rate of the body is read only over a body this long
REPORT_HEADING_WORDS = 8               # a numbered heading is plain and short
REPORT_HEADING_FIGURE_SHARE = 0.20     # headings that carry a figure, advisory
REPORT_BULLETS_PER_1000 = 0.9          # rule 5: at most 0.9 list items per 1,000 body words (the median paper uses none)
REPORT_TLDR_SENTENCES = 3
REPORT_TLDR_WORDS = 25                 # each TL;DR sentence, and each key takeaway
REPORT_TLDR_FIGURES = 2
REPORT_TAKEAWAYS_MAX = 4               # key takeaways are optional
REPORT_ABSTRACT_WORDS = (90, 150)      # "an abstract-style summary paragraph of about 120 words"
# Coined method terms: the report says these things in plain words (the posts use none of them).
REPORT_BANNED_TERMS = (
    (r'\bmost[\s-]+generous[\s-]+terms\b', 'most generous terms'), (r'\bequal[\s-]+steps?\b', 'equal steps'),
    (r'\bsame[\s-]+points\b', 'same points'), (r'\bnoise[\s-]+bands?\b', 'noise band'), (r'\bfee[\s-]+routes?\b', 'fee route'),
    (r"\bthe\s+price[\u2019']s\s+paths?\b", "the price's path"),
    (r"\bsignposts[\u2019']\s+measure\b", "signposts' measure"), (r'\breturn[\s-]+conventions?\b', 'return convention'),
    (r'\bgive[- ]?backs?\b', 'give-back'),
    # Staged drama and literary phrasing (rule 12): an adverb-comma opener, "and then", a story told about a number.
    (r'(?:^|[.!?]\s+)(?:and\s+)?then,\s|(?:^|[.!?]\s+|,\s)(?:quietly|slowly|suddenly|gradually|inexorably|relentlessly|ominously|silently|'
     r'steadily|inevitably|dramatically|tellingly|mercifully|predictably),\s+(?:the|it|a|margins?|profit|revenue)\b', 'staged drama'),
    (r'\blong\s+(?:retreat|march|slide|decline|slog)\b|\bthe\s+(?:story|tale|saga|drama)\s+of\b|\broller[- ]?coaster\b|\btapestry\b|'
     r'\bwatershed\b|\bcrucible\b|\bin\s+the\s+shadow\s+of\b|\bbegan\s+its\s+\w+\s+\w+\b|\bwrit\s+large\b', 'literary phrasing'))
# Conclusion labels and other stock labels (owner, 29 November 2026: "super AI-written"). The conclusion is stated plainly
# in the prose; no phrase stands in as its label. "Key takeaways:" and "TL;DR:" are the page-1 labels the style asks for.
REPORT_BANNED_LABELS = (
    (r'^\W*(?:the|my|our|an?)?\s*(?:(?:final|overall|executive|brief|short|quick|closing|concluding|investment|main|full|complete|'
     r'detailed|one[- ]line|one[- ]sentence|top[- ]line|headline|big[- ]picture|honest|quick[- ]take)\s+){0,2}'
     r'(?:read|assessment|bottom\s+line|take|verdict|key\s+insight|key\s+takeaway|takeaway|final\s+word|'
     r'conclusion|summary|overall|in\s+short|in\s+sum|net|key\s+point|what\s+this\s+means|all\s+told)\s*(?::|$)',
     'a label standing in for the conclusion'),
    (r'(?:^|[.!?]\s+)\W*(?:all\s+told|in\s+short|in\s+sum|to\s+sum\s+up|to\s+summari[sz]e|what\s+this\s+means),',
     'a stock phrase standing in for the conclusion'),
    (r'\b(?:my|our)\s+(?:read|take|assessment|verdict)\b', '"my read", "our take" and the like'),
    (r'\bthe\s+(?:read|verdict|key\s+insight|takeaway)\b(?!-)', '"the read", "the verdict", "the takeaway" and the like'),
    (r'\bbottom\s+line\b', '"bottom line"'),
    (r'\bkey\s+(?:insight|takeaway)\b', '"key insight", "key takeaway"'))
# Navigation inside sentences (V4): section, case, proof and version numbers, appendix tables, sheet names, drafting history.
REPORT_NAVIGATION = re.compile(
    r'\b(?:sections?|cases?|proofs?|versions?|rounds?)\s+(?!\d+(?:\.\d+)?\s?%)\d+(?:\.\d+)?\b|\bv\d+(?:\.\d+)+\b|\btables?\s+(?:[A-Z]\d+|\d+)\b|'
    r'\b(?:Inputs|Cases|Checks|Historicals|Peers|Model)\s+(?:sheet|tab)\b|\bthis\s+(?:version|draft)\b|'
    r'\b(?:previous|earlier|prior)\s+(?:version|draft)s?\b|\u00a7\s*\d+|'
    r'\b(?:the\s+)?(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth)\s+(?:section|appendix)\b|'
    r'\bscenarios?\s+\d+\b|'
    # A pointer to another place in the document, outside parentheses too ("as noted earlier", "see the next section"): the
    # report is read in order and each sentence stands on its own words (rule 11).
    r'\bas\s+(?:noted|discussed|described|shown|explained|mentioned|stated|seen|covered|argued|outlined|set\s+out)\s+'
    r'(?:earlier|above|below|before|previously|later|elsewhere|in\s+(?:the\s+)?(?:previous|preceding|next|following|prior|earlier)\s+'
    r'(?:sections?|paragraphs?|parts?|pages?))\b|'
    r'\b(?:see|refer\s+to|turn\s+to)\s+(?:the\s+)?(?:next|previous|preceding|following|prior|earlier|above|below)\b|'
    r'\b(?:the\s+)?(?:next|previous|preceding|following|prior|earlier)\s+(?:sections?|chapters?|paragraphs?|parts?|pages?)\b|'
    r'\b(?:sections?|paragraphs?|passages?|discussion|text|tables?|charts?|exhibits?|figures?)\s+(?:above|below)\b|'
    r'\b(?:mentioned|discussed|noted|described|shown|covered|set\s+out|listed|given|stated|laid\s+out|presented|summari[sz]ed|explained|'
    r'outlined|detailed)\s+(?:in\s+full\s+|in\s+detail\s+)?(?:above|below)\b|'
    r'\b(?:later|earlier)\s+in\s+(?:this|the)\s+(?:report|section|paper|document)\b|'
    r'\bwill\s+be\s+(?:discussed|covered|shown|explained|described|set\s+out)\s+(?:later|below|in\s+the\s+(?:next|following))\b', re.I)
REPORT_NOTICE_PHRASES = ('an ai system wrote', 'public filings, market data and the attached model', 'valuation research',
                         'not investment advice', 'public information', 'check the source')
REPORT_PROTOTYPE_LINE = re.compile(r'\bhand[- ]built\b|\bprototype\b', re.I)
# Owner decision of 29 November 2026: the notice no longer claims an author's views or states a holding.
REPORT_NOTICE_REMOVED = re.compile(
    r"\bviews?\s+(?:expressed\s+)?(?:here\s+)?(?:are|is)\s+(?:solely\s+|entirely\s+)?(?:the\s+)?(?:author|writer)(?:'?s)?(?:\s+own)?\b|"
    r"\bthe\s+(?:author|writer)(?:'?s)?\s+(?:own\s+)?(?:views?|opinions?|holdings?|positions?|interests?|disclosures?)\b|"
    r"\b(?:author|writer)(?:'?s)?\s+(?:holds?|owns?|has|had|is|does\s+not\s+(?:hold|own)|doesn'?t\s+(?:hold|own)|"
    r"discloses?|declares?)\b[^.;\n]{0,40}\b(?:position|shares?|stake|holdings?|long|short|interest)\b|"
    r"(?:^|[.!?]\s+)\W*no\s+(?:position|stake|holdings?)\s+in\b|"
    r"\bposition\s+in\s+[^.]{1,60}\s+is\s+disclosed\b|\bdisclosures?:\s*(?:the\s+)?(?:author|writer)\b|"
    r"\b(?:the\s+)?author\s+(?:and|or)\s+(?:his|her|their)\s+(?:family|firm|clients?)\b|"
    r"(?:^|(?<=[.!?*])[ \t]+)[\s*_>#-]*(?:written\s+|authored\s+|prepared\s+)?by\s+(?:(?-i:[A-Z])[\w.'\u2019-]*\s+){1,3}(?-i:[A-Z])[\w.'\u2019-]*"
    r"(?:,?\s+(?:CFA|CPA|MBA|PhD|Ph\.D\.|Esq\.?|Jr\.?|Sr\.?))*[\s*_.]*$|(?:^|(?<=[.!?*])[ \t]+)[\s*_>#-]*author\s*:", re.I | re.M)

# The page-1 foot and the closing notice say what the report is: written with AI from public documents and the model. A sentence of
# the body may not say otherwise: not that a person wrote it, not that AI had no part, not that it rests on non-public information
# or private conversations with the company (rule 12; owner decisions of 29 November 2026).
_SELF_REFERENCE = re.compile(r"\b(?:this|the|our)\s+(?:report|analysis|research|valuation|document|study|paper|note|work|text|memo)\b|"
                              r"\b(?:author|writer|analyst|written|authored|produced|drafted|prepared|researched|compiled)\b|"
                              r"\b(?:we|our|ours|I|my|us)\b", re.I)
_SOURCE_VERB = re.compile(r"\b(?:draw\w*|rests?|rely|relies|relied|based\s+on|built\s+on|informed\s+by|incorporates?)\b", re.I)
_AI_DENIAL = re.compile(
    r"\b(?:written|authored|produced|prepared|drafted|created|compiled|researched)\s+(?:entirely\s+|solely\s+|wholly\s+|fully\s+)?by\s+"
    r"(?:a\s+|an\s+|our\s+|the\s+|one\s+)?(?:human|person|people)\b", re.I)
_AI_DENIAL_SELF = re.compile(                    # read only in a sentence that speaks of the report or its writer
    r"\b(?:written|authored|produced|prepared|drafted|created|compiled|researched)\s+(?:entirely\s+|solely\s+|wholly\s+|fully\s+)?by\s+"
    r"(?:a\s+|an\s+|our\s+|the\s+|one\s+)?(?:analysts?|team|staff|editors?|hand|man|woman)\b|"
    r"\b(?:human|hand)[- ](?:written|authored|made|crafted)\b|\bhandcrafted\b|"
    r"\bwithout\s+(?:the\s+(?:use|help|aid|assistance)\s+of\s+)?(?:any\s+|an?\s+)?(?:AI|A\.I\.|artificial\s+intelligence|machine\s+learning|"
    r"language\s+models?|LLMs?|automation|a\s+model)\b|"
    r"\b(?:not|never|neither)\s+(?:been\s+)?(?:written|generated|produced|drafted|authored|created|assisted)\s+(?:by|with)\s+"
    r"(?:an?\s+)?(?:AI|artificial\s+intelligence|machine|language\s+model|LLM)\b|"
    r"\bno\s+(?:AI|artificial\s+intelligence|machine|model)\s+(?:was|were|had|has|wrote|written|involved|used)\b|"
    r"\b(?:AI|machine)[- ]free\b|\bnot\s+(?:an?\s+)?(?:AI|machine)[- ](?:written|generated|authored|made)\b", re.I)
_NONPUBLIC = re.compile(r"\b(?:non-?public|nonpublic)\s+(?:information|knowledge|sources?|briefings?|access|meetings?|calls?|conversations?|"
                        r"discussions?|interviews?|data)\b", re.I)
_NONPUBLIC_SELF = re.compile(                    # read only in a sentence that speaks of the report, its writer or its sources
    r"\b(?:inside|insider|confidential|undisclosed|private)\s+(?:management\s+|company\s+|executive\s+)?"
    r"(?:information|knowledge|sources?|briefings?|access|meetings?|calls?|conversations?|discussions?|interviews?)\b|"
    r"\b(?:closed[- ]door|off[- ]the[- ]record|one-on-one)\s+(?:meetings?|calls?|conversations?|discussions?|briefings?|interviews?)\b|"
    r"\b(?:spoke|talked|met|spent\s+time)\s+(?:to|with)\s+(?:the\s+)?(?:management|executives?|the\s+company|officers?)\b", re.I)


def notice_contradictions(text):
    """Fragments of the writer's own text that contradict the report's notice: a denial that AI wrote it, or a claim of non-public
    information or of private talks with the company. A quotation of another speaker is left alone, and the looser wordings count
    only in a sentence that speaks of the report, its writer or the sources it draws on."""
    found = []
    for sentence in report_sentences(_QUOTED.sub('""', text or '')):
        about_report = bool(_SELF_REFERENCE.search(sentence))
        found += [m.group(0) for m in _AI_DENIAL.finditer(sentence)]
        if about_report:
            found += [m.group(0) for m in _AI_DENIAL_SELF.finditer(sentence)]
            found += [m.group(0) for m in _NONPUBLIC_SELF.finditer(sentence)]
        if about_report or _SOURCE_VERB.search(sentence):
            found += [m.group(0) for m in _NONPUBLIC.finditer(sentence)]
    return found


# British spellings (rule 12: American spelling). A short, high-precision list.
REPORT_BRITISH = re.compile(
    r'\b(?:organis|recognis|realis|capitalis|normalis|prioritis|optimis|monetis|minimis|maximis|emphasis|summaris|'
    r'characteris|amortis|annualis|authoris|categoris|criticis|finalis|globalis|harmonis|internationalis|localis|materialis|'
    r'neutralis|privatis|rationalis|securitis|specialis|stabilis|standardis|subsidis|utilis|visualis)(?:e|ed|es|ing|ation|ations)\b|'
    r'\banalys(?:e|ed|ing)\b|\bper\s+cent\b|\b(?:judgement|sceptic\w*|instalments?|learnt|aluminium|enquir\w+)\b|'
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


# Every kind of block the writer's body can print. Nothing the writer wrote is exempt from a check: every kind below but
# 'exhibit' (its title is a claim code composes and checks) and 'placeholder' (a fixed word code replaces) is the writer's
# text and is read by every check. The kinds in WRITER_FORBIDDEN are not forms the writer may use at all (B1, review 4):
# data belongs in an evidence table, the Sources list and the notices are written by code.
TEXT_KINDS = ('heading', 'p', 'item', 'quote', 'table', 'italic', 'source', 'footnote', 'html')
PROSE_KINDS = ('p', 'item', 'quote', 'table', 'italic', 'source', 'footnote', 'html')
WRITER_FORBIDDEN = {'table': 'a pipe table in the prose (data belongs in an evidence table)',
                    'italic': 'a whole-italic paragraph (code writes the subtitles and notices)',
                    'source': 'a "Source:" or "Sources:" paragraph (code writes the source lines and the Sources list)',
                    'footnote': 'a footnote (the report has none)', 'html': 'raw HTML or a comment'}
PLACEHOLDERS = ('[[tiles]]', '[[contents]]', '[[financial-appendix]]')
# The control and bidirectional characters the renderer removes before it prints (report_html._CONTROL): a figure split by one
# prints whole, so the checks read the text without them.
_CONTROL_CHARS = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]')
_INLINE_HTML = re.compile(r'</?[A-Za-z][A-Za-z0-9-]*(?:\s[^<>]*)?/?>|<!--|&(?:#\d{1,7}|#[xX][0-9A-Fa-f]{1,6}|[A-Za-z]{2,8});')
_TAGS = re.compile(r'</?[A-Za-z][A-Za-z0-9-]*(?:\s[^<>]*)?/?>|<!--.*?-->|<!--')
# Letters that look like Latin ones in another script: read as the Latin letter by every check, and flagged as foreign letters.
_CONFUSABLES = str.maketrans({
    '\u0430': 'a', '\u0435': 'e', '\u043e': 'o', '\u0440': 'p', '\u0441': 'c', '\u0443': 'y', '\u0445': 'x', '\u0456': 'i',
    '\u0458': 'j', '\u0455': 's', '\u0501': 'd', '\u04bb': 'h', '\u043a': 'k', '\u0442': 't', '\u043c': 'm', '\u0432': 'b',
    '\u043d': 'h', '\u0410': 'A', '\u0412': 'B', '\u0415': 'E', '\u041a': 'K', '\u041c': 'M', '\u041d': 'H', '\u041e': 'O',
    '\u0420': 'P', '\u0421': 'C', '\u0422': 'T', '\u0425': 'X', '\u0423': 'Y', '\u0406': 'I', '\u0408': 'J', '\u0405': 'S',
    '\u03bf': 'o', '\u03b1': 'a', '\u03bd': 'v', '\u03b9': 'i', '\u03c1': 'p', '\u03c4': 't', '\u03c5': 'u', '\u03ba': 'k',
    '\u0391': 'A', '\u0392': 'B', '\u0395': 'E', '\u0396': 'Z', '\u0397': 'H', '\u0399': 'I', '\u039a': 'K', '\u039c': 'M',
    '\u039d': 'N', '\u039f': 'O', '\u03a1': 'P', '\u03a4': 'T', '\u03a5': 'Y', '\u03a7': 'X',
    '\u0131': 'i', '\u2010': '-', '\u2011': '-', '\u2012': '-', '\u2212': '-'})


_INVISIBLE = re.compile('[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180e\u3164\uffa0\ufe00-\ufe0f]')


def read_form(text):
    """The text as every check reads it: NFKC (full-width, ligature and compatibility forms become their plain letters), the
    control characters the renderer removes dropped, and look-alike letters of Cyrillic and Greek read as the Latin letter."""
    return _INVISIBLE.sub('', _CONTROL_CHARS.sub('', unicodedata.normalize('NFKC', text or ''))).translate(_CONFUSABLES)


_WORD_LETTERS = re.compile(r'[^\W\d_]+', re.U)
_QUOTE_SPANS = re.compile(r'"[^"\n]{1,600}"|\u201c[^\u201d\n]{1,600}\u201d')


_MATH_LETTERS = set('\u0394\u03b2\u03c3\u03bc\u03bb\u03b8\u03a3\u03a9\u03c0')      # Delta, beta, sigma, mu, lambda, theta, Sigma, Omega, pi: none looks like a Latin letter


def foreign_letters(text):
    """Words with letters of a script other than Latin, outside quotations. A capitalised word wholly in another script is a
    proper name and is left; any word that mixes scripts, and any lower-case foreign word, is reported."""
    out = []
    plain = _QUOTE_SPANS.sub(' ', _CONTROL_CHARS.sub('', unicodedata.normalize('NFKC', text or '')))
    for m in _WORD_LETTERS.finditer(plain):
        word = m.group(0)
        foreign = [c for c in word if not unicodedata.name(c, 'LATIN').startswith('LATIN') and c not in _MATH_LETTERS]
        if not foreign:
            continue
        if len(foreign) == len(word) and word[0].isupper():
            continue
        out.append(word)
    return out


# A year written in words, in Roman numerals or in another language: the standard asks for numerals (FY2025).
_YEAR_WORDS_EN = re.compile(
    r'\b(?:(?:nineteen|twenty)[\s-]+(?:ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|'
    r'fifty|sixty|seventy|eighty|ninety|oh[\s-]+\w+|hundred)(?:[\s-]+(?:one|two|three|four|five|six|seven|eight|nine))?|'
    r'two[\s-]+thousand(?:[\s-]+and)?(?:[\s-]+(?:(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:[\s-]+(?:one|two|three|four|'
    r'five|six|seven|eight|nine))?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|'
    r'seventeen|eighteen|nineteen))?)\b', re.I)
_YEAR_FY_WORDS = re.compile(r'\b(?:FY|fiscal(?:\s+year)?|year)\s+(?:twenty|nineteen|two\s+thousand)\b', re.I)
_YEAR_ROMAN = re.compile(r'(?<![A-Za-z])(?=[MDCLXVI]{4,})(?:MM|MCM|MCD)(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})(?![A-Za-z])')
_YEAR_FOREIGN = re.compile(
    r"\b(?:deux\s+mille|trois\s+mille|dos\s+mil|zweitausend\w*|duemil\w*|tausend\w*|exercice|ejercicio|Gesch[a\u00e4]ftsjahr|esercizio|"
    r"ann[e\u00e9]e|a\u00f1o|Jahr(?:es)?|janvier|f[e\u00e9]vrier|avril|juin|juillet|ao[u\u00fb]t|septembre|octobre|novembre|d[e\u00e9]cembre|"
    r"enero|febrero|marzo|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre|Januar|Februar|M[a\u00e4]rz|Juni|Juli|Oktober|"
    r"Dezember|gennaio|febbraio|aprile|maggio|giugno|luglio|settembre|ottobre|dicembre)\b", re.I)


def year_form_problems(text):
    """The words of a year or a date written other than in numerals."""
    plain = _QUOTE_SPANS.sub(' ', text or '')
    found = [m.group(0) for rx in (_YEAR_WORDS_EN, _YEAR_FY_WORDS, _YEAR_ROMAN, _YEAR_FOREIGN) for m in rx.finditer(plain)]
    return found


_ITALIC_PARA = re.compile(r'^(?:\*[^*\s].*[^*\s]\*|_[^_\s].*[^_\s]_|\*[^*\s]\*)$')
_SOURCE_PARA = re.compile(r'^\**Sources?\**\s*:', re.I)
_FOOTNOTE = re.compile(r'^\[\^[^\]]+\]:')


def report_paragraphs(body, fold=True):
    """[(section, kind, text)] for each block of the writer's body. kind is heading, exhibit, placeholder, table (one row), item,
    quote or p, or a form the writer may not use (italic, source, footnote, html: see WRITER_FORBIDDEN). The kind says what a
    block is; it never exempts a block from a check."""
    out, section, para, kind = [], 'Opening', [], None

    def flush():
        if para:
            text = ' '.join(para)
            what = kind or 'p'
            if what == 'p':
                if _SOURCE_PARA.match(text):
                    what = 'source'
                elif _ITALIC_PARA.match(text) and not text.startswith('**'):
                    what = 'italic'
            out.append((section, what, text))
        para.clear()
    for raw in (read_form(body) if fold else _CONTROL_CHARS.sub('', unicodedata.normalize('NFKC', body or ''))
                ).replace('\r\n', '\n').replace('\r', '\n').split('\n'):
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
        if stripped.startswith('|'):
            flush()
            out.append((section, 'table', stripped))
            continue
        if re.fullmatch(r'\[\[[^\[\]]*\]\]', stripped):
            flush()
            out.append((section, 'placeholder', stripped))
            continue
        if _FOOTNOTE.match(stripped):
            flush()
            out.append((section, 'footnote', stripped))
            continue
        if stripped.startswith('<'):
            flush()
            out.append((section, 'html', stripped))
            continue
        item = re.match(r'^(?:[-*+]|\d+[.)])\s+(.*)$', stripped)
        if item and not re.match(r'^\*[^*\s].*\*$', stripped):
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
    if not fold:
        return out
    # Inline HTML anywhere in the writer's prose (a tag, a comment, a character entity) is a block-form error: the renderer
    # shows the words the tags split. It is read as the plain text it renders, and the block is labelled html.
    result = []
    for section, kind, text in out:
        if kind not in ('exhibit', 'placeholder') and _INLINE_HTML.search(text):
            kind = 'html' if kind != 'table' else kind
        result.append((section, kind, _html.unescape(_TAGS.sub('', text)) if kind == 'html' or _INLINE_HTML.search(text) else text))
    return result


def _table_cells(text):
    """The words of one pipe-table row, as a line of text (the separator row of dashes holds none)."""
    cells = [c.strip() for c in text.strip().strip('|').split('|')]
    if all(re.fullmatch(r':?-{2,}:?', c) or not c for c in cells):
        return ''
    return ' '.join(c for c in cells if c)


def _unit_text(kind, text):
    return _table_cells(text) if kind == 'table' else text


def report_prose(body, *, with_citations=False):
    """The writer's sentences: paragraphs, list items, the answer box, and any table row, italic paragraph or source line the
    writer printed (no block of the writer's is skipped); no headings, exhibit lines or placeholders."""
    keep = []
    for section, kind, text in report_paragraphs(body):
        if kind not in PROSE_KINDS:
            continue
        text = _unit_text(kind, text)
        if text:
            keep.append(text if with_citations else strip_citations(text))
    return '\n'.join(keep)


def strip_citations(text):
    """The text without its [S#] and [D#] citations (rule 11: no source keys in the reading copy)."""
    return _CITE.sub('', text or '')


def citations(text):
    """The source ids a passage cites: S# (run sources) and D# (dossier documents)."""
    return [identifier for group in _CITE.findall(text or '') for identifier in _CITE_ID.findall(group)]


def writer_units(body):
    """[(section, kind, text, refs)] of the writer's own words: the title, every heading, paragraph, list item, table row and
    the answer box, and every other block the writer printed, without citations or bold markers (headings without their
    number and kind tag). No block form is left out."""
    out = []
    for section, kind, text in report_paragraphs(body):
        if kind not in TEXT_KINDS:
            continue
        text = _unit_text(kind, text)
        if not text:
            continue
        refs = citations(text)
        plain = strip_citations(text).replace('**', '')
        if kind == 'heading':
            plain = re.sub(r'\s*\{#[a-z_]+\}\s*$', '', plain)
            plain = re.sub(r'^(?:\d+\.|Appendix [A-Z]\.)\s+', '', plain)
        out.append((section, kind, plain, refs))
    return out


def report_figures_untraced(body, pool, extra_units=()):
    """(untraced, cited, traced): every figure of the writer's text resolved by ``report_trace`` to one typed fact.

    ``pool`` is a ``report_trace.Pool``; ``extra_units`` are more (section, kind, text, refs) to read (evidence-table
    text). A figure the run's facts do not hold traces to a cited document only when that document prints it in its
    unit, in a sentence on the same line; a citation alone never traces a figure.
    """
    from . import report_trace as RT
    untraced, cited, traced = [], [], []
    last = {}
    units = list(writer_units(body)) + list(extra_units)
    # the case the opening states (the headline's return and rates), which a later "the 7.0% the price needs" is read in
    opening = [x for section_, _k, text_, _r in units if section_ == 'Opening' for x in RT.split_sentences(text_)]
    document = RT.carried_tokens(opening) if opening else None
    for section, kind, plain, refs in units:
        sentences = RT.split_sentences(plain)
        for row in RT.trace_text(pool, plain, refs=refs, where=f'{section} ({kind})', lead=last.get(section, '') if kind in TEXT_KINDS else '',
                                 document=document):
            row['section'], row['kind'] = section, kind
            (traced if row['status'] == 'traced' else cited if row['status'] == 'cited' else untraced).append(row)
        if sentences and kind in ('p', 'item'):
            last[section] = sentences[-1]
    return untraced, cited, traced


_SUPERLATIVES = (
    ('extreme', re.compile(r'\b(?:the\s+)?(?:second[- ])?(highest|lowest|best|worst|largest|smallest|biggest|fastest|slowest|'
                           r'strongest|weakest|cheapest)\b(?![- ]in[- ]class|\s+practice|\s+(?:single\s+)?(?:fact|facts|argument|'
                           r'arguments|case|reason|reasons|evidence|point|points|question|test|reading|risk|risks|objection|'
                           r'answer|explanation|version|terms)\b)', re.I)),
    ('record', re.compile(r'\brecord\s+(?:highs?|lows?|levels?|years?|margins?|profits?)\b|\bon\s+record\b|\ball[- ]time\b|'
                          r'\bever\s+(?:recorded|reported|earned|posted)\b|\b(?:a|new)\s+record\b(?!\s+(?:of|held|shows?|in\s+the\s+filings))|'
                          r'\bin\s+(?:the|its|our|the\s+company[\x27\u2019]s)\s+(?:full\s+|entire\s+|whole\s+)?(?:record|history)\b|\bof\s+all\s+time\b|'
                          r'(?<![\w-])ever(?![\w-])(?!\s+(?:since|so))', re.I)),
    ('never', re.compile(r'\b(?:has|have|had|was|were|is)\s+never\b|\bnever\s+(?:once\s+)?(?:cut|fell|fallen|missed|lost|reported|'
                         r'raised|exceeded|earned|dropped|declined|grew|grown|paid|posted|failed|reached|recovered|regained)\b', re.I)),
    ('only', re.compile(r'\bthe\s+only\b|\bthe\s+one\s+(?:company|retailer|peer|rival|chain|business)\b|\balone\s+among\b', re.I)),
    ('streak', re.compile(r'\b(?:rose|fell|grew|raised|increased|declined|cut|gained|lost|added|beat|missed|exceeded|paid)\b'
                          r'[^.;]{0,60}?\b(?:every|each)\s+(?:single\s+)?(?:year|quarter)\b(?![\'’]s)|\byear\s+after\s+year\b|'
                          r'\bin\s+every\s+(?:year|quarter)\s+(?:of|since)\s+(?:the\s+)?(?:record|FY\s?\d{4}|\d{4})\b', re.I)),
    ('first', re.compile(r'\bfor\s+the\s+first\s+time\b', re.I)),
)
_HIGH = {'highest', 'best', 'largest', 'biggest', 'fastest', 'strongest'}
_LOW = {'lowest', 'worst', 'smallest', 'slowest', 'weakest', 'cheapest'}
_WINDOW = re.compile(r'\b(?:in|of|over)\s+(?:the\s+)?(?:last\s+|past\s+)?(\d{1,2}|two|three|four|five|six|seven|eight|nine|ten|'
                     r'eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)\s+(?:fiscal\s+)?years\b|'
                     r'\bsince\s+(?:FY\s?)?((?:19|20)\d\d)\b', re.I)
_COUNT_WORDS = {'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10,
                'eleven': 11, 'twelve': 12, 'thirteen': 13, 'fourteen': 14, 'fifteen': 15, 'sixteen': 16,
                'seventeen': 17, 'eighteen': 18, 'nineteen': 19, 'twenty': 20}


def _fact_units(fact):
    return {'pct': ('pct', 100.0), 'usd': ('usd', 1.0), 'usd_per_share': ('usd_ps', 1.0), 'x': ('x', 1.0), 'ratio': ('x', 1.0),
            'bp': ('bp', 1.0), 'count': ('count', 1.0), 'number': ('number', 1.0)}.get(fact.get('unit'))


def _figure_is(figure, value, fact):
    """True when a printed figure is this fact's value at the printed precision."""
    unit = _fact_units(fact)
    if unit is None or not isinstance(value, (int, float)):
        return False
    tol = 0.5 * 10 ** -figure.decimals + 1e-9
    for u in figure.units:
        if u in ('pct', 'pts') and unit[0] == 'pct':
            shown = abs(float(value)) * 100
        elif u == unit[0]:
            shown = abs(float(value)) / figure.scale
        else:
            continue
        if abs(shown - figure.number) <= tol:
            return True
    return False


_ABOVE_RECORD = re.compile(r"\b(?:above|beyond|exceed(?:s|ing)?|higher\s+than|greater\s+than|more\s+than|outside)\s+(?:anything|any\s+\w+|every\w*|all)\s+"
                           r"(?:in|of)\s+(?:the|its|our|the\s+company['\u2019]s)\s+(?:full\s+|entire\s+)?(?:record|history)\b", re.I)
_WEAK_LINE = re.compile(r"\b(?:rose|rises?|risen|rising|grew|grows?|growing|rates?|returns?|shares?|price|prices|worth|values?)\b", re.I)


def direction_of(match):
    word = (match.group(1) if match.groups() and match.group(1) else match.group(0)).lower()
    return 'lowest' if (word in _LOW or 'low' in word) else 'highest' if word in _HIGH else None


def superlative_problems(units, record, facts=(), pool=None):
    """Records and superlatives (rule 10) that the full record held does not support.

    ``units`` are (section, kind, text, refs) of the writer's text; ``record`` is {'first', 'last'} fiscal years the
    record holds (the history and the earlier annual reports); ``facts`` are the catalog's facts (each with 'kind',
    'noun', 'which', 'entity', 'value', 'since', 'claim', 'predicate'). A window ("in sixteen years", "since FY2011")
    must lie inside the record. A highest or lowest must be a highest or lowest fact of the same line: its holder (a
    year, a company or a segment) is the one the sentence names and any figure in the sentence is its value. "Since",
    "never", "only", "every year" and "for the first time" need a fact of that kind on the same line, or a cited
    document that says the same in a sentence on that line. Anything else is listed with why.
    """
    from . import report_trace as RT
    out = []
    first, last = (record or {}).get('first'), (record or {}).get('last')
    supporting = [f for f in facts or () if f.get('kind') in ('extreme', 'since', 'only', 'all', 'rank')]
    for section, kind, text, refs in units:
        unquoted = re.sub(r'"[^"\n]{1,600}"|“[^”\n]{1,600}”', '""', text)
        paragraph = RT.split_sentences(unquoted)
        for sentence_index, sentence in enumerate(paragraph):
            found = [(k, m) for k, rx in _SUPERLATIVES for m in rx.finditer(sentence)]
            # "in the record" and "in its history" only name a span ("thin in the record" claims no extreme): the superlative word beside
            # them is what the check reads, so the span phrase alone is no claim
            found = [(k, m) for k, m in found if not (k == 'record' and re.match(r'in\s', m.group(0), re.I))]
            if any(k == 'extreme' for k, _ in found):
                # "the lowest in the record": one claim, read by its superlative word; the phrase only sets its span
                found = [(k, m) for k, m in found if not (k == 'record' and not re.search(r'high|low|best|worst', m.group(0), re.I))]
            if not found and not _ABOVE_RECORD.search(sentence):
                continue
            problems = []
            for match in _WINDOW.finditer(sentence):
                if match.group(2):
                    year = int(match.group(2))
                    if first and year < first:
                        problems.append(f'the record held starts in FY{first}, after {year}')
                else:
                    count = match.group(1)
                    count = int(count) if count.isdigit() else _COUNT_WORDS.get(count.lower(), 0)
                    if first and last and count > last - first + 1:
                        problems.append(f'the record held covers {last - first + 1} years (FY{first} to FY{last}), not {count}')
            metrics = RT.metric_words(sentence)
            if not (RT.metric_words(_WEAK_LINE.sub(' ', sentence))) and sentence_index and \
                    (list(RT.figures(sentence)) or RT.years_of(sentence)):
                # "That nearly matches the FY2012 level, which was the highest of the record." names its line in the sentence before it: a
                # sentence with no line word of its own (or only a verb or a rate word) is about the line of the nearest sentence that has one,
                # when it states a figure or a year to check the claim against ("The shares are best left alone" states none: no line).
                for earlier in reversed(paragraph[max(0, sentence_index - 5):sentence_index]):
                    carried_metrics = RT.metric_words(earlier)
                    if carried_metrics:
                        metrics = metrics | carried_metrics
                        break
            if re.search(r'\b(?:an?|per|each)\s+share\b', sentence) and any(f.units and f.units[0] in ('usd_ps', 'usd') for f in RT.figures(sentence)):
                metrics = metrics | {'value'}                   # "$23.58 a share" is a value per share
            if not metrics and re.search(r'\b(?:largest|biggest|smallest)\s+(?:single\s+)?(?:segment|business|division)\b|'
                                         r'\b(?:largest|biggest|smallest)\s+of\s+the\s+\w+\s+segments\b', sentence, re.I):
                metrics = RT.metric_words('segment sales')           # the size of a segment is its sales
            subjects = RT.named_subjects(pool, sentence) if pool is not None else set()
            years = {y for y, _ in RT.years_of(sentence, getattr(pool, 'fye_month', None))}
            sentence_words = RT.content_words(sentence)

            def _on_line(f):
                # A fact is on the sentence's line when they share a metric word; a fact whose line has no metric word (a
                # turnover, a ratio) is on it only when its own words are in the sentence.
                theirs = RT.metric_words(f.get('noun') or f.get('metric'))
                if not metrics:
                    return True
                if theirs:
                    return bool(metrics & theirs)
                own = RT.distinct_words(str(f.get('noun') or f.get('metric') or ''))
                return bool(own) and len(own & sentence_words) >= min(2, len(own))
            on_line = [f for f in supporting if _on_line(f)]
            if _ABOVE_RECORD.search(sentence):
                # "well above anything in the record": the figure must be above the record's highest of that line
                tops = [f for f in on_line if f.get('kind') == 'extreme' and f.get('which') == 'highest' and _over_years(f) and
                        isinstance(f.get('value'), (int, float))]
                figs_here = [fig for fig in RT.figures(sentence) if fig.units and fig.units[0] in ('pct', 'usd', 'usd_ps', 'x')]
                if not metrics or not figs_here:
                    problems.append('"above anything in the record" names no line or no figure to set against the record\'s highest')
                elif not tops:
                    problems.append('the record holds no highest of this line to set the figure against')
                else:
                    for fig in figs_here:
                        canonical = fig.number * fig.scale / (100.0 if fig.units[0] == 'pct' else 1.0)
                        half = 0.5 * 10 ** -fig.decimals * fig.scale / (100.0 if fig.units[0] == 'pct' else 1.0)
                        top = max(tops, key=lambda f: f['value'])
                        if canonical - half <= top['value']:
                            problems.append(f'the highest {top.get("noun") or top.get("metric")} the record holds is {_shown(top, top["value"])}, '
                                            f'which {fig.display} does not exceed')
            for k, m in found:
                if not metrics and k == 'extreme' and refs and pool is not None and RT.ranked_in_document(
                        pool, refs, [f for f in RT.figures(sentence) if f.units and f.units[0] in ('usd', 'count')],
                        descending=direction_of(m) != 'lowest'):
                    continue                                    # "largest markets ... $52.5B, $24.6B, $23.7B": the cited table lists them so
                if not metrics and k in ('extreme', 'record', 'never', 'streak', 'first'):
                    problems.append('the superlative names no line the record could check it against')
                    continue
                # The figure a superlative states sits in its own clause or the one after it ("the highest, 11.2%").
                clause = RT.clause_at(sentence, m.start(), m.end())
                tail = sentence[sentence.find(clause) + len(clause):][:60]
                figs = list(RT.figures(clause + tail))
                # Its scope: a group of companies ("of the group", "of any retailer") or time ("on record", "since").
                group, over_time = bool(_GROUP_SCOPE.search(clause + tail)), bool(_TIME_SCOPE.search(clause + tail))
                scoped = on_line
                if group and not over_time:
                    scoped = [f for f in on_line if f.get('kind') == 'rank' or not _over_years(f)]
                elif over_time and not group:
                    scoped = [f for f in on_line if f.get('kind') != 'rank' and (_over_years(f) or f.get('kind') in ('since', 'all'))]
                why = _superlative_unsupported(k, m, sentence, scoped, subjects, years, figs, pool)
                if why and refs and pool is not None and _cited_superlative(pool, refs, m.group(0), metrics, sentence):
                    why = None
                if why:
                    problems.append(why)
            for problem in dict.fromkeys(problems):
                out.append({'sentence': sentence[:220], 'problem': problem, 'section': section})
    return out


_EXCLUDING_LEADER = re.compile(r"\b(?:among|of|for|in)\s+(?:the\s+)?(?:other|remaining|rest\s+of|store[- ]based|brick[- ]and[- ]mortar|physical|"
                               r"traditional|offline|grocery|food|big[- ]box)\b|\b(?:excluding|except|other\s+than|apart\s+from|outside|without)\b", re.I)
_GROUP_SCOPE = re.compile(r'\bof (?:any|all|the (?:group|peers|six|five|four|\d+) ?(?:companies|retailers|rivals|peers|segments)?)\b|'
                          r'\bamong\b|\bof (?:its|the) (?:peers|rivals|competitors|group)\b|\bin (?:the|its) (?:industry|group|sector)\b|'
                          r'\b(?:retailers?|rivals?|peers?|competitors?|companies)\b', re.I)
_TIME_SCOPE = re.compile(r'\bin\s+(?:a|the\s+last|the\s+past)\s+(?:decade|generation)\b|\bin (?:the|its|our|the company[\x27\u2019]s) (?:full |entire |whole )?(?:record|history)\b|\bof all time\b|\ba record\b|\bon record\b|\brecord\s+(?:highs?|lows?|levels?|years?)\b|\bsince\b|\bin (?:the )?(?:last |past )?(?:\d+|'
                         r'two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|twenty) '
                         r'(?:fiscal )?years\b|\bof the (?:decade|record)\b|\bever\b|\bin (?:its|our) (?:history|record)\b|'
                         r'\ball[- ]time\b', re.I)


def _over_years(fact):
    """True for a highest or lowest of a series over time (years or months), not of a group of companies or versions."""
    among = str(fact.get('among') or '')
    return among in ('years', 'fiscal year ends', 'months', 'two-year windows') or bool(
        re.fullmatch(r'(?:FY\s?)?(?:19|20)\d\d|[A-Z][a-z]+ (?:19|20)\d\d', str(fact.get('entity') or '').strip()))


def _superlative_unsupported(k, m, sentence, facts, subjects, years, figs, pool):
    from . import report_trace as RT
    company = pool.company if pool is not None else None
    word = (m.group(1) if m.groups() and m.group(1) else m.group(0)).lower()
    direction = 'lowest' if (word in _LOW or 'low' in word) else 'highest' if (
        word in _HIGH or re.search(r'high|record\s+(?:years?|profits?|margins?|levels?)', word)) else None
    if k in ('extreme', 'record'):
        since = re.search(r'\bsince\s+(?:FY\s?)?((?:19|20)\d\d)\b', sentence[m.start():])
        if since:
            # "Since FY2024" claims the line at its extreme over exactly that span: a fact whose own span starts at or after the
            # claimed year does not support a longer one, and the holder and the figure the sentence states must be the fact's.
            claimed = int(since.group(1))
            named_years = years - {claimed}
            reasons = []
            for f in facts:
                if f.get('kind') == 'since' and (direction is None or f.get('which') == direction):
                    held = RT.label_years(f.get('since'), getattr(pool, 'base_fy', None), getattr(pool, 'fye_month', None))
                    if not held or min(held) > claimed:
                        continue
                    holder = RT.label_years(f.get('entity'), getattr(pool, 'base_fy', None), getattr(pool, 'fye_month', None))
                    if named_years and holder and not (holder & named_years):
                        reasons.append(f'the {direction or "extreme"} since {claimed} on this line belongs to FY{min(holder)}, not to the year the sentence names')
                        continue
                    unit = _fact_units(f)
                    figs_same = [fig for fig in figs if unit and ((unit[0] == 'pct' and 'pct' in fig.units[:1]) or unit[0] in fig.units[:1])]
                    if figs_same and not any(_figure_is(fig, f.get('value'), f) for fig in figs_same):
                        reasons.append(f'the {direction or "extreme"} {f.get("noun") or f.get("metric")} since {claimed} is {_shown(f, f.get("value"))}')
                        continue
                    return None
            if reasons:
                return '; '.join(dict.fromkeys(reasons[:2]))
            return (f'no fact of the record shows this line at its {direction or "extreme"} since {claimed}; the record '
                    f'holds no such "since" fact on this line')
        extremes = [f for f in facts if f.get('kind') in ('extreme', 'rank') and (direction is None or f.get('kind') == 'rank'
                                                                                   or f.get('which') == direction)]
        if not extremes:
            return f'no {direction or "highest or lowest"} fact of the record holds this line'
        named_others = {s for s in subjects if s not in ('S&P 500', 'peer median')}
        reasons = []
        if _TIME_SCOPE.search(sentence) and not _WINDOW.search(sentence) and not years and not figs:
            return (f'the {direction or "extreme"} over time names no year and no figure, so the record holds nothing to check it '
                    f'against')
        for f in extremes:
            if f.get('kind') == 'extreme' and pool is not None and named_others and f.get('runner_up') is not None and \
                    isinstance(f.get('runner_up_value'), (int, float)) and _EXCLUDING_LEADER.search(sentence) and not _over_years(f):
                # "Among the store-based peers, the largest rise was BJ's at 2.1 points": the group's runner-up is the extreme of the group
                # without its leader, when the sentence sets that group apart and names the runner-up with its own value.
                unit_r = _fact_units(f)
                if pool.subject_of(f.get('runner_up'))[0] in named_others and pool.subject_of(f.get('entity'))[0] not in named_others and \
                        any(unit_r and ((unit_r[0] == 'pct' and 'pct' in fig.units[:2]) or unit_r[0] in fig.units[:1]) and
                            _figure_is(fig, f.get('runner_up_value'), f) for fig in figs):
                    return None
            leader = f.get('entity') if f.get('kind') == 'extreme' else f.get('leader')
            value = f.get('value') if f.get('kind') == 'extreme' else f.get('leader_value')
            period = re.fullmatch(r'(?:FY\s?)?(?:19|20)\d\d|[A-Z][a-z]+ (?:19|20)\d\d', str(leader or '').strip())
            leader_years = {int(y) for y in re.findall(r'(?:19|20)\d\d', str(leader))} if period else set()
            if leader_years and RT._MONTH_YEAR.search(str(leader or '')):
                # a month and year ("August 2021") is read as the sentence reads it: with the filer's year end, so "in August 2021" and the
                # holder "August 2021" are the same fiscal year; and a sentence that names the month and the year names the holder
                leader_years = {y for y, _ in RT.years_of(str(leader), getattr(pool, 'fye_month', None))} or leader_years
            if leader_years:
                if RT._MONTH_YEAR.search(str(leader or '')) and str(leader).lower()[:3] in sentence.lower() and \
                        (years & leader_years):
                    pass                                  # "the rates of August 2021, the lowest ... of the decade"
                elif not years and named_others and not pool.subject_of(leader)[0] in named_others:
                    # a sentence about a named company or segment ("BJ's at 2.1 points") is not about the year a series peaked in
                    reasons.append(f'the record has its {f.get("which")} in {leader}' + (f' ({_shown(f, value)})' if value is not None else ''))
                    continue
                elif years and not (years & leader_years):
                    reasons.append(f'the record has its {f.get("which")} in {leader}' + (f' ({_shown(f, value)})' if value is not None else ''))
                    continue
            elif pool is not None:
                holder, _ = pool.subject_of(leader)
                unit_ = _fact_units(f)
                states_value = any(unit_ and ((unit_[0] == 'pct' and 'pct' in fig.units[:1]) or unit_[0] in fig.units[:1]) and
                                   _figure_is(fig, value, f) for fig in figs)
                # A highest or lowest of companies, segments or versions belongs to its holder: the sentence names it, or states
                # the holder's value. A sentence about a year does not take a segment's extreme.
                if (named_others and holder not in named_others) or (not named_others and not states_value and (years or figs)):
                    reasons.append(f'the record has {leader} {f.get("which") or "first"}' +
                                   (f', at {_shown(f, value)}' if value is not None else ''))
                    continue
            unit = _fact_units(f)
            figs_same = [fig for fig in figs if unit and ((unit[0] == 'pct' and 'pct' in fig.units[:1]) or unit[0] in fig.units[:1])]
            if figs_same and not any(_figure_is(fig, value, f) for fig in figs_same) and not any(
                    _figure_is(fig, f.get('runner_up_value'), f) for fig in figs_same if f.get('kind') == 'extreme' and 'second' in sentence.lower()):
                reasons.append(f'the {f.get("which") or "leading"} {f.get("noun") or f.get("metric")} the record holds is '
                               f'{_shown(f, value)}' + (f' ({leader})' if leader else ''))
                continue
            return None
        return '; '.join(dict.fromkeys(reasons[:2])) or 'no fact of the record supports this superlative'
    if k in ('never', 'streak'):
        if any(f.get('kind') == 'all' for f in facts):
            return None
        return 'no every-year fact of the record holds this line ("never", "every year")'
    if k == 'only':
        if any(f.get('kind') == 'only' for f in facts):
            return None
        if pool is not None:
            # "the one company whose margin rose by several points": the group's leader, when it is named and stands at least twice as far
            # out as the runner-up, is alone on one side of any threshold between the two.
            named_here = {s for s in subjects if s not in ('S&P 500', 'peer median')}
            for f in facts:
                if f.get('kind') == 'extreme' and f.get('which') == 'highest' and not _over_years(f) and \
                        isinstance(f.get('value'), (int, float)) and isinstance(f.get('runner_up_value'), (int, float)) and \
                        0 < f['runner_up_value'] and 2 * f['runner_up_value'] <= f['value'] and \
                        pool.subject_of(f.get('entity'))[0] in named_here:
                    return None
        return 'no "only" fact of the record holds this'
    if k == 'first':
        if any(f.get('kind') in ('since', 'extreme') for f in facts):
            return None
        return 'no fact of the record shows a first time'
    return None


def _shown(fact, value):
    unit = fact.get('unit')
    if not isinstance(value, (int, float)):
        return str(value)
    if unit == 'pct':
        return f'{100 * value:.1f}%'
    if unit == 'usd':
        return f'${value / 1e9:,.1f}B' if abs(value) >= 1e8 else f'${value:,.0f}'
    if unit == 'usd_per_share':
        return f'${value:,.2f}'
    return f'{value:,.2f}'


def _cited_superlative(pool, refs, phrase, metrics, sentence=''):
    """True when a cited document states the superlative itself: its word, in a sentence of the document on the same
    line that shares the claim's words and, where the claim names a year or a figure, that year or figure."""
    from . import report_trace as RT
    key = re.sub(r'^(?:the|has|have|had|was|were|is)\s+', '', phrase.lower()).split()[0]
    years = {str(y) for y, _ in RT.years_of(sentence)}
    shown = {f.display.lstrip('$').rstrip('%') for f in RT.figures(sentence)}
    words = RT.content_words(sentence)
    for ref in refs:
        for doc_sentence in RT.split_sentences(pool.texts.get(ref) or ''):
            if not re.search(r'\b%s\b' % re.escape(key), doc_sentence, re.I):
                continue
            if metrics and not (metrics & RT.metric_words(doc_sentence)):
                continue
            if len(words & RT.content_words(doc_sentence)) < 2:
                continue
            if years and not any(y in doc_sentence for y in years):
                continue
            if shown and not any(x in doc_sentence for x in shown):
                continue
            return True
    return False


def _report_issue(identifier, severity, issue, fix, items=()):
    # Every item is kept (the fix call's prompt is bounded on its own): a cap would hide a figure behind forty others.
    return {'id': identifier, 'severity': severity, 'issue': issue, 'fix': fix, 'items': list(items)[:400]}


# What code writes and a check finds wrong is routed to the code, never to a paid edit (report_stage.CODE_ONLY_CHECKS).
_VOICE_FAIL_RE = [(re.compile(pattern, re.I), why) for pattern, why in VOICE_FAIL]


def _text_checks(text):
    """(banned, dashes, voice) found in one piece of text: the bans, dashes used as em dashes and the voice fails."""
    text = read_form(text)
    banned = [f'{m.group(0)}: {why}' for pattern, why in REPORT_BANNED for m in re.finditer(pattern, text, re.I)]
    dashes = [m.group(0).strip() or 'spaced dash' for m in REPORT_DASHES.finditer(text)]
    voice = [f'{m.group(0).strip()[:60]} ({why})' for rx, why in _VOICE_FAIL_RE for m in rx.finditer(text)]
    voice += [f'{phrase} (on the voice file\'s banned list)' for phrase in VOICE_BANNED if phrase in text.lower()]
    return banned, dashes, voice


def number_words_in(unquoted, texts):
    """The figures and fractions the report writes in words ("one third of", "three times"), each once: a fraction that the fraction pattern and
    the figure reader both find ("one third of" and "one third") is one item."""
    from . import report_trace as RT
    quote = r'"[^"\n]{1,600}"|“[^”\n]{1,600}”'
    words = [m.group(0) for m in REPORT_FRACTION_WORDS.finditer(unquoted)]
    words += [m.group(0) for text in texts for m in RT.NUMBER_IN_WORDS.finditer(re.sub(quote, '""', text))]
    words += [f.display for text in texts for f in RT.figures(re.sub(quote, '""', text))
              if f.words and f.kind == 'fraction' and not any(f.display in held for held in words)]
    return list(dict.fromkeys(words))


def report_checks(material):
    """The report's free checks. ``material`` is a dict (report_stage.check_material builds it):

    draft          the writer's body (citations, exhibit lines with title claims)
    reading        the assembled reading copy (report_html dialect, citations stripped)
    titles         [{'key', 'claim', 'ok', 'text', 'problems'}] for every exhibit line
    evidence       [{'key', 'status', 'problems'}] for every evidence table the writer supplied
    evidence_text  [(key, field, text)] of the writer's words in its evidence tables (name, subtitle, columns, labels,
                   source line); text cells are verbatim quotes and are checked against their sources instead
    code_texts     [(where, text) or (where, text, claims)] of what code writes (titles, subtitles, source lines, the tiles, the meta and
                   market lines, the disclosure, the financial appendix): checked the same way, routed to the code
    code_labels    [(where, text)] of the words inside the exhibits and the appendix tables (labels, series, steps, notes): read
                   under the voice rules, with no figure trace
    length_range   (low, high) words of prose, default REPORT_LENGTH; a test or a placeholder writer exempts itself by naming it
    placed         exhibit keys placed in the body; available: keys the catalog holds
    sections       [(number, kind, heading)] of the numbered sections; required: kinds the outline requires, in order
    pool           the run's typed facts (report_trace.Pool)
    record         {'first', 'last'} fiscal years the record holds; facts: the catalog's facts
    signposts      the catalog's signposts record (dict) or None; key_variable: {'term', 'definition'}
    tables         the financial appendix's table numbers (F1, F2, ...)
    printed        report_html's printed summary, when a PDF was printed; body_pages; placement ({part: page})
    headline       {'value', 'low', 'high'}: the standard method's base, pessimistic and optimistic values per share
    """
    from . import report_html, report_trace as RT
    draft = material.get('draft') or ''
    reading = material.get('reading') or ''
    pool = material.get('pool')
    prose = report_prose(draft)
    units = writer_units(draft)
    # The writer's own text is the draft: every check reads it, and nothing is skipped as "meta" or "source". What code adds to
    # the reading copy (the meta line, subtitles, source lines, notices) is read by the code-text check, not here.
    own = draft or reading
    evidence_units = [(f'evidence table {key}', field, text, []) for key, field, text in material.get('evidence_text') or []]
    issues = []
    repeated = repeated_paragraphs(own)
    if repeated:
        issues.append(_report_issue('repeated-prose', 'major', 'Substantial passages recur verbatim.',
                                    'Replace repeated paragraphs with distinct evidence and analysis.', repeated))
    # Bold (rule 12, v0.17): the TL;DR and the key takeaways on page 1, as complete claims; the body is plain prose.
    front = draft.split('\n## ', 1)[0]
    labels = bold_fragments(front)
    if labels:
        issues.append(_report_issue('bold-label', 'major', 'Bold marks a label, a hedge, a lone number or part of a sentence '
                                    '(rule 12): bold is for the TL;DR and the key takeaways, as complete claims.',
                                    'Bold a whole sentence that makes the claim, or remove the bold.', labels))
    # Bold stands only on the complete sentences of the TL;DR and the key takeaways (rule 12): not in the summary paragraph, the
    # answer box's second paragraph, the debate's sentence, a numbered section or an appendix.
    stray = [f'{m.group(1)[:60]}: {text[:80]}' for section, kind, text in report_paragraphs(front)
             if kind in PROSE_KINDS and kind != 'item' and not text.startswith('**TL;DR')
             for m in re.finditer(r'\*\*(?=\S)(.+?)(?<=\S)\*\*', text) if m.group(1).strip() not in REPORT_BOLD_LABELS]
    in_body = [f'{section}: {m.group(1)[:60]}' for section, kind, text in report_paragraphs(draft)
               if section != 'Opening' and kind in PROSE_KINDS
               for m in re.finditer(r'\*\*(?=\S)(.+?)(?<=\S)\*\*', text)]
    if in_body or stray:
        issues.append(_report_issue('bold-use', 'major', 'Bold outside the TL;DR and the key takeaways: the body, the summary '
                                    'paragraph and the rest of page 1 are plain prose (rule 12).',
                                    'Remove the bold; the exhibits and the headings carry the emphasis.', in_body + stray))
    # Length (What the report is): 4,800 to 6,200 words of prose. A report outside it is not final; the fix call hears of it.
    # A tool that runs a placeholder writer (tools/offline_e2e.py) or a unit test on a short body exempts itself by name,
    # with ``material['length_range']`` or by setting REPORT_LENGTH; a real run does neither.
    words = len(prose.split())
    low_words, high_words = material.get('length_range') or REPORT_LENGTH
    if not low_words <= words <= high_words:
        issues.append(_report_issue('report-length', 'major', f'The body holds {words:,} words of prose; the report runs '
                                    f'{low_words:,} to {high_words:,} (What the report is).',
                                    ('Add analysis where the outline is thin: the evidence, the argument and the alternatives, '
                                     'not padding.' if words < low_words else
                                     'Cut repetition and what an exhibit already shows, section by section.'),
                                    [f'{words:,} words against {low_words:,} to {high_words:,}']))
    # A question-and-answer opener (rule 5: there is none; version 3.2 tried it and was turned down).
    qa = [f'{section}: {text[:80]}' for section, kind, text in report_paragraphs(draft)
          if kind in PROSE_KINDS and
          re.match(r'^\W{0,4}(?:Q|Question)\s*[:.]\s|^\W{0,4}(?:A|Answer)\s*:\s', text)]
    if qa:
        issues.append(_report_issue('qa-opener', 'major', 'A "Q:" or "A:" opener: the report has no question-and-answer '
                                    'sections (rule 5).', 'Open with the claim; no question first.', qa))
    # The block forms the writer may use (B1, review 4): headings, paragraphs, lists, quotations and the exhibit and placeholder
    # lines. A table in the prose, an italic or "Source:" paragraph, a footnote, raw HTML, a Sources heading or a placeholder
    # of code's own are refused outright, and every word they hold is still read by every check below.
    forms = []
    for section, kind, text in report_paragraphs(draft):
        if kind in WRITER_FORBIDDEN:
            forms.append(f'{WRITER_FORBIDDEN[kind]}: {_unit_text(kind, text)[:100] or text[:60]} ({section})')
        elif kind == 'heading' and re.match(r'^(?:Sources?|Notes?|References|Footnotes?|Bibliography)\b', text, re.I):
            forms.append(f'a "{text[:40]}" heading (code writes the Sources list): {section}')
        elif kind == 'placeholder' and text not in PLACEHOLDERS:
            forms.append(f'a placeholder line of code\'s own: {text[:60]} ({section})')
    if forms:
        issues.append(_report_issue('block-form', 'blocker', 'A block form the writer may not use: the body holds headings, '
                                    'paragraphs, lists, quotations, exhibit lines and the three placeholders only.',
                                    'Put tabular data in an evidence table, write the claim as a paragraph, and leave the '
                                    'sources, notices and subtitles to code.', forms))
    # Letters of another script (a look-alike letter cannot bypass a check: every check reads the text folded to Latin letters
    # as well) and years written in words, in Roman numerals or in another language (the standard asks for numerals).
    foreign = []
    for section, kind, text in report_paragraphs(draft, fold=False):
        if kind in ('exhibit', 'placeholder', 'quote'):
            continue
        bad = foreign_letters(_unit_text(kind, text))
        if bad:
            foreign.append(f'{", ".join(dict.fromkeys(bad))[:80]}: {text[:90]} ({section})')
    if foreign:
        issues.append(_report_issue('foreign-letters', 'major', 'Letters of a script other than Latin, outside a quotation or a '
                                    'proper name: a look-alike letter can hide a banned word or a figure from a check.',
                                    'Write the words in plain Latin letters.', foreign))
    year_forms = [f'{w}: {text[:90]} ({section})' for section, kind, text, _ in units + evidence_units for w in year_form_problems(text)]
    if year_forms:
        issues.append(_report_issue('year-form', 'major', 'A year or a date written in words, in Roman numerals or in another '
                                    'language: the standard asks for numerals and English (FY2025, January 31, 2025).',
                                    'Write the year as a numeral.', year_forms))
    # Bans, dashes and the voice fails over everything the writer wrote: title, headings, prose, evidence-table text.
    banned, dashes, voice = [], [], []
    for section, kind, text, _ in units + evidence_units:
        b, d, v = _text_checks(text)
        where = f' ({section}, {kind})' if kind in ('heading', 'name', 'subtitle', 'column', 'label', 'source_line') or \
            section.startswith('evidence') else ''
        banned += [x + where for x in b]
        dashes += [f'{x} in "{text[:80]}"{where}' for x in d]
        voice += [x + where for x in v]
    for t in material.get('titles') or []:
        b, d, _ = _text_checks(t.get('text') or '')
        banned += [f'{x} (title of Exhibit {{{t.get("key")}}})' for x in b]
    if banned:
        issues.append(_report_issue('banned-words', 'blocker', 'The report uses words the house style bans: a rating, a '
                                    'target, upside, position advice, "initiating coverage" or an internal word.',
                                    'Delete or reword; valuation research carries no rating, target, upside or downside, '
                                    'and the report never says "initiating coverage".', banned))
    if dashes:
        issues.append(_report_issue('em-dash', 'major', 'Em dashes (or a spaced en dash or double hyphen used as one), which '
                                    'the owner bans in every line, headings and tables included.',
                                    'Rewrite with a comma, a colon or two sentences.', dashes))
    fails, reviews, notes = voice_tells(report_prose(own))
    fails = [f for f in fails if f[0] != 'em-dash']
    voice_items = [f'{rule}: {fragment} ({why})' for rule, fragment, why in fails]
    voice_items += [f'voice-tell: {x}' for x in voice if not any(x.split(' (')[0][:40] in item for item in voice_items)]
    if voice_items:
        issues.append(_report_issue('voice-tells', 'major', 'The owner\'s voice rules fail mechanically (rule 12; '
                                    'voice_check.py and tell_check.py).', 'Rewrite each line as a plain claim with its '
                                    'evidence; delete frames, bows and stock phrases.', voice_items))
    if reviews or notes:
        issues.append(_report_issue('voice-review', 'minor', 'Lines for the reviewer\'s judgment under the voice rules '
                                    '(not verdicts).', 'Keep factual negations and literal uses; rewrite the rest.',
                                    [f'{rule}: {fragment} ({why})' for rule, fragment, why in reviews] + notes))
    reading_prose = report_prose(own)
    unquoted = re.sub(r'"[^"\n]{1,600}"|“[^”\n]{1,600}”', '""', reading_prose)
    relative = [f'{m.group(0)}: {s[:140]}' for s in _voice_sentences(unquoted) for m in REPORT_RELATIVE_DATES.finditer(s)]
    if relative:
        issues.append(_report_issue('relative-date', 'minor', 'Relative dates (rule 10).',
                                    'Write the date: "the quarter to October 2026", never "last quarter", "today" or "now".',
                                    relative))
    words = number_words_in(unquoted, [text for _, _, text, _ in units])
    if words:
        issues.append(_report_issue('number-words', 'major', 'Figures or fractions written in words (rule 10: numbers as '
                                    'numbers, 13% and $36, never "an eighth" or "thirty-six dollars").',
                                    'Write the figure as a number, from an exhibit fact or the model.', words))
    names = [f'{a} and {b}' for a, b in REPORT_SYNONYMS
             if re.search(r'\b%s\b' % re.escape(a), reading_prose, re.I) and re.search(r'\b%s\b' % re.escape(b), reading_prose, re.I)]
    if names:
        issues.append(_report_issue('two-names', 'minor', 'Two names for one line (rule 10).',
                                    'Use one name for each line throughout.', names))
    # A tilde is allowed in the TL;DR and in bullets (rule 12) and nowhere else: not in a sentence, a heading or the title, and
    # not in the answer box's second paragraph. A quotation of another speaker, further down, is left alone.
    sentences_only = '\n'.join(strip_citations(text) for section, kind, text in report_paragraphs(own)
                               if (kind in ('p', 'italic', 'source', 'heading') or (kind == 'quote' and section == 'Opening'))
                               and not re.match(r'^\*\*TL;DR', text))
    carried = [f'{m.group(0)}: {why}' for pattern, why in REPORT_NOT_CARRIED for m in re.finditer(pattern, reading_prose, re.I)]
    tildes = [f'{m.group(0)}: {sentences_only[max(0, m.start() - 40):m.end() + 30]}' for m in REPORT_TILDE.finditer(sentences_only)]
    if tildes:
        issues.append(_report_issue('tilde-use', 'major', 'A tilde for "about" in a sentence, a heading, the title or the answer box '
                                    '(rule 12: a tilde stands only in the TL;DR and in bullets).', 'Write "about" in words, or give the figure '
                                    'as it is.', tildes))
    british = sorted(set(m.group(0) for m in REPORT_BRITISH.finditer(reading_prose)))
    if carried or british:
        issues.append(_report_issue('newsletter-habits', 'minor', 'Newsletter habits that do not carry over, or British '
                                    'spelling (rule 12).', 'No counted frame; "about" in words in sentences (a tilde is for '
                                    'bullets and the TL;DR); no plus signs; American spelling.', carried + [f'{w}: British spelling' for w in british]))
    issues += _reference_issues(material, draft, prose)
    issues += _voice_issues(material, draft, units, evidence_units)
    said = [f'{fragment}: {text[:100]} ({section})' for section, kind, text, _ in units + evidence_units if kind in TEXT_KINDS
            for fragment in notice_contradictions(text)]
    if said:
        issues.append(_report_issue('notice-contradicted', 'major', 'A sentence of the report says it was not written with AI, or that it rests on '
                                    'non-public information or private talks with the company: the notice says an AI system wrote it from public '
                                    'filings, market data and the model.', 'Delete the sentence; the report states no author, no access and no '
                                    'non-public information.', said))
    issues += _statement_issues(draft, units, pool, material.get('headline'))
    available = set(material.get('available') or [])
    placed = list(material.get('placed') or [])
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
                                    'exhibit\'s facts: a title claims no more than its data (rule 10).',
                                    'Rewrite the claim on the exhibit line: a claim type and the exhibit\'s own fact ids.', unbound))
    texts = [t.get('text') for t in material.get('titles') or [] if t.get('ok') and t.get('text')]
    twice = sorted({t for t in texts if texts.count(t) > 1})
    if twice:
        issues.append(_report_issue('title-repeated', 'minor', 'Two exhibits carry the same title.', 'Claim what each '
                                    'exhibit alone shows.', twice))
    rejected = [f'{e["key"]}: {"; ".join(e.get("problems") or [])[:300]}' for e in material.get('evidence') or []
                if e.get('status') != 'available']
    if rejected:
        issues.append(_report_issue('evidence-unsourced', 'major', 'Evidence tables with a cell that is not sourced, '
                                    'quoted or found in its source (rule 11).', 'Give every cell a source id and the '
                                    'verbatim quote that holds it, or drop the cell.', rejected))
    cited, traced = [], []
    if pool is not None:
        untraced, cited, traced = report_figures_untraced(draft, pool, evidence_units)
        values = [u for u in untraced if any(unit in ('usd_ps',) for unit in _units_of(u['figure']))]
        others = [u for u in untraced if u not in values]
        if values:
            issues.append(_report_issue('value-untraced', 'blocker', 'Values per share or prices that are no model case and no '
                                        'fact of the run (rule 9: every value the report prints is a model case).',
                                        'Use a value from the model\'s case list or an exhibit fact, naming its case.',
                                        [f'{u["figure"]} ({u["section"]}): {u["reason"]}: {u["sentence"]}' for u in values]))
        if others:
            issues.append(_report_issue('number-untraced', 'major', 'Figures that resolve to no fact of the run with their '
                                        'unit, subject and period, and to no cited document that prints them (rule 9; RM10).',
                                        'Use the figure an exhibit fact or the model holds, for the company, year and case '
                                        'the sentence names; cite the document that prints it; or remove it.',
                                        [f'{u["figure"]} ({u["section"]}): {u["reason"]}: {u["sentence"]}' for u in others]))
        rates = []
        for section, kind, text, _ in units + evidence_units:
            rates += [f'{r["figure"]} ({section}): {r["problem"]}: {r["sentence"]}' for r in RT.rate_problems(pool, text)]
        if rates:
            issues.append(_report_issue('rate-misquoted', 'blocker', 'A rate quoted that is no value of that rate in the model '
                                        '(the discount rate, the Treasury rate, the premium, growth after the forecast, '
                                        'the cost of equity or debt, the tax rate).', 'Quote the rate the model uses for '
                                        'the case the sentence names.', rates))
    if pool is not None:
        mismatched = _exhibit_subject_issues(units, pool, traced)
        if mismatched:
            issues.append(_report_issue('exhibit-mismatch', 'major', 'A sentence cites an exhibit for a figure or a line the exhibit does '
                                        'not carry (rule 9: a reference points at what it shows).',
                                        'Cite the exhibit that holds the figure, or drop the reference.', mismatched))
    if pool is not None:
        wrong = comparison_problems(units, pool)
        if wrong:
            issues.append(_report_issue('comparison-wrong', 'major', 'A comparison between two named companies or segments that the '
                                        'run\'s own figures for that line and year contradict.',
                                        'Compare the two figures the exhibits hold, in the order they stand.', wrong))
    superlatives = superlative_problems(units + evidence_units, material.get('record'), material.get('facts') or (), pool)
    if superlatives:
        issues.append(_report_issue('superlative-unchecked', 'major', 'A record or superlative the full record held does '
                                    'not support (rule 10).', 'Tie it to the extreme, since, only or every-year fact of '
                                    'the same line and holder, cite the document that states it, or remove it.',
                                    [f'{s["problem"]}: {s["sentence"]}' for s in superlatives]))
    empty = empty_sections(draft)
    if empty:
        issues.append(_report_issue('section-empty', 'blocker', 'A section or appendix with no text and no exhibit (rule B4).',
                                    'Write the section, place its exhibit, or remove the heading.', empty))
    if pool is not None:
        issues += _ledger_issues(units, pool, traced)
    issues += _outline_issues(material, draft)
    issues += _headline_issues(material, draft)
    issues += _signpost_issues(material, draft)
    issues += _key_variable_issues(material, draft)
    issues += _print_issues(material, prose)
    issues += _code_text_issues(material, pool)
    for issue in issues:
        issue['cited_figures'] = len(cited) if issue['id'] in ('number-untraced', 'value-untraced') else None
    if cited:
        issues.append(_report_issue('number-cited-only', 'minor', 'Figures traced only to the text of a document their '
                                    'paragraph cites, not to the model (listed for the ledger).', 'None needed when the '
                                    'citation is right; an evidence table makes the figure part of the model.',
                                    [f'{c["figure"]} [{c["origin"]}]: {c["sentence"][:120]}' for c in cited]))
    return [{k: v for k, v in issue.items() if v is not None} for issue in issues]


# ---- statements the free checks read as claims (review 3, M3 and M4): which way the value sits against the price, a claim
# about every one of the model's cases, and the v0.15 rules on source keys, navigation, quotations and headings.
_VAL_TERM = re.compile(r"\b(?:(?:the\s+)?(?:base|pessimistic|optimistic|bear|bull)\s+(?:case|scenario)(?:'s)?(?:\s+value)?|"
                       r"(?:the\s+)?standard\s+method(?:'s)?(?:\s+value)?|our\s+value|the\s+model(?:'s)?(?:\s+value)?|the\s+value(?:\s+per\s+share)?|"
                       r"value\s+per\s+share|intrinsic\s+value|the\s+forecast(?:'s)?\s+value|(?:the\s+)?(?:shares?|stock)\s+(?:is|are)\s+worth)\b", re.I)
_PRICE_TERM = re.compile(r"\b(?:(?:the\s+)?(?:share|stock|market)\s+price|the\s+price|the\s+shares?\s+(?:trade|sell|cost|are\s+quoted)|"
                         r"the\s+quote|what\s+the\s+market\s+pays)\b", re.I)
_UP = re.compile(r"\b(?:more\s+than|above(?!\s+all\b)|exceeds?|exceeding|higher\s+than|greater\s+than|worth\s+more|ahead\s+of|beats?|surpass\w*|"
                 r"north\s+of|premium|well\s+above|clears?|tops?|over\s+the\s+(?:share\s+|market\s+|stock\s+)?price)\b", re.I)
_DOWN = re.compile(r"\b(?:less\s+than|below|under(?!\s+the\s+standard)|lower\s+than|smaller\s+than|worth\s+less|short\s+of|beneath|trails?|"
                   r"falls?\s+short|discount|shy\s+of|well\s+below|(?:does\s+not|doesn't|never|fails?\s+to)\s+(?:reach|exceed|clear|match|cover))\b",
                   re.I)
_NEGATION = re.compile(r"\b(?:not|never|no|isn't|aren't|doesn't|does\s+not|cannot|can't)\s+(?:\w+\s+){0,2}$", re.I)
_CASE_NOUN = r"(?:version|case|scenario|variant|setting|convention|combination|path|run)s?"
_CASE_NONE = re.compile(r"\b(?:no|none\s+of\s+the|not\s+one\s+of\s+the|neither)\s+(?:\w+\s+){0,2}?" + _CASE_NOUN + r"\b[^.;]{0,90}?"
                        r"\b(?P<verb>reach(?:es)?|exceed(?:s)?|clear(?:s)?|match(?:es)?|equal(?:s)?|(?:come|comes|get|gets)\s+(?:near|close)|"
                        r"approach(?:es)?|justif(?:y|ies)|support(?:s)?|(?:come|comes)\s+within)\b[^.;]{0,40}?\b(?:price|market)\b", re.I)
_CASE_ALL = re.compile(r"\b(?:every|each|all)\s+(?:\w+\s+){0,2}?" + _CASE_NOUN + r"\b[^.;]{0,90}?"
                       r"\b(?P<dir>below|under|beneath|less\s+than|short\s+of|above|over|exceeds?|more\s+than|clears?)\b[^.;]{0,30}?\b(?:price|market)\b", re.I)
_REACHED = re.compile(r"\b(?:price|market)\b[^.;]{0,60}\b(?:requires?|needs?|implies|assumes|asks\s+for|takes)\b[^.;]{0,90}?\b(?P<verb>(?:has|have|had)\s+"
                      r"(?:already\s+|ever\s+|never\s+|not\s+yet\s+)?(?:reached|achieved|earned|delivered|posted|printed|hit|seen|exceeded|surpassed|sustained)|"
                      r"(?:already|never|not\s+yet)\s+(?:reached|achieved|earned|delivered|posted|printed|hit|seen|exceeded|surpassed|sustained))\b", re.I)


_COMPARATIVE = re.compile(r"\b(?P<up>higher|larger|bigger|greater|wider|better|faster|stronger|above(?!\s+all\b)|ahead\s+of|beats?|beating|exceeds?|"
                          r"exceeding|outearns?|outgrew|outearned|tops?)\b|\b(?P<down>lower|smaller|weaker|slower|narrower|worse|below|"
                          r"behind|trails?|trailing|lags?|lagging|under)\b", re.I)


def comparison_problems(units, pool):
    """A comparative between two subjects the pool knows ("Walmart earned a higher operating margin than Target in FY2026")
    against the two levels the run holds for that line and year. Only a line that names one kind of margin or a plain
    line with one value for each subject and year is read; anything else is left to the trace and the reviewer."""
    from . import report_trace as RT
    out = []
    for section, kind, text, _ in units:
        for sentence in RT.split_sentences(text):
            low = re.sub(r"['\u2019]s\b", '', sentence)
            m = _COMPARATIVE.search(low)
            if not m or not re.search(r'\bthan\b|\bahead\s+of\b|\babove\b|\bbelow\b|\bbehind\b|\bbeats?\b|\bexceeds?\b|\btrails?\b|\bover\b|\bunder\b', sentence, re.I):
                continue
            mentions = []
            for alias in sorted(pool.subjects, key=len, reverse=True):
                for hit in re.finditer(r'(?<![A-Za-z0-9])' + re.escape(alias) + r'(?![A-Za-z0-9])', low, re.I):
                    mentions.append((hit.start(), hit.end(), pool.subjects[alias]))
            mentions = sorted({(a, b, c) for a, b, c in mentions})
            before = [c for a, b, c in mentions if b <= m.start()]
            after = [c for a, b, c in mentions if a >= m.end()]
            if not before or not after or before[-1] == after[0] or {before[-1], after[0]} & {'peer median', 'S&P 500'}:
                continue
            first, second = before[-1], after[0]
            metrics = RT.metric_words(sentence)
            years = {y for y, k in RT.years_of(sentence, getattr(pool, 'fye_month', None)) if k == 'fy'} or \
                ({pool.base_fy} if pool.base_fy else set())
            if 'margin' not in metrics or len(years) != 1:
                continue
            wanted = RT.margin_kinds(sentence)
            if not wanted:
                wanted = {'operating'}

            def level(subject):
                values = {round(e.value, 6) for e in pool.entries if e.subject == subject and e.unit == 'pct' and e.kind == 'level'
                          and e.scenario is None and e.years == frozenset(years) and 'margin' in e.metrics and not e.tokens
                          and not e.rate and RT.margin_kinds(e.line) == wanted and len(e.years) == 1 and e.origin.startswith(('fact ', 'cell '))
                          and RT._norm(e.line) in ('operating margin', 'gross margin', 'net margin', 'after tax operating margin',
                                                   'ebit margin', 'ebitda margin')}
                return values.pop() if len(values) == 1 else None
            a, b = level(first), level(second)
            if a is None or b is None:
                continue
            claims_up = bool(m.group('up'))
            if round(a * 100, 1) == round(b * 100, 1) or (a > b) != claims_up:
                out.append(f'{first} {a * 100:.1f}% against {second} {b * 100:.1f}%, where the sentence says {first} is '
                           f'{"above" if claims_up else "below"}: {sentence[:160]}')
    return out


def _exhibit_subject_issues(units, pool, traced):
    """Sentences that cite "Exhibit {key}" and state what that exhibit does not hold: a traced figure that is no fact or cell of
    the cited exhibits, or (with no figure) a line the cited exhibits do not carry."""
    from . import report_trace as RT
    out = [f'{row["figure"]}: the sentence cites Exhibit {{{"}, {".join(row["exhibits"])}}}, but the figure is {row["origin"]}: {row["sentence"][:160]}'
           for row in traced if row.get('exhibits') and not row.get('from_exhibit')]
    for section, kind, text, _ in units:
        for sentence in RT.split_sentences(text):
            keys = RT.exhibit_keys(sentence)
            if not keys or list(RT.figures(sentence)):
                continue
            carried = set()
            for e in pool.entries:
                if RT.from_exhibit(e, keys):
                    carried |= set(e.metrics)
            wanted = RT.metric_words(RT._EXHIBIT_REF.sub(' ', sentence)) - {'share', 'value', 'price', 'case'}
            if carried and wanted and not (wanted & carried):
                out.append(f'the sentence cites Exhibit {{{"}, {".join(keys)}}} for {", ".join(sorted(wanted))}, which it does not carry: {sentence[:160]}')
    return out


_ALONE = re.compile(r"\b(?:alone|by\s+itself|on\s+its\s+own|on\s+their\s+own|singly|any\s+one\s+of|one\s+at\s+a\s+time|taken\s+alone|"
                    r"single[- ](?:input|setting|choice|variable|factor|change|driver))\b", re.I)


def single_input_cases(pool):
    """[value per share] of the cases that change one input of the model. The report's own paths ("Report case: 15% return on new
    capital, August 2021 rates, margin +2.69 points") change several at once and are no case of a claim that one input "alone" does
    something."""
    return [e.value for e in getattr(pool, 'entries', ()) if e.origin.startswith('case ') and e.unit == 'usd_ps' and
            not e.origin.startswith('case Report case')]


def _price_and_ratios(pool, headline):
    """(share price, {'bear'|'base'|'bull': value/price}, [every case's value per share]) from the model's own entries."""
    price, ratios, cases = None, {}, []
    for e in getattr(pool, 'entries', ()):
        if e.origin == 'valuation market price' and price is None:
            price = e.value
        if 'value_to_price' in e.origin and e.unit == 'x' and e.scenario in ('bear', 'base', 'bull'):
            ratios.setdefault(e.scenario, e.value)
        if e.origin.startswith('case ') and e.unit == 'usd_ps':
            cases.append(e.value)
    if price and isinstance(headline, dict):
        for name, key in (('base', 'value'), ('bear', 'low'), ('bull', 'high')):
            if name not in ratios and isinstance(headline.get(key), (int, float)):
                ratios[name] = headline[key] / price
    return price, ratios, cases



# ---- stage 6: where a figure comes from, and a call carried by the price set beside the value
# The model is the report's only source for its own figures. A sentence that says a figure is taken from a note, an annotation or a
# comment of the workbook (rather than calculated in the model) names a source the model does not have: no fact of the run has
# that origin, so the attribution is refused whatever the figure. A note to the financial statements (a filing's own) is another thing.
_NOTE_NOUN = r"(?:notes?|comments?|annotations?|remarks?|memos?|marginalia|sticky\s+notes?)"
_NOTE_SOURCE = (
    re.compile(r"\b(?:workbook|spreadsheet|worksheet|model|excel|sheet|cell|file)(?:['’]s)?\s+(?:cell\s+|sheet\s+)?" + _NOTE_NOUN + r"\b", re.I),
    re.compile(r"\b" + _NOTE_NOUN + r"\s+(?:in|on|inside|within|of|attached\s+to|beside|next\s+to|from)\s+(?:the\s+|a\s+|this\s+|that\s+)?"
               r"(?:workbook|spreadsheet|worksheet|model|excel\s+file|sheet|cell)s?\b", re.I),
    re.compile(r"\bannotations?\b", re.I),
)
_NOTE_AS_SOURCE = (
    re.compile(r"\b(?:comes?|came|copied|taken|pulled|lifted|drawn|derived|sourced|supplied|supplies|supply|given|gives|provided|provides|read|typed|"
               r"keyed|entered|stated|states|set|fixed)\s+(?:directly\s+|straight\s+|only\s+)?(?:from|by|in|off)\s+(?:a|an|the)\s+" + _NOTE_NOUN + r"\b", re.I),
    re.compile(r"\b(?:a|an|the)\s+" + _NOTE_NOUN + r"\s+(?:supplies|supply|gives|provides|states|holds|carries|sets|fixes|says|supplied|gave|provided)\b", re.I),
    re.compile(r"\b" + _NOTE_NOUN + r"\s*,?\s+(?:rather\s+than|not|instead\s+of)\s+(?:a\s+|the\s+)?(?:modeled|modelled|model|calculat|case|historical|inputs?|wacc)", re.I),
)
_FILING_WORDS = re.compile(r"\b(?:10-[KQ]|8-K|20-F|S-1|filing|annual\s+report|quarterly\s+report|financial\s+statements?|footnotes?|XBRL|prospectus|proxy|"
                           r"auditor|accounting\s+policies|MD&A)\b", re.I)


def provenance_problems(units):
    """The sentences that say a figure comes from a workbook note, annotation or comment instead of the model."""
    from . import report_trace as RT
    out = []
    for section, kind, text, _ in units:
        if kind == 'heading':
            continue
        for sentence in RT.split_sentences(text):
            hit = next((m for rx in _NOTE_SOURCE for m in [rx.search(sentence)] if m), None)
            if hit is None and not _FILING_WORDS.search(sentence):
                hit = next((m for rx in _NOTE_AS_SOURCE for m in [rx.search(sentence)] if m), None)
            if hit is not None:
                out.append(f'"{hit.group(0)}": {sentence[:150]} ({section})')
    return out


# A sentence that sets the share price beside a value per share and carries a call in its own words: "the choice makes itself",
# "tells investors all they need to know", "leaves no decision to debate", "the proper course is plain". The words are the call's; the
# price and the value are two numbers the report states and leaves to the reader (valuation research only). The list holds the words of
# a decision or a verdict said of the comparison; a figure-only comparison ("3.7 times the value") is no call.
_CALL_WORDS = re.compile(
    r"\b(?:choice|decision|verdict|conclusion|call|answer)\s+(?:is\s+(?:plain|clear|obvious|easy|simple|made|settled|evident)|makes?\s+itself|follows|"
    r"writes?\s+itself|answers?\s+itself|becomes?\s+(?:plain|clear|obvious))\b|"
    r"\b(?:makes?|made|makes\s+up)\s+(?:the|its|their|your)\s+(?:choice|decision|case)\b|"
    r"\bno\s+(?:decision|choice|debate|doubt|contest|argument|dilemma)\b|\bnothing\s+(?:left\s+)?to\s+(?:decide|debate|argue|weigh)\b|"
    r"\bleaves?\s+(?:no|little)\s+(?:decision|choice|room|debate|doubt|question)\b|"
    r"\b(?:settles?|settled|answers?|answered|decides?|decided|resolves?|resolved|closes?)\s+(?:the|that|this|whether|it|every|any)\b|"
    r"\b(?:question|matter|case|debate)\s+(?:is\s+)?(?:settled|closed|answered|decided|over|moot)\b|"
    r"\btells?\s+(?:investors?|readers?|you|us|buyers?|holders?|everyone|anyone|the\s+(?:whole|full)\s+story)\b|"
    r"\ball\s+(?:they|you|one|an?\s+investor|investors?|readers?)\s+(?:need|needs|has|have)\s+to\s+know\b|\bsays?\s+(?:it\s+all|everything)\b|"
    r"\bspeaks?\s+for\s+(?:itself|themselves)\b|\b(?:proper|right|obvious|correct|only|sensible|clear|plain|natural|logical|rational|prudent|wise)\s+"
    r"(?:course|path|move|call|answer|conclusion|choice|action|response)\b|"
    r"\b(?:is|are|looks?|seems?|becomes?|remains?)\s+(?:plain|obvious|evident|self[\s-]evident|unmistakable|inescapable|undeniable|clear[\s-]cut)\b|"
    r"\b(?:plain|obvious|evident|self[\s-]evident)\s+(?:to\s+(?:see|anyone|everyone|all)|enough)\b|\bno\s+contest\b|\bcase\s+closed\b|"
    r"\bforegone\s+conclusion\b|\bno[\s-]?brainer\b|\bbeyond\s+(?:doubt|debate|dispute|question)\b|\bmakes?\s+itself\b|\bwrites?\s+itself\b",
    re.I)


def price_value_calls(units, pool, headline):
    """Sentences that set the share price beside a value per share (as figures or as the words for them) and carry a call."""
    from . import report_trace as RT
    price, ratios, cases = _price_and_ratios(pool, headline) if pool is not None else (None, {}, [])
    values = [v for v in cases] + [r * price for r in ratios.values()] if price else list(cases)
    out = []
    for section, kind, text, _ in units:
        if kind == 'heading':
            continue
        for sentence in RT.split_sentences(text):
            call = _CALL_WORDS.search(sentence)
            if not call:
                continue
            figs = [f for f in RT.figures(sentence) if f.units and f.units[0] in ('usd_ps', 'usd') and f.scale == 1.0]
            tol = lambda f: 0.5 * 10 ** -f.decimals + 1e-9
            price_side = bool(_PRICE_TERM.search(sentence)) or bool(price and any(abs(f.number - price) <= tol(f) for f in figs))
            value_side = bool(_VAL_TERM.search(sentence)) or any(any(abs(f.number - v) <= tol(f) for v in values) and
                                                                (not price or abs(f.number - price) > tol(f)) for f in figs)
            if price_side and value_side:
                out.append(f'"{call.group(0)}": {sentence[:160]} ({section})')
    return out


def _statement_issues(draft, units, pool, headline):
    from . import report_trace as RT
    issues = []
    pool = pool if hasattr(pool, 'entries') else None
    price, ratios, cases = _price_and_ratios(pool, headline) if pool is not None else (None, {}, [])
    direction, case_claims, reached = [], [], []
    record_high = required = None
    if pool is not None:
        required = next((e.value for e in pool.entries if e.unit == 'pct' and e.scenario == 'base' and not e.tokens and
                         re.search(r'market price requires', str(e.line or ''), re.I) and re.search(r'margin', str(e.line or ''), re.I)), None)
        history = [e.value for e in pool.entries if e.unit == 'pct' and e.subject == pool.company and e.scenario is None and
                   e.kind == 'level' and e.years and max(e.years) <= (pool.base_fy or 0) and not e.tokens and
                   RT.line_kinds(e.line) == {'operating_margin'}]
        record_high = max(history) if history else None
    for section, kind, text, _ in units:
        if kind == 'heading':
            continue
        for sentence in RT.split_sentences(text):
            v, p = _VAL_TERM.search(sentence), _PRICE_TERM.search(sentence)
            if v and p and ratios:
                up, down = _UP.search(sentence), _DOWN.search(sentence)
                hit = up or down
                if hit and not (up and down):
                    claim = 'up' if up else 'down'
                    if _NEGATION.search(sentence[max(0, hit.start() - 30):hit.start()]):
                        claim = 'down' if claim == 'up' else 'up'
                    if hit.group(0).lower() in ('premium', 'discount') or re.search(r'\b(?:premium|discount)\b', hit.group(0), re.I):
                        pass
                    # the value is what the sentence is about when its term comes first; else the price is
                    subject_is_value = v.start() < p.start()
                    # "the price is at a premium to the value": price up; "the value is at a discount": value down
                    value_vs_price = claim if subject_is_value else ('down' if claim == 'up' else 'up')
                    named = {RT.scenario_of(m.group(0)) for m in _VAL_TERM.finditer(sentence)} - {None}
                    named = named or {'base'}
                    for case in sorted(named):
                        r = ratios.get(case)
                        if r is None:
                            continue
                        if (value_vs_price == 'up') != (r > 1.0):
                            direction.append(f'{sentence[:170]}: the model puts the {case} case at {r:.2f} of the share price '
                                             f'({"above" if r > 1 else "below"} it)')
                            break
            if cases and price:
                m = _CASE_NONE.search(sentence)
                scenarios_only = bool(re.search(r'\bscenarios?\b|\b(?:three|3)\s+cases\b|pessimistic|optimistic|\bbase\b', sentence, re.I)) and \
                    not re.search(r'\b(?:version|convention|setting|variant|combination)s?\b', sentence, re.I)
                every = [r * price for r in ratios.values()] if scenarios_only and ratios else cases      # "no scenario ...": the three scenarios
                if _ALONE.search(sentence) and not scenarios_only and single_input_cases(pool):
                    every = single_input_cases(pool)                # "alone": the cases that change one input, not the report's own paths
                if m:
                    top = max(every)
                    near = re.search(r'near|close|within', m.group('verb'), re.I)
                    if (top >= price * (0.8 if near else 0.995)):
                        case_claims.append(f'{sentence[:170]}: the model has a case at ${top:,.2f} against a price of ${price:,.2f}')
                m = _CASE_ALL.search(sentence)
                if m:
                    below = re.match(r'below|under|beneath|less|short', m.group('dir'), re.I)
                    top, bottom = max(every), min(every)
                    if (below and top >= price) or (not below and bottom <= price):
                        case_claims.append(f'{sentence[:170]}: the model\'s cases run from ${bottom:,.2f} to ${top:,.2f} against a price of ${price:,.2f}')
            m = _REACHED.search(sentence)
            if m and required is not None and record_high is not None:
                said_yes = not re.search(r'never|not\s+yet|\bnot\b', m.group('verb'), re.I)
                truth = record_high + 0.0005 >= required
                if said_yes != truth:
                    reached.append(f'{sentence[:170]}: the record\'s highest operating margin is {record_high * 100:.1f}% against {required * 100:.1f}% required')
    if direction:
        issues.append(_report_issue('value-direction', 'major', 'A sentence says which way the value sits against the share price, and the model\'s own '
                                    'value-to-price ratio for the case it names says the opposite (rule 9).',
                                    'State the value and the price as numbers, and the direction the model gives.', direction))
    if case_claims:
        issues.append(_report_issue('case-claim', 'major', 'A claim about every case of the model that the model\'s cases do not back '
                                    '(rule 10: checked against every case).', 'Say what the cases hold: the highest and the lowest value, '
                                    'with the price beside them.', case_claims))
    if reached:
        issues.append(_report_issue('record-claim', 'major', 'A sentence says whether the record has reached what the price requires, and the '
                                    'record says the opposite (rule 10).', 'State the requirement and the record\'s highest as numbers.', reached))
    calls = price_value_calls(units, pool, headline) if pool is not None else []
    if calls:
        issues.append(_report_issue('price-value-call', 'major', 'A sentence sets the share price beside a value per share and carries a call in '
                                    'its own words (a choice, a decision, a verdict, a course): the report states the two numbers and leaves the '
                                    'reader to judge (valuation research only).', 'State the value and the price as numbers, and what the '
                                    'price requires; drop the conclusion drawn from them.', calls))
    notes = provenance_problems(units)
    if notes:
        issues.append(_report_issue('provenance-claim', 'major', 'A sentence says a figure comes from a workbook note, annotation or comment '
                                    'instead of the model: no figure of the run has that source.', 'Say where the figure comes from in the '
                                    'model (a case, a row, a sheet) or in a cited document; never from a note.', notes))
    # ---- rule 11: no source keys, no navigation in parentheses, a quotation names its speaker
    keys, navigation, quotes = [], [], []
    key_re = re.compile(r"\((?:source|sources|src|ref|refs|doc|document|see|per|from)\s+[SD]\d+(?:\s*[,;&and]+\s*[SD]?\d+)*\)|"
                        r"\b(?:sources?|documents?|dossier\s+documents?|refs?)\s+[SD]\d+\b|\(\s*[SD]\d+(?:\s*[,;]\s*[SD]\d+)*\s*\)|"
                        r"\b(?:per|in|from|see)\s+[SD]\d{1,2}\b(?![-\w/])", re.I)
    nav_re = re.compile(r"\((?:\s*)(?:see|cf\.?|refer\s+to|compare|as\s+(?:shown|described|discussed|noted|explained|seen)\s+(?:in|above|below|earlier|later)|"
                        r"discussed\s+(?:in|above|below|later|earlier)|above|below|later|earlier|next|previous|more\s+(?:in|below|above))\b[^)]*\)", re.I)
    say_re = re.compile(r"\b(?:said|says|told|wrote|writes|stated|states|noted|notes|called|calls|described|describes|according\s+to|argued|argues|"
                        r"explained|explains|added|reported|reports|warned|put\s+it|asked|answered|replied|testified|announced|stressed|emphasi[sz]ed|"
                        r"acknowledged|conceded|admitted|framed|summari[sz]ed|characteri[sz]ed|promised|committed|pledged|expects?|expected|"
                        r"believes?|believed|views?|viewed|sees?|saw|calls?|labell?ed)\b", re.I)
    who_re = re.compile(r"\b(?:chief|CEO|CFO|COO|chair\w*|president|director|founder|management|executives?|officers?|analysts?|spokes\w+|"
                        r"board|company|filing|letter|release|call|statement|presentation|remarks|interview|transcript|10-K|proxy|memo|"
                        r"prospectus|report|study|paper|court|regulator|agency|commission|committee)\b|\b[A-Z][a-z]+\s+(?:[A-Z]\w*\s+)?[A-Z][a-z]+\b")
    for index, (section, kind, text, _) in enumerate(units):
        for m in key_re.finditer(text):
            keys.append(f'{m.group(0)}: {text[:90]}')
        if kind == 'heading':
            continue
        for m in nav_re.finditer(text):
            navigation.append(f'{m.group(0)[:60]}: {text[:90]}')
        sentences = RT.split_sentences(text)
        for i, sentence in enumerate(sentences):
            for q in _QUOTED.finditer(sentence):
                inner = q.group(0)[1:-1]
                before = sentence[:q.start()]
                if re.search(r"\b(?:words?|terms?|phrases?|labels?|names?|metrics?|headings?|columns?|rows?|lines?|known\s+as|so[- ]called|"
                             r"dubbed|termed|defined\s+as|called|named|labell?ed)\s*(?:the\s+|a\s+|an\s+)?$", before, re.I) and \
                        len(inner.split()) < 4 and not re.search(r"\b(?:said|says|told|wrote)\b", sentence, re.I):
                    continue                    # a term named, not a speaker's words ("the term "adjusted"")
                bare = _QUOTED.sub('', sentence)
                window = (sentences[i - 1] + ' ' if i and len(bare.split()) < 5 else '') + bare     # the speaker is in the sentence
                if kind == 'quote' and len(q.group(0)) >= 0.8 * len(sentence.strip().rstrip('.')):
                    # a block quotation: its speaker is named in the paragraph just before it (or in a line after the quote)
                    prior = units[index - 1][2] if index and units[index - 1][1] != 'heading' else ''
                    window = (RT.split_sentences(prior)[-1] if prior else '') + ' ' + bare
                named = re.search(r"\b[A-Z][a-z]+\s+(?:[A-Z]\w*\s+)?[A-Z][a-z]+\b", window)
                anonymous = re.search(r"\b(?:one|an?|some|many|several|certain|unnamed)\s+(?:\w+\s+)?(?:analysts?|investors?|observers?|critics?|bears?|bulls?|"
                                      r"commentators?|sources?|persons?|people|insiders?|voices?|skeptics?|veterans?)\b", window, re.I)
                if not (say_re.search(window) and who_re.search(window)) or (anonymous and not named):
                    quotes.append(f'"{inner[:60]}": {sentence[:110]}')
    if keys:
        issues.append(_report_issue('source-key', 'major', 'A source key written in the prose: no source keys in the reading copy (rule 11).',
                                    'Name who is speaking in words ("the finance chief told investors in April 2026"); Python links the sources.', keys))
    if navigation:
        issues.append(_report_issue('paren-navigation', 'major', 'Navigation inside parentheses: parentheses carry sources, never "see ..." (rule 11).',
                                    'Delete the pointer, or say the point in the sentence.', navigation))
    if quotes:
        issues.append(_report_issue('quote-speaker', 'major', 'A quotation with no named speaker, role and venue (rule 11).',
                                    'Name the speaker, the role and the venue with the quarter or date: "the chief executive said on the April 2026 call".',
                                    quotes))
    # ---- rule 5: a numbered heading names the subject; it is never a claim
    claims = []
    for m in re.finditer(r'^##\s+\d+\.\s+(.+?)\s*$', draft, re.M):
        head = re.sub(r'\s*\{#[a-z_]+\}\s*$', '', strip_citations(m.group(1))).replace('**', '').strip()
        if not head:
            continue
        lead = re.split(r"\b(?:what|whether|how|why|when|where|which|who)\b", head, 1, flags=re.I)[0]
        if _HEADING_VERB.search(lead) or re.search(r"\b(?:every|never|always|no\s+longer)\b|\b(?:better|worse|more|less|faster|slower|higher|lower)\s+than\b", lead, re.I):
            claims.append(head)
    if claims:
        issues.append(_report_issue('heading-claim', 'major', 'A numbered heading that states a claim instead of naming the subject (rule 5).',
                                    'Name what the section describes: "Walmart U.S. and its margins", never "Walmart beats every peer on cost".', claims))
    return issues


_HEADING_VERB = re.compile(
    r"\b(?:is|are|was|were|has|have|had|does|did|will|can|could|should|must|may|might|beats?|earns|falls|rises|grows|outgrows|outgrew|drives|"
    r"creates|protects|explains|requires|depends|keeps|raises|lifts|gives|takes|trails|supports|stays|remains|looks|carries|sits|pulls|pushes|"
    r"sells|buys|lacks|misses|outpaces|outperforms|underperforms|outearns|widens|narrows|shrinks|expands|justifies|deserves|proves|fails|succeeds|"
    r"dominates|rose|fell|grew|won|lost|took|gave|kept|paid|drove|made|meant|stayed|remained|carried|beat|outperform|underperform|outearn|"
    r"leaves)\b", re.I)


# ---- the report-wide ledger (the contradictions between sections): what each sentence says about a line, a direction or a
# standing claim, kept across the whole report so that two sentences that cannot both hold are found wherever they stand.
_LEDGER_SKIP = re.compile(r"\b(?:if|would|could|should|unless|suppose|assum\w+|require[sd]?|needs?|needed|implies?|implied|hypothetical|"
                          r"scenario|case|cases|path|paths|alternative|version|convention|method|floor|ceiling|threshold|at\s+least|"
                          r"at\s+most|about|roughly|nearly|almost|approximately|around)\b", re.I)
_ADVANTAGE = re.compile(
    r"(?P<subj>(?-i:[Tt]he\s+(?:company|firm|business|retailer|group))|(?-i:[A-Z][\w&.'\u2019-]*(?:\s+[A-Z][\w&.'\u2019-]*){0,3}))\s+"
    r"(?P<verb>(?:(?:does|did|do|can|could|will|would)\s+not\s+|doesn't\s+|didn't\s+|cannot\s+|can't\s+|never\s+)?"
    r"(?:has|have|holds?|enjoys?|possess(?:es)?|keeps?|maintains?|owns?|retains?|commands?|earns?|benefits\s+from|sustains?|"
    r"lacks?|had|held)|has\s+no|holds\s+no|have\s+no)\s+"
    r"(?P<det>(?:an?|the|any|no|its|real|true)\s+)?(?P<mods>(?:[A-Za-z-]+\s+){0,3}?)"
    r"(?P<noun>advantages?|moats?|edge|pricing\s+power|competitive\s+position|franchise|scale\s+benefit|cost\s+lead|barrier\s+to\s+entry)\b")
_DEGREE = frozenset('durable lasting sustainable sustained structural significant real true clear meaningful strong lasting enduring '
                    'persistent considerable material notable genuine large big the an a any no its such that this their other further '
                    'lasting lasting'.split())
_COMPARED = re.compile(r"\b(?:over|against|than|versus|vs|relative\s+to|compared\s+(?:with|to)|beside|unlike)\s+(?:the\s+)?(?-i:[A-Z])|"
                       r"\b(?:except|but|although|though|while|whereas|until|before|since|once|formerly|previously|no\s+longer|used\s+to|"
                       r"by\s+FY|from\s+FY|in\s+FY|in\s+\d{4}|if|when|where|unless)\b", re.I)


def polarity_claims(sentence):
    """[(subject, topic words, +1 or -1)] for the sentences that say a company has or lacks an advantage, a moat, an edge or pricing power."""
    out = []
    if _COMPARED.search(sentence):
        return out
    for m in _ADVANTAGE.finditer(sentence):
        verb = m.group('verb').lower()
        det = (m.group('det') or '').strip().lower()
        negative = bool(re.search(r"\bnot\b|n't|\bnever\b|\blacks?\b|\bno\b", verb)) or det == 'no'
        topic = {_stem(w) for w in re.findall(r"[A-Za-z]+", m.group('mods') + ' ' + m.group('noun')) if w.lower() not in _DEGREE}
        scope = re.match(r"\s+(?:in|on|from|within|across|for|of|outside|beyond|with)\s+((?:[A-Za-z-]+\s*){1,3})", sentence[m.end():])
        if scope:              # "an advantage in pricing" is the pricing advantage, not the cost one
            topic |= {_stem(w) for w in re.findall(r"[A-Za-z]+", scope.group(1)) if w.lower() not in _ARTICLES}
        out.append((m.group('subj').strip(), frozenset(topic), -1 if negative else 1))
    return out


def _ledger_issues(units, pool, traced):
    """Two sentences, anywhere in the report, that cannot both hold: opposite directions of one line over one span, two values for one
    line in one year and case that no word tells apart, or a company said to hold and to lack the same advantage. The checks read
    each sentence alone; this reads them against each other. What it leaves to the reviewer: a contradiction in other words (a
    "wide" moat and "no" moat of a different noun, a rise said in a figure-free clause beside a fall said in a chart title), and any
    claim about the same subject made in a comparison or a time frame (it keeps no sentence that names a rival, a year or "no longer")."""
    from . import report_trace as RT
    issues = []
    # 1. opposite directions of one line over one span
    claims = {}
    for section, kind, text, _ in units:
        if kind in ('heading', 'exhibit', 'placeholder'):
            continue
        for sentence in RT.split_sentences(text):
            found = []
            RT.direction_problems(pool, sentence, collect=found)
            for target, lines, span, claim, negative, phrase in found:
                if claim == 0:
                    continue
                claims.setdefault((target, lines, span), []).append((claim, negative, f'{section}: {sentence[:120]}'))
    opposed = []
    for key, rows in claims.items():
        for i, (a, na, ta) in enumerate(rows):
            for b, nb, tb in rows[i + 1:]:
                if ta != tb and ((a == -b and not na and not nb) or (a == b and na != nb)):
                    opposed.append(f'{key[0]} {" ".join(sorted(key[1]))} FY{key[2][0]} to FY{key[2][1]}: "{ta}" against "{tb}"')
    if opposed:
        issues.append(_report_issue('contradiction-direction', 'major', 'Two sentences say opposite things about the same line over the same '
                                    'years (one that it rose, the other that it fell).', 'Say it once, the way the series goes, or '
                                    'name the span each sentence means.', list(dict.fromkeys(opposed))))
    # 2. two values for one line in one year and case
    seen, clash = {}, []
    for row in traced:
        info = row.get('ledger')
        if not info:
            continue
        subjects, metrics, case, years, unit, number, tol, entry = info
        if not metrics or unit not in ('usd', 'usd_ps', 'pct', 'x') or entry.kind != 'level' or entry.tokens or entry.basis or entry.sub or \
                len(years) > 1 or len(subjects) != 1 or _LEDGER_SKIP.search(row['sentence']):
            continue
        for number_b, tol_b, sentence_b, section_b, entry_b in seen.get((subjects, metrics, case, years, unit), []):
            if abs(number - number_b) > tol + tol_b + 1e-9 and entry is not entry_b and row['sentence'] != sentence_b:
                clash.append(f'{row["figure"]} ({row.get("section")}): "{row["sentence"][:100]}" against "{sentence_b[:100]}" ({section_b})')
        seen.setdefault((subjects, metrics, case, years, unit), []).append((number, tol, row['sentence'], row.get('section'), entry))
    if clash:
        issues.append(_report_issue('contradiction-value', 'major', 'Two sentences give two values for one line, year and case.',
                                    'Give the one value the model holds, or name what tells the two apart (the case, the year, the basis).',
                                    list(dict.fromkeys(clash))))
    # 3. a company said to hold and to lack the same advantage
    held = {}
    for section, kind, text, _ in units:
        if kind not in ('p', 'item', 'quote'):
            continue
        for sentence in RT.split_sentences(text):
            for subject, topic, sign in polarity_claims(sentence):
                if re.fullmatch(r'(?i)the\s+(?:company|firm|business|retailer|group)', subject):
                    subject = pool.company          # "the company" is the company the report values
                else:
                    subject = next(iter(RT.named_subjects(pool, subject)), subject)
                held.setdefault(str(subject).lower(), []).append((topic, sign, f'{section}: {sentence[:120]}'))
    split = []
    for subject, rows in held.items():
        for i, (topic, sign, text) in enumerate(rows):
            for topic_b, sign_b, text_b in rows[i + 1:]:
                if sign != sign_b and text != text_b and (topic <= topic_b or topic_b <= topic):
                    split.append(f'{subject}: "{text}" against "{text_b}"')
    if split:
        issues.append(_report_issue('contradiction-claim', 'major', 'One section says a company holds an advantage and another says it holds none.',
                                    'Hold one view and state it once; argue the case against it in its own paragraph.', list(dict.fromkeys(split))))
    return issues


def _units_of(display):
    from . import report_trace as RT
    found = list(RT.figures(display))
    return found[0].units if found else ()


def bold_fragments(draft):
    """Bold spans that are not a complete claim: shorter than four words, or not a whole sentence (a label, a hedge, a
    lone number, the start of a sentence that runs on in roman). The dialect's own labels are exempt."""
    out = []
    for section, kind, text in report_paragraphs(draft):
        if kind not in PROSE_KINDS:
            continue
        for m in re.finditer(r'\*\*(?=\S)(.+?)(?<=\S)\*\*', text):
            span = m.group(1).strip()
            if span in REPORT_BOLD_LABELS:
                continue
            before, after = text[:m.start()].rstrip('* \t').rstrip(), text[m.end():].lstrip()
            starts = not before or before.endswith(('.', '!', '?', ':', ')')) or re.search(r'\(\w+\)$|^\d+\.$', before)
            # The bold ends the sentence, or what follows in roman only adds to a complete clause (", by 45% against 36%").
            ends = span.endswith(('.', '!', '?', ':', ',', ';')) or re.match(r'^(?:[.!?:,;]|\(sections?\b[^)]*\)\.?|$)', after)
            words = re.sub(r'[*_]', '', span).split()
            hedge = re.search(r'\b(?:may|might|perhaps|possibly|could)\b', span, re.I) and not span.endswith(('.', '!', '?'))
            if len(words) < REPORT_BOLD_MIN_WORDS or not starts or not ends or not _finite_verb(span) or hedge:
                out.append(f'{span[:80]} ({section})')
    return out


_AUX = {'is', 'are', 'was', 'were', 'be', 'been', 'has', 'have', 'had', 'do', 'does', 'did', 'can', 'will', 'would',
        'should', 'must', 'needs', 'need', 'takes', 'took', 'gives', 'gave', 'makes', 'made', 'leaves', 'left', 'keeps', 'kept',
        'carries', 'carry', 'earns', 'earn', 'pays', 'paid', 'sets', 'set', 'puts', 'put', 'holds', 'held', 'grew', 'grows',
        'rose', 'rises', 'fell', 'falls', 'won', 'wins', 'lost', 'loses', 'requires', 'require', 'turns', 'lifts', 'adds',
        'add', 'supplies', 'supply', 'stands', 'stand', 'comes', 'come', 'goes', 'go', 'sells', 'sell', 'buys', 'buy',
        'leads', 'led', 'trails', 'beats', 'beat', 'outgrew', 'owns', 'own', 'spends', 'spent', 'shows', 'show', 'think',
        'reads', 'read', 'means', 'mean', 'lies', 'depends', 'depend', 'remains', 'remain', 'stays', 'stay', 'moves', 'move'}


def _finite_verb(span):
    """True when a bold span reads as a clause: it holds an auxiliary or a common verb, or a word ending in -ed."""
    words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z-]*", span.replace("'s", '').replace('’s', ''))]
    not_verbs = {'this', 'its', 'his', 'us', 'plus', 'less', 'versus', 'series', 'sales', 'earnings', 'business', 'analysis',
                 'basis', 'others', 'markets', 'stores', 'shares', 'lines', 'years', 'costs', 'margins', 'returns', 'risks'}
    return any(w in _AUX or (len(w) > 4 and w.endswith('ed')) or (len(w) > 3 and w.endswith('s') and not w.endswith('ss') and
               w not in not_verbs) for w in words[1:]) or bool(words and words[0] in ('we', 'it', 'they') and len(words) > 1)


_ABBREVIATIONS = re.compile(r'\b(?:U\.S|U\.K|Inc|Corp|Co|Ltd|vs|e\.g|i\.e|No|St|approx|Mr|Ms|Dr|Jr|Sr|etc)\.')
_SENTENCE_SPLIT = re.compile(r'(?<=[.!?])["”)]?\s+(?=[A-Z"“‘(\[$\d])')
_QUOTED = re.compile(r'"[^"\n]{1,600}"|“[^”\n]{1,600}”')


def report_sentences(text):
    """The sentences of one paragraph (abbreviations such as U.S. and Inc. do not end one)."""
    protected = _ABBREVIATIONS.sub(lambda m: m.group(0).replace('.', '․'), text or '')
    return [part.replace('․', '.').strip() for part in _SENTENCE_SPLIT.split(protected) if part.strip()]


def _figure_count(text):
    from . import report_trace as RT
    return len(list(RT.figures(text)))


def _words(text):
    return len(re.sub(r'[*_]', '', text or '').split())


def style_problems(text):
    """The voice problems one piece of the writer's text holds, as (check id, fragment): conclusion labels, coined method
    terms, the first person (quotations of others are left out) and navigation inside the sentence. The edit that
    answers a finding may not add any of them."""
    out = []
    for pattern, why in REPORT_BANNED_LABELS:
        out += [('banned-labels', f'{m.group(0).strip()}: {why}') for m in re.finditer(pattern, text, re.I | re.M)]
    out += [('banned-terms', term) for pattern, term in REPORT_BANNED_TERMS for _ in re.finditer(pattern, text, re.I)]
    unquoted = _QUOTED.sub('""', text)
    out += [('first-person', m.group(0)) for m in REPORT_FIRST_PERSON.finditer(unquoted)]
    out += [('prose-navigation', m.group(0)) for m in REPORT_NAVIGATION.finditer(text)]
    return out


_NOT_SHEETS = {'balance', 'fact', 'term', 'data', 'work', 'cheat', 'time', 'score', 'spread', 'income', 'cash', 'answer', 'tax', 'rate',
               'price', 'order', 'call', 'rap', 'bid', 'ask', 'summary'}


def sheet_problems(text, names=()):
    """Mentions of a workbook sheet or tab in a sentence (rule 11: no sheet names in prose). ``names`` are the workbook's own sheet
    names (its keys file lists them), so a sheet outside the six the pattern knows is read too; "the Valuation sheet", a capitalised
    word before "sheet" or "tab" after "the", is read as a sheet name when it is not an accounting word ("the balance sheet")."""
    out = []
    for name in dict.fromkeys(n for n in names or () if isinstance(n, str) and n.strip()):
        n = re.escape(name.strip())
        for m in re.finditer(r'(?-i:\b%s)\s+(?:sheet|tab|worksheet)s?\b|\b(?:sheet|tab|worksheet)\s+(?:named\s+|called\s+)?["\u201c\']?(?-i:%s)\b'
                             % (n, n), text or '', re.I):
            out.append(m.group(0))
    for m in re.finditer(r'\bthe\s+(?-i:([A-Z][A-Za-z]{2,}(?:\s+[A-Z][A-Za-z]{2,})?))\s+(?:sheet|tab|worksheet)\b', text or '', re.I):
        if m.group(1).split()[0].lower() not in _NOT_SHEETS and m.group(0) not in out:
            out.append(m.group(0))
    return out


def code_style_problems(where, text):
    """``style_problems`` for text that code writes. A source line names the model sheet it draws on ("Model sheet:
    Inputs.", rule 11: each exhibit names its source and its sheet); that is a source, not navigation inside a sentence."""
    if str(where).endswith(' title'):
        text = re.sub(r'^\s*Table\s+[A-Z]\d+\.\s*', '', text)      # the appendix table's own number is its label
    found = style_problems(text)
    if 'label' in str(where) and len(text.split()) <= 2:
        found = [(check, fragment) for check, fragment in found if check != 'banned-labels']   # a cell reading "Net" is no conclusion
    if 'source' in str(where) or 'note' in str(where) or 'subtitle' in str(where):
        # an exhibit's source, note or subtitle may name the model sheet that holds what the chart leaves out (rule 11)
        found = [(check, fragment) for check, fragment in found
                 if not (check == 'prose-navigation' and re.search(r'\bsheet\b', fragment, re.I))]
    return found


def _tldr_issues(draft):
    """Page 1 (v0.17): the answer box opens with a bold TL;DR of three short sentences; an abstract-style paragraph of about
    120 words follows; key takeaways are optional, at most four short bullets."""
    first = draft.split('\n## ', 1)[0]
    at = first.find('[[contents]]')
    page1 = first[:at] if at >= 0 else first
    items = []
    box, current = [], []
    for line in page1.split('\n') + ['']:
        if line.lstrip().startswith('>'):
            text = line.lstrip()[1:].strip()
            if text:
                current.append(text)
            elif current:
                box.append(' '.join(current))
                current = []
        elif current:
            box.append(' '.join(current))
            current = []
    tldr = next((p for p in box if re.match(r'\*\*TL;DR:\*\*', p)), None)
    if tldr is None or box[0] is not tldr:
        items.append('the answer box must open with "**TL;DR:**" and three bold sentences')
    else:
        body = tldr[len('**TL;DR:**'):].strip()
        spans = [m.group(1).strip() for m in re.finditer(r'\*\*(?=\S)(.+?)(?<=\S)\*\*', body)]
        rest = re.sub(r'\*\*(?=\S).+?(?<=\S)\*\*', '', body).strip()
        if len(spans) != REPORT_TLDR_SENTENCES or rest:
            items.append(f'the TL;DR is {len(spans)} bold sentences' + (' and some plain text' if rest else '') +
                         f'; it takes exactly {REPORT_TLDR_SENTENCES}, all bold')
        for span in spans:
            if len(report_sentences(span)) > 1:
                items.append(f'a TL;DR bold span holds {len(report_sentences(span))} sentences; each of the {REPORT_TLDR_SENTENCES} holds '
                             f'exactly one: {span[:70]}')
            if _words(span) > REPORT_TLDR_WORDS:
                items.append(f'a TL;DR sentence has {_words(span)} words, over {REPORT_TLDR_WORDS}: {span[:70]}')
            if _figure_count(span) > REPORT_TLDR_FIGURES:
                items.append(f'a TL;DR sentence holds {_figure_count(span)} figures, over {REPORT_TLDR_FIGURES}: {span[:70]}')
    debate = re.search(r'^###\s+The debate\b', page1, re.M)
    head = page1[:debate.start()] if debate else page1
    abstract, summaries = None, []
    for section, kind, text in report_paragraphs(head):
        if kind == 'p' and not text.startswith(('*', '[[', '#')):
            summaries.append(text)
    abstract = summaries[0] if summaries else None
    low, high = REPORT_ABSTRACT_WORDS
    if len(summaries) > 1:
        items.append(f'{len(summaries)} summary paragraphs between the answer box and the debate; exactly one, of about 120 words '
                     f'({low} to {high}): the second begins "{summaries[1][:60]}"')
    if abstract is None:
        items.append(f'an abstract-style summary paragraph of about 120 words ({low} to {high}) after the answer box')
    elif not low <= _words(strip_citations(abstract)) <= high:
        items.append(f'the summary paragraph has {_words(strip_citations(abstract))} words; it takes about 120 ({low} to {high})')
    label = re.search(r'^\*\*Key takeaways:\*\*\s*$', page1, re.M)
    if label:
        rest = page1[label.end():].split('\n')
        taken = []
        for line in rest:
            if not line.strip():
                if taken:
                    continue
                continue
            m = re.match(r'^\s*(?:[-*+]|\d+[.)])\s+(.*)$', line)
            if not m:
                break
            taken.append(strip_citations(m.group(1)))
        if len(taken) > REPORT_TAKEAWAYS_MAX:
            items.append(f'{len(taken)} key takeaways; at most {REPORT_TAKEAWAYS_MAX}, and optional')
        if not taken:
            items.append('"Key takeaways:" with no bullets under it (the label is optional; leave it out)')
        for text in taken:
            plain = text.replace('**', '')
            if _words(plain) > REPORT_TLDR_WORDS or _figure_count(plain) > REPORT_TLDR_FIGURES:
                items.append(f'a key takeaway over {REPORT_TLDR_WORDS} words or {REPORT_TLDR_FIGURES} figures: {plain[:70]}')
    if items:
        return [_report_issue('tldr-takeaways', 'major', 'Page 1 lacks the TL;DR, the abstract paragraph or the optional key '
                              'takeaways in the shape the style sets (rule 4).',
                              'Open the answer box with "**TL;DR:**" and three bold sentences of at most 25 words and two '
                              'figures; follow the tiles with one paragraph of about 120 words; key takeaways, if any, are at '
                              'most four short bullets.', items)]
    return []


_NOTICE_PARAGRAPH = re.compile(r'(?m)^\W*Notice\.[^\n]*(?:\n(?!\s*\n)[^\n]*)*')


def closing_notice_text(reading):
    """The closing notice's own paragraph in the reading copy ("Notice. An AI system wrote ..."), or ''."""
    match = _NOTICE_PARAGRAPH.search(reading or '')
    return match.group(0) if match else ''


REPORT_HEDGES = re.compile(r'\b(?:may|might|could|likely|suggest(?:s|ed|ing)?|tend(?:s|ed|ing)?)\b')   # the corpus's hedge words
_EXHIBIT_CITE = re.compile(r'\bExhibits?\s+\{[a-z0-9_]+\}(?:\s*(?:,|and|to|or)\s*\{[a-z0-9_]+\})*')


def _limit_issues(units, body, sentences, words):
    """The measured limits of house style v0.17 (rules 5 and 12; the Mauboussin corpus in mauboussin-style.md), each
    advisory: sentence length (mean and median), paragraph size and hedge words. They are read
    over the body only, and only over a body of REPORT_MEASURE_MIN_WORDS words or more. The share of sentences over 30 words,
    the longest sentence, the figures a sentence and the bullets are checked beside them (``_voice_issues``)."""
    if words < REPORT_MEASURE_MIN_WORDS:
        return []
    out = []
    lengths = sorted(len(s.split()) for _, s in sentences)
    if lengths:
        mean = sum(lengths) / len(lengths)
        median = (lengths[len(lengths) // 2] + lengths[(len(lengths) - 1) // 2]) / 2.0
        items = []
        if not REPORT_SENTENCE_MEAN[0] <= mean <= REPORT_SENTENCE_MEAN[1]:
            items.append(f'sentences average {mean:.1f} words; the band is {REPORT_SENTENCE_MEAN[0]} to {REPORT_SENTENCE_MEAN[1]} '
                         '(near 18.1)')
        if not REPORT_SENTENCE_MEDIAN[0] <= median <= REPORT_SENTENCE_MEDIAN[1]:
            items.append(f'the median sentence is {median:.1f} words; the band is {REPORT_SENTENCE_MEDIAN[0]:g} to '
                         f'{REPORT_SENTENCE_MEDIAN[1]:g} (near 17)')
        if items:
            out.append(_report_issue('sentence-length', 'minor', 'Sentence length is off the measured band (rule 12).',
                                     'One claim a sentence, in plain connectors: split the long ones and join the fragments.', items))
    paragraphs = [text for _, kind, text in body if kind == 'p']
    if paragraphs:
        size = sum(len(t.split()) for t in paragraphs) / len(paragraphs)
        count = sum(len(report_sentences(t)) for t in paragraphs) / len(paragraphs)
        items = []
        if not REPORT_PARAGRAPH_WORDS[0] <= size <= REPORT_PARAGRAPH_WORDS[1]:
            items.append(f'paragraphs average {size:.0f} words; the band is {REPORT_PARAGRAPH_WORDS[0]} to '
                         f'{REPORT_PARAGRAPH_WORDS[1]} (near 64)')
        if not REPORT_PARAGRAPH_SENTENCES[0] <= count <= REPORT_PARAGRAPH_SENTENCES[1]:
            items.append(f'paragraphs average {count:.1f} sentences; the band is {REPORT_PARAGRAPH_SENTENCES[0]} to '
                         f'{REPORT_PARAGRAPH_SENTENCES[1]} (about 3.5)')
        if items:
            out.append(_report_issue('paragraph-size', 'minor', 'Paragraphs are off the measured size (rule 5).',
                                     'A topic claim, the evidence and a brief implication: about 64 words and 3.5 sentences.', items))
    hedges = sum(len(REPORT_HEDGES.findall(_QUOTED.sub('""', text))) for _, kind, text in body if kind in ('p', 'item'))
    for check, count, band, what, rule, fix in (
            ('hedge-rate', hedges, REPORT_HEDGES_PER_1000, 'hedge words (may, might, could, likely, suggest, tend)', 'rule 12',
             'State a hedge once, on a forecast or a causal link, and none on a reported fact; near 3.3 per 1,000 words.'),):
        rate = 1000.0 * count / words
        if not band[0] <= rate <= band[1]:
            out.append(_report_issue(check, 'minor', f'The body holds {rate:.1f} {what} per 1,000 words; the band is {band[0]:g} to '
                                     f'{band[1]:g} ({rule}).', fix, [f'{count} {what.split(" (")[0]} in {words:,} words of body']))
    return out


# The price's required path is the base case's margins plus an amount that grows evenly to the last forecast year, so it keeps
# the base case's year-to-year shape (exhibits review 7; rule 4). Prose that has it rise or fall by the same or an equal amount
# each year describes another path and is false. Only a sentence that is about the price's requirement and a margin or a path is read.
_EVEN = r'(?:the\s+same|an?\s+equal|equal|an?\s+identical|identical|an?\s+(?:constant|fixed|uniform)|constant|fixed|uniform)'
_EVEN_UNIT = (r'(?:amounts?|number\s+of\s+(?:percentage\s+)?points|(?:percentage\s+)?points?|steps?|increments?|increases?|rises?|'
              r'decreases?|declines?|reductions?|cuts?|changes?|gains?|drops?|moves?)')
_EVERY_YEAR = r'(?:(?:each|every|per|a)\s+(?:single\s+)?(?:fiscal\s+)?year|annual(?:ly)?|yearly|year\s+by\s+year|year\s+after\s+year)'
_EVEN_PATH = re.compile(
    rf'\b{_EVEN}\s+(?:annual\s+|yearly\s+)?{_EVEN_UNIT}\s+{_EVERY_YEAR}|'
    rf'\b(?:each|every)\s+year\s*,?\s+by\s+{_EVEN}\b|'
    r'\bequal\s+(?:annual|yearly)\s+(?:amounts?|increases?|steps?|rises?|increments?)\b', re.I)
# "in equal steps" says the path rises; "the same points every year" alone may describe a level path (every year of the forecast
# moved by the same amount), so it counts only beside a word for rising or falling.
_EVEN_STEPS = re.compile(r'\bin\s+equal\s+(?:annual\s+|yearly\s+)?(?:steps?|increments?|amounts?|stages?|instalments?|installments?)\b', re.I)
_PATH_DIRECTION = re.compile(r'\b(?:ris(?:e|es|ing)|rose|risen|increas\w*|climb\w*|grow\w*|gain\w*|fall\w*|fell|declin\w*|decreas\w*|drop\w*|'
                        r'ramp\w*|step\w*\s+(?:up|down)|lift\w*|rais\w*|lower\w*)\b', re.I)
_PATH_SUBJECT = re.compile(r'\bprice\b|\brequir\w*|\bneeds?\b', re.I)
_PATH_OBJECT = re.compile(r'\bmargins?\b|\bpaths?\b|\bramp\w*|\bbase\s+case', re.I)


_REQUIRES_MARGIN = re.compile(r'\b(?:needs?|requires?|required|requirement|implies)\b[^.;]{0,90}?\d[\d.]*\s?%|'
                              r'\d[\d.]*\s?%[^.;]{0,60}?\b(?:margin)\b[^.;]{0,40}?\b(?:needed|required)\b', re.I)
_NAMES_PATH = re.compile(r"\bpaths?\b|\bbase\s+case(?:'s|\u2019s)?\s+margins\b|\bgrows?\s+evenly\b|\b(?:raised|lowered|adjusted)\s+by\b|"
                         r"\bevery\s+year\s+of\s+the\s+forecast\b", re.I)


def _required_path_issues(units):
    """Rule 4 (v0.17): every required margin, in the title and the key figures as in the body, names the path it is quoted on.
    Read on page 1 only (the title, the answer box, the summary paragraph, the debate sentence and the takeaways), where each
    sentence stands alone; a body sentence may lean on the one before it."""
    hits = []
    for section, kind, text, _ in units:
        if section != 'Opening' or kind not in ('heading', 'p', 'quote', 'item'):
            continue
        for sentence in report_sentences(text):
            if re.search(r'\bmargins?\b', sentence, re.I) and _REQUIRES_MARGIN.search(sentence) and not _NAMES_PATH.search(sentence):
                hits.append(sentence[:160])
    if not hits:
        return []
    return [_report_issue('path-unnamed', 'minor', 'A required margin on page 1 does not name the path it is quoted on (rule 4).',
                          'Say it with the path: "the price needs a 7.3% margin by FY2036 on the base case\'s margins raised by an '
                          'amount that grows evenly".', hits)]


def _heading_issues(draft, material):
    """Rule 5 (v0.17): the headings are the outline's numbered sections and a section carries no heading of its own. Flags, minor, a
    sub-heading or a bold run-in heading inside a numbered section. The outline's own headings are never counted; a numbered section
    the outline does not name (no kind tag, or an unknown one) is a major finding of its own, ``outline-untagged``."""
    items, numbered = [], False
    for line in read_form(draft).split('\n'):
        stripped = line.strip()
        if stripped.startswith('#'):
            level = len(stripped) - len(stripped.lstrip('#'))
            title = stripped.lstrip('#').strip()
            if level == 2:
                numbered = bool(re.match(r'\d+\.\s', title))
            elif level >= 3 and numbered:
                items.append(f'sub-heading inside a numbered section: {title[:80]}')
        elif numbered and re.match(r'^\*\*(?!Exhibit\b)[^*]{1,80}\*\*[.:]?(?:\s|$)', stripped):
            items.append(f'run-in heading: {stripped[:80]}')
    if not items:
        return []
    return [_report_issue('extra-headings', 'minor', 'A heading that is not one of the outline\'s numbered sections (rule 5): a section '
                          'carries no further headings of its own.', 'Fold the sub-heading into the section\'s prose, or move the '
                          'material to the outline section it belongs to.', items)]


def _uncited_exhibit_issues(draft):
    """Rule 10 (v0.17): each exhibit placed in a body section is cited in the prose once, as the subject of a sentence. Flags, minor,
    a placed body exhibit that no sentence cites (citing it in more than one paragraph is ``exhibit-read-twice``)."""
    placed, section = [], 'Opening'
    for line in read_form(draft).split('\n'):
        stripped = line.strip()
        if stripped.startswith('## '):
            section = stripped[3:]
        elif section != 'Opening' and not section.startswith('Appendix'):
            match = _EXHIBIT_LINE.match(stripped)
            if match and match.group(1) not in [k for k, _ in placed]:
                placed.append((match.group(1), re.sub(r'\s*\{#[a-z_]+\}$', '', section)))
    cited = {key for _, kind, text in report_paragraphs(draft) if kind in ('p', 'item', 'quote')
             for m in _EXHIBIT_CITE.finditer(text) for key in re.findall(r'\{([a-z0-9_]+)\}', m.group(0))}
    missing = [f'Exhibit {{{key}}} ({section})' for key, section in placed if key not in cited]
    if not missing:
        return []
    return [_report_issue('exhibit-uncited', 'minor', 'An exhibit placed in the body that no sentence cites (rule 10).',
                          'Cite each exhibit once, with the exhibit as the subject of the sentence, two or three anchor values and '
                          'the economic reading stated once.', missing)]


def _path_wording_issues(units):
    """A sentence about what the price requires that has the path rise or fall by the same or an equal amount each year."""
    hits = []
    for section, kind, text, _ in units:
        if kind not in TEXT_KINDS:
            continue
        for sentence in report_sentences(text):
            found = _EVEN_STEPS.search(sentence) or (_EVEN_PATH.search(sentence) if _PATH_DIRECTION.search(sentence) else None)
            if found and _PATH_SUBJECT.search(sentence) and _PATH_OBJECT.search(sentence):
                hits.append(f'{found.group(0)} ({section}): {sentence[:150]}')
    if not hits:
        return []
    return [_report_issue('path-wording', 'major', 'The path the price requires is described as rising or falling by the same or an '
                          'equal amount each year (rule 4; exhibits review 7 found that false: the path keeps the base case\'s '
                          'year-to-year shape).',
                          'Write it as the base case\'s margins raised (or lowered) by an amount that grows evenly to FY20xx.', hits)]


def _foot_problems(reading, approved=False):
    """What the foot of page 1 lacks (v0.17, Disclosure): the AI line, the run, the writing and reviewing models and the closing
    sentence. When the owner's lines are approved, the "written with AI" words are no longer required."""
    paragraph = next((p for p in re.split(r'\n\s*\n', reading or '')
                      if re.search(r'valuation research|not investment advice|written with ai', p, re.I)
                      and not re.match(r'\W*Notice\.', p.strip())), None)
    if paragraph is None:
        return ['no foot paragraph on page 1']
    low = re.sub(r'\s+', ' ', paragraph).lower().strip('*_ \n')
    out = []
    phrase = 'valuation research written with ai from public documents and the model'
    if not approved and phrase not in low:
        out.append(f'the foot does not read "{phrase}"')
    elif approved and not ('valuation research' in low and 'from public documents and the model' in low):
        out.append('the foot does not name the public documents and the model')
    if not re.search(r'\brun\b', low):
        out.append('the foot does not name the run')
    for word in ('written by', 'reviewed by'):
        if word not in low:
            out.append(f'the foot does not name the {"writing" if word.startswith("w") else "reviewing"} model ("{word} ...")')
    if not low.endswith('not investment advice.'):
        out.append('the foot does not end "Not investment advice."')
    return out


def _voice_issues(material, draft, units, evidence_units):
    """The published voice's free checks (house style v0.17): number density, sentence length, navigation, coined terms,
    conclusion labels, the first person, the headings, lists, page 1 and the disclosure."""
    reading = material.get('reading') or ''
    issues = []
    # The text the writer's words are checked in: every unit, and the writer's evidence-table words.
    seen = []
    # A numbered section headed "Conclusion" or "Summary", or a "### Conclusion" or "### Summary" heading, is the plain closing
    # part the style asks for (v0.17); a run-in label ("Conclusion:"), an unnumbered "##" line and every modified or other
    # conclusion label ("Final assessment", "Executive summary") stay banned.
    closing = sum(1 for line in read_form(draft).split('\n')
                  if re.fullmatch(r'(?:##\s+\d+\.\s+|###\s+)(?:Conclusion|Summary)\s*(?:\{#conclusion\})?', line.strip(), re.I))
    sheets = material.get('sheet_names') or ()
    for section, kind, text, _ in list(units) + list(evidence_units):
        for check, fragment in style_problems(text) + [('prose-navigation', hit) for hit in sheet_problems(text, sheets)]:
            if check == 'banned-labels' and kind == 'heading' and closing and text.strip().lower() in ('conclusion', 'summary'):
                closing -= 1
                continue
            seen.append((check, f'{fragment} ({section}, {kind}): {text[:100]}'))
        if kind in ('p', 'item', 'quote'):
            # A letter is a number in disguise: "Appendix B lists the debt" points the reader somewhere (rule 11).
            seen += [('prose-navigation', f'{m.group(0)} ({section}, {kind}): {text[:100]}') for m in re.finditer(r'\bAppendix\s+[A-Z]\b(?!\.\s)', text)]
    meanings = {
        'banned-labels': ('major', 'A label stands in for the conclusion (owner, 29 November 2026: "super AI-written").',
                          'State the conclusion plainly in the prose, with its figures; no "the read", "my read", "bottom '
                          'line", "assessment", "verdict", "key insight" or "takeaway" as a label.'),
        'banned-terms': ('major', 'A coined method term in the prose (V5): the posts use none.',
                         'Say it in plain words: the margin the price needs, the base case\'s margins raised by an amount that grows '
                         'evenly to FY20xx, a range of error, and so on.'),
        'first-person': ('major', 'The first person in the prose: the report is neutral (owner, 29 November 2026).',
                         'Plain declarative statements with no "I", "my", "we" or "our"; name the subject.'),
        'prose-navigation': ('major', 'Navigation or drafting history inside a sentence: a section, case, proof, version or '
                             'appendix-table number, a sheet name (V4, V14).',
                             'Parentheses carry sources, not navigation; state the assumption and the alternative, never the '
                             'draft.')}
    for check, (severity, issue, fix) in meanings.items():
        hits = [item for c, item in seen if c == check]
        if hits:
            issues.append(_report_issue(check, severity, issue, fix, hits))
    # Number density and sentence length, over the body sections (page 1, the summary financials and the appendices are
    # exempt: the TL;DR, the takeaways and the tables carry the figures).
    body = [(section, kind, text) for section, kind, text, _ in units
            if section != 'Opening' and not section.startswith('Appendix') and kind in ('p', 'item', 'italic', 'source', 'table', 'footnote', 'html')]
    sentences = [(section, s) for section, kind, text in body for s in report_sentences(text)]
    counts = [(section, s, _figure_count(s)) for section, s in sentences]
    over = [f'{n} figures ({section}): {s[:150]}' for section, s, n in counts if n > REPORT_FIGURES_PER_SENTENCE]
    # Page 1 (the summary paragraph, which the body count leaves out) and every heading are held to the same limit.
    front = draft.split('\n## ', 1)[0]
    front = front[:front.find('[[contents]]')] if '[[contents]]' in front else front
    over += [f'{_figure_count(s)} figures (page 1): {s[:150]}' for section, kind, text in report_paragraphs(front)
             if kind in ('p', 'italic', 'source') and not text.startswith(('**', '[[', '#')) for s in report_sentences(strip_citations(text))
             if _figure_count(s) > REPORT_FIGURES_PER_SENTENCE]
    over += [f'{_figure_count(text)} figures (heading): {text[:150]}' for section, kind, text, _ in units
             if kind == 'heading' and _figure_count(text) > REPORT_FIGURES_PER_SENTENCE]
    if over:
        issues.append(_report_issue('figure-density', 'major', f'Sentences with more than {REPORT_FIGURES_PER_SENTENCE} '
                                    'figures: one fact a sentence, the exhibit carries the rest (V2).',
                                    'Keep the one or two figures the claim rests on and point to the exhibit for the rest.', over))
    if counts:
        mean = sum(n for _, _, n in counts) / len(counts)
        heavy = sum(1 for _, _, n in counts if n >= 3) / len(counts)
        if mean > REPORT_FIGURES_MEAN or heavy > REPORT_FIGURES_3PLUS_SHARE:
            issues.append(_report_issue(
                'figure-share', 'minor', 'The body carries too many figures a sentence (V2).',
                'Move readings, variants and thresholds to the exhibits; at most 0.6 figures a sentence on average and 5% of '
                'sentences with three or more.', [f'{mean:.2f} figures a sentence (limit {REPORT_FIGURES_MEAN}); '
                                                  f'{100 * heavy:.0f}% of sentences hold three or more (limit '
                                                  f'{int(100 * REPORT_FIGURES_3PLUS_SHARE)}%)']))
        lengths = [(section, s, len(s.split())) for section, s in sentences]
        long = [f'{n} words ({section}): {s[:120]}' for section, s, n in lengths if n > REPORT_SENTENCE_MAX]
        share = sum(1 for _, _, n in lengths if n > 30) / len(lengths)
        if long or share > REPORT_OVER30_SHARE:
            issues.append(_report_issue(
                'long-sentences', 'minor', 'Sentences too long (V3).', 'One claim a sentence; none over 40 words and at most '
                f'{int(100 * REPORT_OVER30_SHARE)}% over 30.', long + ([f'{100 * share:.0f}% of sentences run over 30 words (limit '
                                        f'{int(100 * REPORT_OVER30_SHARE)}%)'] if share > REPORT_OVER30_SHARE else [])))
    # Headings are plain and short; lists are for parallel items only; prose interprets each exhibit once.
    numbered = [text for section, kind, text in report_paragraphs(draft) if kind == 'heading' and re.match(r'^\d+\.\s', text)]
    plain = [re.sub(r'^\d+\.\s+|\s*\{#[a-z_]+\}\s*$', '', text) for text in numbered]
    bad = [f'{h} ({len(h.split())} words)' for h in plain if len(h.split()) > REPORT_HEADING_WORDS or h.endswith(('?', '.'))]
    with_figure = [h for h in plain if _figure_count(h)]
    if plain and len(with_figure) / len(plain) > REPORT_HEADING_FIGURE_SHARE:
        bad += [f'{h} (a figure in the heading; at most one heading in five)' for h in with_figure]
    if bad:
        issues.append(_report_issue('heading-shape', 'minor', 'Headings are plain and descriptive: at most 8 words, not a '
                                    'question or a sentence, a figure in at most one in five.',
                                    'Name the subject of the section.', bad))
    words = sum(len(text.split()) for _, _, text in body)
    bullets = sum(1 for _, kind, _ in body if kind == 'item')
    if words >= REPORT_MEASURE_MIN_WORDS and 1000.0 * bullets / words > REPORT_BULLETS_PER_1000:
        issues.append(_report_issue('bullet-use', 'minor', 'Many bullets: lists are for genuinely parallel items only (rule 5: at '
                                    f'most {REPORT_BULLETS_PER_1000} per 1,000 words of body, outside the page-1 key takeaways).',
                                    'Write the reasoning as prose paragraphs.',
                                    [f'{1000.0 * bullets / words:.1f} bullets per 1,000 words (limit {REPORT_BULLETS_PER_1000})']))
    issues += _limit_issues(units, body, sentences, words)
    issues += _path_wording_issues(units)
    issues += _required_path_issues(units)
    issues += _heading_issues(draft, material)
    issues += _uncited_exhibit_issues(draft)
    mentions = {}
    for section, kind, text, _ in units:
        if section != 'Opening' and kind in ('p', 'item'):
            for m in re.finditer(r'\bExhibit\s+\{([a-z0-9_]+)\}', text):
                mentions.setdefault(m.group(1), set()).add(text[:60])
    twice = [f'Exhibit {{{key}}} is read in {len(where)} paragraphs' for key, where in mentions.items() if len(where) > 1]
    if twice:
        issues.append(_report_issue('exhibit-read-twice', 'minor', 'The prose interprets an exhibit more than once (rule 10).',
                                    'Interpret each exhibit once, where it is placed.', twice))
    issues += _tldr_issues(draft)
    # Disclosure: the closing notice in the brand's words and the AI-written notice; no "hand-built prototype" line. Each
    # required phrase is looked for in the notice paragraph itself (a phrase on page 1 does not stand in for it), and no
    # author or holdings line stands anywhere in the copy or the draft.
    notice = closing_notice_text(reading)
    low = notice.lower()
    ai_phrases = ('an ai system wrote', 'public filings, market data and the attached model', 'valuation research')
    missing = [phrase for phrase in REPORT_NOTICE_PHRASES
               if phrase not in low and not (phrase in ai_phrases and material.get('owner_lines_approved'))]
    if not notice:
        missing = ['the closing notice paragraph ("Notice. ...")'] + missing
    else:
        # The notice also states the data date and the price date (v0.17, Disclosure).
        if not re.search(r'\bdata\s+as\s+of\s+\S', low):
            missing.append('the data date ("Data as of ...")')
        if not re.search(r'\bprice\b[^.]{0,40}\b(?:close|as\s+of)\b', low):
            missing.append('the price date ("price at the ... close")')
    hand = [m.group(0) for m in REPORT_PROTOTYPE_LINE.finditer(reading)]
    hand += [m.group(0).strip() for m in REPORT_NOTICE_REMOVED.finditer(reading)]
    hand += [m.group(0).strip() for m in REPORT_NOTICE_REMOVED.finditer(draft) if m.group(0).strip() not in hand]
    if missing or hand:
        issues.append(_report_issue('ai-notice', 'major', 'The closing notice is missing or wrong: it says an AI system wrote '
                                    'the report from public filings, market data and the attached model, as valuation research '
                                    'and not investment advice, and carries the brand\'s disclaimer wording; it claims no '
                                    'author\'s views and states no holdings; no byline or holdings line stands anywhere; a '
                                    'pipeline-written report is not hand-built.',
                                    'Python writes the closing notice; restore it, and drop any "hand-built prototype", '
                                    '"views are the author\'s own", byline or holdings line.',
                                    [f'missing from the notice paragraph: {phrase}' for phrase in missing] +
                                    [f'"{x}" in a pipeline report' for x in hand]))
    foot = _foot_problems(reading, material.get('owner_lines_approved'))
    if foot:
        issues.append(_report_issue('ai-foot', 'major', 'The foot of page 1 lacks what the disclosure asks of it: "Valuation research '
                                    'written with AI from public documents and the model", the run and the writing and reviewing '
                                    'models, and a last sentence, "Not investment advice."',
                                    'Python writes the foot of page 1; restore it.', foot))
    return issues



_TABLE_REF = re.compile(r'\b[Tt]ables?\s+((?:[A-Z]?\d+)(?:\s*(?:,|and|to|or)\s*[A-Z]?\d+)*)')


def _reference_issues(material, draft, prose):
    """Exhibits, sections, appendices and appendix tables named in the writer's text exist (rule 5)."""
    placed = set(material.get('placed') or [])
    if material.get('available') is not None:
        # An exhibit line whose key the catalog and the accepted evidence tables do not hold draws no title, so a
        # reference to it points at nothing: it is a broken reference as well as an unknown exhibit.
        placed &= set(material['available'])
    unknown = []
    for m in re.finditer(r'\bExhibits?\s+\{([^}\n]{0,60})\}', draft):
        key = m.group(1)
        if not re.fullmatch(r'[a-z0-9_]+', key):
            unknown.append(f'Exhibit {{{key}}}: a key is lower case letters, digits and underscores')
        elif key not in placed:
            unknown.append(f'Exhibit {{{key}}}')
    for group in re.findall(r'\bExhibits\s+((?:\{[^}\n]{1,60}\}(?:\s*,\s*|\s+and\s+|\s+to\s+)?)+)', draft):
        for key in re.findall(r'\{([^}\n]{1,60})\}', group):
            if key not in placed and f'Exhibit {{{key}}}' not in unknown:
                unknown.append(f'Exhibit {{{key}}}')
    for m in re.finditer(r'\bExhibits?\s+(\d+)\b', strip_citations(draft)):
        unknown.append(f'Exhibit {m.group(1)}: exhibits are named by key ("Exhibit {{key}}"); Python numbers them')
    for m in re.finditer(r'\b(?:Figures?|Fig\.|Charts?|Graphs?|Panels?|Plots?|Illustrations?)\s+(?:\d+|\{[^}\n]{0,60}\})', strip_citations(draft)):
        unknown.append(f'{m.group(0)}: the report has exhibits only, named by key ("Exhibit {{key}}"); Python numbers them')
    numbered = {int(number) for number, _, _ in material.get('sections') or []}
    for match in re.finditer(r'\bsections?\s+(\d+)(?:\s*(?:,|and|to)\s*(\d+))*', prose, re.I):
        for number in re.findall(r'\d+', match.group(0)):
            if int(number) not in numbered:
                unknown.append(f'section {number}')
    letters = re.findall(r'^## Appendix ([A-Z])\b', read_form(draft), re.M)
    appendices = set(letters)
    for letter in re.findall(r'\bAppendix ([A-Z])\b', prose):
        if letter not in appendices:
            unknown.append(f'Appendix {letter}')
    # The appendices run A, B, C in order, each once, and all stand before the financial appendix code places after them.
    if letters != [chr(65 + i) for i in range(len(letters))]:
        unknown.append('appendix letters ' + ', '.join(letters) + ': they run A, B, C in order, none skipped or repeated')
    at = read_form(draft).find('[[financial-appendix]]')
    last = max((m.start() for m in re.finditer(r'^## Appendix [A-Z]\b', read_form(draft), re.M)), default=-1)
    if at >= 0 and last > at:
        unknown.append('an appendix placed after the financial appendix: [[financial-appendix]] follows the last appendix')
    tables = set(material.get('tables') or [])
    for m in _TABLE_REF.finditer(prose):
        for number in re.findall(r'[A-Z]?\d+', m.group(1)):
            label = number if number[0].isalpha() else 'F' + number
            if label not in tables:
                unknown.append(f'table {label} (the financial appendix has ' + (', '.join(sorted(tables)) or 'no numbered tables') + ')')
    if unknown:
        return [_report_issue('cross-reference', 'major', 'References to exhibits, sections, appendices or tables that do '
                              'not exist, or appendices out of order (rule 5).', 'Point each reference at a placed exhibit (by key), an existing '
                              'section or appendix, or a table of the financial appendix (F1, F2, ...); letter the appendices A, B, C in order '
                              'before the financial appendix.', unknown)]
    return []


_CODE_LABEL_SYNONYM = re.compile(r'\b(?:capex|buybacks?)\b', re.I)
_DISPLAY_RULE = re.compile(
    r'\b(?:exceeds?|above|below|under|over|more than|less than|at least|at most|beyond)\s+'
    r'(?:(?:plus or minus|\+/-|\u00b1)\s*)?\$?\d[\d,.]*\s?(?:x|%|bp|points?)?')


def _code_text_issues(material, pool):
    """What code writes, read like the writer's text: bans and internal words, dashes, and every figure traced."""
    from . import report_trace as RT
    items = []
    # A threshold is an analyst assumption, never evidence of a reported amount.
    # Verify every cell against the valuation, including the period and scenario price.
    monitor = material.get('monitoring_table') or {}
    thresholds = set()
    if monitor:
        if monitor['printed'] != monitor['expected']:
            items.append('The printed monitoring tests differ from the valuation thresholds, dates or case values.')
        else:
            thresholds = {row[0] for row in monitor['expected']}
    for entry in material.get('code_texts') or []:
        where, text = entry[0], entry[1]
        claims = entry[2] if len(entry) > 2 else ()
        b, d, v = _text_checks(text)
        items += [f'{where}: {x}' for x in b]
        items += [f'{where}: dash "{x}"' for x in d]
        items += [f'{where}: voice: {x}' for x in v]
        items += [f'{where}: {check}: {fragment}' for check, fragment in code_style_problems(where, text)]
        if pool is not None:
            # A figure code printed from a known source (a tile's fact, an exhibit's grid bound) is read against that
            # source alone: it must be the source's value at the printed rounding and unit, or it is a problem here.
            # The search of the run's facts is for every figure no claim names.
            text, wrong = RT.apply_claims(text, claims)
            items += [f'{where}: {x}' for x in wrong]
            # A display rule in a source line ("n.m.: the multiple exceeds 100x", "a margin beyond plus or minus
            # 100%") states a threshold, not a figure. "Up to" is not one: a grid bound it introduces is a claim.
            rules = _DISPLAY_RULE.sub(' ', text)
            items += [f'{where}: {row["figure"]}: {row["reason"]}' for row in RT.trace_text(pool, rules, where=where)
                      if row['status'] == 'untraced']
    # The words of every exhibit's labels and cells (table rows, series names, steps): the voice and the bans, no figures.
    for where, text in material.get('code_labels') or []:
        b, d, v = _text_checks(text)
        items += [f'{where}: {x}' for x in b] + [f'{where}: dash "{x}"' for x in d] + [f'{where}: voice: {x}' for x in v]
        items += [f'{where}: {check}: {fragment}' for check, fragment in code_style_problems(where, text)]
        if where == monitor.get('label') and text in thresholds:
            continue  # This full threshold has already matched the corresponding input verbatim.
        # A descriptive label or note ("Revenue of $999.9B in FY2026") prints a figure like a sentence does: it is traced like one.
        # (The appendix tables' labels and notes; an exhibit's own labels are read from its facts, not traced here.)
        if pool is not None and len(text.split()) >= 3 and re.search(r'\d', text) and not str(where).startswith('label of Exhibit'):
            # (Only amounts and percents: a count of years or a multiple in a note is a parameter the appendix prints, not a claim.)
            items += [f'{where}: {row["figure"]}: {row["reason"]}' for row in RT.trace_text(pool, text, where=where)
                      if row['status'] == 'untraced' and re.search(r'[$%\u20ac\u00a3]|\b(?:billion|million|percent)\b', row['figure'], re.I)]
    out = []
    if items:
        out.append(_report_issue('code-text', 'major', 'Text that code writes (a title, subtitle, source line, label, tile, '
                                 'the meta line or the financial appendix) breaks a rule (the bans, a dash, the voice rules: '
                                 'no first person, label, coined term or navigation) or prints a figure that traces to '
                                 'nothing.', 'A code fix (the writer cannot answer this).', items))
    # One name for each line (rule 10), across what code writes and the prose: graded as the prose's own check is.
    code = '\n'.join([entry[1] for entry in material.get('code_texts') or []] + [text for _, text in material.get('code_labels') or []])
    prose = report_prose(material.get('draft') or material.get('reading') or '')
    names = []
    # The short names code prints in its own labels and source lines ("Capex / revenue", "cash from operations less capex") are the
    # standard abbreviations of the prose's "capital expenditure" and "share repurchases": the code's own synonym, which the writer
    # neither introduced nor can change. The prose's own two-names check still reads the writer's words.
    code_names = _CODE_LABEL_SYNONYM.sub(' ', code)
    for a, b in REPORT_SYNONYMS + (('operating profit', 'ebit'), ('operating margin', 'ebit margin')):
        pattern = lambda word: re.compile(r'\b%s\b' % re.escape(word), re.I)
        if pattern(b).search(code_names) and (pattern(a).search(prose) or pattern(a).search(code_names)):
            names.append(f'code text says "{b}" where the report says "{a}"')
    if names:
        out.append(_report_issue('code-text-names', 'minor', 'Text that code writes names a line two ways (rule 10).',
                                 'A code fix: one name for each line in the exhibits and the appendix.', names))
    # A label inside an exhibit or an appendix table that names a line by the other of two names, where the report's own sentences name it
    # by the first: the reader meets the line under two names (rule 10), and only code can change a label.
    label_text = _CODE_LABEL_SYNONYM.sub(' ', '\n'.join(text for _, text in material.get('code_labels') or []))
    split = []
    for a, b in REPORT_SYNONYMS + (('operating profit', 'ebit'), ('operating margin', 'ebit margin')):
        pattern = lambda word: re.compile(r'\b%s\b' % re.escape(word), re.I)
        if pattern(b).search(label_text) and pattern(a).search(prose) and not pattern(b).search(prose):
            split.append(f'a label says "{b}" where the report says "{a}"')
    if split:
        out.append(_report_issue('code-label-names', 'major', 'A label that code writes inside an exhibit or the appendix names a line by another name '
                                 'than the report does (rule 10: one name for each line).',
                                 'A code fix: the label takes the report\'s name for the line.', split))
    return out


def empty_sections(draft):
    """Level-two headings (numbered sections and appendices) followed by nothing before the next level-two heading, and a level-three
    heading ("### The debate: ...") followed by no text or exhibit before the next heading or placeholder."""
    out, current, filled = [], None, False
    sub, sub_filled = None, False
    lines = read_form(draft or '').split('\n') + ['## (end)']
    for line in lines:
        stripped = line.strip()
        if stripped.startswith('#'):
            if sub is not None and not sub_filled:
                out.append(sub)
            sub, sub_filled = None, False
            level = len(stripped) - len(stripped.lstrip('#'))
            if level == 3:
                sub = re.sub(r'\s*\{#[a-z_]+\}\s*$', '', stripped.lstrip('#').strip())
        elif stripped and sub is not None:
            if re.fullmatch(r'\[\[[^\[\]]*\]\]', stripped):      # a placeholder ([[contents]], [[tiles]]) ends the sub-section
                if not sub_filled:
                    out.append(sub)
                sub, sub_filled = None, False
            else:
                sub_filled = True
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


REPORT_CONCLUSION_PARAGRAPHS = (3, 5)    # "a plain Conclusion or Summary section (three to five paragraphs ...)", v0.17


def _conclusion_issues(material, draft):
    """The body ends with a plain "Conclusion" or "Summary" section of three to five paragraphs (v0.17, "What the report is").
    Graded minor: the saved drafts the offline harness replays were written before the section existed, and the writer's own
    instructions (report_writer.SECTION_KINDS) require it."""
    sections = material.get('sections') or []
    plain = lambda heading: re.sub(r'\s*\{#[a-z_]+\}\s*$', '', heading or '').strip()
    closing = [(n, k, h) for n, k, h in sections if k == 'conclusion' or plain(h).lower() in ('conclusion', 'summary')]
    items = []
    if not closing:
        items.append('no closing section headed "Conclusion" or "Summary"')
    else:
        number, kind, heading = closing[-1]
        if plain(heading).lower() not in ('conclusion', 'summary'):
            items.append(f'the closing section is headed "{plain(heading)}"; the heading is "Conclusion" or "Summary"')
        if (number, kind, heading) != sections[-1]:
            items.append('the Conclusion is not the last numbered section of the body')
        wanted = f'{number}. {plain(heading)}'
        paragraphs = sum(1 for section, kind_, _ in report_paragraphs(draft) if section == wanted and kind_ == 'p')
        low, high = REPORT_CONCLUSION_PARAGRAPHS
        if not low <= paragraphs <= high:
            items.append(f'the closing section holds {paragraphs} paragraphs; it takes {low} to {high}')
    if not items:
        return []
    return [_report_issue('conclusion-section', 'minor', 'The body lacks the plain closing section of three to five paragraphs '
                          'that restates what the price implies and the key value drivers (v0.17).',
                          'Close the numbered sections with "## N. Conclusion {#conclusion}" (or "Summary"): three to five '
                          'paragraphs, no action prescribed, no label inside the text.', items)]


def _outline_issues(material, draft):
    """The outline of report-style v0.10: the required sections in order, the first page, the closing parts.

    Every recognised kind is read against the outline's order (``material['kinds']``, the writer's SECTION_KINDS, the required kinds
    when it is not given), so an optional section out of place or written twice is as much a fault as a required one; a numbered
    section that carries no kind tag, or one the outline does not know, is a major fault (it is outside the outline)."""
    out = []
    sections = material.get('sections') or []
    kinds = [kind for _, kind, _ in sections]
    required = list(material.get('required') or [])
    known = list(material.get('kinds') or required)
    missing = [kind for kind in required if kind not in kinds]
    present = [kind for kind in kinds if kind in known]
    twice = [kind for kind in dict.fromkeys(present) if present.count(kind) > 1]
    if missing:
        out.append(_report_issue('outline-missing', 'major', 'Required sections are missing (What the report is).',
                                 'Write each required section in the prescribed order.', missing))
    if twice:
        out.append(_report_issue('outline-duplicate', 'major', 'A section of the outline is written more than once (What the report is: '
                                 'one section for each part of the outline).', 'Keep one section of each kind and fold the second into it.',
                                 [f'{kind} ({present.count(kind)} sections)' for kind in twice]))
    if present != sorted(present, key=known.index):
        out.append(_report_issue('outline-order', 'major', 'Sections are out of the prescribed order.',
                                 'Follow the order of the outline.', present))
    untagged = [f'section {number} "{heading[:60]}" carries no kind tag, or one the outline does not know'
                for number, kind, heading in sections if kind is None]
    if untagged:
        out.append(_report_issue('outline-untagged', 'major', 'A numbered section outside the outline: it has no kind tag ("{#kind}") or '
                                 'an unknown one.', 'Tag every numbered section with its outline kind, or fold its text into the section '
                                 'it belongs to.', untagged))
    numbers = [int(number) for number, _, _ in material.get('sections') or []]
    if numbers and numbers != list(range(1, len(numbers) + 1)):
        out.append(_report_issue('outline-numbering', 'minor', 'Section numbers are not consecutive from 1.',
                                 'Number the sections 1, 2, 3 in order.', [str(n) for n in numbers]))
    out += _conclusion_issues(material, draft)
    first = draft.split('\n## ', 1)[0]
    contents_at = first.find('[[contents]]')
    page1 = first[:contents_at] if contents_at >= 0 else first
    page2 = first[contents_at:] if contents_at >= 0 else ''
    page_one = []
    if not re.search(r'^# \S', first, re.M):
        page_one.append('a title that states the governing thought')
    if '[[tiles]]' not in page1:
        page_one.append('the key-figure tiles ([[tiles]]) on page 1')
    if not re.search(r'^>\s*\*\*', page1, re.M):
        page_one.append('the answer box on page 1, a block quote opening with the bold TL;DR')
    if '[[contents]]' not in first:
        page_one.append('the contents list ([[contents]]) on page 2')
    if not re.search(r'^### The debate\b', page1, re.M):
        page_one.append('the debate before [[contents]] (v0.10: the debate on page 1, or opening page 2 when the answer '
                        'fills page 1)')
    if not re.search(r'\{summary\}', page2):
        page_one.append('the summary financials (Exhibit {summary}) after [[contents]], on page 2')
    if '[[excel]]' not in draft and '[[excel]]' not in (material.get('reading') or ''):
        page_one.append('the link to the Excel model ([[excel]])')
    placement = material.get('placement') or {}
    # v0.10: the debate prints on page 1, or opens page 2 when the answer fills page 1; the disclosure is at the foot of
    # page 1; the contents and the summary financials are on page 2.
    for part, want in (('debate', (1, 2)), ('disclosure', (1,)), ('contents', (2,)), ('summary', (2,))):
        page = placement.get(part)
        if page is not None and page not in want:
            page_one.append(f'the {part} prints on page {page}, not page {" or ".join(map(str, want))}: shorten the answer '
                            f'box, the findings, the debate or its table so that page 1 holds the answer and page 2 the '
                            f'contents and the summary financials')
    if page_one:
        out.append(_report_issue('first-page', 'major', 'The first pages lack what rule 4 and v0.10 put there.',
                                 'Page 1: the title, the answer box, the tiles, the summary paragraph, the debate when it fits, and the disclosure line at its foot; page 2: the debate when it '
                                 'did not fit, the contents and the summary financials.', page_one))
    if not re.search(r'^## Appendix A\.\s+\S', draft, re.M):
        out.append(_report_issue('appendix-missing', 'major', 'The timeline appendix (Appendix A) is missing.',
                                 'Add "## Appendix A. Timeline" with the dated record.'))
    if '[[financial-appendix]]' not in draft:
        out.append(_report_issue('appendix-missing', 'major', 'The financial appendix generated from the model is not '
                                 'placed.', 'Place [[financial-appendix]] after the appendices.'))
    return out


def _headline_issues(material, draft):
    """The title's first figure is the standard method's value per share, and the answer box gives that value with the
    range beside it (owner decision, 29 November 2026; the settled rule that the headline is the standard method's value
    with its range). The figures are traced like every other; this check reads where they stand."""
    from . import report_trace as RT
    head = material.get('headline') or {}
    value = head.get('value')
    if not isinstance(value, (int, float)):
        return []
    low, high = head.get('low'), head.get('high')

    def matches(figure, target):
        return (isinstance(target, (int, float)) and 'usd_ps' in figure.units and figure.scale == 1.0 and
                abs(figure.number - target) <= 0.5 * 10 ** -figure.decimals + 1e-9)

    def money(x):
        return f'${x:,.0f}' if abs(x) >= 10 else f'${x:,.2f}'
    items = []
    title = re.search(r'^# (.+)$', draft, re.M)
    if title:
        text = strip_citations(title.group(1)).replace('**', '')
        figures = sorted(RT.figures(text), key=lambda f: f.start)
        first = figures[0] if figures else None
        if first is None or not matches(first, value):
            items.append(f'the title\'s first figure is {first.display if first else "missing"}: lead with the standard '
                         f'method\'s value per share, {money(value)} a share, then the governing thought')
        elif not re.match(r'\s+(?:a|per)\s+share\b', text[first.end:]):
            items.append(f'the title leads with {first.display} but does not say "a share"')
        else:
            # The value leads: nothing stands before it but the company's name and ticker ("Walmart (WMT): "), and a governing
            # thought, a clause of its own, follows "a share" (rule 4: the value first, then the thought).
            lead = text[:first.start]
            if not re.fullmatch(r'\s*(?:[^:()$]{1,60}?(?:\(\s*[A-Za-z][A-Za-z.\-]{0,7}\s*\))?\s*[:\u2013-]\s*)?', lead):
                items.append(f'the title does not lead with the value: "{lead.strip()[:60]}" stands before {first.display}; open with '
                             f'{money(value)} a share, after the company\'s name and ticker at most')
            thought = re.sub(r'^\s+(?:a|per)\s+share\b', '', text[first.end:])
            if len(re.findall(r"[A-Za-z][A-Za-z'\u2019-]*", thought)) < 3:
                items.append(f'the title gives {first.display} a share and no governing thought after it: follow the value with a clause '
                             f'that states what the report finds')
    page1 = draft.split('\n## ', 1)[0].split('[[contents]]', 1)[0]
    box = [ln[1:].strip() for ln in page1.split('\n') if ln.lstrip().startswith('>')]
    paragraphs, current = [], []
    for ln in box + ['']:
        if ln:
            current.append(ln)
        elif current:
            paragraphs.append(strip_citations(' '.join(current)).replace('**', ''))
            current = []
    targets = [t for t in (value, low, high) if isinstance(t, (int, float))]

    def holds(paragraph):
        free = sorted(RT.figures(paragraph), key=lambda f: f.start)
        for target in targets:
            hit = next((f for f in free if matches(f, target)), None)
            if hit is None:
                return False
            free.remove(hit)
        return True
    if box and not any(holds(p) for p in paragraphs):
        rng = f' with its range, {money(low)} to {money(high)},' if len(targets) == 3 else ''
        items.append(f'the answer box does not give {money(value)} a share on the standard method{rng} in one paragraph')
    if not items:
        return []
    return [_report_issue('headline-value', 'major', 'The headline is the standard method\'s value per share: the title '
                          'leads with it and the answer box gives it with its range beside it.',
                          'Open the title with the value per share ("$36 a share"), then the governing thought; in the '
                          'answer box, give the value with the pessimistic and optimistic values beside it.', items)]


def _exhibit_homes(draft):
    """{exhibit key: kind tag of the numbered section that places it}; an exhibit on page 1, in an appendix or under an untagged
    section has the tag None (or "page1", "appendix")."""
    homes, home = {}, 'page1'
    for line in read_form(draft).split('\n'):
        stripped = line.strip()
        if stripped.startswith('## '):
            m = re.match(r'^## (?:\d+\.\s+.*?\{#([a-z_]+)\}|Appendix [A-Z]\b.*|\d+\..*)\s*$', stripped)
            home = (m.group(1) if m and m.group(1) else 'appendix' if re.match(r'^## Appendix\b', stripped) else None)
        else:
            m = _EXHIBIT_LINE.match(stripped)
            if m:
                homes.setdefault(m.group(1), home)
    return homes


def _signpost_issues(material, draft):
    """Signposts separate the paths: every year the signposts exhibit shows has every pair of paths outside the noise band (rule 9:
    "check every pair of the base, optimistic, pessimistic and price paths against a stated noise band"), and the exhibit stands in
    the section on what would change the view."""
    record = material.get('signposts')
    if not record:
        return []
    out = []
    facts = record.get('facts') or []
    band = next((f['value'] for f in facts if f.get('id') == 'noise_band'), None)
    if '{signposts}' not in draft:
        out.append(_report_issue('signposts-missing', 'major', 'The signposts exhibit is not placed: what would change '
                                 'the view needs years that tell the paths apart (rule 9).',
                                 'Place Exhibit {signposts} in the section on what would change the view.'))
    else:
        home = _exhibit_homes(draft).get('signposts')
        if home != 'change':
            where = {'page1': 'page 1', 'appendix': 'an appendix', None: 'a section with no outline tag'}.get(home, f'the section tagged {{#{home}}}')
            out.append(_report_issue('signposts-misplaced', 'major', 'The signposts exhibit is not in the section on what would change the '
                                     'view (rule 9: the signposts are what would change the view).',
                                     'Place Exhibit {signposts} in the section tagged {#change}.', [f'Exhibit {{signposts}} stands in {where}']))
    if band is None:
        return out
    by_year = {}
    for fact in facts:
        if fact.get('metric') in ('operating margin', 'operating margin on the price\'s path') and fact.get('period'):
            by_year.setdefault(fact['period'], {})[fact.get('entity')] = fact['value']
    close = []
    for year, values in by_year.items():
        names = [k for k, v in values.items() if isinstance(v, (int, float))]
        pairs = [(abs(values[a] - values[b]), a, b) for i, a in enumerate(names) for b in names[i + 1:]]
        if not pairs:
            continue
        spread, a, b = min(pairs)
        if spread + 1e-12 < band:
            close.append(f'{year}: {a} and {b} are {100 * spread:.2f} points apart, inside the {100 * band:.1f}-point noise band')
    if close:
        out.append(_report_issue('signposts-noise', 'major', 'A signpost year cannot tell the paths apart (every pair of paths is checked, '
                                 'not only the price\'s path against the base case).',
                                 'Show only years where every pair of paths differs by more than the noise band.', close))
    return out


_RATIO_OP = re.compile(r'\bdivided\s+by\b|\bover\b|(?<=\w)\s*/\s*(?=\w)|\bas\s+(?:a\s+)?(?:share|percent(?:age)?|fraction|proportion|ratio)\s+of\b|'
                       r'\brelative\s+to\b|\bratio\s+of\b', re.I)
_LEFT_STOP = frozenset('from to is are was were be been means mean as by with and or than for in on at that which when where while but if '
                       'switches switch switched changes change changed moves move moved becomes become became uses use used '
                       'takes take took ran run rose rise rises fell falls grew grows went came held stays stayed moved moves ends ended stood '
                       'sold paid reached stand stands runs'.split())
_RIGHT_STOP = frozenset('to in and or was is are were from as when while because which that where across for with on at by but if than '
                        'instead rather'.split())
_NOT_DENOMINATORS = frozenset('next last past coming following previous prior forecast record period time long entire whole full several '
                              'many each every this that these those all both one two three four five six seven eight nine ten years '
                              'year decade quarter quarters month months cycle'.split())
_ARTICLES = frozenset('the a an its our their his her this that these those'.split())


def _stem(word):
    word = word.lower().strip("'\u2019-")
    return word[:-1] if len(word) > 3 and word.endswith('s') and not word.endswith('ss') else word


def ratio_clauses(sentence):
    """[(numerator words, denominator words)] of the ratio clauses of a sentence ("operating profit divided by revenue", "net
    income over total assets", "operating profit as a share of revenue", "the ratio of A to B"), each side a set of lower-case words
    with the articles and plurals taken off. A clause whose side holds a figure, or whose denominator opens with a time word ("over the
    next ten years"), is no formula."""
    out = []
    text = sentence or ''
    for m in _RATIO_OP.finditer(text):
        left = re.findall(r"[A-Za-z][A-Za-z'\u2019-]*|\d[\d.,]*%?|[,;:()$]", text[:m.start()])
        right = re.findall(r"[A-Za-z][A-Za-z'\u2019-]*|\d[\d.,]*%?|[,;:()$]", text[m.end():])
        num, den, bad = [], [], False
        for tok in reversed(left):
            if tok.lower() in _LEFT_STOP or tok in ',;:()':
                break
            if tok[0].isdigit() or tok == '$':
                bad = True
                break
            num.append(tok)
            if len(num) >= 5:
                break
        for tok in right:
            if tok.lower() in _RIGHT_STOP or tok in ',;:()':
                break
            if tok[0].isdigit() or tok == '$':
                bad = True
                break
            den.append(tok)
            if len(den) >= 5:
                break
        if m.group(0).lower().startswith('ratio') and 'to' in {t.lower() for t in right}:
            # "the ratio of A to B": the numerator is what follows "of" up to "to", the denominator what follows "to"
            joined = ' '.join(right)
            parts = re.split(r'\s+to\s+', joined, 1)
            num = parts[0].split()[:5]
            den = re.split(r'[,;:()]|\s(?:in|and|or|was|is|are|from|as)\s', parts[1])[0].split()[:5] if len(parts) > 1 else []
            bad = False
        num = frozenset(_stem(t) for t in reversed(num) if t.lower() not in _ARTICLES)
        den_words = [t for t in den if t.lower() not in _ARTICLES]
        if bad or not num or not den_words or den_words[0].lower() in _NOT_DENOMINATORS:
            continue
        out.append((num, frozenset(_stem(t) for t in den_words)))
    return out


def _same_formula(a, b):
    (n1, d1), (n2, d2) = a, b
    return bool(n1 and n2 and d1 and d2) and (n1 <= n2 or n2 <= n1) and (d1 <= d2 or d2 <= d1)


def _term_variants(term):
    """Regex for the term as the body may write it: words joined by a space or a hyphen, the last word singular or plural, a possessive."""
    words = re.findall(r"[A-Za-z0-9]+", term)
    if not words:
        return re.escape(term)
    last = words[-1]
    plural = r'(?:%s|%sies)' % (re.escape(last), re.escape(last[:-1])) if len(last) > 2 and last.endswith('y') and last[-2] not in 'aeiou' \
        else re.escape(last) + r'(?:e?s)?'
    return r"\b" + r'[\s\-]+'.join([re.escape(w) for w in words[:-1]] + [plural]) + r"(?:['\u2019]s)?\b"


_SWITCH = re.compile(r'\b(?:switch\w*|chang\w+|mov(?:es|ed|ing)\s+(?:from|to)|replac\w+|instead\s+of|rather\s+than|now\s+(?:uses?|measures?|takes?)|'
                     r'shift\w*|redefin\w+|restat\w+|different\s+(?:formula|definition|basis))\b', re.I)


def _key_variable_issues(material, draft):
    """The thesis's key variable is defined where it is first used, once, and measured one way (rule 7)."""
    variable = material.get('key_variable') or {}
    term, definition = (variable.get('term') or '').strip(), (variable.get('definition') or '').strip()
    if not term:
        return [_report_issue('key-variable', 'major', 'The thesis\'s key variable is not named.',
                              'Name the key variable and the sentence that defines it.')]
    out = []
    plain = strip_citations(draft).replace('**', '')
    position = plain.find(strip_citations(definition).replace('**', '')) if definition else -1
    if position < 0:
        # The definition named is not in the body: say so, and still read the body for a second definition or measure.
        out.append(_report_issue('key-variable', 'major', f'The definition of the key variable "{term}" is not in the body.',
                                 'Define the key variable once, where it is first used.', [definition[:200]]))
    start = plain.rfind('\n\n', 0, position) if position >= 0 else -1
    start = 0 if start < 0 else start
    pattern = re.compile(_term_variants(term), re.I)        # the plural, the hyphen and the possessive are the term too
    before = [m.start() for m in pattern.finditer(plain, 0, start)] if position >= 0 else []
    title_end = plain.find('\n')
    before = [p for p in before if p > title_end]
    if before:
        snippet = plain[max(0, before[0] - 60):before[0] + 60].replace('\n', ' ')
        out.append(_report_issue('key-variable', 'major', f'"{term}" is used before the paragraph that defines it.',
                                 'Define the key variable where it is first used.', [snippet]))
    t = re.escape(term)
    tv = _term_variants(term)
    patterns = (r'["“]?\b%s\b["”]?\s*(?:,\s*)?(?:is|are|means|measures|refers to|is defined as|is measured(?:\s+as|\s+on)?)\b' % t,
                r'\bwe\s+define\s+(?:the\s+)?["“]?%s\b' % t,
                r'["“]?\b%s\b["”]?\s*,\s*(?:measured|defined|calculated|computed)\b' % t,
                r'\bdefine[sd]?\s+["“]?%s["”]?\s+as\b' % t,
                # wider: other verbs of definition, the term in its variants, and "we take X as ..."
                r'%s["”]?\s*(?:,\s*)?(?:denotes?|stands\s+for|refers\s+to|equals?|is\s+(?:taken|read|computed|calculated|treated|expressed|'
                r'understood|defined|measured)\b|are\s+(?:taken|read|computed|calculated|treated|expressed|understood|defined|measured)\b|'
                r'can\s+be\s+(?:written|defined|expressed|read)\s+as)' % tv,
                r'\b(?:we|the\s+report|the\s+model)\s+(?:take|takes|use|uses|treat|treats|read|reads|measure|measures|compute|computes|'
                r'calculate|calculates|count|counts|define|defines)\s+(?:the\s+)?["“]?%s["”]?\s+(?:as|to\s+be|on)\b' % tv,
                r'\bby\s+["“]?%s["”]?\s+(?:we|the\s+report)\s+mean\b' % tv)
    starts = sorted({m.start() for pattern_ in patterns for m in re.finditer(pattern_, plain, re.I)})
    definitions = [p for i, p in enumerate(starts) if i == 0 or p - starts[i - 1] > 40]   # one sentence, one definition
    if len(definitions) > 1:
        out.append(_report_issue('key-variable-twice', 'major', f'"{term}" is defined more than once (rule 7; RM2).',
                                 'Define it once, where it is first used, and refer to that definition.',
                                 [plain[p:p + 120].replace('\n', ' ') for p in definitions]))
    head = (re.findall(r"[A-Za-z]+", term) or [''])[-1]
    near = r'(?:the\s+)?(?:%s|%s)' % (tv, re.escape(head)) if len(head) >= 4 else tv
    others = [m.group(0) for m in re.finditer(r'\b(?:our|an?|the)\s+(?:other|second|alternative|another)\s+(?:measure|metric|gauge|'
                                              r'definition|reading of)\b|\bmeasured\s+(?:another|a\s+second|two|other)\s+ways?\b|'
                                              r'\bwe\s+also\s+(?:measure|define|track|gauge)\b', plain, re.I)]
    # The wider wordings count when the sentence is about the key variable (its term or its last word, "the spread").
    for sentence in report_sentences(re.sub(r'\s+', ' ', plain)):
        if re.search(near, sentence, re.I):
            others += [m.group(0) for m in re.finditer(
                r'\banother\s+(?:measure|metric|gauge|definition|reading|version|yardstick|proxy|way\s+(?:to|of)\s+(?:measur\w+|defin\w+))\b|'
                r'\b(?:an?|the)\s+(?:additional|further|broader|narrower|wider|different|separate|second|alternative|other)\s+'
                r'(?:measure|metric|gauge|definition|reading|version|yardstick|proxy)\b|'
                r'\balternatively\b[^.]{0,40}\b(?:measur\w+|defin\w+)|\b(?:measured|defined|computed)\s+(?:in\s+)?(?:two|both)\s+ways\b',
                sentence, re.I)]
    if others:
        out.append(_report_issue('key-variable-twice', 'major', f'The key variable "{term}" is measured more than one way, '
                                 'or a second measure stands beside it under another name (rule 7; RM2).',
                                 'Measure it one way; show every reading of that one measure in its table.', others))
    # A formula that differs from the definition's: a ratio clause, in a sentence about the key variable, whose numerator or
    # denominator is not the definition's ("switches from operating profit over revenue to net income over total assets").
    wanted = ratio_clauses(definition)
    if wanted:
        term_words = frozenset(_stem(w) for w in re.findall(r"[A-Za-z]+", term))
        differing = []
        for sentence in report_sentences(re.sub(r'\s+', ' ', plain)):
            if strip_citations(definition).replace('**', '').strip() in sentence:
                continue
            about = re.search(tv, sentence, re.I) or (re.search(near, sentence, re.I) and _SWITCH.search(sentence))
            if not about:
                continue
            for clause in ratio_clauses(sentence):
                if term_words and clause[0] >= term_words:
                    continue                      # "the operating spread over the forecast": the variable itself, no formula
                if not any(_same_formula(clause, w) for w in wanted):
                    differing.append(f'{" ".join(sorted(clause[0]))} over {" ".join(sorted(clause[1]))}: {sentence[:120]}')
        if differing:
            out.append(_report_issue('key-variable-twice', 'major', f'A formula for "{term}" other than the one defined: its numerator or '
                                     'denominator differs from the definition\'s (rule 7; RM2).',
                                     'Measure it one way: the definition\'s formula, in the record, the peers and the forecast.',
                                     differing))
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

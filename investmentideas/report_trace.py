"""The report's figure trace: every printed figure resolved to one typed fact of the run.

A figure in the report (a percentage, an amount, a value per share, a multiple, a count, a duration) is
resolved to one fact that holds it with its unit, its subject and its period, at the precision printed.
The facts come only from what the run computed or collected, each typed when it is added:

- the exhibit catalog's facts and every number its exhibits show (each fact's claim frame gives its line,
  whose figure it is, when, and on which version of the method);
- the workbook: the reported history and the segments (Historicals), the forecast by segment and
  scenario (Inputs), the cost of capital at each set of rates (WACC), the base case (DCF), the peers by
  company and year (Peers), and every case's value per share (Cases), each row typed by its unit column;
- the valuation's headline fields (the three scenarios, the conventions panel, the counterfactuals);
- a document of the dossier or a run source, for a figure in a passage that cites it: the figure must
  be in that document, written with the same unit, in a sentence that names the same line.

A value that merely equals some number somewhere does not count. A figure resolves only to a fact of
its own unit (a percentage to a percentage, $B to an amount in dollars at 1e9, a value per share to a
per-share figure) whose value rounds to the figure at the printed precision, and only when the
sentence is consistent with the fact: the fiscal years it names include the fact's year, the company,
segment or peer it names is the fact's subject (a peer's figure needs the peer named), it names the
case of a scenario or of an alternative case (the pessimistic case, a 15% return on new capital), and
the line it names (margin, revenue, ROIC) is the fact's line when both name one. A citation never
exempts a figure: a cited document only adds the figures it holds.

``rate_problems`` checks quoted rates (the discount rate, the Treasury rate, the equity risk premium,
growth after the forecast, the cost of equity and of debt, the tax rate, beta) against the model's own
values of that rate. ``figures`` parses printed figures (numbers in words too); years, dates, section,
exhibit and table numbers, form names (10-K) and index names (S&P 500) are recognised and set aside,
and the fiscal years a sentence names are read as its period. Standard library only.
"""
from __future__ import annotations

import bisect
import re
import unicodedata

MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november',
          'december')
_MONTH_RE = r'(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|' \
            r'Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?'
UNITS = ('pct', 'pts', 'bp', 'usd', 'usd_ps', 'x', 'count', 'years', 'months', 'number')
SCALES = {'trillion': 1e12, 'tn': 1e12, 't': 1e12, 'billion': 1e9, 'bn': 1e9, 'b': 1e9, 'million': 1e6, 'mn': 1e6,
          'm': 1e6, 'thousand': 1e3, 'k': 1e3}
# The unit a figure printed this way can be, and the factor from the fact's canonical value to the printed number.
_PCT = 100.0

# ---------------------------------------------------------------- words
_NUMBER_WORDS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9,
                 'ten': 10, 'eleven': 11, 'twelve': 12, 'thirteen': 13, 'fourteen': 14, 'fifteen': 15, 'sixteen': 16,
                 'seventeen': 17, 'eighteen': 18, 'nineteen': 19, 'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50,
                 'sixty': 60, 'seventy': 70, 'eighty': 80, 'ninety': 90}
_TENS = r'(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)'
_UNITS_W = r'(?:one|two|three|four|five|six|seven|eight|nine)'
NUMBER_IN_WORDS = re.compile(
    r'\b(?P<w>(?:a|one)\s+hundred|' + _TENS + r'(?:[- ]' + _UNITS_W + r')?|' + _UNITS_W +
    r'|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen)\s+'
    r'(?P<u>dollars?|cents?|percent|per\s+cent|percentage\s+points?|basis\s+points|billion|million|trillion|times)\b', re.I)


def word_value(text):
    text = text.lower().replace('-', ' ')
    if 'hundred' in text:
        return 100.0
    return float(sum(_NUMBER_WORDS.get(part, 0) for part in text.split()))


# The head words of the lines a report names, each with its synonyms (rule 10: one name for each line).
_METRIC = (
    ('margin', r'margins?'), ('revenue', r'revenues?|sales|(?<!capital )(?<!asset )(?<!inventory )turnover'),
    ('profit', r'profits?|income|earnings|ebit|ebita|ebitda|nopat|margin\s+gains?'), ('cash', r'cash'),
    ('expense', r'expenses?|opex|sg&a|selling,?\s+general,?\s+and\s+administrative|costs?(?!\s+of\s+(?:capital|equity|debt))'), ('roic', r'roic|returns?'), ('growth', r'growth|grows?|grew|compounds?|rose|rises?|increas(?:e|es|ed)|expand(?:s|ed)?|climb(?:s|ed)?'), ('share', r'share\s+of'),
    ('dividend', r'dividends?|payouts?'), ('repurchase', r'repurchases?|buybacks?'), ('debt', r'debt|borrowings?'),
    ('lease', r'leases?'), ('capex', r'capex|expenditures?|capital\s+(?:spending|outlays?)|spend(?:s|ing)'), ('eps', r'eps'), ('tax', r'tax|taxes'),
    ('premium', r'premium'), ('beta', r'beta'), ('inventory', r'inventor(?:y|ies)'), ('advertising', r'advertising'),
    ('membership', r'membership|members'), ('price', r'price|prices'), ('value', r'value|values|worth'),
    ('multiple', r'multiples?|p/e'), ('rate', r'treasury|wacc|discount(?:s|ed|ing)?|yields?|rates|cost\s+of\s+(?:capital|equity|debt)'),
)
_METRIC_RE = [(name, re.compile(r'\b(?:%s)\b' % pattern, re.I)) for name, pattern in _METRIC]
_STOP = {'the', 'a', 'an', 'of', 'in', 'on', 'for', 'and', 'to', 'its', 'our', 'by', 'as', 'at', 'from', 'with', 's', 'is',
         'was', 'are', 'were', 'be', 'that', 'this', 'it', 'or', 'than', 'per', 'we'}


def content_words(text):
    """The words of four letters or more that carry content (no stop words, no figures)."""
    return frozenset(w for w in re.findall(r'[a-z]{4,}', _norm(text)) if w not in _STOP and w not in _COMMON)


_COMMON = {'with', 'from', 'that', 'this', 'than', 'were', 'have', 'been', 'which', 'their', 'over', 'into', 'about', 'year',
           'years', 'fiscal', 'company', 'also', 'such', 'other', 'each', 'more', 'less', 'last', 'first', 'only', 'would',
           'will', 'they', 'them', 'these', 'those', 'when', 'while', 'where', 'because', 'percent', 'billion', 'million'}


_GENERIC = {'value', 'values', 'share', 'shares', 'price', 'case', 'cases', 'scenario', 'base', 'rate', 'rates', 'margin',
            'margins', 'return', 'returns', 'capital', 'forecast', 'after', 'year', 'years', 'every', 'growth', 'operating',
            'model', 'method', 'report', 'walmart', 'company', 'level', 'levels', 'point', 'points', 'scenarios', 'pessimistic',
            'optimistic', 'alternative', 'version', 'versions', 'terms', 'step', 'steps', 'path', 'paths', 'held', 'added'}


def distinct_words(label):
    """The words of a case's label that tell it from other cases ("marginal" in "Tax after the forecast at the marginal
    rate"): content words less the ones every case shares."""
    return frozenset(content_words(label) - _GENERIC)


_DENOMINATOR = re.compile(r'\s*(?:\bas\s+an?\s+(?:share|percent(?:age)?|fraction|proportion)\s+of\b|\bover\b|\bper\s+\$?100\s+of\b|'
                          r'\bper\s+dollar\s+of\b|/|\bto\b)\s+(?:(?:its|the|our|[A-Z][\w\']*\'s|[a-z]+\'s)\s+)*'
                          r'(?:segment\s+)?(?:revenues?|sales|net sales)\b.*$', re.I)


def line_head(text):
    """The line a text measures, less what it is measured against: "capital expenditure as a share of revenue" is the
    capital expenditure line, not the revenue line."""
    return _DENOMINATOR.sub('', str(text or '')).strip() or str(text or '')


def metric_words(text):
    return frozenset(name for name, pattern in _METRIC_RE if pattern.search(text or ''))


# The state or "new" mark the SEC adds to an issuer's name: "COSTCO WHOLESALE CORP /NEW", "ADOBE INC /DE/", "KROGER CO /OH/".
_SEC_SUFFIX = re.compile(r'\s/(?:new|[a-z]{2,3})/(?=\s|$)|\s/(?:new|[a-z]{2})/?$')


def _norm(text):
    """Lower case, typographic marks plain, periods and apostrophes dropped: "Sam's Club U.S." is "sams club us"."""
    text = str(text or '').replace('’', "'").replace('‘', "'").replace('–', '-').replace('—', '-').lower()
    text = _SEC_SUFFIX.sub('', text)
    text = re.sub(r"(?<=\w)'s\b|\.(?=\w)|(?<=\b[a-z])\.(?=\s|$)", '', text).replace("'", '')
    return re.sub(r'\s+', ' ', re.sub(r"[^a-z0-9%$&\- ]", ' ', text)).strip()


# ---------------------------------------------------------------- periods and conditions
_FY = re.compile(r"\bFY\s?'?(\d{4})\b|\bfiscal(?:\s+year)?\s+(\d{4})\b|\b(\d{4})\s+fiscal\s+year\b|\bFY\s?'?(\d{2})\b(?!\.\d|%)", re.I)
_CAL = re.compile(r'(?<![\w$.])((?:19|20)\d\d)(?![\w%]|\.\d)')


_MONTH_YEAR_DATE = re.compile(r'\b(' + _MONTH_RE + r')\s+((?:19|20)\d\d)\b', re.I)
_ANNUAL_TO = re.compile(r'\b(?:year|twelve\s+months|12\s+months|fiscal\s+year)\s+(?:to|ended|ending|through)\s+$', re.I)
INVALID_YEAR = 1                  # a period no fiscal year of the filer is: it matches no fact


def _month_number(name):
    key = name.lower().rstrip('.')[:3]
    return next((i + 1 for i, month in enumerate(MONTHS) if month[:3] == key), None)


_PERIOD_END_DATE = re.compile(r'\b(?P<len>year|twelve\s+months|12\s+months|fiscal\s+year|quarter|three\s+months|half|six\s+months|nine\s+months|period)'
                              r'\s+(?:ended|ending|to|through)\s+(?P<month>' + _MONTH_RE + r')\s+\d{1,2},?\s+(?P<year>(?:19|20)\d\d)\b', re.I)


# "at November 2026 rates", "the rates of August 2021", "the low rates of August 2021": the month names a set of rates, not a period.
_RATE_DATE = re.compile(r'\b(?:' + _MONTH_RE + r')\s+(?:19|20)\d\d(?=\s+(?:rates?|yields?|levels?|readings?)\b)|'
                        r'\b(?:rates?|yields?|levels?)\s+(?:of|at|in|from|for)\s+(?:the\s+)?(?:[a-z-]+\s+)?(?:' + _MONTH_RE + r')\s+(?:19|20)\d\d\b', re.I)


def years_of(text, fye_month=None):
    """{(year, 'fy' or 'cal')} the text names: FY2026, fiscal 2026, and calendar years (2025). A month and year
    ("January 2025", "the quarter to October 2025") is resolved with the filer's fiscal year end (``fye_month``) into the
    fiscal year that date falls in, and "the year to <a month that is not the year end>" is no fiscal year of the filer;
    with no year end known it reads as the calendar year, as before."""
    out = set()
    text = _RATE_DATE.sub(lambda m: ' ' * len(m.group(0)), text or '')
    if fye_month:
        def period_end(m):
            month, year = _month_number(m.group('month')), int(m.group('year'))
            if month is None:
                return m.group(0)
            if month != fye_month and re.match(r'(?:year|twelve|12|fiscal)', m.group('len'), re.I):
                out.add((INVALID_YEAR, 'fy'))             # "the year ended December 31, 2025" for a filer whose year ends in January
            else:
                out.add((year + (1 if month > fye_month else 0), 'fy'))
            return m.group('len') + ' '
        text = _PERIOD_END_DATE.sub(period_end, text)

        def month_year(m):
            month = _month_number(m.group(1))
            year = int(m.group(2))
            if month is None or not 1950 <= year <= 2060:
                return m.group(0)
            if month != fye_month and _ANNUAL_TO.search(text[max(0, m.start() - 24):m.start()]):
                out.add((INVALID_YEAR, 'fy'))                 # "the year to December 2026" for a filer whose year ends in January
            else:
                out.add((year + (1 if month > fye_month else 0), 'fy'))
            return ' ' * len(m.group(0))
        text = _MONTH_YEAR_DATE.sub(month_year, text)
    for m in _FY.finditer(text):
        out.add((int(m.group(1) or m.group(2) or m.group(3) or '20' + m.group(4)), 'fy'))
    stripped = _FY.sub(' ', text)
    for m in _CAL.finditer(stripped):
        year = int(m.group(1))
        if 1950 <= year <= 2060:
            out.add((year, 'cal'))
    return out


_OVER_YEARS = re.compile(r'\b(?:since|over|across|during|past|last|between|decade|years|period|forecast|projection|model years|'
                         r'through(?:out)?|record|history)\b', re.I)


def _span_matches(entry_years, stated, base_fy=None, kind=None):
    """A figure over a span matches a sentence that names exactly its two ends (or only the last, when the first is the base
    year of a forecast)."""
    def hit(year, label, e):
        return (label == 'fy' and year == e) or (label == 'cal' and e in (year, year + 1))
    ends = set(entry_years)
    if all(any(hit(y, k, e) for y, k in stated) for e in ends) and all(any(hit(y, k, e) for e in ends) for y, k in stated):
        return True
    low, high = min(ends), max(ends)
    return len(stated) == 1 and base_fy is not None and low == base_fy and any(hit(y, k, high) for y, k in stated)
_YEARED_UNITS = ('pct', 'pts', 'bp', 'x', 'usd')      # a figure of these units belongs to a period; a rate or a value per share may not
_FULL_DATE = re.compile(_MONTH_RE + r'\s+\d{1,2},?\s+(?:19|20)\d\d')
_FORECAST_WORDS = re.compile(r'\b(?:forecast(?:s|ed)?|project(?:s|ed|ion)?|expect(?:s|ed)?|assum(?:e|es|ed|ing|ption)|plan|reach(?:es|ed)?|'
                             r'year ten|decade|ten years|final year|last year|end of|terminal|path|paths|case|cases|scenario|'
                             r'pessimistic|optimistic|base|price requires|requires|needs|implies|would|will|by FY)\b', re.I)


def _stated_years(text, fye_month=None):
    """The years a text names as a period: not the year of a full date ("as of November 25, 2026"), but the fiscal year a
    period "ended" on a full date ("the year ended January 31, 2025") is."""
    if fye_month:
        ended = {pair for pair in years_of(''.join(m.group(0) + ' ' for m in _PERIOD_END_DATE.finditer(text or '')), fye_month)}
        text = _PERIOD_END_DATE.sub(' ', text or '')
    else:
        ended = set()
    return years_of(_FULL_DATE.sub(' ', text or ''), fye_month) | ended


# The length of a period a sentence names when it is not a year: a quarter, a half or nine months. An annual figure is
# never the figure of one of these, and a figure of one of these is never the figure of a year.
_SUB_PERIODS = (('quarter', re.compile(r'\b(?:quarter|Q[1-4]|three\s+months|3\s+months|13\s+weeks)\b', re.I)),
                ('half', re.compile(r'\b(?:(?:first|second|1st|2nd)[\s-]+half|half[- ]year|H[12]|six\s+months|6\s+months|26\s+weeks|first\s+two\s+quarters|two\s+quarters\s+of)\b', re.I)),
                ('nine', re.compile(r'\b(?:nine\s+months|9\s+months|first\s+three\s+quarters|three\s+quarters\s+of\s+(?:FY|fiscal)|year[- ]to[- ]date|YTD)\b', re.I)))


def sub_periods(text):
    """{'quarter', 'half', 'nine'} the text names as the length of a period; empty for a year or no period."""
    return frozenset(name for name, rx in _SUB_PERIODS if rx.search(text or ''))


def label_years(label, base_fy=None, fye_month=None):
    """Fiscal years a fact's period label holds: 'FY2026', '2025', 'latest fiscal year', 'Q3 FY2026'."""
    text = str(label or '')
    if not text:
        return set()
    if re.search(r'latest fiscal year|its latest', text, re.I):
        return {base_fy} if base_fy else set()
    dated = re.search(r'(' + _MONTH_RE + r')\s+\d{1,2},?\s+((?:19|20)\d\d)', text)
    if dated:
        # A dated period ("6 months to July 31, 2026") is the fiscal year it falls in: the year its fiscal year ends in.
        month = next((i + 1 for i, name in enumerate(MONTHS) if name[:3] == dated.group(1)[:3].lower()), None)
        if fye_month and month and not re.search(r'\bFY\s?(?:19|20)\d\d', text):
            return {int(dated.group(2)) + (1 if month > fye_month else 0)}
        return set()                                # no year end to convert with: the period has no fiscal year
    m = re.search(r'(?:FY\s?)?((?:19|20)\d\d)', text)
    if m and not re.search(_MONTH_RE + r'\s+(?:19|20)\d\d', text):
        return {int(m.group(1))}
    return set()


_PCT_TOKEN = re.compile(r'(\d+(?:\.\d+)?)\s?%')
_MONTH_YEAR = re.compile(r'\b(' + _MONTH_RE + r')\s+((?:19|20)\d\d)\b', re.I)
# Words that set one case of the method apart from another; a case value needs one of them near it.
_CASE_WORDS = ('median', 'highest', 'lowest', 'held', 'flat', 'slower', 'faster', 'fixed', 'steps', 'every year', 'generous',
               'pessimistic', 'optimistic', 'standard method', 'reinvestment', 'growth after', 'return on new capital',
               'new capital', 'r&d', 'counterfactual', 'decade', 'lowest-value', 'highest-value', 'expensed', 'added back',
               'same points', 'equal steps', 'no mix', 'faster growth', 'slower growth')
_YEARS_TOKEN = re.compile(r'(?<![\d.])(\d{1,2})[\s-]+(?:fiscal[\s-]+)?years?\b', re.I)
_POINTS_TOKEN = re.compile(r'([+-]\s?\d+(?:\.\d+)?)\s?points?\b', re.I)


def case_tokens(label):
    """The tokens of a case's label a sentence must share to quote its value: percentages, month and year, key words."""
    text = str(label or '')
    out = {f'{float(m.group(1)):g}%' for m in _PCT_TOKEN.finditer(text)}
    out |= {f'{m.group(1)[:3].lower()} {m.group(2)}' for m in _MONTH_YEAR.finditer(text)}
    out |= {re.sub(r'\s', '', m.group(1)) + ' points' for m in _POINTS_TOKEN.finditer(text)}
    low = _norm(text)
    out |= {word for word in _CASE_WORDS if re.search(r'(?<![a-z])%ss?(?![a-z])' % re.escape(word), low)}
    out |= {f'{int(m.group(1))} years' for m in _YEARS_TOKEN.finditer(text)}
    return frozenset(out)


_UP_DIR = r'higher|above|more|up|raised|raise|raises|raising|increased|increase|increases|increasing|rise|rises|rising|rose|jump|jumps|' \
          r'greater|larger|faster|wider|steeper|extra|added|add|adds|adding'
_DOWN_DIR = r'lower|below|less|down|lowered|lower|lowers|lowering|decreased|decrease|decreases|decreasing|cut|cuts|cutting|reduced|reduce|' \
            r'reduces|reducing|fall|falls|falling|fell|drop|drops|dropped|dropping|decline|declines|declined|smaller|slower|narrower|shallower|' \
            r'shrink|shrinks|trim|trims|trimmed'
_NUM_WORD = r'(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|half|a)'
_POINTS_UNIT = r'(?:percentage[\s-]+)?points?'
_SIGNED_AFTER = re.compile(r'(?<![\w.])(?P<n>' + _NUM_WORD + r')(?:\s*(?:to|and|or|-|\u2013)\s*(?P<n2>' + _NUM_WORD + r'))?[\s-]+' + _POINTS_UNIT +
                           r'(?:\s+(?:a|per|each)\s+year)?\s+(?P<d>' + _UP_DIR + '|' + _DOWN_DIR + r')\b', re.I)
_SIGNED_BEFORE = re.compile(r'\b(?P<d>' + _UP_DIR + '|' + _DOWN_DIR + r')(?:\s+[\w\'\u2019-]+){0,4}?\s+by\s+(?:about\s+|roughly\s+)?(?P<n>' + _NUM_WORD +
                            r')(?:\s*(?:to|and|or|-|\u2013)\s*(?P<n2>' + _NUM_WORD + r'))?[\s-]+' + _POINTS_UNIT + r'|'
                            r'\b(?P<d2>' + _UP_DIR + '|' + _DOWN_DIR + r')\s+(?:about\s+|roughly\s+)?(?P<n3>' + _NUM_WORD +
                            r')(?:\s*(?:to|and|or|-|\u2013)\s*(?P<n4>' + _NUM_WORD + r'))?[\s-]+' + _POINTS_UNIT, re.I)
_SIGNED_NOUN = re.compile(r'(?<![\w.])(?P<n>' + _NUM_WORD + r')[\s-]+points?\s+(?P<d>rise|increase|jump|gain|cut|reduction|fall|drop|decline|decrease|step)\b', re.I)
_PLAIN_POINTS = re.compile(r'(?<![\w.+-])(?P<n>' + _NUM_WORD + r')(?:\s*(?:to|and|-|\u2013)\s*(?P<n2>' + _NUM_WORD + r'))?[\s-]+' + _POINTS_UNIT +
                           r'(?:\s+(?:a|per|each)\s+year)?\b', re.I)


def _number_of(word):
    word = word.lower()
    if word in ('a', 'half'):
        return 1.0 if word == 'a' else 0.5
    return float(word) if re.fullmatch(r'\d+(?:\.\d+)?', word) else float(_NUMBER_WORDS.get(word, 0)) or None


def signed_point_tokens(text):
    """The signed shifts a text states in points: "two points higher" and "lower by 2 points" are -2 and +2 as the cases' own
    labels write them ("+2 points"); "one to three points a year" names both ends (+1 and +3). A shift with no direction word
    (and no case of the run that is negative) is read as plus."""
    out = set()
    text = str(text or '')

    def put(sign, n, n2=None):
        for word in (n, n2):
            if word:
                value = _number_of(word)
                if value:
                    out.add(f'{"+" if sign > 0 else "-"}{value:g} points')
    spans = []
    for rx in (_SIGNED_AFTER, _SIGNED_BEFORE, _SIGNED_NOUN):
        for m in rx.finditer(text):
            g = m.groupdict()
            d = (g.get('d') or g.get('d2')).lower()
            n, n2 = (g.get('n') or g.get('n3')), (g.get('n2') or g.get('n4'))
            up = bool(re.fullmatch(_UP_DIR + '|rise|increase|jump|gain|step', d)) and not re.fullmatch(_DOWN_DIR, d)
            put(1 if up else -1, n, n2)
            spans.append((m.start('n') if g.get('n') else m.start('n3'), m.end()))
    for m in _PLAIN_POINTS.finditer(text):
        if not any(a <= m.start('n') < b for a, b in spans) and not re.search(r'[+\-\u2212]\s?$', text[:m.start('n')]):
            put(1, m.group('n'), m.group('n2'))
    return out


def context_tokens(text):
    low = _norm(text)
    out = {f'{float(m.group(1)):g}%' for m in _PCT_TOKEN.finditer(text or '')}
    out |= {f'{m.group(1)[:3].lower()} {m.group(2)}' for m in _MONTH_YEAR.finditer(text or '')}
    out |= {re.sub(r'\s', '', m.group(1)) + ' points' for m in _POINTS_TOKEN.finditer(text or '')}
    out |= {f'{int(m.group(1))} years' for m in _YEARS_TOKEN.finditer(text or '')}
    signed = signed_point_tokens(text)
    out |= signed
    # A case's label may say "higher" or "lower" where the sentence says a rise, a fall or a signed number of points.
    direction = input_sign_of_text(text)
    if any(t.startswith('+') for t in signed) or direction > 0:
        out.add('higher')
    if any(t.startswith('-') for t in signed) or direction < 0:
        out.add('lower')
    out |= {word for word in _CASE_WORDS if re.search(r'(?<![a-z])%ss?(?![a-z])' % re.escape(word), low)}
    if re.search(r'(?<![a-z])(?:holds?|holding|hold)(?![a-z])', low):
        out.add('held')                       # "holding the margin at 4.2%" is the case "margin held at 4.2%"
    if re.search(r'\bmost generous\b|\bgenerous terms\b', low):
        out |= {'generous', '15%', 'highest', 'lowest'}
    return out


_SCENARIOS = {'bear': ('pessimistic', 'bear'), 'bull': ('optimistic', 'bull'), 'base': ('base', 'standard')}
# Words that name the scenarios as a group (the range, the cases); one scenario's own name ('pessimistic') is not one.
_SCENARIO_GROUP = re.compile(r'\b(?:range|ranges|scenarios|cases|paths)\b', re.I)


def scenario_of(text):
    low = str(text or '').lower()
    if re.search(r'\bpessimistic\b|\bbear\b', low):
        return 'bear'
    if re.search(r'\boptimistic\b|\bbull\b', low):
        return 'bull'
    if re.search(r'\bbase\b', low):
        return 'base'
    return None


_SCENARIO_MENTION = re.compile(r'\b(pessimistic|bear|optimistic|bull|base)(?:\s+(?:case|scenario))?\b', re.I)


def scenario_mentions(text):
    """The scenarios a passage names, in reading order, with their character positions."""
    names = {'pessimistic': 'bear', 'bear': 'bear', 'optimistic': 'bull', 'bull': 'bull', 'base': 'base'}
    return [(m.start(), names[m.group(1).lower()]) for m in _SCENARIO_MENTION.finditer(text or '')]


# ---------------------------------------------------------------- the pool
class Entry:
    __slots__ = ('value', 'unit', 'subject', 'years', 'noun', 'line', 'metrics', 'scenario', 'tokens', 'origin', 'rate', 'span',
                 'kind', 'sign', 'sub', 'neg', 'basis', 'window')

    def __init__(self, value, unit, subject, years, noun, scenario, tokens, origin, rate=None, line=None, span=False, kind=None,
                 period=None, basis=''):
        self.window = None                      # the number of fiscal years a multi-year figure covers ("over the 5 fiscal years to FY2026"), or None
        self.basis = str(basis or '')           # the words that set the figure's basis apart (its conditions: "before one-time items")
        self.sub = sub_periods(period)          # the length of its period when it is not a year ('quarter', 'half', 'nine')
        self.span = span                        # a figure over several years (a compound rate, a change), which a sentence names by both ends
        # What the figure is: 'level', 'pts' (a change in points), 'relchange' (a change in percent or a multiple of a
        # span), 'change_abs' (a change in amounts), 'effect' (a bridge effect, a gap, a margin to add: printed as points)
        # or 'rate' (a rate a year over a span). A sentence states one of these in its own words, and only that kind matches.
        self.kind = kind or default_kind(unit, noun, line, origin, span)
        # The direction of a change, a rate or a growth figure (+1 up, -1 down), from the fact's own sign: "rose 1.8 points"
        # never matches a fall of 1.8 points.
        raw = float(value)
        self.neg = raw < 0              # the fact's own sign (value above is the magnitude)
        self.sign = (1 if raw > 0 else -1 if raw < 0 else None) if (self.kind in CHANGE_KINDS + ('rate',) or
                                                                      (unit == 'pct' and 'growth' in metric_words(line_head(line or noun)))) else None
        self.value, self.unit, self.subject, self.years = abs(float(value)), unit, subject, frozenset(y for y in years if y)
        # A value per share is told apart by its case, not its line (tokens below); other figures by the line they measure.
        self.noun, self.line = noun, line or noun
        self.metrics = frozenset() if unit == 'usd_ps' else metric_words(line_head(self.line))
        if 'margin' in self.metrics:
            self.metrics = frozenset({'margin'})        # every margin is the margin line; the kind of margin is read apart
        if self.metrics == frozenset({'rate'}) and re.search(r'\bgrow(?:th|ing|s)\b', str(self.line or ''), re.I):
            self.metrics = frozenset({'growth'})        # "segments growing at different rates" is no interest rate
        self.scenario, self.tokens, self.origin, self.rate = scenario, frozenset(tokens or ()), origin, rate

    def describe(self):
        bits = [self.origin]
        if self.subject:
            bits.append(self.subject)
        if self.years:
            bits.append('/'.join(f'FY{y}' for y in sorted(self.years)))
        if self.scenario and self.scenario != 'base':
            bits.append({'bear': 'pessimistic case', 'bull': 'optimistic case', 'alt': 'alternative case'}[self.scenario])
        return ', '.join(str(b) for b in bits)


_EFFECT_LABEL = re.compile(r'_change|\bchange\b|\beffects?\b|\bgap\b|\bspread\b|\bdifference\b|\bmove\b|\bmargin to add\b|'
                           r'\bsteps?\s+add\b|\bpoints?\s+added\b|\badded to\b|\b(?:value|amount)\s+per\s+share\s+steps?\b|\bshortfall\b|'
                           r'\bshort\s+of\b|\bper\s+(?:percentage\s+)?points?\b|\b(?:method|rates?)\s+steps?\b', re.I)
_RATE_LABEL = re.compile(r'\ba year\b|\bannual|\bcompound|\bper year\b|\bover the model years\b|\bcagr\b', re.I)
CHANGE_KINDS = ('pts', 'relchange', 'change_abs', 'effect')


def default_kind(unit, noun, line, origin, span=False):
    """The kind of a fact whose source did not type it: by its unit, then by the words of its own label."""
    if unit == 'pts':
        return 'pts'
    label = f'{origin} {noun or ""} {line or ""}'
    if unit == 'pct':
        if _RATE_LABEL.search(label):
            return 'rate'
        return 'effect' if _EFFECT_LABEL.search(label) else 'level'
    if unit in ('usd', 'usd_ps', 'x', 'bp') and _EFFECT_LABEL.search(label):
        return 'change_abs'
    return 'level'


UNRESOLVED = '?'          # the start of a subject no known company, segment or peer owns: it is never named by a sentence
_VERSION_WORDS = re.compile(r'\b(?:method|case|cases|scenario|scenarios|version|standard|counterfactual|pessimistic|optimistic|'
                            r'base|convention)\b', re.I)


class Pool:
    """Typed facts of one run, indexed by unit, with the names of the company, its segments and its peers.

    Only the company, its segments, its peers, the peer median and the index are subjects; any other subject a
    record names (a version of the method, a line) is the company's own figure, and its words that set one case
    apart (a month's rates, a fixed return) become tokens the sentence must share.
    """

    def __init__(self, company, base_fy=None, aliases=(), peers=(), segments=(), fye_month=None):
        self.company, self.base_fy, self.fye_month = company, base_fy, fye_month
        self.default_case = 'base'              # the case the workbook's "in use" rows and the exhibits' own forecast figures show
        self.peer_names = set()                 # the canonical names of the run's peers (the panel a sentence may name)
        self.qualified = {}                     # (subject, unit, value) of the facts stated on a basis -> (its words, its years)
        self.entries, self._index, self._keys = [], {}, {}
        self.subjects = {}                      # normalized alias -> canonical subject
        self.texts, self._doc_figures = {}, {}  # cited documents: id -> text, and its typed figures
        self.doc_subjects = {}                  # document id -> its issuer
        self.rates = {}                         # rate kind -> [Entry]
        self._finished = False
        for alias in (company,) + tuple(a for a in aliases if a):
            self.alias(alias, company)
        for alias in ('the company', 'consolidated', 'company-wide'):
            self.subjects[alias] = company
        for name in segments or ():
            if name and _norm(name) != _norm(company):
                self.alias(name)
        for name in peers or ():
            if name:
                self.alias(name)
                self.peer_names.add(name)
        for alias in ('median', 'the peers', 'rivals', 'competitors', 'peer median', 'median of the peers', 'median rivals'):
            self.subjects.setdefault(alias, 'peer median')
        for alias in ('s&p 500', 'the index', 'stylized s&p 500'):
            self.subjects.setdefault(alias, 'S&P 500')
        # The counts the pool itself knows: how many segments and peers the run holds ("three segments" is a claim like any figure).
        own_segments = {_norm(n) for n in segments or () if n and _norm(n) and _norm(n) != _norm(company)}
        if own_segments:
            self.add(len(own_segments), 'count', noun='segments businesses divisions', line='segments businesses divisions',
                     origin='the run\'s segment list')
        own_peers = {_norm(n) for n in peers or () if n and _norm(n)}
        if own_peers:
            self.add(len(own_peers) + 1, 'count', noun='companies in the comparison: the company and the others it is compared with',
                     line='companies in the comparison: the company and the others it is compared with', origin='the run\'s peer list and the company')
            self.add(len(own_peers), 'count', noun='peers companies rivals competitors retailers',
                     line='peers companies rivals competitors retailers', origin='the run\'s peer list')

    # names
    def alias(self, name, canonical=None):
        canonical = canonical or name
        norm = _norm(name)
        if not norm or len(norm) < 2:
            return
        self.subjects.setdefault(norm, canonical)
        words = norm.split()
        trimmed = [w for w in words if w not in ('inc', 'corp', 'co', 'company', 'corporation', 'com', 'ltd', 'plc', 'the', 'holdings',
                                                 'group')]
        if trimmed and ' '.join(trimmed) != norm:
            self.subjects.setdefault(' '.join(trimmed), canonical)
        if "'s" in str(name).replace('’', "'"):
            self.subjects.setdefault(_norm(str(name).replace('’', "'").replace("'s", 's')), canonical)   # "Sams Club US"
        if len(trimmed) >= 3 and trimmed[-1] == 'us':
            self.subjects.setdefault(' '.join(trimmed[:-1]), canonical)                                # "Sam's Club"
        generic = {'dollar', 'general', 'united', 'american', 'international', 'first', 'national', 'club', 'us', 'the', 'new', 'global',
                   'median', 'rivals', 'peers', 'walmart'}
        company_first = (_norm(self.company).split() or [''])[0]
        brand = re.match(r"^[A-Z]{2,4}(?:['\u2019]s)?(?=\s)", str(name).replace('\u2019', "'").strip())      # "BJ's Wholesale Club": the brand alone is the name
        if len(trimmed) >= 2 and (len(trimmed[0]) >= 4 or (brand and len(trimmed[0]) >= 2)) and trimmed[0] not in generic and \
                trimmed[0] != company_first:
            self.subjects.setdefault(trimmed[0], canonical)
        if canonical != self.company and len(trimmed) >= 2 and trimmed[0] == company_first:
            rest = ' '.join(trimmed[1:])
            if rest not in ('us', 'u s', 'inc') and len(rest) >= 5:
                self.subjects.setdefault(rest, canonical)      # "International" for Walmart International

    def subject_of(self, name):
        """(canonical subject, tokens): a known company, segment, peer, peer median or index; a name of a version of
        the method (a month's rates, a fixed return, a case) is the company's own, with the words that set it apart;
        any other name is unresolved, and an unresolved subject matches no sentence."""
        if name is None:
            return None, frozenset()
        text = str(name).strip()
        if not text:
            return None, frozenset()
        norm = _norm(text)
        found = self.subjects.get(norm)
        if found:
            return found, frozenset()
        trimmed = ' '.join(w for w in norm.split() if w not in ('inc', 'corp', 'co', 'company', 'corporation', 'com', 'ltd', 'the'))
        if trimmed in self.subjects:
            return self.subjects[trimmed], frozenset()
        if norm.startswith('median'):
            return 'peer median', frozenset()
        tokens = case_tokens(text) if re.search(r'\d|median|held|fixed', text, re.I) else frozenset()
        if tokens or _VERSION_WORDS.search(text):
            return self.company, tokens
        return UNRESOLVED + norm, frozenset()

    # facts
    def add(self, value, unit, *, subject=None, years=(), noun=None, scenario=None, tokens=(), origin='', rate=None,
            line=None, span=False, kind=None, period=None, basis='', inherit=False, window=None):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or abs(value) > 1e16:
            return None
        if unit not in UNITS:
            return None
        canonical, extra = self.subject_of(subject) if subject is not None else (None, frozenset())
        entry = Entry(value, unit, canonical, years, noun, scenario, frozenset(tokens or ()) | extra, origin, rate, line, span, kind,
                      period, basis)
        if inherit and entry.scenario is None and entry.years and self.base_fy is not None and min(entry.years) > self.base_fy and \
                unit not in ('usd_ps', 'count', 'years', 'number') and not entry.tokens and not entry.sub:
            # Every forecast figure belongs to a case. One that no label names inherits the case of the sheet section or exhibit it
            # sits in: the workbook's DCF sheet ("in use") and the exhibits show the case the file is saved on, the base case.
            entry.scenario = self.default_case
        entry.window = window
        self.entries.append(entry)
        if rate:
            self.rates.setdefault(rate, []).append(entry)
        self._finished = False
        return entry

    def finish(self):
        if self._finished:
            return self
        if not getattr(self, '_cases_counted', False):
            self._cases_counted = True
            scenarios = {e.scenario for e in self.entries if e.scenario in ('bear', 'base', 'bull')}
            if scenarios >= {'bear', 'bull'}:
                self.entries.append(Entry(len(scenarios | {'base'}), 'count', None, (), 'cases scenarios versions',
                                          None, (), 'the run\'s scenarios', line='cases scenarios versions'))
        if self.qualified:
            for e in self.entries:
                if e.origin.startswith('cell ') and not e.basis:
                    found = self.qualified.get((e.subject, e.unit, round(e.value * (-1 if e.neg else 1), 9)))
                    if found:
                        e.basis = found[0]
                        e.years = e.years or frozenset(found[1])
        self._index = {}
        for i, e in enumerate(self.entries):
            self._index.setdefault(e.unit, []).append((e.value, i))
        for unit in self._index:
            self._index[unit].sort()
        self._keys = {unit: [v for v, _ in rows] for unit, rows in self._index.items()}
        self._finished = True
        return self

    def plain_counterparts(self, entry, qualifiers):
        """Entries of the same subject, line, kind, case and period as ``entry`` that carry none of ``qualifiers`` (the line on its
        plain basis), each as (entry). The key is the line's words, the kinds of margin and line it names, the fiscal years and
        the case words; two entries with the same key are one line."""
        key = lambda e: (e.subject, e.unit, e.kind, e.metrics, frozenset(margin_kinds(e.line)), frozenset(line_kinds(e.line)), e.years, e.scenario, e.tokens,
                         e.sub)
        if getattr(self, '_plain_size', -1) != len(self.entries):
            self._plain, self._plain_size = {}, len(self.entries)
            for e in self.entries:
                if e.metrics and e.years and not _basis_words(e):
                    self._plain.setdefault(key(e), []).append(e)
        return self._plain.get(key(entry), [])

    def case_value(self, case='base'):
        """The model's value per share of one of the three scenarios (the standard method's own), or None."""
        for e in self.entries:
            if e.unit == 'usd_ps' and e.scenario == case and e.origin == f'valuation {case} per_share_value':
                return e.value
        return None

    def near(self, unit, low, high):
        self.finish()
        keys, rows = self._keys.get(unit) or [], self._index.get(unit) or []
        i = bisect.bisect_left(keys, low)
        out = []
        while i < len(keys) and keys[i] <= high:
            out.append(self.entries[rows[i][1]])
            i += 1
        return out

    # documents a passage may cite
    def add_text(self, identifier, text, subject=None):
        if identifier and text:
            self.texts[identifier] = text
            if subject:
                self.doc_subjects[identifier] = self.subject_of(subject)[0]

    def doc_figures(self, identifier):
        """[(figure, sentence metrics, sentence years, sentence words, words beside the figure)] of a cited document's figures."""
        if identifier in self._doc_figures:
            return self._doc_figures[identifier]
        out = []
        text = self.texts.get(identifier) or ''
        sentences = split_sentences(text[:3_000_000])
        for index, sentence in enumerate(sentences):
            figs = list(figures(sentence))
            if not figs:
                continue
            words, yrs = metric_words(sentence), years_of(sentence, self.fye_month)
            if _PROFIT_OVER_REVENUE.search(sentence):
                words = words | {'margin'}            # "operating income as a percentage of net sales" is the operating margin
            content = content_words(sentence)
            table_scale = _table_scale(sentence)
            if not table_scale and index + 1 < len(sentences) and _UNIT_NOTE.match(sentences[index + 1]):
                table_scale = _table_scale(sentences[index + 1][:60])    # a table's unit note under it ("* $ in millions")
            for f in figs:
                near = content_words(sentence[max(0, f.start - NEAR_CHARS):f.end + NEAR_CHARS])
                out.append((f, words, yrs, content, near, index))
                if table_scale and f.units in (('count', 'years', 'number'), ('number', 'x', 'usd_ps', 'count')) and f.decimals <= 3 and not f.words and f.scale == 1.0 and \
                        not _COUNT_ROW.search(sentence[max(0, f.start - 60):f.start]):
                    # a cell of a table headed "(Amounts in millions)": 285,482 is $285.5B, printed to the million. The cell stays a bare
                    # number too (a row of units or stores in the same table is no amount), and the row of a count is never an amount.
                    out.append((Figure(f.display, f.number, f.decimals, ('count', 'usd'), table_scale, f.start, f.end, printed=None),
                                words, yrs, content, near, index))
        self._doc_figures[identifier] = out
        return out


# ---------------------------------------------------------------- sentences and figures
_CASE_LABEL_WORDS = frozenset(MONTHS) | {'standard', 'method', 'rates', 'forecast', 'after', 'terminal', 'median', 'every', 'held', 'steps', 'step',
                                         'case', 'cases', 'value', 'price', 'share', 'change'}
NEAR_CHARS = 45                    # the words beside a figure: how far on either side
_COUNT_ROW = re.compile(r'\bunit\s+counts?\b|\bretail\s+units?\b|\bnumber\s+of\s+(?:stores|clubs|units|employees|associates|locations|customers|members|facilities|countries)\b|\b(?:stores|clubs|locations|facilities)\s+(?:at|in|open|operated)\b|\bemployees\b|\bassociates\b|'
                        r'\bcountries\b|\bcustomers\b|\bmembers\b|\bpercent(?:age)?\b|\bper\s+share\b', re.I)
_UNIT_NOTE = re.compile(r'^\W*(?:\$|dollars|amounts|usd)?\s*\(?in\s+(?:millions|thousands|billions)\b', re.I)
_TABLE_UNITS = re.compile(r'\([^()]*\bin\s+(millions|thousands|billions)\b[^()]*\)|\$\s*in\s+(millions|thousands|billions)\b', re.I)


def _table_scale(sentence):
    """The factor of a table's unit header ("(Amounts in millions)", "(Dollar amounts and retail square feet in millions)") for the cells
    of the sentence that holds it, or None. A header applies to the table of its own sentence only."""
    m = _TABLE_UNITS.search(sentence or '')
    return {'millions': 1e6, 'thousands': 1e3, 'billions': 1e9}[(m.group(1) or m.group(2)).lower()] if m else None


_ABBREV = re.compile(r'\b(?:U\.S|U\.K|Inc|Co|Corp|Ltd|No|vs|e\.g|i\.e|Dr|St|Mr|Ms|Jr|Sr|approx|est|Nos|Jan|Feb|Mar|Apr|Jun|Jul|'
                     r'Aug|Sep|Sept|Oct|Nov|Dec)\.$')


def split_sentences(text):
    """Sentences of a paragraph; a period after an abbreviation (U.S., Inc.) or inside a number ends none."""
    out = []
    for block in re.split(r'\n\s*\n|\n(?=\s*(?:[-*+]|\d+[.)])\s)', text or ''):
        block = re.sub(r'\s+', ' ', block).strip()
        if not block:
            continue
        start = 0
        for m in re.finditer(r'[.!?](?=["”’)\]*]*\s+["“‘(\[*]*[A-Z0-9$])', block):
            head = block[start:m.end()]
            if _ABBREV.search(head.rstrip('"”’)]*')):
                continue
            out.append(head.strip())
            start = m.end()
        if block[start:].strip():
            out.append(block[start:].strip())
    return out


class Figure:
    __slots__ = ('display', 'number', 'decimals', 'units', 'scale', 'start', 'end', 'words', 'kind', 'printed', 'noun', 'negative')

    def __init__(self, display, number, decimals, units, scale, start, end, words=False, kind='figure', printed=None, noun=None):
        self.negative = False           # printed with a leading minus or in parentheses as an accounting negative
        self.noun = noun                # the thing a spelled count counts ("segments")
        self.display, self.number, self.decimals, self.units, self.scale = display, number, decimals, units, scale
        self.start, self.end, self.words, self.kind = start, end, words, kind
        self.printed = printed          # the unit as printed: 'pct' (%), 'pts' (points), 'bp' (basis points) or None

    def __repr__(self):
        return f'Figure({self.display!r}, {self.units})'


_NUM = re.compile(
    r'(?P<cur>US\$|C\$|A\$|CA\$|\$|€|£|¥)?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)'
    r'(?:(?P<dur>-(?:year|month|week|day|quarter)s?)\b|'
    r'(?:\s?(?P<scale>trillion|billion|million|thousand|bn|mn|tn|T|B|M|K)(?![A-Za-z]))?'
    r'(?:(?:\s|-(?=point|pts?\b|pp\b|percent|basis))?(?P<unit>%|percent(?:age\s+points?)?|per\s+cent|points?|pts|pp|bps?|basis\s+points?|x(?![A-Za-z])|×|times|'
    r'years?|months?)(?![A-Za-z]))?)')
_REF_WORD = re.compile(r'(?:\b(?:sections?|exhibits?|appendix|appendices|tables?|items?|notes?|rules?|parts?|forms?|pages?|'
                       r'chapters?|articles?|questions?|steps?|risks?|findings?|signposts?|nos?\.?|number|class|series|'
                       r'phase|tier|level|version|v|round|wave|S&P|Russell|Nasdaq|NASDAQ|FTSE|Stoxx|STOXX|MSCI|Nikkei|DAX|'
                       r'CAC|Dow|Fortune|Top)\s*$)', re.I)
_REF_LIST = re.compile(r'\b(?:sections?|exhibits?|tables?|appendix|items?|notes?|parts?|steps?|questions?|findings?|signposts?)'
                       r'\s+[A-Z]?\d+(?:\s*(?:,|and|to|or)\s*[A-Z]?\d+)*\s*(?:,|and|to|or)\s*$', re.I)
_DATE_BEFORE = re.compile(_MONTH_RE + r'\s+$', re.I)
_DATE_AFTER = re.compile(r'^\s+' + _MONTH_RE, re.I)


_SIGNED_PAREN = re.compile(r'\b(?:of|was|were|is|are|at|to|a|an|had|with|recorded|reported|posted|totall?ed|reached|came\s+to)\s*\($', re.I)


def figures(text):
    """The figures printed in ``text``, with the units each could be. Years, dates, references and names are left out.
    A figure with a leading minus, or in parentheses where an amount stands, is negative."""
    text = text or ''
    for f in _figures(text):
        before, after = text[:f.start], text[f.end:]
        if before[-1:] in ('-', '\u2212') and (len(before) < 2 or before[-2] in ' \t(\u201c"\u2018\'') and not f.words:
            f.negative = True
        elif before[-1:] == '(' and after[:1] == ')' and _SIGNED_PAREN.search(before) and not f.words:
            f.negative = True
        yield f


def _figures(text):
    for m in _NUM.finditer(text):
        start, end = m.start(), m.end()
        before, after = text[:start], text[end:]
        prev = before[-1:] if before else ''
        if prev and (prev.isalnum() or prev in '._/#&@'):
            continue                                   # inside a word, an id, a version or a path (FY2026, v3.8, A9)
        if prev == '-' and len(before) >= 2 and before[-2].isalpha():
            continue                                   # COVID-19, S-1, EX-99
        if after[:1].isalpha() and not (m.group('scale') or m.group('unit')):
            continue                                   # 1st, 3M, 10K
        if (m.group('scale') or '').lower() == 'm' and not m.group('cur') and not m.group('unit') and '.' not in m.group('num') and \
                m.group('num') in ('3', '6', '9', '12') and re.match(r'^\s*(?:to|through|ended|ending|from|and)?\s*(?:' + _MONTH_RE + r')', after, re.I):
            continue                                   # "9M to Oct 2025": nine months, not nine million
        if re.match(r'^-[A-Z]', after) or re.match(r'^\(k\)', after) or re.match(r'^:\d', after):
            continue                                   # 10-K, 20-F, 401(k), 12:00
        if re.match(r'^\.\d', after):
            continue
        raw = m.group('num').replace(',', '')
        try:
            number = float(raw)
        except ValueError:
            continue
        decimals = len(raw.split('.')[1]) if '.' in raw else 0
        cur, scale_word, unit_word, dur = m.group('cur'), (m.group('scale') or '').lower(), (m.group('unit') or '').lower(), m.group('dur')
        if (_REF_WORD.search(before[-24:]) or _REF_LIST.search(before[-60:])) and not (cur or scale_word or unit_word):
            continue                                   # section 4, Exhibit 12, table F3, S&P 500, Question 2
        if not (cur or scale_word or unit_word or dur) and decimals == 0 and len(raw) == 4 and 1900 <= number <= 2099:
            continue                                   # a year: read as the period, not as a figure
        if not (cur or scale_word or unit_word) and decimals == 0 and (_DATE_BEFORE.search(before[-14:]) or _DATE_AFTER.match(after)):
            continue                                   # November 25, 25 November
        if re.match(r'^(?:st|nd|rd|th)\b', after):
            continue
        if cur and not (scale_word or unit_word) and decimals == 0 and number in (1, 10, 100, 1000) and \
                (re.search(r'\b(?:every|each|per|a|an)\s+$', before[-8:]) or re.match(r'^\s+of\b', after)):
            continue                                   # "every $100 of revenue", "$1 of invested capital": a basis
        if unit_word in ('month', 'months') and not cur and not scale_word and re.match(r'^\s*(?:to|through|ended|ending|from)\s+(?:' + _MONTH_RE + r'|the\b|\w+\s+\d)', after, re.I):
            continue                                   # "6 months to July 31, 2026": a period, named by its end
        if dur:
            kind = dur[1:].rstrip('s')
            units = ('years',) if kind == 'year' else ('months',) if kind == 'month' else ('count',)
            yield Figure(m.group(0), number, decimals, units, 1.0, start, end, kind='duration')
            continue
        scale = SCALES.get(scale_word, 1.0) if scale_word else 1.0
        if scale_word in ('t', 'b', 'm', 'k') and not cur:
            # "8.0B shares" is a count; a bare capital letter after a number with no $ is rarely anything else
            pass
        printed = None
        if unit_word.startswith('percentage point') or unit_word in ('points', 'point', 'pts', 'pp'):
            units, printed = ('pts', 'pct'), 'pts'
        elif unit_word in ('%', 'percent', 'per cent'):
            units, printed = ('pct', 'pts'), 'pct'
        elif unit_word in ('bp', 'bps') or unit_word.startswith('basis point'):
            units, printed = ('bp',), 'bp'
        elif unit_word in ('x', '×', 'times'):
            units = ('x', 'number')
        elif unit_word in ('year', 'years'):
            units = ('years', 'count')
        elif unit_word in ('month', 'months'):
            units = ('months', 'count')
        elif cur and cur not in ('$', 'US$'):
            units = ('foreign',)                       # a currency the run holds no figure in (€, £, ¥, C$)
        elif cur:
            units = ('usd',) if scale_word else ('usd_ps', 'usd')
        elif scale_word:
            units = ('count', 'usd')
        elif decimals:
            units = ('number', 'x', 'usd_ps', 'count')
        else:
            units = ('count', 'years', 'number')
        yield Figure(m.group(0).strip(), number, decimals, units, scale, start, end, printed=printed)
    for m in NUMBER_IN_WORDS.finditer(text):
        value = word_value(m.group('w'))
        u = m.group('u').lower()
        if u.startswith('dollar'):
            units, scale = ('usd_ps', 'usd'), 1.0
        elif u.startswith('cent'):
            units, scale, value = ('usd_ps',), 1.0, value / 100
        elif 'point' in u and 'basis' not in u:
            units, scale = ('pts', 'pct'), 1.0
        elif 'basis' in u:
            units, scale = ('bp',), 1.0
        elif u in ('percent', 'per cent') or re.match(r'per\s+cent', u):
            units, scale = ('pct', 'pts'), 1.0
        elif u == 'times':
            units, scale = ('x', 'number'), 1.0
        else:
            units, scale = ('count', 'usd'), SCALES[u]
        printed = 'pts' if units[0] == 'pts' else 'pct' if units[0] == 'pct' else 'bp' if units[0] == 'bp' else None
        yield Figure(m.group(0), value, 0, units, scale, m.start(), m.end(), words=True, printed=printed)
    yield from word_figures(text)


# Numbers written in words that are still claims (rule 10 wants them as numbers; until the writer does, they are traced like
# any figure): fractions ("half", "a third", "two-thirds"), multiples ("doubled", "tripled", "twice") and small counts.
_FRACTION_NUM = {'a': 1, 'an': 1, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9}
_FRACTION_DEN = {'half': 2, 'halves': 2, 'third': 3, 'thirds': 3, 'fourth': 4, 'fourths': 4, 'quarter': 4, 'quarters': 4, 'fifth': 5,
                 'fifths': 5, 'sixth': 6, 'sixths': 6, 'seventh': 7, 'sevenths': 7, 'eighth': 8, 'eighths': 8, 'ninth': 9,
                 'ninths': 9, 'tenth': 10, 'tenths': 10}
_FRACTION = re.compile(
    r'(?<![\w-])(?P<num>a|an|one|two|three|four|five|six|seven|eight|nine)[- ](?P<den>thirds?|fourths?|quarters?|fifths?|sixths?|'
    r'sevenths?|eighths?|ninths?|tenths?)(?![\w-])(?!\s+(?:quarter|party|time|year|case|tier|round|wave|leg|consecutive|straight|day|'
    r'week|month|place|largest|biggest|segment|of\s+(?:the\s+)?(?:fiscal|year|quarter)))', re.I)
_HALF = re.compile(r'(?<![\w-])(?<!first )(?<!second )(?<!1st )(?<!2nd )(?:one-|a\s+)?(?:half|halves)(?![\w-])(?!\s+(?:a\s+(?:percentage\s+)?point|year|'
                   r'yearly|of\s+(?:the\s+)?(?:fiscal|year)|the\s+year))(?!-(?:year|point))', re.I)
_IN_TEN = re.compile(r'\b(?P<num>one|two|three|four|five|six|seven|eight|nine)\s+(?:in|out\s+of)\s+(?P<den>three|four|five|six|eight|ten|twenty)\b', re.I)
_MULTIPLE = re.compile(r'(?<![\w-])(?:(?P<mult>doubl(?:ed|es|ing)|tripl(?:ed|es|ing)|trebl(?:ed|es|ing)|quadrupl(?:ed|es|ing)|halv(?:ed|es|ing)|'
                       r'double(?![- ](?:digit|digits|check|counted|counting|entry|click|down|dip|take|header))|triple(?![- ](?:digit|digits|a\b|net|play))|'
                       r'quadruple)|'
                       r'(?P<twice>twice)|(?P<fold>(?:two|three|four|five|six|seven|eight|nine|ten)[- ]?fold))(?![\w-])(?!\s+as\b)', re.I)
_MULT_VALUE = {'doubl': 2.0, 'tripl': 3.0, 'trebl': 3.0, 'quadrupl': 4.0, 'halv': 0.5}
_FOLD = {'two': 2.0, 'three': 3.0, 'four': 4.0, 'five': 5.0, 'six': 6.0, 'seven': 7.0, 'eight': 8.0, 'nine': 9.0, 'ten': 10.0}
_COUNTED = re.compile(r'(?<![\w-])(?P<w>two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(?:(?:main|major|reportable|operating|'
                      r'business|distinct|different|other|top|largest|biggest)\s+)?(?P<noun>segments|companies|peers|rivals|competitors|retailers|'
                      r'cases|scenarios|versions|businesses|divisions|brands|banners|formats)\b', re.I)


def word_figures(text):
    """Figures written in words that are not covered by NUMBER_IN_WORDS: fractions, multiples and small counts."""
    for m in _FRACTION.finditer(text):
        den = _FRACTION_DEN[m.group('den').lower()]
        num = _FRACTION_NUM[m.group('num').lower()]
        if m.group('den').lower() in ('quarter', 'quarters') and m.group('num').lower() in ('a', 'an', 'one') and \
                re.match(r'^\s*(?:[a-z]+\s+)?(?:ago|earlier|later|before|after)\b', text[m.end():], re.I):
            continue                                          # "a quarter ago" is a period
        yield Figure(m.group(0), 100.0 * num / den, 0, ('pct', 'pts'), 1.0, m.start(), m.end(), words=True, kind='fraction', printed='pct')
    for m in _HALF.finditer(text):
        yield Figure(m.group(0), 50.0, 0, ('pct', 'pts'), 1.0, m.start(), m.end(), words=True, kind='fraction', printed='pct')
    for m in _IN_TEN.finditer(text):
        yield Figure(m.group(0), 100.0 * _FRACTION_NUM[m.group('num').lower()] / word_value(m.group('den')), 0, ('pct', 'pts'), 1.0,
                     m.start(), m.end(), words=True, kind='fraction', printed='pct')
    for m in _MULTIPLE.finditer(text):
        if m.group('mult'):
            value = _MULT_VALUE[next(k for k in _MULT_VALUE if m.group('mult').lower().startswith(k))]
        elif m.group('twice'):
            value = 2.0
        else:
            value = _FOLD[next(k for k in _FOLD if m.group('fold').lower().startswith(k))]
        yield Figure(m.group(0), value, 1, ('x',), 1.0, m.start(), m.end(), words=True, kind='multiple')
    for m in _COUNTED.finditer(text):
        yield Figure(m.group(0), word_value(m.group('w')), 0, ('count',), 1.0, m.start(), m.end(), words=True, kind='counted',
                     noun=m.group('noun').lower())


def _factor(unit):
    return _PCT if unit in ('pct', 'pts') else 1.0


def candidates(pool, figure):
    """Facts of a unit the figure can be whose value prints as the figure at its precision."""
    tol = 0.5 * 10 ** -figure.decimals + 1e-9 * max(1.0, abs(figure.number))
    out = []
    for unit in figure.units:
        if unit == 'bp':
            for u, f in (('bp', 1.0), ('pts', 1e4), ('pct', 1e4)):
                out += pool.near(u, (figure.number - tol) / f, (figure.number + tol) / f)
            continue
        factor = _factor(unit) / figure.scale
        out += pool.near(unit, (figure.number - tol) / factor, (figure.number + tol) / factor)
    return out


# ---------------------------------------------------------------- the context of a sentence
_CLAUSE = re.compile(r'[;()]|,\s|\s(?:and|while|against|but|or|versus|vs\.?|compared with|where|whereas)\s', re.I)
_BACK = re.compile(r'^\W*(?:that|this|these|those|it|its|they|such|the same|(?:on|at|in|with|under|for)\s+(?:that|this|these|those|the same))\b', re.I)
_PRONOUN = re.compile(r'\b(?:it|its|they|their|the segment|the business)\b', re.I)
_LOWEST = re.compile(r'\bat least\b|\bfloor\b|\bmost generous\b|\blowest\b|\bminimum\b|\bas low as\b', re.I)
_HIGHEST = re.compile(r'\bat most\b|\bhighest\b|\bpeak\b|\bbest\b|\bceiling\b|\bmaximum\b|\brecord\b|\bas high as\b', re.I)


_DATE_COMMA = re.compile(_MONTH_RE + r'\s+\d{1,2},(?=\s+(?:19|20)\d\d)')


def clause_bounds(sentence, start, end):
    # The comma in "January 31, 2025" does not end a clause (the year is part of the date).
    masked = _DATE_COMMA.sub(lambda m: m.group(0)[:-1] + ' ', sentence)
    bounds = [0] + [m.end() for m in _CLAUSE.finditer(masked) if m.end() <= start] + [len(sentence)]
    left = max(b for b in bounds if b <= start)
    right = min([m.start() for m in _CLAUSE.finditer(masked) if m.start() >= end] + [len(sentence)])
    return left, right


def clause_at(sentence, start, end):
    """The clause of a sentence that holds the span [start, end)."""
    left, right = clause_bounds(sentence, start, end)
    return sentence[left:right]


# What a figure's own words say it is: a change (a verb of change or "by" before it, a comparative after it), a rate a
# year, or a level (anything else). A unit and a kind are requirements, read from the sentence's words.
_CHANGE_GOV = re.compile(
    r"\b(?:rose|rises?|risen|rising|fell|falls?|fallen|falling|dropp?(?:ed|s)|drops?|declin(?:e|ed|es|ing)|increas(?:e|ed|es|ing)|"
    r"decreas(?:e|ed|es|ing)|grew|grows?|grown|growing|gain(?:ed|s|ing)?|lost|los(?:e|es|ing)|widen(?:ed|s|ing)?|"
    r"narrow(?:ed|s|ing)?|expand(?:ed|s|ing)?|shr[aiu]nk|shrinks?|shrinking|climb(?:ed|s|ing)?|jump(?:ed|s|ing)?|"
    r"surg(?:e|ed|es|ing)|improv(?:e|ed|es|ing)|add(?:ed|s|ing)?|cut|cuts|cutting|lift(?:ed|s|ing)?|slip(?:ped|s)?|swung|"
    r"swings?|moved?|moves|chang(?:e|ed|es|ing)|tak(?:es|ing|e)\s+back|giv(?:es|ing|e)\s+back|(?<!make\s)(?<!makes\s)(?<!made\s)(?<!making\s)up|down|by)\s+(?:(?!(?:to|from|at|of|was|were|is|are|in|on|for|and|than|against|with)\b)[\w'\u2019-]+\s+){0,2}"
    r"(?:(?:about|roughly|nearly|almost|only|just|some|around|another|"
    r"an\s+additional|a\s+further|as\s+much\s+as|more\s+than|less\s+than|over|at\s+least)\s+)?(?:US)?\$?\s*$", re.I)
_CHANGE_AFTER = re.compile(r"^\s*(?:%|percent|points?|pp|bps?|basis\s+points?)?\s*(?:higher|lower|(?:more|less)(?!\s+(?:US)?\$?\s*\d)|faster|slower|ahead|"
                           r"behind|greater|smaller|wider|narrower|larger|bigger|(?:rise|increase|gain|jump|climb|expansion|fall|drop|decline|"
                           r"decrease|loss|slide|dip|contraction|improvement|deterioration)s?)\b", re.I)
_DOWN_WORDS = re.compile(r"\b(?:tak(?:es|ing|e)\s+back|giv(?:es|ing|e)\s+back|fell|falls?|fallen|falling|dropp?(?:ed|s)|drops?|declin(?:e|ed|es|ing)|decreas(?:e|ed|es|ing)|lost|los(?:e|es|ing)|"
                         r"shr[aiu]nk|shrinks?|shrinking|slipp?(?:ed|s)?|down|cut|cuts|cutting|lower|smaller|less)\b", re.I)
_UP_WORDS = re.compile(r"\b(?:rose|rises?|risen|rising|grew|grows?|grown|growing|increas(?:e|ed|es|ing)|gain(?:ed|s|ing)?|climb(?:ed|s|ing)?|"
                       r"jump(?:ed|s|ing)?|surg(?:e|ed|es|ing)|up|higher|larger|bigger|more|expand(?:ed|s|ing)?|add(?:ed|s|ing)?|lift(?:ed|s|ing)?|"
                       r"improv(?:e|ed|es|ing))\b", re.I)
_RATE_AFTER = re.compile(r"^\s*(?:%|percent)?\s*(?:(?:a|per|each|every)\s+year\b|annually\b|yearly\b|a\s+year\b|compound)", re.I)
_RATE_BEFORE = re.compile(r"\b(?:annual(?:ized|ly)?|compound(?:ed)?|CAGR|yearly)\b(?:\s+[\w-]+){0,4}\s*$", re.I)
_PRICE_CLAUSE = re.compile(r"\b(?:share|stock|market)\s+price\b|\bprice\s+of\b|\b(?:trades?|trading|priced|quoted|closed)\s+at\b|"
                           r"\bshares?\s+(?:cost|sell|sold)\b|\bthe\s+price\b", re.I)
_VALUE_WORDS = re.compile(r"\bvalues?d?\b|\bworth\b|\bcases?\b|\bmethod\b", re.I)
_GROUP_PEER = re.compile(r"\b(?:peers?|peer\s+(?:group|set|median)|rivals?|competitors?|median|comparable\s+(?:companies|retailers|firms)|"
                         r"other\s+(?:retailers|companies|firms|chains)|the\s+group)\b", re.I)
_GROUP_INDEX = re.compile(r"\b(?:S&P\s*500|the\s+index|benchmark)\b", re.I)
_GROUP_OTHER = re.compile(r"\b(?:industry|sector|market(?!\s+(?:price|value|cap\w*|data|share|rates?|capital\w*|consensus))|"
                          r"average\s+(?:company|retailer|firm|peer|business)|typical\s+(?:company|retailer|firm|business)|"
                          r"most\s+(?:retailers|companies|firms)|all\s+(?:retailers|companies|firms))\b", re.I)
_POSSESSIVE = re.compile(r"((?:[A-Z][\w&.-]*(?:['\u2019]s)?\s+){0,3}[A-Z][\w&.-]*)(?:['\u2019]s|(?<=s)['\u2019])(?=\s+[a-z])")
_GENERIC_OWNERS = {'management', 'investors', 'analysts', 'shareholders', 'the', 'we', 'our', 'fy', 'sec', 'gaap', 'it', 'its', 'this',
                   'that', 'these', 'those', 'one', 'each', 'every', 'both', 'all', 'no', 'a'}
_PROFIT_OVER_REVENUE = re.compile(r"\b(?:operating\s+)?(?:profit|income|earnings|ebit)\w*\s+(?:as\s+a\s+(?:share|percent(?:age)?|fraction|proportion)\s+of|over|"
                                  r"divided\s+by|per\s+dollar\s+of)\s+(?:(?:its|the|total|net|our)\s+)*(?:revenues?|sales|net sales)\b", re.I)
_OF_REVENUE = re.compile(r"^\s*(?:of|on)\s+(?:(?:its|the|total|net|segment|consolidated|our)\s+)*(?:revenues?|sales|net sales)\b", re.I)


# ---------------------------------------------------------------- names the pool cannot resolve
# Any proper-noun phrase in a figure's clause that is no known subject (the company, its segments, its peers, the index) is an
# unresolved subject: its figures are no fact of the company's. Words that start a capital letter without naming a company
# (months, a method's cases, a rate, a source, a form's name) are listed; a sentence-initial single word counts only when a
# verb of reporting follows it.
_NAME_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9&.'\u2019-]*")
_NOT_NAMES = {m.lower() for m in MONTHS} | {m[:3] for m in MONTHS} | {
    'sept', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday', 'fy', 'exhibit', 'exhibits', 'table', 'tables',
    'section', 'appendix', 'figure', 'note', 'notes', 'class', 'series', 'item', 'part', 'form', 'rule', 'case', 'cases', 'scenario',
    'base', 'pessimistic', 'optimistic', 'bear', 'bull', 'standard', 'treasury', 'federal', 'reserve', 'fed', 'gaap', 'ifrs', 'sec',
    'edgar', 'xbrl', 'excel', 'damodaran', 'mauboussin', 'morningstar', 'bloomberg', 'yahoo', 'finance', 'nasdaq', 'nyse', 'russell',
    's&p', 'dow', 'jones', 'us', 'u.s.', 'u.s', 'american', 'americans', 'americas', 'europe', 'asia', 'china', 'india', 'canada',
    'mexico', 'africa', 'japan', 'international', 'united', 'states', 'kingdom', 'congress', 'tl;dr', 'ebit', 'ebitda', 'roic',
    'wacc', 'cagr', 'eps', 'dcf', 'ceo', 'cfo', 'coo', 'chief', 'financial', 'officer', 'executive', 'board', 'directors', 'company',
    'inc', 'corp', 'co', 'ltd', 'plc', 'the', 'a', 'an', 'its', 'our', 'we', 'it', 'this', 'that', 'these', 'those', 'in', 'on', 'at',
    'for', 'from', 'to', 'by', 'of', 'with', 'and', 'but', 'or', 'if', 'while', 'as', 'since', 'after', 'before', 'during', 'over',
    'under', 'against', 'between', 'because', 'both', 'each', 'every', 'all', 'no', 'not', 'only', 'even', 'still', 'yet', 'also',
    'here', 'there', 'when', 'where', 'which', 'who', 'what', 'how', 'then', 'thus', 'so', 'their', 'his', 'her', 'one', 'two',
    'three', 'four', 'five', 'half', 'first', 'second', 'third', 'fourth', 'last', 'next', 'other', 'another', 'such', 'some', 'most',
    'many', 'few', 'more', 'less', 'much', 'any', 'whether', 'however', 'although', 'though', 'once', 'until', 'unless', 'than',
    'revenue', 'revenues', 'sales', 'profit', 'income', 'margin', 'margins', 'earnings', 'growth', 'cash', 'debt', 'capital', 'cost',
    'costs', 'value', 'price', 'shares', 'share', 'return', 'returns', 'operating', 'net', 'gross', 'free', 'total', 'average',
    'median', 'peers', 'peer', 'rivals', 'competitors', 'industry', 'market', 'model', 'forecast', 'year', 'years', 'quarter',
    'month', 'months', 'investors', 'analysts', 'management', 'shareholders', 'segment', 'segments', 'stores', 'store', 'business'}
_REPORT_VERBS = re.compile(r'^\s*(?:also\s+|then\s+|again\s+|still\s+)?(?:earned|earns|posted|posts|reported|reports|delivered|delivers|made|makes|had|has|'
                           r'generated|generates|spent|spends|paid|pays|grew|grows|lost|loses|ran|runs|kept|keeps|booked|books|recorded|'
                           r'recorded|supplied|supplies|achieved|achieves|saw|sees|trades|traded|trails|trailed|leads|led)\b', re.I)


def _strip_possessive(token):
    return re.sub(r"(?:['\u2019]s|(?<=s)['\u2019])$", '', token)


_SUFFIXES = {'inc', 'corp', 'corporation', 'co', 'company', 'plc', 'ltd', 'llc', 'holdings', 'group', 'sa', 'ag', 'nv', 'se'}
_ATTRIBUTION = re.compile(r'(?:according\s+to|per|from|via|by|source|said|says|told|writes|wrote|notes|noted|reported\s+by|estimates?\s+by|'
                          r'in\s+a\s+(?:note|report)\s+by)\W*$', re.I)
_ACRONYM_CUE = re.compile(r'(?:\b(?:at|for|than|against|versus|vs\.?|with|like|unlike|and)\s+)$', re.I)


def name_mentions(pool, text, *, sentence_initial=False):
    """[(start, end, name, canonical)] of the names in ``text``, in order: a known subject (company, segment, peer, peer median
    or index) carries its canonical name; any other proper-noun phrase (capitalized words, with "of" and "&" joining them,
    outside the words listed as no names) carries None. A name introduced as a source ("according to Moody's") is left out."""
    tokens = [(m.start(), m.end(), m.group(0)) for m in _NAME_TOKEN.finditer(text)]
    known = [None] * len(tokens)
    norms = [_norm(_strip_possessive(t)) for _, _, t in tokens]
    spans = []
    i = 0
    while i < len(tokens):
        for j in range(min(len(tokens), i + 6), i, -1):
            key = ' '.join(norms[i:j]).strip()
            if key in pool.subjects:
                for k in range(i, j):
                    known[k] = pool.subjects[key]
                spans.append((i, j))
                i = j - 1
                break
        i += 1

    def capital(i):
        t = _strip_possessive(tokens[i][2])
        return bool(t) and t[0].isupper() and known[i] is None and not any(c.isdigit() for c in t) and len(t.strip('.')) >= 2 and \
            t.lower().strip('.') not in _NOT_NAMES

    def adjacent(a, b):
        return re.fullmatch(r'\s*', text[tokens[a][1]:tokens[b][0]]) is not None
    out = [(tokens[i][0], tokens[j - 1][1], text[tokens[i][0]:tokens[j - 1][1]], known[i]) for i, j in spans]
    i = 0
    while i < len(tokens):
        if not capital(i):
            i += 1
            continue
        j = i + 1
        while j < len(tokens):
            if capital(j) and adjacent(j - 1, j):
                j += 1
            elif tokens[j][2].lower() in ('of', '&') and j + 1 < len(tokens) and capital(j + 1) and adjacent(j - 1, j) and adjacent(j, j + 1):
                j += 2
            else:
                break
        while j < len(tokens) and tokens[j][2].lower().strip('.,') in _SUFFIXES and adjacent(j - 1, j):
            j += 1                                # "Tesco PLC", "Aldi Inc."
        first_in_text = not text[:tokens[i][0]].strip()
        after = text[tokens[j - 1][1]:]
        single = j - i == 1
        word = tokens[i][2]
        skip = False
        if single and first_in_text and sentence_initial and not _REPORT_VERBS.match(after):
            skip = True                       # a sentence opens with a capital: a name only when a verb of reporting follows it
        elif single and word.isupper() and len(word) <= 5 and not (_REPORT_VERBS.match(after) or _ACRONYM_CUE.search(text[:tokens[i][0]])):
            skip = True                       # an acronym alone is no company unless it reports or is compared
        elif _ATTRIBUTION.search(text[max(0, tokens[i][0] - 28):tokens[i][0]]):
            skip = True
        if not skip:
            out.append((tokens[i][0], tokens[j - 1][1], text[tokens[i][0]:tokens[j - 1][1]], None))
        i = j
    return sorted(out)


def unknown_names(pool, text, *, sentence_initial=False):
    """[(start, end, name)] of the proper-noun phrases in ``text`` that the pool cannot resolve to a company, a segment, a
    peer or the index."""
    return [(a, b, n) for a, b, n, c in name_mentions(pool, text, sentence_initial=sentence_initial) if c is None]



# ---------------------------------------------------------------- what a sentence says about a figure beyond its value
# Sign (a minus, parentheses, "loss", "deficit", "credit balance"), line qualifiers (non-GAAP, IFRS, constant currency, ...),
# the security a per-share figure is of, "rounds up/down to", and formula wording are requirements, not decoration: a figure
# traces only to a fact that has them.
_NEG_BEFORE = re.compile(r"\bminus\s+$|\b(?:lost|burned|burnt|bled)\s+(?:about\s+|roughly\s+|approximately\s+)?$|\b(?:loss(?:es)?|deficit|shortfall|negative(?:\s+\w+)?|net\s+outflow|credit\s+balance)\s+(?:of\s+|was\s+|were\s+|is\s+|at\s+|"
                         r"totall?ing\s+|came\s+to\s+|reached\s+)?(?:about\s+|roughly\s+|approximately\s+)?(?:an?\s+)?[\(\-−]?\s*$", re.I)
_NEG_AFTER = re.compile(r"^\s*(?:(?:operating|net|pretax|pre-tax|segment|cash|trading|annual|total|gross|after-tax)\s+)?(?:credit\s+balance|deficit|loss(?:es)?|shortfall|net\s+outflow)\b", re.I)
_NEG_LINE = re.compile(r"\bloss(?:es)?\b|\bdeficit\b|\bnegative\b|\boutflow\b|\bshortfall\b|\bcredit\b", re.I)

QUALIFIERS = (
    ('non-GAAP', re.compile(r"\bnon[- ]?GAAP\b|(?<![-\w])adjusted(?![-\w])|\bas\s+adjusted\b|\bpro\s+forma\b|\bunderlying\b", re.I),
     re.compile(r"non[- ]?gaap|(?<![-\w])adjusted|pro\s+forma|underlying", re.I)),
    ('IFRS', re.compile(r"\bIFRS\b"), re.compile(r"ifrs", re.I)),
    ('constant currency', re.compile(r"\bconstant[- ]currency\b|\bcurrency[- ]neutral\b|\bat\s+constant\s+(?:exchange\s+)?rates?\b", re.I),
     re.compile(r"constant[- ]currency|currency[- ]neutral|constant\s+(?:exchange\s+)?rate", re.I)),
    ('same-store or comparable', re.compile(r"\bsame[- ](?:store|club|sales|restaurant|unit)s?\b|\bcomparable[- ](?:store|club|sales|unit)s?\b|"
                                            r"\bcomps?\b|\blike[- ]for[- ]like\b|\bcomp\s+sales\b", re.I),
     re.compile(r"same[- ](?:store|club|sales|restaurant|unit)|comparable|\bcomps?\b|like[- ]for[- ]like", re.I)),
    ('organic', re.compile(r"\borganic(?:ally)?\b", re.I), re.compile(r"organic", re.I)),
    ('e-commerce or online', re.compile(r"\be-?commerce\b|\bonline\b|\bdigital\s+(?:sales|revenue|channel)", re.I),
     re.compile(r"e-?commerce|online|digital", re.I)),
    ('membership', re.compile(r"\bmembership\b", re.I), re.compile(r"membership", re.I)),
    ('advertising', re.compile(r"\badvertising\b", re.I), re.compile(r"advertising", re.I)),
    ('subscription', re.compile(r"\bsubscriptions?\b", re.I), re.compile(r"subscription", re.I)),
    ('licensing', re.compile(r"\blicen[cs](?:e|es|ing)\s+(?:revenue|income|fees?)\b|\broyalt(?:y|ies)\b", re.I),
     re.compile(r"licen[cs]|royalt", re.I)),
    ('discontinued operations', re.compile(r"\bdiscontinued\s+operations?\b", re.I), re.compile(r"discontinued", re.I)),
    ('before one-off items', re.compile(r"\b(?:before|excluding|ex|net\s+of|without|stripping\s+out|adjusting\s+for)\s+(?:the\s+)?(?:any\s+)?"
                                        r"(?:one[\s-]?(?:off|time)|special|unusual|non[\s-]?recurring|restructuring|exceptional)\s+(?:charges?|items?|costs?|gains?|expenses?)\b|"
                                        r"\bone[\s-]?(?:off|time)\s+(?:charges?|items?)\s+(?:excluded|removed|stripped|added\s+back)\b", re.I),
     re.compile(r"one[\s-]?(?:off|time)|special\s+items?|unusual|non[\s-]?recurring|restructuring|exceptional", re.I)),
)
# The qualifiers that change the basis of a figure (the same line on another basis is another number): an unqualified sentence may
# not trace to a fact that exists on such a basis when the run holds the same line unqualified with another value.
BASIS_QUALIFIERS = ('non-GAAP', 'IFRS', 'constant currency', 'organic', 'discontinued operations', 'before one-off items')
SECURITY = re.compile(r"\bclass\s+[A-C]\b|\bseries\s+[A-Z]\b|\bpreferred\b|\bpreference\s+(?:shares?|stock)\b|\bdepositary\b|\bdepository\b|"
                      r"\bADRs?\b|\bADSs?\b|\bGDRs?\b|\bwarrants?\b|\bconvertible\s+(?:shares?|stock|notes?)\b|\brestricted\s+(?:shares?|stock)\b", re.I)
_ROUNDS = re.compile(r"\bround(?:s|ed|ing)?\s+(up|down)\s+(?:to\s+)?(?:about\s+|roughly\s+|approximately\s+)?$", re.I)
_FORMULA = re.compile(r"(?P<a>[^,;.]{3,60}?)\s+(?:divided\s+by|÷|over|/)\s+(?P<b>[^,;.]{3,60}?)(?=\s+(?:produced|gave|yielded|equals?|equaled|"
                      r"results?\s+in|resulted\s+in|came\s+to|was|is|were|are|makes?|made|=)\b|\s*=)", re.I)
_NUMERATOR_WORDS = {'profit', 'income', 'ebit', 'ebitda', 'earnings'}


def entry_text(entry):
    return f'{entry.line or ""} {entry.noun or ""}'.lower()


def formula_problem(entry, sentence, figure):
    """None, or why the sentence's "A divided by B" is not how the fact is computed (a margin is a profit over revenue; a ratio
    named by a line such as "capex as a share of revenue" is its first over its second)."""
    m = _FORMULA.search(sentence)
    if not m or figure.start < m.end('b'):
        return None
    a, b = metric_words(m.group('a')), metric_words(m.group('b'))
    if not a or not b:
        return None
    line = entry.line or entry.noun or ''
    head = line_head(line)
    if 'margin' in entry.metrics:
        num, den = {'profit'} | (_NUMERATOR_WORDS & set(metric_words(head))), {'revenue'}
    else:
        num = set(metric_words(head))
        rest = line[len(head):] if line.startswith(head) else ''
        den = set(metric_words(rest)) or ({'revenue'} if _DENOMINATOR.search(line) else set())
    if not num:
        return None
    if num & set(b) and (not den or den & set(a)) and not (num & set(a)):
        return 'is the inverse of the formula the sentence states (it divides the other way round)'
    if not num & set(a) or (den and not den & set(b)):
        return 'is not the ratio the sentence\'s formula states'
    return None


# ---------------------------------------------------------------- lines of the model's bridge, ratios and per-share values
# The valuation bridge has distinct lines: the present value of the forecast years, the present value after the forecast (the
# terminal value), enterprise value, the claims between the two values, equity value and the value per share. An amount of one
# line is never the amount of another, whatever their word sets share ("value").
BRIDGE_ROLES = (
    ('claims', re.compile(r"\bnet\s+debt\b|\bother\s+claims\b|\bequity\s+bridge\s+items?\b|\bbridge\s+items?\b|\bclaims\b|"
                          r"\bequity\s+value\s+less\s+enterprise\s+value\b|\benterprise\s+value\s+less\s+equity\s+value\b|\bnet\s+of\s+the\s+items\s+above\b|"
                          r"\bnoncontrolling\s+interests?\b", re.I)),
    ('pv_terminal', re.compile(r"\bpresent\s+value\s+(?:of\s+(?:the\s+)?(?:terminal|value\s+after)|after\s+the\s+forecast|beyond\s+the\s+forecast)|"
                               r"\bPV\s+of\s+(?:the\s+)?terminal\b|\bpresent\s+value\s+of\s+(?:the\s+)?years\s+after\b", re.I)),
    # plain "terminal value": the exhibits print the present value under that label, the workbook also holds the value at the end of
    # the forecast; either is the line a sentence's "terminal value" or "terminal enterprise value" names
    ('terminal', re.compile(r"\bterminal\s+value\b|\bvalue\s+after\s+the\s+forecast\b", re.I)),
    ('pv_forecast', re.compile(r"\bpresent\s+value\s+of\s+(?:the\s+)?(?:forecast|explicit|model\s+years|cash\s+flows?|free\s+cash|fcff|ten|first)|"
                               r"\bforecast\s+cash\s+flows?\b|\bPV\s+of\s+(?:the\s+)?(?:forecast|cash)|\bvalue\s+of\s+the\s+forecast\s+years\b|"
                               r"\bforecast[\s-]years?['’]?\s+(?:present\s+value|value)\b|\bpresent\s+value\s+of\s+(?:the\s+)?(?:forecast|model)\b", re.I)),
    ('equity', re.compile(r"\bequity\s+value\b|\bvalue\s+of\s+(?:the\s+|its\s+|our\s+)?equity\b|\bequity['’]s\s+value\b", re.I)),
    ('ev', re.compile(r"\benterprise\s+value\b|\bEV\b(?!\s*/)|\bfirm\s+value\b|\btotal\s+(?:firm|company)\s+value\b", re.I)),
)
_ROLE_NAMES = {'claims': 'the claims between enterprise value and equity value (net debt and other claims)',
               'pv_terminal': 'the present value after the forecast (the terminal value)', 'terminal': 'the terminal value',
               'pv_forecast': 'the present value of the forecast years', 'equity': 'equity value', 'ev': 'enterprise value'}


def bridge_roles(text):
    """{role: [position]} of the valuation-bridge lines a text names. A phrase that names the claims or the two present values
    is not also read as the enterprise or equity value it sits inside ("present value of terminal value")."""
    found, taken = {}, []
    for role, pattern in BRIDGE_ROLES:
        for m in pattern.finditer(text or ''):
            if any(a <= m.start() < b for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            found.setdefault(role, []).append(m.start())
    return found


_RATIO_KEYS = (
    ('cogs', r"cost\s+of\s+(?:revenues?|sales|goods\s+sold)"),
    ('ocf', r"operating\s+cash(?:\s+flows?)?|cash\s+(?:flows?\s+)?(?:from|provided\s+by|generated\s+by|used\s+in)\s+operat\w+|cash\s+from\s+operations"),
    ('fcf', r"free\s+cash(?:\s+flows?)?|fcff?"),
    ('gross_profit', r"gross\s+(?:profit|income)"),
    ('op_profit', r"operating\s+(?:profit|income|earnings)|(?:income|profit)\s+from\s+operations|ebit(?!da)"),
    ('ebitda', r"ebitda"),
    ('net_income', r"net\s+(?:income|profit|earnings)"),
    ('opex', r"operating\s+expenses?|opex|sg&a|selling,?\s+general(?:\s+and|\s*&)\s+administrative(?:\s+expenses?)?|total\s+expenses?"),
    ('capex', r"capital\s+expenditures?|capex|capital\s+spending"),
    ('dividends', r"dividends?"),
    ('buybacks', r"share\s+repurchases?|buybacks?|repurchases?"),
    ('assets', r"total\s+assets|assets"),
    ('equity', r"(?:shareholders?|stockholders?)['’]?\s+equity|book\s+(?:value|equity)"),
    ('invested_capital', r"invested\s+capital"),
    ('ev', r"enterprise\s+value"),
    ('market_cap', r"market\s+(?:cap|capitali[sz]ation|value\s+of\s+(?:the\s+)?equity)"),
    ('revenue', r"revenues?|(?:net\s+)?sales|turnover"),
)
_RATIO_RE = [(k, re.compile(r'\b(?:%s)\b' % p, re.I)) for k, p in _RATIO_KEYS]
_RATIO_JUNK = re.compile(r"\b(?:growth|grew|increase[sd]?|decrease[sd]?|change[sd]?|declin\w+|gain\w*|improv\w+|expansion|rise[ns]?|rising|fall\w*|"
                         r"per\s+share|per\s+\$|difference|gap|forecast|projected|price|value\b)", re.I)
_RATIO_CUT = re.compile(r"\s+(?:in|for|at|during|from|versus|vs\.?|against|compared|and|while|but|when|as|was|were|is|are|which|that|or|than|"
                        r"to|by|after|before|with|on|under|across|over|between|through|since|this|last|next|the\s+year)\b|[,;:.()\[\]]|$", re.I)
_RATIO_SPLIT = re.compile(r"\s+(?:as\s+an?\s+(?:share|percent(?:age)?|fraction|proportion|ratio)\s+of|as\s+a\s+%\s+of|over|divided\s+by|per\s+(?:\$\s?100|dollar)\s+of)\s+|"
                          r"\s*/\s*|\s+to\s+(?=(?:total\s+)?(?:revenue|sales|assets|equity|operating)\b)", re.I)
_MARGIN_RATIO = (('gross_profit', r"\bgross\s+(?:profit\s+)?margins?\b"), ('op_profit', r"\b(?:operating|ebit)\s+(?:profit\s+)?margins?\b"),
                 ('net_income', r"\bnet\s+(?:profit\s+)?margins?\b"), ('ebitda', r"\bebitda\s+margins?\b"))


def ratio_key(phrase):
    """The one line a phrase names ("Walmart's total revenue", "operating cash flow", "cost of revenue"), the earliest it names,
    or None for a phrase that names none or is a growth, a change, a price or a per-share figure."""
    phrase = str(phrase or '')
    best = None
    for key, rx in _RATIO_RE:
        m = rx.search(phrase)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), key)
    return best[1] if best else None


def entry_ratio(entry):
    """(numerator, denominator) lines of a percent fact from its own label, either of them None when the label does not say:
    "capital expenditure as a share of revenue", "Operating expenses / revenue", "share of segment operating profit", a margin
    (its profit over revenue), "Where $100 of revenue goes"."""
    if entry.unit != 'pct':
        return None, None
    for text in (entry.line, entry.noun):
        text = str(text or '')
        parts = _RATIO_SPLIT.split(text, maxsplit=1)
        if len(parts) == 2:
            den = _RATIO_CUT.split(parts[1], maxsplit=1)[0]
            num, den_key = ratio_key(parts[0]), ratio_key(den)
            if den_key and not _RATIO_JUNK.search(den):
                return num, den_key
        m = re.search(r"\bshares?\s+of\s+(?P<den>[^,;.()]{1,60})", text, re.I)
        if m and not re.search(r"\bshare\s+of\s+(?:the\s+)?(?:market|price|value)", text, re.I):
            den = _RATIO_CUT.split(m.group('den'), maxsplit=1)[0]
            den_key = ratio_key(den)
            if den_key and not _RATIO_JUNK.search(den):
                return None, den_key
    text = str(entry.line or '')
    for key, pattern in _MARGIN_RATIO:
        if re.search(pattern, text, re.I):
            return key, 'revenue'
    m = re.search(r"\$\s?100\s+of\s+(revenues?|sales)\b", f'{entry.line or ""} {entry.noun or ""}', re.I)
    if m:
        return ratio_key(entry.line), 'revenue'
    return None, None


_RATIO_VERB = re.compile(r"\s*\b(?:was|were|is|are|took|takes|consumed|consumes|absorbed|absorbs|accounted\s+for|accounts\s+for|represented|represents|"
                         r"supplied|supplies|made\s+up|makes\s+up|came\s+to|comes\s+to|stood\s+at|ran\s+at|reached|equall?ed|equals|amounted\s+to|"
                         r"used|uses|ate|eats|swallowed|claimed|claims|cost|costs|totall?ed|grew\s+to|fell\s+to|rose\s+to|averaged|ran|stands|"
                         r"remained|stayed|held|came|made|makes|spent|spends|paid|pays|returned|returns|generated|generates|contributed|"
                         r"contributes|delivered|delivers|provided|provides|funded|funds|covered|covers)\b.*$", re.I)


def sentence_ratio(sentence, figure, before):
    """(numerator, denominator) lines the sentence states for one percentage: "X took 20.7% of Y", "X as a share of Y was 20.7%",
    "the share of Y that X took was 20.7%", each None when the words do not say. ``before`` is the clause before the figure."""
    after = sentence[figure.end:]
    m = re.match(r"^\s*(?:%|percent(?:age)?)?\s*(?:of|on)\s+(?P<den>[^,;.()]{1,80})", after, re.I)
    if m:
        den = _RATIO_CUT.split(m.group('den'), maxsplit=1)[0]
        den_key = ratio_key(den) if not _RATIO_JUNK.search(den) else None
        if den_key:
            num_text = _RATIO_VERB.sub('', before)
            # the numerator is the phrase right before the verb; a long lead-in names no numerator ("keeps cash up to 2% of revenue")
            return (ratio_key(num_text) if len(num_text.split()) <= 6 else None), den_key
    parts = _RATIO_SPLIT.split(before, maxsplit=1)
    if len(parts) == 2:
        den = _RATIO_CUT.split(parts[1], maxsplit=1)[0]
        den_key = ratio_key(den) if not _RATIO_JUNK.search(den) else None
        if den_key:
            return ratio_key(parts[0]), den_key
    m = re.search(r"\b(?:share|percent(?:age)?|fraction|proportion|portion)\s+of\s+(?P<den>[^,;.()]{1,80})", before, re.I)
    if m:
        den = _RATIO_CUT.split(m.group('den'), maxsplit=1)[0]
        den_key = ratio_key(den) if not _RATIO_JUNK.search(den) else None
        if den_key:
            return ratio_key(before[:m.start()]), den_key
    return None, None


# The model's values per share are diluted: the equity value over the diluted share count. A sentence that gives another basis
# (basic, issued, undiluted, before dilution, before awards or options) for them is wrong.
_BASIS_NOT_DILUTED = re.compile(
    r"\bbasic\b|\bun-?diluted\b|\bnon-?diluted\b|\bnot\s+(?:yet\s+)?diluted\b|\bpre-?dilut\w*\b|\bex-?dilution\b|"
    r"\b(?:before|without|excluding|ignoring|absent|prior\s+to)\s+(?:any\s+|the\s+|all\s+)?(?:(?:employee|equity|stock|share)[\s-]+(?:based\s+)?)?"
    r"(?:dilution|dilutive|awards?|options?|warrants?|rsus?|restricted\s+stock|share[\s-]+based|stock[\s-]+based|convertibles?)\b|"
    r"\bpre-?(?:option|award|rsu|warrant|conversion)\b|\bissued\s+(?:share|shares|stock|count)\b|\bshares?\s+(?:issued|in\s+issue)\b|"
    r"\b(?:outstanding|issued)\s+share\s+count\b|\bshare\s+count\s+(?:before|without|excluding)\b|\bbefore\s+(?:the\s+)?(?:share\s+count\s+)?(?:is\s+)?diluted\b", re.I)
_BASIS_DILUTED = re.compile(r"(?<!non-)(?<!non\s)(?<!not\s)(?<!un-)\bdiluted\b", re.I)


# Rates carry a tax basis (a cost of debt before or after tax) and an inflation basis (nominal or real). The model's rates are
# nominal; its cost of debt is held before and after tax; its discount rate is the after-tax weighted cost of capital; its
# cost of equity, Treasury rate, premium and growth rates carry no tax basis.
_TAX_PRE = re.compile(r"\bpre-?\s?tax\b|\bbefore[\s-]+tax(?:es)?\b|\bgross\s+of\s+tax\b|\btax-?exclusive\b", re.I)
_TAX_POST = re.compile(r"\bafter[\s-]+tax(?:es)?\b|\bpost-?\s?tax\b|\bnet\s+of\s+tax(?:es)?\b|\btax-?(?:affected|adjusted)\b", re.I)
_INFL_REAL = re.compile(r"\breal\s+(?:terms|rates?|yields?|cost|discount|treasury|risk[\s-]free|growth|terminal|return)\b|\bin\s+real\s+terms\b|"
                        r"\binflation[\s-]+(?:adjusted|corrected|indexed)\b|\bTIPS\b|\bnet\s+of\s+inflation\b|\breal\b(?=\s+(?:[\w-]+\s+){0,3}(?:rate|yield|cost|growth|premium)\b)", re.I)
_INFL_NOMINAL = re.compile(r"\bnominal\b", re.I)
_RATE_WORDS = re.compile(r"\b(?:rates?|yields?|cost\s+of\s+(?:debt|equity|capital)|WACC|premium|discount|growth|treasur\w+|risk[\s-]free)\b", re.I)


_VALUE_UP = (r"raises?|raised|lifts?|lifted|boosts?|boosted|increases?|increased|improves?|improved|adds?\s+to|grows?|grew|rises?|rose|climbs?|climbed|"
             r"jumps?|jumped|helps?|supports?|pushes?\s+(?:the\s+value\s+)?(?:up|higher)|takes?\s+(?:the\s+value\s+)?up|expands?")
_VALUE_DOWN = (r"lowers?|lowered|cuts?|reduces?|reduced|trims?|trimmed|drops?|dropped|erodes?|eroded|decreases?|decreased|shrinks?|shrank|falls?|fell|"
               r"declines?|declined|slips?|slipped|sinks?|sank|hurts?|depresses?|pulls?\s+(?:the\s+value\s+)?down|pushes?\s+(?:the\s+value\s+)?(?:down|lower)|"
               r"takes?\s+(?:the\s+value\s+)?down|undercuts?|shaves?")
_VERB_ANY = "(?:" + _VALUE_UP + "|" + _VALUE_DOWN + ")"
_NOT_VERB_WORD = r"(?!" + _VERB_ANY + r"\b)[\w'\u2019$-]+"
_VALUE_MOVE = re.compile(r"\b(?P<verb>" + _VERB_ANY + r")\b(?:\s+" + _NOT_VERB_WORD + r"){0,3}?\s+"
                         r"(?:value|worth|valuation|answer)\b(?:\s+per\s+share)?(?:\s+" + _NOT_VERB_WORD + r"){0,3}?\s+(?:to|at|toward|towards)\s+"
                         r"(?:about\s+|roughly\s+|around\s+|nearly\s+|only\s+)?$", re.I)
_VALUE_MOVE2 = re.compile(r"\b(?:value|worth)\b(?:\s+per\s+share)?\s+(?P<verb>" + _VERB_ANY + r")\s+(?:[a-z]+\s+){0,2}?(?:to|at)\s+"
                          r"(?:about\s+|roughly\s+|around\s+|nearly\s+|only\s+)?$", re.I)
_INPUT_UP = re.compile(r"\b(?:higher|rising|raising|raised|rise\s+in|increase\s+in|increasing|increased|above)\b", re.I)
_INPUT_DOWN = re.compile(r"\b(?:lower|falling|lowering|lowered|cut\s+in|fall\s+in|drop\s+in|decrease\s+in|decreasing|decline\s+in|below|cutting)\b", re.I)


def value_move_sign(verb):
    return 1 if re.fullmatch(_VALUE_UP, verb.strip(), re.I) else -1


def input_sign_of_text(text):
    """+1 when a text says an input went up (higher, a rise in, raising, +2 points), -1 when down, 0 when neither or both."""
    up = bool(_INPUT_UP.search(text)) or any(t.startswith('+') for t in signed_point_tokens(text))
    down = bool(_INPUT_DOWN.search(text)) or any(t.startswith('-') for t in signed_point_tokens(text))
    return 1 if up and not down else -1 if down and not up else 0


def input_sign_of_tokens(tokens):
    """The same, from the words of a case's label ("higher", "lower", "+2 points", "-1 points")."""
    up = 'higher' in tokens or any(str(t).startswith('+') for t in tokens)
    down = 'lower' in tokens or any(str(t).startswith('-') for t in tokens)
    return 1 if up and not down else -1 if down and not up else 0


def _basis_words(entry):
    """The basis-changing qualifiers (non-GAAP, IFRS, constant currency, organic, discontinued operations, before one-off items)
    the fact's own words carry: its label, its noun, its conditions and its origin."""
    text = f'{entry.line or ""} {entry.noun or ""} {entry.basis} {entry.origin}'.replace('_', ' ')
    return {name for name, said, held in QUALIFIERS if name in BASIS_QUALIFIERS and held.search(text)}


# ---------------------------------------------------------------- the case a paragraph is in
# A paragraph reads one case at a time: "Letting new capital earn 25% ... Letting it earn 15% adds $15.02" names the return in
# one sentence and the method in the one before. The case words a sentence does not repeat are carried from the sentences before it
# in its paragraph, except the ones it names itself: a sentence that names its own rates, or its own return, has switched.
DEFAULT_TOKENS = frozenset({'standard', 'standard method', 'nov 2026', 'november'})     # the standard method at the valuation date: implied
_RATE_DATE_TOKEN = re.compile(r'^[a-z]{3} \d{4}$')
_PARAM_PCT = re.compile(r"(?:\bearn(?:s|ing|ed)?\s+(?:an?\s+|the\s+)?(?:[\w-]+\s+){0,2}?|\breturns?\s+(?:of\s+|on\s+new\s+capital\s+(?:of\s+)?)?|"
                        r"\bnew\s+capital\s+(?:at\s+|of\s+)?)(\d+(?:\.\d+)?)\s?%|(\d+(?:\.\d+)?)\s?%\s+(?:return|after\s+the\s+forecast)", re.I)
_NEW_CAPITAL = re.compile(r'\b(?:return\s+on\s+)?new\s+capital\b', re.I)


def rate_tokens(text):
    """The rate sets a text names: the months of its rates ("aug 2021") and the median of the last years ("median")."""
    out = {t for t in context_tokens(text) if _RATE_DATE_TOKEN.match(t)}
    if re.search(r'\bmedian\b', text or '', re.I):
        out.add('median')
    return out


def param_pcts(text):
    """The returns a text sets as a parameter ("new capital earning 15%", "a 25% return"), as the case tokens write them."""
    return {f'{float(a or b):g}%' for a, b in _PARAM_PCT.findall(text or '')}


def carried_tokens(prior):
    """{'rates', 'pct', 'topic'}: the case words the sentences before carry on, each from the nearest sentence that names it."""
    out = {'rates': set(), 'pct': set(), 'topic': set()}
    for sentence in reversed(prior[-4:]):
        if not out['rates']:
            out['rates'] = rate_tokens(sentence)
        if not out['pct']:
            out['pct'] = param_pcts(sentence)
        if not out['topic'] and _NEW_CAPITAL.search(sentence):
            out['topic'] = {'new capital', 'earns'}
    return out


def _numeric_token(token):
    """A token that is a number of the case ("15%", "+1.69 points", "20 years", "aug 2021"), not a word: a case is told by it."""
    return token.endswith('%') or token.endswith(' points') or token.endswith(' years') or bool(_RATE_DATE_TOKEN.match(token))


def figure_names_own_parameter(figure, missing):
    """True when the only parameters a sentence leaves out are the figure's own ("letting new capital earn 25% adds ..." the 25% is the figure)."""
    if figure is None:
        return False
    own = {f'{figure.number:g}%'} if figure.printed == 'pct' else set()
    return missing <= own


def _token_stem(token):
    if token.endswith('%') or ' ' in token or _RATE_DATE_TOKEN.match(token):
        return token
    if token.endswith('ing') and len(token) > 5:
        return token[:-3]
    if token.endswith('ed') and len(token) > 5:
        return token[:-2]
    if token.endswith('es') and len(token) > 5:
        return token[:-1]
    return token[:-1] if token.endswith('s') and not token.endswith('ss') and len(token) > 4 else token


_SCAFFOLD_TOKENS = frozenset({'against', 'changing', 'changed', 'convention', 'conventions', 'standard', 'standard method', 'nov 2026', 'november',
                              'base', 'method', 'step', 'steps', '#gap', '#runner-up', 'highest', 'lowest', 'one', 'time', 'reached',
                              'new capital', 'return on new capital', 'earns'})      # the return's own words go with its percentage, which is checked apart


class Context:
    """What a sentence names: fiscal years, subjects, lines, the case and the words that tell cases apart.

    Years, subjects and lines are read from the figure's own clause first ("7.7% in FY2012 and 5.2% in FY2026"
    gives each figure its year), then from the sentence; a sentence that names no company and refers back
    ("It earned 7.7%") takes the subjects of the sentence before it.
    """

    def __init__(self, pool, sentence, around='', previous='', figures_=(), where='', carried=None, frame=(), document=None):
        self.pool, self.sentence = pool, sentence
        self.document = document
        self.frame = tuple(frame)           # the exhibits the sentence and the sentences before it in its paragraph cite: the paragraph's own
        self.carried = carried or {'rates': set(), 'pct': set(), 'topic': set()}
        self.figures, self.where = tuple(figures_), where
        self.fye = getattr(pool, 'fye_month', None)
        self.exhibits = exhibit_keys(sentence)       # the exhibits the sentence cites: its figures are theirs
        self.years = years_of(sentence, self.fye)
        self.subjects = named_subjects(pool, sentence)
        self.sentence_named = set(self.subjects)
        self.previous_subjects = named_subjects(pool, previous) if previous else set()
        self.previous_text = previous or ''
        self.previous_metrics = metric_words(previous) if previous else frozenset()
        self.earlier_metrics = frozenset()       # the lines of the three sentences before it in its paragraph ("the figure was 18.7%")
        self.words = content_words(sentence + ' ' + (previous or ''))
        if not self.subjects and _PRONOUN.search(sentence):
            self.subjects = self.previous_subjects or {pool.company}
        self.metrics = metric_words(sentence)
        self.tokens = context_tokens(sentence + ' ' + around) | set(content_words(sentence + ' ' + around))
        if _LOWEST.search(sentence + ' ' + around):
            self.tokens.add('lowest')
        if _HIGHEST.search(sentence):
            self.tokens.add('highest')
        self.own_rates = rate_tokens(sentence + ' ' + around)
        self.own_pcts = param_pcts(sentence + ' ' + around)
        self.scenarios = {scenario_of(w) for w in re.findall(r'\b(?:pessimistic|optimistic|bear|bull|base)\b', sentence, re.I)}
        self.group = bool(_SCENARIO_GROUP.search(sentence))
        self.company = pool.company
        self.content = content_words(sentence) - content_words(pool.company)

    def _sy(self, text):
        return _stated_years(text, self.fye)

    def _years_of_figure(self, figure):
        """The fiscal years a figure is stated for: those of its own clause, else of the nearest clause before it that names any ("From FY2013 to
        FY2026, operating expenses rose the most in FY2016, by 89 bp": the 89 bp is FY2016's), else of the sentence."""
        left, right = clause_bounds(self.sentence, figure.start, figure.end)
        own = self._sy(self.sentence[left:right])
        if own:
            return own
        masked = _DATE_COMMA.sub(lambda m: m.group(0)[:-1] + ' ', self.sentence)
        starts = [0] + [m.end() for m in _CLAUSE.finditer(masked) if m.end() <= left]
        for a, b in reversed(list(zip(starts, starts[1:] + [left]))):
            found = self._sy(self.sentence[a:b])
            if found:
                return found
        return self._sy(self.sentence)

    def local_before(self, figure):
        """The words of the figure's clause before it, back to the previous figure of the clause."""
        left, _ = clause_bounds(self.sentence, figure.start, figure.end)
        prior = [f.end for f in self.figures if left < f.end <= figure.start]
        return self.sentence[max([left] + prior):figure.start]

    def ledger_key(self, figure, entry):
        """What the sentence says one figure is, for the report-wide ledger: (subjects, line words, the case it names, the years it
        names, unit, number, rounding, the fact it resolved to). Two sentences with the same first five and different numbers that
        both resolve to facts of the run say two things about one line."""
        years, subjects, metrics = self.for_figure(figure)
        tol = 0.5 * 10 ** -figure.decimals * figure.scale
        return (frozenset(subjects), frozenset(metrics), self.scenario_for(figure), frozenset(y for y, _ in years),
                figure.units[0] if figure.units else None, figure.number * figure.scale, tol, entry)

    _ELLIPSIS = re.compile(r"^(?:\s+(?:of|for|on|in|from)\s+(?:(?!(?:and|while|but|or)\b)[\w'\u2019-]+\s+){1,6})?\s*,?\s*(?:and|while|but|or)\s+"
                           r"(?:(?:the\s+|its\s+|their\s+)?(?!(?:is|are|was|were|has|have|had|gives?|gave|equals?|reach\w*|comes?|came|leaves?|puts?|"
                           r"brings?|takes?|took)\b)[\w'\u2019-]+(?:\s+(?!(?:is|are|was|were|has|have|had|gives?|gave|equals?|reach\w*|comes?|came|"
                           r"leaves?|puts?|brings?|takes?|took)\b)[\w'\u2019-]+){0,4}\s+)?(?:US)?\$?\s*$", re.I)

    def figure_kind(self, figure):
        """'rate' (a rate a year), 'change' (a change over a span) or 'level', as the figure's own words say."""
        left, _ = clause_bounds(self.sentence, figure.start, figure.end)
        before, after = self.sentence[left:figure.start], self.sentence[figure.end:figure.end + 40]
        if _RATE_AFTER.match(after) or _RATE_BEFORE.search(before[-70:]):
            return 'rate'
        governed = _CHANGE_GOV.search(before)
        if governed or _CHANGE_AFTER.match(after):
            if governed and re.match(r'\s*add(?:s|ed|ing)?\b', governed.group(0), re.I) and len(self._sy(self.sentence)) < 2 and \
                    not re.search(r'\b(?:from|since|over|between)\b', self.sentence, re.I):
                return 'either'                  # "operating lease liabilities add $15.6B": a balance that adds to another, no change over time
            return 'change'
        # "Gross margin gains add $14.2B, of which Walmart U.S. supplies $5.1B": the parts of an amount that was added are changes too
        broken = re.search(r'\bof\s+which\b', self.sentence[:figure.start], re.I)
        if broken:
            head = [f for f in self.figures if f.end <= broken.start()]
            if head and _CHANGE_GOV.search(self.sentence[max(0, head[-1].start - 80):head[-1].start]):
                return 'change'
        # "The optimistic revenue adds $7.62, and the optimistic margins $11.96": the second clause has no verb of its own and keeps the
        # first one's, so its figure is a change like the figure before it.
        prior = [f for f in self.figures if f.end <= figure.start]
        if prior:
            last = prior[-1]
            gap = self.sentence[last.end:figure.start]
            if len(gap) < 70 and self._ELLIPSIS.match(gap) and (_CHANGE_GOV.search(self.sentence[max(0, last.start - 80):last.start])):
                return 'change'
        return 'level'

    def direction(self, figure):
        """+1 when the words next to a figure say it went up, -1 when down, None when they say neither (or both)."""
        left, _ = clause_bounds(self.sentence, figure.start, figure.end)
        before = self.sentence[max(left, figure.start - 45):figure.start]
        after = self.sentence[figure.end:figure.end + 25]
        # the verb closest to the figure, before it; else a comparative right after it
        best = None
        for rx, sign in ((_UP_WORDS, 1), (_DOWN_WORDS, -1)):
            for m in rx.finditer(before):
                if best is None or m.start() > best[0]:
                    best = (m.start(), sign)
        if best:
            return best[1]
        up, down = _UP_WORDS.match(after.lstrip(' %points')) if False else None, None
        m = re.match(r"^\s*(?:%|percent|points?|pp|bps?)?\s*(higher|lower|more|less|faster|slower|greater|smaller|larger|bigger|"
                     r"rises?|increases?|gains?|jumps?|climbs?|expansions?|falls?|drops?|declines?|decreases?|loss(?:es)?|slides?|dips?|"
                     r"contractions?|improvements?|deteriorations?)\b", after, re.I)
        if m:
            return 1 if m.group(1).lower() in ('higher', 'more', 'faster', 'greater', 'larger', 'bigger', 'rise', 'rises', 'increase', 'increases',
                                              'gain', 'gains', 'jump', 'jumps', 'climb', 'climbs', 'expansion', 'expansions', 'improvement',
                                              'improvements') else -1
        return None

    def group_subject(self, figure):
        """The peer median, the index or an unresolved group or outside company the figure's clause is about, or None."""
        local = self.local_before(figure)
        found = []
        masked_local = time_median_masked(local)
        for rx, name in ((_GROUP_PEER, 'peer median'), (_GROUP_INDEX, 'S&P 500'), (_GROUP_OTHER, UNRESOLVED + 'group')):
            found += [(m.end(), name) for m in rx.finditer(masked_local)]
        # The subject a figure belongs to is the last name before it in the sentence ("Home Depot earned ...", "For Home Depot,
        # revenue was ...", "At Zenith Holdings the margin was ..."), or the name right after it ("4.2% at Home Depot"). A name
        # that no known subject owns (the company, a segment, a peer, the index) makes the figure no figure of the company's.
        offset = figure.start - len(local)
        mentions = name_mentions(self.pool, self.sentence[:figure.start], sentence_initial=True)
        if mentions and mentions[-1][3] is None:
            found.append((max(0, mentions[-1][1] - offset), UNRESOLVED + 'outside company'))
        if not mentions and _PRONOUN.search(self.sentence[:figure.start]) and self.previous_text:
            # "Home Depot is the largest home retailer. It earned 4.2%.": the pronoun takes the name before it, known or not
            earlier = name_mentions(self.pool, self.previous_text, sentence_initial=True)
            if earlier and earlier[-1][3] is None:
                found.append((len(local), UNRESOLVED + 'outside company'))
        after = re.match(r'^\s*(?:%|percent|points?|pts|x|times)?\s*(?:at|for|of|by|from|in|on)\s+([A-Z][^,.;()]{0,60})', self.sentence[figure.end:])
        if after and unknown_names(self.pool, after.group(1)):
            found.append((len(local) + 1, UNRESOLVED + 'outside company'))
        for m in _POSSESSIVE.finditer(local):
            name = m.group(1)
            words = _norm(name).split()
            if not words or words[0] in _GENERIC_OWNERS or not metric_words(local[m.end():m.end() + 45]):
                continue
            pool = self.pool
            known = any(' '.join(words[i:j]) in pool.subjects for i in range(len(words)) for j in range(i + 1, len(words) + 1))
            if not known:
                found.append((m.end(), UNRESOLVED + 'outside company'))
        if not found:
            return None
        end, name = max(found)
        later = named_subjects(self.pool, local[end:]) - {'peer median', 'S&P 500'}
        return None if later else name

    _PRICE_AFTER = re.compile(r"^\s*(?:(?:a|per|each)\s+share\s+)?(?:(?:share|stock|market)\s+price\b|price(?![\w-])(?!\s+(?:target|range|band|tag|point)))", re.I)
    _PRICE_BEFORE = re.compile(r"\b(?:share|stock|market)\s+prices?\s*(?:[:,]|\(|of|at|is|was|are|were|stood\s+at|closed\s+at|near|around|about|"
                               r"roughly|to|from)?\s*(?:(?:of|at|near|around|about|roughly|to|from)\s*)*(?:a\s+|an\s+|the\s+)?$", re.I)

    def price_figure_of(self, figure):
        """True when a per-share figure stands next to "share price", "stock price" or "market price" ("a $131.94 share price", "the stock
        price is $131.94"): it is the price the market pays, which has no case, whatever case the rest of the sentence names."""
        if not figure.units or figure.units[0] not in ('usd_ps', 'usd'):
            return False
        return bool(self._PRICE_AFTER.match(self.sentence[figure.end:figure.end + 40]) or
                    self._PRICE_BEFORE.search(self.sentence[max(0, figure.start - 48):figure.start]))

    def scenario_for(self, figure):
        """The scenario grammatically attached to one figure, including parallel lists.

        In "the pessimistic and optimistic cases are worth $21 and $44", the two scenario
        names and two per-share figures pair in reading order.  A single named scenario
        governs every figure in its clause.
        """
        if self.price_figure_of(figure):
            return None                       # the market price has no case
        mentions = scenario_mentions(self.sentence)
        peers = [f for f in self.figures if f.units and f.units[0] == figure.units[0] and not self.price_figure_of(f)]
        if len(mentions) == len(peers) and len(mentions) > 1:
            try:
                return mentions[peers.index(figure)][1]
            except ValueError:
                pass
        local = scenario_mentions(clause_at(self.sentence, figure.start, figure.end))
        if len(local) == 1:
            return local[0][1]
        if len({name for _, name in mentions}) == 1:
            return mentions[0][1]
        if re.search(r'\b(?:we forecast|our forecast|our plan|the forecast)\b', clause_at(self.sentence, figure.start, figure.end), re.I):
            return 'base'
        return None

    def value_case_for(self, figure):
        """The scenario named for a per-share value, or the base-case shorthand.

        Only the report title may omit a case.  "Our value" and "standard method" are
        explicit base-case shorthands everywhere, as is "base case" itself.
        """
        named = self.scenario_for(figure)
        if named:
            return named
        local = clause_at(self.sentence, figure.start, figure.end)
        if re.search(r'\bour value\b|\bthe standard method\b|\bour standard (?:method|value)\b|\bon the standard method\b|'
                     r'\bstandard method\b', local + ' ' + self.sentence, re.I):
            return 'base'
        if self.where == 'Opening (heading)':
            return 'base'
        return None

    def shorthand_case(self, figure):
        """True when the base case is named by a shorthand ("the standard method", "our value") and by no scenario word."""
        return not self.scenario_for(figure) and self.value_case_for(figure) == 'base'

    _UPPER_BOUND = re.compile(r"\b(?:no|none|nothing|never|neither|nor|not|cannot|can't)\b[^.;]{0,90}?\b(?:above|over|beyond|exceed(?:s|ed|ing)?|"
                              r"more\s+than|higher\s+than|greater\s+than|past)\s+(?:about\s+|roughly\s+|nearly\s+)?$", re.I)
    _LOWER_BOUND = re.compile(r"\b(?:no|none|nothing|never|neither|nor|not|cannot|can't)\b[^.;]{0,90}?\b(?:below|under|beneath|less\s+than|lower\s+than|"
                              r"smaller\s+than)\s+(?:about\s+|roughly\s+|nearly\s+)?$", re.I)

    def carried_match(self, tokens, entry=None):
        """``_carried_match`` with the sentences before it in its paragraph; and, for a sentence that names no rates and no return of its own,
        with the case the report's opening states (the headline: "with new capital earning 15% and the low rates of August 2021, the price
        needs 7.0%"), which a later "the 7.0% the price needs" is."""
        if self._carried_match(tokens, entry, self.carried):
            return True
        if self.document and not self.own_rates and not self.own_pcts:
            return self._carried_match(tokens, entry, self.document)
        return False

    def _carried_match(self, tokens, entry, carried):
        """True when the sentence, with the case words carried from the sentences before it in its paragraph and the standard method
        and the valuation date implied, names enough of the case ``tokens`` (the words that set a fact apart) to quote it. The parameter
        the case sets (the return on new capital, the month of the rates) must be the one the sentence names, or, if it names none, the one
        carried; a sentence that names another rate set than the case's, or another return, is a switch and carries nothing."""
        tokens = {t for t in tokens if not t.startswith('#')}
        if not tokens:
            return False
        defaults = getattr(self.pool, 'default_tokens', DEFAULT_TOKENS)
        own_nondefault = {t for t in self.own_rates if t not in defaults}
        rates = {t for t in tokens if _RATE_DATE_TOKEN.match(t) or t == 'median'}
        pcts = {t for t in tokens if t.endswith('%')}
        alt = own_nondefault or ({t for t in carried['rates'] if t not in defaults} if not self.own_rates else set())
        needed = set(tokens)
        if not tokens - defaults:
            # a fact told only by the standard method and its date: it is quoted by naming the method or the date, or by citing its exhibit
            if own_nondefault:
                return False
            if entry is not None and self.frame and from_exhibit(entry, self.frame):
                return True
            if alt:
                return False
            named = {_token_stem(t) for t in self.tokens}
            if re.search(r'\bmethods?\b', self.sentence, re.I):
                named |= {'standard', 'standard method'}
            return any(_token_stem(t) in named for t in tokens)
        if not alt:
            needed -= defaults                      # no other method or rates named: the standard method at the valuation date is implied for
            rates -= defaults                       # a case that is told by something else too
        framed_here = entry is not None and bool(self.frame) and from_exhibit(entry, self.frame)
        if rates:
            if not rates <= (own_nondefault | set(self.own_rates) if self.own_rates else carried['rates']) and not (framed_here and not self.own_rates):
                return False                        # (a path of the exhibit the paragraph is about needs no repeat of the rates it was run at)
        elif own_nondefault:
            return False                            # the sentence names rates the case is not at
        if pcts:
            if not pcts <= (self.own_pcts or carried['pct'] or set()) and not (framed_here and not self.own_pcts):
                return False                        # (a path of the exhibit the paragraph is about needs no repeat of the return it was run at)
        elif self.own_pcts and tokens & {'new capital', 'earns'}:
            return False                            # it names a return the case does not set
        present = {_token_stem(t) for t in self.tokens} | {_token_stem(t) for t in carried['topic']} | \
            ({_token_stem(t) for t in (self.own_pcts or carried['pct'])}) | \
            ({_token_stem(t) for t in (self.own_rates or carried['rates'])})
        hit = {t for t in needed if _token_stem(t) in present}
        # A sentence that cites the exhibit the fact belongs to is read in that exhibit's frame (its path, its rates): one word of the
        # case then suffices, as the parameters it names (the rates, the return) are still the case's own.
        framed = entry is not None and bool(self.exhibits) and from_exhibit(entry, self.exhibits)
        if entry is not None and self.frame and from_exhibit(entry, self.frame) and \
                (is_change(entry) or 'required_margin' in line_kinds(entry.line or '')):
            # a step, a gap or a requirement of the exhibit the paragraph is about: its path is the exhibit's own, and the words that name the
            # step itself ("margins", "revenue and investment") are still the sentence's to say
            step_words = {t for t in needed if not t.endswith('%') and not _RATE_DATE_TOKEN.match(t) and t != 'median' and t not in _SCAFFOLD_TOKENS}
            return all(_token_stem(t) in present for t in step_words)
        return len(hit) >= (1 if framed else min(2, len(needed)))

    _REQUIRES = re.compile(r"\b(?:requir\w*|needs?|needed|must|would\s+need|implies|implied|assum\w*)\b", re.I)

    def _requirement_of_base(self, entry, figure):
        """True for a figure that states what the price requires, quoted against the base case ("the price needs 7.0% on the base case's
        margins raised by an amount ..."): the base case is the path's starting point, and the requirement is a fact of no scenario."""
        return 'required_margin' in line_kinds(entry.line or '') and bool(self._REQUIRES.search(clause_at(self.sentence, figure.start, figure.end)))

    def _own_line_near(self, entry, figure):
        """The words beside the figure name the entry's own per-share line ("the FY2026 average of $95.13": a repurchase price)."""
        # the words of its line, not the words that set one case of the method apart (its tokens, its month, "standard", "rates")
        own = _stems(distinct_words(line_head(entry.line or entry.noun or '')) - content_words(self.company)) - \
            _stems({w for t in entry.tokens for w in re.findall(r'[a-z]{4,}', t)}) - _CASE_LABEL_WORDS
        window = self.sentence[max(0, figure.start - NEAR_CHARS):figure.end + NEAR_CHARS]
        near = _stems(content_words(window))
        if re.search(r'\bper\s+(?:percentage\s+)?points?\b', entry.line or '', re.I) and \
                re.search(r'\b(?:each|per|every|one|a|1)\s+(?:percentage\s+)?points?\b', window, re.I):
            return True                           # "each point of FY2036 margin worth $8.08": the value per point
        return bool(own & near)

    def _bound_extreme(self, entry, figure):
        """True when the figure is the bound of a claim over every version of the method ("no single choice of method moves the value above
        $62") and the entry is the extreme of its own exhibit's values per share: the highest for "no ... above", the lowest for "no ... below".
        The figure then states that extreme, whatever case words the entry carries."""
        if entry.unit != 'usd_ps' or not is_value_per_share(entry) or figure.units[0] not in ('usd_ps', 'usd') or figure.scale != 1.0:
            return False
        before = self.sentence[max(0, figure.start - 140):figure.start]
        upper = bool(self._UPPER_BOUND.search(before))
        if not upper and not self._LOWER_BOUND.search(before):
            return False
        m = re.match(r'(?:fact|cell) ([a-z0-9_]+)', entry.origin)
        if not m:
            return False
        family = [e.value for e in self.pool.entries if e.unit == 'usd_ps' and is_value_per_share(e) and e.scenario == entry.scenario and
                  re.match(r'(?:fact|cell) %s\b' % m.group(1), e.origin) and not e.origin.endswith('(its frame)')]
        extreme = max(family) if upper else min(family)
        return abs(entry.value - extreme) <= 1e-9 * max(1.0, abs(extreme))

    def _names(self, entry):
        """The sentence (or the one before) names the entry's own line in words ("a noise band of 0.5%"): two of its
        distinct words, or its one (one is enough for a fact of the exhibit the paragraph is about)."""
        noun = distinct_words(line_head(entry.line or entry.noun or '')) - content_words(self.company)
        need = 1 if (self.frame and from_exhibit(entry, self.frame)) else 2
        return bool(noun) and len(noun & self.words) >= min(need, len(noun))

    def _kind_problem(self, entry, figure):
        """Why a fact's unit, kind or direction is not the one the figure's words state, or None. A unit (percent, points,
        basis points, dollars by scale) and a kind (a level, a change over a span, a rate a year) are requirements: "fell
        1.8%" is a percent change and never a 1.8-point change; a change matches only a change fact, and "rose" never
        matches a fall."""
        printed = figure.printed
        ek = entry.kind
        fk = self.figure_kind(figure)
        if fk in ('change', 'rate') and entry.sign is not None and printed in ('pct', 'pts', 'bp', None):
            said = self.direction(figure)
            if said is not None and said != entry.sign:
                return 'moved the other way (' + ('down' if entry.sign < 0 else 'up') + '), where the sentence says ' + ('up' if said > 0 else 'down')
        if fk in ('change', 'rate') and len(entry.years) == 1 and printed in ('pct', 'pts', 'bp'):
            if len({y for y, _ in self._years_of_figure(figure)}) >= 2:
                return 'is one year\'s figure, where the sentence states a change over several years'
        if printed in ('pts', 'bp'):
            if entry.unit in ('pts', 'bp') or ek in ('pts', 'effect'):
                return None
            return 'is a level, a rate or a relative change in percent, where the sentence states points'
        if printed == 'pct':
            if entry.unit == 'pts' and ek != 'effect':
                return 'is a change in points, where the sentence states a percentage'
        elif not (figure.units and figure.units[0] == 'usd' and ek in CHANGE_KINDS + ('level',)):
            return None
        if fk == 'either':
            return None
        if fk == 'rate' and printed != 'pct':
            fk = 'level'                # "$20B a year" is a level of an annual amount
        growth_level = ek == 'level' and 'growth' in entry.metrics
        if fk == 'rate':
            if ek in ('rate', 'effect') or (growth_level and len(entry.years) <= 1 and len(self._sy(self.sentence)) <= 1):
                return None
            return 'is a ' + ('change over a span' if ek in CHANGE_KINDS else 'level') + ', where the sentence states a rate a year'
        if fk == 'change':
            if ek in ('relchange', 'effect', 'change_abs') or growth_level:
                return None
            if ek == 'rate':
                return 'is a rate a year, where the sentence states a change over a span'
            return 'is a level, where the sentence states a change'
        if ek in ('relchange', 'pts', 'change_abs'):
            return 'is a change over a span, where the sentence states a level'
        return None

    def figure_negative(self, figure):
        """True when the sentence gives the figure a negative sign: a minus or an accounting parenthesis, or "loss", "deficit",
        "credit balance", "negative" right before it ("a $34.0B credit balance" right after it)."""
        if figure.negative:
            return True
        before = self.sentence[max(0, figure.start - 40):figure.start]
        return bool(_NEG_BEFORE.search(before) or _NEG_AFTER.match(self.sentence[figure.end:figure.end + 30]))

    def qualifier_problem(self, entry, figure):
        """Why the fact lacks a qualifier the figure's clause states (non-GAAP, IFRS, constant currency, same-store, organic,
        online, a named revenue stream, discontinued operations), or None. A qualified figure traces only to a fact that has it."""
        clause = clause_at(self.sentence, figure.start, figure.end)
        head = self.sentence.split(',', 1)[0] if re.match(r'\s*(?:on|under|in|using|measured|excluding|including|for)\b', self.sentence, re.I) else ''
        text = clause + ' ' + head
        have = entry_text(entry) + ' ' + ' '.join(sorted(entry.tokens)) + ' ' + entry.basis
        for name, said, held in QUALIFIERS:
            if said.search(text) and not held.search(have):
                return f'is not a {name} figure, which the sentence states'
        return None

    def _head(self):
        """The introductory phrase of a sentence that opens with a preposition or a participle ("Before dilution," "Using ...,")."""
        if re.match(r'\s*(?:on|under|in|using|measured|excluding|including|for|before|after|with|without|at|given|by|ignoring|counting|net)\b',
                    self.sentence, re.I):
            return self.sentence.split(',', 1)[0]
        return ''

    def reverse_qualifier_problem(self, entry, figure):
        """Why an unqualified sentence may not trace to a fact that exists on a qualified basis (before one-off items, non-GAAP,
        constant currency, organic, discontinued operations), or None. It applies when the run also holds the same line, subject
        and year on the plain basis with another value at the printed precision: the sentence then states one basis and means
        the other."""
        have = _basis_words(entry)
        if not have or figure.units[0] == 'usd_ps':
            return None
        if any(said.search(self.sentence) for name, said, _ in QUALIFIERS if name in BASIS_QUALIFIERS or name == 'non-GAAP'):
            return None                    # the sentence states a basis somewhere: the forward check reads which
        tol = 0.5 * 10 ** -figure.decimals + 1e-9 * max(1.0, abs(figure.number))
        factor = _factor(figure.units[0]) / figure.scale if figure.units[0] != 'bp' else 1.0
        for other in self.pool.plain_counterparts(entry, have):
            if other is entry or other.unit != entry.unit:
                continue
            if abs((other.value - entry.value) * factor) > tol:
                return ('exists only ' + ' and '.join(sorted(have)) + ' for this line, where the run\'s figure on the plain basis is ' +
                        f'{other.describe()}: the sentence names no basis')
        return None

    def role_problem(self, entry, figure):
        """Why an amount of one line of the valuation bridge is not the line the sentence names, or None: the present value of the
        forecast years, the present value after the forecast, enterprise value, the claims and equity value are distinct lines."""
        if entry.unit != 'usd' or figure.units[0] != 'usd' or figure.scale < 1e6:
            return None
        have = set(bridge_roles(entry.line or ''))
        if not have:
            return None
        said = self.figure_role(figure)
        if said in ('terminal', 'pv_terminal') and have & {'terminal', 'pv_terminal'}:
            return None
        if said and said not in have:
            return f'is {" and ".join(_ROLE_NAMES[r] for r in sorted(have))}, where the sentence states {_ROLE_NAMES[said]}'
        return None

    def figure_role(self, figure):
        """The bridge line a figure's own words name: the one right after it ("$47.4B of net debt"), else the nearest before it in
        its clause, else the first after it. An enterprise value said to be the terminal one ("the terminal enterprise value", "the
        enterprise value at the terminal year") is the terminal value."""
        sentence = self.sentence

        def found(a, b):
            out = []
            for role, positions in bridge_roles(sentence[a:b]).items():
                for pos in positions:
                    at = a + pos
                    if role == 'ev' and (re.search(r'\bterminal\s+$|\bfinal[\s-]year\s+$', sentence[max(0, at - 20):at], re.I) or
                                        re.match(r'^\S+(?:\s+\S+){0,2}?\s+(?:at|in|by)\s+(?:the\s+)?(?:end\s+of\s+(?:the\s+)?(?:forecast|model)|terminal\s+'
                                                 r'(?:year|date)|year\s+ten|final\s+year)\b', sentence[at:at + 70], re.I)):
                        role = 'terminal'
                    out.append((at, role))
            return sorted(out)
        after = sentence[figure.end:figure.end + 70]
        m = re.match(r'^\s*(?:of|in|for|as)\s+(?:the\s+|its\s+|our\s+|an?\s+)?(?:(?:base|model|standard)[\s-]*(?:case\s+)?(?:\'s\s+)?)?', after, re.I)
        if m:
            first = [(at, role) for at, role in found(figure.end + m.end(), figure.end + m.end() + 45) if at - (figure.end + m.end()) <= 3]
            if first:
                return first[0][1]
        left, right = clause_bounds(sentence, figure.start, figure.end)
        before = found(left, figure.start)
        if before:
            return before[-1][1]
        later = found(figure.end, right)
        return later[0][1] if later else None

    def denominator_problem(self, entry, figure):
        """Why a share of one line is not the share of another the sentence states ("X took 20.7% of gross profit" against a
        fact that is X over revenue), or None: both the numerator and the denominator the words state must be the fact's."""
        if entry.unit != 'pct' or figure.units[0] not in ('pct', 'pts') or figure.printed not in ('pct', None):
            return None
        s_num, s_den = sentence_ratio(self.sentence, figure, self.local_before(figure))
        if not s_den:
            return None
        e_num, e_den = entry_ratio(entry)
        names = {k: v for k, v in (('cogs', 'cost of revenue'), ('ocf', 'operating cash flow'), ('fcf', 'free cash flow'),
                                   ('gross_profit', 'gross profit'), ('op_profit', 'operating profit'), ('ebitda', 'EBITDA'),
                                   ('net_income', 'net income'), ('opex', 'operating expenses'), ('capex', 'capital expenditure'),
                                   ('dividends', 'dividends'), ('buybacks', 'buybacks'), ('assets', 'total assets'), ('equity', 'equity'),
                                   ('invested_capital', 'invested capital'), ('ev', 'enterprise value'), ('market_cap', 'market capitalization'),
                                   ('revenue', 'revenue'))}
        if e_den and e_den != s_den:
            return f'is a share of {names[e_den]}, where the sentence states a share of {names[s_den]}'
        if e_num and s_num and e_num != s_num:
            return f'is {names[e_num]} as a share of {names.get(e_den, "its base")}, where the sentence states {names[s_num]}'
        return None

    def basis_problem(self, entry, figure):
        """Why a value per share is not on the share basis the sentence states, or None: the model's values per share are the
        equity value over the diluted share count, so basic, issued, undiluted, pre-dilution, pre-award and pre-option are wrong."""
        if not is_value_per_share(entry) or figure.units[0] not in ('usd_ps', 'usd') or figure.scale != 1.0:
            return None
        text = clause_at(self.sentence, figure.start, figure.end) + ' ' + self._head()
        hit = _BASIS_NOT_DILUTED.search(text)
        if hit and not _BASIS_DILUTED.search(text):
            return f'is a value per diluted share, where the sentence states another share basis ("{hit.group(0)}")'
        return None

    def rate_basis_problem(self, entry, figure):
        """Why a rate is not on the tax or inflation basis the sentence states, or None. The model's cost of debt is held pretax and
        after tax, its discount rate is after tax, its cost of equity, Treasury rate, premium and growth rates carry no tax basis,
        and every rate is nominal."""
        if figure.units[0] not in ('pct', 'pts'):
            return None
        label = f'{entry.line or ""} {entry.noun or ""}'
        is_rate = bool(entry.rate) or bool(re.search(r'\bcost\s+of\s+(?:debt|equity|capital)\b|\bdiscount\s+rate\b|\btreasury\s+(?:rate|yield)\b|'
                                                     r'\brisk[\s-]free\b|\bequity\s+risk\s+premium\b', label, re.I))
        if not is_rate:
            return None
        text = clause_at(self.sentence, figure.start, figure.end) + ' ' + self._head()
        pre, post = _TAX_PRE.search(text), _TAX_POST.search(text)
        kind = entry.rate or next((k for k, rx in _RATE_RE if rx.search(label)), None)
        if (pre or post) and kind:
            if kind == 'kd':
                held = 'pre' if _TAX_PRE.search(label) else 'post' if _TAX_POST.search(label) else None
                if held and ((pre and held != 'pre') or (post and held != 'post')):
                    return f'is the {"pretax" if held == "pre" else "after-tax"} cost of debt, where the sentence states the {"pretax" if pre else "after-tax"} one'
            elif kind == 'wacc':
                if pre:
                    return 'is the after-tax discount rate (the cost of capital is built on the after-tax cost of debt), where the sentence states a pretax rate'
            elif kind in ('coe', 'rf', 'erp', 'g', 'rfe'):
                return f'is a {RATE_NAMES.get(kind, "rate")}, which carries no tax basis, where the sentence states a {"pretax" if pre else "after-tax"} one'
        real, nominal = _INFL_REAL.search(text), _INFL_NOMINAL.search(text)
        if real and not _INFL_REAL.search(label):
            return 'is a nominal rate (the model\'s rates are nominal), where the sentence states a real one'
        if nominal and _INFL_REAL.search(label):
            return 'is a real rate, where the sentence states a nominal one'
        return None

    def sensitivity_problem(self, entry, figure):
        """Why a value per share that a sentence says an input raised or lowered moved the other way in the model, or None. The
        value the figure names is compared with the standard value (or the named case's, or the "from" figure's): "lowers value to
        $49.74" is wrong when the model puts that value above it. The case's own label (higher, lower, +2 points) must be the input
        direction the sentence names."""
        if not is_value_per_share(entry) or figure.units[0] not in ('usd_ps', 'usd') or figure.scale != 1.0:
            return None
        local = self.local_before(figure)
        m = _VALUE_MOVE.search(local) or _VALUE_MOVE2.search(local)
        if not m:
            return None
        claim = value_move_sign(m.group('verb'))
        left, _ = clause_bounds(self.sentence, figure.start, figure.end)
        named = [c for c in self.scenarios if c in ('bear', 'bull')]
        ref = self.pool.case_value(named[0] if len(named) == 1 and 'base' not in self.scenarios else 'base')
        if ref is not None:
            tol = 0.5 * 10 ** -figure.decimals + 1e-9
            delta = figure.number - ref
            if abs(delta) > tol and (1 if delta > 0 else -1) != claim:
                return (f'is a value per share of ${figure.number:,.2f}, {"above" if delta > 0 else "below"} the model\'s ${ref:,.2f}, '
                        f'where the sentence says the input {"raises" if claim > 0 else "lowers"} the value')
        said, held = input_sign_of_text(self.sentence[left:figure.start]), input_sign_of_tokens(entry.tokens)
        if said and held and said != held:
            return f'is the case with the input {"lower" if held < 0 else "higher"}, where the sentence names the input {"higher" if said > 0 else "lower"}'
        return None

    def security_problem(self, entry, figure):
        """Why a per-share figure of a class, preferred or depositary share is not a fact the run holds, or None."""
        if figure.units[0] not in ('usd_ps', 'usd') or figure.scale != 1.0:
            return None
        clause = clause_at(self.sentence, figure.start, figure.end)
        hit = SECURITY.search(clause)
        if not hit:
            return None
        have = entry_text(entry) + ' ' + _norm(self.pool.company)
        if SECURITY.search(have):
            return None
        return f'is a per-share figure of the common share, where the sentence names "{hit.group(0)}", a security the run holds no figure for'

    def rounding_problem(self, entry, figure):
        m = _ROUNDS.search(self.sentence[:figure.start])
        if not m or figure.units[0] == 'bp':
            return None
        true = entry.value * _factor(entry.unit) / figure.scale
        tol = 1e-9 * max(1.0, abs(figure.number))
        if m.group(1).lower() == 'up' and not true < figure.number - tol:
            return 'does not round up to the printed figure (the fact\'s own value is ' + f'{true:,.{figure.decimals + 3}f}' + ')'
        if m.group(1).lower() == 'down' and not true > figure.number + tol:
            return 'does not round down to the printed figure (the fact\'s own value is ' + f'{true:,.{figure.decimals + 3}f}' + ')'
        return None

    def for_figure(self, figure):
        clause = clause_at(self.sentence, figure.start, figure.end)
        years = years_of(clause, self.fye)
        subjects = named_subjects(self.pool, clause) if clause.strip() else set()
        metrics = metric_words(clause)
        if figure is not None and re.match(r'\s*(?:of|to)\s+(?:the\s+|its\s+|their\s+|our\s+)?(?:share\s+|market\s+|stock\s+)?price\b', self.sentence[figure.end:figure.end + 40]):
            metrics = metrics | {'value', 'price'}            # "74% of the share price" is the model's value to price
        if figure is not None and _PROFIT_OVER_REVENUE.search(self.sentence):
            # "operating profit as a share of revenue" is the operating margin
            metrics = (metrics - {'revenue', 'share', 'profit'}) | {'margin'}
        introduced = figure is not None and re.search(r'(?<![,;]\s)\b(?:on|at|with|from|against|over|and)\s*$', self.sentence[max(0, figure.start - 12):figure.start])
        if 'revenue' in metrics and figure is not None and not introduced and _OF_REVENUE.match(self.sentence[figure.end:figure.end + 60]):
            # "operating profit of $13.8B was 28.7% of revenue": revenue is the base, the line is the profit line's margin
            rest = metric_words(self.sentence[:figure.start]) & {'profit', 'expense', 'cash', 'capex', 'tax', 'dividend', 'repurchase', 'eps',
                                                                  'advertising'}
            if rest:
                metrics = (metrics - {'revenue', 'share'}) | rest | ({'margin'} if rest & {'profit'} else frozenset())
        return years, subjects, metrics

    def why_not(self, entry, figure=None):
        """None when the entry is consistent with the sentence, else the plain reason."""
        years, subjects, metrics = self.for_figure(figure) if figure is not None else (set(), set(), frozenset())
        clause_text = clause_at(self.sentence, figure.start, figure.end) if figure is not None else ''
        named = {y for y, _ in self.years}
        # "the 15% row": a case named by its parameter (the return on new capital), not by a line
        named_parameter = figure is not None and re.search(r'\bnew capital\b|\breturn on\b|\bearn', entry.line or '', re.I) and \
            re.match(r'\s*(?:row|case|return|version|path|scenario)s?\b', self.sentence[figure.end:figure.end + 20], re.I)
        if named_parameter and entry.unit == 'pct' and f'{entry.value * 100:g}%' in entry.tokens:
            return None                  # "the 15% row" names the case whose own parameter is that value
        sensitive = bool(entry.metrics & {'margin', 'growth', 'roic'}) and entry.unit in ('pct', 'pts', 'bp')
        local = self.local_before(figure) if figure is not None else ''
        price_figure = False
        if figure is not None and figure.units[0] in ('usd_ps', 'usd'):
            prices = [m.start() for m in _PRICE_CLAUSE.finditer(local)]
            values = [m.start() for m in _VALUE_WORDS.finditer(local)]
            price_figure = bool(prices) and (not values or max(prices) > max(values))      # the price is the nearest thing named
            price_figure = price_figure or self.price_figure_of(figure)
        if price_figure and is_value_per_share(entry):
            return 'is a value per share, where the clause names the share price'
        kind_problem = self._kind_problem(entry, figure) if figure is not None else None
        if kind_problem:
            return kind_problem
        if figure is not None:
            if self.figure_negative(figure) and not (entry.neg and not entry.origin.startswith('cell')) and not _NEG_LINE.search(entry_text(entry)):
                return 'is positive in the model, where the sentence gives the figure a negative sign (a minus, parentheses, a loss, a deficit or a credit balance)'
            for check in (self.qualifier_problem, self.reverse_qualifier_problem, self.security_problem, self.rounding_problem,
                          self.role_problem, self.denominator_problem, self.basis_problem, self.rate_basis_problem,
                          self.sensitivity_problem):
                why = check(entry, figure)
                if why:
                    return why
            why = formula_problem(entry, self.sentence, figure)
            if why:
                return why
        if figure is not None and figure.kind == 'counted':
            stem = (figure.noun or '')[:5]
            if stem not in _norm(f'{entry.noun or ""} {entry.line or ""}'):
                return 'is a count of something else than the ' + (figure.noun or 'things') + ' the sentence counts'
        if figure is not None and figure.kind == 'multiple':
            if not (entry.kind == 'relchange' and entry.unit == 'x'):
                return 'is not a multiple of one year\'s figure over another, which "' + figure.display + '" states'
            if entry.sign is not None and entry.sign != (-1 if figure.number < 1 else 1):
                return 'moved the other way'
        if entry.years:
            def hits(pool_years):
                return any((kind == 'fy' and year in entry.years) or (kind == 'cal' and (year in entry.years or year + 1 in entry.years))
                           for year, kind in pool_years)
            if years:
                if not hits(years):
                    return 'for another year'
            elif self.years and not hits(self.years) and not (self.pool.base_fy in entry.years and self.pool.base_fy not in named) and \
                    not (figure is not None and entry.scenario and self.scenario_for(figure) == entry.scenario and min(entry.years) > (self.pool.base_fy or 0) and
                         all(y <= (self.pool.base_fy or 0) for y, _ in self.years)):
                return 'for another year'                    # ("2.6% from FY2024 to FY2026 against 84.7% in the base case": a forecast set against the record)
        elif entry.unit in _YEARED_UNITS and not entry.rate and not is_value_per_share(entry) and \
                self._sy(clause_text):
            return 'has no year, so it cannot be the fact for the year the sentence names'
        if figure is not None and entry.window:
            said = {int(m.group('n')) if m.group('n').isdigit() else _WINDOW_WORDS[m.group('n').lower()]
                    for m in _WINDOW_TO.finditer(clause_text or self.sentence)}
            if said and entry.window not in said:
                return f'is a figure over {entry.window} fiscal years, where the sentence states ' + ' and '.join(str(n) for n in sorted(said))
        said_sub = sub_periods(clause_text) if figure is not None else frozenset()
        if said_sub and not (said_sub & entry.sub):
            return ('is a figure of a ' + ('year' if not entry.sub else '/'.join(sorted(entry.sub))) + ', where the sentence names the ' +
                    ' and '.join(sorted(said_sub)))
        if figure is not None and entry.sub and not said_sub and not sub_periods(self.sentence):
            return 'is a figure of a ' + '/'.join(sorted(entry.sub)) + ', where the sentence names no period shorter than a year'
        named_all = subjects
        subjects = subjects - {'S&P 500', 'peer median'} if subjects - {'S&P 500', 'peer median'} else subjects
        if not subjects and figure is not None and _PRONOUN.search(clause_at(self.sentence, figure.start, figure.end)):
            subjects = self.previous_subjects or {self.company}      # "Its margin was 4.2%, against 11.2% at Bolt"
        if figure is not None and subjects:
            left, _ = clause_bounds(self.sentence, figure.start, figure.end)
            head = self.sentence[:left]
            names = name_mentions(self.pool, head)
            leftover = head
            for a, b, _n, _c in sorted(names, reverse=True):
                leftover = leftover[:a] + leftover[b:]
            if names and not re.sub(r'(?i)\b(?:and|or|both|of)\b|[\s,;]', '', leftover):
                # "Target, BJ's Wholesale Club and Dollar General trade near 20x to 22x": a list of names, then the clause with the figures
                subjects = subjects | {c for _a, _b, _n, c in names if c}
        if not subjects and figure is not None and self.sentence_named:
            subjects = self.sentence_named
        elif not subjects and figure is not None and not self.sentence_named:
            subjects = {self.company}                  # no name anywhere and no pronoun in this clause: "it" in another clause names nobody here
        subjects = subjects or self.subjects
        others = {s for s in subjects if s not in (self.company, 'S&P 500', 'peer median')}
        if entry.unit == 'usd_ps':
            # A per-share value or step is the valued company's: a segment named in its case ("with the Walmart U.S. gross margin held
            # flat, the value is $34.48") names the input that changes, not whose value it is. A peer named still makes it another's.
            others &= self.pool.peer_names
        group = self.group_subject(figure) if figure is not None else None
        if group is not None:
            # A sentence about the peer median, the index, the industry or a company the run holds nothing on never
            # traces to the company's own figures: only to a fact with that subject.
            if entry.subject != group:
                who = {'peer median': 'the peer median', 'S&P 500': 'the index'}.get(group, 'a group or a company the run holds no figures for')
                return f'for {entry.subject or "no named subject"}, where the sentence is about {who}'
        elif entry.subject is not None:
            if entry.subject == self.company:
                if others and self.company not in subjects:
                    return 'for another company or segment than the one the sentence names'
            elif entry.subject not in subjects and not (entry.subject in ('peer median', 'S&P 500') and entry.subject in named_all) and \
                    not (entry.subject.startswith(UNRESOLVED) and len(entry.subject) > 6 and entry.subject[len(UNRESOLVED):] in _norm(self.sentence)):
                return f'for {entry.subject}, which the sentence does not name'       # a component the sentence names ("membership and other income") is no stranger
        if figure is not None and not price_figure:
            case = self.value_case_for(figure)
            kind_said = self.figure_kind(figure) if figure.units[0] == 'usd_ps' else None
            states_change = kind_said == 'change'                                  # "adds $15.02": a step, not a value
            states_step_or_level = kind_said in ('change', 'either')
            figure_states_value = figure.units[0] == 'usd_ps' and (case is not None or
                                  re.search(r'\bvalue\b|\bworth\b', clause_at(self.sentence, figure.start, figure.end), re.I)) and \
                not re.search(r'\b(?:gap|difference|spread|apart|distance|short(?:fall)?|margin\s+between)\b', clause_at(self.sentence, figure.start, figure.end), re.I) and \
                not states_step_or_level
            if figure_states_value and not is_value_per_share(entry) and not self._own_line_near(entry, figure):
                return 'is another per-share line, not the value per share the sentence states'
            if states_change and is_value_per_share(entry) and not is_change(entry) and not self._bound_extreme(entry, figure):
                return 'is a value per share, where the sentence states a change in it'
        if figure is not None and is_value_per_share(entry) and not self._bound_extreme(entry, figure):
            case = self.value_case_for(figure)
            if case is not None:
                # "The standard method" is the shorthand for the base case, and a case of that method the sentence names in its own
                # words (a margin held at 4.2%, rates a point higher) is still that case: its words override the shorthand.
                specific = entry.tokens - {'standard', 'standard method', 'nov 2026', 'november', 'base'}
                override = bool(entry.tokens) and self.shorthand_case(figure) and bool(specific & self.tokens) and \
                    len(entry.tokens & self.tokens) >= min(2, len(entry.tokens))
                if (entry.scenario != case or entry.tokens) and not override and not (entry.scenario == case and self.carried_match(entry.tokens, entry)):
                    return 'for another case than the one the sentence names'
            elif entry.tokens:
                if not case_token_match(entry.tokens, self.tokens) and not self.carried_match(entry.tokens, entry):
                    return 'for a case the sentence does not name (' + ', '.join(sorted(entry.tokens))[:80] + ')'
            elif entry.scenario not in (None, 'base'):
                return 'the sentence names no case for this value per share, and the base case is not this one'
        scenario = self.scenario_for(figure) if figure is not None else None
        history = bool(entry.years) and entry.scenario is None and self.pool.base_fy is not None and \
            (max(entry.years) <= self.pool.base_fy or bool(entry.sub))       # a reported half or nine months is an actual, not a forecast
        if entry.scenario == 'alt':
            if scenario in ('bear', 'bull') or (scenario == 'base' and 'base' in self.scenarios):
                return 'is a figure of an alternative case, where the sentence names the ' + {'bear': 'pessimistic', 'bull': 'optimistic', 'base': 'base'}[scenario] + ' case'
        elif (sensitive or entry.unit in _YEARED_UNITS) and entry.scenario and not (entry.scenario == 'base' and scenario is None):
            if scenario is None and not self.group:
                if sensitive:
                    return 'the sentence names no scenario for this forecast figure'
            elif scenario is not None and entry.scenario != scenario:
                return 'for another scenario than the one the sentence names'
        elif sensitive and scenario is not None and entry.scenario is None and not history and \
                not (figure is not None and self._requirement_of_base(entry, figure)):
            return 'is not a fact of the scenario the sentence names'
        elif entry.scenario in ('bear', 'bull') and entry.scenario not in self.scenarios and not self.group and \
                not (is_change(entry) and not self.scenarios and self.frame and from_exhibit(entry, self.frame)):
            return 'for the ' + {'bear': 'pessimistic', 'bull': 'optimistic'}[entry.scenario] + ' case, which the sentence does not name'
        said_before = self.previous_text if re.search(r'\b(?:the|that|this)\s+(?:sum|total|rate|yield|figure|reading)\b', self.sentence, re.I) else ''
        if figure is not None and entry.rate and not any(pattern.search(clause_text) or pattern.search(self.sentence) or pattern.search(said_before)
                                                          for kind_, pattern in _RATE_RE if kind_ == entry.rate):
            return 'is the model\'s ' + RATE_NAMES.get(entry.rate, 'rate') + ', which the sentence does not name'
        if figure is not None and entry.unit in ('pct', 'pts', 'bp') and len(entry.years) < 2:
            tail = self.sentence[figure.end:figure.end + 40]
            if re.match(r'\s*(?:a|per|each|every)\s+year\b|\s*annual(?:ly)?\b', tail, re.I) and len({y for y, _ in self._sy(clause_text) or self._sy(self.sentence)}) >= 2:
                return 'is one year\'s figure, where the sentence states a rate a year over several'
        if (entry.span or entry.kind in CHANGE_KINDS + ('rate',)) and len(entry.years) >= 2 and figure is not None:
            stated = self._sy(clause_text) or self._sy(self.sentence)
            ended, said_window = window_of(clause_text or self.sentence, self.pool.base_fy, self.fye)
            if entry.window and said_window == entry.window and ended and ended <= {y for y, _ in stated} and max(entry.years) in ended:
                stated = {(y, k) for y, k in stated} | {(y, 'fy') for y in entry.years}        # "over the ten fiscal years to FY2026": both ends
            if (stated and not _span_matches(entry.years, stated, self.pool.base_fy, entry.kind)) or \
                    (not stated and not _OVER_YEARS.search(self.sentence)):
                return 'is a figure over ' + '/'.join(f'FY{y}' for y in sorted(entry.years)) + ', and the sentence does not name those years (both ends)'
        if figure is not None and entry.unit in ('pct', 'pts', 'bp', 'x') and entry.years and not named and not self.years and \
                self.pool.base_fy is not None and min(entry.years) > self.pool.base_fy and not _FORECAST_WORDS.search(self.sentence + ' ' + self.where):
            return 'is a forecast year, and the sentence names no year or forecast'
        own = f'{entry.value * 100:g}%' if entry.unit == 'pct' else None
        numbers_missing = {t for t in entry.tokens if _numeric_token(t)} - self.tokens        # a parameter of the case (15%, +1.69 points, 20 years) is named
        if entry.tokens and not (named_parameter and own in entry.tokens) and \
                (len(entry.tokens & self.tokens) < min(2, len(entry.tokens)) or (numbers_missing and not figure_names_own_parameter(figure, numbers_missing))) and \
                not (figure is not None and self._bound_extreme(entry, figure)) and not self.carried_match(entry.tokens, entry):
            return 'for a case the sentence does not name (' + ', '.join(sorted(entry.tokens))[:80] + ')'
        # The line the figure's own clause names, read with the rest of the sentence ("to 25.9% before corporate costs"
        # is still the operating margin the sentence is about); a clause that names no line takes the sentence's.
        lines = metrics if metrics else self.metrics
        if lines and lines <= {'growth', 'price'} and (self.previous_metrics or self.earlier_metrics):
            lines = lines | self.previous_metrics | self.earlier_metrics       # "the largest rise was BJ's at 2.1 points": the line is the one before
        elif lines and self.frame and from_exhibit(entry, self.frame) and entry.metrics and not (entry.metrics & lines) and \
                (is_change(entry) or (figure is not None and re.search(r'\bof\s+(?:US)?\$?\s*$', self.sentence[max(0, figure.start - 8):figure.start]))):
            # a step of the exhibit the paragraph is about, or the whole it splits ("reinvests $16.4B of $25.3B"): read in the lines of the paragraph
            lines = lines | self.earlier_metrics | self.previous_metrics
        if not lines and figure is not None and entry.unit in ('pct', 'pts', 'bp', 'x'):
            # A rate, ratio or change names its line in its sentence, or in the one before ("It was 4.2%" after a
            # sentence on the operating margin); a figure of no line cannot be told from the run's many such figures.
            lines = self.previous_metrics | (self.earlier_metrics if not self.previous_metrics or not (self.previous_metrics & entry.metrics) else frozenset())
            if not lines and not self._names(entry) and not named_parameter:
                return 'the sentence names no line, nor does the one before it'
        # a requirement ("the paths the price requires end at 7.0%") is a line of its own, named by its words rather than by a metric word
        requirement_said = 'required_margin' in line_kinds(entry.line or '') and \
            'required_margin' in (line_kinds(clause_text) or line_kinds(self.sentence))
        if entry.metrics and lines and not (entry.metrics & lines) and not requirement_said:
            return 'for another line (' + str(entry.noun)[:60] + ')'
        if entry.metrics and lines and entry.unit in ('pct', 'pts', 'bp') and not entry.metrics <= lines and not self._names(entry) and \
                not requirement_said:
            return 'for another line (' + str(entry.noun)[:60] + '), of which the sentence names only part'
        if figure is None:
            return None
        clause = clause_at(self.sentence, figure.start, figure.end)
        # A rate, ratio or multiple of no named line (a noise band, a tolerance, a cost of capital) is not the figure of a
        # clause that names its line ("Walmart's operating margin was 0.5%").
        if (entry.unit in ('pct', 'pts', 'bp', 'x') or (entry.unit == 'usd' and not is_change(entry))) and not entry.metrics and metrics \
                and not self._names(entry):
            return 'for a figure of no line (' + str(entry.noun)[:60] + '), where the clause names one'
        kinds = margin_kinds(clause) or margin_kinds(self.sentence)
        theirs = margin_kinds(entry.line)
        if kinds and theirs and not (kinds & theirs):
            return 'for another margin (' + str(entry.noun)[:60] + ')'
        lines_named = line_kinds(clause)
        if 'required_margin' in lines_named:
            # "A rise from 4.2% to the 7.0% the price needs": what the price needs belongs to the 7.0%, the figure beside the words, not to the 4.2%
            left, _ = clause_bounds(self.sentence, figure.start, figure.end)
            required = next((m for name, rx in _LINE_KINDS if name == 'required_margin' for m in rx.finditer(clause)), None)
            if required is not None:
                at = left + required.start()
                if any(f is not figure and f.start >= figure.end and f.end <= at for f in self.figures):
                    lines_named = lines_named - {'required_margin'}
        if not lines_named:
            # The sentence's other lines count only when they are the kind of line this clause names ("margin" of a clause
            # that says "revenue grows" is not the operating margin of the sentence's other clause).
            lines_named = {k for k in line_kinds(self.sentence) - {'required_margin'}
                           if not metrics or _KIND_METRIC.get(k) in metrics}
        entry_lines = line_kinds(entry.line)
        if requirement_said:
            lines_named = lines_named | {'required_margin'}        # "end at 7.0% and 9.5%": the requirement the sentence's first words name
        if 'required_margin' in lines_named and entry.unit in ('pct', 'pts', 'bp') and 'required_margin' not in entry_lines and entry.metrics:
            return 'for another line (' + str(entry.noun)[:60] + '), where the sentence states what the price requires'
        if sensitive and lines_named and entry_lines and not (lines_named & entry_lines):
            return 'for another line (' + str(entry.noun)[:60] + ')'
        special = entry_lines & {'required_margin', 'after_tax_margin', 'margin_added'}
        if sensitive and special and not special <= lines_named:
            return 'for another line (' + str(entry.noun)[:60] + ')'
        qualifiers = line_qualifiers(entry.line)
        if sensitive and qualifiers and not qualifiers <= line_qualifiers(clause + ' ' + self.sentence):
            return 'for another form of the line (' + str(entry.noun)[:60] + ')'
        if is_change(entry) and figure.units[0] not in ('bp', 'pts') and \
                not (_CHANGE_WORDS.search(clause) or _CHANGE_WORDS.search(self.sentence)):
            return 'a change or a difference (' + str(entry.noun)[:60] + '), where the sentence states a level'
        return None


# A figure that is a change or a difference (a fact in points, a change, an effect) prints only where the words say so.
_CHANGE_WORDS = re.compile(
    r'\b(?:rose|rises?|risen|rising|fell|falls?|fallen|falling|up|down|by|gain(?:ed|s)?|lost|los(?:e|es|ing)|add(?:ed|s|ing)?|'
    r'lift(?:ed|s|ing)?|cut|widen(?:ed|s|ing)?|narrow(?:ed|s|ing)?|increas(?:e|ed|es|ing)|decreas(?:e|ed|es|ing)|'
    r'declin(?:e|ed|es|ing)|chang(?:e|ed|es|ing)|improv(?:e|ed|es|ing)|expand(?:ed|s|ing)?|shr[aiu]nk|shrinks?|higher|lower|'
    r'points?|swing|swung|moved?|moves|took|gave|drop(?:ped|s)?|climb(?:ed|s)?|slipped|grew|gap|apart|difference|spread|'
    r'above|below|ahead|behind|than|effect|contribut(?:ed|es|ion)|bridge|step|doubl(?:ed|es|ing)|tripl(?:ed|es|ing)|'
    r'quadrupl(?:ed|es|ing)|halv(?:ed|es|ing)|twice|fold|less|more|distance|short(?:fall)?|suppl(?:y|ies|ied|ying)|clos(?:e|es|ed|ing)|'
    r'takes?|back)\b', re.I)
_MARGIN_KIND = re.compile(r'\b(gross|operating|net|after-tax|after tax|ebitda|ebit|pretax|pre-tax|segment)\s+'
                          r'(?:operating\s+|profit\s+)?margins?\b',
                          re.I)

_LINE_KINDS = (
    ('required_margin', re.compile(r'\b(?:(?:market|share)\s+)?price\s+(?:requires|needs|assumes)\b|'
                                   r'\bmargin\s+(?:the\s+)?(?:(?:market|share)\s+)?price\s+requires\b|'
                                   r'\bmargin\s+(?:must|needs?\s+to|has\s+to|would\s+have\s+to)\s+(?:reach|average|rise|be|grow)\b|'
                                   r'\b(?:the\s+)?requirements?\s+(?:is|are|reaches|reach|ends?)\b|\b(?:would|will)\s+need\s+\d|\bprice\s+requiring\b|'
                                   r'\bmust\s+(?:reach|average)\b|\bprice[\'\u2019]s\s+paths?\b', re.I)),
    ('operating_margin', re.compile(r'\b(?:operating|ebit)\s+(?:profit\s+)?margins?\b', re.I)),
    ('gross_margin', re.compile(r'\bgross\s+(?:profit\s+)?margins?\b', re.I)),
    ('net_margin', re.compile(r'\bnet\s+(?:profit\s+)?margins?\b', re.I)),
    ('after_tax_margin', re.compile(r'\bafter[- ]tax\s+(?:operating\s+|profit\s+)?margins?\b', re.I)),
    ('revenue_growth', re.compile(r'\b(?:revenue|sales|turnover)\s+growth\b', re.I)),
    ('profit_growth', re.compile(r'\b(?:profit|income|earnings|ebit|ebitda)\s+growth\b', re.I)),
    ('roic', re.compile(r'\bROIC\b|\breturn on invested capital\b', re.I)),
    ('roe', re.compile(r'\bROE\b|\breturn on equity\b', re.I)),
    ('new_capital_return', re.compile(r'\breturn on new capital\b|\bnew capital earns?\b', re.I)),
    ('margin_added', re.compile(r'\bmargin\s+to\s+add\b|\badd(?:s|ed)?\s+(?:to\s+)?(?:the\s+|every\s+|each\s+)?(?:forecast\s+)?margin\b|\bpoints?\s+added\b', re.I)),
)


_KIND_METRIC = {'operating_margin': 'margin', 'gross_margin': 'margin', 'net_margin': 'margin', 'after_tax_margin': 'margin',
                'margin_added': 'margin', 'revenue_growth': 'growth', 'profit_growth': 'growth', 'roic': 'roic', 'roe': 'roic',
                'new_capital_return': 'roic'}


def margin_kinds(text):
    """Which margins a text names: gross, operating, net, after-tax, EBITDA ("operating margin" is not "gross margin")."""
    kinds = {re.sub(r'[\s-]', '', m.group(1).lower()) for m in _MARGIN_KIND.finditer(text or '')}
    return {'operating' if k == 'ebit' else k for k in kinds}        # an EBIT margin is the operating margin (rule 10: one name)


def line_kinds(text):
    """Specific rate lines named by text; broad words such as "margin" never merge them."""
    return {name for name, pattern in _LINE_KINDS if pattern.search(text or '')}


def line_qualifiers(text):
    """Qualifiers that change a line's identity rather than merely describing it."""
    out = set()
    low = str(text or '').lower()
    if re.search(r'\bhighest\b|\bmaximum\b|\bpeak\b', low):
        out.add('highest')
    if re.search(r'\blowest\b|\bminimum\b|\bfloor\b', low):
        out.add('lowest')
    if re.search(r'\baverag(?:e|es|ed|ing)\b|\bmean\b', low):
        out.add('average')
    return out


def is_value_per_share(entry):
    """A per-share valuation result, as distinct from the observed share price."""
    noun = str(entry.line or entry.noun or '')
    return entry.unit == 'usd_ps' and bool(re.search(r'\bvalue\b|\bworth\b', noun, re.I)) and \
        not re.search(r'\bshare price\b', noun, re.I) and not is_change(entry)


def case_token_match(required, present):
    """Whether a sentence names an alternative case rather than sharing one stray word."""
    required, present = set(required), set(present)
    labels = [token[1:] for token in required if token.startswith('#')]
    ordinary = {token for token in required if not token.startswith('#')}
    if ordinary and ordinary <= present:
        return True
    return any((words := distinct_words(label)) and len(words & present) >= min(2, len(words)) for label in labels)


def is_change(entry):
    """An entry that is a change or a difference of a line, not its level (by the fact's kind, not a word of its label)."""
    return entry.kind in CHANGE_KINDS


# "the median rates of the last ten years", "a ten-year median": a median over time or of rates, not the peers' median.
_TIME_MEDIAN = re.compile(r"\bmedian\b(?=\s+(?:rates?|yields?|readings?|years?|months?|multiples?\s+(?:of|over)|of\s+(?:the\s+)?(?:last|past|previous|prior)\b|"
                          r"of\s+(?:its|the)\s+(?:ten|10|five|5|three|3|\d+)\b|over\b|since\b))|"
                          r"\b(?:(?:ten|10|five|5|three|3|seven|\d+)[\s-]years?|decade|monthly|annual|historical|historic|long-run)\s+median\b", re.I)


def time_median_masked(text):
    """The text with a median of rates or over time ("median rates", "a ten-year median") blanked, so that it names no peer median."""
    return _TIME_MEDIAN.sub(lambda m: ' ' * len(m.group(0)), text or '')


def named_subjects(pool, sentence):
    """Canonical subjects named in the text, longest names first (Walmart U.S. before Walmart)."""
    low = ' ' + _norm(time_median_masked(sentence)) + ' '
    found = set()
    for alias in sorted(pool.subjects, key=len, reverse=True):
        pattern = r'(?<![a-z0-9])%s(?![a-z0-9])' % re.escape(alias)
        if re.search(pattern, low):
            found.add(pool.subjects[alias])
            low = re.sub(pattern, ' # ', low)
    if re.search(r'\b(?:we|our)\b', sentence, re.I) and not found:
        found.add(pool.company)
    return found


def resolve(pool, figure, context):
    """(entry or None, reason): the fact the figure prints, consistent with the sentence."""
    found = candidates(pool, figure)
    if not found:
        return None, 'no fact of the run has this value at this precision in this unit'
    reasons = []
    best = None
    for entry in found:
        why = context.why_not(entry, figure)
        if why is None:
            keys = context.exhibits
            if best is None or (not from_exhibit(entry, keys), _rank(entry)) < (not from_exhibit(best, keys), _rank(best)):
                best = entry
        else:
            reasons.append(f'{entry.describe()} ({why})')
    if best is not None:
        return best, None
    return None, 'the same value is only ' + '; '.join(dict.fromkeys(reasons[:3]))


def _rank(entry):
    order = ('fact', 'cell', 'workbook', 'valuation', 'case')
    head = entry.origin.split(' ', 1)[0]
    return order.index(head) if head in order else len(order)


_EXHIBIT_REF = re.compile(r'Exhibits?\s+\{([a-z0-9_]+)\}(?:\s*(?:,|and|or)\s*\{([a-z0-9_]+)\})*')
_EXHIBIT_KEY = re.compile(r'\{([a-z0-9_]+)\}')


def exhibit_keys(sentence):
    """The exhibit keys a sentence cites ("Exhibit {segment_shares}")."""
    keys = []
    for m in re.finditer(r'Exhibits?\s+((?:\{[a-z0-9_]+\}(?:\s*(?:,|and|or|&)\s*)?)+)', sentence or ''):
        keys += _EXHIBIT_KEY.findall(m.group(1))
    return list(dict.fromkeys(keys))


def from_exhibit(entry, keys):
    """True when the entry is a fact or a cell of one of the exhibits ``keys``."""
    return any(entry.origin.startswith(f'fact {k}.') or entry.origin == f'cell {k}' or entry.origin.startswith(f'cell {k} ') for k in keys)


def cited_figure(pool, figure, context, refs):
    """The cited document that holds the figure in its own unit, in a sentence that names the same line; or None."""
    tol = 0.5 * 10 ** -figure.decimals + 1e-9 * max(1.0, abs(figure.number))
    for ref in refs:
        doc_subject = pool.doc_subjects.get(ref)
        if doc_subject and doc_subject != pool.company and context.subjects and doc_subject not in context.subjects:
            continue
        clause_metrics = metric_words(clause_at(context.sentence, figure.start, figure.end)) - {'growth'}       # the line of the figure's own clause
        near_words = _stems(content_words(context.sentence[max(0, figure.start - NEAR_CHARS):figure.end + NEAR_CHARS]) - content_words(pool.company))
        said = _stems(context.content)
        for other, words, yrs, content, near, _row in pool.doc_figures(ref):
            content, near = _stems(content), _stems(near)
            if other.units == ('count', 'usd') and other.scale in (1e3, 1e6, 1e9) and not (near_words & near):
                continue                                  # a cell of a table in millions is the figure only beside its own row's words
            if len(said & content) < 2 and not (said & content and near_words & near):
                continue                                  # the document's sentence must be about what the prose says: two words of it, or the one
                                                          # word that sits beside the figure in both ("4,611 stores")
            if not _same_kind(figure, other):
                continue
            a = figure.number * figure.scale
            b = other.number * other.scale
            if not (abs(a - b) <= tol * figure.scale or abs(a - b) <= 0.5 * 10 ** -other.decimals * other.scale + 1e-9 * abs(b)):
                continue
            if clause_metrics and words and not (clause_metrics & words):
                continue                                  # "growth" is read off verbs (rose, grew): it names no line the document must hold
            if context.years and yrs and not _years_meet(context.years, yrs):
                continue
            return ref
    return None


def _stems(words):
    """Content words with a plural or a third-person s dropped, so "projects" is "project" and "expenditures" is "expenditure"."""
    return frozenset(w[:-3] + 'y' if w.endswith('ies') and len(w) > 5 else w[:-1] if w.endswith('s') and not w.endswith('ss') and len(w) > 4 else w
                     for w in words)


def ranked_in_document(pool, refs, figs, descending=True):
    """True when a cited document prints every figure of ``figs`` (Figure objects), in its unit and at the printed rounding, in one table
    or sentence, in the order of their size ("largest markets ... at $52.5B, China at $24.6B and Canada at $23.7B"): the document lists them
    that way. Two figures at least; each figure is the first of its value the document sentence prints."""
    if len(figs) < 2:
        return False
    for ref in refs:
        by_row = {}
        for other, _w, _y, _c, _n, row in pool.doc_figures(ref):
            by_row.setdefault(row, []).append(other)
        for cells in by_row.values():
            positions = []
            for fig in figs:
                tol = 0.5 * 10 ** -fig.decimals + 1e-9 * max(1.0, abs(fig.number))
                hit = next((i for i, other in enumerate(cells) if _same_kind(fig, other) and
                            (abs(fig.number * fig.scale - other.number * other.scale) <= tol * fig.scale or
                             abs(fig.number * fig.scale - other.number * other.scale) <= 0.5 * 10 ** -other.decimals * other.scale)), None)
                if hit is None:
                    break
                positions.append(hit)
            else:
                values = [f.number * f.scale for f in figs]
                ordered = all((a >= b if descending else a <= b) for a, b in zip(values, values[1:]))
                if ordered and positions == sorted(positions) and len(set(positions)) == len(positions):
                    return True
    return False


def _years_meet(stated, printed):
    """True when a sentence's periods and a document sentence's periods share a fiscal year. Both sides read a month and year with the
    filer's year end, so "February 2026" is FY2027 on both; a calendar year (2025) is the fiscal year that ends in it or the next one."""
    for y, k in stated:
        for z, kz in printed:
            if y == z or (k == 'cal' and kz == 'fy' and z in (y, y + 1)) or (kz == 'cal' and k == 'fy' and y in (z, z + 1)):
                return True
    return False


def _same_kind(a, b):
    def kind(f):
        if f.units[0] in ('pct', 'pts'):
            return 'pct'
        if f.units[0] == 'bp':
            return 'bp'
        if f.units[0] in ('usd', 'usd_ps'):
            return 'usd'
        if f.units[0] == 'x':
            return 'x'
        return 'number'
    ka, kb = kind(a), kind(b)
    if ka == kb:
        return True
    # A table in the filing prints amounts without a $ ("713,163" in millions): an amount matches a bare number.
    return ka == 'usd' and kb == 'number' and a.scale >= 1e6


# ---------------------------------------------------------------- quoted rates
RATE_TERMS = (
    ('rfe', r'\bTreasury rate plus (?:the )?(?:equity risk )?premium\b|\bTreasury rate and (?:the )?(?:equity risk )?premium,? '
            r'(?:summed|together|combined)\b'),
    ('wacc', r'\b(?:WACC|weighted average cost of capital|cost of capital|discount(?:ed)?\s+(?:rate\s+)?(?:at|of)|discount rate|'
             r'discount(?:s|ed|ing)\s+(?:[\w$-]+\s+){0,6}?(?:at|using)|'
             r'terminal (?:discount )?rate|initial (?:discount )?rate)\b'),
    ('coe', r'\bcost of equity\b'),
    ('rf', r'\b(?:Treasury(?:\s+(?:rate|yield))?|risk[- ]free rate|ten-year Treasury|10-year Treasury)\b'),
    ('erp', r'\b(?:equity risk premium|risk premium|ERP)\b'),
    ('g', r'\b(?:terminal growth|growth after the forecast|perpetual growth|long[- ]run growth|growth in perpetuity)\b'),
    ('kd', r'\b(?:(?:pre-?tax|after-tax)\s+)?cost of debt\b'),
    ('tax', r'\b(?:marginal |effective |cash )?tax rate\b'),
)
_RATE_RE = [(kind, re.compile(pattern, re.I)) for kind, pattern in RATE_TERMS]


def rate_problems(pool, text, around=''):
    """[{'figure', 'rate', 'problem'}] for each rate the text quotes that is no value of that rate in the model."""
    out = []
    for sentence in split_sentences(text):
        figs = [f for f in figures(sentence) if 'pct' in f.units]
        if not figs:
            continue
        context = Context(pool, sentence, around)
        used, spans = set(), []
        for kind, pattern in _RATE_RE:
            allowed = pool.rates.get(kind) or []
            if not allowed:
                continue
            for m in pattern.finditer(sentence):
                if any(a <= m.start() < b for a, b in spans):
                    continue                                          # part of a combined term read already
                spans.append((m.start(), m.end()))
                # the percentage the term governs: the first after it in its clause, else one just before it ("a 4.9%
                # Treasury rate"), with at most two words between
                after = [f for f in figs if m.end() <= f.start <= m.end() + 60 and not re.search(r'[;()]|[.,]\s', sentence[m.end():f.start])]
                before = [f for f in figs if f.end <= m.start() and re.fullmatch(r'\s*(?:[A-Za-z-]+\s+){0,2}', sentence[f.end:m.start()])]
                target = after[0] if after else (before[-1] if before else None)
                if target is None or target.start in used:
                    continue
                if re.search(r'\b(?:minus|less|above|below|over|plus|than|points?)\b', sentence[min(m.end(), target.start):
                                                                                                      max(m.end(), target.start)], re.I):
                    continue                                          # a spread or a comparison, not the rate itself
                used.add(target.start)
                tol = 0.5 * 10 ** -target.decimals + 1e-9
                values = [e for e in allowed if abs(e.value * 100 - target.number) <= tol]
                ok = [e for e in values if not (e.tokens and not (e.tokens & context.tokens))]
                basis = [context.rate_basis_problem(e, target) for e in ok]
                if ok and all(basis):
                    out.append({'figure': target.display, 'rate': kind, 'sentence': sentence[:220],
                                'problem': f'the model\'s {RATE_NAMES[kind]} of {target.display} {basis[0]}'})
                    continue
                if not ok:
                    shown = sorted({round(e.value * 100, 2) for e in allowed if not e.tokens})[:6]
                    out.append({'figure': target.display, 'rate': kind, 'sentence': sentence[:220],
                                'problem': f'the model has no {RATE_NAMES[kind]} of {target.display}' +
                                           (f' (the run uses {", ".join(f"{v:g}%" for v in shown)})' if shown else '')})
    return out


RATE_NAMES = {'rfe': 'Treasury rate plus equity risk premium', 'wacc': 'discount rate', 'coe': 'cost of equity', 'rf': 'Treasury rate', 'erp': 'equity risk premium',
              'g': 'growth after the forecast', 'kd': 'cost of debt', 'tax': 'tax rate'}
RATE_OF_LABEL = (
    ('wacc', r'^(?:initial discount rate|terminal discount rate|terminal rate on the glide|discount rate|weighted average cost of capital)'),
    ('rfe', r'^treasury rate plus (?:the )?(?:equity risk )?premium'),
    ('coe', r'^cost of equity'), ('rf', r'^treasury rate$|^treasury$|^treasury rate we use'), ('erp', r'^equity risk premium|^premium$'),
    ('g', r'^growth after the forecast'), ('kd', r'^(?:pretax|after-tax) cost of debt'),
    ('tax', r'^(?:marginal tax rate|effective tax rate|cash tax rate|tax rate on ebit|tax rate)'),
)


def rate_kind(label):
    low = str(label or '').strip().lower()
    for kind, pattern in RATE_OF_LABEL:
        if re.search(pattern, low):
            return kind
    return None


# ---------------------------------------------------------------- tracing text
_NEGATOR = re.compile(r"\b(?:(?:false|untrue|incorrect|wrong)\s+that|not\s+the\s+case\s+that|not|never|neither|nor|no\s+longer|anything\s+(?:but|other\s+than)|other\s+than|far\s+from|nowhere\s+near|cannot)\b|n['’]t\b", re.I)
_NEG_BREAK = re.compile(r"\b(?:than|above|below|over|under|more|less|exceed\w*|surpass\w*|least|most|higher|lower|greater|fewer|beyond|within|only|"
                        r"just|merely|simply|necessarily|always|even|beat|top|from|to|between|until|before|after)\b", re.I)
# "X, not Y," / "X rather than Y": Y is excluded; it names nothing the sentence affirms, so its words are blanked for the context.
_CONTRAST = re.compile(r"(?:,\s*(?:and\s+not|but\s+not|not)\s+(?!only\b|just\b|merely\b|simply\b)|\s+(?:rather\s+than|instead\s+of|as\s+opposed\s+to)\s+)"
                       r"(?P<x>(?:the\s+|a\s+|an\s+)?[A-Za-z$€£](?:[^,;.]|\.(?=[A-Za-z,])){0,70}?)(?=,|;|\.\s|\.$|$|\s+(?:was|were|had|has|is|are|earned|posted|"
                       r"reported|made|saw|shows?|showed|reached|came|did|do|does)\b)", re.I)


def mask_contrast(sentence):
    """(the sentence with each excluded contrast phrase blanked, [(start, end)] of the phrases)."""
    spans = [(m.start('x'), m.end('x')) for m in _CONTRAST.finditer(sentence)]
    out = sentence
    for a, b in spans:
        out = out[:a] + ' ' * (b - a) + out[b:]
    return out, spans


def negated(sentence, figure):
    """True when the figure's own clause negates it ("was not 4.2%", "anything but $713.2B", "neither ... nor ... had 5.2%")."""
    if re.search(r"\b(?:anything|nothing)\s+(?:but|other\s+than|like)\s+(?:\w+\s+){0,2}$", sentence[:figure.start], re.I):
        return True
    left, _ = clause_bounds(sentence, figure.start, figure.end)
    before = sentence[left:figure.start]
    found = list(_NEGATOR.finditer(before))
    if not found:
        return False
    between = before[found[-1].end():]
    between = re.sub(r"\b(?:come|came|comes|amount|amounted|amounts|add|added|adds|equal|equals|equalled|equaled|sum|summed)(?:\s+up)?\s+to\b", ' ', between)
    if len(between.split()) > 5 or _NEG_BREAK.search(between) or re.search(r"[:\u2014]", between):
        return False
    stop = left + found[-1].end()
    return not any(f.end <= figure.start and f.start >= stop for f in figures(sentence))      # another figure in between takes the negation


_DIR_VERB = re.compile(r"\b(?P<neg>(?:did\s+not|didn['’]t|does\s+not|doesn['’]t|has\s+not|hasn['’]t|have\s+not|haven['’]t|never|"
                       r"failed\s+to|fail\s+to|could\s+not|couldn['’]t|cannot|can['’]t)\s+)?(?P<verb>ris(?:e|es|en|ing)|rose|grow|grows|grew|grown|growing|"
                       r"increas(?:e|es|ed|ing)|expand(?:s|ed|ing)?|climb(?:s|ed|ing)?|improv(?:e|es|ed|ing)|widen(?:s|ed|ing)?|"
                       r"fall|falls|fell|fallen|falling|declin(?:e|es|ed|ing)|drop(?:s|ped|ping)?|decreas(?:e|es|ed|ing)|shr[aiu]nk|shrinks?|"
                       r"shrinking|slip(?:s|ped|ping)?|erod(?:e|es|ed|ing)|narrow(?:s|ed|ing)?|contract(?:s|ed|ing)?|compress(?:es|ed|ing)?|"
                       r"deteriorat(?:e|es|ed|ing))\b", re.I)
_DIR_UP = re.compile(r"^(?:ris|rose|grow|grew|increas|expand|climb|improv|widen)", re.I)
_DIR_SPAN_WORDS = re.compile(r"\b(?:over|across|during|in|through(?:out)?)\s+the\s+(?:past\s+|last\s+)?(?P<decade>decade)\b|"
                             r"\b(?:over|across|during|in)\s+the\s+(?:past|last)\s+(?P<n>\d{1,2}|ten|five|fifteen|twenty)\s+years\b|"
                             r"\bsince\s+(?:FY\s?'?\d{2,4}|(?:19|20)\d\d)\b", re.I)
_DIR_COUNT = {'ten': 10, 'five': 5, 'fifteen': 15, 'twenty': 20}


_DIR_OTHER = re.compile(r"\b(?:before|after|excluding|ex|net\s+of|less|segments?|peers?|median|index|industry|sector|rivals?|per\s+share|"
                       r"per\s+\$\d+|forecast|projected?|required|requires?|scenario|case|cases)\b", re.I)
# For a claim about one named segment or peer the same words rule a sentence out, except the words that name the group it belongs to.
_DIR_OTHER_NAMED = re.compile(r"\b(?:before|after|excluding|ex|net\s+of|less|median|index|industry|sector|rivals?|per\s+share|"
                              r"per\s+\$\d+|forecast|projected?|required|requires?|scenario|case|cases|than|versus|vs|compared|relative|against|"
                              r"faster|slower|more\s+than|less\s+than|both|each|all|every)\b", re.I)


_SERIES_TAIL = re.compile(r'\s+(?:\d+\s+years?\s+earlier|Latest\s+fiscal\s+year)$', re.I)     # the year a peers row names is its place in the series
_DIR_FLAT = re.compile(r"\b(?P<neg>(?:did\s+not|didn['’]t|never)\s+)?(?:(?:was|were|is|are|stayed|stay|remained|remain|held|hold|stood|stand)\s+"
                       r"(?:essentially\s+|broadly\s+|roughly\s+|virtually\s+)?(?P<flat>flat|unchanged|stable|steady|constant)|(?P<chg>chang(?:e|ed)))\b", re.I)
_DIR_CMP = re.compile(r"\b(?:was|were|is|are)\s+(?:\w+\s+){0,2}?(?P<cmp>higher|lower|greater|larger|smaller|bigger|above|below)\b(?P<rest>[^.;]*?\bthan\b[^.;]*)", re.I)
_YEAR_TOKEN = re.compile(r"\bFY\s?'?(\d{4})\b|(?<![\w$.])((?:19|20)\d\d)(?![\w%]|\.\d)")


def direction_problems(pool, sentence, collect=None):
    """[(phrase, why)] for each claim of a direction over a span, with or without a figure ("Revenue did not rise from FY2012 to
    FY2026", "margins fell over the decade", "revenue was lower in FY2026 than in FY2012", "revenue was flat"), whose line the
    run's own series for that span contradicts. A line the run holds no series for is not judged here. With ``collect`` (a list), each
    claim a sentence makes is appended instead, as (subject, line words, (first year, last year), direction, negated), and none is
    judged: the report-wide ledger reads them (``quality._ledger_issues``)."""
    out = []
    fye = getattr(pool, 'fye_month', None)
    claims = []                                  # (phrase, head, rest, claim -1/0/+1, negative, years or None)
    for m in _DIR_VERB.finditer(sentence):
        claims.append((m.group(0), re.split(r"[;,]|\s(?:while|and|but|whereas|as)\s", sentence[:m.start()])[-1], sentence[m.end():],
                       1 if _DIR_UP.match(m.group('verb')) else -1, bool(m.group('neg')), None))
    for m in _DIR_FLAT.finditer(sentence):
        claims.append((m.group(0), re.split(r"[;,]|\s(?:while|and|but|whereas|as)\s", sentence[:m.start()])[-1], sentence[m.end():], 0,
                       bool(m.group('neg')) != bool(m.group('chg')), None))      # "changed" says it did not stay flat
    for m in _DIR_CMP.finditer(sentence):
        found = [int(a or b) for a, b in _YEAR_TOKEN.findall(sentence[m.start():])][:2]
        before = sentence[m.start():m.start('rest')]
        if len(found) == 2 and found[0] != found[1]:
            up = m.group('cmp').lower() in ('higher', 'greater', 'larger', 'bigger', 'above')
            claims.append((m.group(0)[:50], re.split(r"[;,]|\s(?:while|and|but|whereas|as)\s", sentence[:m.start()])[-1], '', 1 if up else -1,
                           False, (found[1], found[0])))        # "higher in FY2026 than in FY2012": from FY2012 up to FY2026
    for phrase, head, rest, claim, negative, explicit in claims:
        lines = metric_words(head)
        if not lines:
            continue
        heads = named_subjects(pool, head)
        group = {'peer median', 'S&P 500'}
        target = pool.company
        if heads - {pool.company}:
            # One uniquely named segment or peer is a series of its own (both ends are checked); a group, several names or a sentence
            # that sets it against another is not judged.
            named = heads - {pool.company} - group
            if heads & group or len(named) != 1 or _DIR_OTHER_NAMED.search(sentence) or named_subjects(pool, sentence) - heads - {pool.company}:
                continue
            target = next(iter(named))
        elif _DIR_OTHER.search(sentence):
            continue                    # the index, a figure before costs or per share: not the company's own series
        kinds = {y: k for y, k in years_of(rest, fye)}
        if explicit:
            lo, hi = explicit
        else:
            ys = sorted({y for y, _ in years_of(rest, fye)} | {y for y, _ in years_of(head, fye)})
            if len(ys) >= 2:
                lo, hi = ys[0], ys[-1]
            else:
                sp = _DIR_SPAN_WORDS.search(sentence)
                if not sp or pool.base_fy is None:
                    continue
                hi = pool.base_fy
                if sp.group('decade'):
                    lo = hi - 10
                elif sp.group('n'):
                    n = sp.group('n').lower()
                    lo = hi - (_DIR_COUNT.get(n) or int(n))
                else:
                    one = ys[0] if ys else next((y for y, _ in years_of(sentence[sp.start():sp.end()], fye)), None)
                    if one is None:
                        continue
                    lo = one
                kinds = {}
        if pool.base_fy is not None and hi > pool.base_fy:
            continue                    # a forecast path is the model's own assumption, not a record to check
        if collect is not None:
            collect.append((target, frozenset(lines), (lo, hi), claim, negative, phrase))
            continue
        mk = margin_kinds(head)

        def at(entry, y):
            return y in entry.years or (kinds.get(y) == 'cal' and y + 1 in entry.years)
        groups = {}
        pool.finish()
        # "fell from 5.3% of revenue in FY2012 to 1.9%" is a claim about a ratio, "rose from $8.3B to $9.0B" about an amount.
        ratio = bool(re.search(r"%|\bpercent\b|\bof\s+(?:its\s+|the\s+|total\s+)?(?:revenue|sales)\b|\bshare\s+of\b|\bper\s+\$100\b", rest))
        amounts = bool(re.search(r"\$\s?\d", rest))
        for e in pool.entries:
            if (e.unit == 'usd' and ratio) or (e.unit == 'pct' and amounts and not ratio):
                continue
            if e.unit not in ('usd', 'pct') or e.kind != 'level' or len(e.years) != 1 or e.sub or e.scenario or e.rate or e.span:
                continue
            if e.subject not in ((None, pool.company) if target == pool.company else (target,)) or lines != e.metrics:
                continue
            if mk and not (mk & margin_kinds(e.line)):
                continue
            groups.setdefault((_SERIES_TAIL.sub('', str(e.line or '')) if target != pool.company else e.line, e.unit), []).append(e)
        # The series that is the line the sentence names: its own words are the sentence's (plus "total", "net", "operating"),
        # else, for a bare "margins", every margin of the company. A series of a longer name (revenue outside the note) is another line.
        said = content_words(head) | {'total', 'consolidated', 'company', 'overall', 'operating', 'gross', 'revenues'}
        if target != pool.company:
            said = said | {'fifteen', 'segment'} | content_words(target)
        strict = {k: v for k, v in groups.items() if content_words(k[0]) <= said and (not mk or mk & margin_kinds(k[0]))}
        if not strict and 'margin' in lines and not mk:
            strict = {k: v for k, v in groups.items() if margin_kinds(k[0]) and content_words(k[0]) <= said | {'margin'}}
        verdicts = []
        for (line, unit), es in strict.items():
            a = next((e.value for e in es if at(e, lo)), None)
            b = next((e.value for e in es if at(e, hi)), None)
            if a is None or b is None:
                continue
            actual = 1 if b > a * (1 + 1e-9) else -1 if b < a * (1 - 1e-9) else 0
            if claim == 0:
                same = abs(b - a) <= 0.03 * abs(a)              # "flat": within three percent of the start
                holds = same != negative
            else:
                holds = (actual == claim) != negative
            show = (lambda v: f'${v / 1e9:,.1f}B') if unit == 'usd' else (lambda v: f'{v * 100:.1f}%')
            verdicts.append((holds, line, show(a), show(b), actual))
        if verdicts and not any(v[0] for v in verdicts):
            _, line, a, b, actual = verdicts[0]
            word = {1: 'rises', -1: 'falls', 0: 'does not move'}[actual]
            said_as = ('did not ' + {1: 'rise', -1: 'fall', 0: 'stay flat'}[claim]) if negative else {1: 'rises', -1: 'falls', 0: 'stays flat'}[claim]
            out.append(((phrase + ' ' + rest.strip())[:50],
                        f'the run\'s own series for {str(line)[:50]} {word} from FY{lo} ({a}) to FY{hi} ({b}), '
                        f'where the sentence says it ' + said_as))
    return out



# ---------------------------------------------------------------- the peer panel, and what an input does to the value
_PANEL = re.compile(r"\b(?:(?:peer|comparable|comparison|benchmark|rival|competitor|reference|comp)\s+(?:panel|set|group|list|universe|sample|cohort|"
                    r"companies|retailers|firms|names|table|observations?|multiples?)|(?:panel|set|group|list|universe|sample|cohort)\s+of\s+"
                    r"(?:peers|comparables?|comparison\s+companies|rivals|competitors)|(?:the|its|our|these|those|saved|report['’]s)\s+(?:peers|comparables|rivals)|"
                    r"comparable\s+compan(?:y|ies)|peer\s+compan(?:y|ies))\b", re.I)
_MEMBER = re.compile(r"\b(?:one\s+of|part\s+of|members?\s+of|a\s+member|included\s+(?:in|among)|inclusion\s+(?:in|among)|among|belongs?\s+to|belonging\s+to|"
                     r"within|inside|makes?\s+up|made\s+up\s+of|comprises?|comprised|consists?\s+of|contains?|holds?|includes?|included|lists?|listed|"
                     r"supplies|supply|supplied|forms?\s+part|drawn\s+from|comes?\s+from|appears?\s+in|appeared\s+in|sits?\s+in|counted|joins?|joined|"
                     r"added\s+to|picked|chosen|selected|(?:is|are|was|were)\s+in|in\s+the|excluded?\s+from|excludes?|omitted?\s+from|omits?|left\s+out|"
                     r"absent\s+from|missing\s+from|outside|not\s+in|dropped\s+from|removed\s+from|panel\s+(?:is|are|has|have)|"
                     r"(?:is|are|was|were)\s+a\s+(?:peer|comparable|rival|competitor))\b", re.I)
_MEMBER_NEG = re.compile(r"\b(?:not|never|no|isn['’]t|aren['’]t|wasn['’]t|weren['’]t|excluded?|excludes|omitted?|omits|outside|"
                         r"left\s+out|absent|missing|dropped|removed|without|except|apart\s+from|other\s+than)\b", re.I)


def membership_problems(pool, sentence):
    """[(phrase, why)] for a sentence that says a company is in (or out of) the peer panel, peer set or comparables, with or
    without a figure, when the run's peer set says otherwise: a company the run holds no peer figures for named as a member,
    the company's own segment named as a peer, or a peer of the run named as left out."""
    out = []
    if not getattr(pool, 'peer_names', None) or not _PANEL.search(sentence) or not _MEMBER.search(sentence):
        return out
    mentions = [m for m in name_mentions(pool, sentence, sentence_initial=False) if m[3] not in ('peer median', 'S&P 500') and m[3] != pool.company]
    negative = bool(_MEMBER_NEG.search(sentence))
    peers = sorted(pool.peer_names)
    held = f'the run\'s peer set holds {", ".join(peers[:8])}'
    aside = re.compile(r"\b(?:unlike|versus|vs\.?|than|rather\s+than|instead\s+of|but\s+not|such\s+as|like|compared\s+(?:with|to)|against|nearest\s+to|closest\s+to|"
                       r"similar\s+to|relative\s+to)\s+$", re.I)
    for start, end, name, canonical in mentions:
        if aside.search(sentence[max(0, start - 22):start]):
            continue                           # a name set beside the panel's members is not claimed as one
        if canonical is None or canonical.startswith(UNRESOLVED):
            if not negative:
                out.append((name, f'names {name} as a member of the peer set, and {held}'))
        elif canonical not in pool.peer_names:
            if not negative and len(mentions) == 1:
                out.append((name, f'names {name} as a member of the peer set, and it is no peer ({held})'))
        elif negative and re.search(r'\b(?:not|never|no|isn|aren|wasn|weren|without|absent|missing|excluded?|omitted?|left\s+out|outside)\b',
                                    sentence[max(0, start - 60):end + 40], re.I):
            out.append((name, f'says {name} is outside the peer set, and {held}'))
    return out


_SENS_FAMILIES = (
    ('discount', 'the discount rate', re.compile(r"\bdiscount\s+rates?\b|\bcost\s+of\s+capital\b|\bWACC\b|\bdiscounting\b", re.I)),
    ('treasury', 'the Treasury rate', re.compile(r"\bTreasury\s+(?:rate|yield)s?\b|\brisk[\s-]free\s+rates?\b", re.I)),
    ('growth after', 'growth after the forecast', re.compile(r"\b(?:terminal|perpetual|long[\s-]run)\s+growth\b|\bgrowth\s+after\s+the\s+forecast\b", re.I)),
)


def sensitivity_problems(pool, sentence):
    """[(phrase, why)] for a sentence with no figure that says a higher or a lower input raises or lowers the value
    ("higher discount rates raise value"), when the model's own cases for that input (the value per share at rates a point higher,
    the Treasury rate two points lower, growth after the forecast) move the value the other way. The direction word sits next to
    the input, and the verb has the value for its object ("raise value", "cuts the value per share")."""
    out = []
    if re.search(r'\d', sentence) or not re.search(r'\b(?:value|worth|valuation)\b', sentence, re.I):
        return out
    base = pool.case_value('base') if hasattr(pool, 'case_value') else None
    if base is None:
        return out
    verb_rx = re.compile(r'\b(?P<v>' + _VALUE_UP + '|' + _VALUE_DOWN + r')\b(?P<obj>(?:\s+(?:the|our|its|a|an|that|this|base|standard|model|per|share|case)){0,3}\s+'
                         r'(?:value|worth|valuation)\b)', re.I)
    for family, name, rx in _SENS_FAMILIES:
        for m in rx.finditer(sentence):
            v = verb_rx.search(sentence, m.end())
            if not v or v.start() - m.end() > 45:
                continue
            claim = value_move_sign(v.group('v'))
            said = input_sign_of_text(sentence[max(0, m.start() - 30):m.start()] + ' ' + sentence[m.end():v.start()])
            if not said:
                continue
            seen = set()
            for e in pool.entries:
                if e.unit == 'usd_ps' and e.origin.startswith('case ') and is_value_per_share(e) and family in e.tokens and e.scenario is None:
                    sign = input_sign_of_tokens(e.tokens)
                    if sign == said and e.value != base:
                        seen.add(1 if e.value > base else -1)
            if len(seen) == 1 and next(iter(seen)) != claim:
                out.append((sentence[max(0, m.start() - 20):v.end() + 20].strip()[:80],
                            f'the model\'s own cases put the value {"above" if next(iter(seen)) > 0 else "below"} the standard value when {name} is '
                            f'{"higher" if said > 0 else "lower"}, where the sentence says it {"raises" if claim > 0 else "lowers"} the value'))
                break
    return out


# ---------------------------------------------------------------- figures derived from facts the run holds
# A figure the run does not hold as such can still follow from two it holds, when the sentence says how: "within 0.1 points of its FY2012
# level" (the gap of two levels), "double Walmart's ROIC" (the ratio of two levels), and the parameter of a case ("new capital earn 25%").
# Each rule reads the two facts it names, at the printed rounding, and never a figure the run holds no fact for.
_WITHIN = re.compile(r'\b(?:within|inside|no\s+more\s+than|at\s+most|under|less\s+than)\s+(?:about\s+|roughly\s+)?$', re.I)
_DOUBLE = {'double': 2.0, 'doubles': 2.0, 'twice': 2.0, 'triple': 3.0, 'triples': 3.0, 'quadruple': 4.0}
_DOUBLE_WORD = re.compile(r'\b(double|doubles|twice|triple|triples|quadruple)\b(?!\s+as\b)', re.I)


def _levels(pool, subject, metrics, kinds, year=None):
    """The plain levels of one line of one subject: [Entry] of percentages in one fiscal year, for the subject's history."""
    return [e for e in pool.entries if e.unit == 'pct' and e.kind == 'level' and e.subject == subject and e.scenario is None and
            e.metrics and (e.metrics & metrics) and not e.tokens and len(e.years) == 1 and (year is None or year in e.years) and
            (not kinds or frozenset(margin_kinds(e.line)) == frozenset(kinds)) and not e.sub and not e.basis.strip() and
            not e.origin.endswith('(its frame)')]


def _within_gap(pool, figure, context):
    """"Gross margin ended FY2026 within 0.1 points of its FY2012 level": true when the two levels the sentence names differ by no more than
    the printed figure."""
    if figure.printed not in ('pts', 'pct') or not _WITHIN.search(context.sentence[max(0, figure.start - 40):figure.start]):
        return None
    years = sorted({y for y, _ in context.years})
    metrics = context.metrics - {'growth'}
    subjects = context.subjects - {'peer median', 'S&P 500'} or {pool.company}
    if len(years) != 2 or not metrics or len(subjects) != 1:
        return None
    subject = next(iter(subjects))
    kinds = margin_kinds(context.sentence)
    a, b = _levels(pool, subject, metrics, kinds, years[0]), _levels(pool, subject, metrics, kinds, years[1])
    tol = 0.5 * 10 ** -figure.decimals + 1e-9
    for x in a:
        for y in b:
            if x.line == y.line and abs(x.value - y.value) * 100 <= figure.number + tol:
                return f'derived: {x.describe()} and {y.describe()} differ by {abs(x.value - y.value) * 100:.2f} points'
    return None


def _derived_multiple(pool, figure, context):
    """"Costco earns double Walmart's ROIC": the ratio of the two companies' levels of the line the sentence names is the multiple, at its one
    decimal."""
    if figure.kind != 'multiple':
        return None
    m = _DOUBLE_WORD.search(figure.display)
    if not m:
        return None
    mentions = [x for x in name_mentions(pool, context.sentence) if x[3] is not None and x[3] not in ('peer median', 'S&P 500')]
    before = [x for x in mentions if x[1] <= figure.start]
    after = [x for x in mentions if x[0] >= figure.end]
    metrics = context.metrics - {'growth'}
    if not before or not after or not metrics:
        return None
    top, base = before[-1][3], after[0][3]
    if top == base:
        return None
    years = {y for y, _ in context.years}
    tol = 0.5 * 10 ** -figure.decimals + 1e-9
    kinds = margin_kinds(context.sentence) if metrics == {'margin'} else set()
    for x in _levels(pool, top, metrics, kinds, None):
        for y in _levels(pool, base, metrics, kinds, None):
            if x.line == y.line and x.years == y.years and (not years or x.years & years) and y.value and abs(x.value / y.value - figure.number) <= tol:
                return f'derived: {x.describe()} over {y.describe()} is {x.value / y.value:.2f}'
    return None


def _parameter_token(figure):
    if figure.units and figure.units[0] in ('pct', 'pts') and figure.printed == 'pct':
        return f'{figure.number:g}%'
    if figure.units and figure.units[0] == 'years':
        return f'{figure.number:g} years'
    return None


def _parameter_of(pool, figure, context, others):
    """The parameter of a case: its figure is a token of a fact the sentence's other figures trace to ("a margin of 6% in FY2036 gives
    $43.76": the $43.76 is the fact of the 6% case). Returns a description or None."""
    token = _parameter_token(figure)
    if not token:
        return None
    for other in others:
        for e in candidates(pool, other):
            if token in e.tokens and context.why_not(e, other) is None:
                return f'the parameter of the case of {e.describe()}'
    return None


def _derived(pool, figure, context):
    return _within_gap(pool, figure, context) or _derived_multiple(pool, figure, context)


_RATIO_ROWS = {'operating': (r'operating\s+(?:income|profit)', r'(?:total\s+)?(?:revenues?|net\s+sales)'),
               'gross': (r'gross\s+profit', r'(?:total\s+)?(?:revenues?|net\s+sales)'),
               'net': (r'(?:consolidated\s+)?net\s+income', r'(?:total\s+)?(?:revenues?|net\s+sales)')}


def _row_numbers(sentence, label):
    """The numbers (not percentages) that follow a row label in a table sentence, up to the next word."""
    m = re.search(r'(?<![\w-])' + label + r'(?:\(\d\))?\b[:,]?\s*', sentence, re.I)
    if not m:
        return []
    rest = sentence[m.end():]
    word = re.search(r'[A-Za-z]{2,}', rest)
    segment = rest[:word.start()] if word else rest
    out = []
    for tok in re.finditer(r'[\d,]*\d(?:\.\d+)?(\s*%)?', segment):
        if tok.group(1):
            continue
        out.append(float(tok.group(0).replace(',', '')))
    return out


def cited_ratio(pool, figure, context, refs):
    """A margin the sentence states that a cited table gives as two rows ("Operating income" and "Total revenues"): the ratio of the two cells
    of one column, at the printed rounding. Returns the document or None."""
    if figure.printed != 'pct' or not context.metrics & {'margin'} or figure.kind != 'figure':
        return None
    kinds = margin_kinds(context.sentence) or {'operating'}
    kind = next((k for k in ('operating', 'gross', 'net') if k in kinds), None)
    if not kind:
        return None
    top, bottom = _RATIO_ROWS[kind]
    tol = 0.5 * 10 ** -figure.decimals + 1e-9
    for ref in refs:
        for sentence in split_sentences((pool.texts.get(ref) or '')[:3_000_000]):
            if not re.search(top, sentence, re.I) or not re.search(bottom, sentence, re.I) or not _table_scale(sentence):
                continue
            a = _row_numbers(sentence, top)
            for denominator in (r'total\s+revenues?', r'revenues?', r'net\s+sales'):
                for x, y in zip(a, _row_numbers(sentence, denominator)):
                    if y and abs(100.0 * x / y - figure.number) <= tol:
                        return ref
    return None


def _trace_memo(pool):
    """The pool's memory of what it has traced: a sentence read twice against the same facts is read once. The memory is dropped whenever the
    pool's facts, texts or names change, and a pool copied for more facts starts its own."""
    stamp = (len(pool.entries), len(pool.texts), id(pool._index), pool.default_case, len(pool.subjects), len(pool.doc_subjects))
    held = pool.__dict__.get('_trace_memo')
    if held is None or held[0] != stamp:
        held = (stamp, {})
        pool.__dict__['_trace_memo'] = held
    return held[1]


def trace_text(pool, text, *, refs=(), around='', where='', lead='', document=None):
    """``_trace_text`` with the pool's memory: the free checks read the whole report again after every edit, and only the edited
    paragraph is new. Each call returns its own copies of the rows (callers add keys to them)."""
    memo = _trace_memo(pool) if hasattr(pool, 'entries') else None
    key = (text, tuple(refs), around, where, lead, tuple(sorted((k, tuple(sorted(v))) for k, v in (document or {}).items())))
    if memo is not None and key in memo:
        return [dict(row) for row in memo[key]]
    rows = _trace_text(pool, text, refs=refs, around=around, where=where, lead=lead, document=document)
    if memo is not None:
        memo[key] = [dict(row) for row in rows]
        if len(memo) > 20000:
            memo.clear()
    return rows


def _trace_text(pool, text, *, refs=(), around='', where='', lead='', document=None):
    """[{'figure', 'sentence', 'status', 'origin' or 'reason', 'where'}] for every figure in ``text``.

    ``refs`` are the source ids the passage cites ([S3], [D2]); a figure the run's facts do not hold is
    traced to a cited document only when that document prints it in its unit, in a sentence on the same line.
    A figure the sentence negates ("was not 4.2%") is untraced when the run holds that value for that line, because the
    sentence then says what is false; a phrase excluded by contrast ("revenue, not operating profit,") names no line the
    sentence affirms.
    """
    out = []
    text = unicodedata.normalize('NFKC', text or '')       # full-width digits, ligatures and compatibility forms read as the plain characters
    sentences = split_sentences(text)
    # ``lead``: the last sentence of the paragraph before, which a first sentence that points back to it ("That share kept ...") is read with
    lead_sentences = [lead] if lead and sentences and _BACK.search(sentences[0]) else []
    shift = len(lead_sentences)
    every = lead_sentences + sentences
    for i, sentence in enumerate(sentences):
        start = len(out)
        figs = list(figures(sentence))
        j = i + shift

        def directions():
            # a direction claim the series contradicts, a company named in the peer panel that is not in it, an input said to move
            # the value the way the model's cases do not; a sentence whose figure already fails needs no second item
            if any(r['status'] == 'untraced' for r in out[start:]):
                return
            for phrase, why in direction_problems(pool, sentence) + membership_problems(pool, sentence) + sensitivity_problems(pool, sentence):
                out.append({'figure': phrase, 'sentence': sentence[:240], 'where': where, 'words': False, 'status': 'untraced', 'reason': why})
        if not figs:
            directions()
            continue
        # The words that name a case come from the sentence itself, and from the one before it only when this one
        # refers back to it ("That floor assumes ...", "On that version our forecast is worth $90").
        near = (every[j - 1] if j and _BACK.search(sentence) else '') + ' ' + around
        masked, spans = mask_contrast(sentence)
        previous = every[j - 1] if j else ''
        carried = carried_tokens(every[:j])
        frame = exhibit_keys(' '.join(every[:j + 1]))
        context = Context(pool, masked, near, previous, figs, where, carried, frame, document)
        whole = Context(pool, sentence, near, previous, figs, where, carried, frame, document) if spans else context
        earlier = frozenset().union(*[metric_words(x) for x in every[max(0, j - 3):j]]) if j else frozenset()
        context.earlier_metrics = whole.earlier_metrics = earlier
        for figure in figs:
            excluded = any(a <= figure.start < b for a, b in spans)
            denied = excluded or negated(sentence, figure)
            entry, reason = resolve(pool, figure, whole if excluded else context)
            row = {'figure': figure.display, 'sentence': sentence[:240], 'where': where, 'words': figure.words}
            if entry is not None and denied:
                entry, reason = None, ('the sentence denies this value ("' + sentence[max(0, figure.start - 30):figure.start].strip() + ' ' +
                                       figure.display + '"), and the run holds exactly this value for this line (' + entry.describe() +
                                       '), so the denial is false')
            if entry is not None:
                row.update(status='traced', origin=entry.describe())
                row['ledger'] = context.ledger_key(figure, entry)
                if context.exhibits:
                    row.update(exhibits=list(context.exhibits), from_exhibit=from_exhibit(entry, context.exhibits))
            else:
                ref = cited_figure(pool, figure, context, refs) if refs and not denied else None
                ratio_ref = None if ref or denied or not refs else cited_ratio(pool, figure, context, refs)
                if ref:
                    row.update(status='cited', origin=f'{ref}, printed in its text')
                elif ratio_ref:
                    row.update(status='cited', origin=f'{ratio_ref}, the ratio of two rows of its table')
                else:
                    elsewhere = None
                    if refs and not denied:
                        # a figure the passage's own citations do not print, that another document of the run does: the citation is the fault
                        others = sorted((i for i in pool.texts if i not in refs), key=lambda i: (not i.startswith('D'), i))
                        elsewhere = cited_figure(pool, figure, context, others) or cited_ratio(pool, figure, context, others)
                    row.update(status='untraced', reason=(reason or '') + (
                        f'; the passage cites {", ".join(dict.fromkeys(refs))}, which do not print it, and {elsewhere} does: cite {elsewhere}' if elsewhere else ''))
            out.append(row)
            if row['status'] == 'untraced':
                derived = _derived(pool, figure, context)
                if derived:
                    row.pop('reason', None)
                    row.update(status='traced', origin=derived)
                    continue
        # A figure the sentence states as the parameter of a case ("letting new capital earn 25%", "a margin of 6%") is traced by the case
        # it sets: another figure of the sentence traces to a fact of that case, and the case's own words carry the parameter.
        done = [(f, r) for f, r in zip(figs, out[start:]) if r['status'] == 'traced']
        for f, r in zip(figs, out[start:]):
            if r['status'] == 'untraced':
                made = _parameter_of(pool, f, context, [g for g, _ in done if g is not f])
                if made:
                    r.pop('reason', None)
                    r.update(status='traced', origin=made)
        directions()
    return out


# ---------------------------------------------------------------- provenance: figures code printed from a known source
# Text that code writes knows where each figure came from (a tile's fact, an exhibit's grid bound). A claim names the
# printed figure, the value of its source and the source's unit; the figure is then read against that one source (same
# value at the printed rounding, in the source's unit) and not searched among the run's facts. A figure that does not
# match its own source is a problem, so a wrong field or a wrong scale still shows. The search stays for every figure
# a claim does not name, and prose never has a claim.
_CLAIM_UNITS = {'pct': (('pct', 'pts'), _PCT), 'pts': (('pts', 'pct'), _PCT), 'bp': (('bp',), 1e4), 'usd': (('usd', 'usd_ps'), 1.0),
                'usd_ps': (('usd_ps', 'usd'), 1.0), 'x': (('x', 'number'), 1.0), 'count': (('count', 'number'), 1.0),
                'years': (('years', 'count'), 1.0), 'number': (('number', 'x', 'usd_ps', 'count'), 1.0)}


def claim_mismatch(figure, value, unit):
    """None when the printed ``figure`` (a Figure) shows ``value`` (the source's own, in its canonical unit: a fraction
    for a percentage, dollars for an amount) at the printed rounding and in that unit; else the plain reason."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 'its source holds no number'
    if unit not in _CLAIM_UNITS:
        return f'its source has an unknown unit ({unit})'
    allowed, factor = _CLAIM_UNITS[unit]
    if figure.units[0] not in allowed and not set(figure.units) & set(allowed):
        return f'it prints a {figure.units[0]} where its source is a {unit}'
    expected = abs(float(value)) * factor / figure.scale
    if abs(expected - figure.number) > 0.5 * 10 ** -figure.decimals + 1e-9 * max(1.0, abs(figure.number)):
        return f'it prints {figure.display} where its source is {expected:,.{figure.decimals + 2}f}'
    return None


def apply_claims(text, claims):
    """(text with the claimed figures blanked, [problem]) for the figures code printed from a known source.

    A claim is {'figure': the printed figure as it reads in the text, 'value': its source's value, 'unit': its unit,
    'source': a plain name of the source, 'every': True to claim each place the figure is printed, 'optional': True
    when the text need not print it}. A claim whose figure is not in the text (unless optional), or does not match
    its source, is a problem; the figures no claim names stay in the text
    for the trace.
    """
    problems, taken = [], set()
    out = text or ''
    found = list(figures(out))
    for claim in claims or ():
        shown = str(claim.get('figure') or '').strip()
        where = [f for f in found if f.display == shown and f.start not in taken]
        source = claim.get('source') or 'its source'
        if not where:
            if not claim.get('optional'):
                problems.append(f'{shown or "(none)"}: the text does not print the figure that {source} gave')
            continue
        for fig in where if claim.get('every') else where[:1]:
            taken.add(fig.start)
            why = claim_mismatch(fig, claim.get('value'), claim.get('unit'))
            if why:
                problems.append(f'{fig.display}: does not match {source}: {why}')
    for fig in sorted((f for f in found if f.start in taken), key=lambda f: -f.start):
        out = out[:fig.start] + ' ' * (fig.end - fig.start) + out[fig.end:]
    return out, problems


# ---------------------------------------------------------------- building the pool
_FACT_UNITS = {'pct': 'pct', 'usd': 'usd', 'usd_per_share': 'usd_ps', 'x': 'x', 'ratio': 'x', 'bp': 'bp', 'count': 'count',
               'number': 'number', 'index': 'number', 'years': 'years'}
_FORMAT_UNITS = (('pts', 'pts'), ('pct', 'pct'), ('bp', 'pts'), ('usdB', 'usd'), ('B1', 'usd'), ('B0', 'usd'), ('sh_B', 'count'),
                 ('usd_per', 'usd_ps'), ('usd', 'usd_ps'), ('x', 'x'), ('num0', 'count'), ('num', 'number'))
_SHEET_UNITS = {'$m': ('usd', 1e6), '%': ('pct', 1.0), 'x': ('x', 1.0), '$': ('usd_ps', 1.0), 'm shares': ('count', 1e6),
                'count': ('count', 1.0), 'years': ('years', 1.0)}
_COLUMNS = 'EFGHIJKLMNOPQRSTUVWXYZ'
CASE_SCALARS = ('value per share', 'enterprise value', 'equity value', 'ebit margin in the last forecast year',
                'revenue growth a year over the model years', 'year-ten margin the market price requires',
                'average margin the market price requires', 'value per share as a share of the market price', 'discount rate',
                'terminal discount rate', 'growth after the forecast', 'return on new capital after the forecast',
                'margin to add in every year for the market price', 'margin to add by year ten, in equal steps')


def _format_unit(name):
    for prefix, unit in _FORMAT_UNITS:
        if str(name or '').startswith(prefix):
            return unit
    return None


def _excel_month(serial):
    from datetime import date, timedelta
    try:
        day = date(1899, 12, 30) + timedelta(days=int(serial))
    except (OverflowError, ValueError, TypeError):
        return None
    return f'{MONTHS[day.month - 1][:3]} {day.year}'


_WINDOW_WORDS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'eleven': 11,
                 'twelve': 12, 'thirteen': 13, 'fourteen': 14, 'fifteen': 15, 'twenty': 20}
_WINDOW_TO = re.compile(r'\b(?P<n>\d+|' + '|'.join(_WINDOW_WORDS) + r')[\s-]+(?:fiscal[\s-]+)?years?\b(?:\s+to\s+(?P<end>its\s+latest(?:\s+fiscal\s+year)?|'
                        r'the\s+year\s+before\s+its\s+latest|(?:FY\s?)?(?:19|20)\d\d))?', re.I)


def window_of(text, base_fy=None, fye_month=None):
    """(years the window ends in, its length in years) of a multi-year figure's own words ("over the 3 fiscal years to the year before its
    latest", "five years"), or (set(), None)."""
    m = _WINDOW_TO.search(str(text or ''))
    if not m:
        return set(), None
    n = int(m.group('n')) if m.group('n').isdigit() else _WINDOW_WORDS[m.group('n').lower()]
    end = (m.group('end') or '').lower()
    if end.startswith('its latest') and base_fy:
        return {base_fy}, n
    if end.startswith('the year before') and base_fy:
        return {base_fy - 1}, n
    if end:
        return label_years(end, base_fy, fye_month), n
    return set(), n


_SPAN_IN_TEXT = re.compile(r'\bFY\s?((?:19|20)\d\d)\s+(?:to|through|and)\s+FY\s?((?:19|20)\d\d)\b')


def _fact_years(f, base_fy, fye_month=None):
    years = set()
    for key in ('at', 'period'):
        years |= label_years(f.get(key), base_fy, fye_month)
    for edge in (f.get('span') or [])[:2]:
        years |= label_years(edge, base_fy, fye_month)
    if not years and f.get('kind') == 'change':
        # a change that names no span of years ends where its own words say ("latest fiscal year", "6 months to July 31, 2026") and,
        # when they give its length ("over the 10 fiscal years to its latest"), starts that many years earlier
        end = label_years(f.get('to'), base_fy, fye_month) if f.get('to') else set()
        _, n = window_of(f.get('when') or '', base_fy, fye_month)
        if end:
            years = {min(end) - n, min(end)} if n and re.search(r'fiscal years?|years?\s+earlier|latest', f'{f.get("when") or ""} {f.get("from") or ""}', re.I) else set(end)
    if not years and f.get('kind') == 'level' and f.get('of'):
        years |= {y for y, k in years_of(str(f.get('of'))) if k == 'fy'}           # "enterprise value ... of its FY2026 EBITDA"
    if not years and f.get('kind') in ('level', 'extreme', 'rank'):
        for key in ('noun', 'part', 'of'):
            m = _SPAN_IN_TEXT.search(str(f.get(key) or ''))
            if m:
                years |= {int(m.group(1)), int(m.group(2))}
    return years


def add_record(pool, record, base_fy=None):
    """Every fact and every shown number of one exhibit record, typed."""
    key = getattr(record, 'key', '')
    name = getattr(record, 'name', '') or ''
    subject_default = pool.company
    for f in getattr(record, 'facts', []) or []:
        unit = _FACT_UNITS.get(f.get('unit'))
        line = f.get('metric') or f.get('noun')
        if f.get('metric') and f.get('noun') and not set(_norm(f['noun']).split()) <= set(_norm(f['metric']).split()):
            line = f'{f["metric"]} {f["noun"]}'          # the noun names whose line it is ("membership and other income")
        if f.get('metric') and f.get('noun') and not metric_words(line_head(f['noun'])) and \
                not set(_norm(f['noun']).split()) <= set(_norm(f['metric']).split()):
            entity_words = distinct_words(f['noun']) - content_words(pool.company)      # "products": a part of the company
        else:
            entity_words = frozenset()
        noun = ' '.join(str(x) for x in (line, f.get('of'), f.get('part'), f.get('on')) if x)
        conditions = ' '.join(f.get('conditions') or [])
        scenario = scenario_of(conditions)
        years = _fact_years(f, base_fy, pool.fye_month)
        window = None
        if not years and f.get('kind') == 'level':
            ended, window = window_of(f'{f.get("when") or ""} {f.get("period") or ""}', base_fy, pool.fye_month)
            years = ended
        elif f.get('kind') == 'change':
            _, window = window_of(f.get('when') or '', base_fy, pool.fye_month)
        subject = f.get('subject') if 'subject' in f else f.get('entity')
        origin = f'fact {key}.{f.get("id")}'
        kind = f.get('kind')
        delta = bool(f.get('delta'))
        tokens = case_tokens(conditions) - {'pessimistic', 'optimistic'}
        # Facts of one version of the method carry its words only when they set it apart (a month's rates, a fixed return).
        tokens = tokens if re.search(r'\d{4}|\d%|median|held|fixed', conditions) else frozenset()
        tokens = tokens | entity_words
        period_identity = ' '.join(str(f.get(key) or '') for key in ('at', 'period', 'basis'))
        if re.search(r'\b(?:quarter|months?|weeks?|year[- ]to[- ]date|ytd)\b', period_identity, re.I) and \
                not (sub_periods(period_identity) & {'half', 'nine'}):
            # a quarter is told from another by its month; a half or nine months of a fiscal year ends in one month, which the sub-period and
            # the year already say ("the first half of FY2027" is the six months to July 31, 2026)
            tokens |= case_tokens(period_identity) | distinct_words(period_identity)
        if unit == 'usd_ps':
            identity = ' '.join(str(x or '') for x in (f.get('basis'), f.get('entity')))
            if not re.fullmatch(r'\s*(?:base|pessimistic|optimistic)(?: case| scenario)?\s*', identity, re.I):
                tokens |= case_tokens(identity) | distinct_words(identity)

        fact_span = f.get('span') or ([f.get('from'), f.get('to')] if f.get('from') and f.get('to') else None)
        compound = bool(fact_span and len(fact_span) == 2 and len(_fact_years({'span': fact_span}, base_fy, pool.fye_month)) >= 2 and
                        re.search(r'\bcompound|\ba year\b|\bannual', ' '.join(str(f.get(k) or '') for k in ('basis', 'metric', 'noun')), re.I))

        def put(value, u, subj=subject, yrs=years, n=noun, toks=None, sp=None, k=None):
            if u:
                over = (compound and u == 'pct' and kind == 'level') if sp is None else sp     # a figure over a span of years
                what = k or ('pts' if u == 'pts' else 'rate' if (over and u == 'pct' and sp is None) else 'level')
                if what == 'level' and u == 'pct' and re.search(r'\breturn\s+(?:the\s+)?(?:share\s+|market\s+)?price\s+implies\b|\bimplied\s+return\b',
                                                                f'{n or ""} {line or ""}', re.I):
                    what = 'rate'                                        # the return the price implies is a rate a year
                if what == 'level' and u in ('pct', 'usd', 'usd_ps', 'x') and _EFFECT_LABEL.search(f'{n or ""} {line or ""}'):
                    what = 'effect' if u == 'pct' else 'change_abs'      # a fact whose own label says it is an effect or a change
                pool.add(value, u, subject=subj if subj is not None else None, years=yrs, noun=n, scenario=scenario,
                         tokens=tokens if toks is None else toks, origin=origin, rate=rate_kind(n) if u == 'pct' else None,
                         line=line, span=bool(over), kind=what, period=period_identity,
                         basis=' '.join([conditions, str(f.get('basis') or '')]), inherit=True,
                         window=window if (k is None or sp) else None)
        if unit and kind in ('level', 'rank', 'since', 'crossing', 'count'):
            put(f.get('value'), 'pts' if (unit == 'pct' and delta) else unit)
            if kind == 'rank':
                put(f.get('leader_value'), unit, f.get('leader'))
                pool.add(f.get('count'), 'count', origin=origin, noun=f.get('among'), line=f.get('among'))
                pool.add(f.get('position'), 'count', origin=origin)
        elif unit and kind == 'change':
            span = f.get('span') or [f.get('from'), f.get('to')]
            put(f.get('value'), 'pts' if unit == 'pct' else unit, sp=True, k='pts' if unit == 'pct' else 'change_abs')
            put(f.get('start'), unit, yrs=label_years(span[0], base_fy, pool.fye_month) if span and span[0] else years, k='level')
            put(f.get('end'), unit, yrs=label_years(span[1], base_fy, pool.fye_month) if span and len(span) > 1 and span[1] else years, k='level')
            if f.get('pct_change') is not None:
                put(f.get('pct_change'), 'pct', sp=True, k='relchange')
            if f.get('multiple') is not None:
                put(f.get('multiple'), 'x', sp=True, k='relchange')
            for fact_entry in pool.entries[-1:]:
                if fact_entry.kind == 'relchange' and fact_entry.unit == 'x' and isinstance(f.get('multiple'), (int, float)):
                    fact_entry.sign = 1 if f.get('multiple') > 1 else -1 if f.get('multiple') < 1 else None
        elif unit and kind == 'extreme':
            entity, runner = f.get('entity'), f.get('runner_up')
            u2 = 'pts' if (unit == 'pct' and delta) else unit
            for value, who, which in ((f.get('value'), entity, f.get('which')), (f.get('runner_up_value'), runner, None)):
                if label_years(who, base_fy, pool.fye_month):           # the highest of a series over time: its year
                    put(value, u2, f.get('subject'), label_years(who, base_fy, pool.fye_month))
                elif _norm(who) in pool.subjects:       # the highest of a group of companies or segments: its holder
                    put(value, u2, who, years)
                else:                                   # the highest or lowest of the versions of the method
                    put(value, u2, f.get('subject') or pool.company, years,
                        toks=frozenset({which}) if which else frozenset({'#runner-up'}))
            gap_unit = 'pts' if unit == 'pct' else unit
            if gap_unit:
                pool.add(f.get('gap'), gap_unit, subject=None, noun='gap in ' + noun, scenario=None,
                         tokens={'#gap'}, origin=origin, line='gap in ' + str(line or ''), kind='pts' if gap_unit == 'pts' else 'change_abs')
            pool.add(f.get('count'), 'count', origin=origin, noun=f.get('among'), line=f.get('among'))
            pool.add(f.get('count'), 'years', origin=origin)
        span = f.get('span') or ([f.get('from'), f.get('to')] if f.get('from') and f.get('to') else None)
        if span and len(span) == 2:
            a, b = label_years(span[0], base_fy, pool.fye_month), label_years(span[1], base_fy, pool.fye_month)
            if a and b:
                n = max(b) - min(a)
                for value in (n, n + 1):
                    pool.add(value, 'years', origin=origin)
                    pool.add(value, 'count', origin=origin)
        for text in (f.get('when') or '', conditions, f.get('caveat') or ''):
            for fig in figures(text):
                # A figure in a frame ("with new capital earning 15% after the forecast") is the line its own words name,
                # not the line of the fact whose frame it is.
                near = ' '.join(re.split(r'[;,]\s', text[max(0, fig.start - 40):fig.start])[-1].split()[-4:] +
                                text[fig.start:fig.end + 40].split(';')[0].split()[:4])
                for u in fig.units[:1]:
                    pool.add(fig.number * fig.scale / _factor(u), u, origin=origin + ' (its frame)', noun=near,
                             line=near, years=years, tokens=tokens, scenario=scenario)
    data = getattr(record, 'data', None) or {}
    args = getattr(record, 'args', None) or {}
    # A cell that shows the value of a fact stated on a basis ("before one-time items") is on that basis, whatever its labels say:
    # the pool carries each such fact's value, and its finish() gives the cells that print the same value that basis.
    for f in getattr(record, 'facts', []) or []:
        said = ' '.join([' '.join(f.get('conditions') or []), str(f.get('basis') or '')])
        if re.search(r'\bbefore\b|\bexcluding\b|\badjusted\b|\bnon-?gaap\b|\bone[\s-]?(?:off|time)\b', said, re.I) and \
                isinstance(f.get('value'), (int, float)) and _FACT_UNITS.get(f.get('unit')):
            pool.qualified[(pool.subject_of(f.get('subject') if 'subject' in f else f.get('entity'))[0], _FACT_UNITS[f['unit']],
                            round(float(f['value']), 9))] = (said, _fact_years(f, base_fy, pool.fye_month))
    for cell in getattr(record, 'cells', []) or []:
        unit = _format_unit(cell.get('format'))
        if not unit or not cell.get('text'):
            continue
        labels = [cell.get('row_label'), cell.get('column_label'), cell.get('column')]
        row_label = cell.get('row_label')
        m = re.match(r'^args\.rows\[(\d+)\](?:\[(\d+)\])?', cell.get('where', ''))
        if m and isinstance(args.get('rows'), list) and int(m.group(1)) < len(args['rows']):
            row = args['rows'][int(m.group(1))]
            name_of_row = (row.get('label') or row.get('name')) if isinstance(row, dict) else (row[0] if isinstance(row, (list, tuple)) and row else None)
            if isinstance(name_of_row, str):
                row_label = row_label or name_of_row
                labels.append(name_of_row)
            head = args.get('head') or []
            if m.group(2) is not None and int(m.group(2)) < len(head):
                labels.append(str(head[int(m.group(2))]))
        labels = [str(x) for x in labels if x not in (None, '')]
        if not labels:
            continue                                # a cell with no row, column or period is of no line: it is left out
        bare = [re.sub(r'\s*\([^)]*\)', '', x).strip() for x in labels]      # "Target (9 years)" is Target
        entities = [pool.subjects[_norm(b)] for b in bare if _norm(b) in pool.subjects]
        if entities:
            subject = entities[0]
        elif key.startswith(('peer', 'segment')) and row_label:
            subject = UNRESOLVED + _norm(row_label)     # a peer's or a segment's row whose name the pool cannot resolve
        else:
            subject = subject_default
        years = set()
        for x in labels:
            years |= label_years(x, base_fy, pool.fye_month)
        # The cell's line is its row (or its column when the row names a company or a period), never the exhibit's name.
        line_labels = [x for x, b in zip(labels, bare) if _norm(b) not in pool.subjects and not label_years(x, base_fy, pool.fye_month)
                       and not re.search(r'\b(?:latest fiscal year|years? earlier)\b', x, re.I)]
        cell_line = ' '.join(line_labels[:2]) or None
        scenario = next((scenario_of(x) for x in labels if scenario_of(x)), None)
        tokens = frozenset().union(*[case_tokens(x) for x in labels]) - {'pessimistic', 'optimistic'} if labels else frozenset()
        tokens = tokens if any(re.search(r'\d{4}|\d%|median|held|fixed|month', x, re.I) for x in labels) else frozenset()
        if unit == 'usd_ps':
            # A value per share in a table of versions of the method: its row names the version, and a sentence that
            # quotes it must name it too (only the base case's value needs no words).
            row = re.sub(r'[*_]', '', str(row_label or ''))
            plain = re.fullmatch(r'\s*(?:our\s+)?(?:base|pessimistic|optimistic|standard)(?:\s+(?:case|scenario|value|method))?\s*', row, re.I)
            if row and (not scenario or not plain) and _norm(row) not in pool.subjects and not label_years(row, base_fy, pool.fye_month):
                tokens = tokens | distinct_words(row) | case_tokens(row)
                if not tokens:
                    tokens = frozenset({'#' + str(row)})
        pool.add(cell['value'], unit, subject=subject, years=years, noun=' '.join(labels + [name]), scenario=scenario,
                 tokens=tokens, origin=f'cell {key}', line=cell_line or name or ' '.join(labels[:1]), inherit=True)


def add_workbook(pool, values, keys=None, base_fy=None):
    """The workbook's rows, each typed by its unit column, with the year, company, scenario or case of its column."""
    input_cells = (values or {}).get('Inputs') or {}
    year_rows = {row for (row, column), value in input_cells.items() if column == 'B' and value == 'Fiscal year'}
    input_years = [int(value) for (row, column), value in input_cells.items()
                   if row in year_rows and isinstance(value, float) and 1990 <= value <= 2100]
    forecast_last = max(input_years, default=None)
    pool.default_case = scenario_of(str(input_cells.get((4, 'E')) or '')) or 'base'      # the case the file is saved on (Inputs E4)
    for sheet in ('Historicals', 'Inputs', 'WACC', 'DCF', 'Cases', 'Peers'):
        cells = (values or {}).get(sheet) or {}
        if not cells:
            continue
        rows = sorted({r for r, _ in cells})
        col_year, col_subject, col_tokens = {}, {}, {}
        section, case_label, case_number = '', None, 0
        alt_rows = None                    # None outside an alternative case's block; else how many of its own labelled rows came so far
        for r in rows:
            label = cells.get((r, 'B'))
            unit_cell = cells.get((r, 'C'))
            if label == 'Fiscal year':
                col_year = {c: int(v) for c in _COLUMNS if isinstance((v := cells.get((r, c))), float) and 1990 <= v <= 2100}
                continue
            if label == 'Company' and sheet == 'Peers':
                col_subject = {c: v for c in _COLUMNS if isinstance((v := cells.get((r, c))), str)}
                continue
            if label == 'Rates' and sheet == 'WACC':
                col_tokens = {c: (case_tokens(v) or frozenset({'#' + v})) for c in _COLUMNS if isinstance((v := cells.get((r, c))), str)
                              and c != 'E'}
                continue
            if sheet == 'Historicals' and isinstance(label, float) and 20000 < label < 80000:
                month = _excel_month(label)
                for c, kind in (('E', 'rf'), ('F', 'erp')):
                    v = cells.get((r, c))
                    if isinstance(v, float) and month:
                        pool.add(v, 'pct', subject=None, noun='Treasury rate' if kind == 'rf' else 'equity risk premium',
                                 tokens={month.lower()}, origin=f'workbook {sheet} {month}', rate=kind)
                continue
            if not isinstance(label, str):
                continue
            case = re.match(r'^Case (\d+)\.\s+(.*)$', label)
            if sheet == 'Cases' and case:
                case_number, case_label = int(case.group(1)), case.group(2)
                continue
            if unit_cell not in _SHEET_UNITS:
                if label and not any(isinstance(cells.get((r, c)), float) for c in _COLUMNS):
                    section = label
                    alt_rows = 0 if re.match(r'^Alternative\b', label, re.I) else None
                continue
            unit, scale = _SHEET_UNITS[unit_cell]
            text = label
            scenario, subject, tokens = None, pool.company, frozenset()
            head = re.match(r'^(Pessimistic|Base|Optimistic|In use)(?::\s*|$)(.*)$', text)
            if head:
                scenario = {'Pessimistic': 'bear', 'Base': 'base', 'Optimistic': 'bull'}.get(head.group(1))
                text = head.group(2) or section
                if head.group(1) == 'In use':
                    scenario = 'base'
            seg = re.match(r"^(?:Run's base-year revenue:\s*)?([^:,]+?)(?:,\s*|:\s+)(.+)$", text)
            if seg and sheet in ('Historicals', 'Inputs') and _norm(seg.group(1)) not in ('revenue', 'operating income', 'gross margin'):
                name = seg.group(1).strip()
                if _norm(name) in pool.subjects:
                    subject = name
            if text.startswith("Run's base-year revenue:"):
                subject, text = text.split(':', 1)[1].strip(), 'revenue'
            noun = (section + ' ' + text) if (head or re.match(r'^(?:\d+ years? earlier|Latest fiscal year)$', label)) else text
            year_of_row = None
            ago = re.match(r'^(\d+) years? earlier$', label)
            if sheet == 'Peers' and (ago or label == 'Latest fiscal year') and base_fy:
                year_of_row = base_fy - (int(ago.group(1)) if ago else 0)
            elif sheet == 'Peers' and section == 'Latest fiscal year' and base_fy:
                year_of_row = base_fy                  # the rows under the "Latest fiscal year" heading are that year's
            if sheet == 'Cases':
                if case_number == 0:
                    continue
                if case_number > 3 and text.strip().lower() not in CASE_SCALARS:
                    continue
                if case_number <= 3:
                    scenario = scenario_of(case_label) or scenario
                else:
                    tokens = (case_tokens(case_label) | distinct_words(case_label)) or frozenset({'#case %d' % case_number})
            if sheet != 'Cases' and section and re.search(r'\d|points?|month|median|highest|lowest', section, re.I) and \
                    not re.match(r'^(?:Revenue growth|EBIT margin|Sales per|R&D share|Tax and the rules|The run\'s)', section):
                tokens = case_tokens(section) or frozenset({'#' + section})
            elif sheet == 'Inputs' and not head and (alt_rows is not None or re.match(r'^Alternative\b', label, re.I)):
                # A forecast path of an alternative case (a section headed "Alternative: ..."): its rows are that case's, never the
                # base, pessimistic or optimistic case's, so a sentence that names one of those cases cannot quote them.
                scenario = 'alt'
            if unit == 'usd_ps' and label.strip().lower() not in ('value per share', 'market price') and not tokens:
                tokens = distinct_words(label) or frozenset({'#' + label})     # a per-share line other than the value
            rate = rate_kind(label)
            # A row with a scalar in column E and fewer than three year columns is a setting (a bound, a search end) and no series:
            # the copies of its value under a year's column are no fact of that year.
            series = sum(1 for c in _COLUMNS if c in col_year and isinstance(cells.get((r, c)), float))
            scalar_row = sheet == 'Inputs' and isinstance(cells.get((r, 'E')), float) and series < 3
            for c in _COLUMNS:
                v = cells.get((r, c))
                if not isinstance(v, float):
                    continue
                years = {col_year[c]} if (c in col_year and not (scalar_row and c != 'F')) else ({year_of_row} if year_of_row else set())
                if sheet == 'Cases' and forecast_last and re.search(r'\b(?:year[- ]ten|last forecast year)\b', label, re.I):
                    years = {forecast_last}
                subj = col_subject.get(c, subject) if sheet == 'Peers' else subject
                if sheet == 'Peers' and isinstance(subj, str) and subj.startswith('Median'):
                    subj = 'Median, rivals'
                toks = col_tokens.get(c, tokens) if sheet == 'WACC' else tokens
                pool.add(v * scale, unit, subject=subj, years=years, noun=noun, scenario=scenario, tokens=toks,
                         origin=f'workbook {sheet} {label[:50]}', rate=rate if unit == 'pct' else None, inherit=(sheet == 'DCF'))
                if unit == 'x' and re.search(r'beta', label, re.I):
                    pool.add(v, 'number', subject=subj, noun=noun, tokens=toks, origin=f'workbook {sheet} {label[:50]}')
            if alt_rows is not None and re.match(r'^Alternative\b', label, re.I):
                alt_rows += 1
                if alt_rows >= 2:           # the block ends with its two own rows (the growth path and the margin path)
                    alt_rows = None
    if keys:
        for name, value in zip(keys.get('cases') or [], keys.get('engine') or []):
            if isinstance(value, (int, float)):
                scenario = scenario_of(name) if re.fullmatch(r'\s*(?:base|pessimistic|optimistic) scenario\s*', name, re.I) else None
                tokens = frozenset() if scenario else ((case_tokens(name) | distinct_words(name)) or frozenset({'#' + name}))
                pool.add(value, 'usd_ps', subject=pool.company, noun='value per share', scenario=scenario, tokens=tokens,
                         origin=f'case {name[:70]}')


_BRIEF = (('per_share_value', 'usd_ps', 'value per share'), ('enterprise_value', 'usd', 'enterprise value'),
          ('equity_value', 'usd', 'equity value'), ('net_debt', 'usd', 'net debt'), ('diluted_shares', 'count', 'diluted shares'),
          ('pv_forecast_fcff', 'usd', 'present value of the forecast cash flow'), ('pv_terminal_value', 'usd', 'present value of the terminal value'),
          ('terminal_value_fraction', 'pct', 'share of value after the forecast'), ('initial_rate', 'pct', 'discount rate'),
          ('terminal_rate', 'pct', 'terminal discount rate'), ('terminal_growth', 'pct', 'growth after the forecast'),
          ('terminal_roic_applied', 'pct', 'return on new capital after the forecast'), ('value_to_price', 'number', 'value to price'))


def add_valuation(pool, valuation, base_fy=None):
    v = valuation or {}
    price = v.get('market_price')
    pool.add(price, 'usd_ps', subject=pool.company, noun='share price', origin='valuation market price')
    for name, scenario in (v.get('scenarios') or {}).items():
        if not isinstance(scenario, dict):
            continue
        key = {'bear': 'bear', 'base': 'base', 'bull': 'bull'}.get(name)
        for field, unit, noun in _BRIEF:
            value = scenario.get(field)
            rate = {'initial_rate': 'wacc', 'terminal_rate': 'wacc', 'terminal_growth': 'g'}.get(field)
            pool.add(value, unit, subject=pool.company, noun=noun, scenario=key, origin=f'valuation {name} {field}', rate=rate)
            if field == 'value_to_price':
                pool.add(value, 'pct', subject=pool.company, noun=noun, scenario=key, origin=f'valuation {name} {field}')
                pool.add(value, 'x', subject=pool.company, noun=noun, scenario=key, origin=f'valuation {name} {field}')
        pool.add(scenario.get('explicit_forecast_years'), 'years', origin='valuation forecast years')
        pool.add(scenario.get('explicit_forecast_years'), 'count', origin='valuation forecast years')
    for row in (v.get('convention_panel') or {}).get('rows') or []:
        if isinstance(row, dict):
            label = str(row.get('label') or row.get('name') or '')
            tokens = (case_tokens(label) | distinct_words(label)) or frozenset({'#' + label})
            pool.add(row.get('per_share_value'), 'usd_ps', subject=pool.company, noun='value per share ' + label, tokens=tokens,
                     origin=f'valuation convention {label[:60]}')
            pool.add(row.get('dollar_delta'), 'usd_ps', subject=pool.company, noun='value per share ' + label, tokens=tokens,
                     origin=f'valuation convention {label[:60]}')
    for name, row in (v.get('counterfactuals') or {}).items():
        if isinstance(row, dict):
            label = str(row.get('label') or name)
            tokens = (case_tokens(label) | distinct_words(label)) or frozenset({'#' + label})
            pool.add(row.get('per_share_value'), 'usd_ps', subject=pool.company, noun='value per share ' + label, tokens=tokens,
                     origin=f'valuation counterfactual {label[:60]}')


def add_peers(pool, peers_doc, base_fy=None, name_of=None):
    """The multiples and headline figures of the company and each peer, as the peer comparison computed them.

    A peer's figure belongs to the peer, under the name the report calls it (``name_of(ticker)``, as the report's own peer
    names do); the SEC's issuer string is a second name for the same peer, never the only one. A peer whose name the pool
    cannot resolve owns its figures under an unresolved subject, which no sentence names: never the company's.
    """
    for company in (peers_doc or {}).get('companies') or []:
        if not isinstance(company, dict) or company.get('status') != 'included':
            continue
        if company.get('role') == 'subject':
            subject = pool.company
        else:
            ticker = company.get('ticker')
            own = name_of(ticker) if callable(name_of) and ticker else None
            issuer = company.get('issuer')
            subject = own or issuer or ticker
            if own and issuer:
                pool.alias(issuer, own)             # the SEC's string is a second name for the same peer
            elif subject:
                words = _norm(subject).split()
                known = pool.subjects.get(_norm(subject)) or (pool.subjects.get(words[0]) if words else None)
                if known and known != pool.company:
                    subject = known                 # the issuer string names a peer the pool already knows
                else:
                    pool.alias(subject)
            if subject and not str(subject).startswith(UNRESOLVED):
                pool.peer_names.add(pool.subject_of(subject)[0] or subject)
        for name, item in (company.get('multiples') or {}).items():
            if isinstance(item, dict):
                noun = {'price_to_earnings': 'share price over earnings P/E multiple',
                        'ev_to_operating_income': 'enterprise value over operating profit multiple',
                        'ev_to_operating_income_before_one_time_items':
                            'enterprise value over operating profit multiple before one-time items'}.get(name, name.replace('_', ' '))
                pool.add(item.get('value'), 'x', subject=subject, years={base_fy} if base_fy else (), noun=noun,
                         origin=f'peers {company.get("ticker")} {name}')
                if name == 'price_to_earnings' or 'ev' in name:
                    pool.add(item.get('numerator'), 'usd', subject=subject, noun='market value enterprise value',
                             origin=f'peers {company.get("ticker")} {name}')


__all__ = ['Pool', 'Entry', 'Figure', 'figures', 'split_sentences', 'trace_text', 'rate_problems', 'years_of',
           'label_years', 'case_tokens', 'scenario_of', 'rate_kind', 'metric_words', 'NUMBER_IN_WORDS', 'add_record',
           'add_workbook', 'add_valuation', 'add_peers']

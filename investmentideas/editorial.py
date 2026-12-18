"""Cold-read the decision and argument separately from the technical evidence.

No network access here. Questions are compatible with jev_review's public-only
transport. A classifier can locate a weak passage, never certify good writing.
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter

GUIDE = """Write for an owner reading the first page once. Lead with a concrete event, the company's
economics and your judgment. Use the company's name. Say who buys what, how often, who pays for
the next sale and why that changes cash per share. Give one governing case and horizon. Grant the
strongest objection before explaining where you differ. Keep estimates sensibly rounded without
erasing meaningful differences. Put diagnostic cases and exact calculations in exhibits. Distinguish
a failed forecast from a change in value or price discipline. Never describe writing, research
steps or saved files. Each sentence should add evidence, an inference, a limit or a consequence.
Prefer a plain verb and a named actor to a compressed label. Vary the shape of the argument.
Do not manufacture transitions, repeat the thesis as a conclusion or issue instructions to nobody."""

_CHECKS = (
    ('decision', 'What conclusion can the reader take away after one reading?',
     'One clearly identified operating view, price comparison, time horizon and reason for the gap.',
     'The reader must choose among several unranked forecasts or prices.'),
    ('specific', 'Could a different issuer replace the name without changing the argument?',
     'A named participant, actual product or service and concrete buying decision explain the result.',
     'Abstract claims about a moat, growth or execution could apply to almost anyone.'),
    ('cause', 'Does the author show how the observation changes money earned or spent?',
     'Trace the economic mechanism and identify the key uncertainty or competing explanation.',
     'Two numbers are juxtaposed as proof of cause or the mechanism hides behind a label.'),
    ('voice', 'Does one accountable investor make and defend the judgment?',
     'Dated facts, attributed claims and the author’s own inferences are distinguishable.',
     'A generic research checklist, advice to management, or commentary on the writing process.'),
    ('clarity', 'Can a generalist follow the discussion without decoding a string of labels?',
     'Acronyms, paired figures, periods and comparisons are clear on first use.',
     'Noun piles, unexplained jargon, dangling references or false precision obscure the argument.'),
    ('pace', 'Does the structure help an owner follow the argument?',
     'Each passage adds a distinct fact, inference, consequence or material qualification.',
     'Formulaic openings, repeated signposts, empty contrasts or summary sentences restate the point.'),
    ('falsifier', 'Can a reader distinguish a missed forecast from a changed investment view?',
     'A public observation could disprove a claim. The consequence for the decision is clear.',
     'A list of items to watch leaves the investor to guess what would matter.'),
)
QUESTIONS = [dict(id='voice_'+key, domain='editorial', question=q, trap=trap, **{'pass':test})
             for key,q,test,trap in _CHECKS]

_OPENING_CHECKS = (
    ('return', 'What annual return does the model imply at the quote, and what would the next buyer need to pay?',
     'Identify the holding period, annual return and exit multiple or other sale assumption for the chosen case. '
     'Any alternative returns in the text or tables are clearly distinguished.',
     'A favorable resale case or an exhibit for another forecast reads like the central expectation.'),
    ('price', 'Does the author give a price for action or explicitly withhold it, and why?',
     'On hold, identify the reason and give no trading threshold. Otherwise distinguish the quote, value and reconsideration price, including any allowance '
     'for error. The prose explains which price governs when a table shows other entry prices.',
     'A withheld price leaks through the prose, or the reader might mistake estimated value for a trading threshold.'),
    ('challenge', 'What is the strongest reason the price might be right, and would it change the conclusion?',
     'Identify a contrary fact and its consequence for growth, risk, reinvestment or return. '
     'Separate competing explanations from assumptions changed one at a time.',
     'A list of sensitivities leaves the reader to assemble a case or implies that the quote has only one explanation.'),
    ('economics', 'Why does the next sale change what an owner can earn?',
     'A concrete example connects a customer decision to the extra revenue, cost or investment that matters '
     'for the judgment. The author distinguishes estimates from observed results.',
     'A statistic or a general claim about growth substitutes for the link between demand and profit.'),
)
OPENING_QUESTIONS = [dict(id='opening_'+key, domain='opening', question=q, trap=trap, **{'pass':test})
                     for key,q,test,trap in _OPENING_CHECKS]

# Generated by initiation._opening. The three dates belong to the quote strip, outside the prose.
_QUOTE_STRIP = re.compile(r'.+ · \w+ [\d,.]+ on \d{4}-\d{2}-\d{2} · DCF as of \d{4}-\d{2}-\d{2}'
                          r' · Model dated \d{4}-\d{2}-\d{2}')


def argument(body):
    """Keep the original offsets, including the cover. Never clip a passage to fit."""
    def blank(match):
        return re.sub(r'[^\r\n]', ' ', match.group())
    body = re.sub(r'<!--[\s\S]*?(?:-->|\Z)|^ {0,3}\[[^\]\n]+\]:[^\n]*', blank, body, flags=re.M)
    split = re.search(r'^## (?:Evidence|Supporting studies)\s*$', body, flags=re.M)
    if not split:
        split = re.search(r'^## (?:Appendix\b.*|What the price requires|From cash flow to value|'
                          r'Executable valuation|Source register|Sources|Notes|Review(?: status)?)\s*$', body, flags=re.M|re.I)
    return body[:split.start() if split else None].rstrip()


def review(body):
    lead = argument(body)
    warnings = []
    phrases = Counter()
    starts = Counter()
    words = 0
    for match in re.finditer(r'(?ms)^\S.*?(?=\n\s*\n|\Z)', lead):
        line = match.group().strip()
        if line.startswith(('|','#','>','[','**Research draft')) or _QUOTE_STRIP.fullmatch(line):
            continue
        clean = re.sub(r'\[S\d+(?:#[^]]+)?\]|https?://\S+', '', line)
        clean = re.sub(r'(?<!\w)[*_]{1,2}|[*_]{1,2}(?!\w)', '', clean)
        tokens = re.findall(r"[\w’']+", clean.casefold())
        words += len(tokens)
        sentences = re.split(r'(?<=[.!?])\s+',clean)
        opening = re.findall(r"[\w’']+", sentences[0].casefold())
        if opening:
            starts[' '.join(opening[:4])] += 1
        def flag(problem):
            warnings.append(dict(line=lead.count('\n',0,match.start())+1,
                                 passage=line[:170], problem=problem))
        for label,pattern in (
            ('Process language', r'\b(?:saved (?:model|forecast|case|plan)|archived case|this (?:section|page) (?:examines|will)|in this memo|as (?:noted|discussed) above)\b'),
            ('Generic introduction', r'^(?:it (?:is|’s) (?:worth|important)|the (?:real|key) question is|in today.s|at the end of the day)\b'),
            ('Instruction in place of a conclusion',r'^(?:check|consider|ask|monitor|watch|look at|compare|track)\b'),
            ('Vague effect', r'\b(?:unlock(?:ing|s)? value|navigat\w+ (?:the |a )?landscape|robust execution|well.positioned to capitalize|compelling value proposition)\b'),
        ):
            if re.search(pattern,clean,re.I):
                flag(label)
        for sentence in sentences:
            key = ' '.join(sentence.casefold().split())
            if len(key.split()) >= 8:
                phrases[key] += 1
                if phrases[key] == 2:
                    flag('Repeated sentence')
            if len(sentence.split())>40:
                flag('More than 40 words in one sentence')
            if len(re.findall(r'(?<!\w)\d+(?:[.,]\d+)*',sentence))>4:
                flag('Check whether the reader needs all these figures at once')
    return dict(words=words, over_target=words>2200, scope='decision and argument',
                warnings=warnings,repeated_openings=[key for key,n in starts.items() if n>=3],
                sha256=hashlib.sha256(lead.encode()).hexdigest())


def preview(body, snapshot):
    from . import jev_review
    lead = argument(body)
    # The print edition puts all material before the first chapter on the cover
    # and decision page, including the comparison and shareholder return tables.
    # Native and older public editions put the decision under a separate
    # heading. The metadata strip alone is not a decision packet.
    headings = list(re.finditer(r'^ {0,3}##[ \t]+(.+)$', lead, flags=re.M))
    if headings and re.match(r'^(?:summary|executive (?:valuation )?(?:view|summary)|'
                             r'1\. conclusion and the gap to price)\b', headings[0][1], flags=re.I):
        headings = headings[1:]
    opening = lead[:headings[0].start() if headings else None].rstrip()
    return jev_review.preview_readings([(opening, OPENING_QUESTIONS), (lead, QUESTIONS)], snapshot)

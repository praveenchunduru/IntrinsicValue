"""Find competitor research leads in dated local text or named SEC filings.

Pass --manifest for offline use. Only --sec TICKER permits network access.
The output is an unverified reading list. Never pass it directly to --sources.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re

from . import competition_sources, core, credit_archive, quality, research, sec_directory
from .sec_http import SECContactRequired, user_agent


_TOPICS = {
    'capacity': r'interconnect(?:ion|ed)|power (?:supply|agreements?|capacity|constraints?)|'
                r'energiz\w+|commissioning|nameplate|bottlenecks?|available capacity|'
                r'capacity (?:utilization|constraints?|shortage|expansion)|lead times?|'
                r'qualified (?:labor|personnel)|labor shortages?|customer acceptance|grid connection',
    'regulation': r'permits?|operating licen[cs]es?|regulatory (?:approval|change|action|risk)s?|'
                  r'proposed rules?|injunctions?|tariffs?|import duties|price caps?|'
                  r'export controls?|moratori(?:um|a)|consent (?:decrees?|orders?)|compliance costs?',
    'ai': r'AI|GenAI|agentic|artificial intelligence|machine learning|LLMs?|AI[- ]powered|'
          r'large language models?|voice agents?|copilots?|autonomous agents?',
    'adjacent': r'bundl(?:e[ds]?|ing)|vertically integrat\w*|vertical integration|native (?:service|offering|'
                r'integration|product)s?|first[- ]party|hyperscalers?|marketplaces?|direct[- ]to[- ]consumer|'
                r'private[- ]label|embed(?:ded|ding) (?:payments?|finance|software|AI|services?|agents?|into)|'
                r'interoperab\w*|integrat(?:ed|ion) (?:with|into)',
    'bargaining': r'rebates?|(?:volume|trade|price|customer|supplier|quantity) discounts?|discounts? to customers|'
                  r'slotting fees?|payment terms|bargaining power|negotiating power|'
                  r'purchasing power|pricing pressure|exclusivity|exclusive (?:to|distribution|access|agreement|'
                  r'brand|contract|supply|right)s?|price concessions?|switching costs?|'
                  r'minimum (?:purchases?|volumes?|commitments?)|price increases?',
    'concentration': r'concentrat(?:ion|ed)|fragmented|market share|single[- ]source|sole[- ]source|'
                     r'(?:dominant|largest|major|single|sole|top \d+|principal) (?:customer|supplier|vendor|'
                     r'foundr(?:y|ies)|retailer|distributor)s?|qualified (?:suppliers?|sources?)',
    'entry': r'start[- ]?ups?|new entrants?|emerging competitors?|venture[- ]backed|seed round|'
             r'series [A-H] (?:financing|funding|round)|enter(?:ed|ing) (?:the |new )?markets?|'
             r'expan(?:sion|ded) into|new (?:markets?|geograph\w*|territor\w*)',
    'substitution': r'in[- ]house|insourc\w*|self[- ](?:managed|hosted|service)|open[- ]source|'
                    r'disintermediat\w*|bypass\w*|substitut(?:es?|ion)(?! for,? (?:GAAP|financial|measures))|'
                    r'replaced? (?:incumbent|existing|vendor|supplier|provider)s?|migrat(?:ion|ed)',
}
_HIT = re.compile(r'\b(?:' + '|'.join(f'(?P<{k}>{v})' for k,v in _TOPICS.items()) + r')\b', re.I)
_CUES = {
    'action': r'launch(?:ed)?|introduc(?:ed|ing)|acquired|shipped|deployed|announced|opened|'
              r'generally available|rolled out|partnered|signed|adopted|increased|reduced',
    'prospective': r'plan(?:s|ned)?|expect(?:s|ed)?|preview|pilot|beta|intend(?:s|ed)?|may|could|will',
    'contrary': r'withdrawn|withdrew|terminated|abandoned|declined|delayed|discontinued|exited|'
                r'cancel(?:l?ed)?|suspended|shut down|failed|no longer|not',
}
_CUES = {key: re.compile(r'\b(?:' + pattern + r')\b',re.I) for key,pattern in _CUES.items()}
_BLOCKED = re.compile(r'(?i)\x00|<html\b|<(?:ix|xbrli):|<script|sk-or-|github_pat_|PRIVATE KEY|'
                      r'authorization:\s*bearer|(?:api[_-]?key|password|access_token)\s*[:=]')
_ERRORS = (ValueError, TypeError, KeyError, OSError, RuntimeError, AttributeError, IndexError)


def windows(text):
    """Pick a passage and a potential counterexample per topic, preserving offsets."""
    if (not isinstance(text,str) or not text.strip() or len(text.encode()) > research.MAX_DOCUMENT_BYTES
            or _BLOCKED.search(text)):
        raise ValueError('Provide bounded public text without markup or credentials')
    best = {}
    offset = 0
    while True:
        hit = _HIT.search(text,offset)
        if not hit:
            break
        start = max(0,hit.start()-130)
        stop = min(len(text),start+360)
        excerpt = text[start:stop]
        cues = [name for name,pattern in _CUES.items() if pattern.search(excerpt)]
        # Retrieval order only. A cue can refer to a different actor or sentence.
        score = ('action' in cues, bool(re.search(r'\d[%\d]|[$£€]\d',excerpt)), -hit.start())
        topics = sorted({m.lastgroup for m in _HIT.finditer(text,start,stop)})
        for topic in topics:
            key = (topic, 'contrary' in cues)
            if key not in best or score > best[key][0]:
                best[key] = score, dict(start_char=start,end_char=stop,text=excerpt,cues=cues,topics=topics)
        if stop==len(text):
            break
        # Bound work even on very dense hits. Keep overlap for phrases split by the edge.
        offset = stop-48
    selected = {row['start_char']:row for _,row in best.values()}
    return [selected[start] for start in sorted(selected)]


def _record(actor, stamp, title, url, text, **metadata):
    return dict(actor=actor,date=stamp,title=title,url=url,leads=windows(text),
                text_sha256=sha256(text.encode()).hexdigest(),**metadata)


def _local(path, cutoff, gaps):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>100_000:
        raise ValueError('Invalid local manifest')
    rows = quality.parse_json(path.read_text(encoding='utf-8-sig'))
    if not isinstance(rows,list) or not 1 <= len(rows) <= 20:
        raise ValueError('Supply 1–20 documents')
    for n,row in enumerate(rows,1):
        sizes = dict(actor=90,date=10,title=250,url=1400,file=255)
        if (not isinstance(row,dict) or row.keys() != sizes.keys() or
                any(not isinstance(row[k],str) or not row[k].isprintable() or row[k].strip()!=row[k]
                    or not 1 <= len(row[k]) <= limit or _BLOCKED.search(row[k]) for k,limit in sizes.items())
                or not competition_sources._safe_url(row['url'])):
            raise ValueError('Invalid local disclosure row')
        if credit_archive._day(row['date']) > cutoff:
            gaps.append(f'Local row {n} was published after the cutoff')
            continue
        name = row['file']
        file = path.parent/name
        if ('/' in name or '\\' in name or ':' in name or file.suffix.lower()!='.txt' or
                file.is_symlink() or not file.is_file() or file.stat().st_size > research.MAX_DOCUMENT_BYTES):
            raise ValueError('Use ordinary local .txt files beside the manifest')
        yield _record(row['actor'],row['date'],row['title'],row['url'],
                      file.read_text(encoding='utf-8-sig'),origin='local')


def _filings(ticker, directory, cutoff, gaps):
    matches = [r for r in directory.values() if r['ticker'].upper().replace('.','-')==ticker]
    if len(matches)!=1:
        raise ValueError('Missing or ambiguous SEC ticker')
    cik = matches[0]['cik_str']
    response = core.request_json(f'https://data.sec.gov/submissions/CIK{cik:010d}.json')
    symbols = response.get('tickers')
    if (str(response.get('cik','')).lstrip('0')!=str(cik) or not isinstance(symbols,list)
            or ticker not in {v.upper().replace('.','-') for v in symbols}):
        raise ValueError('Missing or mismatched SEC submissions identity')
    notices = []
    recent = response['filings']['recent']
    if not isinstance(recent.get('form'),list):
        raise ValueError('Invalid SEC submissions')
    # Keep column positions while excluding debt and proxy selection notices.
    forms = {'10-K','10-Q','20-F','40-F','10-K/A','10-Q/A','20-F/A','40-F/A'}
    periodic = dict(recent,form=[form if form in forms else '' for form in recent['form']])
    for row in credit_archive._select(periodic,cutoff,True,notices):
        form = row['form']
        if form not in ('10-K','10-Q'):
            if form in ('20-F','40-F'):
                notices.append(f'{form} outside the 10-K/10-Q scope. Review foreign reports separately.')
            continue
        label = f"{ticker} {form} {row['accession']}"
        try:
            url,_,text = credit_archive._document(cik,row,[],notices)
            yield _record(ticker,str(row['date']),label,url,text,origin='SEC',cik=cik,
                          accession=row['accession'],form=form,period_ended=str(row['period']))
        except _ERRORS as exc:
            gaps.append(f'{label} unavailable ({type(exc).__name__})')
    gaps.extend(f'{ticker} {note}' for note in notices)


def collect(*, as_of, manifest=None, sec=()):
    """Search public text with a publication cutoff. Network access requires named symbols."""
    cutoff = credit_archive._day(as_of)
    if cutoff > datetime.now(timezone.utc).date() or (manifest is None and not sec):
        raise ValueError('Supply a nonfuture cutoff and at least one input')
    if not isinstance(sec,(list,tuple)) or len(sec)>4:
        raise ValueError('Specify at most four SEC tickers')
    tickers = list(dict.fromkeys(core.symbol(value) for value in sec))
    gaps = []
    documents = list(_local(Path(manifest),cutoff,gaps)) if manifest is not None else []
    report = dict(status='unverified_leads',as_of=as_of,sec_tickers=tickers,documents=documents,gaps=gaps,
                  scope='Keyword screen only. Check the original for attribution, timing, adoption and economics. '
                        'No matches cannot establish the absence of a threat.')
    if tickers:
        user_agent(sec_directory.DIRECTORY_URL)
        directory,fallback = sec_directory.load_directory(core.request_json)
        if fallback:
            report['directory_snapshot'] = sec_directory.snapshot_metadata()
            gaps.append('Used the dated bundled SEC directory. Check ticker history independently.')
        for ticker in tickers:
            before = len(documents)
            try:
                documents.extend(_filings(ticker,directory,cutoff,gaps))
            except _ERRORS as exc:
                gaps.append(f'{ticker} SEC lookup or identity check failed ({type(exc).__name__})')
            if len(documents)==before:
                gaps.append(f'{ticker} no eligible 10-K or 10-Q retrieved')
    seen = set()
    for i,doc in enumerate(documents,1):
        if doc['text_sha256'] in seen:
            gaps.append(f'Document {i} duplicates an earlier text. Check attribution.')
        seen.add(doc['text_sha256'])
        if not doc['leads']:
            gaps.append(f'Document {i} has no keyword matches')
    topics = {topic for doc in documents for lead in doc['leads'] for topic in lead['topics']}
    report['unmatched_topics'] = sorted(_TOPICS.keys()-topics)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument('--as-of', required=True, help='Publication cutoff YYYY-MM-DD')
    parser.add_argument('--manifest',type=Path,help='Local public text manifest')
    parser.add_argument('--sec',action='append',default=[],metavar='TICKER',
                        help='Opt into SEC 10-K/10-Q retrieval, up to four named tickers')
    args = parser.parse_args(argv)
    try:
        result = collect(as_of=args.as_of,manifest=args.manifest,sec=args.sec)
    except SECContactRequired:
        parser.error('Set SEC_CONTACT_EMAIL privately before using --sec')
    except _ERRORS as exc:
        parser.error(f'Check cutoff, public text manifest, tickers and SEC access ({type(exc).__name__})')
    print(json.dumps(result,indent=2))
    return 0 if any(doc['leads'] for doc in result['documents']) else 2


if __name__=='__main__':
    raise SystemExit(main())

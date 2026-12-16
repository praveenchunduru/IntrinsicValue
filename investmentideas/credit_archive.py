"""Collect dated public disclosures for --sources without a model request.

python -m investmentideas.credit_archive TICKER --out NEW_DIRECTORY [--manifest events.json]

The native runner already retrieves the latest annual and quarterly filings.
Add --include-current for their credit and supply excerpts too. Use --include-events
to screen named investor-day and conference exhibits on recent 8-Ks. The optional
manifest is a JSON list with title, category, published_on, url, file and
source_tier. Each file is public UTF-8 .txt under the manifest directory.
Use agency_primary or regulator_primary for rating_action. Other disclosures
such as investor_day and conference accept issuer_primary or regulator_primary. For example,
[{"title":"Investor day","category":"investor_day","published_on":"2025-06-02",
"url":"https://issuer.example/day","file":"day.txt","source_tier":"issuer_primary"}]
Use --local-only to read only that list. Manifest links are never fetched.
Inspect coverage.json and the extracted text before using sources.json.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from . import core, credit_files, research, sec_directory
from .sec_http import SECContactRequired, user_agent

MAX_RECORDS = 19
MAX_BYTES = 3_000_000
_ANNUAL = ('10-K', '20-F', '40-F')
_FORMS = (*_ANNUAL, '10-Q', 'FWP', '424B5', 'DEF 14A', '8-K')
_ERRORS = (TypeError, KeyError, ValueError, OSError, RuntimeError)
_DEBT = re.compile(r'(?i)\b(?:senior|subordinated|secured|unsecured|convertible|floating.rate|fixed.rate) '
                   r'(?:[\w-]+ ){0,3}(?:notes?|bonds?|debentures?)\b|\b(?:notes?|debentures?) due 20\d\d\b')
_AGREEMENT = re.compile(r'(?i)\b(?:credit (?:agreement|facility)|loan agreement|revolving facility)\b')
_DAY = re.compile(r'(?i)\b(?:investors?|analysts?|capital markets?)[\s-]+day\b')
_CONFERENCE = re.compile(r'(?i)\bconference\b(?![\s-]+calls?\b)')
_MATERIAL = re.compile(r'(?i)\b(?:presentations?|slides?|slide deck|transcript)\b')
_ANNOUNCEMENT = re.compile(r'(?i)\b(?:press release|news release|media advisory|save the date|'
                           r'announcement|invitation|(?:will|to) (?:present at|host|participate in|attend|'
                           r'speak at|be held|be presenting|be available)|'
                           r'announc(?:es?|ed|ing).{0,100}(?:participation|investor day|analyst day|conference))\b')
_EVENT_SCOPE = ('Screen the latest eight 8-Ks with Item 7.01 or 8.01 within 548 days. '
                'Only named EX-99 presentations and transcripts linked from the filing are eligible. '
                'Check up to twelve matching rows and two exhibits per filing, eight exhibit requests overall. '
                'Text only, no OCR or PDF. Inspect the originals for charts and omissions. '
                'Dates refer to filings. An issuer claim or target needs subsequent verification.')
_TOPICS = {
    'ratings': r'expected ratings|credit ratings?|ratings? (?:outlook|action)|\b(?:baa|bbb)[123+-]?\b|'
               r'outlook (?:is|to) |moody.s|fitch ratings|standard . poor',
    'facility': r'leverage ratio|fixed.charge coverage|borrowing base|availability under|unused commitment',
    'pricing': r'benchmark treasury|pricing term sheet|basis points|(?:notes?|bonds?) due 20\d\d',
    'sourcing': r'(?:largest|single|sole|critical|major|key) (?:vendor|supplier|source)|supplier concentration|'
                r'qualif\w{0,20}.{0,35}(?:alternative|supplier|source)|supplier.{0,50}%|capacity reservation|lead times?|'
                r'single.source|sole.source|foundr(?:y|ies)|advanced packaging|high.bandwidth memory',
    'commitments': r'purchase obligation|purchase commitment|minimum volume|remaining performance obligations?|'
                   r'take.or.pay|contract manufacturers?|cancell?able (?:orders?|agreements?)',
    'financing': r'supplier financ|supply.chain financ|private credit|securitiz|reverse factor|commercial paper|'
                 r'payment.in.kind|unitranche|warehouse facility|receivables financing|direct lending',
    'incentives': r'performance (?:metrics|targets)|incentive compensation|clawback|pay versus performance',
}
_ORDER = {
    'bond_terms': ('ratings','spread','pricing'), 'bond_prospectus': ('proceeds','pricing','facility'),
    'rating_action': ('ratings','facility'), 'credit_agreement': ('facility','pricing'),
    'proxy': ('incentives',), 'quarterly': ('financing','facility','commitments','sourcing'),
    'annual': ('sourcing','commitments','facility','financing'),
    'investor_day': ('targets','sourcing','commitments'), 'conference': ('targets','sourcing','commitments'),
}
_SPECIFIC = {'spread': r'spread to (?:benchmark|treasury)|yield to maturity',
             'targets': r'long.term (?:targets?|outlook|goals?)|target(?:ing)?|CAGR|guidance|capital allocation',
             'proceeds': r'use of proceeds\s+we|net proceeds.{0,120}(?:repay|redeem|commercial paper)'}


def _day(value):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError('Use date format YYYY-MM-DD')
    return parsed


def _excerpts(text, category):
    """Select at most three non-overlapping passages with exact character offsets."""
    windows = []
    for key in dict.fromkeys((*_ORDER.get(category, ()), *_TOPICS)):
        best = None
        for m in re.finditer((_SPECIFIC.get(key) or _TOPICS[key]), text, re.I):
            lo = max(m.start()-115, 0)
            hi = min(len(text), lo+595)
            for x in windows:
                if x['end_char'] <= m.start():
                    lo = max(lo,x['end_char'])
                elif x['start_char'] >= m.end():
                    hi = min(hi,x['start_char'])
                else:
                    hi = lo
                    break
            if hi <= lo:
                continue
            rank = (bool(re.search(r'[%$€]|\d+\.\d+|\b(?:stable|negative|positive)\b',text[lo:hi],re.I)), -lo)
            if best is None or rank > best[0]:
                best = rank, dict(label=key, start_char=lo, end_char=hi, text=text[lo:hi])
            if rank[0]:
                break
        if best:
            windows.append(best[1])
        if len(windows) == 3:
            break
    return windows or [dict(label='opening', start_char=0, end_char=min(550,len(text)), text=text[:550])]


def _source(title, url, text, category, stamp, tier, **metadata):
    if (not text.strip() or '\0' in text or len(text.encode()) > research.MAX_DOCUMENT_BYTES
            or re.search(r'(?i)<(?:ix|xbrli):|<html\b|BEGIN (?:RSA |EC )?PRIVATE KEY|sk-or-[a-z0-9_-]{10,}',text)):
        raise ValueError('Provide plain public text without credentials or embedded filing markup')
    # No imported fact table, model fields, raw XBRL or primary input overrides.
    data = dict(coverage_type=category, published_on=stamp, text_sha256=hashlib.sha256(text.encode()).hexdigest(),
                excerpts=_excerpts(text,category), **metadata)
    kind={'regulatory_primary':'filing_supplement','agency_primary':'rating_action',
          'regulator_primary':'regulator_notice','issuer_primary':'issuer_event'}[tier]
    return dict(title=title, url=url, kind=kind,
                source_tier=tier, archive_extension='.txt', raw_document=text, data=data)


def _manifest(path, cutoff, gaps):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 200_000:
        raise ValueError('Invalid credit manifest')
    root = path.resolve().parent
    records = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(records,list) or len(records)>MAX_RECORDS:
        raise ValueError('The manifest must list at most 19 records')
    for n,record in enumerate(records,1):
        fields = ('title','category','published_on','url','file','source_tier')
        if (not isinstance(record,dict) or not all(isinstance(record.get(k),str) and
                0 < len(record[k].strip()) <= 1500 and not re.search(r'[\x00-\x1f]', record[k]) for k in fields)):
            raise ValueError('Invalid manifest row '+str(n))
        title,category,stamp,url,name,tier = (record[k] for k in fields)
        parsed = urlsplit(url)
        if (category not in credit_files.CATEGORIES or tier not in ('issuer_primary','agency_primary','regulator_primary')
                or (category=='rating_action' and tier=='issuer_primary')
                or (category!='rating_action' and tier=='agency_primary')
                or parsed.scheme!='https' or not parsed.hostname or parsed.username is not None or parsed.password is not None
                or parsed.port not in (443,None) or re.search(r'[\s<>\\]',url) or len(title)>250
                or re.search(r'(?i)(?:[?&](?:access_token|api_key|token|signature|x-amz-signature)=|sk-or-)',url+title)):
            raise ValueError('Invalid category, attribution or public link on manifest row '+str(n))
        if _day(stamp)>cutoff:
            gaps.append(f'Manifest row {n} was published after the cutoff')
            continue
        file = root/name
        if (Path(name).is_absolute() or '..' in Path(name).parts or file.suffix.lower()!='.txt' or
                file.is_symlink() or file.resolve().parent != file.parent or not file.is_file() or
                file.stat().st_size>research.MAX_DOCUMENT_BYTES):
            raise ValueError('Manifest text must be an ordinary local .txt inside its directory')
        yield _source(title,url,file.read_text(encoding='utf-8-sig'),category,stamp,tier,
                      attribution='Supplied public text. Verify the stated publisher and date against the linked original.')


def _select(recent, cutoff, include_current, gaps, include_events=False):
    if not isinstance(recent,dict) or not isinstance(recent.get('form'),list):
        raise ValueError('Invalid SEC recent submission history')
    fields = ('filingDate','reportDate','accessionNumber','primaryDocument','items')
    if any(not isinstance(recent.get(k,[]),list) for k in fields):
        raise ValueError('Unexpected submission columns')
    candidates = []
    bad = amendments = 0
    for i,form in enumerate(recent['form'][:1500]):
        if form not in _FORMS and form not in ('10-Q/A','10-K/A','20-F/A','40-F/A'):
            continue
        try:
            filed = _day(recent['filingDate'][i])
            if filed>cutoff:
                continue
            if form.endswith('/A'):
                amendments+=1
                continue
            accession = recent['accessionNumber'][i]
            doc = recent['primaryDocument'][i]
            if not re.fullmatch(r'[0-9]{10}-[0-9]{2}-[0-9]{6}',accession) or not research._EXHIBIT_DOCUMENT.fullmatch(doc):
                raise ValueError
            period=None
            if form in (*_ANNUAL,'10-Q'):
                period=_day(recent['reportDate'][i])
                if period>filed:
                    raise ValueError
            elif (cutoff-filed).days>548:
                continue
            items=set(recent['items'][i].replace(' ','').split(',')) if form=='8-K' else set()
            candidates.append(dict(form=form, date=filed, period=period, accession=accession, doc=doc, items=items))
        except (ValueError,TypeError,KeyError,IndexError,AttributeError):
            bad+=1
    if len(recent['form'])>1500:
        gaps.append('Only the first 1,500 recent submissions were screened')
    if bad:
        gaps.append(f'Ignored {bad} malformed or unsupported filing records')
    if amendments:
        gaps.append(f'Check {amendments} periodic amendments separately before relying on originals')
    candidates.sort(key=lambda r:r['date'],reverse=True)
    annual=max((r for r in candidates if r['form'] in _ANNUAL),key=lambda r:r['period'],default=None)
    if not annual:
        gaps.append('No annual anchor in recent submissions. Quarterly scope limited to the last 12 months')
    elif (cutoff-annual['period']).days>460:
        gaps.append('The latest fiscal year end is over 460 days old')
    floor=annual['period'] if annual else cutoff-timedelta(days=366)
    quarters=sorted((r for r in candidates if r['form']=='10-Q' and r['period']>floor),
                    key=lambda r:r['period'],reverse=True)
    if len(quarters)>4:
        gaps.append('Quarterly selection limited to four recent periods')
    if annual and annual['form']=='10-K':
        periods=sorted({floor, *(r['period'] for r in quarters),cutoff})
        if any((b-a).days>150 for a,b in zip(periods,periods[1:])):
            gaps.append('Over 150 days between fiscal periods or cutoff. Check for missing or stale quarterly filings.')
    if include_current:
        if annual:
            yield annual
        yield from quarters[:4]
    else:
        gaps.append('Annual and latest following quarter left to the native runner. Verify that both were retrieved.')
        yield from quarters[1:4]
    events=[r for r in candidates if r['items'] & {'7.01','8.01'}] if include_events else []
    if len(events)>8:
        gaps.append(f'Screened 8 of {len(events)} eligible event filings, newest first')
    for r in events[:8]:
        r['event']=True
    for form,limit in (('FWP',3),('424B5',3),('8-K',4),('DEF 14A',1)):
        rows=[r for r in candidates if r['form']==form and (form!='8-K' or r['items'] & {'1.01','2.03'})]
        if len(rows)>limit:
            gaps.append(f'Screened {limit} of {len(rows)} eligible {form} filings, newest first')
        for r in rows[:limit]:
            r['facility']=form=='8-K'
            yield r
    yield from (r for r in events[:8] if not r.get('facility'))


def _get(url):
    raw=research.fetch_official_text(url)
    if not raw or re.search(r'(?i)access denied|undeclared automated tool|request rate threshold exceeded',raw[:2000]):
        raise ValueError('SEC document is unavailable')
    return raw


def _event_category(text):
    day,conference=bool(_DAY.search(text)),bool(_CONFERENCE.search(text))
    if re.search(r'(?i)\b(?:press|news|media|earnings|results|scientific|clinical) conference\b',text):
        return None
    if day != conference:
        return 'investor_day' if day else 'conference'


def _event_links(table, row, cik, base, gaps):
    """An exhibit number, event, material type and same-accession link must agree."""
    count=checked=0
    for item in table.rows:
        label=' '.join(item['cells'])
        if not (_DAY.search(label) or _CONFERENCE.search(label) or _MATERIAL.search(label)):
            continue
        checked+=1
        if checked>12:
            gaps.append(f"8-K {row['accession']} event review limited to 12 matching rows")
            break
        numbers={research._exhibit_kind(c) or research._exhibit_kind('EX-'+c) for c in item['cells']}
        numbers.discard(None)
        number=numbers.pop() if len(numbers)==1 else None
        category=_event_category(label)
        href=item['href'] or ''
        name=research._folder_document(href,cik,row['accession'].replace('-',''))
        ref=f"8-K {row['accession']} {number or 'event'}"
        if _ANNOUNCEMENT.search(label):
            gaps.append(ref+' announcement excluded')
        elif re.search(r'(?i)\.pdf(?:$|[?#])',href):
            gaps.append(ref+' PDF requires a separately verified text copy')
        elif not (category and number and _MATERIAL.search(label) and name and name!=row['doc']):
            gaps.append(ref+' ambiguous event description or link outside filing')
        elif count<2:
            count+=1
            kind='transcript' if 'transcript' in label.lower() else 'presentation'
            yield row,base+name,category,number,kind
        else:
            gaps.append(ref+' event exhibit limit reached')
            break
    if not checked:
        gaps.append(f"8-K {row['accession']} has no named event exhibit in the filing table")


def _event_text(url, category, kind):
    raw=_get(url)
    text=research.html_to_text(raw)
    opening=' '.join(text[:1800].split())
    if _ANNOUNCEMENT.search(opening[:700]):
        return None,'announcement excluded'
    # A title and boilerplate can be the only readable part of a scanned deck.
    substantial=re.search(r'(?i)\b(?:targets?|growth|sales|revenue|margins?|cash flow|investment|'
                          r'customers?|capacity|earnings|strategy|supply)\b',text)
    readable=len(text)>=350 and substantial
    if readable and kind=='presentation':
        metric=re.search(r'(?i)\d\s*%|[$€£]\s*\d|\d\s+(?:million|billion|basis points|percent)\b',text)
        sections=re.findall(r'(?im)^(?:our )?(strategy|competitive advantages?|strategic priorities|'
                            r'capital allocation|growth drivers|supply chain|market position|outlook)\b[^\n]{0,60}$',text)
        readable=metric or len(set(s.lower() for s in sections))>=2
    if not readable:
        return None,'image-only or insufficient readable content' if re.search(r'(?i)<img\b',raw) else 'insufficient event text'
    if _event_category(opening)!=category:
        return None,'ambiguous or mismatched event text'
    if kind=='transcript' and not re.search(r'(?i)\b(?:transcript|moderator|operator|Q&A|questions and answers)\b',text):
        return None,'ambiguous transcript'
    return text,None


def _document(cik, row, pending, gaps):
    """A credit agreement must be an actual linked exhibit in this accession."""
    acc=row['accession'].replace('-','')
    base=f'https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/'
    url=base+row['doc']
    raw=_get(url)
    form=row['form']
    if form=='8-K':
        table=research._FilingIndex()
        table.feed(raw)
        if row.get('event'):
            pending.extend(_event_links(table,row,cik,base,gaps))
        if not row.get('facility'):
            return None
        attempts=0
        for item in table.rows:
            name=research._folder_document(item['href'],cik,acc)
            if name and name!=row['doc'] and _AGREEMENT.search(' '.join(item['cells'])):
                attempts+=1
                text=research.html_to_text(_get(base+name))
                if _AGREEMENT.search(text[:12000]):
                    return base+name,'credit_agreement',text
                if attempts>=2:
                    break
        return None
    text=research.html_to_text(raw)
    if form in ('FWP','424B5') and not _DEBT.search(' '.join(text[:15000].split())):
        return None
    return url,credit_files._KINDS[form],text


def _sec(ticker,cutoff,include_current,report,include_events=False):
    gaps=report['gaps']
    user_agent(sec_directory.DIRECTORY_URL)  # Require contact before resolving a symbol.
    directory,fallback=sec_directory.load_directory(core.request_json)
    companies=[x for x in directory.values() if x['ticker'].upper().replace('.','-')==ticker]
    if len(companies)!=1:
        raise ValueError('Missing or ambiguous SEC ticker')
    cik=companies[0]['cik_str']
    endpoint=f'https://data.sec.gov/submissions/CIK{cik:010d}.json'
    report.update(cik=cik,submissions_url=endpoint)
    if fallback:
        report['directory_snapshot']=sec_directory.snapshot_metadata()
        gaps.append('Ticker lookup used the dated bundled directory. Check the current issuer.')
    submission=core.request_json(endpoint)
    if str(submission.get('cik','')).lstrip('0')!=str(cik):
        raise ValueError('SEC submissions issuer mismatch')
    symbols=submission.get('tickers')
    if symbols and ticker not in {s.upper().replace('.','-') for s in symbols}:
        raise ValueError('Ticker no longer matches SEC submissions')
    if not symbols:
        gaps.append('No ticker in the issuer submissions response. Verify this mapping independently.')
    pending=[]
    for row in _select(submission['filings']['recent'],cutoff,include_current,gaps,include_events):
        label=f"{row['form']} {row['accession']}"
        try:
            found=_document(cik,row,pending,gaps)
            if not found:
                if row['form']!='8-K' or row.get('facility'):
                    gaps.append(label+' did not establish note terms or a linked facility exhibit')
                continue
            url,category,text=found
            stamp=str(row['date'])
            yield _source(f'{ticker} • {label} • {stamp}',url,text,category,stamp,'regulatory_primary',
                          accession=row['accession'],period_ended=str(row['period']) if row['period'] else None,
                          metadata=dict(filingDate=stamp,cik=cik,ticker=ticker))
        except _ERRORS as exc:
            gaps.append(f'{label} unavailable ({type(exc).__name__})')
    pending.sort(key=lambda entry:entry[0]['date'],reverse=True)
    if len(pending)>8:
        gaps.append(f'Screened eight of {len(pending)} linked event exhibits, newest first')
    for row,url,category,number,kind in pending[:8]:
        label=f"8-K {row['accession']} {number} {category.replace('_',' ')} {kind}"
        try:
            text,gap=_event_text(url,category,kind)
            if gap:
                gaps.append(label+' '+gap)
                continue
            stamp=str(row['date'])
            yield _source(f'{ticker} • {label} • {stamp}',url,text,category,stamp,'regulatory_primary',
                          accession=row['accession'],metadata=dict(filingDate=stamp,cik=cik,ticker=ticker,
                          exhibit=number,material=kind,filing_url=url.rsplit('/',1)[0]+'/'+row['doc']))
        except _ERRORS as exc:
            gaps.append(f'{label} unavailable ({type(exc).__name__})')


def collect(ticker, *, as_of=None, manifest=None, local_only=False, include_current=False, include_events=False):
    """Return (supplemental sources, coverage report). No request uses a provider key."""
    ticker=core.symbol(ticker)
    today=datetime.now(timezone.utc).date()
    day=today if as_of is None else _day(as_of)
    if day>today or local_only and not manifest:
        raise ValueError('Use a past or current cutoff and supply a manifest in local mode')
    gaps=[]
    report=dict(ticker=ticker,as_of=str(day),gaps=gaps,local_only=local_only,
                collected_at=datetime.now(timezone.utc).isoformat(),
                scope=('Only locally supplied public text. ' if local_only else
                       'Recent SEC submissions only. Nonperiodic filings limited to 548 days. '
                       'Credit agreements use up to two linked exhibits per eligible 8-K. ') +
                      'Offering terms do not establish a current agency rating. Verify material amendments '
                      'and issuer events separately. Missing evidence cannot establish absence of exposure.')
    if include_events and not local_only:
        report['event_scope']=_EVENT_SCOPE
    records=[]
    def add(source):
        if len(records)>=MAX_RECORDS:
            gaps.append('Source limit excluded '+source['title'])
        elif any(s['data']['text_sha256']==source['data']['text_sha256'] for s in records):
            gaps.append('Duplicate text omitted for '+source['title'])
        else:
            if len(source['raw_document'])>MAX_BYTES:
                source.pop('raw_document')
            records.append(source)
    if manifest:
        for source in _manifest(Path(manifest),day,gaps):
            add(source)
    if not local_only and len(records)>=MAX_RECORDS:
        gaps.append('Manifest filled the source limit. SEC search skipped.')
    elif not local_only:
        for source in _sec(ticker,day,include_current,report,include_events):
            add(source)
    # Retain all admitted dated extracts. Only add complete texts that fit both
    # the CLI byte cap and the pipeline's own ASCII-escaped JSON length check.
    texts=[s.pop('raw_document',None) for s in records]
    size=len(json.dumps(records))
    for source,text in zip(records,texts):
        extra=len(json.dumps({'raw_document':text}))
        if text is not None and size+extra <= MAX_BYTES:
            size+=extra
            source['raw_document']=text
        else:
            gaps.append('Excerpts only due to the 3 MB cap for '+source['title'])
    if len(json.dumps(records))>MAX_BYTES:
        raise ValueError('Archive exceeds the supplemental source limit')
    report['included']=dict(Counter(s['data']['coverage_type'] for s in records))
    report['missing_in_supplement']=sorted(set(credit_files.CATEGORIES)-report['included'].keys())
    report['documents']=[dict(title=s['title'],url=s['url'],published_on=s['data']['published_on'],
                              category=s['data']['coverage_type'],full_text='raw_document' in s,
                              sha256=s['data']['text_sha256']) for s in records]
    return records,report


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ticker')
    parser.add_argument('--out',required=True,type=Path,help='New directory for sources.json and coverage.json')
    parser.add_argument('--as-of',help='Publication cutoff YYYY-MM-DD, default UTC today')
    parser.add_argument('--manifest',type=Path,help='Local event and credit document manifest')
    parser.add_argument('--local-only',action='store_true',help='Use only the manifest, with no SEC requests')
    parser.add_argument('--include-current',action='store_true',help='Also extract current annual and quarterly disclosures')
    parser.add_argument('--include-events',action='store_true',help=_EVENT_SCOPE)
    args=parser.parse_args(argv)
    if args.out.exists():
        parser.error('Choose a new output directory')
    try:
        records,report=collect(args.ticker,as_of=args.as_of,manifest=args.manifest,
                               local_only=args.local_only,include_current=args.include_current,
                               include_events=args.include_events)
        args.out.mkdir(mode=0o700,parents=True,exist_ok=False)
        for name,data in [('sources',records),('coverage',report)]:
            (args.out/(name+'.json')).write_text(json.dumps(data),encoding='utf-8')
    except SECContactRequired:
        parser.error('Set SEC_CONTACT_EMAIL privately before using the SEC archive')
    except _ERRORS + (AttributeError,RecursionError) as exc:
        parser.error('Check ticker, cutoff, SEC access, output and public text manifest ('+type(exc).__name__+')')
    print(f"{len(records)} supplements, {len(report['gaps'])} coverage notes. Inspect coverage.json before --sources.")
    return 0 if records else 2


if __name__=='__main__':
    raise SystemExit(main())

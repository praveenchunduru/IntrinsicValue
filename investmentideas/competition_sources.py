"""Import dated counterparty extracts without promoting them to issuer evidence.

python -m investmentideas.competition_sources moves.json --as-of YYYY-MM-DD > sources.json
No credentials, model calls, URL retrieval or changes to previous runs.
"""
from __future__ import annotations

import argparse
from datetime import date
from hashlib import sha256
import ipaddress
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

KIND = 'competitive_disclosure'
TIER = 'counterparty_primary'
STAGES = {'shipped': 'Available', 'announced': 'Announced', 'signal': 'Early indication',
          'observed': 'Reported activity', 'authority': 'Public authority', 'pilot': 'Limited test', 'withdrawn': 'Withdrawn'}
FIELDS = {'actor', 'date', 'url', 'title', 'quote', 'stage'}
MAX_RECORDS = 20


def _day(day):
    if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
        raise ValueError('Expected YYYY-MM-DD')
    return day


def _safe_url(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ''
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    return bool(parsed.scheme == 'https' and parsed.username is None and parsed.port in (None,443)
                and not host.endswith(('.local', '.localhost', '.internal'))
                and re.fullmatch(r'(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z]{2,63}', host)
                and not re.search(r'[\s\\<>()\[\]]', url)
                and not re.search(r'[\x00-\x1f]|(?:[?#&](?:[^=&#]*token|api[-_]?key|auth(?:orization)?|'
                                  r'signature|x-amz-signature|password)=)', unquote(url), re.I))


def _digest(data):
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _admit(row, cutoff):
    if not isinstance(row, dict) or set(row) != FIELDS:
        raise ValueError('Supply only actor, date, url, title, quote and stage for each disclosure')
    for key, lo, hi in (('actor',2,90),('title',5,250),('quote',12,360),('url',10,1400),
                        ('date',10,10),('stage',3,16)):
        value = row[key]
        if (not isinstance(value,str) or not lo <= len(value) <= hi or value != value.strip()
                or not value.isprintable() or re.search(r'(?i)sk-or-|github_pat_|PRIVATE KEY|'
                                                       r'<!--|<script|\[S\d+(?:#.*?)?\]|authorization\s*:|'
                                                       r'(?:api[-_]?key|password|access_token)\s*[:=]', value)):
            raise ValueError('Invalid disclosure field ' + key)
    if (not _safe_url(row['url']) or _day(row['date']) > _day(cutoff)
            or row['stage'] not in STAGES or re.search(r'[\[\]<>|*\x60]',row['actor']+row['title'])):
        raise ValueError('Check the public link, display text, publication date or evidence stage')
    if row['stage'] in ('shipped','observed') and re.search(
            r'(?i)\b(?:plans? to|will (?:be |launch|introduce|offer)|intends? to|'
            r'aims? to|expected to|roadmap|coming soon|proposed|preview|beta|pilot|test accounts?|'
            r'not (?:yet )?(?:launched|available|live|offered|released|shipping)|no longer available|'
            r'discontinued|withdra(?:wn|wal)|cancelled|canceled|terminated|retired)\b', row['quote']):
        raise ValueError('Forward language or preview cannot prove general availability')
    return dict(title=row['title'],url=row['url'],kind=KIND,source_tier=TIER,
                data=dict(actor=row['actor'],published_on=row['date'],stage=row['stage'],
                          passage=row['quote'],receipt=_digest(row)))


def records(items, cutoff):
    """Keep a counterparty's statements separate from the subject's financial facts."""
    if not isinstance(items,list) or not 1 <= len(items) <= MAX_RECORDS:
        raise ValueError('Expected 1–20 dated records')
    seen = set()
    out = []
    for row in items:
        source = _admit(row,cutoff)
        key = ' '.join(row['quote'].casefold().split())
        if key in seen:
            raise ValueError('Duplicate competitive evidence')
        seen.add(key)
        out.append(source)
    return out


def load(path, cutoff):
    from .quality import parse_json
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 100_000:
        raise ValueError('Use a small local disclosure file')
    return records(parse_json(path.read_text(encoding='utf-8')),cutoff)


def verified(sources, cutoff):
    try:
        rows = _verified(sources,cutoff)
    except (KeyError, AttributeError, TypeError, IndexError) as exc:
        raise ValueError('Incomplete competition record') from exc
    if len(rows) > MAX_RECORDS:
        raise ValueError('Choose at most 20 competitive disclosures for the edition')
    return rows


def _verified(sources, cutoff):
    """Recheck identities and stage receipts, including after a snapshot import."""
    out = {}
    seen = set()
    for s in sources:
        if s.get('kind') != KIND and s.get('source_tier') != TIER:
            continue
        if set(s) - {'id','kind','source_tier','title','url','data','evidence_sha256','ingestion_method','retrieved_at'}:
            raise ValueError('Unexpected fields in a counterparty record')
        data = s['data']
        row = dict(actor=data['actor'],date=data['published_on'],stage=data['stage'],
                   quote=data['passage'],url=s['url'],title=s['title'])
        canonical = _admit(row,cutoff)
        key = ' '.join(row['quote'].casefold().split())
        if (any(s.get(k) != v for k,v in canonical.items()) or key in seen or s['id'] in out
                or not re.fullmatch(r'S[1-9]\d*', s['id']) or s.get('evidence_sha256') != _digest(data)):
            raise ValueError('Competitive disclosure differs from its receipt')
        out[s['id']] = row
        seen.add(key)
    return out


def attach(sources, rows):
    """Assign fresh IDs without renumbering or modifying the original evidence."""
    highest = max((int(s['id'][1:]) for s in sources), default=0)
    return sources + [dict(s, id=f'S{highest+i}', evidence_sha256=_digest(s['data']),
                           ingestion_method='analyst_supplied_public_excerpt')
                      for i,s in enumerate(rows,1)]


def preflight(saved, snapshot, extras, cutoff):
    """Stage before the runner invalidates a previous model. Mirror its idempotent supplement rule."""
    def selected(rows):
        return [s for s in rows if s.get('kind') == KIND or s.get('source_tier') == TIER]

    def key(s):
        return _digest([s.get(k) for k in ('url','kind','source_tier','data')])

    existing = selected(saved)
    verified(existing,cutoff)
    staged = selected(snapshot or []) if snapshot is not None else existing
    seen = {key(s) for s in staged}
    for s in selected(extras):
        if key(s) not in seen:
            staged.append(s)
            seen.add(key(s))
    verified(attach([], staged),cutoff)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('moves',type=Path)
    parser.add_argument('--as-of',required=True)
    args=parser.parse_args()
    try:
        result=load(args.moves,args.as_of)
    except (ValueError, OSError, TypeError, KeyError):
        parser.error('Invalid public disclosure file, phase, date or duplicate passage')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()

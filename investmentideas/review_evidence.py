"""Make a private, offline source packet for one frozen memo, without changing its grades."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile

from . import report_eval

MAX_FILE = 32 * 1024**2
MAX_TOTAL = 128 * 1024**2
INDEX = 'evidence.json'


def _read(path, limit=MAX_FILE):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError('Expected a local, regular evidence file within the size limit')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Evidence exceeds size limit')
    return data


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _records(edition, ids, peers, archive, output=None):
    """Rebuild the index from the manuscript and evidence bytes on both export and replay."""
    snap = report_eval.snapshot(edition, 'operating', 'memo.md')
    body = _read(edition / 'memo.md').decode('utf-8')
    sources = json.loads(_read(edition / 'sources.json'))
    if not 1 <= len(ids) + len(peers) <= 100:
        raise ValueError('Select one to one hundred records')
    records = []
    size = 0

    def add(key, url, data):
        nonlocal size
        size += len(data)
        if size > MAX_TOTAL or any(record['id'] == key for record in records):
            raise ValueError('Repeated or oversized evidence')
        # Inert text even for archived filing HTML. Never open a URL or copy parent state.
        if output:
            (output / (key + '.txt')).write_bytes(data)
        records.append(dict(id=key, url=url, sha256=_hash(data), bytes=len(data)))

    for key in ids:
        if not isinstance(key, str) or not re.fullmatch(r'S[1-9]\d{0,7}', key):
            raise ValueError('Invalid source ID')
        found = [row for row in sources if row.get('id') == key]
        if len(found) != 1:
            raise ValueError('Missing or ambiguous source in edition')
        row = found[0]
        name = row.get('archive', '')
        if not isinstance(name, str) or not re.fullmatch(r'sources_raw/' + key + r'\.(html?|json|txt|csv)', name):
            raise ValueError('Expected a registered text archive')
        if output:
            if archive.is_symlink() or (archive / 'sources_raw').is_symlink():
                raise ValueError('Archive cannot be a link')
            data = _read(archive / name)
        else:
            data = _read(archive / (key + '.txt'))
        if not data.strip() or _hash(data) != row.get('archive_sha256'):
            raise ValueError('Archive does not match the frozen register for ' + key)
        add(key, row['url'], data)
    for path in peers:
        data = _read(path)
        facts = json.loads(data)
        cik = facts.get('cik') if isinstance(facts, dict) else None
        if (type(cik) is not int or not 0 < cik < 10**10 or
                not isinstance(facts.get('facts'), dict) or not facts['facts'].get('us-gaap')):
            raise ValueError('Expected a peer SEC company facts document')
        key = f'CIK{cik:010d}'
        url = 'https://data.sec.gov/api/xbrl/companyfacts/' + key + '.json'
        if not re.search(re.escape(url) + r'(?=$|[\s)>])', body):
            raise ValueError('Peer company facts URL absent from manuscript')
        if not output and path.name != key + '.txt':
            raise ValueError('Peer issuer mismatch')
        add(key, url, data)
    if snap != report_eval.snapshot(edition, 'operating', 'memo.md'):
        raise ValueError('Edition changed while preparing evidence')
    return dict(snapshot=snap, records=records)


def _encode(index):
    return (json.dumps(index, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode()


def export(edition, archive, destination, ids, peers=()):
    """Return a digest for delivery with the review instructions. Do not overwrite earlier packets."""
    if destination.exists() or destination.is_symlink():
        raise ValueError('Use a new evidence directory')
    with tempfile.TemporaryDirectory(dir=destination.parent) as stage:
        work = Path(stage) / 'evidence'
        work.mkdir(mode=0o700)
        index = _encode(_records(edition, ids, peers, archive, work))
        (work / INDEX).write_bytes(index)
        verify(edition, work, _hash(index))
        work.rename(destination)
    return _hash(index)


def verify(edition, packet, digest):
    if packet.is_symlink():
        raise ValueError('Use a local packet')
    raw = _read(packet / INDEX, 1024**2)
    if _hash(raw) != digest:
        raise ValueError('Evidence index changed')
    ids, peers = [], []
    for row in json.loads(raw)['records']:
        key = row['id']
        if isinstance(key, str) and re.fullmatch(r'CIK[0-9]{10}', key):
            peers.append(packet / (key + '.txt'))
        else:
            ids.append(key)
    rebuilt = _records(edition, ids, peers, packet)
    expected = {row['id'] + '.txt' for row in rebuilt['records']} | {INDEX}
    if raw != _encode(rebuilt) or {p.name for p in packet.iterdir()} != expected:
        raise ValueError('Packet differs from cited records or edition')
    return rebuilt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('edition', type=Path)
    parser.add_argument('packet', type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--archive', type=Path)
    mode.add_argument('--verify', metavar='SHA256')
    parser.add_argument('--source', action='append', default=[])
    parser.add_argument('--peer-facts', action='append', type=Path, default=[])
    args = parser.parse_args()
    try:
        if args.verify is not None:
            if args.source or args.peer_facts:
                raise ValueError('Verify the whole packet without new inputs')
            print('Verified', len(verify(args.edition, args.packet, args.verify)['records']), 'records')
        else:
            print(export(args.edition, args.archive, args.packet, args.source, args.peer_facts))
    except (ValueError, KeyError, OSError, AttributeError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()

"""Regression panel for the dossier collector: one fix for one filer must not break another.

Usage:
  python tools/dossier_panel.py run [--root DIR] [--run NAME] [--live] [--jobs N] [--texts] [TICKER ...]
  python tools/dossier_panel.py worksheet TICKER [--root DIR] [--run NAME]
  python tools/dossier_panel.py bands [--root DIR] [--run NAME]
  python tools/dossier_panel.py fixtures [--root DIR] [--run NAME] [--dest DIR] TICKER ...

``run`` collects every panel company's dossier from its cache under ROOT/cache/<TICKER> (offline unless
``--live``, which reads sec.gov through ``sec_http`` one company at a time and caches every response), applies
the layout-independent checks (``dossier.section_problems``) to every section, and compares each recorded
boundary in the expected file (``tests/public_runner/fixtures/dossier_panel/expected.json``: the 10-K Items 1,
1A and 7 and the proxy's CD&A, summary compensation table, beneficial ownership and board tenure, recorded by
hand from each filing) with the section collected. Each expected section ends up:

* ``at boundary``: the section starts at the expected heading and ends where the next one begins (page furniture
  aside);
* ``stated gap``: the collector found nothing and says so;
* ``gapped correct``: the collector found the right text and then rejected it (a check that is too strict);
* ``wrong``: the text passed on is not the section (the failure that matters most);
* ``expected gap``: the filing has no such section and the dossier says so, or ``given where none``.

Results go to ROOT/out/<run>/: one JSON dossier and one report per company, ``panel.json`` and ``panel.md``.
``--texts`` also writes the cleaned annual report, exhibit 13 and proxy texts to ROOT/texts/<TICKER>/ (the
offsets of the expected file are lines of these texts). ``worksheet`` prints the heading lines of a company's
texts from which its boundaries are recorded. ``bands`` prints each section kind's share of its document's
words over the sections at their expected boundary (``dossier.SHARE_BANDS`` comes from it). ``fixtures`` writes
trimmed copies of the documents behind the expected boundaries (every short line kept, long prose replaced by
a stand-in of the same length) for the offline CI slice in ``tests/public_runner/test_dossier_panel.py``.
No model calls; sec.gov only.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import sys
import time
import traceback

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from investmentideas import dossier as D  # noqa: E402
from investmentideas.research import _heading_lines  # noqa: E402

EXPECTED = REPO / 'tests' / 'public_runner' / 'fixtures' / 'dossier_panel' / 'expected.json'
FIXTURE_DIR = REPO / 'tests' / 'public_runner' / 'fixtures' / 'dossier_panel'

# Ticker, layouts it stands for. The first 38 are the companies the three reviews used; the rest add layouts.
PANEL = (
    ('BRK-B', 'insurer, conglomerate, one-line 7A then management report'), ('COST', 'operating, furniture'),
    ('FIG', 'recent filer'), ('HD', 'bare note headings'), ('JPM', 'bank, pages pointer, 10-Q contents'),
    ('NRT', 'royalty trust, plain-text 2015 10-K'), ('O', 'REIT'), ('PLD', 'REIT, CD&A running header'),
    ('RY', '40-F refusal'), ('SEB', 'exhibit 13 history, U+2212 notes'), ('TR', 'small filer'),
    ('TSM', '20-F'), ('USB', 'bank, exhibit 13'), ('WFC', 'bank, exhibit 13, Financial Review'),
    ('AXP', 'bank, 10-Q items out of order, glossary'), ('CNQ', '40-F refusal'), ('CVX', 'MD&A title atop pages'),
    ('INTC', 'topical layout, cross-reference index'), ('NKE', 'chart tenure'), ('PGR', 'insurer, exhibit 13'),
    ('SHOP', '10-K/A Part III, 40-F history'), ('SNOW', 'recent filer'), ('SPG', 'REIT, page-break footers'),
    ('UNH', 'insurer'), ('XOM', 'successor registrant'),
    ('MDLZ', 'U+2011 hyphens'), ('LOW', 'roman CD&A parts'), ('T', 'exhibit 13 history, reports before Item 8'),
    ('VZ', 'exhibit 13 history, wrapped SCT header'), ('GS', 'bank'), ('ALL', 'insurer'), ('EQIX', 'REIT'),
    ('MRNA', 'unlabelled 10-Q items'), ('ABNB', 'recent filer'), ('CNH', '20-F to 10-K, titled MD&A'),
    ('C', 'bank, topical 10-K, cross-reference index'), ('GE', 'run-in headings, cross-reference index'),
    ('EMR', 'management reports inside Item 7'),
    ('MRK', 'operating'), ('DE', 'operating'), ('BKNG', 'operating'), ('DUK', 'utility, title echoes'),
    ('SCHW', 'bank, opening glossary'), ('TXN', 'operating'),
    ('WMT', 'exhibit 13 history'), ('MSFT', 'operating'), ('KO', 'operating'), ('AAPL', 'operating'),
    ('GOOGL', 'operating'),
    ('IBM', 'exhibit 13 filer'), ('MS', 'bank, cross-reference index'), ('MET', 'insurer'), ('PSA', 'REIT'),
    ('CRWV', 'recent filer'), ('SONY', '20-F'), ('CNI', '40-F refusal'), ('MSB', 'trust, plain-text history'),
    # Review 4's 26 companies (fix 4), boundaries from that review: its hand-checked rows and the true boundaries of the
    # rows it found wrong.
    ('HBAN', 'bank, loans-and-leases note'), ('KEY', 'bank, 10-Q MD&A before Item 1'), ('TRV', 'insurer'),
    ('L', 'insurance conglomerate'), ('WELL', 'REIT'), ('SO', 'combined utility 10-K, 7A pointer before the MD&A'),
    ('AEP', 'combined utility 10-K, MD&A under a banner'), ('ED', 'utility, lettered notes'), ('NEE', 'utility'),
    ('NVS', '20-F, table header "items4"'), ('SAP', '20-F, (A.1) notes'), ('SHEL', 'annual-report 20-F, cross-reference'),
    ('ASML', '20-F over the size limit'), ('SU', '40-F refusal'), ('TD', '40-F refusal'), ('LWAY', 'small cap'),
    ('CHYM', 'recent IPO, financial'), ('CRCL', 'recent IPO, financial'), ('HON', 'topical 10-K, MD&A in two page ranges'),
    ('PFE', 'exhibit 13 history'), ('EPD', 'MLP, special-meeting proxy, Part III'), ('SBR', 'royalty trust'),
    ('COP', 'Items 1 and 2 combined'), ('NTRS', 'trust bank, 10-Q MD&A first'), ('BAC', 'bank'), ('PG', 'misspelt SCT column'),
    # Fix 4's hold-out set, recorded blind before the code changed (fixes-dossier-4-work/holdout.json).
    ('ADBE', 'hold-out: fiscal November'), ('DAL', 'hold-out: airline'), ('ESP', 'hold-out: small cap, no 1A or 7A'),
    ('GEHC', 'hold-out: GE spin-off'), ('GEV', 'hold-out: run-in item and note headings'), ('HNGE', 'hold-out: 2025 IPO'),
    ('LLY', 'hold-out: 7A points into Item 7'), ('MMM', 'hold-out: conglomerate, stacked tenure figures'),
    ('RSKIA', 'hold-out: small cap, split item labels, Part III in the 10-K'), ('TGT', 'hold-out: wrapped CD&A heading'),
    ('AMT', 'hold-out: REIT'), ('BMO', 'hold-out: 40-F'), ('CB', 'hold-out: insurer'), ('EXC', 'hold-out: combined utility'),
    ('FITB', 'hold-out: bank'), ('MPLX', 'hold-out: MLP, Part III'), ('PBT', 'hold-out: royalty trust'),
    ('STT', 'hold-out: trust bank'), ('TM', 'hold-out: 20-F'), ('UL', 'hold-out: annual-report 20-F'),
)
# Out of version 1's scope (owner decision, 29 November 2026: US domestic 10-K filers only; no banks, insurers, other
# financials, REITs, utilities, partnerships, trusts or foreign filers; and from 30 November 2026 no SPAC-born registrants, merger
# successors or Up-C structures). Recorded and judged, reported apart.
OUT_OF_SCOPE = frozenset({
    'ALL', 'AXP', 'BRK-B', 'C', 'CNI', 'CNQ', 'DUK', 'EQIX', 'GS', 'JPM', 'MET', 'MS', 'MSB', 'NRT', 'O', 'PGR', 'PLD',
    'PSA', 'RY', 'SCHW', 'SONY', 'SPG', 'TSM', 'UNH', 'USB', 'WFC',
    'AEP', 'ASML', 'BAC', 'CHYM', 'CRCL', 'ED', 'EPD', 'HBAN', 'KEY', 'L', 'NEE', 'NTRS', 'NVS', 'SAP', 'SBR', 'SHEL', 'SO',
    'SU', 'TD', 'TRV', 'WELL', 'AMT', 'BMO', 'CB', 'EXC', 'FITB', 'MPLX', 'PBT', 'STT', 'TM', 'UL'})
ANNUAL_TRUTH = ('business', 'risk_factors', 'mdna')
PROXY_TRUTH = ('compensation_discussion', 'summary_compensation_table', 'beneficial_ownership', 'board_tenure')
TEXT_ROLES = ('annual_report', 'proxy')
BANDED = ('business', 'risk_factors', 'mdna', 'compensation_discussion', 'summary_compensation_table', 'beneficial_ownership')


def norm(line):
    return ' '.join(line.replace('‑', '-').replace('‐', '-').split())


def root_dirs(args):
    root = Path(args.root or os.environ.get('DOSSIER_PANEL_ROOT') or 'dossier-panel').resolve()
    return root, root / 'cache', root / 'out' / (args.run or 'latest'), root / 'texts'


def doc_key(doc):
    """A stable name for a document of a role: annual_report, annual_report-EX-13, proxy, ..."""
    return doc['role'] + (f"-{doc['exhibit']}" if doc.get('exhibit') else '')


def doc_name(doc):
    """The name of one document among several of a role: quarterly_report@2026-10-29, earlier_annual_report@2021-02-26,
    annual_report@2026-02-13-EX-13."""
    return f"{doc['role']}@{doc.get('filing_date')}" + (f"-{doc['exhibit']}" if doc.get('exhibit') else '')


def target_doc(entry, docs):
    """The document an expected entry names: by ``doc_key`` or ``doc_name``; a proxy entry recorded in the annual
    report ("doc": "annual_report") is the 10-K's Part III, read as the proxy."""
    wanted = entry.get('doc', entry['role'])
    found = next((doc for doc in docs if doc_key(doc) == wanted or doc_name(doc) == wanted), None)
    if found is None and entry['role'] == 'proxy' and wanted == 'annual_report':
        found = next((doc for doc in docs if str(doc.get('form', '')).startswith('10-K')), None)
    if found is None and '@' not in wanted:
        # The latest document of a role when the entry names the role only (several 10-Qs, the newest first).
        found = next((doc for doc in docs if doc_key(doc) == wanted.split('@')[0]), None) if wanted == entry['role'] else None
    return found


# The five verdicts of the fix-4 measure: what each panel verdict means for the writer.
FIVE = {'at boundary': 'at boundary', 'expected gap': 'correct gap', 'wrong': 'wrong, no gap',
        'given where none': 'wrong, no gap', 'truncated': 'truncated, no gap', 'stated gap': 'wrongly gapped',
        'gapped correct': 'wrongly gapped', 'missing': 'wrongly gapped', 'no text': 'no text', 'bad anchor': 'bad anchor'}


# ---------------------------------------------------------------------------
# Collection

def collect_one(ticker, cache_root, out_dir, texts_dir, live, write_texts):
    began = time.time()
    folder = cache_root / ticker
    try:
        dossier = D.collect_dossier(ticker, folder, (), offline=not live)
    except Exception as error:  # noqa: BLE001 - the panel records any failure of one company and goes on
        return {'ticker': ticker, 'error': f'{type(error).__name__}: {error}', 'trace': traceback.format_exc()[-2000:]}
    cache = D.DocumentCache(folder, offline=True)
    texts = {}
    for doc in dossier['documents']:
        raw, _, _ = cache.text(doc['url'])
        cleaned, _ = D.clean_document(raw)
        assert D._sha(cleaned) == doc['cleaned_text_sha256'], doc['doc_id']
        texts[doc['doc_id']] = cleaned
        if write_texts and doc['role'] in TEXT_ROLES:
            (texts_dir / ticker).mkdir(parents=True, exist_ok=True)
            (texts_dir / ticker / f'{doc_key(doc)}.txt').write_text(cleaned, encoding='utf-8')
    (out_dir / f'{ticker}.json').write_text(json.dumps(dossier, indent=1), encoding='utf-8')
    problems = {}
    for doc in dossier['documents']:
        text = texts.get(doc['doc_id'])
        if text is None:
            continue
        for section in doc['sections']:
            if section.get('same_as') or not hasattr(D, 'section_problems') or (section.get('part') or 1) > 1:
                continue
            body, start, end = text, section['start_char'], section['full_end_char']
            if section.get('parts') and doc['role'] == 'proxy':
                # A proxy topic in parts is checked as one text, as the collector checks it.
                body = '\n'.join(text[other['start_char']:other['full_end_char']] for other in doc['sections']
                                 if other['key'] == section['key'])
                start, end = 0, len(body)
            found = D.section_problems(body, section['key'], start, end,
                                       {'form': doc['form'], 'role': doc['role'], 'exhibit': doc.get('exhibit'),
                                        'doc_words': doc['words'], 'part': section.get('part')})
            if found:
                problems[f"{doc['doc_id']}:{section['key']}:{section['start_char']}"] = found
    return {'ticker': ticker, 'seconds': round(time.time() - began, 1), 'network_calls': dossier['network_calls'],
            'documents': len(dossier['documents']), 'sections': sum(len(doc['sections']) for doc in dossier['documents']),
            'gaps': len(dossier['gaps']), 'problems': problems}


# ---------------------------------------------------------------------------
# Expected boundaries

def find_line(text, anchor):
    """Offset of the ``nth`` line of ``text`` equal to ``anchor['line']`` (whitespace and hyphens normalized)."""
    if anchor == 'EOF' or anchor.get('line') == 'EOF':
        return len(text)
    wanted, nth, seen = norm(anchor['line']), anchor.get('nth', 1), 0
    for start, _, line in _heading_lines(text):
        if norm(line) == wanted:
            seen += 1
            if seen == nth:
                return start
    return None


def between_is_furniture(text, low, high):
    """True when ``text[low:high]`` holds only page furniture: page numbers, short running headers, blank lines."""
    if high < low:
        return False
    offset = low
    for raw in text[low:high].split('\n'):
        line, line_start, offset = ' '.join(raw.split()), offset, offset + len(raw) + 1
        # Page furniture: running headers and footers, page numbers, and the numbered footer lines the page layout
        # reads as page breaks ("45 Honeywell International Inc.").
        if not line or D._is_furniture(line, text) or D._is_page_break(text, line_start):
            continue
        if len(line.split()) > 14 or re.search(r'[.;:!?]$', line) and len(line.split()) > 3:
            return False
    return len(text[low:high].split()) <= 45


def judge(entry, dossier, texts):
    """(verdict, detail) of one expected section against the dossier."""
    role, key = entry['role'], entry['key']
    docs = [doc for doc in dossier['documents'] if doc['role'] == role]
    sections = [(doc, section) for doc in docs for section in doc['sections'] if section['key'] == key]
    sections = [(doc, section if not section.get('same_as') else
                 next((other for other in doc['sections'] if other['key'] == section['same_as']), section))
                for doc, section in sections]
    gaps = [gap for gap in dossier['gaps'] if gap['role'] == role and gap.get('section') == key]
    if entry.get('gap'):
        named = target_doc(entry, docs) if entry.get('doc') else None
        own = [(doc, section) for doc, section in sections if named is None or doc is named]
        if own:
            doc, section = own[0]
            return 'given where none', f"{section['words']} words from {section['title'][:60]!r}"
        return 'expected gap', gaps[0]['reason'][:120] if gaps else 'no section (no gap recorded)'
    target = target_doc(entry, docs)
    if target is not None and sum(1 for doc in docs if not doc.get('exhibit')) > 1:
        # A role with several documents (10-Qs, earlier annual reports): only the named document and its exhibits count.
        family = {target['doc_id'], target.get('parent_doc_id')} | {doc['doc_id'] for doc in docs
                                                                    if doc.get('parent_doc_id') == target['doc_id']}
        sections = [(doc, section) for doc, section in sections if doc['doc_id'] in family]
        gaps = [gap for gap in gaps if gap.get('doc_id') in family or gap.get('doc_id') is None]
    if target is None:
        if sections:
            return 'wrong', f"expected in {entry.get('doc', role)}, given in {doc_key(sections[0][0])}"
        return ('stated gap' if gaps else 'missing'), (gaps[0]['reason'][:160] if gaps else 'no document')
    text = texts.get(target['doc_id'])
    if text is None:
        return 'no text', f"no cleaned text of {doc_key(target)} matches the dossier (run with --texts)"
    parts = entry.get('parts') or [entry]
    expected = []
    for part in parts:
        start = find_line(text, part['start'])
        end = find_line(text, part['end']) if part.get('end') else None
        if start is None or (part.get('end') and end is None):
            return 'bad anchor', f"{part['start']} / {part.get('end')}"
        expected.append((start, end, part))
    # Adjacent parts are one span, on either side: the 5% holders' table and the directors' table under two headings
    # one after the other may be given as one section or as two parts.
    merged = []
    for start, end, part in expected:
        if merged and merged[-1][1] is not None and (merged[-1][1] == start or between_is_furniture(text, merged[-1][1], start)):
            merged[-1] = (merged[-1][0], end, dict(merged[-1][2], end=part.get('end')))
        else:
            merged.append((start, end, part))
    expected = merged
    mine = sorted((dict(section) for doc, section in sections if doc is target), key=lambda section: section['start_char'])
    joined = []
    for section in mine:
        if joined and between_is_furniture(text, joined[-1]['full_end_char'], section['start_char']):
            joined[-1]['full_end_char'] = section['full_end_char']
            joined[-1]['full_words'] += section['full_words']
        else:
            joined.append(section)
    mine = joined
    if not mine:
        rejected = [gap for gap in gaps if gap.get('rejected_span') and gap.get('doc_id') == target['doc_id']]
        for gap in rejected:
            span = gap['rejected_span']
            if any(span['start_char'] == start and (end is None or between_is_furniture(text, span['end_char'], end))
                   for start, end, _ in expected):
                return 'gapped correct', gap['reason'][:200]
        if sections:
            return 'wrong', f"given in {doc_key(sections[0][0])}, expected in {doc_key(target)}"
        return ('stated gap' if gaps else 'missing'), (gaps[0]['reason'][:200] if gaps else 'no section and no gap')
    details, short = [], []
    for start, end, part in expected:
        section = next((section for section in mine if section['start_char'] <= start + 5 and
                        section['full_end_char'] > start), None) or \
            next((section for section in mine if abs(section['start_char'] - start) < 2000), None)
        if section is None and part.get('contains') and not part.get('end') and key == 'board_tenure':
            section = mine[0]  # a statement may be given wherever the filing states it
        if section is None:
            # An expected part with no section near it: the text given is short of the section.
            short.append(f"part at {start} {norm(text[start:start + 60])!r} not given")
            continue
        problems = []
        # A statement (board tenure) may be given wherever the filing states it: it must hold the figure, be short
        # and say average or median; where it starts is not compared.
        loose = part.get('contains') and not part.get('end') and key == 'board_tenure'
        if part.get('contains') and not part.get('end') and key != 'board_tenure':
            end = None  # an opening (an MD&A overview): its start, what it holds and its size are compared
        if not loose and section['start_char'] != start and \
                not between_is_furniture(text, min(start, section['start_char']), max(start, section['start_char'])):
            problems.append(f"starts at {section['start_char']} {norm(text[section['start_char']:section['start_char'] + 60])!r},"
                            f" expected {start} {norm(text[start:start + 60])!r}")
        held = norm(text[section['start_char']:section['full_end_char']])
        if loose and not re.search(r'(?i)average|median|mean|avg', held):
            problems.append('names no average or median')
        if part.get('contains') and norm(part['contains']).lower() not in held.lower():
            problems.append(f"does not hold {part['contains']!r}")
        early = False
        if end is not None:
            full_end = section['full_end_char']
            if full_end > end or not between_is_furniture(text, full_end, end):
                early = not problems and full_end < end
                (short if early else problems).append(
                    f"ends at {full_end} before {norm(text[full_end:full_end + 60])!r}, expected {end} before "
                    f"{norm(text[end:end + 60])!r}")
        if part.get('max_words') and section['full_words'] > part['max_words']:
            problems.append(f"{section['full_words']} words, over {part['max_words']}")
        details.extend(problems)
    if details:
        return 'wrong', '; '.join(details + short)[:600]
    if short:
        return 'truncated', '; '.join(short)[:600]
    return 'at boundary', f"{len(mine)} part(s)"


def compare(expected, out_dir, texts_dir):
    rows = []
    for ticker, entries in expected.items():
        path = out_dir / f'{ticker}.json'
        if not path.exists():
            continue
        dossier = json.loads(path.read_text(encoding='utf-8'))
        texts = {}
        for doc in dossier['documents']:
            file = texts_dir / ticker / f'{doc_key(doc)}.txt'
            if not file.exists() or doc['role'] in ('quarterly_report', 'earlier_annual_report'):
                file = texts_dir / ticker / f'{doc_name(doc)}.txt'
            if doc.get('part_iii'):
                file = texts_dir / ticker / 'annual_report.txt'  # the 10-K's Part III, read as the proxy
            if file.exists():
                text = file.read_text(encoding='utf-8')
                # A run made before a cleaning change that maps one character to one (the hyphens of 2026-11-29)
                # keeps every offset: its text is the same length.
                if D._sha(text) == doc['cleaned_text_sha256'] or len(text) == doc.get('cleaned_chars'):
                    texts[doc['doc_id']] = text
        for entry in entries:
            verdict, detail = judge(entry, dossier, texts)
            rows.append({'ticker': ticker, 'role': entry['role'], 'key': entry['key'], 'verdict': verdict, 'detail': detail})
    return rows


# ---------------------------------------------------------------------------
# Commands

def command_run(args):
    root, cache_root, out_dir, texts_dir = root_dirs(args)
    out_dir.mkdir(parents=True, exist_ok=True)
    tickers = args.tickers or [ticker for ticker, _ in PANEL]
    results = []
    if args.live or args.jobs <= 1:
        for ticker in tickers:
            results.append(collect_one(ticker, cache_root, out_dir, texts_dir, args.live, args.texts))
            print(json.dumps({key: value for key, value in results[-1].items() if key != 'problems'}), flush=True)
    else:
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            futures = [pool.submit(collect_one, ticker, cache_root, out_dir, texts_dir, False, args.texts) for ticker in tickers]
            for future in futures:
                results.append(future.result())
                print(json.dumps({key: value for key, value in results[-1].items() if key not in ('problems', 'trace')}),
                      flush=True)
    expected = json.loads(EXPECTED.read_text(encoding='utf-8')) if EXPECTED.exists() else {}
    if args.tickers:
        expected = {ticker: value for ticker, value in expected.items() if ticker in args.tickers}
    rows = compare(expected, out_dir, texts_dir)
    summary = {}
    for row in rows:
        summary[row['verdict']] = summary.get(row['verdict'], 0) + 1
    five = {}
    for row in rows:
        scope = 'out of v1 scope' if row['ticker'] in OUT_OF_SCOPE else 'in v1 scope'
        five.setdefault(scope, {})
        five[scope][FIVE.get(row['verdict'], row['verdict'])] = five[scope].get(FIVE.get(row['verdict'], row['verdict']), 0) + 1
    report = {'run': out_dir.name, 'companies': results, 'boundaries': rows, 'summary': summary, 'five': five}
    name = 'panel.json' if not args.tickers else 'panel-partial.json'
    (out_dir / name).write_text(json.dumps(report, indent=1), encoding='utf-8')
    lines = [f'# Dossier panel, run {out_dir.name}', '', 'Verdicts: ' + ', '.join(f'{key} {value}' for key, value in
                                                                                 sorted(summary.items())), '']
    for scope, table in sorted(five.items()):
        lines.append(f'{scope}: ' + ', '.join(f'{key} {value}' for key, value in sorted(table.items())))
    lines.append('')
    for row in rows:
        if row['verdict'] not in ('at boundary', 'expected gap'):
            lines.append(f"- {row['ticker']} {row['role']} {row['key']}: **{row['verdict']}** {row['detail']}")
    lines += ['', '## Check problems on sections given', '']
    for result in results:
        for where, found in sorted((result.get('problems') or {}).items()):
            lines.append(f"- {result['ticker']} {where}: {'; '.join(found)}")
        if result.get('error'):
            lines.append(f"- {result['ticker']} ERROR {result['error']}")
    (out_dir / ('panel.md' if not args.tickers else 'panel-partial.md')).write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('\n'.join(lines[:3]))
    return 0 if not any(row['verdict'] in ('wrong', 'gapped correct', 'given where none', 'bad anchor') for row in rows) else 1


_WORKSHEET = re.compile(
    r"(?i)^(?:part\s+(?:i{1,3}|iv)\b|items?\s*\d|\d{1,2}\.\s+management|management.{0,3}s\s+discussion|"
    r"compensation discussion|summary compensation|compensation committee report|report of the .{0,40}committee|"
    r"grants? of plan|executive compensation|security ownership|stock ownership|beneficial|principal (?:share|stock)|"
    r"ownership of|.{0,40}tenure|board composition|risk factors$|business$|overview$|"
    r"(?:form 10-k )?cross[- ]reference|financial review$|report of (?:independent|management)|management.{0,3}s report|"
    r"supplemental information|quantitative and qualitative)")


def command_compare(args):
    """Compare an existing run with the expected boundaries (no collection)."""
    _, _, out_dir, texts_dir = root_dirs(args)
    expected = json.loads(EXPECTED.read_text(encoding='utf-8'))
    if args.tickers:
        expected = {ticker: value for ticker, value in expected.items() if ticker in args.tickers}
    rows = compare(expected, out_dir, texts_dir)
    summary = {}
    for row in rows:
        summary[row['verdict']] = summary.get(row['verdict'], 0) + 1
    print('Verdicts: ' + ', '.join(f'{key} {value}' for key, value in sorted(summary.items())))
    for row in rows:
        if args.all or row['verdict'] not in ('at boundary', 'expected gap'):
            print(f"- {row['ticker']} {row['role']} {row['key']}: {row['verdict']} {row['detail']}")
    return 0


def command_worksheet(args):
    _, _, _, texts_dir = root_dirs(args)
    folder = texts_dir / args.ticker
    for path in sorted(folder.glob('*.txt')):
        text = path.read_text(encoding='utf-8')
        print(f'## {path.stem} ({len(text.split()):,} words)')
        counts = {}
        lines = list(_heading_lines(text))
        for index, (start, _, line) in enumerate(lines):
            if len(line) > 160 or not _WORKSHEET.match(line):
                continue
            key = norm(line)
            counts[key] = counts.get(key, 0) + 1
            nxt = norm(lines[index + 1][2])[:70] if index + 1 < len(lines) else ''
            print(f'{start:>8} #{counts[key]} {key[:100]!r} -> {nxt!r}')


def command_show(args):
    """Lines of one text around an offset (or the nth line equal to --line), each with its offset and nth count."""
    _, _, _, texts_dir = root_dirs(args)
    text = (texts_dir / args.ticker / f'{args.doc}.txt').read_text(encoding='utf-8')
    lines = list(_heading_lines(text))
    counts, numbered = {}, []
    for start, _, line in lines:
        key = norm(line)
        counts[key] = counts.get(key, 0) + 1
        numbered.append((start, counts[key], line))
    if args.grep:
        pattern = re.compile(args.grep)
        for start, nth, line in numbered:
            if len(line) <= 300 and pattern.search(line):
                print(f'{start:>8} #{nth} {norm(line)[:150]!r}')
        return 0
    at = int(args.offset or 0)
    index = max(0, next((number for number, (start, _, _) in enumerate(numbered) if start >= at), len(numbered)) - args.before)
    for start, nth, line in numbered[index:index + args.before + args.after]:
        print(f'{start:>8} #{nth} {norm(line)[:args.width]}')
    return 0


def command_validate(args):
    """Resolve every anchor of a boundary file and print what each recorded section starts and ends with."""
    _, _, _, texts_dir = root_dirs(args)
    data = json.loads(Path(args.file).read_text(encoding='utf-8'))
    entries = data.get(args.ticker, data) if isinstance(data, dict) else data
    bad = 0
    for entry in entries:
        label = f"{entry['role']}/{entry['key']}"
        if entry.get('gap'):
            print(f'{label}: gap ({entry["gap"]})')
            continue
        path = texts_dir / args.ticker / f"{entry.get('doc', entry['role'])}.txt"
        if not path.exists():
            print(f'{label}: NO TEXT {path.name}')
            bad += 1
            continue
        text = path.read_text(encoding='utf-8')
        for number, part in enumerate(entry.get('parts') or [entry], 1):
            start = find_line(text, part['start'])
            end = find_line(text, part['end']) if part.get('end') else None
            if start is None or (part.get('end') and end is None) or (end is not None and end <= start):
                print(f'{label} part {number}: BAD ANCHOR start={start} end={end}')
                bad += 1
                continue
            stop = end if end is not None else min(len(text), start + 1500)
            held = part.get('contains')
            print(f"{label} part {number}: {start}-{end} ({len(text[start:stop].split()):,} words)\n"
                  f"   FIRST {norm(text[start:start + 120])!r}\n   LAST  {norm(text[max(start, stop - 120):stop])!r}\n"
                  f"   NEXT  {norm(text[stop:stop + 80])!r}" +
                  (f"\n   HOLDS {held!r}: {norm(held) in norm(text[start:start + 3000]) if held else ''}" if held else ''))
    return 1 if bad else 0


def command_bands(args):
    _, _, out_dir, texts_dir = root_dirs(args)
    report = json.loads((out_dir / 'panel.json').read_text(encoding='utf-8'))
    good = {(row['ticker'], row['role'], row['key']) for row in report['boundaries'] if row['verdict'] == 'at boundary'}
    shares = {}
    for ticker, role, key in sorted(good):
        dossier = json.loads((out_dir / f'{ticker}.json').read_text(encoding='utf-8'))
        for doc in dossier['documents']:
            words = [section['full_words'] for section in doc['sections']
                     if doc['role'] == role and section['key'] == key and not section.get('same_as')]
            if words:  # a section in parts counts as the sum of its parts
                family = D.share_family(doc)
                shares.setdefault((key, family), []).append((sum(words) / max(1, doc['words']), ticker))
    bands = {}
    for (key, family), values in sorted(shares.items()):
        ordered = sorted(values)
        print(f"{key:28} {family:10} n={len(values):3} min={ordered[0][0]:.4f} ({ordered[0][1]}) "
              f"median={statistics.median(v for v, _ in values):.4f} max={ordered[-1][0]:.4f} ({ordered[-1][1]})")
        if key in BANDED:
            # Widened by half each side; by two thirds below and double above where the panel has fewer than five.
            low, high = (0.5, 1.5) if len(values) >= 5 else (1 / 3, 2.0)
            bands[(key, family)] = (round(ordered[0][0] * low, 4), round(min(1.0, ordered[-1][0] * high), 4))
    print('SHARE_BANDS = {')
    for (key, family), (low, high) in sorted(bands.items()):
        print(f"    ({key!r}, {family!r}): ({low}, {high}),")
    print('}')


_STAND_IN = ('the company describes its business and results in this paragraph of the filing which the panel fixture '
             'keeps only as a count of its words').split()
# Long lines a fixture keeps word for word: what the locators read inside prose (pointers, tenure statements, a CD&A
# titled by its first sentence, run-in headings).
_VERBATIM = re.compile(r'(?i)incorporated|refer\s+to|\bsee\b|appears?\s+on|pages?\s+\d|tenure|director\s+since|'
                       r'compensation\s+discussion|as\s+a\s+group|beneficial|more\s+than\s+(?:5|five)|'
                       r'^[A-Z][A-Z’\'&,\-() ]{3,150}\.\s|^[A-Z][\w’\'&\- ]{2,60}\.\s')


def trim(text, anchors=frozenset()):
    """Lines of ``text``: every line of 25 words or fewer, every line ``_VERBATIM`` names and every anchor line kept
    whole, other prose as {"w": words, "p": its first twelve words, "e": its last character}."""
    out = []
    for _, _, line in _heading_lines(text):
        words = line.split()
        if len(words) <= 25 or _VERBATIM.search(line) or norm(line) in anchors:
            out.append(line)
        else:
            out.append({'w': len(words), 'p': ' '.join(words[:12]), 'e': line[-1:]})
    return out


def expand(lines):
    """The text a trimmed fixture stands for: each stand-in prose line rebuilt with its word count and last mark."""
    out = []
    for line in lines:
        if isinstance(line, str):
            out.append(line)
            continue
        words = line['p'].split()
        filler = (_STAND_IN * (line['w'] // len(_STAND_IN) + 1))[:max(0, line['w'] - len(words))]
        rebuilt = ' '.join(words + filler)
        out.append(rebuilt + (line['e'] if line['e'] in '.:;!?)”"' and not rebuilt.endswith(line['e']) else ''))
    return '\n'.join(out)


class _NoNetwork:
    network_calls = 0

    def fetch_text(self, url):
        raise D.DossierFetchError('the panel slice reads no network')

    fetch_json = fetch_text


def slice_verdicts(payload):
    """{(role, key): (verdict, detail)} of one trimmed panel company: its annual report and exhibit 13 split by
    ``annual_sections``, its proxy by ``proxy_document``, each judged against the recorded boundaries."""
    collector = D._Collector(_NoNetwork(), (), {'peer': {}, 'earlier': {}}, 4, 3)
    texts, by_key = {}, {}
    for key, meta in payload['documents'].items():
        text = expand(meta['lines'])
        role = 'proxy' if key == 'proxy' else 'annual_report'
        doc = {'doc_id': f'D{len(collector.documents) + 1}', 'role': role, 'ticker': payload['ticker'],
               'issuer': payload['issuer'], 'form': meta['form'], 'exhibit': meta.get('exhibit'), 'sections': [],
               'words': len(text.split()), 'cleaned_text_sha256': D._sha(text), '_profile': payload.get('filer')}
        collector.documents.append(doc)
        collector.texts[doc['doc_id']] = text
        texts[doc['doc_id']] = text
        by_key[key] = doc
    row = {'accessionNumber': '0000000001-26-000001', 'form': (by_key.get('annual_report') or {}).get('form', '10-K'),
           'filingDate': '2026-01-01', 'reportDate': '2025-12-31'}
    company = {'ticker': payload['ticker'], 'cik': 1, 'issuer': payload['issuer'], 'profile': payload.get('filer')}
    collector.exhibits[row['accessionNumber']] = [(doc, texts[doc['doc_id']]) for key, doc in by_key.items()
                                                  if key.startswith('annual_report-EX-13')]
    if 'annual_report' in by_key:
        doc = by_key['annual_report']
        collector.annual_sections(doc, texts[doc['doc_id']], 'annual_report', company, row,
                                  ('business', 'risk_factors', 'mdna'))
    if 'proxy' in by_key:
        doc = by_key['proxy']
        collector.proxy_document(doc, texts[doc['doc_id']], payload['ticker'])
    dossier = {'documents': collector.documents, 'gaps': collector.gaps}
    keyed = {doc['doc_id']: text for doc_id, text in texts.items() for doc in collector.documents if doc['doc_id'] == doc_id}
    return {(entry['role'], entry['key']): judge(entry, dossier, keyed) for entry in payload['expected']}


def command_fixtures(args):
    _, _, out_dir, texts_dir = root_dirs(args)
    dest = Path(args.dest) if args.dest else FIXTURE_DIR
    dest.mkdir(parents=True, exist_ok=True)
    expected = json.loads(EXPECTED.read_text(encoding='utf-8'))
    for ticker in args.tickers:
        dossier = json.loads((out_dir / f'{ticker}.json').read_text(encoding='utf-8'))
        docs = {}
        for doc in dossier['documents']:
            path = texts_dir / ticker / f'{doc_key(doc)}.txt'
            if doc['role'] not in TEXT_ROLES or not path.exists():
                continue
            text = path.read_text(encoding='utf-8')
            anchors = {norm(part[side]['line']) for entry in expected.get(ticker, []) for part in entry.get('parts') or [entry]
                       for side in ('start', 'end') if isinstance(part.get(side), dict)}
            docs[doc_key(doc)] = {'form': doc['form'], 'exhibit': doc.get('exhibit'), 'url': doc['url'],
                                  'lines': trim(text, anchors)}
        payload = {'ticker': ticker, 'issuer': dossier['issuer'], 'filer': dossier.get('filer'),
                   'expected': expected.get(ticker, []), 'documents': docs}
        verdicts = slice_verdicts(payload)
        payload['verdicts'] = [[role, key, verdict] for (role, key), (verdict, _) in sorted(verdicts.items())]
        raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        (dest / f'{ticker}.json.gz').write_bytes(gzip.compress(raw, mtime=0))
        print(ticker, f'{len(raw):,} bytes', ' '.join(f'{key}={verdict}' for (_, key), (verdict, _) in sorted(verdicts.items())))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('run', 'compare', 'worksheet', 'show', 'validate', 'bands', 'fixtures'):
        command = sub.add_parser(name)
        command.add_argument('--root')
        command.add_argument('--run')
        if name == 'show':
            command.add_argument('ticker')
            command.add_argument('doc')
            command.add_argument('offset', nargs='?')
            command.add_argument('--grep')
            command.add_argument('--before', type=int, default=5)
            command.add_argument('--after', type=int, default=25)
            command.add_argument('--width', type=int, default=160)
        elif name == 'compare':
            command.add_argument('--all', action='store_true')
            command.add_argument('tickers', nargs='*')
        elif name == 'validate':
            command.add_argument('ticker')
            command.add_argument('--file', required=True)
        elif name == 'run':
            command.add_argument('--live', action='store_true')
            command.add_argument('--jobs', type=int, default=6)
            command.add_argument('--texts', action='store_true')
            command.add_argument('tickers', nargs='*')
        elif name == 'worksheet':
            command.add_argument('ticker')
        elif name == 'fixtures':
            command.add_argument('--dest')
            command.add_argument('tickers', nargs='+')
    args = parser.parse_args(argv)
    return {'run': command_run, 'compare': command_compare, 'worksheet': command_worksheet, 'show': command_show, 'validate': command_validate, 'bands': command_bands,
            'fixtures': command_fixtures}[args.command](args)


if __name__ == '__main__':
    sys.exit(main())

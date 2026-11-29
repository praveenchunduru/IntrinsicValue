"""Fifteen-year reported history and segment breakdown for one SEC filer.

``collect_history(cik, cache_dir=...)`` reads two public SEC sources and makes
no other request: the company-facts record (one call, or the payload the
pipeline already holds) for the annual record, and each annual report's XBRL
for the segment note (the inline primary document from 2019, the EX-101.INS
instance named in the filing index before that). Every value names the filing
it came from. Nothing is estimated: a value the filings do not tag is a gap,
and a figure a later filing restated is kept beside the restated one.

A hand-built Walmart filings pack (2026-11-28 prototype, fiscal 2012-2026)
needed exactly this; the module reproduces its 360 segment, tie-out and
consolidated values and all 53 of its recasts from XBRL alone.

Output (JSON-serializable; amounts as reported, in units, not millions)::

    schema, cik, entity (the submissions index's registrant name), entity_source, companyfacts_entity,
    sic, sic_description, issuer_kind: {kind: bank|insurer|broker_dealer|operating, financial, basis, sic},
    as_of, generated_at, companyfacts_url
    fiscal_years: [{fiscal_year, start, end, days, fifty_three_weeks}]   oldest first; label = issuer's own
    period_changes: [{between, earlier_end, later_start, later_end, days_between_ends,
                      days_outside_fiscal_years, transition_period?: {start, end, days, form,
                      accession, filed, filing_url}, note}]    fiscal-year-end changes
    fiscal_year_label_offset                               issuer label minus calendar year of the end
    available_fiscal_years: {first, last}                  everything company facts hold
    predecessors: [{cik, entity, companyfacts_url}]        only with predecessor_ciks
    annual:
      currency
      issuer_kind
      lines: {line: {kind: duration|instant, unit, concepts: [preference order],
                     values: {fy: amount}, sources: {fy: {concept, accession, form, filed,
                     filing_url, registrant_cik?, depreciation_only?, split_factor_to_latest_basis?,
                     derived_from?, basis?, later_rounded_reading?}
                     | {derived: formula}},
                     concept_changes?: [{from, to, last_year_before, first_year}],
                     values_split_adjusted?: {fy: amount}}}
         operating_income also carries checks: {fy: {status: consistent|unverified|not_carried|
         not_meaningful, tests, reason}} and not_carried: {fy: {value, source, status, reason}}:
         a segment or non-GAAP total tagged OperatingIncomeLoss, or a bank's or insurer's, is
         never in values.
         lines: revenue, cost_of_revenue, gross_profit, research_and_development,
         selling_general_administrative, selling_and_marketing, general_and_administrative,
         operating_expenses, total_costs_and_expenses, operating_income,
         depreciation_amortization, amortization_acquired_intangibles, interest_expense,
         interest_income, interest_net, pretax_income, income_tax_expense, deferred_tax_expense,
         net_income_including_noncontrolling, net_income (attributable to the parent),
         diluted_shares, diluted_eps, operating_cash_flow, capital_expenditure,
         preferred_dividends, net_income_to_common (derived), shares_outstanding,
         stock_compensation, dividends, repurchases, acquisitions, the balance lines
         (current_assets, inventory, property_plant_equipment, liabilities, long_term_debt,
         long_term_debt_noncurrent, finance and operating lease lines, equity,
         equity_including_noncontrolling, noncontrolling_interest, preferred_stock), every roic.INSTANTS
         component (assets, current_liabilities, cash, securities, investments,
         goodwill, intangibles, operating_lease_liability, ...) and total_debt (derived)
      restatements: [{line, fiscal_year, kind: restatement|split|rounding, first_reported: {value, ...source},
                      latest: {value, ...source}, value_used, difference, concept_changed,
                      versions: [{value, ...source, change?}]}]
      splits: [{first_filed_on_new_basis, factor}]           factors snapped to simple ratios
      gaps: [{line, fiscal_year, reason}]                    every line-year left blank
    segments:
      filings: [{accession, cik, form, filed, report_date, fiscal_year, status: read|no_xbrl|
                 unavailable, index_url, document_url, document_kind: inline_xbrl|xml_instance|
                 extracted_instance, fact_count, segment_axis: business|geographic, note?,
                 conflicting_facts?}]
      members: {canonical member: {label, role: segment|reconciling|superseded, aliases,
                first_year, last_year}}
      member_mappings: [{member, mapped_to, linked_via, evidence: equal_values|same_name|
                         sole_reconciling_item, detail, matching_values?, lines?, last_filing_using_it,
                         last_filed}]
      lines: {revenue|operating_income|assets|capital_expenditure|depreciation_amortization:
              {unit, basis: {fy: {filing, filed, form, concept, level}},
               members | reconciling | superseded: {canonical: {label, values: {fy: amount},
                 sources: {fy: {accession, form, filed, document_url, concept, member, dimensions}},
                 versions: {fy: [{value, accession, filed, concept, member, decimals}]}}}}}
      tie_out: {line: {fy: {filing, filed, level, concept, segments_sum, segment_count,
                reconciling_items, total, consolidated, consolidated_concept, difference,
                ties: exact|within_rounding|explained|false|null, explained_by?,
                unexplained_difference?, reconciling_items_left_out?, segments_subtotal_reported?,
                annual_record?, annual_record_difference?, consolidated_note?}}}
      tie_failures: [{line, fiscal_year, difference, filing}]
      restatements: [{line, member, label, role, fiscal_year, kind: restatement|rounding,
                      first_reported, latest, difference, versions}]
      breaks: [{line, between: [fy, fy + 1], kind: restatement|reorganization|unverified|gap,
                earlier_basis, later_basis, restated_values?, scope?: segments|reconciling_items_only,
                segments_added?, segments_removed?, concept_change?, concepts?,
                rounding_only?, reconciling_total_not_compared?, note}]
      gaps: [{line, fiscal_year | fiscal_years, reason} | {filing, reason}]
    retrieval: {network_requests, cache_hits, stale_indexes_reused, offline}
    gaps: [{reason}]

Selection rules. Each fiscal year takes the value of the latest filing that
reports it (the most precise reading where later filings only rounded it);
every earlier reading is kept as a version, and each change is classed as
rounding, a stock split or a restatement. Concept lists are the package's own
(evidence_tables, roic), with total revenue net of interest expense (banks)
after total revenues and retired taxonomy concepts after them; net income falls
back to ProfitLoss less the noncontrolling share. peers.py reads revenue,
operating income, net income and preferred dividends through the same rules.
Tagged operating income is carried only where it is the income statement's
(check_operating_income), and never for a bank or insurer (issuer_kind). For
segments, each filing is read on its own: the segment-axis members (plus a
neutral operating-segments qualifier; the geographic axis where a filing tags
its segments only there), reconciling items (standard reconciling members, or
names made only of reconciling words: corporate, eliminations, unallocated),
and segment groups where a filer reports income only by group (Microsoft,
fiscal 2014-2015). The concept and level used are the ones that tie to the same
filing's consolidated total; a remaining difference is explained only by up to
three reconciling items of that line, else reported as unexplained. A series
breaks where the filing that supplies a year shows the next year differently
from the filing that supplies that next year (beyond rounding): the earlier year
was never restated onto the later basis.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import io
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request
import xml.etree.ElementTree as ET

from . import evidence_tables, roic
from .research import _FilingIndex, _InlineFactParser, _inline_number
from .sec_http import MAX_SOURCE_BYTES, SEC_HOSTS, open_http

SCHEMA = 'intrinsicvalue.history/1'
DEFAULT_YEARS = 15
ARCHIVES = 'https://www.sec.gov/Archives/edgar/data'
SUBMISSIONS = 'https://data.sec.gov/submissions'
COMPANYFACTS = 'https://data.sec.gov/api/xbrl/companyfacts'
# Annual reports whose XBRL carries the segment note. Amendments are read too:
# a 10-K/A that restates the statements is the latest filing for its years, and
# one that only amends Part III carries no segment facts and changes nothing.
SEGMENT_FORMS = frozenset({'10-K', '10-K/A', '10-KT', '10-KT/A', '20-F', '20-F/A', '40-F', '40-F/A'})
ANNUAL_FORMS = frozenset(evidence_tables.ANNUAL_FORMS | {'10-KT', '10-KT/A'})
ANNUAL_DAYS = (350, 380)
# Mutable SEC indexes (submissions, company facts) are reused from the cache for
# this long; filing documents never change and are reused indefinitely.
INDEX_MAX_AGE_HOURS = 24
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
RETRY_WAITS = (2, 6)


class HistoryUnavailable(RuntimeError):
    """A document needed for the history could not be retrieved or read."""


# ---------------------------------------------------------------------------
# Retrieval: sec.gov only, bounded, cached on disk.

def _check_url(url):
    parts = urlsplit(url)
    if (parts.scheme != 'https' or parts.hostname not in SEC_HOSTS or parts.username or parts.password or
            parts.port not in (None, 443) or parts.query or parts.fragment):
        raise ValueError('History retrieval is limited to plain HTTPS sec.gov URLs')
    segments = [segment for segment in parts.path.split('/') if segment]
    if not segments or any(segment in ('.', '..') or not re.fullmatch(r'[A-Za-z0-9._-]{1,200}', segment)
                           for segment in segments):
        raise ValueError('Unexpected SEC document path')
    return parts.hostname, segments


def _limit_text(limit):
    return f'{limit // 1_000_000} MB'


def fetch_sec(url, max_bytes=MAX_SOURCE_BYTES):
    """Bytes of one sec.gov document within the size limit (the package's 20 MB unless raised).

    The SEC user agent and request pacing come from ``sec_http.open_http``
    (a quarter second between requests). HTTP 429 and 5xx are retried twice
    after a pause; no response body is ever echoed.
    """
    _check_url(url)
    max_bytes = _max_bytes(max_bytes)
    for attempt in range(len(RETRY_WAITS) + 1):
        try:
            with open_http(Request(url, headers={'Accept': 'application/json, text/html, application/xml, */*'}),
                           timeout=60) as response:
                if urlsplit(response.geturl()).hostname not in SEC_HOSTS:
                    raise HistoryUnavailable('SEC document redirected outside sec.gov')
                raw = response.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise HistoryUnavailable(f'SEC document exceeds the {_limit_text(max_bytes)} source limit '
                                         '(collect_history(max_document_bytes=...) raises it)')
            return raw
        except HTTPError as error:
            if error.code in RETRY_STATUS and attempt < len(RETRY_WAITS):
                time.sleep(RETRY_WAITS[attempt])
                continue
            raise HistoryUnavailable(f'SEC HTTP {error.code}') from None
        except (URLError, TimeoutError, OSError) as error:
            if attempt < len(RETRY_WAITS):
                time.sleep(RETRY_WAITS[attempt])
                continue
            raise HistoryUnavailable(f'SEC document unavailable ({type(error).__name__})') from None
    raise HistoryUnavailable('SEC document unavailable')


# The largest bank 10-Ks (JPMorgan 2011-2019, Bank of America 2011-2018) run past the
# package's 20 MB source limit; the caller may raise it for sec.gov documents up to this.
MAX_DOCUMENT_BYTES_CEILING = 250_000_000


def _max_bytes(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 1_000_000 <= value <= MAX_DOCUMENT_BYTES_CEILING:
        raise ValueError(f'max_document_bytes must be an integer from 1,000,000 to {MAX_DOCUMENT_BYTES_CEILING:,}')
    return value


class _Retriever:
    """Cache-first access to sec.gov documents under a caller-supplied folder."""

    def __init__(self, cache_dir, fetch=None, offline=False, index_max_age_hours=INDEX_MAX_AGE_HOURS,
                 max_bytes=MAX_SOURCE_BYTES):
        self.root = Path(cache_dir)
        self.max_bytes = _max_bytes(max_bytes)
        self.fetch = fetch or (lambda url: fetch_sec(url, self.max_bytes))
        self.offline = bool(offline)
        self.max_age = float(index_max_age_hours) * 3600
        self.network_requests = 0
        self.cache_hits = 0
        self.stale_reuse = []

    def path(self, url):
        host, segments = _check_url(url)
        return self.root.joinpath(host, *segments)

    def get(self, url, *, mutable=False):
        path = self.path(url)
        if path.is_file():
            fresh = not mutable or self.offline or time.time() - path.stat().st_mtime <= self.max_age
            if fresh:
                self.cache_hits += 1
                return path.read_bytes()
        if self.offline:
            raise HistoryUnavailable('not in the history cache (offline run)')
        try:
            raw = self.fetch(url)
        except (HistoryUnavailable, RuntimeError, OSError, ValueError):
            if path.is_file():
                # A stale index is better than none; the output says it was reused.
                self.stale_reuse.append(url)
                self.cache_hits += 1
                return path.read_bytes()
            raise
        if not isinstance(raw, (bytes, bytearray)) or len(raw) > self.max_bytes:
            raise HistoryUnavailable(f'SEC document is not bytes within the {_limit_text(self.max_bytes)} source limit '
                                     '(collect_history(max_document_bytes=...) raises it)')
        self.network_requests += 1
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + '.part')
        temporary.write_bytes(bytes(raw))
        os.replace(temporary, path)
        return bytes(raw)

    def json(self, url, *, mutable=False):
        try:
            return json.loads(self.get(url, mutable=mutable))
        except ValueError:
            raise HistoryUnavailable('SEC JSON response could not be decoded') from None


# ---------------------------------------------------------------------------
# Filing list from the SEC submissions index.

def _cik(value):
    text = str(value).strip()
    if isinstance(value, bool) or not re.fullmatch(r'[0-9]{1,10}', text) or int(text) <= 0:
        raise ValueError('CIK must be a positive integer of at most ten digits')
    return int(text)


def validate_as_of(as_of):
    """``as_of`` as a YYYY-MM-DD string, or None. Anything else raises ValueError.

    A non-ISO string compared as text would silently disable the filing-date
    filter (JPMorgan with '31/12/2020' returned fiscal 2025).
    """
    if as_of is None:
        return None
    if isinstance(as_of, date) and not isinstance(as_of, datetime):
        return as_of.isoformat()
    if isinstance(as_of, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', as_of.strip()):
        try:
            return date.fromisoformat(as_of.strip()).isoformat()
        except ValueError:
            pass
    raise ValueError('as_of must be a date or a YYYY-MM-DD string')


def _day(value):
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _submission_rows(block):
    """Validated filing rows of one submissions block (``recent`` or an older page)."""
    rows = []
    forms = block.get('form') if isinstance(block, dict) else None
    if not isinstance(forms, list):
        return rows
    for index, form in enumerate(forms):
        try:
            row = {'form': form, 'accession': block['accessionNumber'][index], 'filed': block['filingDate'][index],
                   'report_date': block['reportDate'][index], 'primary_document': block['primaryDocument'][index],
                   'is_xbrl': bool(block.get('isXBRL', [0] * len(forms))[index]),
                   'is_inline': bool(block.get('isInlineXBRL', [0] * len(forms))[index])}
        except (KeyError, IndexError, TypeError):
            continue
        if (form not in SEGMENT_FORMS or not isinstance(row['accession'], str) or
                not re.fullmatch(r'\d{10}-\d{2}-\d{6}', row['accession']) or not _day(row['filed'])):
            continue
        if not isinstance(row['primary_document'], str) or not re.fullmatch(r'[A-Za-z0-9._-]{1,200}', row['primary_document']):
            row['primary_document'] = None
        if not _day(row['report_date']):
            row['report_date'] = None
        rows.append(row)
    return rows


def annual_filings(cik, retriever, *, earliest=None, as_of=None):
    """Annual reports (10-K, 20-F, 40-F and amendments) from the submissions index, oldest first.

    Older pages of the index are fetched only while the filings they hold could
    fall on or after ``earliest`` (an ISO date).
    """
    cik = _cik(cik)
    base = f'{SUBMISSIONS}/CIK{cik:010d}.json'
    submissions = retriever.json(base, mutable=True)
    if not isinstance(submissions, dict) or _cik(submissions.get('cik', cik)) != cik:
        raise HistoryUnavailable('SEC submissions index does not match the requested CIK')
    filings = submissions.get('filings') or {}
    rows = _submission_rows(filings.get('recent') or {})
    for page in filings.get('files') or []:
        name, start = (page.get('name'), page.get('filingTo')) if isinstance(page, dict) else (None, None)
        if not isinstance(name, str) or not re.fullmatch(r'CIK\d{10}-submissions-\d{3}\.json', name):
            continue
        if earliest and _day(start) and start < earliest:
            continue
        rows.extend(_submission_rows(retriever.json(f'{SUBMISSIONS}/{name}', mutable=True)))
    unique = {row['accession']: row for row in rows}
    selected = [row for row in unique.values() if not as_of or row['filed'] <= as_of]
    selected.sort(key=lambda row: (row['filed'], row['accession']))
    return submissions.get('name'), selected


def submissions_identity(cik, retriever):
    """{'name', 'sic', 'sic_description'} from the SEC submissions index (the registrant's own name)."""
    cik = _cik(cik)
    submissions = retriever.json(f'{SUBMISSIONS}/CIK{cik:010d}.json', mutable=True)
    if not isinstance(submissions, dict) or _cik(submissions.get('cik', cik)) != cik:
        raise HistoryUnavailable('SEC submissions index does not match the requested CIK')
    name = submissions.get('name')
    sic = str(submissions.get('sic') or '').strip()
    return {'name': name.strip() if isinstance(name, str) and name.strip() else None,
            'sic': sic if re.fullmatch(r'\d{4}', sic) else None,
            'sic_description': submissions.get('sicDescription') if isinstance(submissions.get('sicDescription'), str) else None}


def _folder(cik, accession):
    return f'{ARCHIVES}/{int(cik)}/{accession.replace("-", "")}/'


def filing_index_url(cik, accession):
    return _folder(cik, accession) + accession + '-index.htm'


# ---------------------------------------------------------------------------
# XBRL facts: inline primary document or XML instance, one shape for both.

_STANDARD_PREFIXES = (('http://fasb.org/us-gaap/', 'us-gaap'), ('http://xbrl.us/us-gaap/', 'us-gaap'),
                      ('http://fasb.org/srt/', 'srt'), ('http://xbrl.sec.gov/dei/', 'dei'),
                      ('http://xbrl.sec.gov/country/', 'country'), ('http://xbrl.ifrs.org/taxonomy/', 'ifrs-full'),
                      ('http://xbrl.sec.gov/currency/', 'currency'), ('http://xbrl.sec.gov/exch/', 'exch'),
                      ('http://xbrl.sec.gov/stpr/', 'stpr'))


def _canonical_prefix(prefix, namespaces):
    uri = namespaces.get(prefix) or namespaces.get(prefix.lower()) or ''
    for start, canonical in _STANDARD_PREFIXES:
        if uri.startswith(start):
            return canonical
    return prefix.lower() if prefix.lower() in {'us-gaap', 'srt', 'dei', 'country', 'ifrs-full'} else prefix


def _qname(text, namespaces):
    """'prefix:Local' with standard taxonomies under their usual prefixes, or None."""
    if not isinstance(text, str):
        return None
    text = text.strip()
    match = re.fullmatch(r'([A-Za-z_][\w.-]*):([A-Za-z_][\w.-]*)', text)
    if not match:
        return None
    return _canonical_prefix(match.group(1), namespaces) + ':' + match.group(2)


def _local(qname):
    return qname.split(':', 1)[-1] if isinstance(qname, str) else ''


def _decimal(text):
    try:
        value = Decimal(text)
    except (InvalidOperation, TypeError, ValueError):
        return None
    return value if value.is_finite() else None


def _decimals(text):
    if isinstance(text, str) and re.fullmatch(r'-?\d{1,2}', text.strip()):
        return int(text)
    return None


def _unit_from_measures(simple, numerator, denominator, namespaces):
    def measure(text):
        name = _qname(text, namespaces) if isinstance(text, str) and ':' in text else None
        if name and re.fullmatch(r'iso4217:[A-Z]{3}', text.strip()):
            return text.strip().split(':')[1]
        if name and _local(name) == 'shares':
            return 'shares'
        if isinstance(text, str) and re.fullmatch(r'iso4217:[A-Z]{3}', text.strip()):
            return text.strip().split(':')[1]
        return None
    if len(simple) == 1 and not numerator and not denominator:
        return measure(simple[0])
    if not simple and len(numerator) == 1 and len(denominator) == 1:
        top, bottom = measure(numerator[0]), measure(denominator[0])
        if top and top != 'shares' and bottom == 'shares':
            return top + '/shares'
    return None


def _keep(concept, dims):
    """Facts the history reads: nondimensional, on one axis, or on the segment or consolidation axes."""
    return len(dims) <= 1 or any(_local(axis) in SEGMENT_AXES or _local(axis) == CONSOLIDATION_AXIS for axis in dims)


def parse_instance(raw, max_bytes=MAX_SOURCE_BYTES):
    """Numeric facts of an XBRL instance document (EX-101.INS or the SEC's extracted instance).

    Returns ``[{'concept', 'dims', 'start', 'end', 'instant', 'value', 'decimals', 'unit'}]``
    with ``value`` an exact Decimal string. Documents declaring a DTD or entities are refused.
    """
    if not isinstance(raw, (bytes, bytearray)):
        raise ValueError('XBRL instance must be bytes')
    if len(raw) > max_bytes:
        raise ValueError(f'XBRL instance exceeds the {_limit_text(max_bytes)} source limit')
    if re.search(rb'<!(?:DOCTYPE|ENTITY)', raw[:200000]) or b'<!ENTITY' in raw:
        raise ValueError('XBRL instance declares a DTD or entities')
    namespaces = {}
    try:
        for _, (prefix, uri) in ET.iterparse(io.BytesIO(raw), events=('start-ns',)):
            namespaces.setdefault(prefix, uri)
        root = ET.fromstring(bytes(raw))
    except ET.ParseError:
        raise ValueError('XBRL instance is not well-formed XML') from None
    xbrli = '{http://www.xbrl.org/2003/instance}'
    xbrldi = '{http://xbrl.org/2006/xbrldi}'
    contexts, units = {}, {}
    for context in root.iter(xbrli + 'context'):
        dims, typed = {}, False
        for member in context.iter(xbrldi + 'explicitMember'):
            axis, value = _qname(member.get('dimension'), namespaces), _qname(member.text, namespaces)
            if axis and value:
                dims[axis] = value
            else:
                typed = True
        if any(True for _ in context.iter(xbrldi + 'typedMember')):
            typed = True
        period = context.find(xbrli + 'period')
        if period is None:
            continue
        values = {child.tag.rsplit('}', 1)[-1]: (child.text or '').strip() for child in period}
        contexts[context.get('id')] = {'dims': dims, 'typed': typed, 'start': values.get('startDate'),
                                       'end': values.get('endDate') or values.get('instant'),
                                       'instant': values.get('instant')}
    for unit in root.iter(xbrli + 'unit'):
        simple = [(m.text or '') for m in unit.findall(xbrli + 'measure')]
        divide = unit.find(xbrli + 'divide')
        numerator = [(m.text or '') for m in divide.find(xbrli + 'unitNumerator').findall(xbrli + 'measure')] if divide is not None else []
        denominator = [(m.text or '') for m in divide.find(xbrli + 'unitDenominator').findall(xbrli + 'measure')] if divide is not None else []
        units[unit.get('id')] = _unit_from_measures(simple, numerator, denominator, namespaces)
    uri_prefix = {}
    for prefix, uri in namespaces.items():
        uri_prefix.setdefault(uri, prefix)
    facts = []
    for element in root:
        context_id = element.get('contextRef')
        if context_id is None or not element.tag.startswith('{'):
            continue
        uri, local = element.tag[1:].split('}', 1)
        if element.get('{http://www.w3.org/2001/XMLSchema-instance}nil') in ('true', '1'):
            continue
        context = contexts.get(context_id)
        unit = units.get(element.get('unitRef'))
        value = _decimal((element.text or '').strip())
        if context is None or context['typed'] or unit is None or value is None:
            continue
        concept = _canonical_prefix(uri_prefix.get(uri, ''), namespaces) + ':' + local
        if not _keep(concept, context['dims']):
            continue
        facts.append(_fact(concept, context, value, _decimals(element.get('decimals')), unit))
    return facts


def _fact(concept, context, value, decimals, unit):
    instant = context.get('instant')
    return {'concept': concept, 'dims': dict(context['dims']), 'start': None if instant else context.get('start'),
            'end': instant or context.get('end'), 'instant': bool(instant), 'value': value,
            'decimals': decimals, 'unit': unit}


class _AllFacts(_InlineFactParser):
    """research's inline parser, reading every numeric fact rather than a fixed concept list."""

    def _selected(self, name):
        return isinstance(name, str) and re.fullmatch(r'[A-Za-z_][\w.-]*:[A-Za-z_][\w.-]*', name) is not None


def parse_inline(document, max_bytes=MAX_SOURCE_BYTES):
    """Numeric facts of an inline XBRL document, in the shape of ``parse_instance``.

    The number rules (scale, sign, formats, exclusions) are research.py's.
    """
    if isinstance(document, (bytes, bytearray)):
        document = bytes(document).decode('utf-8', errors='replace')
    if not isinstance(document, str):
        raise ValueError('Inline XBRL document must be text')
    if len(document.encode()) > max_bytes:
        raise ValueError(f'Inline XBRL document exceeds the {_limit_text(max_bytes)} source limit')
    parser = _AllFacts(document)
    parser.feed(document)
    namespaces = dict(parser.namespaces)
    contexts = {}
    for context_id, context in parser.contexts.items():
        dims, typed = {}, False
        for axis, member in context.get('members', {}).items():
            axis_name, member_name = _qname(axis, namespaces), _qname(member, namespaces)
            if axis_name and member_name:
                dims[axis_name] = member_name
            else:
                typed = True
        period = context.get('period', {})
        contexts[context_id] = {'dims': dims, 'typed': typed, 'start': period.get('start_date'),
                                'end': period.get('end_date') or period.get('instant'), 'instant': period.get('instant')}
    units = {unit_id: _unit_from_measures(unit['simple'], unit['numerator'], unit['denominator'], namespaces)
             for unit_id, unit in parser.units.items()}
    facts = []
    for frame in parser.facts:
        attrs = frame['attrs']
        context = contexts.get(attrs.get('contextref'))
        unit = units.get(attrs.get('unitref'))
        if context is None or context['typed'] or unit is None:
            continue
        _, exact, status = _inline_number(''.join(frame['parts']).strip(), attrs)
        value = _decimal(exact) if status in ('parsed', 'explicit_zero_transform') else None
        concept = _qname(attrs.get('name'), namespaces)
        if value is None or concept is None or not _keep(concept, context['dims']):
            continue
        facts.append(_fact(concept, context, value, _decimals(attrs.get('decimals')), unit))
    return facts


def _index_documents(index_html):
    """[(type, description, document name)] from an EDGAR filing index page."""
    parser = _FilingIndex()
    parser.feed(index_html)
    found = []
    for row in parser.rows:
        cells = row['cells']
        href = row.get('href') or ''
        name = href.rsplit('/', 1)[-1] if href else ''
        if len(cells) >= 4 and re.fullmatch(r'[A-Za-z0-9._-]{1,200}', name or ''):
            found.append((cells[3].strip().upper(), cells[1].strip().upper(), name))
    return found


def filing_facts(cik, filing, retriever):
    """(facts, document record) for one annual filing; raises HistoryUnavailable.

    Inline filings are read from their primary document with research.py's
    parser; when that document is over the size limit or yields no facts, the
    SEC's extracted instance from the filing index is read instead. Older
    filings are read from the EX-101.INS instance named in the filing index.
    """
    folder = _folder(cik, filing['accession'])
    tried = []
    if filing.get('is_inline') and filing.get('primary_document'):
        url = folder + filing['primary_document']
        try:
            facts = parse_inline(retriever.get(url), getattr(retriever, 'max_bytes', MAX_SOURCE_BYTES))
            if facts:
                return facts, {'kind': 'inline_xbrl', 'url': url}
            tried.append('the inline primary document held no numeric facts')
        except (HistoryUnavailable, ValueError) as error:
            tried.append(f'the inline primary document was unreadable ({error})')
    index_url = filing_index_url(cik, filing['accession'])
    try:
        documents = _index_documents(retriever.get(index_url).decode('utf-8', errors='replace'))
    except HistoryUnavailable as error:
        raise HistoryUnavailable('; '.join(tried + [f'the filing index was unavailable ({error})'])) from None
    choice = next(((name, 'xml_instance') for kind, _, name in documents if kind == 'EX-101.INS'), None)
    if choice is None:
        choice = next(((name, 'extracted_instance') for kind, description, name in documents
                       if 'EXTRACTED XBRL INSTANCE' in description or name.endswith('_htm.xml')), None)
    if choice is None:
        raise HistoryUnavailable('; '.join(tried + ['the filing index lists no XBRL instance']))
    url = folder + choice[0]
    try:
        facts = parse_instance(retriever.get(url), getattr(retriever, 'max_bytes', MAX_SOURCE_BYTES))
    except ValueError as error:
        raise HistoryUnavailable('; '.join(tried + [f'the XBRL instance was unreadable ({error})'])) from None
    return facts, {'kind': choice[1], 'url': url, 'index_url': index_url}


SEGMENT_AXES = frozenset({'StatementBusinessSegmentsAxis', 'SegmentsAxis'})
CONSOLIDATION_AXIS = 'ConsolidationItemsAxis'


# ---------------------------------------------------------------------------
# Numbers.

def _plain(value):
    """A Decimal as the int or float that JSON carries."""
    if value is None:
        return None
    value = Decimal(value)
    return int(value) if value == value.to_integral_value() else float(value)


def _number(raw):
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str, Decimal)):
        return None
    return _decimal(str(raw))


def _days(start, end):
    first, last = _day(start), _day(end)
    return (last - first).days if first and last else None


def _annual(start, end):
    days = _days(start, end)
    return days is not None and ANNUAL_DAYS[0] <= days <= ANNUAL_DAYS[1]


# ---------------------------------------------------------------------------
# Concept lists and rules shared with peers.py. Both modules read revenue, net
# income, preferred dividends and operating income through these, so one
# company gives the same figures in each.

def _insert_after(concepts, anchor, extra):
    items = list(concepts)
    position = items.index(anchor) + 1 if anchor in items else len(items)
    return tuple(items[:position] + [name for name in extra if name not in items] + items[position:])


# Banks report total net revenue as RevenuesNetOfInterestExpense (Wells Fargo from
# fiscal 2020, Goldman Sachs throughout); it follows total revenues in the order.
REVENUE = _insert_after(evidence_tables.REVENUE, 'Revenues', ('RevenuesNetOfInterestExpense',))
# Totals selected over a narrower revenue concept that is below them (evidence_tables' rule).
REVENUE_TOTALS = ('Revenues', 'RevenuesNetOfInterestExpense')
NET_INCOME = tuple(evidence_tables.DURATIONS['net_income'])
# Net income where NetIncomeLoss is not tagged (Broadcom fiscal 2019-2021 and 2025, Oshkosh
# fiscal 2016-2025, Travelers 2011-2012, Monster): ProfitLoss less the noncontrolling
# interests' share, used only where that share is tagged or no noncontrolling interest is.
NET_INCOME_FALLBACK = ('ProfitLoss', 'NetIncomeLossAttributableToNoncontrollingInterest')
NONCONTROLLING_BALANCES = ('MinorityInterest', 'RedeemableNoncontrollingInterestEquityCarryingAmount')
# Preferred dividends that net income to common deducts. JPMorgan and Citigroup tag them as
# DividendsPreferredStock, Bank of America and Wells Fargo as PreferredStockDividendsAndOtherAdjustments.
PREFERRED_DIVIDENDS = ('PreferredStockDividendsIncomeStatementImpact', 'PreferredStockDividendsAndOtherAdjustments',
                       'DividendsPreferredStock', 'DividendsPreferredStockCash')
# Preferred stock on the balance sheet. JPMorgan and Bank of America tag it with its paid-in capital.
PREFERRED_BALANCES = ('PreferredStockValue', 'PreferredStockValueOutstanding', 'PreferredStockIncludingAdditionalPaidInCapital',
                      'PreferredStockIncludingAdditionalPaidInCapitalNetOfDiscount')


# ---------------------------------------------------------------------------
# Banks and insurers: the measures that mean something for them.

FINANCIAL_KINDS = frozenset({'bank', 'insurer', 'broker_dealer'})
INSURANCE_LIABILITIES = ('LiabilityForClaimsAndClaimsAdjustmentExpense', 'LiabilityForFuturePolicyBenefits',
                         'LiabilityForUnpaidClaimsAndClaimsAdjustmentExpenseNet')
FINANCIAL_LEVERAGE = 4.0
STRUCTURE_SHARE = .10


def _latest_instant(gaap, concept, as_of=None, end=None):
    best = None
    for unit, row in _rows(gaap, concept, as_of=as_of):
        if 'start' in row or len(unit) != 3 or (end and row['end'] != end):
            continue
        if best is None or (row['end'], row['filed']) > (best['end'], best['filed']):
            best = row
    return best


def issuer_kind(gaap, sic=None, as_of=None):
    """{'kind': bank | insurer | broker_dealer | operating, 'financial', 'basis', 'sic'} by SIC code and statement structure.

    Deposits and policy liabilities are how banks and insurers fund themselves,
    so enterprise value, EV multiples, operating income and ROIC do not mean for
    them what they mean for an operating company. SIC 6000-6199 (depository and
    credit institutions) is a bank and 6300-6399 (insurance carriers) an insurer;
    6200-6299 (brokers, dealers, advisers) counts only with a broker-dealer
    balance sheet (liabilities at least four times equity), so an asset manager
    keeps its EV multiples. Outside those codes, deposits or insurance reserves of
    a tenth of liabilities mark a bank or an insurer.
    """
    code = int(sic) if isinstance(sic, str) and re.fullmatch(r'\d{4}', sic) else None
    liabilities = _latest_instant(gaap, 'Liabilities', as_of)
    total = float(liabilities['val']) if liabilities and liabilities['val'] > 0 else None
    end = liabilities['end'] if liabilities else None

    def share(concepts):
        found = [_latest_instant(gaap, concept, as_of, end) for concept in concepts] if end else []
        amount = sum(float(row['val']) for row in found if row)
        return amount / total if total else 0.0
    deposits = share(('Deposits',))
    reserves = share(INSURANCE_LIABILITIES)
    equity = _latest_instant(gaap, 'StockholdersEquity', as_of, end) if end else None
    leverage = total / float(equity['val']) if total and equity and equity['val'] > 0 else None
    result = {'sic': f'{code:04d}' if code else None}
    if code is not None and 6000 <= code <= 6199:
        return dict(result, kind='bank', financial=True, basis=f'SIC {code:04d} (depository and credit institutions, 6000-6199)')
    if code is not None and 6300 <= code <= 6399:
        return dict(result, kind='insurer', financial=True, basis=f'SIC {code:04d} (insurance carriers, 6300-6399)')
    if code is not None and 6200 <= code <= 6299 and leverage is not None and leverage >= FINANCIAL_LEVERAGE:
        return dict(result, kind='broker_dealer', financial=True,
                    basis=f'SIC {code:04d} (brokers and dealers) with liabilities {leverage:.1f} times equity on {end}')
    if deposits >= STRUCTURE_SHARE:
        return dict(result, kind='bank', financial=True, basis=f'deposits are {deposits:.0%} of liabilities on {end}')
    if reserves >= STRUCTURE_SHARE:
        return dict(result, kind='insurer', financial=True,
                    basis=f'insurance claim and policy reserves are {reserves:.0%} of liabilities on {end}')
    basis = (f'SIC {code:04d}' if code else 'no SIC code read') + ' and no deposit or insurance-reserve balance sheet'
    if code is not None and 6200 <= code <= 6299:
        basis = (f'SIC {code:04d} (brokers, dealers and advisers) with liabilities ' +
                 (f'{leverage:.1f} times equity' if leverage is not None else 'not comparable to equity') +
                 ', not a broker-dealer balance sheet')
    return dict(result, kind='operating', financial=False, basis=basis)


def financial_reason(issuer):
    """The 'not meaningful' reason for a bank or insurer, or None for an operating company."""
    if not issuer or not issuer.get('financial'):
        return None
    noun = {'bank': 'a bank', 'insurer': 'an insurer', 'broker_dealer': 'a broker-dealer'}[issuer['kind']]
    return (f'Not meaningful for {noun} ({issuer["basis"]}): deposits, policy reserves and trading liabilities are '
            'operating funding, not capital, so enterprise value, operating income and invested capital do not '
            'measure what they measure for an operating company.')


# ---------------------------------------------------------------------------
# Operating income: the income statement's line, never a segment or non-GAAP total.

OPERATING_INCOME_TOLERANCE = .005


def check_operating_income(values, issuer=None):
    """Whether one year's us-gaap:OperatingIncomeLoss is the income statement's operating income.

    ``values`` maps annual line names to numbers (None where not tagged). The
    tagged amount is tested against the statement's own identities: revenue less
    total costs and expenses, revenue less operating expenses, revenue less cost of
    revenue and operating expenses, gross profit less operating expenses, and
    pretax income less net interest. It is consistent when any holds within 0.5% of
    revenue. It is not carried when at least one income-statement identity can be
    tested, every one is below the tagged amount by more than that, and pretax
    income plus net interest does not reach it either: the filer tagged a total
    that leaves costs out (Disney tags "total segment operating income" $19,728m for
    fiscal 2026 against revenue less costs and expenses of $16,497m and pretax income
    of $14,212m). For a bank or insurer operating income is not meaningful.
    Returns ``{'status': consistent | unverified | not_carried | not_meaningful, 'tests', 'reason'}``.
    """
    operating = values.get('operating_income')
    if operating is None:
        return None
    operating = float(operating)
    reason = financial_reason(issuer)
    if reason:
        return {'status': 'not_meaningful', 'tests': {}, 'reason': reason}

    def number(name):
        value = values.get(name)
        return None if value is None else float(value)
    revenue = number('revenue')
    tolerance = OPERATING_INCOME_TOLERANCE * max(abs(revenue) if revenue else 0.0, abs(operating))
    statement = {}
    if revenue is not None and number('total_costs_and_expenses') is not None:
        statement['revenue - total_costs_and_expenses'] = revenue - number('total_costs_and_expenses')
    if revenue is not None and number('operating_expenses') is not None:
        statement['revenue - operating_expenses'] = revenue - number('operating_expenses')
        if number('cost_of_revenue') is not None:
            statement['revenue - cost_of_revenue - operating_expenses'] = (revenue - number('cost_of_revenue') -
                                                                           number('operating_expenses'))
    if number('gross_profit') is not None and number('operating_expenses') is not None:
        statement['gross_profit - operating_expenses'] = number('gross_profit') - number('operating_expenses')
    below = {}
    pretax = number('pretax_income')
    if pretax is not None and number('interest_net') is not None:
        below['pretax_income - interest_net'] = pretax - number('interest_net')
    elif pretax is not None and number('interest_expense') is not None:
        below['pretax_income + interest_expense - interest_income'] = (pretax + number('interest_expense') -
                                                                        (number('interest_income') or 0.0))
    tests = {name: {'value': _plain(Decimal(str(value))), 'difference': _plain(Decimal(str(operating - value)))}
             for name, value in {**statement, **below}.items()}
    if any(abs(operating - value) <= tolerance for value in statement.values()):
        return {'status': 'consistent', 'tests': tests, 'reason': None}
    exceeds = bool(statement) and all(operating - value > tolerance for value in statement.values())
    # Pretax income plus net interest confirms the tagged amount only where the income-statement
    # identities do not contradict it, or where total costs include interest (revenue less costs is
    # then pretax income). Disney's fiscal 2019 segment total happens to equal pretax income plus
    # net interest because a $4.9 billion gain offset its impairments.
    costs_include_interest = pretax is not None and any(abs(value - pretax) <= tolerance for value in statement.values())
    if any(abs(operating - value) <= tolerance for value in below.values()) and (not exceeds or costs_include_interest):
        return {'status': 'consistent', 'tests': tests, 'reason': None}
    if exceeds:
        first = next(iter(statement))
        return {'status': 'not_carried', 'tests': tests,
                'reason': (f'us-gaap:OperatingIncomeLoss ({_plain(Decimal(str(operating)))}) exceeds {first} '
                           f'({_plain(Decimal(str(statement[first])))}) by more than 0.5% of revenue: the filer tags a '
                           'segment or non-GAAP total that leaves costs out, so it is not carried as operating income.')}
    return {'status': 'unverified', 'tests': tests,
            'reason': ('No income-statement identity can be tested for this year.' if not tests else
                       'No identity holds within 0.5% of revenue, and the tagged amount does not exceed them all.')}


# ---------------------------------------------------------------------------
# Fiscal calendar: each fiscal year's end and the issuer's own label for it.

CALENDAR_CONCEPTS = tuple(dict.fromkeys(REVENUE + ('NetIncomeLoss', 'OperatingIncomeLoss', 'ProfitLoss')))


def _nominal_year(end):
    """Calendar year of a fiscal-year end; a 52/53-week year ending in the first week of January belongs to the year before."""
    day = _day(end)
    return day.year - 1 if day.month == 1 and day.day <= 7 else day.year


def _rows(gaap, concept, *, as_of=None, forms=ANNUAL_FORMS):
    record = gaap.get(concept) if isinstance(gaap, dict) else None
    units = record.get('units') if isinstance(record, dict) else None
    for unit, rows in (units or {}).items():
        if not isinstance(rows, list):
            continue
        for row in rows:
            if (not isinstance(row, dict) or row.get('form') not in forms or _number(row.get('val')) is None or
                    not _day(row.get('end')) or not _day(row.get('filed')) or (as_of and row['filed'] > as_of) or
                    not isinstance(row.get('accn'), str) or not re.fullmatch(r'\d{10}-\d{2}-\d{6}', row['accn'])):
                continue
            if 'start' in row and not _day(row.get('start')):
                continue
            yield unit, row


def fiscal_calendar(gaap, as_of=None):
    """Fiscal years in the company-facts record, oldest first.

    Each entry is ``{'fiscal_year', 'start', 'end', 'days', 'fifty_three_weeks'}``.
    The label is the issuer's own fiscal-year number: company facts carry each
    annual report's DocumentFiscalYearFocus as ``fy``, and the most common
    difference between that number and the calendar year of the report's own
    period end is applied to every year (Walmart labels the year to January 2026
    fiscal 2026, Home Depot the year to February 2026 fiscal 2025). A 52/53-week
    year of 371 days is marked: its growth over a 364-day year includes a week.
    """
    starts, latest_end = defaultdict(Counter), {}
    for concept in CALENDAR_CONCEPTS:
        for _, row in _rows(gaap, concept, as_of=as_of):
            if 'start' not in row or not _annual(row['start'], row['end']):
                continue
            starts[row['end']][row['start']] += 1
            if row.get('fp') == 'FY' and isinstance(row.get('fy'), int) and not isinstance(row.get('fy'), bool):
                current = latest_end.get(row['accn'])
                if current is None or row['end'] > current[0]:
                    latest_end[row['accn']] = (row['end'], row['fy'])
    offsets = Counter(fy - _nominal_year(end) for end, fy in latest_end.values())
    offset = offsets.most_common(1)[0][0] if offsets else 0
    by_label = {}
    for end, counts in starts.items():
        label = _nominal_year(end) + offset
        entry = {'fiscal_year': label, 'start': counts.most_common(1)[0][0], 'end': end,
                 'days': _days(counts.most_common(1)[0][0], end), 'observations': sum(counts.values())}
        current = by_label.get(label)
        if current is None or entry['observations'] > current['observations']:
            by_label[label] = entry
    calendar = [by_label[label] for label in sorted(by_label)]
    for entry in calendar:
        entry.pop('observations')
        entry['fifty_three_weeks'] = entry['days'] is not None and entry['days'] >= 369
    return calendar, offset


TRANSITION_CONCEPTS = CALENDAR_CONCEPTS


def period_changes(gaap, calendar, as_of=None, cik=None):
    """Fiscal-year-end changes: consecutive years whose ends are not about twelve months apart.

    Oshkosh moved from a September to a December year end after fiscal 2021,
    leaving October-December 2021 outside every fiscal year; Mosaic moved from May
    to December in 2013 and filed the seven months in a 10-KT. A transition period
    an annual report (10-K or 10-KT) presents is named with its filing.
    """
    changes = []
    for earlier, later in zip(calendar, calendar[1:]):
        days = _days(earlier['end'], later['end'])
        if days is None:
            continue
        years = max(1, round(days / 365.2425))
        if abs(days - years * 365.2425) <= 21:
            # About a whole number of years apart: the same year end, with or without missing years between.
            continue
        entry = {'between': [earlier['fiscal_year'], later['fiscal_year']], 'earlier_end': earlier['end'],
                 'later_start': later['start'], 'later_end': later['end'], 'days_between_ends': days}
        gap_start, gap_end = _day(earlier['end']), _day(later['start'])
        uncovered = (gap_end - gap_start).days - 1 if gap_start and gap_end else None
        transition = None
        for concept in TRANSITION_CONCEPTS:
            for _, row in _rows(gaap, concept, as_of=as_of):
                start, end = _day(row.get('start')), _day(row.get('end'))
                if not start or not end or not gap_start or not gap_end:
                    continue
                if 0 < (start - gap_start).days <= 7 and abs((gap_end - end).days) <= 7 and 20 <= (end - start).days < ANNUAL_DAYS[0]:
                    if transition is None or (row['form'] in ('10-KT', '10-KT/A') and transition['form'] not in ('10-KT', '10-KT/A')):
                        transition = {'start': row['start'], 'end': row['end'], 'days': (end - start).days + 1,
                                      'form': row['form'], 'accession': row['accn'], 'filed': row['filed'],
                                      **({'filing_url': filing_index_url(cik, row['accn'])} if cik else {})}
            if transition and transition['form'] in ('10-KT', '10-KT/A'):
                break
        if transition:
            entry['transition_period'] = transition
        entry['days_outside_fiscal_years'] = uncovered if uncovered and uncovered > 0 else 0
        entry['note'] = (f'The fiscal year end moved from {earlier["end"]} to {later["end"]}' +
                         (f'; the {entry["days_outside_fiscal_years"]} days between are in no fiscal year here' +
                          (f' (the {transition["days"]}-day transition period is in the {transition["form"]} filed '
                           f'{transition["filed"]})' if transition else '') if entry['days_outside_fiscal_years'] else '') +
                         '. Growth and averages across the change compare periods of different seasons.')
        changes.append(entry)
    return changes


# ---------------------------------------------------------------------------
# Annual record from company facts.

LEGACY = {
    # Concepts retired from the taxonomy that older filings still carry. Coca-Cola reported
    # net operating revenues as SalesRevenueGoodsNet through 2017.
    'revenue': ('SalesRevenueGoodsNet', 'SalesRevenueServicesNet'),
    'cost_of_revenue': ('CostOfGoodsSold', 'CostOfServices'),
    'operating_cash_flow': ('NetCashProvidedByUsedInOperatingActivitiesContinuingOperations',),
    'long_term_debt_noncurrent': ('LongTermDebtAndCapitalLeaseObligations',),
}
REVENUE_LINE = REVENUE + LEGACY['revenue']
# (line, kind, unit, concepts, rule). Concept lists are the package's own
# (evidence_tables, roic) where they exist; LEGACY concepts follow them.
ANNUAL_LINES = (
    ('revenue', 'duration', 'money', REVENUE_LINE, 'revenue'),
    ('cost_of_revenue', 'duration', 'money', evidence_tables.DURATIONS['cost_of_revenue'] + LEGACY['cost_of_revenue'], 'first'),
    ('gross_profit', 'duration', 'money', evidence_tables.DURATIONS['gross_profit'], 'first'),
    ('research_and_development', 'duration', 'money', evidence_tables.DURATIONS['research_and_development'], 'max'),
    ('selling_general_administrative', 'duration', 'money', evidence_tables.DURATIONS['selling_general_administrative'], 'first'),
    ('selling_and_marketing', 'duration', 'money', roic.DURATIONS['selling_and_marketing'], 'first'),
    ('general_and_administrative', 'duration', 'money', roic.DURATIONS['general_and_administrative'], 'first'),
    ('operating_expenses', 'duration', 'money', ('OperatingExpenses',), 'first'),
    ('total_costs_and_expenses', 'duration', 'money', ('CostsAndExpenses',), 'first'),
    ('operating_income', 'duration', 'money', evidence_tables.DURATIONS['operating_income'], 'first'),
    ('depreciation_amortization', 'duration', 'money', evidence_tables.DEPRECIATION_TOTALS + evidence_tables.DEPRECIATION_ONLY,
     'depreciation'),
    ('amortization_acquired_intangibles', 'duration', 'money', roic.DURATIONS['amortization_acquired_intangibles'], 'first'),
    ('interest_expense', 'duration', 'money', roic.DURATIONS['interest_expense'], 'first'),
    ('interest_income', 'duration', 'money', roic.DURATIONS['interest_income'], 'first'),
    ('interest_net', 'duration', 'money', ('InterestIncomeExpenseNonoperatingNet', 'InterestIncomeExpenseNet'), 'first'),
    ('pretax_income', 'duration', 'money', evidence_tables.DURATIONS['pretax_income'], 'first'),
    ('income_tax_expense', 'duration', 'money', evidence_tables.DURATIONS['income_tax_expense'], 'first'),
    ('deferred_tax_expense', 'duration', 'money', roic.DURATIONS['deferred_tax_expense'], 'first'),
    ('net_income_including_noncontrolling', 'duration', 'money', ('ProfitLoss',), 'first'),
    ('net_income', 'duration', 'money', NET_INCOME + NET_INCOME_FALLBACK, 'net_income'),
    ('preferred_dividends', 'duration', 'money', PREFERRED_DIVIDENDS, 'first'),
    ('diluted_shares', 'duration', 'shares', evidence_tables.DURATIONS['diluted_shares'], 'first'),
    ('diluted_eps', 'duration', 'per_share', evidence_tables.DURATIONS['diluted_eps'] + ('EarningsPerShareBasicAndDiluted',), 'first'),
    ('operating_cash_flow', 'duration', 'money', evidence_tables.DURATIONS['operating_cash_flow'] + LEGACY['operating_cash_flow'], 'first'),
    ('capital_expenditure', 'duration', 'money', evidence_tables.DURATIONS['capital_expenditure'], 'first'),
    ('stock_compensation', 'duration', 'money', evidence_tables.DURATIONS['stock_compensation'], 'first'),
    ('dividends', 'duration', 'money', evidence_tables.DURATIONS['dividends'], 'first'),
    ('repurchases', 'duration', 'money', evidence_tables.DURATIONS['repurchases'], 'first'),
    ('acquisitions', 'duration', 'money', evidence_tables.ACQUISITIONS, 'first'),
    ('current_assets', 'instant', 'money', ('AssetsCurrent',), 'first'),
    ('inventory', 'instant', 'money', evidence_tables.INSTANTS['inventory'], 'first'),
    ('property_plant_equipment', 'instant', 'money', ('PropertyPlantAndEquipmentNet',), 'first'),
    ('liabilities', 'instant', 'money', ('Liabilities',), 'first'),
    ('long_term_debt', 'instant', 'money', ('LongTermDebt',), 'first'),
    ('long_term_debt_noncurrent', 'instant', 'money', ('LongTermDebtNoncurrent',) + LEGACY['long_term_debt_noncurrent'], 'first'),
    ('finance_lease_liability', 'instant', 'money', ('FinanceLeaseLiability', 'CapitalLeaseObligations'), 'first'),
    ('finance_lease_current', 'instant', 'money', ('FinanceLeaseLiabilityCurrent', 'CapitalLeaseObligationsCurrent'), 'first'),
    ('finance_lease_noncurrent', 'instant', 'money', ('FinanceLeaseLiabilityNoncurrent', 'CapitalLeaseObligationsNoncurrent'), 'first'),
    ('operating_lease_current', 'instant', 'money', ('OperatingLeaseLiabilityCurrent',), 'first'),
    ('operating_lease_noncurrent', 'instant', 'money', ('OperatingLeaseLiabilityNoncurrent',), 'first'),
    ('equity', 'instant', 'money', ('StockholdersEquity',), 'first'),
    ('equity_including_noncontrolling', 'instant', 'money',
     ('StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest',), 'first'),
    ('noncontrolling_interest', 'instant', 'money', ('MinorityInterest',), 'first'),
    ('preferred_stock', 'instant', 'money', PREFERRED_BALANCES, 'max'),
    ('shares_outstanding', 'instant', 'shares', ('CommonStockSharesOutstanding',), 'first'),
) + tuple((name, 'instant', 'money', concepts, 'first') for name, concepts in roic.INSTANTS.items()) + tuple(
    # roic.py's operating-lease discount rate (a pure ratio), so a workbook can rebuild lease interest in EBITA.
    (name, 'instant', 'pure', concepts, 'first') for name, concepts in roic.RATES.items())
SHARE_LINES = frozenset({'diluted_shares', 'diluted_eps', 'shares_outstanding'})


def _unit_matches(unit, unit_kind, currency):
    if unit_kind == 'shares':
        return unit == 'shares'
    if unit_kind == 'per_share':
        return unit == currency + '/shares'
    if unit_kind == 'pure':
        return unit == 'pure'
    return unit == currency


def _currency(gaap, as_of=None):
    counts = Counter()
    for concept in REVENUE:
        for unit, _ in _rows(gaap, concept, as_of=as_of):
            if re.fullmatch(r'[A-Z]{3}', unit):
                counts[unit] += 1
    return counts.most_common(1)[0][0] if counts else 'USD'


def _has_noncontrolling_balance(gaap, end, as_of):
    for concept in NONCONTROLLING_BALANCES:
        for unit, row in _rows(gaap, concept, as_of=as_of):
            if 'start' not in row and row['end'] == end and row['val']:
                return True
    return False


# A filing's reading counts only for periods its statements or its five-year table can
# present: ending no more than four fiscal years before the filing's own year end.
# Salesforce's fiscal 2018 10-K carries a fiscal 2013 revenue fact of $6,667m (its fiscal
# 2016 revenue under a 2012 context); the fiscal 2013 10-K and its successors report $3,050m.
READING_WINDOW_DAYS = int(4 * 365.2425) + 21


def filing_period_ends(gaap, as_of=None):
    """{accession: the latest period end the filing reports}, from its income and balance-sheet totals."""
    ends = {}
    for concept in CALENDAR_CONCEPTS + ('Assets', 'Liabilities', 'StockholdersEquity'):
        for _, row in _rows(gaap, concept, as_of=as_of):
            if row['end'] > ends.get(row['accn'], ''):
                ends[row['accn']] = row['end']
    return ends


def _readings(gaap, concepts, rule, unit_kind, currency, period, as_of, report_ends=None):
    """Each annual filing's reading of one line for one period, oldest filing first.

    A filing's reading applies the line's rule to the concepts that filing
    reports: the first concept in order, the largest ('max', for totals that a
    note can tag partially), for revenue the narrower concepts unless a total
    (total revenues, or total revenue net of interest expense) is reported above
    all of them (evidence_tables' rule), the bank total where a filing tags both
    totals differently, and the retired goods and services concepts (summed when
    both are tagged) only when no other revenue concept is; for depreciation the
    largest total with depreciation alone only when no total is tagged (marked);
    for net income NetIncomeLoss, else ProfitLoss less the noncontrolling share
    (marked) where that share is tagged in the filing or no noncontrolling
    interest is reported.
    """
    start, end = period
    by_filing = defaultdict(dict)
    if report_ends is None:
        report_ends = filing_period_ends(gaap, as_of)
    for concept in concepts:
        for unit, row in _rows(gaap, concept, as_of=as_of):
            if not _unit_matches(unit, unit_kind, currency) or row['end'] != end:
                continue
            if (start is None) != ('start' not in row) or (start is not None and row.get('start') != start):
                continue
            own = report_ends.get(row['accn'])
            if own and _days(end, own) is not None and _days(end, own) > READING_WINDOW_DAYS:
                continue
            by_filing[row['accn']].setdefault(concept, (Decimal(str(row['val'])), row))
    readings = []
    noncontrolling = None
    for accession, found in by_filing.items():
        extra = {}
        if rule == 'revenue' and not set(found) - set(LEGACY['revenue']):
            parts = [name for name in LEGACY['revenue'] if name in found]
            value = sum(found[name][0] for name in parts)
            row = found[parts[0]][1]
            readings.append({'value': value, 'concept': ' + '.join('us-gaap:' + name for name in parts),
                             'accession': accession, 'filed': row['filed'], 'form': row['form']})
            continue
        if rule == 'net_income':
            if 'NetIncomeLoss' in found:
                concept = 'NetIncomeLoss'
            elif 'ProfitLoss' in found:
                minority = found.get('NetIncomeLossAttributableToNoncontrollingInterest')
                if minority is None:
                    if noncontrolling is None:
                        noncontrolling = _has_noncontrolling_balance(gaap, end, as_of)
                    if noncontrolling:
                        continue
                profit, row = found['ProfitLoss']
                parts = [{'concept': 'us-gaap:ProfitLoss', 'value': _plain(profit)}]
                if minority is not None:
                    parts.append({'concept': 'us-gaap:NetIncomeLossAttributableToNoncontrollingInterest',
                                  'value': _plain(minority[0])})
                readings.append({'value': profit - (minority[0] if minority is not None else 0),
                                 'concept': 'us-gaap:ProfitLoss' + (' - us-gaap:NetIncomeLossAttributableToNoncontrollingInterest'
                                                                    if minority is not None else ''),
                                 'accession': accession, 'filed': row['filed'], 'form': row['form'],
                                 'derived_from': parts,
                                 'derived': ('NetIncomeLoss not tagged: ProfitLoss less net income attributable to '
                                             'noncontrolling interests' + ('' if minority is not None else
                                                                           ' (no noncontrolling interest is reported)'))})
                continue
            else:
                continue
        elif rule == 'depreciation':
            totals = [name for name in found if name not in evidence_tables.DEPRECIATION_ONLY]
            if totals:
                concept = max(totals, key=lambda name: (found[name][0], -concepts.index(name)))
            else:
                concept = next(name for name in concepts if name in found)
                extra['depreciation_only'] = True
        elif rule == 'max':
            concept = max(found, key=lambda name: (found[name][0], -concepts.index(name)))
        else:
            concept = next(name for name in concepts if name in found)
            if rule == 'revenue':
                totals = [name for name in REVENUE_TOTALS if name in found]
                if len(totals) == 2 and found[totals[0]][0] != found[totals[1]][0]:
                    # Total revenues beside total revenue net of interest expense: the bank's own total.
                    concept = 'RevenuesNetOfInterestExpense'
                elif concept not in REVENUE_TOTALS:
                    for name in totals:
                        total = found[name][0]
                        if (all(value <= total for value, _ in found.values()) and
                                any(value != total for value, _ in found.values())):
                            concept = name
                            break
        value, row = found[concept]
        readings.append({'value': value, 'concept': 'us-gaap:' + concept, 'accession': accession,
                         'filed': row['filed'], 'form': row['form'], **extra})
    readings.sort(key=lambda item: (item['filed'], item['accession']))
    return readings


# Snapped split ratios: n-for-1, 1-for-n and n-for-m with m up to 4 (3-for-2, 5-for-4).
SPLIT_SNAP = .005


def snap_split(factor):
    """The nearest simple split ratio when within 0.5%, else the factor (Nvidia's 9.9996 is 10)."""
    if not factor or factor <= 0:
        return factor
    best = None
    for denominator in (1, 2, 3, 4):
        for numerator in range(1, 201):
            ratio = numerator / denominator
            if numerator % denominator == 0 and denominator != 1:
                continue
            for candidate in (ratio, 1 / ratio):
                error = abs(factor / candidate - 1)
                if best is None or error < best[0]:
                    best = (error, candidate)
    return best[1] if best and best[0] <= SPLIT_SNAP else factor


def _split_events(gaap, as_of=None):
    """[(first filing date on the new basis, factor)] for each stock split, oldest first, factors snapped."""
    found = defaultdict(list)
    for concept in evidence_tables.SPLIT_SHARE_CONCEPTS:
        for filed, factor in evidence_tables._restatements(gaap, concept, as_of):
            found[filed].append(factor)
    events = []
    for filed in sorted(found):
        factors = sorted(found[filed])
        factor = factors[len(factors) // 2]
        if not events or abs(factor - events[-1][1]) > 1e-6 or filed > events[-1][0]:
            events.append((filed, snap_split(round(factor, 4))))
    # Several filings restate for the same split (a 10-Q, then the 10-K); keep the first.
    merged = []
    for filed, factor in events:
        if merged and abs(merged[-1][1] - factor) / factor < .02 and _days(merged[-1][0], filed) is not None and _days(merged[-1][0], filed) < 400:
            continue
        merged.append((filed, factor))
    return merged


def _source(cik, reading):
    owner = reading.get('cik', cik)
    source = {'concept': reading['concept'], 'accession': reading['accession'], 'form': reading['form'],
              'filed': reading['filed'], 'filing_url': filing_index_url(owner, reading['accession'])}
    if owner != cik:
        source['registrant_cik'] = owner
    if reading.get('depreciation_only'):
        source['depreciation_only'] = True
    if reading.get('derived'):
        source['derived_from'] = reading['derived_from']
        source['basis'] = reading['derived']
    return source


def _trailing_zeros(value):
    value = Decimal(value)
    if value != value.to_integral_value() or value == 0:
        return 0
    number, count = abs(int(value)), 0
    while number % 10 == 0 and count < 15:
        number //= 10
        count += 1
    return count


def change_kind(old, new, unit_kind, splits):
    """'rounding', 'split' or 'restatement' for a reading that a later filing replaced.

    Rounding: the two differ by less than one unit of the coarser one's precision
    (at most a million), and the coarser one has fewer significant digits (Nvidia's
    fiscal 2014 revenue, $4,130,162 thousand, re-reported as $4,130 million). Split:
    a share count or per-share amount whose ratio is a stock split filed between the
    two readings (diluted EPS 4.52 then 1.13 across the 4-for-1 split). Anything
    else is a restatement.
    """
    a, b = Decimal(str(old['value'])), Decimal(str(new['value']))
    if unit_kind in ('shares', 'per_share'):
        factor = 1.0
        for filed, split in splits:
            if old['filed'] < filed <= new['filed']:
                factor *= split
        if factor != 1.0:
            expected = Decimal(str(float(a) * factor if unit_kind == 'shares' else float(a) / factor))
            tolerance = max(abs(expected) * Decimal('0.005'), Decimal('0.006') if unit_kind == 'per_share' else Decimal(1))
            if abs(b - expected) <= tolerance:
                return 'split'
    if unit_kind != 'per_share' and a != b:
        za, zb = _trailing_zeros(a), _trailing_zeros(b)
        if za != zb:
            coarse, fine = (a, b) if za > zb else (b, a)
            unit = Decimal(10) ** min(max(za, zb), 6)
            # The coarser reading keeps at least two significant digits: 4,130 million is a rounding
            # of 4,130,162 thousand and 10 million of 10,443 thousand; 1,000 is not a rounding of 970.
            if abs(coarse - fine) < unit < abs(coarse):
                return 'rounding'
    return 'restatement'


def select_reading(readings, unit_kind, splits):
    """(reading used, distinct readings, change kinds, overall kind) for one line-year.

    The latest filing's reading is used, except where every change is rounding:
    then the most precise reading is kept, so a switch from thousands to millions
    does not lose digits.
    """
    distinct = []
    for reading in readings:
        if not distinct or distinct[-1]['value'] != reading['value']:
            distinct.append(reading)
    kinds = [change_kind(a, b, unit_kind, splits) for a, b in zip(distinct, distinct[1:])]
    chosen = readings[-1]
    if kinds and set(kinds) == {'rounding'}:
        order = {id(reading): index for index, reading in enumerate(readings)}
        chosen = min(distinct, key=lambda reading: (_trailing_zeros(reading['value']), -order[id(reading)]))
    overall = ('restatement' if 'restatement' in kinds else 'split' if 'split' in kinds else
               'rounding' if kinds else None)
    return chosen, distinct, kinds, overall


def _line_gap_reason(name, kind, concepts, gaap, currency, entry, issuer, as_of):
    """Why one line has no value for one fiscal year."""
    searched = ', '.join('us-gaap:' + concept for concept in concepts)
    period = 'on ' + entry['end'] if kind == 'instant' else f'for {entry["start"]} to {entry["end"]}'
    others = set()
    for concept in concepts:
        for unit, row in _rows(gaap, concept, as_of=as_of):
            if row['end'] == entry['end'] and re.fullmatch(r'[A-Z]{3}(?:/shares)?', unit) and not unit.startswith(currency):
                others.add(unit.split('/')[0])
    if others:
        return (f'Reported {period} in {", ".join(sorted(others))}, not in the record\'s currency {currency}; '
                'amounts in another currency are not mixed into the series.')
    reason = f'No annual report tags {searched} {period}.'
    if issuer and issuer.get('financial'):
        noun = {'bank': 'a bank', 'insurer': 'an insurer', 'broker_dealer': 'a broker-dealer'}[issuer['kind']]
        reason += f' The issuer is {noun} ({issuer["basis"]}); its statements may have no such line.'
    return reason


def annual_record(payload, *, cik, calendar, as_of=None, predecessors=(), issuer=None):
    """Annual lines by fiscal year from the company-facts record (see the module docstring).

    ``predecessors`` is ``[(cik, payload)]`` for registrants the issuer
    succeeded; their filings count as earlier filings of the same history.
    ``issuer`` is ``issuer_kind``'s result (read from the record when not given):
    a bank's or insurer's operating income is not carried.
    """
    as_of = validate_as_of(as_of)
    records = [(cik, ((payload or {}).get('facts') or {}).get('us-gaap') or {})]
    records += [(other, ((data or {}).get('facts') or {}).get('us-gaap') or {}) for other, data in predecessors]
    gaap = records[0][1]
    currency = _currency(gaap, as_of)
    issuer = issuer or issuer_kind(gaap, None, as_of)
    splits = sorted({event for _, facts in records for event in _split_events(facts, as_of)})
    report_ends = {id(facts): filing_period_ends(facts, as_of) for _, facts in records}
    lines, restatements, gaps = {}, [], []
    for name, kind, unit_kind, concepts, rule in ANNUAL_LINES:
        concepts = tuple(concepts)
        line = {'kind': kind, 'unit': {'money': currency, 'shares': 'shares', 'per_share': currency + '/shares',
                                       'pure': 'pure'}[unit_kind],
                'concepts': ['us-gaap:' + concept for concept in concepts], 'values': {}, 'sources': {}}
        for entry in calendar:
            period = (entry['start'], entry['end']) if kind == 'duration' else (None, entry['end'])
            readings = sorted((dict(reading, cik=owner) for owner, facts in records
                               for reading in _readings(facts, concepts, rule, unit_kind, currency, period, as_of,
                                                        report_ends[id(facts)])),
                              key=lambda item: (item['filed'], item['accession']))
            if not readings:
                continue
            chosen, distinct, kinds, change = select_reading(readings, unit_kind, splits)
            latest = readings[-1]
            year = str(entry['fiscal_year'])
            line['values'][year] = _plain(chosen['value'])
            line['sources'][year] = _source(cik, chosen)
            if chosen is not latest:
                line['sources'][year]['later_rounded_reading'] = {'value': _plain(latest['value']), **_source(cik, latest)}
            if len(distinct) > 1:
                first = readings[0]
                restatements.append({
                    'line': name, 'fiscal_year': entry['fiscal_year'], 'kind': change,
                    'first_reported': {'value': _plain(first['value']), **_source(cik, first)},
                    'latest': {'value': _plain(latest['value']), **_source(cik, latest)},
                    'value_used': _plain(chosen['value']),
                    'difference': _plain(latest['value'] - first['value']),
                    'concept_changed': first['concept'] != latest['concept'],
                    'versions': [dict({'value': _plain(item['value']), **_source(cik, item)},
                                      **({'change': kinds[index - 1]} if index else {}))
                                 for index, item in enumerate(distinct)]})
            if name in SHARE_LINES and splits:
                factor = 1.0
                for filed, split in splits:
                    if chosen['filed'] < filed:
                        factor *= split
                if factor != 1.0:
                    line['sources'][year]['split_factor_to_latest_basis'] = snap_split(factor)
        if name in SHARE_LINES and any('split_factor_to_latest_basis' in source for source in line['sources'].values()):
            adjusted = {}
            for year, value in line['values'].items():
                factor = Decimal(str(line['sources'][year].get('split_factor_to_latest_basis', 1.0)))
                exact = Decimal(str(value)) * factor if unit_kind == 'shares' else Decimal(str(value)) / factor
                adjusted[year] = _plain(exact.quantize(Decimal(1)) if unit_kind == 'shares' else exact.quantize(Decimal('0.0001')))
            line['values_split_adjusted'] = adjusted
        changes = []
        previous = None
        for year in sorted(line['sources'], key=int):
            concept = line['sources'][year]['concept']
            if previous and concept != previous[1]:
                changes.append({'from': previous[1], 'to': concept, 'last_year_before': int(previous[0]), 'first_year': int(year)})
            previous = (year, concept)
        if changes:
            line['concept_changes'] = changes
        lines[name] = line
    _derive(lines, calendar)
    _check_operating_income(lines, calendar, issuer, gaps)
    for name, kind, unit_kind, concepts, rule in ANNUAL_LINES + (('total_debt', 'instant', 'money', (), 'derived'),
                                                                   ('net_income_to_common', 'duration', 'money', (), 'derived')):
        for entry in calendar:
            year = str(entry['fiscal_year'])
            line = lines[name]
            if year in line['values'] or year in line.get('not_carried', {}):
                continue
            if rule == 'derived':
                reason = line.get('gap_reasons', {}).get(year) or f'Derived line: its inputs are not reported ({line["basis"]}).'
            else:
                reason = _line_gap_reason(name, kind, concepts, gaap, currency, entry, issuer, as_of)
            gaps.append({'line': name, 'fiscal_year': entry['fiscal_year'], 'reason': reason})
    for line in lines.values():
        line.pop('gap_reasons', None)
    return {'currency': currency, 'issuer_kind': issuer, 'lines': lines, 'restatements': restatements,
            'splits': [{'first_filed_on_new_basis': filed, 'factor': factor} for filed, factor in splits], 'gaps': gaps}


OPERATING_CHECK_LINES = ('revenue', 'operating_income', 'total_costs_and_expenses', 'cost_of_revenue', 'operating_expenses',
                         'gross_profit', 'pretax_income', 'interest_net', 'interest_expense', 'interest_income')


def _check_operating_income(lines, calendar, issuer, gaps):
    """Test each year's tagged operating income; a segment or non-GAAP total, or a bank's, is not carried."""
    line = lines['operating_income']
    checks, kept = {}, {}
    for entry in calendar:
        year = str(entry['fiscal_year'])
        if year not in line['values']:
            continue
        values = {name: (lines[name]['values'].get(year) if not (name == 'gross_profit' and 'derived' in
                                                                   lines[name]['sources'].get(year, {})) else None)
                  for name in OPERATING_CHECK_LINES}
        check = check_operating_income(values, issuer)
        checks[year] = check
        if check['status'] in ('not_carried', 'not_meaningful'):
            kept[year] = {'value': line['values'].pop(year), 'source': line['sources'].pop(year), 'status': check['status'],
                          'reason': check['reason']}
            gaps.append({'line': 'operating_income', 'fiscal_year': entry['fiscal_year'], 'reason': check['reason']})
    line['checks'] = checks
    if kept:
        line['not_carried'] = kept


def _derive(lines, calendar):
    """Lines computed from reported ones where a filer reports no total; each is marked."""
    def value(name, year):
        return lines[name]['values'].get(year)
    for entry in calendar:
        year = str(entry['fiscal_year'])
        if value('gross_profit', year) is None and value('revenue', year) is not None and value('cost_of_revenue', year) is not None:
            lines['gross_profit']['values'][year] = value('revenue', year) - value('cost_of_revenue', year)
            lines['gross_profit']['sources'][year] = {'derived': 'revenue - cost_of_revenue'}
        if (value('selling_general_administrative', year) is None and value('selling_and_marketing', year) is not None and
                value('general_and_administrative', year) is not None):
            lines['selling_general_administrative']['values'][year] = (value('selling_and_marketing', year) +
                                                                      value('general_and_administrative', year))
            lines['selling_general_administrative']['sources'][year] = {'derived': 'selling_and_marketing + general_and_administrative'}
    common = {'kind': 'duration', 'unit': lines['net_income']['unit'], 'values': {}, 'sources': {}, 'gap_reasons': {},
              'basis': ('Derived: net income attributable to the parent less preferred dividends (the numerator of P/E); '
                        'equal to net income where no preferred stock or preferred dividend is tagged.')}
    for entry in calendar:
        year = str(entry['fiscal_year'])
        income, preferred = value('net_income', year), value('preferred_dividends', year)
        if income is None:
            common['gap_reasons'][year] = 'Net income is not reported for the year.'
        elif preferred is not None:
            common['values'][year] = _plain(Decimal(str(income)) - Decimal(str(preferred)))
            common['sources'][year] = {'derived': 'net_income - preferred_dividends'}
        elif not value('preferred_stock', year):
            common['values'][year] = income
            common['sources'][year] = {'derived': 'net_income (no preferred stock or preferred dividends tagged)'}
        else:
            common['gap_reasons'][year] = ('Preferred stock is outstanding at the year end but no preferred dividend concept '
                                           f'({", ".join("us-gaap:" + concept for concept in PREFERRED_DIVIDENDS)}) is tagged.')
    lines['net_income_to_common'] = common
    debt = {'kind': 'instant', 'unit': lines['revenue']['unit'], 'values': {}, 'sources': {},
            'basis': ('Derived; leases excluded. Current debt (DebtCurrent, else current long-term debt plus short-term '
                      'borrowings, else commercial paper) plus noncurrent long-term debt, else LongTermDebt plus short-term borrowings.')}
    for entry in calendar:
        year = str(entry['fiscal_year'])
        short = value('short_term_borrowings', year)
        if short is None:
            short = value('commercial_paper', year)
        current = value('debt_current', year)
        parts = []
        if current is not None:
            parts.append(('debt_current', current))
        else:
            if value('long_term_debt_current', year) is not None:
                parts.append(('long_term_debt_current', value('long_term_debt_current', year)))
            if short is not None:
                parts.append(('short_term_borrowings' if value('short_term_borrowings', year) is not None else 'commercial_paper', short))
        if value('long_term_debt_noncurrent', year) is not None:
            parts.append(('long_term_debt_noncurrent', value('long_term_debt_noncurrent', year)))
        elif value('long_term_debt', year) is not None:
            parts = [('long_term_debt', value('long_term_debt', year))] + ([('short_term_borrowings', short)] if short is not None else [])
        else:
            continue
        debt['values'][year] = sum(amount for _, amount in parts)
        debt['sources'][year] = {'derived': ' + '.join(name for name, _ in parts)}
    lines['total_debt'] = debt


# ---------------------------------------------------------------------------
# Segments from each annual filing's XBRL.

# (standard concepts in order of preference, extension pattern, instant line?, consolidated target concepts)
SEGMENT_LINES = {
    'revenue': (('RevenueFromContractWithCustomerExcludingAssessedTax', 'RevenueFromContractWithCustomerIncludingAssessedTax',
                 'Revenues', 'SalesRevenueNet', 'SalesRevenueGoodsNet', 'SalesRevenueServicesNet',
                 'SegmentReportingInformationRevenue', 'RevenuesNetOfInterestExpense',
                 'SegmentReportingInformationRevenueFromExternalCustomers'),
                re.compile(r'(?:SegmentReportingInformation|Segment)?(?:Total|Net)?(?:Operating)?(?:Revenues?|Sales)'
                           r'(?!\w*(?:Cost|Expense|Deferred|Intersegment|Unearned|Receivable|Percent|Growth|Allowance|Reserve|'
                           r'Return|Discount|Unbilled|Proceeds|Recogni|Remaining|Backlog|Gain|Loss|Tax|Margin|PerShare|Ratio))\w*'),
                False, REVENUE_LINE),
    'operating_income': (('OperatingIncomeLoss', 'SegmentReportingInformationOperatingIncomeLoss'),
                         re.compile(r'(?:Segment\w*)?Operating(?:Income|Profit)(?:Loss)?'), False, ('OperatingIncomeLoss',)),
    'assets': (('Assets', 'SegmentReportingInformationAssets'),
               re.compile(r'(?:Segment\w*)?(?:Operating|Identifiable|Total)?Assets(?:FromContinuingOperations)?'), True, ('Assets',)),
    'capital_expenditure': (('PaymentsToAcquirePropertyPlantAndEquipment', 'PaymentsToAcquireProductiveAssets',
                             'SegmentExpenditureAdditionToLongLivedAssets',
                             'SegmentReportingInformationExpenditureForAdditionsToLongLivedAssets', 'PaymentsForCapitalImprovements'),
                            re.compile(r'\w*(?:CapitalExpenditure|PaymentsToAcquire(?:PropertyPlantAndEquipment|ProductiveAssets)|'
                                       r'AdditionsToLongLivedAssets|PurchasesOfPropertyAndEquipment)\w*'),
                            False, ('PaymentsToAcquirePropertyPlantAndEquipment', 'PaymentsToAcquireProductiveAssets')),
    'depreciation_amortization': (('DepreciationDepletionAndAmortization', 'DepreciationAndAmortization',
                                   'DepreciationAmortizationAndAccretionNet',
                                   'SegmentReportingInformationDepreciationAndAmortizationExpense', 'Depreciation'),
                                  re.compile(r'Depreciation\w*'), False,
                                  evidence_tables.DEPRECIATION_TOTALS + evidence_tables.DEPRECIATION_ONLY),
}
FAMILY_LINES = ('revenue', 'operating_income')
GEOGRAPHIC_AXIS = 'StatementGeographicalAxis'
# Members that reconcile segments to the consolidated total rather than being segments:
# the standard reconciling members, or a name made only of reconciling words with at
# least one strong one. "Corporate" alone is not enough: JPMorgan's Corporate &
# Investment Bank is a reportable segment of $52 billion of revenue.
STANDARD_RECONCILING = frozenset({
    'CorporateNonSegmentMember', 'ConsolidationEliminationsMember', 'IntersegmentEliminationMember',
    'MaterialReconcilingItemsMember', 'SegmentReconcilingItemsMember', 'CorporateMember', 'CorporateAndOtherMember',
    'CorporateEliminationMember', 'UnallocatedAmountToSegmentMember', 'ConsolidationItemsMember'})
RECONCILING_STRONG = frozenset({
    'corporate', 'elimination', 'eliminations', 'eliminate', 'intersegment', 'intercompany', 'reconciling',
    'reconciliation', 'reconciliations', 'reconcile', 'nonsegment', 'unallocated', 'unallocable', 'headquarters',
    'headquarter'})
RECONCILING_WORDS = RECONCILING_STRONG | frozenset({
    'and', 'or', 'other', 'others', 'item', 'items', 'segment', 'segments', 'non', 'not', 'cost', 'costs', 'expense',
    'expenses', 'shared', 'support', 'overhead', 'overheads', 'activity', 'activities', 'function', 'functions', 'center',
    'centre', 'general', 'administrative', 'consolidation', 'consolidating', 'consolidated', 'amount', 'amounts', 'all',
    'charge', 'charges', 'unit', 'units', 'office', 'level', 'allocated', 'to', 'total', 'net', 'adjustment',
    'adjustments', 'reclassification', 'reclassifications', 'member', 'inter', 'company'})
# Segment-axis members that are the total of the segments, not a segment (Disney's
# TotalSegmentsMember, Travelers' TotalReportableSegmentsMember).
SUBTOTAL_WORDS = frozenset({'total', 'all', 'segments', 'segment', 'reportable', 'operating', 'combined', 'and', 'member'})
# Explanation of a remaining tie-out difference: only facts of the same period type that
# are reconciling items of the line (on the consolidation axis or a reconciling member),
# with a concept of the line's family, or facts located on the line itself
# (IncomeStatementLocationAxis); at most three of them.
LINE_FAMILY = {
    'revenue': (re.compile(r'Revenue|Sales'), re.compile(r'Cost|Expense|Tax|Receivable|Deferred|Unearned|Proceeds')),
    'operating_income': (re.compile(r'Expense|Expenditure|Cost|Charge|Compensation|Amortization|Depreciation|Impairment|'
                                    r'Restructuring|OperatingIncome|OperatingProfit|OtherOperating|Gain|Loss'),
                         re.compile(r'Tax|Derivative|FairValue|Collateral|Receivable|Payable|Liabilit|Nonoperating|'
                                    r'InterestExpense|InterestIncome|InterestPaid|Dividend|PerShare|Reconciliation|Rate|'
                                    r'Unobservable|Level3|Purchases|Proceeds|Payments|Deferred|Accumulated|Comprehensive')),
    'assets': (re.compile(r'Assets'), re.compile(r'Derivative|FairValue|Collateral|Tax|Pension|Plan')),
    'capital_expenditure': (re.compile(r'PaymentsToAcquire(?:PropertyPlantAndEquipment|ProductiveAssets)|CapitalExpenditure|'
                                       r'AdditionsToLongLivedAssets|PurchasesOfPropertyAndEquipment|CapitalImprovements'),
                            re.compile(r'Derivative|FairValue|Tax|Unobservable|Level3')),
    'depreciation_amortization': (re.compile(r'Depreciation|Amortization|Depletion'),
                                  re.compile(r'Accumulated|Tax|Derivative|FairValue|Unobservable|Level3|Deferred')),
}
LOCATION_AXES = frozenset({'IncomeStatementLocationAxis', 'StatementIncomeStatementLocationAxis'})
LOCATION_MEMBER = {
    'revenue': re.compile(r'Revenue|Sales'),
    'operating_income': re.compile(r'OperatingIncome|OperatingExpense|CostOfRevenue|CostOfGoods|CostOfSales|SellingGeneral|'
                                   r'ResearchAndDevelopment|GeneralAndAdministrative'),
    'depreciation_amortization': re.compile(r'Depreciation|Amortization'),
}
EXPLANATION_LIMIT = 3
SUBSET_LIMIT = 12


def _words(member):
    local = re.sub(r'Member$', '', _local(member.split(' (', 1)[0]))
    return [word.lower() for word in re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+', local.replace('.', ' '))]


def _reconciling_word(word):
    if word in RECONCILING_WORDS:
        return True
    # A glued connector: "Eliminationsand", "Corporateand".
    for connector in ('and', 'to', 'or'):
        if word.endswith(connector) and word[:-len(connector)] in RECONCILING_WORDS:
            return True
    return False


def reconciling_name(member):
    """Whether a member names a reconciling item (corporate, eliminations, unallocated), not a segment."""
    key = member.split(' (', 1)[0]
    prefix = key.split(':', 1)[0] if ':' in key else ''
    if prefix in ('us-gaap', 'srt') and _local(key) in STANDARD_RECONCILING:
        return True
    words = _words(key)
    if 'shared' in words and 'services' in words:
        words = [word for word in words if word != 'services']
    return bool(words) and any(word in RECONCILING_STRONG or _strong_glued(word) for word in words) and all(
        _reconciling_word(word) for word in words)


def _strong_glued(word):
    return any(word.endswith(connector) and word[:-len(connector)] in RECONCILING_STRONG for connector in ('and', 'to', 'or'))


def subtotal_name(member):
    """Whether a segment-axis member is the total of the segments ('Total Segments')."""
    words = _words(member)
    return bool(words) and ('total' in words or {'all', 'segments'} <= set(words)) and set(words) <= SUBTOTAL_WORDS


def _line_concept(concept, line):
    standard, pattern, _, _ = SEGMENT_LINES[line]
    prefix, local = concept.split(':', 1)
    if prefix in ('us-gaap', 'ifrs-full'):
        return local in standard
    return pattern.fullmatch(local) is not None


def _concept_rank(concept, line):
    standard = SEGMENT_LINES[line][0]
    local = _local(concept)
    return standard.index(local) if concept.startswith('us-gaap:') and local in standard else len(standard)


def _context_role(dims, groups, geographic=False):
    """('segment'|'group'|'reconciling'|'subtotal'|'other', key) for one fact's dimensions, or None.

    With ``geographic`` (a filing whose reportable segments are tagged on the
    geographic axis with the operating-segments qualifier and on no business-segment
    axis, Costco before fiscal 2025), that axis is read as the segment axis; a
    geographic fact without the qualifier stays an entity-wide disclosure.
    """
    axes = SEGMENT_AXES | ({GEOGRAPHIC_AXIS} if geographic else set())
    segment = next((member for axis, member in dims.items() if _local(axis) in axes), None)
    consolidation = next((member for axis, member in dims.items() if _local(axis) == CONSOLIDATION_AXIS), None)
    others = [axis for axis in dims if _local(axis) not in axes and _local(axis) != CONSOLIDATION_AXIS]
    if geographic and segment and consolidation is None and any(_local(axis) == GEOGRAPHIC_AXIS for axis in dims):
        others = list(dims)
    if others:
        if len(dims) == 1:
            (axis, member), = dims.items()
            return 'other', f'{axis}={member}'
        return None
    if segment and (_local(segment) == 'OperatingSegmentsMember' or subtotal_name(segment)) and (
            consolidation is None or _local(consolidation) == 'OperatingSegmentsMember'):
        # The total of the segments tagged on the segment axis itself (Google Inc., 2012; Disney's Total Segments).
        return 'subtotal', segment
    if segment and (consolidation is None or _local(consolidation) == 'OperatingSegmentsMember'):
        return 'segment', segment
    if segment and consolidation:
        if reconciling_name(consolidation):
            return 'reconciling', f'{consolidation} ({segment})'
        return 'segment', segment
    if consolidation:
        if _local(consolidation) == 'OperatingSegmentsMember':
            return 'subtotal', consolidation
        if consolidation in groups and not reconciling_name(consolidation):
            return 'group', consolidation
        return 'reconciling', consolidation
    return None


def _fiscal_year_of(fact, ends, offset):
    if fact['instant']:
        return ends.get(fact['end'])
    if not _annual(fact['start'], fact['end']):
        return None
    year = ends.get(fact['end'])
    return year if year is not None else _nominal_year(fact['end']) + offset


def _geographic_segments(facts):
    """Whether a filing tags its segments only on the geographic axis with the operating-segments qualifier."""
    if any(_local(axis) in SEGMENT_AXES for fact in facts for axis in fact['dims']):
        return False
    return any(any(_local(axis) == GEOGRAPHIC_AXIS for axis in fact['dims']) and
               any(_local(axis) == CONSOLIDATION_AXIS and _local(member) == 'OperatingSegmentsMember'
                   for axis, member in fact['dims'].items()) for fact in facts)


def _filing_observations(facts, ends, offset):
    """Per line and concept, the filing's segment-axis and reconciling observations by fiscal year."""
    geographic = _geographic_segments(facts)
    axes = SEGMENT_AXES | ({GEOGRAPHIC_AXIS} if geographic else set())
    groups = set()
    for fact in facts:
        segment = any(_local(axis) in axes for axis in fact['dims'])
        consolidation = next((member for axis, member in fact['dims'].items() if _local(axis) == CONSOLIDATION_AXIS), None)
        if segment and consolidation and _local(consolidation) != 'OperatingSegmentsMember':
            groups.add(consolidation)
    observations = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))  # line -> concept -> (role,key) -> fy -> obs
    totals = defaultdict(dict)          # (concept) -> fy -> (value, decimals)
    other = defaultdict(list)           # fy -> [(concept, role, key, value, decimals)]
    conflicts = []
    for fact in facts:
        if fact['unit'] is None or fact['unit'] in ('shares',) or '/' in fact['unit']:
            continue
        year = _fiscal_year_of(fact, ends, offset)
        if year is None:
            continue
        if not fact['dims']:
            totals[fact['concept']].setdefault(year, (fact['value'], fact['decimals']))
            continue
        role = _context_role(fact['dims'], groups, geographic)
        if role is None:
            continue
        lines = [line for line in SEGMENT_LINES if _line_concept(fact['concept'], line) and
                 SEGMENT_LINES[line][2] == fact['instant']]
        if role[0] == 'other' or not lines:
            if role[0] in ('reconciling', 'other'):
                other[year].append((fact['concept'], role[0], role[1], fact['value'], fact['decimals'], fact['instant']))
            continue
        for line in lines:
            slot = observations[line][fact['concept']][role]
            current = slot.get(year)
            entry = {'value': fact['value'], 'decimals': fact['decimals'], 'dims': fact['dims'], 'unit': fact['unit']}
            if current is None:
                slot[year] = entry
            elif current['value'] != fact['value']:
                # The same fact tagged twice with different values: keep the context without the
                # operating-segments qualifier and record the conflict.
                if len(fact['dims']) < len(current['dims']):
                    slot[year] = entry
                conflicts.append({'line': line, 'concept': fact['concept'], 'key': role[1], 'fiscal_year': year,
                                  'values': sorted({_plain(current['value']), _plain(fact['value'])})})
    return observations, totals, other, conflicts, geographic


def _tolerance(decimals_list, count):
    worst = None
    for decimals in decimals_list:
        if decimals is None:
            continue
        worst = decimals if worst is None else min(worst, decimals)
    if worst is None:
        return Decimal(0)
    return Decimal(5).scaleb(-worst - 1) * max(count, 1)


def _subset_tie(items, gap, tolerance, max_size=None):
    """The smallest subset of (key, value) items summing to ``gap`` within tolerance, or None.

    The empty subset comes first: segments that already equal the total tie
    without a stray reconciling fact (Broadcom revenue, fiscal 2017).
    """
    from itertools import combinations
    if abs(gap) <= tolerance:
        return []
    if not items or len(items) > SUBSET_LIMIT:
        return None
    for size in range(1, min(len(items), max_size or len(items)) + 1):
        for combo in combinations(items, size):
            if abs(sum(value for _, value in combo) - gap) <= tolerance:
                return list(combo)
    return None


def _explanation_candidates(line, concept, year, other):
    """Facts that may explain a remaining difference: reconciling items of this line only (see LINE_FAMILY)."""
    include, exclude = LINE_FAMILY[line]
    instant = SEGMENT_LINES[line][2]
    found = []
    for name, role, key, value, _, is_instant in other.get(year, []):
        if value == 0 or is_instant != instant or name == concept:
            continue
        local = _local(name)
        if role == 'reconciling':
            if include.search(local) and not exclude.search(local):
                found.append((f'{name} [{role}: {key}]', value * _expense_sign(name)))
        elif role == 'other' and line in LOCATION_MEMBER:
            axis, _, member = key.partition('=')
            if _local(axis) in LOCATION_AXES and LOCATION_MEMBER[line].search(_local(member)):
                found.append((f'{name} [{role}: {key}]', value * _expense_sign(name)))
    return found


def _expense_sign(concept):
    local = _local(concept)
    if re.search(r'IncomeExpense|IncomeLoss|GainLoss|GainsLosses', local):
        return 1
    if re.search(r'Expense|Costs?$|Charges?$|Amortization|Depreciation', local):
        return -1
    return 1


def _tie_year(line, concept, level, year, members, reconciling, subtotal, totals, other, annual_line):
    """Tie one year's segment figures to the consolidated total in the same filing."""
    annual_value = (annual_line or {}).get('values', {}).get(str(year))
    not_carried = (annual_line or {}).get('not_carried', {}).get(str(year))
    segment_sum = sum(obs['value'] for obs in members.values())
    items = [(key, obs['value']) for key, obs in sorted(reconciling.items())]
    subtotals = [key for key, value in items if value == segment_sum and len(members) > 1]
    items = [(key, value) for key, value in items if key not in subtotals]
    decimals = [obs['decimals'] for obs in members.values()] + [reconciling[key]['decimals'] for key, _ in items]
    target_concept, target = None, None
    for name in [concept] + ['us-gaap:' + local for local in SEGMENT_LINES[line][3]]:
        if year in totals.get(name, {}):
            target_concept, (target, target_decimals) = name, totals[name][year]
            decimals.append(target_decimals)
            break
    result = {'level': level, 'concept': concept, 'segments_sum': _plain(segment_sum),
              'segment_count': len(members)}
    if subtotal is not None:
        result['segments_subtotal_reported'] = _plain(subtotal)
        result['segments_subtotal_matches'] = subtotal == segment_sum
    if subtotals:
        result['set_aside_as_segment_subtotals'] = subtotals
    tolerance = _tolerance(decimals, len(members) + len(items))
    if target is None:
        result.update({'reconciling_items': {key: _plain(value) for key, value in items}, 'total': _plain(segment_sum + sum(v for _, v in items)),
                       'consolidated': None, 'ties': None,
                       'note': 'The filing reports no consolidated total for this line and period.'})
        return result, [key for key, _ in items]
    gap = target - segment_sum
    chosen = items if abs(gap - sum(value for _, value in items)) <= tolerance else _subset_tie(items, gap, tolerance)
    used = chosen if chosen is not None else items
    total = segment_sum + sum(value for _, value in used)
    difference = target - total
    result.update({'reconciling_items': {key: _plain(value) for key, value in used}, 'total': _plain(total),
                   'consolidated': _plain(target), 'consolidated_concept': target_concept,
                   'difference': _plain(difference)})
    excluded = [key for key, _ in items if key not in {key for key, _ in used}]
    if excluded:
        result['reconciling_items_left_out'] = {key: _plain(value) for key, value in items if key in excluded}
        result['left_out_reason'] = ('The segments equal the consolidated total without them; they are product '
                                     'breakdowns or restate parts of the total.' if not used else
                                     'The tie holds without them; they restate parts of the items used.')
    if difference == 0:
        result['ties'] = 'exact'
    elif abs(difference) <= tolerance:
        result['ties'] = 'within_rounding'
    else:
        # Reconciling items tagged with other concepts of the line's family (Apple: R&D and
        # corporate expenses on the consolidation axis; Nvidia: stock compensation and
        # acquisition costs on CorporateNonSegmentMember), or facts located on the line
        # (Alphabet: hedging gains in revenue on the income-statement-location axis); at most three.
        candidates = _explanation_candidates(line, concept, year, other)
        explanation = (_subset_tie(candidates[:SUBSET_LIMIT], difference, tolerance, EXPLANATION_LIMIT)
                       if candidates else None)
        if explanation:
            result['ties'] = 'explained'
            result['explained_by'] = {key: _plain(value) for key, value in explanation}
            result['explanation_note'] = ('The remaining difference equals these reconciling items of the line in the same '
                                          'filing; expense concepts enter with a negative sign.')
        else:
            result['ties'] = False
            result['unexplained_difference'] = _plain(difference)
            result['note'] = ('No reconciling item of this line in the filing accounts for the difference; it is '
                              'reported as unexplained.')
    if annual_value is not None:
        result['annual_record'] = annual_value
        result['annual_record_difference'] = _plain(Decimal(str(annual_value)) - target)
    if not_carried:
        result['consolidated_note'] = ('The consolidated total here is the tagged us-gaap:OperatingIncomeLoss, which the '
                                       'annual record does not carry as operating income: ' + not_carried['reason'])
    return result, [key for key, _ in used]


# Lowercase connectors glued to the word before them in issuer member names:
# Disney's "DirecttoConsumerInternational", JPMorgan's "AssetandWealthManagement".
_GLUED = ((re.compile(r'(?<=[a-z]{3}t)to(?=[A-Z])'), 'To'), (re.compile(r'(?<=[a-z]et)and(?=[A-Z])'), 'And'))


def _member_text(member):
    prefix, _, local = member.partition(':')
    for pattern, replacement in _GLUED:
        local = pattern.sub(replacement, local)
    return prefix + ':' + local if local else member


def _label(member):
    key = member.split(' (', 1)[0]
    prefixes = evidence_tables._issuer_prefixes({key})
    label = re.sub(r'(?<=\w)(?<!Non) Segment$', '', evidence_tables._member_label(_member_text(key), prefixes))
    if ' (' in member:
        label += ' (' + evidence_tables._member_label(_member_text(member.split(' (', 1)[1].rstrip(')')), prefixes) + ')'
    return re.sub(r'(?<=\w) To (?=\w)', ' to ', label)


def _name_tokens(member):
    local = re.sub(r'Member$', '', _local(member.split(' (', 1)[0]))
    words = re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+', local.replace('.', ' '))
    return frozenset(word.lower() for word in words if word.lower() not in {'segment', 'segments', 'reportable', 'member', 'and'})


class _Members:
    """One canonical name per segment across filings: renamed members, moved axes, split corporate tags.

    Two member names are linked when later and earlier filings report the same
    nonzero amounts under the two names in at least two cells (line and fiscal
    year), or in revenue and operating income together (Walmart's Sam's Club
    member became SamsClubUSMember in fiscal 2025 with every prior figure
    unchanged), when their names differ only in prefix or a 'Segment' suffix, or,
    for reconciling items, when each of two consecutive filings has exactly one
    for a line. A cell counts only where the amount is at least 1% of the line's
    segment total in the filing (5% for capital expenditure and depreciation),
    and two segment names are never linked by equal values when one filing
    carries both: one coincident figure is not a rename (Disney's Consumer
    Products & Interactive Media and Direct-to-Consumer & International both
    show $30m of fiscal 2017 capital expenditure). Links are applied strongest
    first and never join two names that carry the same line in one filing, so two
    segments are never merged; a corporate item tagged under one name for
    operating income and another for assets (Walmart, fiscal 2025) is.
    """

    MIN_CELLS = 2
    CELL_SHARE = {'capital_expenditure': .05, 'depreciation_amortization': .05}

    def __init__(self, records):
        nodes, index = {}, defaultdict(set)
        for rank, record in enumerate(records):
            for line in SEGMENT_LINES:
                totals = defaultdict(Decimal)
                for concept, slots in record['observations'].get(line, {}).items():
                    for (role, key), years in slots.items():
                        if role in ('segment', 'group'):
                            for year, obs in years.items():
                                totals[(concept, year)] += abs(obs['value'])
                for concept, slots in record['observations'].get(line, {}).items():
                    for (role, key), years in slots.items():
                        if role not in ('segment', 'group', 'reconciling'):
                            continue
                        coarse = 'reconciling' if (role == 'reconciling' or record['roles'].get(key) in
                                                   ('reconciling', 'breakdown')) else 'segment'
                        node = nodes.setdefault(key, {'role': coarse, 'filings': defaultdict(set), 'rank': rank,
                                                      'cells': defaultdict(set)})
                        node['filings'][record['accession']].add(line)
                        for year, obs in years.items():
                            node['cells'][(line, year)].add(obs['value'])
                            share = self.CELL_SHARE.get(line, .01)
                            total = totals.get((concept, year)) or Decimal(0)
                            if obs['value'] and abs(obs['value']) >= 1000 and (
                                    coarse == 'reconciling' or not total or abs(obs['value']) >= Decimal(str(share)) * total):
                                index[(line, year, obs['value'])].add((key, record['accession']))
        edges = {}

        def add(a, b, weight, evidence):
            pair = tuple(sorted((a, b)))
            if pair[0] == pair[1] or nodes[a]['role'] != nodes[b]['role']:
                return
            current = edges.get(pair)
            if current is None:
                edges[pair] = [weight, evidence]
            elif evidence['evidence'] == current[1]['evidence'] == 'equal_values':
                current[0] += weight
                current[1]['matching_values'] += 1
                current[1]['lines'] = sorted(set(current[1]['lines']) | set(evidence['lines']))
        for (line, year, value), holders in sorted(index.items(), key=lambda item: (item[0][0], item[0][1], str(item[0][2]))):
            keys = sorted({key for key, _ in holders})
            for position, a in enumerate(keys):
                for b in keys[position + 1:]:
                    filings_a = {accession for key, accession in holders if key == a}
                    filings_b = {accession for key, accession in holders if key == b}
                    if filings_a == filings_b:
                        continue
                    if nodes[a]['role'] == 'segment' and set(nodes[a]['filings']) & set(nodes[b]['filings']):
                        # Both names in one filing: two segments, whatever figures coincide.
                        continue
                    add(a, b, 1.0, {'evidence': 'equal_values', 'matching_values': 1, 'lines': [line],
                                    'detail': f'{line} for fiscal {year} is {_plain(value)} under both names'})
        for pair, (weight, evidence) in list(edges.items()):
            if evidence['evidence'] == 'equal_values' and evidence['matching_values'] < self.MIN_CELLS and not (
                    set(FAMILY_LINES) <= set(evidence['lines'])):
                del edges[pair]
        names = sorted(nodes)
        for position, a in enumerate(names):
            for b in names[position + 1:]:
                tokens = _name_tokens(a)
                if not tokens or tokens != _name_tokens(b) or set(nodes[a]['filings']) & set(nodes[b]['filings']):
                    continue
                # A reused name with different figures for the same years is a new scope, not a rename
                # (Apple's Asia Pacific member covered Greater China until fiscal 2013).
                overlap = set(nodes[a]['cells']) & set(nodes[b]['cells'])
                if overlap and not any(nodes[a]['cells'][cell] & nodes[b]['cells'][cell] for cell in overlap):
                    continue
                add(a, b, .5, {'evidence': 'same_name', 'detail': 'the names differ only in prefix or suffix'})
        for line in SEGMENT_LINES:
            sequence = []
            for record in records:
                keys = sorted({key for (role, key) in (slot for slots in record['observations'].get(line, {}).values() for slot in slots)
                               if key in nodes and nodes[key]['role'] == 'reconciling'})
                if keys:
                    sequence.append(keys)
            for newer, older in zip(sequence, sequence[1:]):
                if len(newer) == 1 and len(older) == 1:
                    add(newer[0], older[0], .25, {'evidence': 'sole_reconciling_item',
                                                  'detail': f'the only reconciling item for {line} in consecutive filings'})
        parent = {key: key for key in nodes}
        usage = {key: {accession: set(lines) for accession, lines in node['filings'].items()} for key, node in nodes.items()}

        def root(key):
            while parent[key] != key:
                parent[key] = parent[parent[key]]
                key = parent[key]
            return key
        self.links = []
        for (a, b), (weight, evidence) in sorted(edges.items(), key=lambda item: (-item[1][0], item[0])):
            ra, rb = root(a), root(b)
            if ra == rb:
                continue
            if any(usage[ra][accession] & lines for accession, lines in usage[rb].items() if accession in usage[ra]):
                continue
            parent[rb] = ra
            for accession, lines in usage[rb].items():
                usage[ra].setdefault(accession, set()).update(lines)
            self.links.append((a, b, evidence))
        groups = defaultdict(list)
        for key in nodes:
            groups[root(key)].append(key)
        self.alias, self.mappings = {}, []
        for keys in groups.values():
            canonical = min(keys, key=lambda key: (nodes[key]['rank'], -len(nodes[key]['filings'].get(
                records[nodes[key]['rank']]['accession'], ())), key))
            for key in keys:
                self.alias[key] = canonical
            for key in sorted(keys):
                if key == canonical:
                    continue
                a, b, evidence = next(link for link in self.links if key in link[:2])
                newest = records[nodes[key]['rank']]
                self.mappings.append({'member': key, 'mapped_to': canonical, 'linked_via': b if a == key else a,
                                      'last_filing_using_it': newest['accession'], 'last_filed': newest['filed'], **evidence})

    def canonical(self, key):
        return self.alias.get(key, key)


def _member_roles(observations):
    """Each key's role in one filing: segment, group, breakdown (a product tagged on the segment axis) or reconciling."""
    roles = {}
    has = defaultdict(set)
    for line in FAMILY_LINES + ('assets', 'capital_expenditure', 'depreciation_amortization'):
        for concept, slots in observations.get(line, {}).items():
            for (role, key), years in slots.items():
                if role in ('segment', 'group', 'reconciling'):
                    roles.setdefault(key, role)
                    if any(obs['value'] != 0 for obs in years.values()):
                        has[key].add(line)
                    elif line not in has[key]:
                        has[key].add(line + ':zero')
    segments = [key for key, role in roles.items() if role == 'segment']
    for key in segments:
        if reconciling_name(key):
            roles[key] = 'reconciling'
    segments = [key for key in segments if roles[key] == 'segment']
    with_revenue = [key for key in segments if 'revenue' in has[key]]
    with_income = [key for key in segments if 'operating_income' in has[key]]
    for key in segments:
        # Corporate results tagged on the segment axis with no sales of their own (Walmart, fiscal 2012).
        if 'operating_income' in has[key] and 'revenue' not in has[key] and len(with_revenue) >= 2:
            roles[key] = 'reconciling'
        # A product line tagged on the segment axis beside segments that report operating income (Apple, 2010).
        elif 'revenue' in has[key] and 'operating_income' not in has[key] and len(with_income) >= 2:
            roles[key] = 'breakdown'
    return roles


def _options(line, observations, roles, totals, other, annual_line):
    """Candidate readings of one line in one filing: (concept, level) with per-year members and tie-outs."""
    options = []
    for concept, slots in observations.get(line, {}).items():
        # A product line or an adjustment tagged on the segment axis is never a segment; it can
        # only reconcile (Disney's content license adjustment, Apple's iPhone in 2010).
        reconciling = {key: years for (role, key), years in slots.items()
                       if (role == 'reconciling' or roles.get(key) in ('reconciling', 'breakdown')) and role != 'subtotal'}
        subtotal = next((years for (role, _), years in slots.items() if role == 'subtotal'), {})
        levels = (('segment', {key: years for (role, key), years in slots.items() if role == 'segment' and roles.get(key) == 'segment'}),
                  ('segment_group', {key: years for (role, key), years in slots.items() if role == 'group'}))
        seen = set()
        for level, members in levels:
            if not members or frozenset(members) in seen:
                continue
            seen.add(frozenset(members))
            years = sorted({year for values in members.values() for year in values})
            ties, cells = {}, 0
            for year in years:
                present = {key: values[year] for key, values in members.items() if year in values}
                cells += len(present)
                recon = {key: values[year] for key, values in reconciling.items() if year in values}
                ties[year] = _tie_year(line, concept, level, year, present, recon, subtotal.get(year, {}).get('value'),
                                       totals, other, annual_line)
            tie_count = sum(1 for result, _ in ties.values() if result.get('ties'))
            if len(members) < 2 and not tie_count:
                # One segment's figure is not a breakdown (Apple tags capital expenditure for Retail only).
                continue
            options.append({'concept': concept, 'level': level, 'members': members, 'reconciling': reconciling,
                            'years': years, 'ties': ties, 'cells': cells, 'tie_count': tie_count,
                            'rank': _concept_rank(concept, line),
                            'level_rank': ('segment', 'segment_with_breakdown', 'segment_group').index(level)})
    return options


def _continuity(option, members_index, series):
    """How many of an option's values equal the series already chosen from later filings."""
    count = 0
    for key, years in option['members'].items():
        canonical = members_index.canonical(key)
        for year, obs in years.items():
            if series.get((canonical, year)) == obs['value']:
                count += 1
    return count


def _document_source(record, concept, key, obs):
    return {'accession': record['accession'], 'form': record['form'], 'filed': record['filed'],
            'document_url': record['document_url'], 'concept': concept, 'member': key,
            'dimensions': dict(obs['dims'])}


def segment_history(cik, filings, retriever, calendar, offset, annual_lines, *, first_year, last_year):
    """Segment lines by fiscal year from each annual filing's XBRL (see the module docstring)."""
    ends = {entry['end']: entry['fiscal_year'] for entry in calendar}
    records, gaps = [], []
    for filing in filings:
        report = filing.get('report_date')
        year = ends.get(report) if report else None
        if year is None and report:
            year = _nominal_year(report) + offset
        if year is None or not first_year <= year <= last_year:
            continue
        base = {'accession': filing['accession'], 'form': filing['form'], 'filed': filing['filed'],
                'report_date': report, 'fiscal_year': year, 'cik': filing.get('cik', cik),
                'index_url': filing_index_url(filing.get('cik', cik), filing['accession'])}
        if not filing.get('is_xbrl'):
            records.append(dict(base, status='no_xbrl', note='Filed without XBRL; not read.'))
            continue
        try:
            facts, document = filing_facts(filing.get('cik', cik), filing, retriever)
        except (HistoryUnavailable, ValueError) as error:
            records.append(dict(base, status='unavailable', note=str(error)))
            gaps.append({'filing': filing['accession'], 'reason': f'XBRL could not be read: {error}'})
            continue
        observations, totals, other, conflicts, geographic = _filing_observations(facts, ends, offset)
        roles = _member_roles(observations)
        records.append(dict(base, status='read', document_url=document['url'], document_kind=document['kind'],
                            fact_count=len(facts), observations=observations, totals=totals, other=other,
                            roles=roles, conflicts=conflicts, segment_axis='geographic' if geographic else 'business'))
    readable = [record for record in records if record['status'] == 'read']
    newest_first = sorted(readable, key=lambda record: (record['filed'], record['accession']), reverse=True)

    # Members: one canonical name per segment across renames and moved axes.
    members = _Members(newest_first)

    output_lines, tie_out, restatements, breaks = {}, {}, [], []
    for line in SEGMENT_LINES:
        series = {}           # (canonical, year) -> value, from the newest filing presenting the year
        chosen = {}           # accession -> option
        basis = {}            # year -> record
        for record in newest_first:
            options = _options(line, record['observations'], record['roles'], record['totals'], record['other'],
                               annual_lines.get(line) if line in FAMILY_LINES else None)
            if not options:
                continue
            option = max(options, key=lambda item: (item['tie_count'], _continuity(item, members, series), item['cells'],
                                                     -item['level_rank'], -item['rank']))
            chosen[record['accession']] = option
            for year in option['years']:
                if first_year <= year <= last_year and year not in basis:
                    basis[year] = record
                    for key, years in option['members'].items():
                        if year in years:
                            series[(members.canonical(key), year)] = years[year]['value']
        if not basis:
            gaps.append({'line': line, 'fiscal_years': [first_year, last_year],
                         'reason': 'No annual filing read tags this line by segment.'})
            continue
        line_members, line_reconciling, line_ties, line_basis = {}, {}, {}, {}
        for year in sorted(basis):
            record = basis[year]
            option = chosen[record['accession']]
            result, used = option['ties'][year]
            line_ties[str(year)] = dict(result, filing=record['accession'], filed=record['filed'])
            line_basis[str(year)] = {'filing': record['accession'], 'filed': record['filed'], 'form': record['form'],
                                     'concept': option['concept'], 'level': option['level']}
            for group, keys in ((line_members, [key for key, years in option['members'].items() if year in years]),
                                (line_reconciling, used)):
                for key in keys:
                    years = option['members'].get(key) or option['reconciling'].get(key)
                    obs = years[year]
                    canonical = members.canonical(key)
                    entry = group.setdefault(canonical, {'label': _label(canonical), 'values': {}, 'sources': {}, 'versions': {}})
                    entry['values'][str(year)] = _plain(obs['value'])
                    entry['sources'][str(year)] = _document_source(record, option['concept'], key, obs)
        # Every filing's reading of every member-year, oldest filing first.
        for record in reversed(newest_first):
            option = chosen.get(record['accession'])
            if option is None:
                continue
            for group_name, keyed in (('members', option['members']), ('reconciling', option['reconciling'])):
                group = line_members if group_name == 'members' else line_reconciling
                for key, years in keyed.items():
                    canonical = members.canonical(key)
                    if canonical not in group:
                        continue
                    for year, obs in years.items():
                        if str(year) not in group[canonical]['values']:
                            continue
                        versions = group[canonical]['versions'].setdefault(str(year), [])
                        versions.append({'value': _plain(obs['value']), 'accession': record['accession'],
                                         'filed': record['filed'], 'concept': option['concept'], 'member': key,
                                         'decimals': obs['decimals']})
        for group_name, group in (('segment', line_members), ('reconciling', line_reconciling)):
            for canonical, entry in group.items():
                for year, versions in entry['versions'].items():
                    distinct = []
                    for version in versions:
                        if not distinct or distinct[-1]['value'] != version['value']:
                            distinct.append(version)
                    if len(distinct) > 1:
                        kinds = ['rounding' if _within_rounding(a, b) else 'restatement' for a, b in zip(distinct, distinct[1:])]
                        restatements.append({'line': line, 'member': canonical, 'label': entry['label'], 'role': group_name,
                                             'fiscal_year': int(year), 'first_reported': versions[0],
                                             'latest': versions[-1],
                                             'kind': 'restatement' if 'restatement' in kinds else 'rounding',
                                             'difference': _plain(Decimal(str(versions[-1]['value'])) -
                                                                  Decimal(str(versions[0]['value']))),
                                             'versions': [dict(version, **({'change': kinds[index - 1]} if index else {}))
                                                          for index, version in enumerate(distinct)]})
        # Figures of an earlier structure that a later filing replaced (Apple's Retail segment for
        # fiscal 2013-2014, Microsoft's five segments before fiscal 2014): kept beside the series.
        superseded = {}
        for record in reversed(newest_first):
            option = chosen.get(record['accession'])
            if option is None:
                continue
            for key, years in option['members'].items():
                canonical = members.canonical(key)
                for year, obs in years.items():
                    if not first_year <= year <= last_year or str(year) in line_members.get(canonical, {}).get('values', {}):
                        continue
                    entry = superseded.setdefault(canonical, {'label': _label(canonical), 'values': {}, 'sources': {}, 'versions': {}})
                    entry['values'][str(year)] = _plain(obs['value'])
                    entry['sources'][str(year)] = _document_source(record, option['concept'], key, obs)
                    entry['versions'].setdefault(str(year), []).append({'value': _plain(obs['value']), 'accession': record['accession'],
                                                                         'filed': record['filed'], 'concept': option['concept'],
                                                                         'member': key})
        breaks.extend(_breaks(line, basis, chosen, members, line_members, line_reconciling))
        output_lines[line] = {'unit': _line_unit(basis, chosen, line), 'basis': line_basis,
                              'members': line_members, 'reconciling': line_reconciling, 'superseded': superseded}
        tie_out[line] = line_ties
        for year in range(first_year, last_year + 1):
            if year not in basis:
                gaps.append({'line': line, 'fiscal_year': year, 'reason': _missing_reason(year, records, line)})
    member_table = {}
    for line in output_lines.values():
        for role, group in (('segment', line['members']), ('reconciling', line['reconciling'])):
            for canonical, entry in group.items():
                item = member_table.setdefault(canonical, {'label': entry['label'], 'role': role, 'aliases': [],
                                                           'fiscal_years': set()})
                item['fiscal_years'] |= {int(year) for year in entry['values']}
    for line in output_lines.values():
        for canonical, entry in line['superseded'].items():
            item = member_table.setdefault(canonical, {'label': entry['label'], 'role': 'superseded', 'aliases': [],
                                                       'fiscal_years': set()})
            item['fiscal_years'] |= {int(year) for year in entry['values']}
    mappings = [mapping for mapping in members.mappings if mapping['mapped_to'] in member_table]
    for mapping in mappings:
        member_table[mapping['mapped_to']]['aliases'].append(mapping['member'])
    for item in member_table.values():
        years = sorted(item.pop('fiscal_years'))
        item['first_year'], item['last_year'] = (years[0], years[-1]) if years else (None, None)
        item['aliases'] = sorted(set(item['aliases']))
    failures = [{'line': line, 'fiscal_year': int(year), 'difference': result.get('difference'), 'filing': result['filing']}
                for line, years in tie_out.items() for year, result in years.items() if result.get('ties') is False]
    filings_out = [{key: record[key] for key in ('accession', 'cik', 'form', 'filed', 'report_date', 'fiscal_year', 'status',
                                                  'index_url', 'document_url', 'document_kind', 'fact_count', 'segment_axis', 'note')
                    if key in record} for record in records]
    for item, record in zip(filings_out, records):
        if record.get('conflicts'):
            item['conflicting_facts'] = record['conflicts'][:20]
    return {'filings': filings_out, 'members': member_table, 'member_mappings': mappings,
            'lines': output_lines, 'tie_out': tie_out, 'tie_failures': failures,
            'restatements': restatements, 'breaks': breaks, 'gaps': gaps}


def _line_unit(basis, chosen, line):
    """The currency of the chosen facts (each filing reports one line in one currency)."""
    units = Counter(obs.get('unit') for record in basis.values() for years in chosen[record['accession']]['members'].values()
                    for obs in years.values())
    return units.most_common(1)[0][0] if units else None


def _option_view(option, year, members):
    """One option's segments, reconciling items, reconciling total and decimals for one year.

    The total is the reconciling items plus facts that explained the rest.
    """
    segments = {members.canonical(key): years[year]['value'] for key, years in option['members'].items() if year in years}
    decimals = {members.canonical(key): years[year]['decimals'] for key, years in option['members'].items() if year in years}
    reconciling, total = {}, Decimal(0)
    if year in option['ties']:
        result, used = option['ties'][year]
        reconciling = {members.canonical(key): option['reconciling'][key][year]['value'] for key in used}
        decimals.update({members.canonical(key): option['reconciling'][key][year]['decimals'] for key in used})
        total = sum(reconciling.values(), Decimal(0)) + sum((Decimal(str(value)) for value in
                                                            (result.get('explained_by') or {}).values()), Decimal(0))
    return segments, reconciling, total, decimals


def _precision_unit(decimals):
    known = [value for value in decimals if value is not None]
    return Decimal(10) ** (-min(known)) if known else Decimal(0)


def _within_rounding(old, new):
    """Two readings that differ by less than one unit of the coarser one's precision (thousands then millions)."""
    a, b = old.get('decimals'), new.get('decimals')
    if a is None or b is None or a == b:
        return False
    return abs(Decimal(str(old['value'])) - Decimal(str(new['value']))) < _precision_unit([a, b])


def _breaks(line, basis, chosen, members, line_members, line_reconciling):
    """Year boundaries where the chosen series changes basis (a later filing restated or reorganized it)."""
    found = []
    years = sorted(basis)
    for earlier, later in zip(years, years[1:]):
        if later != earlier + 1:
            found.append({'line': line, 'between': [earlier, later], 'kind': 'gap',
                          'note': 'No filing in the window presents the years between.'})
            continue
        earlier_record, later_record = basis[earlier], basis[later]
        if earlier_record['accession'] == later_record['accession']:
            continue
        earlier_option, later_option = chosen[earlier_record['accession']], chosen[later_record['accession']]
        if later not in earlier_option['years']:
            found.append({'line': line, 'between': [earlier, later], 'kind': 'unverified',
                          'earlier_basis': earlier_record['accession'], 'later_basis': later_record['accession'],
                          'note': f'The filing supplying fiscal {earlier} does not present fiscal {later}, so comparability is unknown.'})
            continue
        old_segments, old_reconciling, old_total, old_decimals = _option_view(earlier_option, later, members)
        new_segments, new_reconciling, new_total, new_decimals = _option_view(later_option, later, members)
        record = {'line': line, 'between': [earlier, later],
                  'earlier_basis': {'filing': earlier_record['accession'], 'filed': earlier_record['filed']},
                  'later_basis': {'filing': later_record['accession'], 'filed': later_record['filed']}}
        added, removed = sorted(set(new_segments) - set(old_segments)), sorted(set(old_segments) - set(new_segments))
        if added or removed:
            record.update(kind='reorganization', segments_added=added, segments_removed=removed,
                          note=(f'Fiscal {earlier} is shown in the earlier segment structure and fiscal {later} onward in the '
                                f'structure the later filing introduced; the earlier filing\'s fiscal {later} figures are kept '
                                'as versions.'))
            if earlier_option['concept'] != later_option['concept']:
                # The segment list changed with the concept read, not necessarily with the business
                # (Disney tags Experiences' depreciation only under the broader concept from fiscal 2023).
                record.update(concept_change=True, concepts={'from': earlier_option['concept'], 'to': later_option['concept']},
                              note=(f'The filing supplying fiscal {later} reads this line under {later_option["concept"]}, '
                                    f'the earlier one under {earlier_option["concept"]}; the segments each concept covers '
                                    'differ, so fiscal ' f'{earlier} and {later} are not comparable. The earlier filing\'s '
                                    f'fiscal {later} figures are kept as versions.'))
            found.append(record)
            continue
        changed = {}
        # Reconciling items are compared one by one when both filings name the same ones, otherwise
        # as a total: Apple moved its corporate costs from expense tags to one operating-income tag.
        same_items = set(old_reconciling) == set(new_reconciling)
        names = set(old_segments) | (set(old_reconciling) | set(new_reconciling) if same_items else set())
        rounded = []
        for name in sorted(names):
            old = old_segments.get(name, old_reconciling.get(name))
            new = new_segments.get(name, new_reconciling.get(name))
            # A reconciling item reported as zero and later left out is not a restatement.
            if old != new and {old, new} - {None, 0}:
                unit = _precision_unit([old_decimals.get(name), new_decimals.get(name)])
                if (old is not None and new is not None and old_decimals.get(name) != new_decimals.get(name) and
                        abs(new - old) < unit):
                    # Thousands re-reported in millions (Nvidia, fiscal 2014): rounding, not a restatement.
                    rounded.append(name)
                    continue
                changed[name] = {'earlier_basis': _plain(old), 'restated': _plain(new),
                                 'difference': _plain(new - old) if old is not None and new is not None else None}
        failed = [option['ties'].get(later, ({},))[0].get('ties') is False for option in (earlier_option, later_option)]
        if not same_items and old_total != new_total:
            unit = _precision_unit(list(old_decimals.values()) + list(new_decimals.values())) * max(
                1, len(old_reconciling) + len(new_reconciling))
            if any(failed):
                # A tie that failed leaves its reconciling total incomplete (Broadcom, fiscal 2023-2025).
                record['reconciling_total_not_compared'] = (f'The tie-out for fiscal {later} failed in '
                                                            f'{"the earlier" if failed[0] else "the later"} filing, so '
                                                            'its reconciling total is not a basis for comparison.')
            elif abs(new_total - old_total) >= unit:
                changed['reconciling_total'] = {'earlier_basis': _plain(old_total), 'restated': _plain(new_total),
                                                'difference': _plain(new_total - old_total)}
        concept_change = earlier_option['concept'] != later_option['concept']
        if rounded:
            record['rounding_only'] = rounded
        if changed:
            segment_changes = [name for name in changed if name in old_segments or name in new_segments]
            scope = 'segments' if segment_changes else 'reconciling_items_only'
            record.update(kind='restatement', restated_values=changed, concept_change=concept_change, scope=scope,
                          note=(f'The filing supplying fiscal {later} restated it; fiscal {earlier} was never shown on the '
                                'restated basis, so the two years are not comparable.' if scope == 'segments' else
                                f'The filing supplying fiscal {later} restated only reconciling items for it; the segment '
                                f'figures of fiscal {earlier} and {later} are on one basis, the consolidated bridge is not.'))
            found.append(record)
    return found


def _missing_reason(year, records, line):
    presenting = [record for record in records if record['status'] == 'read' and
                  any(year in years for slots in record['observations'].get(line, {}).values() for years in slots.values())]
    if presenting:
        return 'Filings present this year but none could be tied to segments for this line.'
    read = [record for record in records if record['status'] == 'read']
    if not read:
        return 'No annual filing in the window could be read.'
    earliest = min(read, key=lambda record: record['filed'])
    if year < earliest['fiscal_year'] - 2:
        return (f'The earliest annual filing read (fiscal {earliest["fiscal_year"]}, filed {earliest["filed"]}) presents '
                f'fiscal {earliest["fiscal_year"] - 2} onward at most.')
    return 'The annual filings that present this year tag no segment facts for this line (notes block-tagged or not tagged).'


def collect_history(cik, *, cache_dir, companyfacts=None, years=DEFAULT_YEARS, as_of=None, fetch=None, offline=False,
                    segments=True, predecessor_ciks=(), index_max_age_hours=INDEX_MAX_AGE_HOURS,
                    max_document_bytes=MAX_SOURCE_BYTES):
    """Annual record and segment history for one SEC filer, every value traced to its filing.

    ``companyfacts`` is the SEC company-facts payload when the caller already
    holds it (the pipeline fetches it once per company); otherwise it is
    fetched. ``years`` caps the history at the latest fiscal years (None for
    every year the record holds; otherwise a positive integer). ``as_of`` (a
    date or YYYY-MM-DD) keeps only filings made by that date. Every sec.gov
    response is cached under ``cache_dir``; with ``offline=True`` nothing is
    fetched. ``fetch`` replaces the network call (tests). ``predecessor_ciks``
    names registrants the issuer succeeded (Alphabet succeeded Google Inc., CIK
    1288776, in 2015); their annual filings extend the history back, each value
    keeping its own registrant's filing. ``max_document_bytes`` raises the 20 MB
    limit on one sec.gov document (the largest bank 10-Ks are 25-60 MB).
    """
    cik = _cik(cik)
    as_of = validate_as_of(as_of)
    if years is not None and (isinstance(years, bool) or not isinstance(years, int) or years < 1):
        raise ValueError('years must be a positive integer, or None for every year the record holds')
    predecessor_ciks = [_cik(other) for other in predecessor_ciks or () if _cik(other) != cik]
    retriever = _Retriever(cache_dir, fetch=fetch, offline=offline, index_max_age_hours=index_max_age_hours,
                           max_bytes=max_document_bytes)
    url = f'{COMPANYFACTS}/CIK{cik:010d}.json'
    try:
        payload = companyfacts if companyfacts is not None else retriever.json(url, mutable=True)
    except HistoryUnavailable as error:
        if 'HTTP 404' in str(error):
            raise HistoryUnavailable(f'SEC company facts not found for CIK {cik} (HTTP 404): no such registrant, or it '
                                     'files no XBRL financial statements') from None
        raise
    if not isinstance(payload, dict) or _cik(payload.get('cik', cik)) != cik:
        raise HistoryUnavailable('SEC company facts do not match the requested CIK')
    gaap = (payload.get('facts') or {}).get('us-gaap') or {}
    gaps = []
    try:
        identity = submissions_identity(cik, retriever)
    except HistoryUnavailable as error:
        identity = {'name': None, 'sic': None, 'sic_description': None}
        gaps.append({'reason': f'Registrant name and SIC code unavailable from the SEC submissions index: {error}'})
    full_calendar, offset = fiscal_calendar(gaap, as_of)
    predecessors = []
    for other in predecessor_ciks:
        data = retriever.json(f'{COMPANYFACTS}/CIK{other:010d}.json', mutable=True)
        if not isinstance(data, dict) or _cik(data.get('cik', other)) != other:
            raise HistoryUnavailable('SEC company facts do not match the predecessor CIK')
        predecessors.append((other, data))
        known = {entry['fiscal_year'] for entry in full_calendar}
        earlier, _ = fiscal_calendar((data.get('facts') or {}).get('us-gaap') or {}, as_of)
        full_calendar = sorted(full_calendar + [entry for entry in earlier if entry['fiscal_year'] not in known],
                               key=lambda entry: entry['fiscal_year'])
    calendar = full_calendar[-years:] if years else full_calendar
    issuer = issuer_kind(gaap, identity['sic'], as_of)
    # The registrant's own name: company facts can carry a subsidiary's (Bank of America's
    # record is labelled "BofA Finance LLC").
    result = {'schema': SCHEMA, 'cik': cik, 'entity': identity['name'] or payload.get('entityName'),
              'entity_source': 'submissions' if identity['name'] else 'companyfacts',
              'companyfacts_entity': payload.get('entityName'), 'sic': identity['sic'],
              'sic_description': identity['sic_description'], 'issuer_kind': issuer, 'as_of': as_of,
              'generated_at': datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
              'companyfacts_url': url, 'fiscal_years': calendar, 'fiscal_year_label_offset': offset,
              'available_fiscal_years': ({'first': full_calendar[0]['fiscal_year'], 'last': full_calendar[-1]['fiscal_year']}
                                         if full_calendar else None),
              'period_changes': period_changes(gaap, calendar, as_of, cik),
              'gaps': gaps}
    if predecessors:
        result['predecessors'] = [{'cik': other, 'entity': data.get('entityName'),
                                   'companyfacts_url': f'{COMPANYFACTS}/CIK{other:010d}.json'} for other, data in predecessors]
    if years and full_calendar and len(full_calendar) < years and not predecessor_ciks:
        gaps.append({'reason': (f'The company-facts record starts at fiscal {full_calendar[0]["fiscal_year"]}, '
                                f'{len(full_calendar)} of the {years} years asked for. If the issuer succeeded another '
                                'registrant (a holding-company reorganization or redomicile: Broadcom Inc. succeeded '
                                'Broadcom Limited, CIK 1649338, in 2018), pass that CIK in predecessor_ciks.')})
    if not calendar:
        gaps.append({'reason': 'The company-facts record holds no annual revenue or income period.'})
        result['annual'] = None
        result['segments'] = None
        result['retrieval'] = _retrieval(retriever)
        return result
    if not gaap:
        gaps.append({'reason': 'The company-facts record holds no us-gaap facts (an IFRS filer); '
                               'the package concept lists are us-gaap.'})
    result['annual'] = annual_record(payload, cik=cik, calendar=calendar, as_of=as_of, predecessors=predecessors,
                                     issuer=issuer)
    if segments:
        first_end = calendar[0]['end']
        try:
            name, filings = annual_filings(cik, retriever, earliest=first_end, as_of=as_of)
            if name and not result['entity']:
                result['entity'] = name
            for other, _ in predecessors:
                _, earlier = annual_filings(other, retriever, earliest=first_end, as_of=as_of)
                # A joint filing (Alphabet and Google Inc., fiscal 2015) is listed under both registrants.
                seen = {filing['accession'] for filing in filings}
                filings += [dict(filing, cik=other) for filing in earlier if filing['accession'] not in seen]
            filings.sort(key=lambda filing: (filing['filed'], filing['accession']))
            result['segments'] = segment_history(cik, filings, retriever, calendar, offset, result['annual']['lines'],
                                                 first_year=calendar[0]['fiscal_year'], last_year=calendar[-1]['fiscal_year'])
        except HistoryUnavailable as error:
            result['segments'] = None
            gaps.append({'reason': f'Segment history unavailable: {error}'})
    result['retrieval'] = _retrieval(retriever)
    return result


def _retrieval(retriever):
    return {'network_requests': retriever.network_requests, 'cache_hits': retriever.cache_hits,
            'stale_indexes_reused': retriever.stale_reuse, 'offline': retriever.offline}

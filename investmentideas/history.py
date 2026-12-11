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
import itertools
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request
import xml.etree.ElementTree as ET

from . import evidence_tables, roic
from .research import _FilingIndex, _InlineFactParser, _inline_number, exchangeable_units_statement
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
        self.not_found = 0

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
        missing = path.with_name(path.name + '.404')
        if not mutable and missing.is_file():
            # A filing document the archive does not hold (an older filing without a linkbase): not asked again.
            self.cache_hits += 1
            raise HistoryUnavailable('SEC HTTP 404 (recorded in the cache)')
        if self.offline:
            raise HistoryUnavailable('not in the history cache (offline run)')
        try:
            raw = self.fetch(url)
        except HistoryUnavailable as error:
            if not mutable and 'HTTP 404' in str(error):
                self.not_found += 1
                missing.parent.mkdir(parents=True, exist_ok=True)
                missing.write_bytes(b'')
            if path.is_file():
                self.stale_reuse.append(url)
                self.cache_hits += 1
                return path.read_bytes()
            raise
        except (RuntimeError, OSError, ValueError):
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


def parse_instance(raw, max_bytes=MAX_SOURCE_BYTES, keep=_keep):
    """Numeric facts of an XBRL instance document (EX-101.INS or the SEC's extracted instance).

    Returns ``[{'concept', 'dims', 'start', 'end', 'instant', 'value', 'decimals', 'unit'}]``
    with ``value`` an exact Decimal string. Documents declaring a DTD or entities are refused.
    ``keep(concept, dims)`` filters the facts (the segment reader's ``_keep`` by default);
    None keeps every fact, whatever its dimensions (the face statements need them all).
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
        if keep is not None and not keep(concept, context['dims']):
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


def parse_inline(document, max_bytes=MAX_SOURCE_BYTES, keep=_keep):
    """Numeric facts of an inline XBRL document, in the shape of ``parse_instance`` (``keep`` as there).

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
        if value is None or concept is None or (keep is not None and not keep(concept, context['dims'])):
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
    Every fact is returned, whatever its dimensions: a face line tagged on two
    axes (Ford's debt by segment and consolidation item) is read, not dropped;
    the segment reader filters with ``_keep`` itself.
    """
    folder = _folder(cik, filing['accession'])
    tried = []
    primary = None
    if filing.get('is_inline') and filing.get('primary_document'):
        url = folder + filing['primary_document']
        try:
            facts = parse_inline(retriever.get(url), getattr(retriever, 'max_bytes', MAX_SOURCE_BYTES), keep=None)
            statements = {'us-gaap:Assets', 'us-gaap:LiabilitiesAndStockholdersEquity', 'us-gaap:StockholdersEquity'}
            if facts and any(fact['concept'] in statements for fact in facts):
                return facts, {'kind': 'inline_xbrl', 'url': url}
            if facts:
                # The statements are in another inline document of the filing (IBM's annual report exhibit): the SEC's
                # extracted instance holds every document's facts.
                primary = (facts, {'kind': 'inline_xbrl', 'url': url})
                tried.append('the inline primary document holds no balance-sheet facts')
            else:
                tried.append('the inline primary document held no numeric facts')
        except (HistoryUnavailable, ValueError) as error:
            tried.append(f'the inline primary document was unreadable ({error})')
    index_url = filing_index_url(cik, filing['accession'])
    try:
        documents = _index_documents(retriever.get(index_url).decode('utf-8', errors='replace'))
    except HistoryUnavailable as error:
        if primary:
            return primary
        raise HistoryUnavailable('; '.join(tried + [f'the filing index was unavailable ({error})'])) from None
    choice = next(((name, 'xml_instance') for kind, _, name in documents if kind == 'EX-101.INS'), None)
    if choice is None:
        choice = next(((name, 'extracted_instance') for kind, description, name in documents
                       if 'EXTRACTED XBRL INSTANCE' in description or name.endswith('_htm.xml')), None)
    if choice is None:
        if primary:
            return primary
        raise HistoryUnavailable('; '.join(tried + ['the filing index lists no XBRL instance']))
    url = folder + choice[0]
    try:
        facts = parse_instance(retriever.get(url), getattr(retriever, 'max_bytes', MAX_SOURCE_BYTES), keep=None)
    except (HistoryUnavailable, ValueError) as error:
        if primary:
            return primary
        raise HistoryUnavailable('; '.join(tried + [f'the XBRL instance was unreadable ({error})'])) from None
    if primary and len(facts) <= len(primary[0]):
        return primary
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
# A utility's total operating revenues are RegulatedAndUnregulatedOperatingRevenue (NextEra presents 'Operating
# revenues' under it, $27,412m for 2025), its regulated part alone ElectricUtilityRevenue or RegulatedOperatingRevenue.
REVENUE = _insert_after(evidence_tables.REVENUE, 'Revenues', ('RevenuesNetOfInterestExpense',
                                                              'RegulatedAndUnregulatedOperatingRevenue'))
REVENUE = REVENUE + tuple(name for name in ('RegulatedOperatingRevenue', 'ElectricUtilityRevenue') if name not in REVENUE)
# Totals selected over a narrower revenue concept that is below them (evidence_tables' rule).
REVENUE_TOTALS = ('Revenues', 'RevenuesNetOfInterestExpense', 'RegulatedAndUnregulatedOperatingRevenue')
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
                         'LiabilityForUnpaidClaimsAndClaimsAdjustmentExpenseNet', 'PolicyholderContractDeposits',
                         'LiabilityForFuturePolicyBenefitsAndUnpaidClaimsAndClaimsAdjustmentExpense')
DEPOSIT_PARTS = ('InterestBearingDepositLiabilities', 'NoninterestBearingDepositLiabilities')
FINANCIAL_LEVERAGE = 4.0
STRUCTURE_SHARE = .10
# Reserves this large make an insurer even where the income statement presents an operating income line.
INSURER_RESERVES_ALONE = .25


def _latest_instant(gaap, concept, as_of=None, end=None):
    best = None
    for unit, row in _rows(gaap, concept, as_of=as_of):
        if 'start' in row or len(unit) != 3 or (end and row['end'] != end):
            continue
        if best is None or (row['end'], row['filed']) > (best['end'], best['filed']):
            best = row
    return best


# Outside the financial SIC codes, deposits or policy reserves make a bank or an insurer only where that business is
# the larger part of revenue too: GE's run-off insurance book is 32% of its liabilities and under a tenth of revenue.
STRUCTURE_REVENUE_SHARE = .50
CAPTIVE_RECEIVABLES_SHARE = .20
UTILITY_SIC = frozenset({4911, 4922, 4923, 4924, 4931, 4932, 4939, 4941, 4991})
REIT_SIC = frozenset({6798})
PREMIUM_CONCEPTS = ('PremiumsEarnedNet', 'PremiumsEarnedNetPropertyAndCasualty', 'PremiumsEarnedNetLife', 'InsurancePremiumsRevenueNet')
INTEREST_INCOME_CONCEPTS = ('InterestAndDividendIncomeOperating', 'InterestIncomeOperating', 'InterestAndFeeIncomeLoansAndLeases')
UTILITY_CONCEPTS = ('RegulatedAndUnregulatedOperatingRevenue', 'ElectricUtilityRevenue', 'RegulatedOperatingRevenue',
                    'PublicUtilitiesPropertyPlantAndEquipmentNet', 'PublicUtilitiesPropertyPlantAndEquipmentPlantInService')
REIT_CONCEPTS = ('RealEstateInvestmentPropertyNet', 'RealEstateInvestmentPropertyAtCost')
FACE_FINANCE_RECEIVABLE = re.compile(r'(?:Financ\w*|NotesAndLoans|Loans|Finance)\w*Receivable|Receivables?\w*(?:Financ|FromFinancing)|'
                                     r'NetInvestmentIn\w*Leases?|LeaseReceivable|LeasesReceivable')
FACE_FINANCE_RECEIVABLE = re.compile(FACE_FINANCE_RECEIVABLE.pattern + r'|^NotesReceivable')
FACE_FINANCE_RECEIVABLE_EXCLUDE = re.compile(r'^Allowance|^AccruedInterest|^InterestReceivable|^Trade|^Accounts|^Due|^Other|Gross$|Unearned')
SEGMENT_LIKE_AXES = re.compile(r'Segment|Sector|BusinessGroup|ProductOrService|LegalEntity|ConsolidatedEntities|Subsidiar')


def _annual_duration(gaap, concept, end, as_of):
    best = None
    for unit, row in _rows(gaap, concept, as_of=as_of):
        if len(unit) != 3 or 'start' not in row or row['end'] != end or not _annual(row['start'], row['end']):
            continue
        if best is None or row['filed'] > best['filed']:
            best = row
    return best


def captive_finance(face, day=None):
    """{'basis', 'members'?, 'receivables_share'?} where an operating company's face balance sheet shows a captive
    finance arm, else None: a finance member on a segment, product or legal-entity axis the balance sheet presents
    (Ford Credit, GM Financial, Caterpillar's Financial Products), or financing receivables of at least a fifth of
    total assets (Deere's financing receivables)."""
    statement = ((face or {}).get('statements') or {}).get('balance')
    if not statement:
        return None
    members = sorted(member for axis, items in (statement.get('members') or {}).items() if SEGMENT_LIKE_AXES.search(_local(axis))
                     for member in items if CAPTIVE_MEMBER.search(_local(member)) and not CAPTIVE_NOT.search(_local(member)))
    day = day or max(face_dates(face), default=None)
    share = None
    if day:
        assets = _safe_read(face, 'balance', 'us-gaap:Assets', day)
        receivables = Decimal(0)
        for line in _balance_lines(face):
            local = _local(line['concept'])
            if line['section'] in ('assets', 'current_assets') and FACE_FINANCE_RECEIVABLE.search(local) and \
                    not FACE_FINANCE_RECEIVABLE_EXCLUDE.search(local):
                receivables += Decimal(str(_safe_read(face, 'balance', line['concept'], day) or 0))
        share = float(receivables / assets) if assets else None
    if members:
        return {'basis': (f'The balance sheet of {face["accession"]} presents a finance arm as a member '
                          f'({", ".join(_local(member) for member in members)})'), 'members': members,
                'receivables_share': share}
    if share is not None and share >= CAPTIVE_RECEIVABLES_SHARE:
        return {'basis': (f'Financing receivables are {share:.0%} of total assets on the balance sheet of {face["accession"]} '
                          f'on {day}'), 'receivables_share': share}
    return None


def issuer_kind(gaap, sic=None, as_of=None, end=None, face=None):
    """{'kind': bank | insurer | broker_dealer | operating, 'financial', 'basis', 'sic', 'category', 'category_basis',
    'evidence', 'flags'} by SIC code and statement structure together.

    Deposits and policy liabilities are how banks and insurers fund themselves,
    so enterprise value, EV multiples, operating income and ROIC do not mean for
    them what they mean for an operating company. SIC 6000-6199 (depository and
    credit institutions) is a bank and 6300-6399 (insurance carriers) an insurer;
    6200-6299 (brokers, dealers, advisers) counts only with a broker-dealer
    balance sheet (liabilities at least four times equity), so an asset manager
    keeps its EV multiples. Outside those codes the structure decides only where
    both the balance sheet and the income statement show it: deposits or insurance
    reserves of a tenth of liabilities, and interest income or premiums of half of
    revenue. A reserve book alone (GE's run-off insurance, 32% of liabilities and
    under a tenth of revenue) is flagged, and the company stays operating.
    ``category`` adds the operating kinds the statements need read differently: a
    utility (SIC 4911-4941 or regulated revenue and utility plant tagged), a REIT
    (SIC 6798 or real estate investment property of two fifths of assets), and a
    captive-finance manufacturer (``face``: a finance arm presented on the balance
    sheet; captive_finance). ``end`` reads the balance sheet of that date (history
    applies the kind year by year); by default the latest.
    """
    code = int(sic) if isinstance(sic, str) and re.fullmatch(r'\d{4}', sic) else None
    liabilities = _latest_instant(gaap, 'Liabilities', as_of, end)
    total = float(liabilities['val']) if liabilities and liabilities['val'] > 0 else None
    end = liabilities['end'] if liabilities else end

    def share(concepts, base=None):
        found = [_latest_instant(gaap, concept, as_of, end) for concept in concepts] if end else []
        amount = sum(float(row['val']) for row in found if row)
        denominator = base if base is not None else total
        return amount / denominator if denominator else 0.0
    deposits = share(('Deposits',)) or share(DEPOSIT_PARTS)
    reserves = share(INSURANCE_LIABILITIES)
    equity = _latest_instant(gaap, 'StockholdersEquity', as_of, end) if end else None
    leverage = total / float(equity['val']) if total and equity and equity['val'] > 0 else None
    revenue_row = next((row for row in (_annual_duration(gaap, concept, end, as_of) for concept in REVENUE) if row), None) if end else None
    revenue = float(revenue_row['val']) if revenue_row and revenue_row['val'] > 0 else None

    def revenue_share(concepts):
        found = next((row for row in (_annual_duration(gaap, concept, end, as_of) for concept in concepts) if row), None) if end else None
        return float(found['val']) / revenue if found and revenue else 0.0
    premiums, interest = revenue_share(PREMIUM_CONCEPTS), revenue_share(INTEREST_INCOME_CONCEPTS)
    assets_row = _latest_instant(gaap, 'Assets', as_of, end) if end else None
    assets = float(assets_row['val']) if assets_row and assets_row['val'] > 0 else None
    property_share = share(REIT_CONCEPTS[:1], assets) if assets else 0.0
    evidence = {'balance_sheet_date': end, 'deposits_share_of_liabilities': round(deposits, 4),
                'reserves_share_of_liabilities': round(reserves, 4), 'premiums_share_of_revenue': round(premiums, 4),
                'interest_income_share_of_revenue': round(interest, 4), 'leverage': round(leverage, 2) if leverage else None,
                'real_estate_share_of_assets': round(property_share, 4)}
    result = {'sic': f'{code:04d}' if code else None, 'evidence': evidence, 'flags': []}

    def financial(kind, basis):
        return dict(result, kind=kind, financial=True, basis=basis, category=kind, category_basis=basis)
    income_lines = _face_concepts(face, 'income') or set() if face else set()
    evidence['face_presents_operating_income'] = ('us-gaap:OperatingIncomeLoss' in income_lines) if face else None
    # The SIC code is a prior; what the company reports decides. A bank funds itself with deposits (or, without them,
    # is a lender geared at least four to one whose revenue is mostly interest); an insurer carries claim and policy
    # reserves. Strategy (SIC 6199: no deposits, liabilities 0.24 times equity) and Euronet (SIC 6099) are operating.
    if code is not None and 6000 <= code <= 6199:
        if deposits >= STRUCTURE_SHARE:
            return financial('bank', f'SIC {code:04d} (depository and credit institutions) with deposits {deposits:.0%} of '
                                     f'liabilities on {end}')
        if leverage is not None and leverage >= FINANCIAL_LEVERAGE and interest >= STRUCTURE_REVENUE_SHARE:
            return financial('bank', f'SIC {code:04d} (credit institutions) with liabilities {leverage:.1f} times equity and '
                                     f'interest income {interest:.0%} of revenue on {end}: a lender funded by debt')
        result['flags'].append(f'SIC {code:04d} is a depository or credit code, but deposits are {deposits:.0%} of liabilities'
                               + (f' and liabilities {leverage:.1f} times equity' if leverage is not None else '') +
                               f' on {end}: not a bank balance sheet; it is treated as operating.')
    if code is not None and 6300 <= code <= 6399:
        if (reserves >= STRUCTURE_SHARE or premiums >= .25) and \
                not (evidence['face_presents_operating_income'] and reserves < INSURER_RESERVES_ALONE):
            return financial('insurer', f'SIC {code:04d} (insurance carriers) with claim and policy reserves {reserves:.0%} of '
                                        f'liabilities on {end}')
        result['flags'].append(f'SIC {code:04d} is an insurance code, but ' + (
            f'claim and policy reserves are {reserves:.0%} of liabilities and the income statement presents operating income '
            '(a managed-care or insurance-services company whose reserves are short-tailed)' if reserves >= STRUCTURE_SHARE else
            f'claim and policy reserves are {reserves:.0%} of liabilities') + f' on {end}: it is treated as operating.')
    if code is not None and 6200 <= code <= 6299 and leverage is not None and leverage >= FINANCIAL_LEVERAGE:
        return financial('broker_dealer', f'SIC {code:04d} (brokers and dealers) with liabilities {leverage:.1f} times '
                                          f'equity on {end}')
    if deposits >= STRUCTURE_SHARE and interest >= STRUCTURE_REVENUE_SHARE:
        return financial('bank', f'deposits are {deposits:.0%} of liabilities and interest income {interest:.0%} of revenue on {end}')
    if reserves >= STRUCTURE_SHARE and premiums >= STRUCTURE_REVENUE_SHARE and \
            not (evidence['face_presents_operating_income'] and reserves < INSURER_RESERVES_ALONE):
        return financial('insurer', f'insurance claim and policy reserves are {reserves:.0%} of liabilities and premiums '
                                    f'{premiums:.0%} of revenue on {end}')
    if deposits >= STRUCTURE_SHARE:
        result['flags'].append(f'Deposits are {deposits:.0%} of liabilities on {end}, but interest income is {interest:.0%} '
                               'of revenue: a bank inside an operating company; it is treated as operating.')
    if reserves >= STRUCTURE_SHARE:
        result['flags'].append(f'Insurance claim and policy reserves are {reserves:.0%} of liabilities on {end}, but premiums '
                               f'are {premiums:.0%} of revenue: an insurance book inside an operating company; it is treated '
                               'as operating.')
    basis = (f'SIC {code:04d}' if code else 'no SIC code read') + ' and no bank or insurer balance sheet and income statement'
    if code is not None and 6200 <= code <= 6299:
        basis = (f'SIC {code:04d} (brokers, dealers and advisers) with liabilities ' +
                 (f'{leverage:.1f} times equity' if leverage is not None else 'not comparable to equity') +
                 ', not a broker-dealer balance sheet')
    out = dict(result, kind='operating', financial=False, basis=basis, category='operating', category_basis=basis)
    utility_tags = [concept for concept in UTILITY_CONCEPTS if concept in (gaap or {})]
    captive = captive_finance(face, end if end and end in face_dates(face) else None) if face else None
    if code in UTILITY_SIC or (utility_tags and code is None):
        out.update(category='utility', category_basis=(f'SIC {code:04d} (electric, gas and water utilities)' if code in UTILITY_SIC
                                                       else 'regulated revenue or utility plant tagged: ' + ', '.join(utility_tags)))
        if utility_tags:
            evidence['utility_concepts'] = utility_tags
    elif code in REIT_SIC or property_share >= .40:
        out.update(category='reit', category_basis=(f'SIC {code:04d} (real estate investment trusts)' if code in REIT_SIC else
                                                    f'real estate investment property is {property_share:.0%} of assets on {end}'))
    elif captive:
        out.update(category='captive_finance', category_basis=captive['basis'] + ': consolidated debt includes the finance '
                   'arm\'s, which funds receivables, not the operating business.', captive_finance=captive)
    return out


# ---------------------------------------------------------------------------
# Filer scope (version 1): US domestic 10-K filers whose statements follow an operating company's layout.

# Owner decision, 30 November 2026: three more shapes are outside version 1, each read from what the company files and reports.
SCOPE_SHAPES = ('spac_born', 'merger_successor', 'up_c')
SCOPE_CATEGORIES = ('operating', 'foreign', 'no_us_gaap_facts', 'partnership_or_trust', 'bank', 'insurer', 'financial_layout',
                    'reit', 'utility') + SCOPE_SHAPES
SCOPE_TRUST_SHARE = .50          # a blank-check company's trust account is most of its assets
SCOPE_RESTATED_ASSETS = .10      # a balance sheet restated by a tenth of its total is another entity's
SCOPE_WINDOW_YEARS = 16

# The successor 10-Ks explicitly identify the accounting predecessors. Each
# transition also has to reconcile on its shared annual period before use.
_REVIEWED_TRANSITIONS = {1730168: (
    {'predecessor': 1649338, 'successor': 1730168, 'effective': '2018-04-04',
     'before': '0001649338-17-000158', 'after': '0001730168-18-000084',
     'document': 'avgo-11042018x10k.htm', 'start': '2016-10-31', 'end': '2017-10-29', 'balance_reduction': 0,
     'note': "The April 2018 redomiciliation retained Broadcom Limited's historical accounting basis."},
    {'predecessor': 1441634, 'successor': 1649338, 'effective': '2016-02-01',
     'before': '0001441634-15-000089', 'after': '0001649338-16-000151',
     'document': 'avgo-10302016x10k.htm', 'start': '2014-11-03', 'end': '2015-11-01', 'balance_reduction': 77_000_000,
     'note': 'Years before FY2016 show Avago. FY2016 includes the acquired Broadcom business from February 1. '
             'Growth across that year includes the acquisition.'},
)}


def reviewed_predecessor_ciks(cik):
    """The candidate chain in successor-to-predecessor order. Collection still has to reconcile it."""
    return tuple(transition['predecessor'] for transition in _REVIEWED_TRANSITIONS.get(cik, ()))


def reporting_continuity_note(history):
    """The comparability disclosures for a reconciled historical series, oldest first."""
    edges = (history or {}).get('reporting_continuity') or []
    return ' '.join(edge['note'] for edge in reversed(edges))


def _overlap_fact(payload, concepts, unit, accession, start, end, as_of):
    gaap = ((payload.get('facts') or {}).get('us-gaap') or {})
    values = {row['val'] for concept in concepts for kind, row in _rows(gaap, concept, as_of=as_of)
              if kind == unit and row['accn'] == accession and row.get('start') == start and row['end'] == end}
    return next(iter(values)) if len(values) == 1 else None


def _reporting_continuity(cik, payload, predecessors, as_of):
    """An exact SEC filing bridge for each reviewed transition, or an empty result."""
    transitions = _REVIEWED_TRANSITIONS.get(cik, ())
    if not transitions or tuple(other for other, _ in predecessors) != reviewed_predecessor_ciks(cik):
        return []
    records = {cik: payload, **dict(predecessors)}
    reconciled = []
    for edge in transitions:
        values = {}
        for name, concepts, unit, start in (
            ('revenue', ('SalesRevenueNet', 'Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax'), 'USD', edge['start']),
            ('assets', ('Assets',), 'USD', None),
            ('liabilities', ('Liabilities',), 'USD', None),
            ('equity', ('StockholdersEquity',), 'USD', None),
            ('shares', ('CommonStockSharesOutstanding',), 'shares', None),
        ):
            prior = _overlap_fact(records[edge['predecessor']], concepts, unit, edge['before'], start, edge['end'], as_of)
            after = _overlap_fact(records[edge['successor']], concepts, unit, edge['after'], start, edge['end'], as_of)
            reduction = edge['balance_reduction'] if name in ('assets', 'liabilities') else 0
            if prior is None or after is None or prior - after != reduction:
                return []
            values[name] = {'before': prior, 'after': after}
        accession = edge['after'].replace('-', '')
        reconciled.append({'predecessor_cik': edge['predecessor'], 'successor_cik': edge['successor'],
                           'effective_date': edge['effective'], 'comparison_end': edge['end'],
                           'predecessor_accession': edge['before'], 'successor_accession': edge['after'],
                           'balance_reduction_usd': edge['balance_reduction'], 'overlap': values, 'note': edge['note'],
                           'url': f"https://www.sec.gov/Archives/edgar/data/{edge['successor']}/{accession}/{edge['document']}"})
    return reconciled
SCOPE_TRUST_CONCEPT = re.compile(r'^AssetsHeldInTrust(?:Noncurrent|Current)?$|TrustAccount')
SCOPE_PREMIUMS = PREMIUM_CONCEPTS + ('HealthCareOrganizationPremiumRevenue', 'PremiumsEarnedNetAccidentAndHealth',
                                     'SupplementaryInsuranceInformationPremiumRevenue', 'PremiumsWrittenNet')
SCOPE_INTEREST = INTEREST_INCOME_CONCEPTS + ('InterestAndDividendIncomeOperatingIncludingFeesAndOtherIncome',
                                             'InterestIncomeLoansAndLeases')
SCOPE_RESERVES_ALONE = .40
SCOPE_RESERVES = INSURANCE_LIABILITIES + ('LiabilityForUnpaidClaimsAndClaimsAdjustmentExpense', 'UnearnedPremiums',
                                          'LiabilityForClaimsAndClaimsAdjustmentExpensePropertyCasualtyLiability',
                                          'MedicalCostsPayable', 'LiabilityForUnpaidClaimsAndClaimsAdjustmentExpenseHealth')
SCOPE_INTEREST_PATTERN = re.compile(r'^(?:InterestAndFeeIncome\w*|InterestAndDividendIncomeOperating|InterestIncomeOperating|'
                                    r'GrossInvestmentIncomeOperating|InterestIncomeExpenseNet)$')
SCOPE_RECEIVABLES = ('LoansAndLeasesReceivableNetReportedAmount', 'FinancingReceivableExcludingAccruedInterestAfterAllowanceForCreditLoss',
                     'LoansReceivableNet', 'NotesReceivableNet', 'LoansAndLeasesReceivableNetOfDeferredIncome')
SCOPE_INVESTMENTS = ('InvestmentOwnedAtFairValue',)
SCOPE_PREMIUM_SHARE = .50
SCOPE_REAL_ESTATE = ('RealEstateInvestmentPropertyNet', 'RealEstateGrossAtCarryingValue', 'RealEstateInvestmentPropertyAtCost')
# Timberland counts as a REIT's real estate where the SIC code hints at a REIT (Weyerhaeuser, Rayonier).
SCOPE_TIMBER = ('TimberAndTimberlands', 'TimberlandsNet')
SCOPE_LEASE_INCOME = ('OperatingLeaseLeaseIncome', 'OperatingLeasesIncomeStatementLeaseRevenue', 'OperatingLeaseIncome')
SCOPE_UTILITY_REVENUE = ('RegulatedAndUnregulatedOperatingRevenue', 'ElectricUtilityRevenue', 'RegulatedOperatingRevenue',
                         'RegulatedOperatingRevenueElectricNonNuclear', 'RegulatedOperatingRevenueGas')
SCOPE_UTILITY_PLANT = ('PublicUtilitiesPropertyPlantAndEquipmentNet', 'PublicUtilitiesPropertyPlantAndEquipmentPlantInService')
SCOPE_REGULATORY = ('RegulatoryAssetsNoncurrent', 'RegulatoryAssets')
SCOPE_BROKER = ('ReceivablesFromBrokersDealersAndClearingOrganizations', 'SecuritiesBorrowed',
                'FederalFundsSoldAndSecuritiesPurchasedUnderAgreementsToResell', 'TradingSecurities',
                'FinancialInstrumentsOwnedAtFairValue')
SCOPE_PARTNERS = ('PartnersCapital', 'LimitedPartnersCapitalAccount', 'PartnersCapitalIncludingPortionAttributableToNoncontrollingInterest',
                  'MembersEquity')
SCOPE_STOCKHOLDERS = ('StockholdersEquity', 'StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest',
                      'CommonStockSharesOutstanding')
SCOPE_FOREIGN_FORMS = frozenset({'20-F', '20-F/A', '40-F', '40-F/A'})
SCOPE_DOMESTIC_FORMS = frozenset({'10-K', '10-K/A', '10-KT', '10-KT/A'})
PARTNERSHIP_NAME = re.compile(r'\b(?:L\.?\s?P\.?|LLLP|Limited Partnership|Partners,? L\.?P\.?|Royalty Trust|Trust)\s*$', re.I)


def shell_company_flag(document):
    """True, False or None: the ``dei:EntityShellCompany`` check box on a 10-K's cover, as the inline XBRL tags it (a registrant that
    reports itself a shell company, which a blank-check company does)."""
    text = document if isinstance(document, str) else str(document)
    position = text.find('EntityShellCompany')
    while position >= 0:
        start = text.rfind('<ix:nonNumeric', 0, position)
        end = text.find('</ix:nonNumeric>', position)
        if start >= 0 and end >= 0 and end - start < 2000 and text.rfind('>', start, position) < 0:
            tag = text[start:text.find('>', position) + 1]
            content = text[text.find('>', position) + 1:end]
            fmt = re.search(r'format="([^"]*)"', tag, re.I)
            fmt = fmt.group(1).lower() if fmt else ''
            # The format names the value (the box printed for 'No' is checked under ixt:booleanfalse); only a ballot-box format is
            # read from the box itself.
            if 'false' in fmt:
                return False
            if 'true' in fmt:
                return True
            if 'ballot' in fmt or not fmt:
                if '9746' in content or '2612' in content or '\u2612' in content or content.strip().lower() == 'true':
                    return True
                if '9744' in content or '2610' in content or '\u2610' in content or content.strip().lower() == 'false':
                    return False
        position = text.find('EntityShellCompany', position + 1)
    return None


def scope_signals(gaap, as_of=None):
    """What the SEC company facts alone show of the three shapes version 1 refuses, inside the sixteen-year window:
    ``trust`` (dates when a trust account was half the assets: a blank-check company's balance sheet), ``assets_restated`` (dates whose
    total assets a later 10-K gives more than a tenth away from an earlier one: another entity's statements replaced the
    registrant's) and ``share_recast`` (an annual share count restated by a ratio that is no stock split's: an exchange ratio)."""
    ends = [row['end'] for _, row in _rows(gaap, 'Assets', as_of=as_of)] if gaap else []
    cutoff = None
    if ends:
        last = date.fromisoformat(max(ends))
        cutoff = date(last.year - SCOPE_WINDOW_YEARS, last.month, min(last.day, 28)).isoformat()
    trust, restated, equity = [], [], []
    if gaap and cutoff:
        assets = {row['end']: float(row['val']) for _, row in _rows(gaap, 'Assets', as_of=as_of) if row['val'] > 0}
        for concept in gaap:
            if SCOPE_TRUST_CONCEPT.search(concept):
                for _, row in _rows(gaap, concept, as_of=as_of):
                    if row['end'] >= cutoff and assets.get(row['end']) and float(row['val']) / assets[row['end']] >= SCOPE_TRUST_SHARE:
                        trust.append(row['end'])
        vintages = defaultdict(dict)
        for _, row in _rows(gaap, 'Assets', as_of=as_of):
            if row['end'] >= cutoff and row['val'] > 0:
                vintages[row['end']][row['filed']] = float(row['val'])
        for end, versions in vintages.items():
            ordered = [versions[key] for key in sorted(versions)]
            for before, after in zip(ordered, ordered[1:]):
                if abs(after / before - 1) > SCOPE_RESTATED_ASSETS:
                    restated.append({'date': end, 'from': before, 'to': after})
        # Equity restated by more than a tenth of the date's assets (or across zero by a tenth): a presentation change of the assets (customer
        # funds taken on or off a balance sheet) moves total assets and leaves equity alone; another entity's statements move both.
        for concept in ('StockholdersEquity', 'StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest'):
            versions = defaultdict(dict)
            for _, row in _rows(gaap, concept, as_of=as_of):
                if row['end'] >= cutoff and 'start' not in row:
                    versions[row['end']][row['filed']] = float(row['val'])
            for end, found in versions.items():
                ordered = [found[key] for key in sorted(found)]
                for before, after in zip(ordered, ordered[1:]):
                    if assets.get(end) and abs(after - before) > SCOPE_RESTATED_ASSETS * assets[end]:
                        equity.append({'date': end, 'from': before, 'to': after})
    recast = [item for item in recast_events(gaap or {}, as_of) if cutoff and item[0] >= cutoff]
    return {'trust': sorted(set(trust)), 'assets_restated': sorted(restated, key=lambda item: item['date']),
            'equity_restated': sorted(equity, key=lambda item: item['date']), 'share_recast': recast}


def scope_shape(gaap, as_of, shapes):
    """(category, reason, evidence) where the filer is a SPAC-born registrant, a merger successor or an Up-C structure, else None.

    ``shapes`` are the signals the caller read from filings: ``shell_covers`` (10-K filing dates whose cover says shell company),
    ``units_statement`` (the filing's sentence that units of its operating subsidiary can be exchanged for its Class A stock),
    ``exchangeable_classes`` (exchangeable securities of a subsidiary on the balance sheet), ``paired_class`` (a class of shares with no
    earnings per share beside a noncontrolling interest), ``predecessors`` (registrants it succeeded) and ``entity_change`` (balance
    sheets another filing replaced). Each rule reports every signal it found; one is enough to refuse."""
    shapes = shapes or {}
    signals = scope_signals(gaap, as_of)
    evidence = {'company_facts': signals, 'filings': {key: value for key, value in shapes.items() if value}}
    found = []
    if shapes.get('shell_covers'):
        found.append(f'its 10-K cover for {", ".join(shapes["shell_covers"][:3])} says it is a shell company (dei:EntityShellCompany)')
    if signals['trust']:
        found.append(f'a trust account held half or more of its assets on {", ".join(signals["trust"][:3])}')
    if found:
        return ('spac_born', 'A SPAC-born registrant: ' + '; '.join(found) + '. Its early filings are a blank-check company\'s, not the '
                'business it holds now; version 1 does not read it.', evidence)
    found = []
    # Total assets restated is not enough alone (Coinbase took customer custody off its balance sheet): the equity moves with it where the
    # statements are another entity's. An exchange-ratio recast of annual share counts, or a predecessor registrant, is enough alone.
    if signals['assets_restated'] and signals['equity_restated']:
        item = signals['assets_restated'][0]
        found.append(f'a later 10-K gives its total assets on {item["date"]} as {item["to"]:,.0f} where an earlier one gave {item["from"]:,.0f}, '
                     f'and its equity on {signals["equity_restated"][0]["date"]} as {signals["equity_restated"][0]["to"]:,.0f} where an earlier one gave '
                     f'{signals["equity_restated"][0]["from"]:,.0f}')
    if signals['share_recast']:
        found.append(f'share counts were restated by a factor of {signals["share_recast"][0][1]:g} from {signals["share_recast"][0][0]}, '
                     'which is no stock split\'s ratio (an exchange ratio)')
    predecessors = shapes.get('predecessors') or []
    verified = reviewed_predecessor_ciks(shapes.get('continuity_verified_cik'))
    if predecessors and (tuple(predecessors) != verified or shapes.get('entity_change')):
        found.append('its history reaches back through ' + ', '.join(f'CIK {item}' for item in predecessors[:3]) +
                     ', a registrant it succeeded')
    if found and shapes.get('entity_change'):
        found.append(f'the balance sheet of {shapes["entity_change"][1]} presents dates of fiscal {shapes["entity_change"][0]} and before '
                     'with totals more than a tenth from the next filing\'s')
    if found:
        return ('merger_successor', 'A merger successor: its history crosses a change of reporting entity (' + '; '.join(found) +
                '). Version 1 does not read it.', evidence)
    found = []
    if shapes.get('units_statement'):
        found.append('its 10-K says units of its operating subsidiary can be exchanged for its Class A common stock')
    if shapes.get('exchangeable_classes'):
        found.append('its balance sheet presents exchangeable securities of a subsidiary beside its common stock')
    if shapes.get('paired_class'):
        found.append('a class of its shares has no earnings per share beside a noncontrolling interest, and its facts name ' +
                     (', '.join(shapes.get('up_c_names') or ()) or 'its units'))
    if found:
        return ('up_c', 'An Up-C structure (exchangeable units paired with a voting class): ' + '; '.join(found) +
                '. Version 1 does not read it.', evidence)
    return None


def _scope_share(gaap, concepts, base, end, as_of, duration=False):
    """The first of ``concepts`` (in order) reported on ``end``, as a share of ``base``; 0 where none is."""
    if not base or not end:
        return 0.0
    for concept in concepts:
        row = _annual_duration(gaap, concept, end, as_of) if duration else _latest_instant(gaap, concept, as_of, end)
        if row:
            return float(row['val']) / base
    return 0.0


def filer_scope(gaap, *, forms=(), sic=None, name=None, incorporation=None, country=None, face=None, as_of=None,
                business_text=None, jev_client=None, shapes=None):
    """Whether version 1 covers a filer: {'supported', 'category', 'reasons', 'evidence', 'sic_hint'}.

    Version 1 covers US domestic 10-K filers whose statements follow an operating company's layout. It does not cover
    foreign filers (a 20-F or 40-F annual report), partnerships and trusts (partners' capital or a trust corpus and no
    stockholders' equity), banks and other deposit-takers (deposits of a tenth of liabilities), insurers including
    managed care (premiums of half of revenue, or claim and policy reserves of two fifths of liabilities), other
    financials with a financial layout (an unclassified balance sheet and revenue that is mostly interest, or net of
    interest expense, or a broker-dealer's balance sheet), REITs (real estate investment property of two fifths of
    assets, or operating lease income of three fifths of revenue) and utilities (regulated revenue, utility plant of a
    quarter of assets, or regulatory assets of 2% of assets). Since 30 November 2026 it does not cover SPAC-born registrants (a
    10-K cover that says shell company, or a trust account of half the assets), merger successors (a change of reporting entity in
    the window: restated total assets, an exchange-ratio recast of share counts, or a predecessor registrant) or Up-C structures
    (exchangeable units paired with a voting class); see ``scope_shape``. Each test reads what the company files and reports; the
    SIC code is shown as a hint and never decides. ``forms`` are the filer's annual report forms, newest last. ``shapes`` are the
    signals the caller read from filings (``scope_shape``).
    """
    code = int(sic) if isinstance(sic, str) and re.fullmatch(r'\d{4}', sic) else sic if isinstance(sic, int) else None
    reasons, evidence = [], {}
    annual = [form for form in (forms or ()) if form in SCOPE_FOREIGN_FORMS | SCOPE_DOMESTIC_FORMS]
    evidence['latest_annual_form'] = annual[-1] if annual else None
    evidence['incorporation'] = incorporation
    evidence['country'] = country
    hint = {'sic': f'{code:04d}' if code else None}

    def result(category, reason):
        supported = category == 'operating'
        out = {'supported': supported, 'category': category, 'reasons': [reason] + reasons, 'evidence': evidence,
               'sic_hint': hint}
        if jev_client is None or not isinstance(business_text, str) or not business_text.strip() or category in SCOPE_SHAPES:
            return out
        from . import jev
        second = jev.classify_filer(business_text, client=jev_client, company=name)
        if second is None:
            return out
        # Jev calls the statement-layout category "other financial" and treats a manufacturer with a captive finance
        # arm as operating.  The rules' other categories have the same names as Jev's choices.
        rule_reading = {'financial_layout': 'other_financial', 'captive_finance': 'operating'}.get(category, category)
        jev_reading = second['category']
        evidence['jev_scope'] = {'category': jev_reading, 'confidence': second['confidence'],
                                 'rules_category': rule_reading}
        if rule_reading == jev_reading:
            out['reasons'].append(f'Two signals agree on filer scope (rules: {rule_reading}; Jev: {jev_reading}).')
        else:
            disagreement = f'Filer-scope signals disagree (rules: {rule_reading}; Jev: {jev_reading}); version 1 refuses it.'
            out['supported'] = False
            out['reasons'].insert(0, disagreement)
            evidence['jev_scope']['disagreement'] = disagreement
        return out
    if annual and annual[-1] in SCOPE_FOREIGN_FORMS:
        return result('foreign', f'Files its annual report on Form {annual[-1]} as a foreign private issuer'
                                 + (f' (incorporated in {incorporation})' if incorporation else '') +
                                 ': version 1 reads US GAAP 10-K filers only.')
    if not gaap or not isinstance(gaap, dict):
        if name and PARTNERSHIP_NAME.search(name):
            return result('partnership_or_trust', f'No US GAAP facts are filed and the registrant is named {name!r}: a '
                                                  'partnership or trust, which version 1 does not read.')
        return result('no_us_gaap_facts', 'No US GAAP financial facts are filed (company facts hold none): version 1 reads '
                                          'US GAAP 10-K filers only.')
    liabilities = _latest_instant(gaap, 'Liabilities', as_of)
    end = liabilities['end'] if liabilities else None
    assets_row = _latest_instant(gaap, 'Assets', as_of, end) if end else _latest_instant(gaap, 'Assets', as_of)
    end = end or (assets_row['end'] if assets_row else None)
    total = float(liabilities['val']) if liabilities and liabilities['val'] > 0 else None
    assets = float(assets_row['val']) if assets_row and assets_row['val'] > 0 else None
    revenues = [float(row['val']) for row in (_annual_duration(gaap, concept, end, as_of) for concept in REVENUE)
                if row and row['val'] > 0] if end else []
    revenue = max(revenues) if revenues else None
    evidence['balance_sheet_date'] = end
    # Partnerships and trusts: the filer's own equity is partners' capital or a trust corpus, not stockholders' equity.
    stockholders = any(_latest_instant(gaap, concept, as_of, end) for concept in SCOPE_STOCKHOLDERS) if end else False
    partners = [concept for concept in SCOPE_PARTNERS if end and _latest_instant(gaap, concept, as_of, end)]
    corpus = [concept for concept in gaap if re.search(r'TrustCorpus|DistributableIncome', concept)]
    evidence.update(partners_capital=partners, stockholders_equity=stockholders, trust_concepts=corpus[:3])
    units = bool(end and any(row['end'] == end for _, row in _rows(gaap, 'LimitedPartnersCapitalAccountUnitsOutstanding', as_of=as_of)))
    shares = bool(end and any(row['end'] == end for _, row in _rows(gaap, 'CommonStockSharesOutstanding', as_of=as_of)))
    plain_equity = bool(end and _latest_instant(gaap, 'StockholdersEquity', as_of, end))
    evidence.update(limited_partner_units=units, common_shares=shares)
    if units and not shares and not plain_equity:
        return result('partnership_or_trust', 'It reports limited partners\' units outstanding and partners\' capital, not common '
                                              'shares: a partnership, which version 1 does not read.')
    if (partners or corpus) and not stockholders:
        return result('partnership_or_trust', 'Its equity is ' + ('partners\' capital (' + ', '.join(partners) + ')' if partners
                                                                  else 'a trust corpus (' + ', '.join(corpus[:2]) + ')') +
                      ', not stockholders\' equity: a partnership or trust, which version 1 does not read.')
    if not stockholders and name and PARTNERSHIP_NAME.search(name):
        return result('partnership_or_trust', f'No stockholders\' equity is tagged and the registrant is named {name!r}: a '
                                              'partnership or trust, which version 1 does not read.')
    deposits = _scope_share(gaap, ('Deposits',), total, end, as_of) or _scope_share(gaap, DEPOSIT_PARTS, total, end, as_of)
    if not deposits and end and total:
        parts = [_latest_instant(gaap, concept, as_of, end) for concept in DEPOSIT_PARTS]
        deposits = sum(float(row['val']) for row in parts if row) / total
    # The largest reserve line, not their sum (a filer can tag a reserve gross and net, or a total and its part).
    reserves = max((_scope_share(gaap, (concept,), total, end, as_of) for concept in SCOPE_RESERVES), default=0.0)
    premiums = _scope_share(gaap, SCOPE_PREMIUMS, revenue, end, as_of, duration=True)
    interest_rows = [float(row['val']) for row in (_annual_duration(gaap, concept, end, as_of) for concept in gaap
                                                   if SCOPE_INTEREST_PATTERN.search(concept)) if row and row['val'] > 0] if end else []
    # With no revenue concept at all, interest or investment income is the revenue (Annaly, Ares Capital, OneMain).
    interest = (max(interest_rows) / revenue if revenue else 1.0) if interest_rows else 0.0
    receivables = _scope_share(gaap, SCOPE_RECEIVABLES, assets, end, as_of)
    investments = _scope_share(gaap, SCOPE_INVESTMENTS, assets, end, as_of)
    net_of_interest = bool(end and _annual_duration(gaap, 'RevenuesNetOfInterestExpense', end, as_of))
    classified = bool(end and _latest_instant(gaap, 'AssetsCurrent', as_of, end))
    broker = _scope_share(gaap, SCOPE_BROKER, assets, end, as_of)
    real_estate = _scope_share(gaap, SCOPE_REAL_ESTATE, assets, end, as_of)
    if code == 6798 and not real_estate:
        real_estate = _scope_share(gaap, SCOPE_TIMBER, assets, end, as_of)
    lease_income = _scope_share(gaap, SCOPE_LEASE_INCOME, revenue, end, as_of, duration=True)
    utility_revenue = _scope_share(gaap, SCOPE_UTILITY_REVENUE, revenue, end, as_of, duration=True)
    utility_plant = _scope_share(gaap, SCOPE_UTILITY_PLANT, assets, end, as_of)
    regulatory = _scope_share(gaap, SCOPE_REGULATORY, assets, end, as_of)
    evidence.update({key: round(value, 4) for key, value in (
        ('deposits_share_of_liabilities', deposits), ('reserves_share_of_liabilities', reserves),
        ('premiums_share_of_revenue', premiums), ('interest_income_share_of_revenue', interest),
        ('broker_assets_share', broker), ('real_estate_share_of_assets', real_estate),
        ('receivables_share_of_assets', receivables), ('investments_share_of_assets', investments),
        ('lease_income_share_of_revenue', lease_income), ('utility_revenue_share', utility_revenue),
        ('utility_plant_share_of_assets', utility_plant), ('regulatory_assets_share', regulatory))})
    evidence.update(classified_balance_sheet=classified, revenue_net_of_interest_expense=net_of_interest)
    if deposits >= STRUCTURE_SHARE:
        return result('bank', f'Deposits are {deposits:.0%} of liabilities on {end}: a deposit-taker, which version 1 does not read.')
    insurance_hint = code is not None and 6300 <= code <= 6399
    if insurance_hint and not classified and end and not _latest_instant(gaap, 'LiabilitiesCurrent', as_of, end):
        # An insurance code with an unclassified balance sheet (Berkshire Hathaway, whose insurance lines are tagged by
        # segment): the insurer's layout, whatever else the group holds.
        return result('insurer', f'Its balance sheet is unclassified (no current assets or liabilities) and SIC {code:04d} '
                                 '(insurance carriers) is the hint: an insurer\'s layout, which version 1 does not read.')
    if insurance_hint and (reserves >= STRUCTURE_SHARE or premiums >= .25):
        return result('insurer', f'Claim and policy reserves are {reserves:.0%} of liabilities and premiums {premiums:.0%} of '
                                 f'revenue on {end} (SIC {code:04d}, insurance carriers, as a hint): an insurer or managed-care '
                                 'company, which version 1 does not read.')
    if not classified and (premiums >= STRUCTURE_SHARE or reserves >= STRUCTURE_SHARE) and end and \
            not _latest_instant(gaap, 'LiabilitiesCurrent', as_of, end):
        # An unclassified balance sheet that carries an insurance book (Berkshire Hathaway, Loews): an insurer's layout.
        return result('insurer', f'Its balance sheet is unclassified and it carries an insurance book (premiums {premiums:.0%} '
                                 f'of revenue, claim and policy reserves {reserves:.0%} of liabilities on {end}): an '
                                 'insurer\'s layout, which version 1 does not read.')
    if premiums >= SCOPE_PREMIUM_SHARE or reserves >= SCOPE_RESERVES_ALONE:
        return result('insurer', (f'Premiums are {premiums:.0%} of revenue' if premiums >= SCOPE_PREMIUM_SHARE else
                                  f'Claim and policy reserves are {reserves:.0%} of liabilities') + f' on {end}: an insurer '
                      '(or a managed-care company whose revenue is premiums), which version 1 does not read.')
    if not classified and (receivables >= STRUCTURE_REVENUE_SHARE and interest >= .25 or investments >= STRUCTURE_REVENUE_SHARE):
        return result('financial_layout', 'Its balance sheet is unclassified and ' + (
            f'loans and finance receivables are {receivables:.0%} of assets, with interest {interest:.0%} of revenue'
            if receivables >= STRUCTURE_REVENUE_SHARE else f'investments at fair value are {investments:.0%} of assets (an '
                                                          'investment company)') + f' on {end}: a financial layout, which '
                      'version 1 does not read.')
    if not classified and (interest >= STRUCTURE_REVENUE_SHARE or net_of_interest or broker >= .25):
        return result('financial_layout', 'Its balance sheet is unclassified and ' + (
            f'interest income is {interest:.0%} of revenue' if interest >= STRUCTURE_REVENUE_SHARE else
            'its revenue is reported net of interest expense' if net_of_interest else
            f'broker-dealer assets are {broker:.0%} of assets') + f' on {end}: a financial layout, which version 1 does not read.')
    reit_hint = code == 6798
    if reit_hint and not real_estate and not lease_income:
        # A REIT pays almost no income tax on the income it distributes (Weyerhaeuser's timberland REIT): with the REIT
        # code as the hint, an effective tax rate under 10% over the last three years is the evidence.
        taxes, pretax = Decimal(0), Decimal(0)
        for concept_tax, concept_pretax in (('IncomeTaxExpenseBenefit', 'IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest'),
                                            ('IncomeTaxExpenseBenefit', 'IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments')):
            rows_tax = {row['end']: Decimal(str(row['val'])) for _, row in _rows(gaap, concept_tax, as_of=as_of)
                        if 'start' in row and _annual(row['start'], row['end'])}
            rows_pre = {row['end']: Decimal(str(row['val'])) for _, row in _rows(gaap, concept_pretax, as_of=as_of)
                        if 'start' in row and _annual(row['start'], row['end'])}
            common = sorted(set(rows_tax) & set(rows_pre))[-3:]
            if len(common) == 3:
                taxes, pretax = sum(rows_tax[day] for day in common), sum(rows_pre[day] for day in common)
                break
        evidence['three_year_effective_tax_rate'] = round(float(taxes / pretax), 4) if pretax > 0 else None
        if pretax > 0 and taxes / pretax < Decimal('0.10'):
            return result('reit', f'Its income tax is {float(taxes / pretax):.0%} of pretax income over the last three years and '
                                  'SIC 6798 (real estate investment trusts) is the hint: a REIT, which version 1 does not read.')
    if real_estate >= (.20 if reit_hint else .40) or lease_income >= (.30 if reit_hint else .60):
        return result('reit', (f'Real estate investment property is {real_estate:.0%} of assets' if real_estate >= (.20 if reit_hint else .40)
                               else f'Operating lease income is {lease_income:.0%} of revenue') + f' on {end}' +
                      (' (SIC 6798, real estate investment trusts, as a hint)' if reit_hint else '') +
                      ': a REIT or real estate lessor, which version 1 does not read.')
    if utility_revenue >= .25 or utility_plant >= .25 or regulatory >= .02:
        return result('utility', ('Regulated operating revenue is ' + f'{utility_revenue:.0%} of revenue' if utility_revenue >= .25 else
                                  f'Public utility plant is {utility_plant:.0%} of assets' if utility_plant >= .25 else
                                  f'Regulatory assets are {regulatory:.0%} of assets') + f' on {end}: a utility, which version 1 '
                      'does not read.')
    if annual and annual[-1] not in SCOPE_DOMESTIC_FORMS:
        return result('foreign', f'Its latest annual report is Form {annual[-1]}, not a 10-K.')
    if code is not None and (6000 <= code <= 6399 or code == 6798 or 4900 <= code <= 4999):
        reasons.append(f'SIC {code:04d} suggests a financial, real estate or utility filer, but its statements show none of '
                       'their structures: it is read as an operating company.')
    shape = scope_shape(gaap, as_of, shapes)
    if shape is not None:
        evidence.update(shape[2])
        return result(shape[0], shape[1])
    return result('operating', 'A 10-K filer whose statements follow an operating company\'s layout' +
                  (f' (incorporated in {incorporation})' if incorporation else '') + ': version 1 reads it.')


def scope_from_submissions(gaap, submissions, *, face=None, as_of=None, business_text=None, jev_client=None, shapes=None):
    """filer_scope with the forms, SIC, name and incorporation read from the SEC submissions index."""
    recent = ((submissions or {}).get('filings') or {}).get('recent') or {}
    rows = sorted(zip(recent.get('filingDate') or [], recent.get('form') or []))
    forms = [form for filed, form in rows if (not as_of or filed <= as_of)]
    business = ((submissions or {}).get('addresses') or {}).get('business') or {}
    return filer_scope(gaap, forms=forms, sic=(submissions or {}).get('sic'), name=(submissions or {}).get('name'),
                       incorporation=(submissions or {}).get('stateOfIncorporationDescription') or
                       (submissions or {}).get('stateOfIncorporation'),
                       country=business.get('country') or business.get('stateOrCountryDescription'), face=face, as_of=as_of,
                       business_text=business_text, jev_client=jev_client, shapes=shapes)


def cover_shapes(retriever, cik, submissions, as_of=None):
    """The scope signals the latest 10-K itself gives (its shell-company cover tag and its sentence on exchangeable units), for a run
    that reads no history: {} where the filing cannot be read (the scope then rests on the company facts alone)."""
    recent = ((submissions or {}).get('filings') or {}).get('recent') or {}
    rows = sorted(zip(recent.get('filingDate') or [], recent.get('form') or [], recent.get('accessionNumber') or [],
                      recent.get('primaryDocument') or []))
    rows = [row for row in rows if row[1] in SCOPE_DOMESTIC_FORMS and row[3] and (not as_of or row[0] <= as_of)]
    if not rows:
        return {}
    filed, form, accession, document = rows[-1]
    try:
        text = retriever.get(f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace("-", "")}/{document}').decode(
            'utf-8', errors='replace')
    except (HistoryUnavailable, ValueError, OSError):
        return {}
    return {'shell_covers': [filed] if shell_company_flag(text) else [], 'units_statement': exchangeable_units_statement(text)}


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
    for previous, entry in zip(calendar, calendar[1:]):
        # The day after the previous year end where a filing tags it so (ConocoPhillips' later 10-Ks give 2011 as
        # 2011-01-01 to 2011-12-31, two earlier ones as from 2010-12-31): the year as the latest filings present it.
        after = _day(previous['end'])
        expected = (date.fromordinal(after.toordinal() + 1)).isoformat() if after else None
        if expected and expected != entry['start'] and starts[entry['end']].get(expected):
            entry['start'], entry['days'] = expected, _days(expected, entry['end'])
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
# Face statements: the lines a filing's own statements present.
#
# Both reviews of this module found one class of error: the right number read from
# the wrong tag (a note-level revenue tag over net sales, debt without current
# maturities a filer tags only by product line, issued shares taken as outstanding,
# cash without the short-term investments beside it). Concept rules alone keep
# missing filers. So each annual report (and, for peers.py, the latest 10-Q) is read
# for what its statements present: the statement roles its schema names, the lines
# its presentation linkbase puts on the income statement, the balance sheet, its
# parenthetical, the equity statement and the cover page, and the values of those
# lines in the filing's own instance (a line tagged only by member, Caterpillar's
# current maturities by product line, is the sum of the members the statement
# presents). Headline figures are taken from those lines and every derived figure
# is tied to them; one that cannot be tied is a gap with the reason.

LINKBASE = '{http://www.xbrl.org/2003/linkbase}'
XLINK = '{http://www.w3.org/1999/xlink}'
FACE_KINDS = ('income', 'balance', 'balance_parenthetical', 'equity', 'equity_parenthetical', 'cover', 'cash_flow')
_STANDARD_KEYS = frozenset({'us-gaap', 'srt', 'dei', 'ifrs-full'})
# Statement roles that are not the registrant's consolidated face statements.
_NOT_FACE = re.compile(r'consolidating|guarantor|parent[- ]company|registrant only|supplemental|segment', re.I)
_ABSTRACT = re.compile(r'(?:Abstract|Table|Axis|Domain|Member|LineItems)$')


def _concept_key(name):
    """'us-gaap:X' for the standard taxonomies; 'ext:X' for any filer extension, whatever its prefix."""
    if not isinstance(name, str) or ':' not in name:
        return None
    prefix, local = name.split(':', 1)
    return (prefix if prefix in _STANDARD_KEYS else 'ext') + ':' + local


def _href_key(href):
    fragment = (href or '').rsplit('#', 1)[-1]
    if '_' not in fragment:
        return None
    prefix, local = fragment.split('_', 1)
    prefix = {'us-gaap': 'us-gaap', 'usgaap': 'us-gaap', 'srt': 'srt', 'dei': 'dei', 'ifrs-full': 'ifrs-full'}.get(prefix.lower(), prefix)
    return _concept_key(prefix + ':' + local)


def _xml_root(raw, max_bytes=MAX_SOURCE_BYTES):
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > max_bytes:
        raise ValueError('XBRL linkbase is not bytes within the source limit')
    if re.search(rb'<!(?:DOCTYPE|ENTITY)', raw[:200000]) or b'<!ENTITY' in raw:
        raise ValueError('XBRL linkbase declares a DTD or entities')
    try:
        return ET.fromstring(bytes(raw))
    except ET.ParseError:
        raise ValueError('XBRL linkbase is not well-formed XML') from None


def classify_role(definition):
    """(kind, order) of a schema role definition ('9952153 - Statement - Consolidated Financial Position'), kind None if not a face statement."""
    match = re.match(r'\s*(\d+)\s*-\s*([A-Za-z]+)\s*-\s*(.+)', definition or '')
    if not match:
        return None, None
    order, category, title = int(match.group(1)), match.group(2).lower(), match.group(3)
    text = ' '.join(title.lower().split())
    if category in ('document', 'cover') or re.search(r'\bcover\b|document and entity', text):
        return 'cover', order
    if category != 'statement' or _NOT_FACE.search(text):
        return None, order
    if 'cash flow' in text:
        kind = 'cash_flow'
    elif re.search(r'balance sheet|financial position|financial condition|statements? of condition|assets,? liabilities', text):
        kind = 'balance'
    elif re.search(r'(?:income|operations|earnings|loss)\s+and\s+(?:other\s+)?comprehensive', text):
        kind = 'income'
    elif re.search(r'equity|stockholders|shareholders|shareowners|changes in (?:capital|net assets)', text):
        kind = 'equity'
    elif 'comprehensive' in text:
        kind = 'comprehensive'
    elif re.search(r'income|operations|earnings|profit|loss|revenues? and expenses', text):
        kind = 'income'
    else:
        return None, order
    return (kind + '_parenthetical' if 'parenthetical' in text else kind), order


def statement_roles(xsd_raw, max_bytes=MAX_SOURCE_BYTES):
    """{role URI: (kind, order, title)} for the face-statement roles a filing's schema defines."""
    root = _xml_root(xsd_raw, max_bytes)
    roles = {}
    for element in root.iter(LINKBASE + 'roleType'):
        definition = element.find(LINKBASE + 'definition')
        text = (definition.text or '').strip() if definition is not None else ''
        kind, order = classify_role(text)
        if kind:
            roles[element.get('roleURI')] = (kind, order, re.sub(r'^\s*\d+\s*-\s*[A-Za-z]+\s*-\s*', '', text))
    return roles


def presentation_lines(pre_raw, roles, max_bytes=MAX_SOURCE_BYTES):
    """{role: {'lines': [{concept, label, ancestors, parent, position}], 'members': {axis: {member}}}} from a presentation linkbase.

    ``lines`` are the non-abstract concepts in presentation order, each with its
    preferred label role (totalLabel, negatedLabel ...) and its abstract and line
    ancestors; ``members`` the explicit members the role presents on each axis.
    """
    root = _xml_root(pre_raw, max_bytes)
    out = {}
    for link in root.iter(LINKBASE + 'presentationLink'):
        role = link.get(XLINK + 'role')
        if role not in roles:
            continue
        locs = {loc.get(XLINK + 'label'): _href_key(loc.get(XLINK + 'href')) for loc in link.iter(LINKBASE + 'loc')}
        children, targets = defaultdict(list), set()
        for arc in link.iter(LINKBASE + 'presentationArc'):
            parent, child = arc.get(XLINK + 'from'), arc.get(XLINK + 'to')
            try:
                order = float(arc.get('order') or 0)
            except ValueError:
                order = 0.0
            children[parent].append((order, child, (arc.get('preferredLabel') or '').rsplit('/', 1)[-1]))
            targets.add(child)
        entry = out.setdefault(role, {'lines': [], 'members': defaultdict(set)})
        seen = set()

        def walk(node, ancestors, label, axis):
            concept = locs.get(node)
            if concept is None or (node, tuple(ancestors)) in seen or len(ancestors) > 40:
                return
            seen.add((node, tuple(ancestors)))
            local = _local(concept)
            if local.endswith('Axis'):
                axis = concept
            elif local.endswith('Member') and axis:
                entry['members'][axis].add(concept)
            if not _ABSTRACT.search(local):
                entry['lines'].append({'concept': concept, 'label': label or None, 'ancestors': list(ancestors),
                                       'parent': ancestors[-1] if ancestors else None,
                                       'position': len(entry['lines'])})
            for _, child, child_label in sorted(children.get(node, [])):
                walk(child, ancestors + [concept], child_label, axis)
        # Roots in document order: a balance sheet whose liabilities hang from a second root keeps its order.
        for node in [label for label in locs if label not in targets]:
            walk(node, [], None, None)
    for entry in out.values():
        entry['members'] = {axis: members for axis, members in entry['members'].items()}
    return out


XML_LANG = '{http://www.w3.org/XML/1998/namespace}lang'


def label_texts(lab_raw, concepts=None, max_bytes=MAX_SOURCE_BYTES):
    """{concept key: {label role: text}} from a label linkbase (English labels; ``concepts`` limits the result).

    The text is what the rendered statement shows: a presentation line's preferred
    label role picks one of them (terseLabel, totalLabel, negatedLabel ...), and the
    standard 'label' role is the fallback. A filer's linkbase labels every concept its
    statements present, standard or extension, so the label is the filer's own words
    for the line, read beside its concept name.
    """
    root = _xml_root(lab_raw, max_bytes)
    out = defaultdict(dict)
    for link in root.iter(LINKBASE + 'labelLink'):
        locs = {loc.get(XLINK + 'label'): _href_key(loc.get(XLINK + 'href')) for loc in link.iter(LINKBASE + 'loc')}
        texts = defaultdict(list)
        for element in link.iter(LINKBASE + 'label'):
            lang = (element.get(XML_LANG) or 'en').lower()
            if not lang.startswith('en'):
                continue
            role = (element.get(XLINK + 'role') or '').rsplit('/', 1)[-1] or 'label'
            texts[element.get(XLINK + 'label')].append((role, ' '.join(''.join(element.itertext()).split())))
        for arc in link.iter(LINKBASE + 'labelArc'):
            concept = locs.get(arc.get(XLINK + 'from'))
            if concept is None or (concepts is not None and concept not in concepts):
                continue
            for role, text in texts.get(arc.get(XLINK + 'to'), ()):
                if text:
                    out[concept].setdefault(role, text)
    return dict(out)


def line_text(labels, concept, role=None):
    """The label a statement shows for ``concept`` with preferred label ``role`` (else its standard label), or None."""
    found = (labels or {}).get(concept) or {}
    return found.get(role or 'label') or found.get('label') or found.get('terseLabel') or next(iter(found.values()), None)


# Axes on which a statement shows a part of a line, not the line ("of which" amounts): the assets and debt of
# consolidated variable-interest entities (Ford's VIE debt inside its debt), related-party amounts, collateral,
# fair-value levels. A member on one of them is never read as the line.
OF_WHICH_AXES = re.compile(r'VariableInterestEntit|RelatedPart|CollateralAxis|Restriction|FairValueBy|FairValueHierarchy|'
                           r'MeasurementBasis|HeldForSale|DisposalGroup|Counterpart|Guarant|Range|Scenario|Retrospective|'
                           r'RestatementAdjustment|ErrorCorrection|AdjustmentsForNewAccountingPronouncement|ChangeInAccounting')
# Axes that break a line into parts adding up to it (segments, products, legal entities, consolidation items, classes).
PARTITION_AXES = re.compile(r'Segment|Sector|BusinessGroup|Group|ProductOrService|ConsolidationItems|LegalEntity|ClassOfStock|'
                            r'EquityComponent|PledgedStatus|'
                            r'Geographical|DebtInstrument|LongtermDebtType|ShortTermDebtType|DebtType|BusinessSegments|'
                            r'ConsolidatedEntities|Subsidiar|LineOfCredit|CreditFacility')
ELIMINATION_MEMBER = re.compile(r'Elimination|Intersegment|Reconcil', re.I)
RELATED_STATUS_MEMBERS = frozenset({'NonrelatedPartyMember', 'RelatedPartyMember'})


def _without_subtotal_members(parts):
    """A partition's members with a subtotal member left out (Ford's 'Intersector' sector, Automotive plus Financial
    Services before eliminations) and eliminations counted as reductions, whatever sign they are tagged with."""
    if len(parts) < 3:
        return parts
    eliminations = {member for member in parts if ELIMINATION_MEMBER.search(_local(member))}
    plain = {member: value for member, value in parts.items() if member not in eliminations}
    for member, value in sorted(plain.items(), key=lambda item: -abs(item[1])):
        rest = sum(other for name, other in plain.items() if name != member)
        if len(plain) >= 3 and value and abs(value - rest) <= max(abs(value) * Decimal('0.0005'), Decimal(1)):
            plain.pop(member)
            break
    return {**plain, **{member: -abs(parts[member]) for member in eliminations}}


class FaceIndex:
    """The instance's facts by concept and period: undimensioned, and on any number of axes."""

    def __init__(self, facts):
        self.plain, self.by_member, self.dimensioned = {}, defaultdict(dict), defaultdict(dict)
        for fact in facts or ():
            if fact.get('unit') is None:
                continue
            concept = _concept_key(fact['concept'])
            period = (None, fact['end']) if fact['instant'] else (fact['start'], fact['end'])
            if not fact['dims']:
                key = (concept, period)
                current = self.plain.get(key)
                decimals = fact.get('decimals')
                # A rounded duplicate of a fact (McDonald's '$40.0 billion' of long-term debt beside 39,973 million) gives
                # way to the more precise one.
                if current is None or (decimals is not None and (current[2] is None or decimals > current[2])):
                    self.plain[key] = (fact['value'], fact['unit'], decimals)
                continue
            dims = frozenset((_concept_key(axis), _concept_key(member)) for axis, member in fact['dims'].items())
            self.dimensioned[(concept, period)].setdefault(dims, (fact['value'], fact['unit']))
            if len(fact['dims']) == 1:
                (axis, member), = fact['dims'].items()
                self.by_member[(concept, period)].setdefault((_concept_key(axis), _concept_key(member)), (fact['value'], fact['unit']))

    def tagged(self, concept, period):
        """Whether the instance holds any fact of ``concept`` for ``period``, with or without dimensions."""
        return (concept, period) in self.plain or bool(self.dimensioned.get((concept, period)))

    def value(self, concept, period, members=None):
        """(value, unit, members used or None) of one face line; None where the instance has no fact for it.

        The undimensioned fact where there is one. Otherwise the line is read from
        the facts whose every member the statement itself presents (default and
        domain members left out), on any number of axes: within one set of axes, the
        members of the one axis that varies add up to the line (Ford's debt is tagged
        by segment, Company excluding Ford Credit and Ford Credit, each with the
        consolidation item 'operating segments'; Caterpillar's current maturities by
        product line), with any elimination the statement presents. A member on an
        "of which" axis (variable-interest entities, related parties, collateral) is
        never the line. Raises ValueError where the facts exist but cannot be read
        as the line: several readings disagree, two axes vary at once, the members are
        in different units, or only "of which" members or members the statement does
        not present carry it. A presented line with facts is never skipped.
        """
        found = self.plain.get((concept, period))
        cells = self.dimensioned.get((concept, period)) or {}
        if found is not None:
            if cells and members and found[0] >= 0:
                # The undimensioned fact must be the line's total. Where the members the statement presents add up to
                # more, the fact is one column tagged without its member (Ford's 2019 long-term debt: 470 undimensioned
                # beside 13,233 and 87,658 by segment) and the line cannot be read from it.
                try:
                    split = self._members(concept, cells, members)
                except ValueError:
                    split = None
                if split and split[2]['kind'] == 'partition' and \
                        split[0] > found[0] + max(abs(found[0]) * Decimal('0.001'), Decimal(1)):
                    raise ValueError(f'{concept}: the undimensioned fact ({_plain(found[0]):,}) is below the members the '
                                     f'statement presents ({_plain(split[0]):,}): it is not the line\'s total')
            return found[0], found[1], None
        if not cells:
            return None
        return self._members(concept, cells, members)

    def _members(self, concept, cells, members):
        # A fact on the legal-entity axis alone is another entity's figure (a co-registrant's own statement, Comcast's
        # NBCUniversal note payable to its parent), never the consolidated line.
        cells = {dims: item for dims, item in cells.items() if not any(_local(axis) == 'LegalEntityAxis' for axis, _ in dims)}
        if not cells:
            return None
        presented = members or {}
        usable = {dims: item for dims, item in cells.items()
                  if all(member in (presented.get(axis) or ()) and not _local(member).endswith('Domain') for axis, member in dims)}
        if not usable and all(value == 0 for value, _ in cells.values()):
            # The line shows nothing on the date and the notes tag it as zero by member (Starbucks' short-term borrowings).
            return Decimal(0), next(iter(cells.values()))[1], {'kind': 'zero_by_member', 'members': {}}
        if not usable:
            shown = sorted({_local(axis) for dims in cells for axis, _ in dims})
            raise ValueError(f'{concept} is tagged on the date only by members the statement does not present '
                             f'(on {", ".join(shown)})')
        groups = defaultdict(dict)
        for dims, item in usable.items():
            groups[frozenset(axis for axis, _ in dims)][dims] = item
        candidates, refused = [], []
        for axes, items in groups.items():
            units = {unit for _, unit in items.values()}
            if len(units) != 1:
                refused.append(f'members in different units on {", ".join(sorted(_local(axis) for axis in axes))}')
                continue
            varying = [axis for axis in axes if len({dict(dims)[axis] for dims in items}) > 1]
            if len(varying) > 1:
                refused.append(f'two axes vary at once ({", ".join(sorted(_local(axis) for axis in varying))})')
                continue
            if varying:
                axis = varying[0]
                parts = {dict(dims)[axis]: value for dims, (value, _) in items.items()}
                kind = 'partition'
                parts = _without_subtotal_members(parts)
            else:
                (dims, (value, _)), = items.items()
                # A single fact: the line for one member only (one segment of a two-column statement).
                axis = next((name for name, _ in sorted(dims) if not OF_WHICH_AXES.search(_local(name))), sorted(dims)[0][0])
                parts = {dict(dims)[axis]: value}
                kind = 'single'
            # Related and nonrelated parties together are the whole line, not an "of which" amount (T-Mobile's long-term
            # debt by us-gaap:NonrelatedPartyMember, 77,323, and RelatedPartyMember, 0, on its 2026 balance sheet).
            # A third member naming one particular related lender or party beside the two status members (Banzai's
            # convertible notes by us-gaap:RelatedPartyMember, NonrelatedPartyMember and a named lender) is one more part of the
            # same whole: the status members show the axis partitions the line.
            names = {_local(member) for member in parts}
            status = kind == 'partition' and 'NonrelatedPartyMember' in names and \
                (names <= RELATED_STATUS_MEMBERS or
                 (_local(axis) == 'RelatedPartyTransactionsByRelatedPartyAxis' and 'RelatedPartyMember' in names))
            of_which = any(OF_WHICH_AXES.search(_local(name)) for name in axes) and not status
            breakdown = bool(PARTITION_AXES.search(_local(axis))) or status
            eliminations = all(ELIMINATION_MEMBER.search(_local(member)) for member in parts)
            candidates.append({'axes': axes, 'axis': axis, 'parts': parts, 'kind': kind, 'of_which': of_which,
                               'breakdown': breakdown, 'eliminations': eliminations, 'unit': units.pop(),
                               'constant': {name: member for dims in items for name, member in dims if name != axis}})
        lines = [item for item in candidates if not item['of_which'] and not item['eliminations'] and
                 (item['kind'] == 'partition' or item['breakdown'])]
        eliminations = [item for item in candidates if item['eliminations'] and not item['of_which']]
        if not lines:
            reasons = refused + (['only "of which" or elimination members carry it'] if candidates else [])
            raise ValueError(f'{concept} is tagged only by member and cannot be read as the line ({"; ".join(reasons)})')
        partitions = [item for item in lines if item['kind'] == 'partition'] or lines
        totals = {sum(item['parts'].values()) for item in partitions}
        if len(totals) > 1:
            raise ValueError(f'{concept} is tagged by member on {len(partitions)} sets of axes the statement presents, '
                             'with different totals')
        chosen = partitions[0]
        parts = dict(chosen['parts'])
        for item in eliminations:
            if item['unit'] == chosen['unit'] and all(axis in chosen['axes'] or _local(axis) == CONSOLIDATION_AXIS
                                                      for axis in item['axes']):
                parts.update(item['parts'])
        detail = {'axis': chosen['axis'], 'members': {member: _plain(value) for member, value in sorted(parts.items())},
                  'kind': chosen['kind']}
        if chosen['constant']:
            detail['with'] = {axis: member for axis, member in sorted(chosen['constant'].items())}
        if len(parts) > len(chosen['parts']):
            detail['eliminations'] = True
        if chosen['kind'] == 'single' and len(presented.get(chosen['axis']) or ()) > 1:
            # One member of an axis the statement presents with several: a sector's or segment's own line (Ford's
            # Automotive debt payable within one year in its sector balance sheet), not the consolidated line.
            detail['segment_detail'] = True
        return sum(parts.values()), chosen['unit'], detail


def _jev_face_rows(statements, index):
    """Jev's public row states, and their source lines, once for one filing."""
    rows, sources = [], {}
    for kind, statement in statements.items():
        ordered = sorted(statement['lines'], key=lambda line: line['position'])
        first = {}
        for line in ordered:
            first.setdefault(line['concept'], line['position'])
        labels = [line.get('text') or _local(line['concept']) for line in ordered]
        for place, line in enumerate(ordered):
            row_id = f'{kind}:{line["position"]}'
            values = [(period, value[0]) for (concept, period), value in index.plain.items()
                      if concept == line['concept']]
            first_value = _plain(max(values, key=lambda item: (item[0][1], item[0][0] or ''))[1]) if values else ''
            rows.append({'row_id': row_id, 'statement_title': statement['title'],
                         'section_heading_above': (_section(line, ordered, first) if kind.startswith('balance') else
                                                   _local(line.get('parent') or '')),
                         'row_label': labels[place], 'xbrl_concept': line['concept'],
                         'rows_before': labels[max(0, place - 2):place], 'rows_after': labels[place + 1:place + 3],
                         'position': f'row {place + 1} of {len(ordered)}', 'first_value_shown': first_value})
            sources[row_id] = line
    return rows, sources


def _map_face_rows(statements, index, jev_client):
    """Attach high-confidence Jev readings privately; callers keep rules on every unavailable answer."""
    if jev_client is None:
        return
    from . import jev
    rows, sources = _jev_face_rows(statements, index)
    mapped = jev.map_statement_rows(rows, client=jev_client)
    if mapped is None:
        return
    for answer in mapped:
        if answer.get('standard_line') is not None and answer.get('row_id') in sources:
            sources[answer['row_id']]['_jev'] = {'standard_line': answer['standard_line'],
                                                 'confidence': answer['confidence']}


UP_C_MARK = re.compile(r'LLCUnit|ExchangeAgreement|Unitholder|CommonUnitsMember', re.I)


def face_statements(cik, filing, retriever, facts=None, *, jev_client=None):
    """The face statements of one filing: roles, lines and the instance's values; never raises.

    Returns ``{'accession', 'form', 'filed', 'report_date', 'status': 'read' | 'unavailable',
    'reason'?, 'index_url', 'presentation_url'?, 'statements': {kind: {'role', 'title', 'lines',
    'members'}}}`` with the facts under the private key ``'_index'``. ``facts`` are the
    filing's parsed facts where the caller already holds them.
    """
    accession = filing['accession']
    owner = filing.get('cik', cik)
    folder = _folder(owner, accession)
    result = {'accession': accession, 'form': filing.get('form'), 'filed': filing.get('filed'),
              'report_date': filing.get('report_date'), 'index_url': filing_index_url(owner, accession)}
    max_bytes = getattr(retriever, 'max_bytes', MAX_SOURCE_BYTES)
    try:
        documents = _index_documents(retriever.get(result['index_url']).decode('utf-8', errors='replace'))
        schema = next((name for kind, _, name in documents if kind == 'EX-101.SCH'), None)
        # Some filing agents embed the linkbases in the schema (PACCAR's 'schema with embedded linkbases').
        presentation = next((name for kind, _, name in documents if kind == 'EX-101.PRE'), schema)
        if not schema:
            return dict(result, status='unavailable', reason='The filing index lists no XBRL schema.')
        roles = statement_roles(retriever.get(folder + schema), max_bytes)
        result['presentation_url'] = folder + presentation
        trees = presentation_lines(retriever.get(folder + presentation), roles, max_bytes)
        if facts is None:
            facts, _ = filing_facts(owner, filing, retriever)
    except (HistoryUnavailable, ValueError, OSError) as error:
        return dict(result, status='unavailable', reason=f'Face statements could not be read: {error}')
    statements = {}
    for role, (kind, order, title) in sorted(roles.items(), key=lambda item: (item[1][1], item[0] or '')):
        tree = trees.get(role)
        if not tree or not tree['lines'] or kind in statements:
            continue
        statements[kind] = {'role': role, 'title': title, 'lines': tree['lines'], 'members': tree['members']}
    if 'income' not in statements and 'comprehensive' in statements:
        statements['income'] = statements['comprehensive']
    statements.pop('comprehensive', None)
    if 'income' not in statements and 'balance' not in statements:
        return dict(result, status='unavailable', reason='The schema names no income statement or balance sheet role.')
    # The filer's own words for each line and member (the label linkbase, or the schema where the linkbases are
    # embedded in it): concept names alone miss lines filed under a name that does not say what they are (T-Mobile's
    # long-term debt to affiliates, us-gaap:DueToAffiliateNoncurrent). Never fatal: without labels the label checks say so.
    wanted = {line['concept'] for item in statements.values() for line in item['lines']} | {
        member for item in statements.values() for members in item['members'].values() for member in members}
    label_document = next((name for kind, _, name in documents if kind == 'EX-101.LAB'), schema)
    try:
        labels = label_texts(retriever.get(folder + label_document), wanted, max_bytes)
        result['labels_status'] = 'read' if labels else 'no labels in ' + label_document
    except (HistoryUnavailable, ValueError, OSError) as error:
        labels = {}
        result['labels_status'] = f'unavailable ({error})'
    for item in statements.values():
        for line in item['lines']:
            line['text'] = line_text(labels, line['concept'], line.get('label'))
        item['member_labels'] = {member: line_text(labels, member) for members in item['members'].values()
                                 for member in members if line_text(labels, member)}
    result.update(status='read', statements=statements)
    result['_index'] = FaceIndex(facts)
    # An Up-C structure (units of an operating subsidiary exchangeable into the registrant's Class A stock): the filing's own
    # sentence saying so, read only where the facts show units and an exchange agreement.
    # The sentence is searched for in the filing's text whenever a class of shares is left out of the count for want of earnings per
    # share (``units_statement``), not only where a tag name suggests units: a filer's tags need not say LLC units.
    if filing.get('primary_document'):
        loaded = {}

        def load_document(url=folder + filing['primary_document']):
            if 'text' not in loaded:
                try:
                    loaded['text'] = retriever.get(url).decode('utf-8', errors='replace')
                except (HistoryUnavailable, ValueError, OSError):
                    loaded['text'] = None
            return loaded['text']
        result['_primary_text'] = load_document
        result['_primary_document'] = filing['primary_document']
    _map_face_rows(statements, result['_index'], jev_client)
    return result


def units_statement(face):
    """The filing's own sentence that units of its operating subsidiary can be redeemed or exchanged for its Class A common
    stock, or None, with where it was searched (``(sentence, searched)``): the document's text, read once on demand."""
    if face.get('exchangeable_units_statement'):
        return face['exchangeable_units_statement'], face.get('_primary_document')
    loader = face.get('_primary_text')
    if loader is None:
        return None, None
    if '_units_statement' not in face:
        text = loader()
        face['_units_statement'] = (exchangeable_units_statement(text) if text else None, face.get('_primary_document') if text else None)
    return face['_units_statement']


def face_summary(face):
    """A face record without its facts, for the output."""
    out = {key: value for key, value in face.items() if not key.startswith('_') and key != 'statements'}
    if face.get('status') == 'read':
        out['balance_sheet_dates'] = sorted(face_dates(face))
    if face.get('statements'):
        out['statements'] = {kind: {'role': item['role'], 'title': item['title'], 'line_count': len(item['lines'])}
                             for kind, item in face['statements'].items()}
    return out


def _face_concepts(face, kind):
    statement = ((face or {}).get('statements') or {}).get(kind)
    return {line['concept'] for line in statement['lines']} if statement else None


def _face_read(face, kind, concept, period):
    """(value, members) of one concept as one statement presents it, or (None, None)."""
    statement = face['statements'].get(kind)
    found = face['_index'].value(concept, period, statement['members'] if statement else None)
    return (found[0], found[2]) if found else (None, None)


def _section(line, lines, kind_position):
    """'assets' | 'current_assets' | 'liabilities' | 'equity' for a balance-sheet line.

    By the abstract it sits under; in a flat assets group (Pfizer lists every asset
    under one abstract), the lines above the current-assets total are current.
    """
    for ancestor in reversed(line['ancestors']):
        local = _local(ancestor)
        if local.startswith('LiabilitiesAnd'):
            # Directly under 'Liabilities and equity' (Kimberly-Clark's noncurrent liabilities, a group its filing
            # nests under the assets abstract): equity lines by name, the rest liabilities.
            return 'equity' if FACE_EQUITY_LINE.search(_local(line['concept'])) else 'liabilities'
        if local.startswith('AssetsCurrent'):
            return 'current_assets'
        if local.startswith('Assets'):
            total = kind_position.get('us-gaap:Assets')
            if total is not None and line['position'] > total and line['concept'] != 'us-gaap:Assets':
                # Below the assets total but hung from the assets abstract (Mosaic's short-term borrowings): not an asset.
                break
            current = next((other for other in lines if other['concept'] == 'us-gaap:AssetsCurrent' and
                            other['parent'] in (line['parent'], ancestor)), None)
            return 'current_assets' if current is not None and line['position'] < current['position'] else 'assets'
        if local.startswith('Liabilities') or local.startswith('CommitmentsAndContingencies'):
            return 'liabilities'
        if 'Capitalization' in local:
            # A utility's capitalization section (NextEra before 2019): common equity and long-term debt together.
            return 'equity' if FACE_EQUITY_LINE.search(_local(line['concept'])) else 'liabilities'
        if re.search(r'Equity|StockholdersEquity|PartnersCapital|MembersEquity', local):
            return 'equity'
    position = line['position']
    grand = kind_position.get('us-gaap:LiabilitiesAndStockholdersEquity')
    if grand is not None and position > grand and not any(re.search(r'Liabilit|Equity|Assets', _local(ancestor))
                                                          for ancestor in line['ancestors']):
        # A line after the statement's grand total, in no section (Pfizer's 2013 current portion of long-term debt, a
        # memo of what short-term borrowings include): not a balance of its own.
        return 'memo'
    if kind_position.get('us-gaap:AssetsCurrent') is not None and position <= kind_position['us-gaap:AssetsCurrent']:
        return 'current_assets'
    if kind_position.get('us-gaap:Assets') is not None and position <= kind_position['us-gaap:Assets']:
        return 'assets'
    equity_start = min((value for key, value in kind_position.items() if re.search(
        r':(?:StockholdersEquity|CommonStock|PreferredStockValue|RetainedEarnings|TreasuryStock)', key)), default=None)
    if equity_start is not None and position >= equity_start:
        return 'equity'
    return 'liabilities'


def _balance_lines(face, kind='balance'):
    statement = ((face or {}).get('statements') or {}).get(kind)
    if not statement:
        return []
    first = {}
    for line in statement['lines']:
        first.setdefault(line['concept'], line['position'])
    out = []
    assets, liabilities = first.get('us-gaap:Assets'), first.get('us-gaap:Liabilities')
    for line in statement['lines']:
        section = _section(line, statement['lines'], first)
        if section == 'equity' and kind == 'balance' and assets is not None and liabilities is not None and \
                assets < line['position'] < liabilities and not FACE_EQUITY_LINE.search(_local(line['concept'])) and \
                not re.search(r'Equity|Minority|Noncontrolling|Temporary|Redeemable', _local(line['concept'])):
            # A line laid out between total assets and total liabilities is a liability whatever abstract the presentation hangs it
            # from (Shake Shack's presentation nests its liabilities under the stockholders' equity abstract).
            section = 'liabilities'
        out.append(dict(line, section=section))
    return out


FACE_EQUITY_LINE = re.compile(r'^(?:StockholdersEquity\w*|CommonStock\w*|PreferredStock\w*|RetainedEarnings\w*|TreasuryStock\w*|'
                              r'AdditionalPaidInCapital\w*|AccumulatedOtherComprehensive\w*|MinorityInterest|PartnersCapital\w*|'
                              r'MembersEquity\w*|CommonStocksIncludingAdditionalPaidInCapital|LiabilitiesAndStockholdersEquity)$')
FACE_DEBT_STRONG = re.compile(r'Debt|Borrowing|CommercialPaper|NotesPayable|LoansPayable|NotesAndLoansPayable|LinesOfCredit|'
                              r'LineOfCredit|FinanceLease(?:Liabilit|Obligation)|CapitalLease(?:Obligation|Liabilit)|SeniorNotes|'
                              r'ConvertibleNotes|Debentures|BondsPayable|FederalHomeLoanBank|SecuredDebt|UnsecuredDebt|'
                              r'LoansFrom|LongTermLoans|TermLoan|BankLoans?|Loans?Payable|CreditFacilit|NotesIssued|NotePayable|'
                              r'Bonds(?:Payable|Issued)?$|Debenture')
# Oracle presents its notes as us-gaap:LongTermNotesAndLoans and NotesPayableCurrent; Salesforce its term loan as
# us-gaap:LongTermLoansFromBank (fiscal 2014).
FACE_DEBT = re.compile(FACE_DEBT_STRONG.pattern + r'|NotesAndLoans|LongTermNotes|Notes(?!Receivable)(?:Current|Noncurrent)?$')
FACE_DEBT_EXCLUDE = re.compile(r'Operating\w*Lease|Interest|Receivable|Securities|Investment|Asset|IssuanceCost|Discount|Premium|'
                               r'Derivative|FairValue|Guarantee|Proceeds|Repayment|Payments|Deferred|Accrued|Covenant|Ratio|'
                               r'Percent|Rate|MaturitiesRepayment|RepaymentsOfPrincipal|Extinguish|Collateral|Deposit|'
                               r'Commitment|Remaining|Unused|Available|Maximum|Capacity|Fees?$|Expense|Income|Gain|Loss|'
                               r'Reserve|Esop|Undrawn|LettersOfCredit|LetterOfCredit|Guarant|OtherThan|^Liabilities|'
                               r'Equity|Capitalization')
# Equity|Capitalization: NextEra's total capitalization (us-gaap:CapitalizationLongtermDebtAndEquity, long-term debt plus
# equity, 2011-2018) and Tesla's equity component of its convertible notes in temporary equity (2014-2015) are not debt.
FACE_LEASE_ONLY = re.compile(r'^(?:FinanceLease|CapitalLease)')
QUALIFIER = re.compile(r'(?<=[a-z])(?:Excluding|NetOf)[A-Z]\w*$')
# What the filer's label says, read beside the concept name. A liability line whose label says debt is debt whatever
# its concept (T-Mobile's 'Long-term debt to affiliates', us-gaap:DueToAffiliateNoncurrent; Altice's 'Collateralized
# indebtedness'); a line whose label says it is not debt is not, whatever its concept (federal funds purchased and
# repurchase agreements, deposits, accrued interest); a label that names debt with other liabilities ('Current payables
# and short-term debt to affiliates') is a mixed line: not added, and stated.
DEBT_LABEL = re.compile(r'\b(?:debt|borrowings?|borrowed funds|notes? payable|loans? payable|loans? from|bank loans?|term loans?|'
                        r'debentures?|bonds? payable|commercial paper|credit facilit\w*|revolving credit|lines? of credit|'
                        r'\b(?:senior|subordinated|convertible|exchangeable|guaranteed|secured|unsecured|term)\b[\w\s,.-]{0,30}\bnotes\b|notes due|'
                        r'indebtedness|advances from (?:the )?federal home loan)', re.I)
LABEL_NOT_DEBT = re.compile(r'operating (?:and|or|&) (?:finance|capital) lease|operating lease|interest payable|accrued interest|repurchase|federal funds|securities sold|'
                            r'\bdeposits?\b|^(?:less:? )?(?:unamortized )?(?:debt )?(?:issuance costs?|discount)|'
                            r'liabilit\w+ (?:for|under|on) derivative|dividends? payable|held for sale|discontinued', re.I)
MIXED_LABEL = re.compile(r'\bpayables\b|accounts payable|accrued (?:liabilities|expenses)|other (?:current )?liabilities', re.I)
# A label that names debt does not make debt of an equity, interest, lease, derivative or deferred line (Nvidia's 2016
# convertible notes' conversion obligation in temporary equity, us-gaap:TemporaryEquityValueExcludingAdditionalPaidInCapital).
LABEL_DEBT_CONCEPT_NOT = re.compile(r'Equity|Capitalization|Interest|Lease|Deferred|Dividend|Tax|Premium|Discount|Issuance|Unamortized')


# A concept that names debt together with an operating liability (Applied Materials' extension concept
# AccountsPayableandAccruedLiabilitiesCurrentandDebtCurrent, 1,883m, labelled 'Accounts payable and accrued expenses'):
# a mixed line whatever its label says.
MIXED_CONCEPT = re.compile(r'(?:AccountsPayable|Accrued|Payables|OtherLiabilities)\w*(?:and|And|Plus)\w*Debt|'
                           r'Debt\w*(?:and|And|Plus)\w*(?:AccountsPayable|Accrued|Payables|OtherLiabilities)')


# A face line whose label says the debt is due within a year is current debt whatever its concept: Goodyear tags 'Long Term Debt
# and Capital Leases Due Within One Year' with the maturity-schedule concept
# us-gaap:LongTermDebtAndCapitalLeaseObligationsRepaymentsOfPrincipalInNextTwelveMonths (2014 to 2017).
LABEL_CURRENT_DEBT = re.compile(r'\b(?:due|payable|maturing|repayable) (?:with)?in (?:one|1|a|the next (?:12|twelve)) (?:year|months)|'
                                r'\bcurrent (?:portion|maturit\w*|installments?)|\bcurrently maturing|'
                                r'\bdue within one year', re.I)
# 'Long-term debt, net of current portion' is the noncurrent part, not current debt.
LABEL_NET_OF_CURRENT = re.compile(r'\b(?:net of|less|excluding|exclusive of|other than|after)\b[\w\s,-]{0,25}\b(?:current|short.term)\b|'
                                  r'\bnon-?current\b', re.I)
CURRENT_DEBT_CONCEPT_NOT = re.compile(r'Interest|Deferred|Dividend|Tax|Equity|Capitalization|Premium|Discount|Issuance|Unamortized|'
                                      r'Receivable|Asset|Derivative|Operating\w*Lease')


def lease_only_label(line):
    """A line that is a lease liability and not debt with leases: 'Finance lease obligations, current' is, 'Long Term Debt and Capital
    Leases due Within One Year' is not. Finance leases presented on their own lines are not in total debt."""
    text = line.get('text') or ''
    return bool(re.search(r'\b(?:finance|capital)\s+leases?\b|\blease (?:liabilit|obligation)', text, re.I) and
                not re.search(r'\b(?:debt|borrowings?|notes?|loans?)\b', text, re.I))


def current_debt_by_label(line):
    """Whether a liabilities-section face line is current debt by its label and position, not its concept: the label names
    debt, borrowings or notes and says they are due within a year or are the current portion."""
    text = line.get('text') or ''
    local = _identity(_local(line['concept']))
    return bool(text and DEBT_LABEL.search(text) and LABEL_CURRENT_DEBT.search(text) and not LABEL_NOT_DEBT.search(text) and
                not LABEL_NET_OF_CURRENT.search(text) and
                not MIXED_LABEL.search(text) and not CURRENT_DEBT_CONCEPT_NOT.search(local) and
                not FACE_EQUITY_LINE.search(_local(line['concept'])) and line.get('section') in (None, 'liabilities'))


def debt_line_kind(line):
    """'debt' | 'mixed' | None for one balance-sheet line, by its concept and its label together."""
    local = _identity(_local(line['concept']))
    text = line.get('text') or ''
    by_concept = bool(FACE_DEBT.search(local)) and not FACE_DEBT_EXCLUDE.search(local)
    if text and LABEL_NOT_DEBT.search(text):
        return None
    if MIXED_CONCEPT.search(_local(line['concept'])):
        return 'mixed'
    if by_concept:
        return 'debt'
    if current_debt_by_label(line):
        return 'debt'
    if text and DEBT_LABEL.search(text) and not FACE_EQUITY_LINE.search(_local(line['concept'])) and \
            not LABEL_DEBT_CONCEPT_NOT.search(local):
        return 'mixed' if MIXED_LABEL.search(text) else 'debt'
    return None


def _debt_standard_line(line):
    """The fine Jev line corresponding to the debt rule that selected this presented row."""
    local = _local(line['concept'])
    text = line.get('text') or ''
    if re.search(r'(?:Finance|Capital)Lease', local, re.I) or re.search(r'\b(?:finance|capital) lease', text, re.I):
        return 'lease_liability'
    current = (re.search(r'(?<!Non)Current|ShortTerm|CommercialPaper|CurrentMaturit|CurrentPortion', local, re.I) or
               re.search(r'\b(?:short.term|current maturit|current portion|commercial paper|due within (?:one|a) year)\b',
                         text, re.I) or any('Current' in _local(item) for item in line.get('ancestors') or ()))
    return 'short_term_debt' if current else 'long_term_debt'


def _identity(local):
    """A concept's local name without a trailing qualifier saying what it leaves out or nets (Deere's 2015 long-term
    borrowings, ext:LongTermDebtNoncurrentExcludingDebtIssuanceCosts, are debt, not an issuance cost)."""
    return QUALIFIER.sub('', local) or local
# Face lines that already hold current maturities of long-term debt: a current-debt total, the current portion,
# a current convertible or other current debt line (Salesforce's ConvertibleDebtCurrent), or a long-term total
# that includes it.
FACE_CURRENT_COVER = re.compile(r'^DebtCurrent$|LongTerm\w*Current|CurrentMaturit|CurrentPortion|^LongTermDebt$|'
                                r'IncludingCurrentMaturities|^DebtAndCapitalLeaseObligations$|^DebtLongtermAndShorttermCombinedAmount$|'
                                r'^Convertible\w*Current$|^(?:Senior|Secured|Unsecured|Subordinated)\w*Current$|'
                                r'^\w*(?:Debt|Bonds|Debentures)\w*Current$')
FACE_NOTE_CURRENT = ('LongTermDebtCurrent', 'LongTermDebtAndCapitalLeaseObligationsCurrent')
# Face lines that already hold short-term borrowings.
FACE_SHORT_COVER = re.compile(r'^DebtCurrent$|ShortTerm|CommercialPaper|LinesOfCredit|LineOfCredit|NotesPayableCurrent|'
                              r'BankLoans|LoansPayableCurrent|NotesAndLoansPayable|LoansAndNotesPayable|BankOverdraft|FederalFunds|'
                              r'OtherBorrowings|LoansPayableToBank|BorrowingsCurrent')
# Cash lines: any concept, standard or extension, named for cash (GE presents 'Cash and equivalents' as
# ext:CashAndEquivalentsExcludingAssetsHeldForSale). Restricted cash is read only where it is all there is.
FACE_CASH = re.compile(r'^(?:Cash\w*|\w*CashAndCashEquivalents\w*|\w*CashCashEquivalents\w*|CashEquivalents\w*|'
                       r'\w*CashAndDueFromBanks|\w*CashAndEquivalents\w*)$')
FACE_CASH_EXCLUDE = re.compile(r'Collateral|Segregated|SurrenderValue|FlowHedge|Dividend|Pledged|Settlement|Received|Paid|'
                               r'Payable|Deposits?Held|Customer|Escrow|Trust|(?<!Excluding)AssetsHeldForSale$|^(?!\w*IncludingDisposal)\w*(?:Disposal|Discontinued)|Reinsurance|'
                               r'(?<!Federal)Funds|Fiduciary|Advances|Margin|Consideration|Proceeds|Obligation|Liabilit')
# (?<!Federal)Funds: American Express's 'Total cash and cash equivalents' (2011-2018) is
# us-gaap:CashCashEquivalentsAndFederalFundsSold, the total of its cash group.
FACE_CURRENT_INVESTMENT = re.compile(r'(?i:ShortTerm)\w*Investment|Investments?Current|SecuritiesCurrent|MarketableSecurities|^Investments$|'
                                     r'AvailableForSale|HeldToMaturity|TradingSecurities|DebtSecurities|TimeDeposits|'
                                     r'CertificatesOfDeposit|EquitySecuritiesFvNi|ShortTermInvestments')
# Equity stakes held at fair value (GE's retained GE HealthCare shares) are investments, not cash or short-term investments.
FACE_CASH_FAMILY = re.compile(r'Cash|(?i:ShortTerm)\w*Investment|Investments?Current|SecuritiesCurrent|MarketableSecurit|'
                              r'TimeDeposit|CertificatesOfDeposit|AvailableForSale|HeldToMaturity|TradingSecurities')
FACE_INVESTMENT_EXCLUDE = re.compile(r'Noncurrent|LongTerm|Restricted|Receivable|EquityMethod|Derivative|Collateral|Pledged|Payable|'
                                     r'EquitySecurities')
# What a presented security's label says about its holder's freedom to use it: retained or required-to-hold interests
# (Carvana's 'Beneficial interests in securitizations', Level 3 securities it must hold under the risk retention rules, tagged
# us-gaap:AvailableForSaleSecuritiesDebtSecurities), restricted, pledged or collateral holdings. Not cash or short-term
# investments whatever their concept.
RESTRICTED_HOLDING_LABEL = re.compile(r'beneficial interests?|retained (?:interests?|securit\w+|portion|tranches?)|residual interests?|'
                                      r'restricted|pledged|risk.retention|escrow|segregated|collateral|encumbered|'
                                      r'interests? in (?:the )?securiti[sz]ations?|securiti[sz]ation (?:interests?|trusts?|certificates)|'
                                      r'held (?:as|in) (?:a )?trust|set aside|not available for|required to (?:be )?(?:held|maintain\w*)|'
                                      r'held (?:to|for) (?:satisfy|meet|comply)|regulatory deposits?|statutory deposits?', re.I)
FACE_PREFERRED = re.compile(r'^PreferredStock(?:Value|ValueOutstanding|IncludingAdditionalPaidInCapital\w*|Amount)?$|'
                            r'^\w*PreferredStock\w*(?:Value|Amount|Equity)$')
FACE_PREFERRED_EXCLUDE = re.compile(r'Shares|Dividend|ParOrStated|PerShare|Authorized|Redemption|Liquidation|Conversion|'
                                    r'Subscription|Receivable')
# Redeemable preferred stock presented between liabilities and equity (temporary equity).
FACE_TEMPORARY_PREFERRED = re.compile(r'^(?:TemporaryEquity\w*Preferred\w*|\w*RedeemablePreferredStock\w*(?:Value|Amount|CarryingAmount))$|'
                                      r'^PreferredStock\w*(?:Redeemable|TemporaryEquity)\w*(?:Value|Amount|CarryingAmount)?$')


def _cash_standard_line(line):
    return ('short_term_investments' if FACE_CURRENT_INVESTMENT.search(_local(line['concept'])) and
            not FACE_CASH.search(_local(line['concept'])) else 'cash_and_equivalents')


def _signed(line):
    return -1 if line.get('label') and 'negated' in line['label'].lower() else 1


def _presented_as_total(line, lines):
    """True where a line is laid out as the total of the others: a total label, or presented after all of them."""
    if 'total' in str(line.get('label') or '').lower():
        return True
    position = line.get('position')
    others = [other.get('position') for other in lines if other is not line]
    if position is None or any(other is None for other in others):
        return True
    return all(other < position for other in others)


def _without_covered(items):
    """(line, signed value) for the lines of one selection, a group's total kept and the lines it adds up left out.

    ``items`` are (line, value). Within one parent of three or more lines, a line
    equal to the signed sum of the others is their total (long-term debt less its
    current portion, then long-term debt net of it) and only it counts, where it is
    presented as a total: after the lines it adds up, or with a total label. Equal
    amounts alone are not enough: NextEra's 2018 short-term borrowings (5,465) sit
    between commercial paper (2,749) and current maturities (2,716), and its note's
    current debt of 10,930 is all three. Otherwise every line counts with its sign
    (a 'less current portion' line subtracts). A concept presented positively twice
    counts once.
    """
    groups = defaultdict(list)
    for line, value in items:
        groups[line['parent']].append((line, value))
    kept = []
    for parent, group in groups.items():
        chosen = None
        if len(group) >= 3:
            for line, value in group:
                if _signed(line) < 0 or not value or not _presented_as_total(line, [other for other, _ in group]):
                    continue
                total = sum(_signed(other) * amount for other, amount in group if other is not line)
                if abs(value - total) <= max(Decimal('0.0005') * abs(value), Decimal(1)):
                    chosen = [(line, value)]
                    break
        kept += [(line, _signed(line) * value) for line, value in (chosen or group)]
    unique, seen = [], set()
    for line, value in kept:
        if value >= 0 and line['concept'] in seen:
            continue
        if value >= 0:
            seen.add(line['concept'])
        unique.append((line, value))
    # Across parents: a line equal to the sum of all the other lines is their total presented again (Ford's 'Debt'
    # line by segment repeats debt payable within one year plus long-term debt); it alone counts.
    if len(unique) >= 3:
        for line, value in unique:
            if value <= 0 or not _presented_as_total(line, [item for item, _ in unique]):
                continue
            rest = sum(other for item, other in unique if item is not line)
            if abs(value - rest) <= max(Decimal('0.0005') * abs(value), Decimal(1)):
                return [(line, value)]
    return unique


def _run_totals(face, kind, items, period, family):
    """Keys (concept, position) of the selected lines that are the total of the lines presented right above them.

    A selected line is such a total where the lines immediately above it in its
    group (two or more, or one under a total label; contiguous, each of the line's
    family or in a group named for it) add up to it with their signs: Kroger's 'long-term debt including
    obligations under capital leases' (6,145) after long-term debt (6,141) and a
    fair-value hedge adjustment (4); Cummins's 'cash, cash equivalents and
    marketable securities' (2,741) after cash (2,179) and marketable securities
    (562). Returns {total key: [covered keys]}.
    """
    every = _balance_lines(face, kind) if kind == 'balance' else (face['statements'].get(kind) or {}).get('lines', [])
    by_parent = defaultdict(list)
    for line in every:
        by_parent[line['parent']].append(line)
    for group in by_parent.values():
        group.sort(key=lambda line: line['position'])
    found = {}
    selected = {(line['concept'], line['position']) for line, _ in items}
    for line, value in items:
        if not value or value < 0 or _signed(line) < 0:
            continue
        group = by_parent.get(line['parent']) or []
        place = next((index for index, other in enumerate(group) if other['concept'] == line['concept'] and
                      other['position'] == line['position']), None)
        if place is None:
            continue
        named = bool(family.search(_local(line['parent'] or '')))
        # A line laid out as a total (its label role or its words) may cover lines the figure leaves out (PNC's
        # 'Borrowed funds', us-gaap:DebtAndCapitalLeaseObligations 56,768, over its repurchase agreements of 3,510 and
        # the borrowings): it is their total all the same, and the figure takes its parts, never both.
        labelled_total = 'total' in str(line.get('label') or '').lower() or str(line.get('text') or '').lower().startswith('total')
        total, run, outside = Decimal(0), [], []
        for other in reversed(group[:place]):
            in_family = named or family.search(_local(other['concept'])) or (other['concept'], other['position']) in selected
            if not in_family and not labelled_total:
                break
            try:
                amount, _ = _face_read(face, kind, other['concept'], period)
            except ValueError:
                break
            if amount is None:
                continue
            total += _signed(other) * Decimal(str(amount))
            run.append((other['concept'], other['position']))
            if not in_family:
                outside.append(other['concept'])
            # One line is enough under a total label (Kroger's fiscal 2014 column, where the hedge adjustment has no value).
            enough = len(run) >= 2 or 'total' in str(line.get('label') or '').lower()
            if enough and abs(Decimal(str(value)) - total) <= max(Decimal('0.0005') * abs(Decimal(str(value))), Decimal(1)):
                found[(line['concept'], line['position'])] = {'covers': run, 'outside': outside} if outside else run
                break
            if len(run) >= 8:
                break
    return found


_JEV_LINE_WORDS = {
    'revenue': 'revenue', 'operating_income': 'operating income', 'income_tax_expense': 'income tax expense',
    'cash_and_equivalents': 'cash and equivalents', 'short_term_investments': 'short-term investments',
    'short_term_debt': 'short-term debt', 'long_term_debt': 'long-term debt',
    'related_party_debt': 'related-party debt', 'lease_liability': 'lease liability',
    'shares_outstanding': 'shares outstanding', 'shares_issued': 'shares issued',
    'treasury_shares': 'treasury shares', 'diluted_shares': 'diluted shares', 'none': 'none',
}


def _jev_line_check(lines, rule_line):
    """Agreement metadata, or the first high-confidence disagreement after code has chosen the operative rows."""
    agreed = []
    for line in lines:
        answer = line.get('_jev')
        expected = rule_line(line) if callable(rule_line) else rule_line
        if not answer or expected is None:
            continue
        actual = answer['standard_line']
        item = {'concept': line['concept'], 'rules': expected, 'jev': actual, 'confidence': answer['confidence']}
        if actual != expected:
            item['reason'] = (f'rules: {_JEV_LINE_WORDS.get(expected, expected.replace("_", " "))}; '
                              f'Jev: {_JEV_LINE_WORDS.get(actual, actual.replace("_", " "))}')
            return {'status': 'disagreement', 'line': item}
        agreed.append(item)
    return {'status': 'agree', 'note': 'The rules and Jev agree on the presented row.', 'lines': agreed} if agreed else None


def _face_sum(face, kind, lines, period, what, family=None, jev_rule=None):
    """{'status': 'read' | 'gap', 'value', 'lines': [...], 'reason'?} for selected face lines on one date."""
    items, parts = [], []
    for line in lines:
        try:
            value, members = _face_read(face, kind, line['concept'], period)
        except ValueError as error:
            return {'status': 'gap', 'value': None, 'reason': f'The {what} line {line["concept"]} cannot be read: {error}.',
                    'filing': face['accession']}
        if value is None:
            continue
        items.append((line, value))
        parts.append((line, value, members))
    details = [line for line, value, members in parts if members and members.get('segment_detail')]
    if details and not any(not members for _, _, members in parts):
        # Without a consolidated line: a sector's own lines are the detail of a line read by its sectors only where
        # they add up within that sector's part of it (Ford's 2014 Automotive current and long-term debt, 2,501 +
        # 11,323, are its Automotive debt of 13,824).
        by_member = defaultdict(Decimal)
        for line, value, members in parts:
            if members and members.get('segment_detail'):
                by_member[next(iter(members['members']))] += Decimal(str(value))
        covering = defaultdict(Decimal)
        for line, value, members in parts:
            if members and members.get('kind') == 'partition':
                for member, amount in members['members'].items():
                    covering[member] = max(covering[member], Decimal(str(amount)))
        if not all(member in covering and amount <= covering[member] + max(abs(amount) * Decimal('0.0005'), Decimal(1))
                   for member, amount in by_member.items()):
            details = []
    if details:
        # A statement with consolidated lines and a sector's or segment's own lines below them: the consolidated lines
        # are the figure, the others are their detail.
        dropped = {id(line) for line in details}
        items = [(line, value) for line, value in items if id(line) not in dropped]
        parts = [part for part in parts if id(part[0]) not in dropped]
    runs = _run_totals(face, kind, items, period, family) if family is not None else {}
    over = {key: item for key, item in runs.items() if isinstance(item, dict)}
    runs = {key: item for key, item in runs.items() if not isinstance(item, dict)}
    totals_over = []
    if over:
        # A total over lines the figure leaves out: the parts in the figure count, the total does not.
        values = {(line['concept'], line['position']): value for line, value in items}
        totals_over = [{'concept': key[0], 'value': _plain(values[key]), 'covers_lines_left_out': sorted(set(item['outside']))}
                       for key, item in over.items()]
        items = [(line, value) for line, value in items if (line['concept'], line['position']) not in over]
        parts = [part for part in parts if (part[0]['concept'], part[0]['position']) not in over]
    inside = {key for covered in runs.values() for key in covered}
    if inside:
        items = [(line, value) for line, value in items if (line['concept'], line['position']) not in inside]
    kept = _without_covered(items)
    signed = {id(line): value for line, value in kept}
    out_lines = [dict({'concept': line['concept'], 'value': _plain(signed[id(line)])},
                      **({'members': members} if members else {}), **({'subtracted': True} if signed[id(line)] < 0 else {}))
                 for line, value, members in parts if id(line) in signed]
    left_out = [line['concept'] for line, value, _ in parts if id(line) not in signed]
    jev_check = _jev_line_check([line for line, _ in kept], jev_rule) if jev_rule is not None else None
    if jev_check and jev_check['status'] == 'disagreement':
        detail = jev_check['line']
        return {'status': 'gap', 'value': None, 'filing': face['accession'], 'date': period[1],
                'reason': (f'The {what} row {detail["concept"]} has two high-confidence readings that disagree '
                           f'({detail["reason"]}); the figure is not carried.'), 'jev_check': jev_check}
    record = {'status': 'read', 'value': _plain(sum((value for _, value in kept), Decimal(0))), 'lines': out_lines,
              'filing': face['accession'], 'statement': face['statements'][kind]['title'], 'date': period[1],
              'role': face['statements'][kind].get('role'), 'statement_kind': kind}
    if jev_check:
        record['jev_check'] = jev_check
    left_out += [concept for covered in runs.values() for concept, _ in covered if concept not in left_out]
    if left_out:
        record['lines_covered_by_a_total'] = left_out
    if totals_over:
        record['totals_over_lines_left_out'] = totals_over
    if details:
        record['segment_details_left_out'] = sorted({line['concept'] for line in details})
    return record


def _tagged_elsewhere(face, day, pattern, exclude=None):
    """[(concept, value)] of nonzero facts on ``day`` in the filing's instance (any dimensions) whose concept matches
    ``pattern``: what the filing tags of a line its statement does not present."""
    found = {}
    index = face['_index']
    for (concept, period), item in index.plain.items():
        local = _local(concept)
        if period == (None, day) and item[0] and pattern.search(local) and not (exclude and exclude.search(local)):
            found.setdefault(concept, item[0])
    for (concept, period), cells in index.dimensioned.items():
        local = _local(concept)
        if period == (None, day) and concept not in found and pattern.search(local) and not (exclude and exclude.search(local)):
            # Another entity's figures (a co-registrant's, a subsidiary's on the legal-entity axis) are not the filer's.
            value = next((value for dims, (value, _) in cells.items()
                          if value and not any(_local(axis) == 'LegalEntityAxis' for axis, _ in dims)), None)
            if value:
                found[concept] = value
    return sorted(found.items())


def _near_amount(presented, note, tolerance='0.01'):
    """Whether a presented amount lies within 1% of a note's (the same debt net of its unamortized costs)."""
    note = Decimal(str(note))
    return bool(note) and abs(Decimal(str(presented)) - note) <= note * Decimal(tolerance)


def face_debt(face, day, *, leases=True):
    """Debt the balance sheet presents on ``day``: its debt and borrowing lines (finance leases too when ``leases``).

    A debt line the presentation places outside the liabilities is a gap: the
    statement's structure is not read with confidence there. A line presented
    only by member is read from its members (FaceIndex.value); one that cannot be
    read makes the figure a gap. Debt the statement holds inside a broader line
    (current maturities within accrued expenses, finance leases within other
    liabilities) is added from the notes only where no presented line covers its
    category and its amount is not that of a presented line (Salesforce's current
    maturities are its presented ConvertibleDebtCurrent: counted once). Zero only
    where the filing reports it: where no debt line is presented on the date and the
    instance tags no debt on it in any context; otherwise the figure is a gap.
    """
    if not _has_values(face, day):
        return {'status': 'gap', 'value': None, 'filing': face.get('accession'), 'date': day,
                'reason': f'The balance sheet of {face.get("accession")} has no values on {day}.'}
    every = _balance_lines(face)
    kinds = {id(line): debt_line_kind(line) for line in every}
    debt_like = [line for line in every if kinds[id(line)] == 'debt' and
                 (FACE_DEBT.search(_identity(_local(line['concept']))) or line['section'] == 'liabilities')]
    mixed = [line for line in every if kinds[id(line)] == 'mixed' and line['section'] == 'liabilities']
    misplaced = []
    for line in debt_like:
        if line['section'] not in ('liabilities', 'memo') and FACE_DEBT_STRONG.search(_local(line['concept'])) and \
                FACE_DEBT.search(_identity(_local(line['concept']))) and not FACE_DEBT_EXCLUDE.search(_identity(_local(line['concept']))):
            try:
                value, _ = _face_read(face, 'balance', line['concept'], (None, day))
            except ValueError:
                value = None
            if value:
                misplaced.append(f'{line["concept"]} ({_plain(value):,}, read as {line["section"].replace("_", " ")})')
    if misplaced:
        return {'status': 'gap', 'value': None, 'filing': face['accession'],
                'reason': (f'The balance sheet of {face["accession"]} places debt lines outside its liabilities as read: '
                           + '; '.join(misplaced) + '. Debt is not taken from a structure read with doubt.')}
    lines = [line for line in debt_like if line['section'] == 'liabilities' and
             (leases or not FACE_LEASE_ONLY.search(_local(line['concept'])))]
    record = _face_sum(face, 'balance', lines, (None, day), 'debt', FACE_DEBT, _debt_standard_line)
    if record['status'] != 'read':
        return record
    by_label = sorted({line['concept'] for line in lines if not FACE_DEBT.search(_identity(_local(line['concept']))) or
                       FACE_DEBT_EXCLUDE.search(_identity(_local(line['concept'])))} &
                      {item['concept'] for item in record['lines']})
    if by_label:
        record['read_by_label'] = [{'concept': concept, 'label': next(line.get('text') for line in lines if line['concept'] == concept)}
                                   for concept in by_label]
    left = []
    for line in mixed:
        try:
            value, _ = _face_read(face, 'balance', line['concept'], (None, day))
        except ValueError:
            value = None
        if value:
            left.append({'concept': line['concept'], 'label': line.get('text'), 'value': _plain(value)})
    if left:
        record['mixed_lines_left_out'] = left
        record['mixed_lines_basis'] = ('These lines name debt together with other liabilities; their debt part is not '
                                       'presented, so they are not added.')
    presented = [_local(item['concept']) for item in record['lines']] + [_local(line['concept']) for line in lines]
    index = face['_index']
    # Amounts the statement presents on the date: a note amount equal to one of them (or to the presented current
    # debt together) is that line, not debt inside another line.
    shown = set()
    current_total = Decimal(0)
    for line in every:
        if line['section'] != 'liabilities':
            continue
        try:
            value, _ = _face_read(face, 'balance', line['concept'], (None, day))
        except ValueError:
            value = None
        if value:
            shown.add(abs(Decimal(str(value))))
    for item in record['lines']:
        if re.search(r'Current$', _local(item['concept'])) or FACE_SHORT_COVER.search(_local(item['concept'])):
            current_total += Decimal(str(item['value']))
    if current_total:
        shown.add(current_total)
    added, refused = [], []
    # The debt note's own total equal to what the statement presents: current maturities and commercial paper the notes
    # tag are inside the presented lines (McDonald's classes both in long-term debt: LongTermDebt 39,973 = the
    # presented long-term debt), not in another line.
    presented_total = Decimal(str(record['value']))
    note_totals = [index.plain.get(('us-gaap:' + concept, (None, day))) for concept in
                   ('LongTermDebt', 'DebtLongtermAndShorttermCombinedAmount', 'DebtAndCapitalLeaseObligations',
                    'LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities')]
    inside = presented_total > 0 and any(
        found and abs(Decimal(str(found[0])) - presented_total) <= max(Decimal('0.0005') * presented_total, Decimal(1))
        for found in note_totals)
    # The presented current debt lines together (Carvana's revolving facilities and its current portion line, which also
    # hold the finance leases the note leaves out): a note amount of current maturities that fits inside their sum is in
    # them, though no single line equals it.
    current_lines_sum = sum((Decimal(str(item['value'])) for item in record['lines']
                             if FACE_SHORT_COVER.search(_local(item['concept'])) or FACE_CURRENT_COVER.search(_local(item['concept']))
                             or any(current_debt_by_label(line) and line['concept'] == item['concept'] for line in lines)),
                            Decimal(0))

    def add(concept, value):
        amount = abs(Decimal(str(value)))
        if amount in shown:
            refused.append(f'{concept} {_plain(value):,} (the amount of a presented line)')
            return
        if inside:
            refused.append(f'{concept} {_plain(value):,} (inside the presented debt: the notes\' total debt equals it)')
            return
        added.append({'concept': concept, 'value': _plain(value), 'within_another_line': True})
    if not any(FACE_CURRENT_COVER.search(local) for local in presented):
        # A presented short-term debt line at least as large as the current maturities holds them (IBM's 'Short-term
        # debt', 5,089, is its current maturities of 5,059 and commercial paper); current maturities are added from the
        # notes only where no such line could hold them (Amazon's sit in accrued expenses).
        short = max((Decimal(str(item['value'])) for item in record['lines'] if FACE_SHORT_COVER.search(_local(item['concept']))),
                    default=None)
        for concept in FACE_NOTE_CURRENT:
            found = index.plain.get(('us-gaap:' + concept, (None, day)))
            if found and found[0]:
                # A presented line within 1% of the note's principal is that debt net of its issuance costs (Yum's short-term
                # borrowings 2,141 against 2,146 of current maturities at principal): the note's amount is inside it.
                if short is not None and (short >= Decimal(str(found[0])) or _near_amount(short, found[0])):
                    refused.append(f'us-gaap:{concept} {_plain(found[0]):,} (within the presented short-term debt line of '
                                   f'{_plain(short):,})')
                elif current_lines_sum and (current_lines_sum >= Decimal(str(found[0])) or _near_amount(current_lines_sum, found[0])):
                    refused.append(f'us-gaap:{concept} {_plain(found[0]):,} (within the presented current debt lines, '
                                   f'{_plain(current_lines_sum):,} together, which also hold items the note leaves out)')
                else:
                    add('us-gaap:' + concept, found[0])
                break
    if not any(FACE_SHORT_COVER.search(local) for local in presented):
        # A presented current debt line other than current maturities, at least as large as the notes' amount, holds it
        # (Coca-Cola's 'Loans and notes payable', ext:LoansAndNotesPayable 16,297 in 2012, is mostly its commercial paper
        # of 16,204).
        by_concept = {line['concept']: line for line in lines}
        current_lines = [Decimal(str(item['value'])) for item in record['lines'] if item['concept'] in by_concept and
                         not FACE_CURRENT_COVER.search(_local(item['concept'])) and
                         any('Current' in _local(ancestor) for ancestor in by_concept[item['concept']].get('ancestors') or [])]
        largest = max(current_lines, default=None)
        for group in (('ShortTermBorrowings',), ('CommercialPaper', 'OtherShortTermBorrowings'), ('CommercialPaper',)):
            found = [(concept, index.plain.get(('us-gaap:' + concept, (None, day)))) for concept in group]
            if all(item for _, item in found):
                amount = sum((Decimal(str(item[0])) for _, item in found), Decimal(0))
                if largest is not None and amount and largest >= amount:
                    refused.append(', '.join(f'us-gaap:{concept} {_plain(item[0]):,}' for concept, item in found) +
                                   f' (within a presented current debt line of {_plain(largest):,})')
                    break
                for concept, item in found:
                    if item[0]:
                        add('us-gaap:' + concept, item[0])
                break
    if leases and not any(re.search(r'Lease', local) for local in presented):
        total = index.plain.get(('us-gaap:FinanceLeaseLiability', (None, day)))
        parts = [('us-gaap:' + concept, index.plain.get(('us-gaap:' + concept, (None, day))))
                 for concept in ('FinanceLeaseLiabilityCurrent', 'FinanceLeaseLiabilityNoncurrent')]
        if total and total[0]:
            add('us-gaap:FinanceLeaseLiability', total[0])
        else:
            for concept, found in parts:
                if found and found[0]:
                    add(concept, found[0])
    if added:
        record['lines'] = record['lines'] + added
        record['value'] = _plain(Decimal(str(record['value'])) + sum(Decimal(str(item['value'])) for item in added))
        record['note'] = ('Added from the filing\'s notes, inside another balance-sheet line: ' +
                          ', '.join(f'{item["concept"]} {item["value"]:,}' for item in added) + '.')
    if refused:
        record['not_added'] = refused
    if any(re.search(r'(?:And|Including)\w*(?:Finance|Capital)Lease|LeaseObligationsIncluding', _local(item['concept']))
           for item in record['lines']):
        # A debt line that holds finance leases with the debt (us-gaap:LongTermDebtAndCapitalLeaseObligations, Kroger's
        # 'long-term debt including obligations under finance leases'): they cannot be left out.
        record['includes_finance_leases'] = True
    if not record['lines']:
        tagged = _tagged_elsewhere(face, day, FACE_DEBT_STRONG, re.compile(FACE_DEBT_EXCLUDE.pattern + r'|OperatingLease' +
                                                                        ('' if leases else r'|^FinanceLease|^CapitalLease')))
        if tagged:
            return {'status': 'gap', 'value': None, 'filing': face['accession'], 'date': day,
                    'reason': (f'The balance sheet of {face["accession"]} presents no debt line with a value on {day}, but '
                               'the filing tags ' + ', '.join(f'{concept} {_plain(value):,}' for concept, value in tagged[:4]) +
                               ' on the date: debt is not read as zero.')}
        record['note'] = 'The balance sheet presents no debt, borrowing or finance lease line on this date.'
        record['zero_basis'] = ('No debt line is presented on the date and the filing tags no debt on it in any context: '
                                'the filing reports no debt.')
    return record


CASH_CONCEPTS = ('us-gaap:CashAndCashEquivalentsAtCarryingValue', 'us-gaap:Cash',
                 'us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents', 'us-gaap:CashAndDueFromBanks')


def face_cash(face, day):
    """Cash and short-term investments the balance sheet presents on ``day`` (current investments only on a classified one).

    Cash lines are named for cash, standard or extension concepts alike; where no
    line is, the line whose value equals the cash the instance tags on the date is
    the cash line. A balance sheet with no cash line read is a gap, never zero.
    """
    if not _has_values(face, day):
        return {'status': 'gap', 'value': None, 'filing': face.get('accession'), 'date': day,
                'reason': f'The balance sheet of {face.get("accession")} has no values on {day}.'}
    lines = _balance_lines(face)
    classified = any(line['concept'] == 'us-gaap:AssetsCurrent' for line in lines)
    every_cash = [line for line in lines if line['section'] in ('assets', 'current_assets') and
                  FACE_CASH.search(_local(line['concept'])) and not FACE_CASH_EXCLUDE.search(_local(line['concept']))]
    if not every_cash:
        # The only cash line is tagged with the concept that includes discontinued operations' cash (Mondelez's 10-Q
        # for 2026-09-30: 'Cash and cash equivalents', 1,628m): it is the balance sheet's cash.
        every_cash = [line for line in lines if line['section'] in ('assets', 'current_assets') and
                      re.fullmatch(r'Cash\w*IncludingDiscontinuedOperations', _local(line['concept']))]
    matched_by_value = None
    if not every_cash:
        index = face['_index']
        tagged = [index.plain[(concept, (None, day))][0] for concept in CASH_CONCEPTS if (concept, (None, day)) in index.plain]
        for line in lines:
            if line['section'] not in ('assets', 'current_assets') or not tagged:
                continue
            try:
                value, _ = _face_read(face, 'balance', line['concept'], (None, day))
            except ValueError:
                continue
            if value is not None and value in tagged:
                every_cash, matched_by_value = [line], line['concept']
                break
    standard = [line for line in every_cash if line['concept'] in CASH_CONCEPTS[:2] or line['concept'] == 'us-gaap:CashAndDueFromBanks']
    cash_left_out = []
    if standard and not matched_by_value:
        # A standard cash line is the cash; lines beside it named for cash under an extension (Euronet's 'ATM cash' and
        # settlement cash) are operating balances the filer presents apart, not added. Stated on the figure.
        extension = [line for line in every_cash if line['concept'].startswith('ext:') and
                     not re.search(r'cash and cash equivalents', line.get('text') or '', re.I)]
        if extension:
            cash_left_out = [line['concept'] for line in extension]
            every_cash = [line for line in every_cash if line not in extension]

    def consolidated(line):
        try:
            found = face['_index'].value(line['concept'], (None, day), face['statements']['balance']['members'])
        except ValueError:
            return False
        return found is not None and not (found[2] or {}).get('segment_detail')
    totals = [line for line in every_cash if (line.get('label') or '').startswith('total') and consolidated(line)]
    if totals:
        # The statement's own cash total (American Express: 'Total cash and cash equivalents', its cash, deposits in
        # banks and short-term investment securities): it and not its parts.
        cash = totals[:1]
    else:
        cash = [line for line in every_cash if 'Restricted' not in _local(line['concept'])] or every_cash
    # Its parts are left out by group only where the total heads a group of its own (American Express's cash abstract);
    # a total among the other current assets (Coca-Cola's cash and short-term investments, 13,459, above marketable
    # securities of 3,092 that it does not include) covers the lines right above it that add up to it (_run_totals).
    covered = {line['parent'] for line in totals[:1] if FACE_CASH_FAMILY.search(_local(line['parent'] or ''))}
    investments = [line for line in lines if classified and line['section'] == 'current_assets' and
                   FACE_CURRENT_INVESTMENT.search(_local(line['concept'])) and
                   not FACE_INVESTMENT_EXCLUDE.search(_local(line['concept'])) and line not in cash and
                   line['parent'] not in covered]
    # Investments whose label says they are restricted, retained, pledged or held for a regulatory purpose are not cash or
    # short-term investments, whatever their concept: left out, and named on the figure.
    holdings_left_out = []
    for line in [line for line in investments if RESTRICTED_HOLDING_LABEL.search(line.get('text') or '')]:
        try:
            value, _ = _face_read(face, 'balance', line['concept'], (None, day))
        except ValueError:
            value = None
        if value:
            holdings_left_out.append({'concept': line['concept'], 'label': line.get('text'), 'value': _plain(value)})
        investments.remove(line)
    record = _face_sum(face, 'balance', cash + investments, (None, day), 'cash', FACE_CASH_FAMILY,
                       _cash_standard_line)
    if record['status'] != 'read':
        return record
    if covered:
        inside = sorted({line['concept'] for line in lines if line['parent'] in covered and line not in cash and
                         (FACE_CASH.search(_local(line['concept'])) or FACE_CURRENT_INVESTMENT.search(_local(line['concept'])))})
        if inside:
            record['lines_covered_by_a_total'] = sorted(set(record.get('lines_covered_by_a_total', [])) | set(inside))
    if not any(item['concept'] in {line['concept'] for line in cash} for item in record['lines']):
        return {'status': 'gap', 'value': None, 'filing': face['accession'], 'date': day,
                'reason': (f'The balance sheet of {face["accession"]} presents no cash line with a value on {day}' +
                           (f' (lines named for cash: {", ".join(line["concept"] for line in every_cash)})' if every_cash else '') +
                           ': cash is not read as zero.')}
    record['classified'] = classified
    if cash_left_out:
        record['cash_lines_left_out'] = cash_left_out
    if holdings_left_out:
        record['restricted_holdings_left_out'] = holdings_left_out
        record['restricted_holdings_basis'] = (
            'These current-asset lines are labelled as restricted, retained, pledged or required to be held (' +
            '; '.join(f'{item["label"]!r} {item["value"]:,}' for item in holdings_left_out) + '): not cash or short-term '
            'investments, so they are not added.')
    # A cash or investment line in the figure whose own label says restricted, retained or pledged, with no separate line
    # to leave out: the parts cannot be seen, so the figure carries it and the line warns.
    labelled = {line['concept']: line.get('text') or '' for line in lines}
    inside = [item['concept'] for item in record['lines'] if not item.get('subtracted') and
              RESTRICTED_HOLDING_LABEL.search(labelled.get(item['concept'], ''))]
    if inside:
        record['restricted_parts_in_figure'] = inside
    if any('Restricted' in _local(item['concept']) for item in record['lines']):
        # The one cash line includes restricted cash (GE: 'Cash, cash equivalents and restricted cash'); the restricted
        # part the notes tag on the date is taken out, as cash that cannot settle claims.
        index = face['_index']
        for concept in ('us-gaap:RestrictedCashCurrent', 'us-gaap:RestrictedCashAndCashEquivalentsCurrent',
                        'us-gaap:RestrictedCash', 'us-gaap:RestrictedCashAndCashEquivalentsAtCarryingValue'):
            found = index.plain.get((concept, (None, day)))
            if found and found[0] and Decimal(str(found[0])) < Decimal(str(record['value'])):
                record['lines'] = record['lines'] + [{'concept': concept, 'value': -_plain(found[0]), 'subtracted': True,
                                                      'within_another_line': True}]
                record['value'] = _plain(Decimal(str(record['value'])) - found[0])
                record['note'] = (f'Restricted cash ({concept} {_plain(found[0]):,}, from the notes) is taken out of the '
                                  'presented cash line, which includes it.')
                break
    if matched_by_value:
        record['cash_line_basis'] = (f'{matched_by_value} is the cash line: its value equals the cash the filing tags on '
                                     'the date.')
    if not classified:
        record['note'] = ('The balance sheet is unclassified (no current assets total): its securities are not short-term '
                          'investments, and only cash lines are read.')
    return record


FACE_NONCONTROLLING = re.compile(r'^(?:MinorityInterest|RedeemableNoncontrollingInterest\w*|TemporaryEquity\w*Noncontrolling\w*|'
                                 r'\w*NoncontrollingInterest\w*(?:Amount|Value|Equity))$')
NONCONTROLLING_LABEL = re.compile(r'noncontrolling|non-controlling|minorit(?:y|ies)\b|redeemable preferred units|'
                                  r'preferred (?:units|interests?) (?:of|in) (?:a )?subsidiar', re.I)
NONCONTROLLING_NOT = re.compile(r'Shares|PerShare|Dividend|Distribution|Income|Loss|Ownership|Percent|Units?Outstanding')
# A temporary-equity line that is the registrant's own common stock (a SPAC's 'Class A common stock subject to possible
# redemption', tagged RedeemableNoncontrollingInterestEquityCommonCarryingAmount): a concept's name does not make it a
# noncontrolling interest where the label says it is the filer's own stock and never says noncontrolling or minority.
OWN_STOCK_LABEL = re.compile(r'\b(?:common|ordinary|capital) (?:stock|shares)\b|\bclass [a-z]\b.{0,30}\bshares\b|subject to (?:possible )?redemption',
                             re.I)


def own_stock_line(line):
    text = line.get('text') or ''
    return bool(OWN_STOCK_LABEL.search(text) and not NONCONTROLLING_LABEL.search(text))


def face_noncontrolling(face, day):
    """Noncontrolling interests on ``day``: equity and temporary-equity lines of the subsidiaries' outside holders, by
    concept or label (Altice USA's redeemable preferred units of a subsidiary, 528m in temporary equity), never a zero by
    absence: no line and nothing tagged is zero with its basis, a tagged amount the statement does not present is a gap."""
    if not _has_values(face, day):
        return {'status': 'gap', 'value': None, 'filing': face.get('accession'), 'date': day,
                'reason': f'The balance sheet of {face.get("accession")} has no values on {day}.'}
    lines = [line for line in _balance_lines(face) if not NONCONTROLLING_NOT.search(_local(line['concept'])) and
             not own_stock_line(line) and
             (FACE_NONCONTROLLING.search(_local(line['concept'])) or
              (NONCONTROLLING_LABEL.search(line.get('text') or '') and line['section'] in ('equity', 'liabilities') and
               not re.search(r'^(?:StockholdersEquity|LiabilitiesAndStockholdersEquity|Liabilities)', _local(line['concept'])) and
               not re.search(r'total (?:equity|liabilities)', line.get('text') or '', re.I)))]
    record = _face_sum(face, 'balance', lines, (None, day), 'noncontrolling interests')
    if record['status'] != 'read':
        return record
    if not record['lines']:
        tagged = _tagged_elsewhere(face, day, re.compile(r'^MinorityInterest$|^RedeemableNoncontrollingInterestEquityCarryingAmount$'))
        index = face['_index']
        plain = [(concept, value, None) for concept, value in tagged if (concept, (None, day)) in index.plain]
        if not plain and len(tagged) == 1:
            # One fact only, on one member of one axis that is not another entity's (Cisco's 365m of noncontrolling
            # interests in consolidated venture funds, 2026-10-24, on srt:ConsolidatedEntitiesAxis): that fact is the
            # filing's whole noncontrolling interest.
            cells = index.dimensioned.get((tagged[0][0], (None, day))) or {}
            if len(cells) == 1:
                (dims, (value, _)), = cells.items()
                if len(dims) == 1 and _local(next(iter(dims))[0]) != 'LegalEntityAxis' and value:
                    plain = [(tagged[0][0], value, _local(next(iter(dims))[1]))]
        if plain and len(plain) == len(tagged):
            # Presented inside another line and tagged in a note: the tagged amount, with where it was read.
            total = sum((Decimal(str(value)) for _, value, _ in plain), Decimal(0))
            return dict(record, value=_plain(total), lines=[], tagged_not_presented=[
                {'concept': concept, 'value': _plain(value), **({'member': member} if member else {})}
                for concept, value, member in plain],
                basis=('The balance sheet presents no noncontrolling-interest line; the filing tags ' +
                       ', '.join(f'{concept} {_plain(value):,}' + (f' (on {member})' if member else '')
                                 for concept, value, member in plain) +
                       ' on the date in its notes, and that amount is used.'))
        if tagged:
            return {'status': 'gap', 'value': None, 'filing': face['accession'], 'date': day,
                    'reason': (f'The balance sheet presents no noncontrolling-interest line with a value on {day}, but the '
                               'filing tags ' + ', '.join(f'{concept} {_plain(value):,}' for concept, value in tagged[:3]) +
                               ': noncontrolling interests are not read as zero.')}
        record['zero_basis'] = 'No noncontrolling-interest line is presented on the date and none is tagged on it.'
    return record


def face_temporary_claims(face, day, counted=()):
    """Lines with a value that the balance sheet presents after its total liabilities and before its equity section
    (temporary equity), other than the ``counted`` concepts already read as debt, preferred stock or noncontrolling
    interests: claims ahead of common equity whatever their concept or label (Optimum's 528m of redeemable preferred
    units of a subsidiary, tagged us-gaap:SharesSubjectToMandatoryRedemptionSettlementTermsMaximumAmount at
    2026-09-30). Returns {'status', 'value', 'lines'}; with no total liabilities line the section cannot be told and the
    status is 'unknown'."""
    lines = _balance_lines(face)
    start = next((index for index, line in enumerate(lines) if line['concept'] == 'us-gaap:Liabilities'), None)
    if start is None:
        return {'status': 'unknown', 'value': None, 'lines': [],
                'reason': 'The balance sheet presents no total liabilities line, so temporary equity cannot be told apart.'}
    found = []
    for line in lines[start + 1:]:
        if line['section'] == 'equity' or FACE_EQUITY_LINE.match(_local(line['concept'])):
            break
        if line['concept'] in counted or re.search(r'Commitments|Contingenc', _local(line['concept'])):
            continue
        try:
            value, _ = _face_read(face, 'balance', line['concept'], (None, day))
        except ValueError:
            continue
        if value:
            found.append({'concept': line['concept'], 'text': line.get('text'), 'value': _plain(value)})
    total = sum((Decimal(str(item['value'])) for item in found), Decimal(0))
    return {'status': 'read', 'value': _plain(total), 'lines': found}


def _preferred_class_tagged(face, day):
    """Whether the filing tags temporary equity on ``day`` by a class of preferred stock (Reddit's convertible preferred
    series before its IPO): temporary equity that is preferred stock, not a convertible note's equity component."""
    for (concept, period), cells in face['_index'].dimensioned.items():
        if period != (None, day) or not _local(concept).startswith('TemporaryEquity'):
            continue
        for dims, (value, _) in cells.items():
            if value and any('ClassOfStock' in axis and 'Preferred' in _local(member) for axis, member in dims) and \
                    not any(_local(axis) == 'LegalEntityAxis' for axis, _ in dims):
                return True
    return False


PREFERRED_LABEL = re.compile(r'\bpreferred\b|\bpreference (?:shares|stock)\b', re.I)
PREFERRED_LABEL_NOT = re.compile(r'\bcommon\b|dividends?|treasury|noncontrolling|non-controlling|subsidiar', re.I)
PREFERRED_LABEL_CONCEPT_NOT = re.compile(r'^(?:CommonStock|RetainedEarnings|TreasuryStock|AccumulatedOtherComprehensive|'
                                         r'StockholdersEquity|MinorityInterest|LiabilitiesAndStockholdersEquity)')


def _preferred_by_label(line):
    """An equity line the filer labels preferred though its concept is not a preferred-stock value (PNC's 'Capital
    surplus - preferred stock', us-gaap:AdditionalPaidInCapitalPreferredStock)."""
    text = line.get('text') or ''
    local = _local(line['concept'])
    if local.startswith('TemporaryEquity') and re.match(r'(?i)^\s*redeemable preferred (?:stock|shares)\b', text) and \
            not PREFERRED_LABEL_NOT.search(text) and not re.search(r'Shares|Dividend|PerShare|ParOr|Authorized', local):
        # A temporary-equity line the filer labels redeemable preferred stock (News Corp's 20m in 2013, tagged
        # us-gaap:TemporaryEquityRedemptionValue), whichever section the presentation tree puts it in.
        return True
    return (line['section'] == 'equity' and bool(PREFERRED_LABEL.search(text)) and not PREFERRED_LABEL_NOT.search(text) and
            not PREFERRED_LABEL_CONCEPT_NOT.search(local) and not FACE_PREFERRED_EXCLUDE.search(local))


def face_preferred(face, day, evidence=None):
    """Preferred stock on ``day``: the larger of the carrying amount the balance sheet presents and the liquidation preference."""
    lines = [line for line in _balance_lines(face) if ((line['section'] == 'equity' and FACE_PREFERRED.search(_local(line['concept']))
                                                         or FACE_TEMPORARY_PREFERRED.search(_local(line['concept']))) and
                                                        not FACE_PREFERRED_EXCLUDE.search(_local(line['concept'])))
             or _preferred_by_label(line)]
    temporary = [line for line in _balance_lines(face) if line['concept'] == 'us-gaap:TemporaryEquityCarryingAmountAttributableToParent'
                 and line not in lines]
    if temporary:
        # Redeemable preferred stock presented as temporary equity attributable to the parent (Kraft Heinz's 9% preferred,
        # $8,320m in 2014-2015; Reddit's convertible preferred series before its IPO), beside any preferred line of the
        # equity section, where the filing shows the temporary equity is preferred stock. Otherwise it is a convertible
        # note's equity component or a redeemable noncontrolling interest, not preferred stock.
        evidence = evidence or _tagged_elsewhere(face, day, re.compile(r'^PreferredStock(?:Value|SharesOutstanding|'
                                                                       r'LiquidationPreferenceValue)$')) or \
            _preferred_class_tagged(face, day)
        if evidence:
            lines = lines + temporary
    carrying = _face_sum(face, 'balance', lines, (None, day), 'preferred stock')
    preference = None
    for kind in ('balance_parenthetical', 'balance', 'equity', 'equity_parenthetical'):
        if kind in face.get('statements', {}) and 'us-gaap:PreferredStockLiquidationPreferenceValue' in _face_concepts(face, kind):
            try:
                preference, _ = _face_read(face, kind, 'us-gaap:PreferredStockLiquidationPreferenceValue', (None, day))
            except ValueError:
                preference = None
            if preference is not None:
                break
    if carrying['status'] != 'read':
        return carrying
    record = dict(carrying, carrying_value=carrying['value'])
    if preference is None:
        preference, how = _instance_preference(face, day)
        if preference is not None:
            record['liquidation_preference_basis'] = f'The filing\'s instance tags it on the date ({how}), outside the statements.'
    if not record['lines']:
        tagged = _tagged_elsewhere(face, day, re.compile(r'^(?:PreferredStock(?:Value|ValueOutstanding|IncludingAdditionalPaidInCapital\w*|'
                                                         r'LiquidationPreferenceValue)|\w*RedeemablePreferredStock\w*Value)$'))
        if tagged:
            return {'status': 'gap', 'value': None, 'filing': face['accession'], 'date': day,
                    'reason': (f'The balance sheet of {face["accession"]} presents no preferred stock line with a value on {day}, '
                               'but the filing tags ' + ', '.join(f'{concept} {_plain(value):,}' for concept, value in tagged[:3]) +
                               ': preferred stock is not read as zero.')}
        record['zero_basis'] = ('No preferred stock line is presented on the date and the filing tags no preferred balance '
                                'on it: the filing reports none.')
    if preference is not None:
        record['liquidation_preference'] = _plain(preference)
        if Decimal(str(preference)) > Decimal(str(carrying['value'])):
            record['value'] = _plain(preference)
            record['basis'] = ('The aggregate liquidation preference the statements present, above the carrying amount '
                               '(par value, the proceeds sitting in paid-in capital): the claim ahead of common equity.')
    return record


SHARE_CONCEPTS = {'outstanding': 'us-gaap:CommonStockSharesOutstanding', 'issued': 'us-gaap:CommonStockSharesIssued',
                  'treasury': ('us-gaap:TreasuryStockShares', 'us-gaap:TreasuryStockCommonShares'),
                  'trust': ('us-gaap:CommonStockSharesHeldInEmployeeTrustShares',)}


PREFERRED_CLASS = re.compile(r'Preferred|Preference', re.I)
# A treasury count tagged under an extension name (Lindsay's lnn:TreasuryStockShare on its parenthetical).
EXTENSION_TREASURY = re.compile(r'^TreasuryStock\w*Shares?$|^TreasuryShares\w*$|^SharesHeldInTreasury\w*$')


SHARE_NUMBER = re.compile(r'(?<![\d,.])\d{1,3}(?:,\d{3}){2,}(?![\d,])')


def _label_precise(face, value, decimals):
    """(count, label) where a share count tagged rounded (decimals below zero) is given to the unit in a face line's
    label (AT&T tags 583 million treasury shares and labels its treasury stock line '583,246,242 at December 31, 2025
    and 444,853,148 at December 31, 2024, at cost'), else None. The label's number must round to the tagged count."""
    if decimals is None or decimals >= 0 or not value:
        return None
    half = Decimal(10) ** (-decimals) / 2
    hits = {}
    for kind in ('balance', 'balance_parenthetical', 'equity'):
        for line in ((face.get('statements') or {}).get(kind) or {}).get('lines', []):
            for text in SHARE_NUMBER.findall(line.get('text') or ''):
                number = Decimal(text.replace(',', ''))
                if number != Decimal(str(value)) and abs(number - Decimal(str(value))) <= half:
                    hits.setdefault(number, line.get('text'))
    return next(iter(hits.items())) if len(hits) == 1 else None


def _common_class(member, labels):
    """Whether a class-of-stock member is a class of common stock: not a preferred series by its name or its label
    (AT&T tags CommonStockSharesOutstanding of 0 on its Series A, B and C preferred members)."""
    return not PREFERRED_CLASS.search(_local(member)) and not PREFERRED_CLASS.search((labels or {}).get(member) or '')


def face_share_parts(face, day):
    """{'outstanding'|'issued'|'treasury'|'trust': (concept, value, statement)} as the balance sheet, its parenthetical or
    the equity statement present them on ``day``. Counts presented only by class of stock are not added up (Visa's
    class A, B and C shares convert at different rates); such a part is left out. Only classes of common stock count:
    a preferred series on the class axis, or a count under the preferred equity component, is not a common share."""
    found = {}
    jev_agreements = []
    standard = {'outstanding': 'shares_outstanding', 'issued': 'shares_issued', 'treasury': 'treasury_shares'}
    for kind in ('balance_parenthetical', 'balance', 'equity', 'equity_parenthetical'):
        concepts = _face_concepts(face, kind) or set()
        labels = ((face.get('statements') or {}).get(kind) or {}).get('member_labels') or {}
        for name, keys in SHARE_CONCEPTS.items():
            keys = keys if isinstance(keys, tuple) else (keys,)
            if name == 'treasury':
                keys = keys + tuple(sorted(concept for concept in concepts if concept.startswith('ext:') and
                                           EXTENSION_TREASURY.search(_local(concept))))
            for key in keys:
                if name in found or key not in concepts:
                    continue
                try:
                    value, members = _face_read(face, kind, key, (None, day))
                except ValueError:
                    value, members = None, None
                    # The undimensioned fact is below the classes the statement presents (Simon tags its 8,000 class B
                    # shares without a member, beside 297,725,698 class A): the classes are the count.
                    cells = face['_index'].dimensioned.get((key, (None, day))) or {}
                    statement = (face.get('statements') or {}).get(kind) or {}
                    try:
                        split = face['_index']._members(key, cells, statement.get('members')) if cells else None
                    except ValueError:
                        split = None
                    if split and split[2].get('kind') == 'partition' and 'ClassOfStock' in (split[2].get('axis') or ''):
                        value, members = split[0], split[2]
                if value is not None and not members:
                    presented = next((line for line in ((face.get('statements') or {}).get(kind) or {}).get('lines', [])
                                      if line['concept'] == key), None)
                    check = _jev_line_check([presented], standard.get(name)) if presented and name in standard else None
                    if check and check['status'] == 'disagreement':
                        detail = check['line']
                        return {'_jev_gap': (f'The share row {detail["concept"]} has two high-confidence readings that '
                                             f'disagree ({detail["reason"]}); the share count is not carried.'),
                                '_jev_check': check}
                    if check:
                        jev_agreements.extend(check['lines'])
                    decimals = (face['_index'].plain.get((key, (None, day))) or (None, None, None))[2]
                    precise = _label_precise(face, value, decimals)
                    if precise is not None:
                        found.setdefault('_label_precision', {})[name] = {'tagged': _plain(value), 'decimals': decimals,
                                                                          'label': precise[1], 'value': _plain(precise[0])}
                        value = precise[0]
                    found[name] = (key, value, kind)
                elif value is not None and re.search(r'ClassOfStock', members.get('axis') or ''):
                    presented = next((line for line in ((face.get('statements') or {}).get(kind) or {}).get('lines', [])
                                      if line['concept'] == key), None)
                    check = _jev_line_check([presented], standard.get(name)) if presented and name in standard else None
                    if check and check['status'] == 'disagreement':
                        detail = check['line']
                        return {'_jev_gap': (f'The share row {detail["concept"]} has two high-confidence readings that '
                                             f'disagree ({detail["reason"]}); the share count is not carried.'),
                                '_jev_check': check}
                    if check:
                        jev_agreements.extend(check['lines'])
                    if any(PREFERRED_CLASS.search(_local(member)) for member in (members.get('with') or {}).values()):
                        continue
                    common = {member: amount for member, amount in members['members'].items() if _common_class(member, labels)}
                    if not common:
                        continue
                    members = dict(members, members=common)
                    value = sum((Decimal(str(amount)) for amount in common.values()), Decimal(0))
                    found.setdefault('_by_class_' + name, (key, value, members, kind))
                    if name == 'outstanding':
                        found.setdefault('_by_class', (key, members))
    if jev_agreements:
        found['_jev_check'] = {'status': 'agree', 'lines': jev_agreements}
    for kind in ('balance', 'balance_parenthetical'):
        for line in ((face.get('statements') or {}).get(kind) or {}).get('lines', []):
            if NET_OF_TREASURY.search(line.get('text') or '') and re.search(r'outstanding|issued', line.get('text') or '', re.I):
                found['_net_of_treasury'] = line['text']
    return found


# A common stock line whose label says the count it gives is already net of the treasury shares (Caesars: 'issued and
# outstanding, net of treasury shares').
NET_OF_TREASURY = re.compile(r'\bnet of (?:the )?(?:\d[\d,]* )?treasury|\bexcluding (?:the )?treasury|\bexclusive of (?:the )?treasury', re.I)

EPS_CONCEPTS = ('us-gaap:EarningsPerShareBasic', 'us-gaap:EarningsPerShareDiluted', 'us-gaap:EarningsPerShareBasicAndDiluted')


def class_earnings_per_share(face, day):
    """{class member: earnings per share} the filing tags by class of stock for a period ending on ``day``, or {}."""
    found = {}
    for (concept, period), cells in (face or {}).get('_index').dimensioned.items() if face and face.get('_index') else ():
        if concept not in EPS_CONCEPTS or period[1] != day or period[0] is None:
            continue
        for dims, (value, _) in cells.items():
            if len(dims) == 1 and re.search(r'ClassOfStock', next(iter(dims))[0]):
                found.setdefault((concept, period), {})[next(iter(dims))[1]] = value
    if not found:
        return {}
    # The longest period's basic figure where there is one.
    key = max(found, key=lambda item: (_days(item[1][0], item[1][1]) or 0, item[0] == EPS_CONCEPTS[0]))
    return found[key]


def face_shares(face, day, references=None):
    """Common shares outstanding on ``day`` from the face statements (see share_count), or None."""
    return share_count(face_share_parts(face, day), face['accession'], references)


def _nearest(value, references):
    distances = [abs(float(value) / float(ref['value']) - 1) for ref in (references or {}).values() if ref and ref.get('value')]
    return min(distances) if distances else None


def _ambiguous_treasury(tag, net, references):
    """A message where the references cannot tell whether a count holds its treasury shares: the nearest reference is
    rounded more coarsely than the two candidates differ (a weighted count to the million does not separate 214,671,754 from
    214,308,738), else None."""
    nearest = None
    for ref in (references or {}).values():
        if ref and ref.get('value'):
            distance = min(abs(Decimal(str(tag)) - Decimal(str(ref['value']))), abs(Decimal(str(net)) - Decimal(str(ref['value']))))
            if nearest is None or distance < nearest[0]:
                nearest = (distance, Decimal(str(ref['value'])))
    if nearest and abs(Decimal(str(tag)) - Decimal(str(net))) <= _half_unit(nearest[1]) * 2:
        return (f'The count with the treasury shares ({_plain(tag):,}) and without ({_plain(net):,}) differ by '
                f'{_plain(abs(Decimal(str(tag)) - Decimal(str(net)))):,}, no more than the rounding of the nearest reference '
                f'({_plain(nearest[1]):,}): the references cannot tell which the balance sheet means.')
    return None


def _same_count(a, b):
    """Whether two share parts are the same count, within the rounding of the coarser (Occidental tags 895,116,000
    outstanding, in thousands, beside 895,115,637 issued)."""
    x, y = Decimal(str(a[1])), Decimal(str(b[1]))
    if x == y:
        return True
    unit = Decimal(10) ** min(max(_trailing_zeros(x), _trailing_zeros(y)), 6)
    return unit > 1 and abs(x - y) < unit


# A count derived by subtraction from parts whose own rounding is larger than this share of the result is not a count to
# the precision a valuation needs (Disney tags 1,900 million issued, rounded to 0.1 billion, and 47 million treasury:
# 1,853 million, against the 1,812 million its equity statement presents).
SHARE_DERIVATION_PRECISION = .005
SPLIT_FACTORS = tuple(Decimal(n) for n in (2, 3, 4, 5, 6, 7, 8, 10, 15, 20, 25, 30, 40, 50, 100))


def _half_unit(value, decimals=None):
    """Half the unit a count is rounded to: from the tag's ``decimals`` where known (-8: 0.1 billion), else from the
    zeros the value ends in, to at most a million (a count given to the unit has 0.5 of rounding)."""
    if decimals is not None:
        return Decimal(10) ** (-int(decimals)) / 2 if int(decimals) < 0 else Decimal('0.5')
    digits = Decimal(str(value)).quantize(Decimal(1)) if value is not None else Decimal(0)
    unit = Decimal(10) ** min(_trailing_zeros(digits), 6)
    return unit / 2 if unit > 1 else Decimal('0.5')


def equity_statement_shares(face, day):
    """The common shares outstanding on ``day`` that the equity statement presents (the ending count of its common stock
    column: us-gaap:CommonStockSharesOutstanding or SharesOutstanding on StatementEquityComponentsAxis, CommonStockMember),
    {'concept', 'value', 'half_unit', 'filing', 'statement'}, or None. Counts presented by class are not read."""
    statement = ((face or {}).get('statements') or {}).get('equity')
    index = (face or {}).get('_index')
    if not statement or index is None:
        return None
    concepts = {line['concept'] for line in statement['lines']}
    for concept in ('us-gaap:CommonStockSharesOutstanding', 'us-gaap:SharesOutstanding'):
        if concept not in concepts:
            continue
        cells = index.dimensioned.get((concept, (None, day))) or {}
        common = [value for dims, (value, unit) in cells.items() if unit == 'shares' and len(dims) == 1 and
                  _local(next(iter(dims))[0]) == 'StatementEquityComponentsAxis' and _local(next(iter(dims))[1]) == 'CommonStockMember']
        if len(common) == 1 and common[0]:
            value = Decimal(str(common[0]))
            return {'concept': concept, 'value': value, 'half_unit': _half_unit(value), 'filing': face.get('accession'),
                    'statement': statement['title']}
    return None


def _ratio_words(count, references):
    """'cover count 1,785,288,846 (0.98 of the count)' for each reference: the figures themselves, never 'agree'."""
    parts = []
    for name, ref in (references or {}).items():
        if ref and ref.get('value') and count:
            parts.append(f'{name.replace("_", " ")} {float(ref["value"]):,.0f} ({float(ref["value"]) / float(count):.3f} of the count)')
    return ', '.join(parts)


def share_count(found, filing=None, references=None, rounding=None, statement=None):
    """share_count's base reading (see _share_count_base), then the independent checks on it.

    ``rounding`` is {part name: half the unit its count is rounded to}; ``statement`` is the equity statement's ending
    count (``equity_statement_shares``). A count derived from parts the filing rounds more coarsely than
    SHARE_DERIVATION_PRECISION of the result is not carried as derived: the equity statement's count is (where it lies
    within the parts' rounding of the derivation), else the cover count, stated as a different date's, else a gap. Where
    the equity statement's count and the carried one differ by more than their roundings explain, the check fails and
    no count is carried.
    """
    base = _share_count_base(found, filing, references, rounding)
    if base is None:
        return None
    not_applicable = None
    issued_part = found.get('issued')
    if statement and issued_part:
        half_issued = (rounding or {}).get('issued', _half_unit(issued_part[1]))
        if half_issued <= Decimal(str(issued_part[1])) * Decimal(str(SHARE_DERIVATION_PRECISION)) and \
                abs(statement['value'] - Decimal(str(issued_part[1]))) <= half_issued + statement['half_unit']:
            # The statement's common stock column holds the issued count (AT&T's equity statement shows 7,621 million shares
            # beside 583 million in treasury; Salesforce's 1,009 million beside 28 million): it says nothing of the
            # outstanding count.
            not_applicable = dict(_statement_note(statement, statement['value']), outcome='not_applicable: the column presents the '
                                  'issued count, which the filing rounds no coarser than the statement does')
            statement = None
    coarse = base.pop('coarse', None)
    used = base.pop('used', ())
    if base.get('status') == 'gap' and not coarse:
        return base
    if coarse:
        net, half_net = coarse['net'], coarse['half_unit']
        if statement:
            ours = statement['value']
            if abs(net - ours) <= half_net + statement['half_unit']:
                return dict(base, value=_plain(ours), status='read', equity_statement=dict(
                    _statement_note(statement, ours, base_value=net), outcome='passed'), basis=(
                    f'Shares outstanding as the equity statement presents them ({_plain(ours):,}, {statement["concept"]} on the '
                    f'common stock column): the balance sheet\'s outstanding tag equals the issued count ({_plain(coarse["issued"]):,}), '
                    f'which is rounded to {_plain(coarse["issued_half_unit"] * 2):,} shares, so issued less treasury ({_plain(net):,}, '
                    f'{_plain(coarse["treasury"]):,} treasury shares) is not a count to better than +/-{_plain(half_net):,}; '
                    f'the equity statement\'s count lies within that rounding of it.'))
            return dict(base, value=None, status='gap', equity_statement=dict(
                _statement_note(statement, ours, base_value=net), outcome='failed'), reason=(
                f'Issued less treasury shares ({_plain(net):,}) and the equity statement\'s ending count ({_plain(ours):,}) differ by '
                f'{_plain(abs(net - ours)):,}, more than the rounding of the issued count (+/-{_plain(half_net):,}) and of the '
                f'statement\'s count (+/-{_plain(statement["half_unit"]):,}) explain: the share check fails and no count is carried.'))
        cover = (references or {}).get('cover')
        if cover and cover.get('value') and abs(Decimal(str(cover['value'])) - net) <= half_net + net * Decimal(str(SHARE_BRACKET_MARGIN)):
            return dict(base, value=_plain(Decimal(str(cover['value']))), status='cover_count', basis=(
                f'The cover count ({_plain(Decimal(str(cover["value"]))):,}' + (f' on {cover["date"]}' if cover.get('date') else '') +
                f'), a later date than the balance sheet\'s, not the balance-sheet-date count: the balance sheet tags {_plain(coarse["issued"]):,} '
                f'issued shares, rounded to {_plain(coarse["issued_half_unit"] * 2):,}, so issued less treasury ({_plain(net):,}) cannot be given '
                f'to better than +/-{_plain(half_net):,}, and no equity statement count is presented.'), source_date=(cover or {}).get('date'))
        return dict(base, value=None, status='gap', reason=(
            f'The issued count ({_plain(coarse["issued"]):,}) is rounded to {_plain(coarse["issued_half_unit"] * 2):,} shares, so issued less treasury '
            f'({_plain(net):,}) is not a count to the precision a valuation needs; no equity statement count is presented and '
            'no cover count is tied to it: the share count is a gap.'))
    if statement and base.get('value') is not None:
        ours = statement['value']
        half = sum((rounding or {}).get(name, _half_unit(found[name][1])) for name in used if name in found) or Decimal('0.5')
        carried = Decimal(str(base['value']))
        material = carried * Decimal('0.001')   # a difference this small is not one a valuation can see
        if abs(carried - ours) <= half + statement['half_unit'] + material:
            note = dict(_statement_note(statement, ours, base_value=carried), outcome='passed')
            if half > ours * Decimal(str(SHARE_DERIVATION_PRECISION)) and half > statement['half_unit']:
                # The balance sheet's count is rounded coarser than a valuation needs; the equity statement's is the exact one.
                return dict(base, value=_plain(ours), status='read', equity_statement=note, basis=(
                    f'Shares outstanding as the equity statement presents them ({_plain(ours):,}, {statement["concept"]} on the common '
                    f'stock column): the balance sheet\'s count ({_plain(carried):,}) carries a rounding of +/-{_plain(half):,} shares '
                    '(its parts are tagged to that precision), and the statement\'s count lies within it.'))
            return dict(base, equity_statement=note)
        for factor in SPLIT_FACTORS:
            if abs(carried * factor / ours - 1) <= Decimal('0.02') or abs(carried / factor / ours - 1) <= Decimal('0.02'):
                # The statement's count is on another split's basis than the carried one (Intuitive's 38.8 million before
                # its 3-for-1 split, 116.4 million after): no check of the count.
                return dict(base, equity_statement=dict(_statement_note(statement, ours, base_value=carried), outcome=(
                    f'not_applicable: the statement\'s count is on another stock split basis (a factor of {factor})')))
        near_carried, near_statement = _nearest(carried, references), _nearest(ours, references)
        if near_carried is not None and near_statement is not None and near_statement >= near_carried:
            # The statement's column is farther from the cover count and the weighted shares than the balance sheet's count:
            # it is not a year-end outstanding count (a filer's issued count, tagged as outstanding), and no check.
            return dict(base, equity_statement=dict(_statement_note(statement, ours, base_value=carried), outcome=(
                f'not_applicable: the statement\'s count is {near_statement:.1%} from the nearest of the cover count and weighted '
                f'shares, the balance sheet\'s {near_carried:.1%}')))
        return dict(base, value=None, status='gap', equity_statement=dict(
            _statement_note(statement, ours, base_value=carried), outcome='failed'), reason=(
            f'The count read from the balance sheet ({_plain(carried):,}; {base.get("basis", "")}) and the equity statement\'s ending '
            f'count ({_plain(ours):,}) differ by {_plain(abs(carried - ours)):,}, more than their roundings (+/-{_plain(half):,}, '
            f'+/-{_plain(statement["half_unit"]):,}) explain, and the statement\'s count is not farther from the cover count and '
            'weighted shares: the share check fails and no count is carried.'))
    return dict(base, equity_statement=not_applicable) if not_applicable and base.get('value') is not None else base


def _statement_note(statement, ours, base_value=None):
    return {'concept': statement['concept'], 'value': _plain(ours), 'filing': statement.get('filing'),
            'statement': statement.get('statement'),
            **({'ratio_to_balance_sheet_count': round(float(ours) / float(base_value), 4)} if base_value else {})}


def _share_count_base(found, filing=None, references=None, rounding=None):
    """{'value', 'status', 'basis', 'parts'} from {'outstanding'|'issued'|'treasury'|'trust': (concept, value, where)}, or None.

    Where the outstanding tag equals the issued shares and treasury shares are
    presented, the tag is either issued shares (Boeing tags 1,012,261,159 as both,
    with 227,562,887 in treasury and 762m diluted shares in 2025: outstanding is
    issued less treasury) or outstanding shares tagged as issued too (Netflix,
    whose 427,757,100 'issued and outstanding' already leave its treasury shares
    out). The cover count and the year's weighted shares (``references``) decide;
    without them the count is a gap.
    """
    if found.get('_jev_gap'):
        return {'value': None, 'status': 'gap', 'reason': found['_jev_gap'],
                **({'filing': filing} if filing else {}), 'jev_check': found.get('_jev_check')}
    jev_check = found.get('_jev_check')
    net_label = found.get('_net_of_treasury')
    found = {name: item for name, item in found.items() if not name.startswith('_')}
    outstanding, issued, treasury = (found.get(name) for name in ('outstanding', 'issued', 'treasury'))
    parts = {name: {'concept': item[0], 'value': _plain(item[1])} for name, item in found.items()}
    base = {'parts': parts, **({'filing': filing} if filing else {}),
            **({'jev_check': jev_check} if jev_check else {})}
    if net_label and outstanding and treasury and treasury[1] > 0 and (not issued or _same_count(outstanding, issued)):
        # The balance sheet's own label says the count is net of the treasury shares: the tag is the outstanding count, and
        # the treasury shares are not taken off it again.
        return dict(base, value=_plain(outstanding[1]), status='read', used=('outstanding',), basis=(
            f'Shares outstanding as tagged: the balance sheet\'s label says the count is net of treasury shares ({net_label!r}), so the '
            f'{_plain(treasury[1]):,} treasury shares tagged on the date are not subtracted from it.'))
    if outstanding and issued and treasury and treasury[1] > 0 and _same_count(outstanding, issued):
        tag, net = outstanding[1], issued[1] - treasury[1]
        near_tag, near_net = _nearest(tag, references), _nearest(net, references)
        rounding = rounding or {}
        half_net = rounding.get('issued', _half_unit(issued[1])) + rounding.get('treasury', _half_unit(treasury[1]))
        if half_net > abs(net) * Decimal(str(SHARE_DERIVATION_PRECISION)):
            return dict(base, value=None, status='gap', coarse={
                'net': Decimal(str(net)), 'half_unit': half_net, 'issued': Decimal(str(issued[1])),
                'treasury': Decimal(str(treasury[1])), 'issued_half_unit': rounding.get('issued', _half_unit(issued[1]))},
            reason='The issued count is rounded too coarsely to derive a count.')
        if near_tag is None:
            return dict(base, value=None, status='gap', reason=(
                f'The outstanding tag equals the issued shares ({_plain(tag):,}) while {_plain(treasury[1]):,} treasury shares '
                'are presented, and no cover count or weighted share count tells whether the tag includes them.'))
        base = dict(base, **({'ambiguous_treasury': _ambiguous_treasury(tag, net, references)}
                             if _ambiguous_treasury(tag, net, references) else {}))
        if near_net < near_tag:
            return dict(base, value=_plain(net), status='derived', used=('issued', 'treasury'), basis=(
                'Issued less treasury shares: the outstanding tag equals the issued shares although '
                f'{_plain(treasury[1]):,} shares are held in treasury; the count is nearer the cover count and weighted '
                f'shares ({_ratio_words(net, references)}) than the tag is ({_ratio_words(tag, references)}).'))
        return dict(base, value=_plain(tag), status='read', used=('outstanding',), basis=(
            'Shares outstanding as tagged: the tag equals issued shares, but it is nearer the cover count and weighted '
            f'shares ({_ratio_words(tag, references)}) than issued less treasury is ({_ratio_words(net, references)}), so '
            'the treasury shares are already left out.'))
    if outstanding and treasury and treasury[1] > 0 and not issued and references:
        # The outstanding tag holds the treasury shares, with no issued count tagged (Occidental 2011-2015 tags 891,360,091
        # 'outstanding' beside 127,681,335 in treasury; the cover of 2016-01-31 is 763,845,316): the cover count and
        # weighted shares decide, as where the tag equals the issued count.
        tag, net = outstanding[1], outstanding[1] - treasury[1]
        near_tag, near_net = _nearest(tag, references), _nearest(net, references)
        if near_net is not None and near_net < near_tag and near_tag > SHARE_CHECK and near_net <= SHARE_BRACKET_MARGIN:
            return dict(base, value=_plain(net), status='derived', used=('outstanding', 'treasury'), basis=(
                f'Shares outstanding as tagged less the {_plain(treasury[1]):,} treasury shares tagged on the date: the tag '
                f'holds them (no issued count is tagged); the count is nearer the cover count and weighted shares '
                f'({_ratio_words(net, references)}) than the tag is ({_ratio_words(tag, references)}).'))
    if outstanding:
        return dict(base, value=_plain(outstanding[1]), status='read', used=('outstanding',), basis='Shares outstanding as presented.')
    if issued and treasury:
        return dict(base, value=_plain(issued[1] - treasury[1]), status='derived', used=('issued', 'treasury'),
                    basis='Issued less treasury shares.')
    if issued and not treasury:
        return dict(base, value=_plain(issued[1]), status='derived', used=('issued',),
                    basis='Issued shares; no treasury shares are presented.')
    return None


def _safe_read(face, kind, concept, day):
    try:
        return _face_read(face, kind, concept, (None, day))[0]
    except ValueError:
        return None


def face_equity(face, day, kind='balance'):
    """Equity attributable to the parent on ``day`` as one statement presents it (the balance sheet, or the equity
    statement's balance rows): StockholdersEquity, else the total less noncontrolling interests."""
    statement = ((face or {}).get('statements') or {}).get(kind)
    if not statement:
        return None
    lines = {line['concept']: line for line in statement['lines']}
    base = {'filing': face['accession'], 'filed': face.get('filed'), 'statement': statement['title'], 'statement_kind': kind}
    for concept in ('us-gaap:StockholdersEquity',):
        if concept in lines:
            value = _safe_read(face, kind, concept, day)
            if value is not None:
                return dict(base, status='read', value=_plain(value), lines=[{'concept': concept, 'value': _plain(value)}])
    total_key = 'us-gaap:StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest'
    if total_key in lines:
        total = _safe_read(face, kind, total_key, day)
        if total is not None:
            minority = _safe_read(face, kind, 'us-gaap:MinorityInterest', day) if 'us-gaap:MinorityInterest' in lines else None
            parts = [{'concept': total_key, 'value': _plain(total)}] + (
                [{'concept': 'us-gaap:MinorityInterest', 'value': _plain(minority)}] if minority is not None else [])
            return dict(base, status='derived', value=_plain(total - (minority or 0)), lines=parts,
                        basis=('Total equity less noncontrolling interests' if minority is not None else
                               'Total equity; the balance sheet presents no noncontrolling interest'))
    return None


def equity_statement_parent(face, day, kind='equity'):
    """Equity attributable to the parent on ``day`` as the equity statement presents it, or None.

    The statement's balance rows: StockholdersEquity; else the total including
    noncontrolling interests in the parent's column (StatementEquityComponentsAxis
    ParentMember); else that total less the noncontrolling interests' column. A
    total with no column for the parent or the noncontrolling interests is not read.
    """
    if kind != 'equity':
        return face_equity(face, day, kind)
    statement = ((face or {}).get('statements') or {}).get('equity')
    if not statement:
        return None
    concepts = {line['concept'] for line in statement['lines']}
    base = {'filing': face['accession'], 'filed': face.get('filed'), 'statement': statement['title'], 'statement_kind': 'equity'}
    index = face['_index']
    period = (None, day)
    if 'us-gaap:StockholdersEquity' in concepts and (('us-gaap:StockholdersEquity', period) in index.plain):
        value = index.plain[('us-gaap:StockholdersEquity', period)][0]
        return dict(base, status='read', value=_plain(value), lines=[{'concept': 'us-gaap:StockholdersEquity', 'value': _plain(value)}])
    total_key = 'us-gaap:StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest'
    if total_key not in concepts:
        return None
    cells = index.dimensioned.get((total_key, period)) or {}
    by_member = {next(iter(dims))[1]: value for dims, (value, _) in cells.items()
                 if len(dims) == 1 and 'EquityComponents' in next(iter(dims))[0]}
    parent = next((value for member, value in by_member.items() if _local(member) == 'ParentMember'), None)
    if parent is not None:
        return dict(base, status='read', value=_plain(parent), lines=[{'concept': total_key, 'value': _plain(parent),
                                                                        'members': {'axis': 'us-gaap:StatementEquityComponentsAxis',
                                                                                    'members': {'us-gaap:ParentMember': _plain(parent)}}}])
    total = (index.plain.get((total_key, period)) or (None,))[0]
    minority = next((value for member, value in by_member.items() if _local(member) == 'NoncontrollingInterestMember'), None)
    columns = sum(by_member.values(), Decimal(0)) if len(by_member) >= 3 else None
    if total is not None and columns and ((total < 0) != (columns < 0) or abs(total) < abs(columns) / 10):
        # A total its own columns contradict is a mis-tagged row: Allstate's FY2023 10-K tags its 2020 closing total as
        # -298 (the accounting-change adjustment, -21 - 277) while the columns on that date add to about 30,208.
        return None
    if total is not None and minority is not None:
        return dict(base, status='derived', value=_plain(total - minority), basis='Total equity less the noncontrolling interests\' column',
                    lines=[{'concept': total_key, 'value': _plain(total)},
                           {'concept': total_key, 'value': -_plain(minority), 'subtracted': True,
                            'members': {'axis': 'us-gaap:StatementEquityComponentsAxis',
                                        'members': {'us-gaap:NoncontrollingInterestMember': _plain(minority)}}}])
    return None


def _instance_preference(face, day):
    """(value, how) of the aggregate liquidation preference the filing's instance tags on ``day``, or (None, None):
    the undimensioned fact, else the sum over classes of preferred stock (Boeing tags its $5,750m preference only on
    its convertible preferred class, in a note)."""
    index = face['_index']
    key = ('us-gaap:PreferredStockLiquidationPreferenceValue', (None, day))
    if key in index.plain:
        return index.plain[key][0], 'tagged'
    cells = index.dimensioned.get(key) or {}
    by_class = {}
    for dims, (value, unit) in cells.items():
        if len(dims) == 1 and re.search(r'ClassOfStock', next(iter(dims))[0]):
            by_class[next(iter(dims))[1]] = value
    if by_class and len(by_class) == len(cells):
        return sum(by_class.values()), 'tagged by class of stock (' + ', '.join(_local(member) for member in sorted(by_class)) + ')'
    # Shares outstanding by class times the liquidation preference per share of each class (AT&T's Series A, B and C:
    # 48,000, 20,000 and 70,000 shares at $25,000 a share for A and C), where every class with shares has its price.
    shares = _class_cells(index, 'us-gaap:PreferredStockSharesOutstanding', day)
    prices = _class_cells(index, 'us-gaap:PreferredStockLiquidationPreference', day)
    if shares and all(member in prices for member, count in shares.items() if count):
        total = sum((Decimal(str(count)) * Decimal(str(prices[member])) for member, count in shares.items() if count), Decimal(0))
        if total > 0:
            return total, ('shares outstanding by class times the liquidation preference per share (' +
                           ', '.join(f'{_local(member)} {_plain(count):,} x {_plain(prices[member]):,}'
                                     for member, count in sorted(shares.items()) if count) + ')')
    return None, None


def _class_preference_gap(face, day):
    """Why the claim cannot be built from the classes outstanding on ``day``, or None: a class with shares whose
    preference per share is in another currency (AT&T's Series B, EUR 100,000 a share) or not tagged."""
    index = (face or {}).get('_index')
    if index is None:
        return None
    shares = _class_cells(index, 'us-gaap:PreferredStockSharesOutstanding', day)
    if not shares or 'all' in shares:
        return None
    prices = _class_cells(index, 'us-gaap:PreferredStockLiquidationPreference', day)
    other = {}
    for (name, period), cells in index.dimensioned.items():
        if name == 'us-gaap:PreferredStockLiquidationPreference' and period[1] == day:
            for dims, (value, unit) in cells.items():
                if len(dims) == 1 and unit != 'USD/shares':
                    other[next(iter(dims))[1]] = unit
    missing = [member for member, count in shares.items() if count and member not in prices]
    if not missing or not prices:
        return None
    return ('the preference per share of ' + ', '.join(f'{_local(member)} ({other[member]})' if member in other else _local(member)
                                                        for member in sorted(missing)) +
            (' is in another currency' if any(member in other for member in missing) else ' is not tagged') +
            ', so the classes outstanding do not give the claim in dollars.')


def _class_cells(index, concept, day):
    """{class member: value} of one concept tagged by class of stock on ``day`` (instant, or any period ending on it)."""
    want = 'shares' if concept.endswith('SharesOutstanding') else 'USD/shares'
    out = {}
    for (name, period), cells in index.dimensioned.items():
        if name != concept or period[1] != day:
            continue
        for dims, (value, unit) in cells.items():
            # A preference per share in another currency (AT&T's Series B at EUR 100,000 a share) is not added to dollars.
            if len(dims) == 1 and 'ClassOfStock' in next(iter(dims))[0] and unit == want:
                out.setdefault(next(iter(dims))[1], value)
    if not out:
        for (name, period), item in index.plain.items():
            if name == concept and period[1] == day and item[1] == want:
                out['all'] = item[0]
                break
    return out


# A date is a column of the balance sheet where this share of the busiest column's lines have a value on it. A date the
# equity statement's opening balance or the cash flow statement's closing cash reaches (CSX's FY2024 10-K: 18 of the 34
# lines on 2022-12-31 beside 34 on each presented year) is not a column: a balance read there is not the balance sheet's.
FACE_COLUMN_SHARE = .75


def face_dates(face):
    """The dates the balance sheet presents: those on which at least three quarters of its busiest column's lines have a value.

    A total-assets fact on an older date (the segment note's three years of assets), the equity statement's opening
    balances or the cash flow statement's closing cash do not make that date a column of the balance sheet.
    """
    if '_dates' in face:
        return face['_dates']
    statement = (face.get('statements') or {}).get('balance')
    index = face.get('_index')
    dates = set()
    if statement and index:
        concepts = {line['concept'] for line in statement['lines']}
        counts = Counter(period[1] for concept, period in index.plain if concept in concepts and period[0] is None)
        if counts:
            top = max(counts.values())
            dates = {day for day, count in counts.items() if count >= max(3, top * FACE_COLUMN_SHARE)}
    face['_dates'] = dates
    return dates


def _has_values(face, day):
    """Whether the instance holds any undimensioned value of a balance-sheet line on ``day``: a statement read without
    them (an instance that carries only the cover) presents nothing, and nothing on it is zero."""
    statement = ((face or {}).get('statements') or {}).get('balance')
    index = (face or {}).get('_index')
    if not statement or index is None:
        return False
    return day in face_dates(face) or any(index.tagged(line['concept'], (None, day)) for line in statement['lines'])


def face_has_period(face, day):
    """Whether the filing's balance sheet presents ``day`` as one of its columns."""
    return day in face_dates(face)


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
    # Apple tags no deferred tax total from fiscal 2023, only its federal, state and foreign parts: their sum, as
    # evidence_tables reads it for the run's own history, so the two give one cash tax rate and one ROIC.
    ('deferred_tax_expense', 'duration', 'money', tuple(roic.DURATIONS['deferred_tax_expense']) + tuple(dict.fromkeys(
        concept for parts in evidence_tables.DEFERRED_TAX_PARTS for concept in parts)), 'deferred_tax'),
    ('net_income_including_noncontrolling', 'duration', 'money', ('ProfitLoss',), 'first'),
    ('net_income', 'duration', 'money', NET_INCOME + NET_INCOME_FALLBACK, 'net_income'),
    ('diluted_eps_numerator', 'duration', 'money', ('NetIncomeLossAvailableToCommonStockholdersDiluted',), 'first'),
    ('preferred_dividends', 'duration', 'money', PREFERRED_DIVIDENDS, 'first'),
    # A loss-making filer reports one weighted count, basic and diluted (Alnylam: WeightedAverageNumberOfShareOutstanding
    # BasicAndDiluted, 100,590,000 for 2018).
    ('diluted_shares', 'duration', 'shares', tuple(evidence_tables.DURATIONS['diluted_shares']) +
     ('WeightedAverageNumberOfShareOutstandingBasicAndDiluted',), 'first'),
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
    ('preferred_stock_liquidation_preference', 'instant', 'money', ('PreferredStockLiquidationPreferenceValue',), 'first'),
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
NOTE_TOTAL_SHARE = Decimal('0.9')


def filing_period_ends(gaap, as_of=None):
    """{accession: the latest period end the filing reports}, from its income and balance-sheet totals."""
    ends = {}
    for concept in CALENDAR_CONCEPTS + ('Assets', 'Liabilities', 'StockholdersEquity'):
        for _, row in _rows(gaap, concept, as_of=as_of):
            if row['end'] > ends.get(row['accn'], ''):
                ends[row['accn']] = row['end']
    return ends


def _readings(gaap, concepts, rule, unit_kind, currency, period, as_of, report_ends=None, allowed=None, rejected=None):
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
    interest is reported. A revenue total below a narrower revenue concept of the
    same filing and period is a note amount, not the total (Procter & Gamble's
    fiscal 2014 10-K tags us-gaap:Revenues of $28,400m for fiscal 2012 beside net
    sales of $82,006m). ``allowed`` maps an accession to the concepts its own income
    statement presents (face statements): there a concept the statement does not
    present is not read, and each filing left with none is added to ``rejected``.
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
    for accession, found in list(by_filing.items()):
        if allowed is not None and accession in allowed:
            presented = {name: item for name, item in found.items() if name in allowed[accession] or (
                rule == 'net_income' and name == 'NetIncomeLossAttributableToNoncontrollingInterest')}
            if not presented or (rule == 'net_income' and not set(presented) & {'NetIncomeLoss', 'ProfitLoss'}):
                if rejected is not None:
                    rejected.append({'accession': accession, 'filed': next(iter(found.values()))[1]['filed'],
                                     'form': next(iter(found.values()))[1]['form'],
                                     'tagged': {('us-gaap:' + name): _plain(value) for name, (value, _) in found.items()}})
                continue
            found = presented
        if rule == 'revenue':
            narrower = [value for name, (value, _) in found.items() if name not in REVENUE_TOTALS]
            # More than a tenth below: a total can sit slightly under one component where another is
            # negative (hedging losses in revenue), never at a third of it.
            notes = [name for name in REVENUE_TOTALS if name in found and narrower and
                     found[name][0] < NOTE_TOTAL_SHARE * max(narrower)]
            if notes and len(notes) < len(found):
                found = {name: item for name, item in found.items() if name not in notes}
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
        elif rule == 'deferred_tax':
            total = next((name for name in roic.DURATIONS['deferred_tax_expense'] if name in found), None)
            if total is None:
                parts = next((group for group in evidence_tables.DEFERRED_TAX_PARTS if all(name in found for name in group)), None)
                if parts is None:
                    continue
                row = found[parts[0]][1]
                readings.append({'value': sum(found[name][0] for name in parts),
                                 'concept': ' + '.join('us-gaap:' + name for name in parts),
                                 'accession': accession, 'filed': row['filed'], 'form': row['form'],
                                 'derived_from': [{'concept': 'us-gaap:' + name, 'value': _plain(found[name][0])} for name in parts],
                                 'derived': ('DeferredIncomeTaxExpenseBenefit not tagged: the sum of its parts, as '
                                             'evidence_tables reads it')})
                continue
            concept = total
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
                if ('Revenues' in found and 'RevenuesNetOfInterestExpense' in found and
                        found['Revenues'][0] != found['RevenuesNetOfInterestExpense'][0]):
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


def simple_ratio(factor):
    """The simple split ratio (n-for-1, 1-for-n, n-for-m with m up to 4) within 0.5% of ``factor``, or None."""
    if not factor or factor <= 0:
        return None
    snapped = snap_split(factor)
    return snapped if snapped != factor or any(
        abs(factor - numerator / denominator) < 1e-12 or abs(factor - denominator / numerator) < 1e-12
        for denominator in (1, 2, 3, 4) for numerator in range(1, 201)) else None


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


# The ratios a stock split is declared at: n-for-1 and 1-for-n up to 50, and the fractional ones (3-for-2, 5-for-4, 4-for-3,
# 5-for-3, 5-for-2), alone or two together between two filings (two 5-for-4 splits are a 1.5625 restatement).
_SPLIT_BASE = tuple(float(n) for n in range(2, 51)) + (1.5, 1.25, 4 / 3, 5 / 3, 2.5)
_SPLIT_PAIR = (2.0, 3.0, 4.0, 5.0, 10.0, 1.5, 1.25, 4 / 3, 5 / 3, 2.5)
SPLIT_RATIOS = tuple(sorted(set(_SPLIT_BASE) | {a * b for a in _SPLIT_PAIR for b in _SPLIT_PAIR}))
# A split multiplies every share count by its ratio to the rounding of the counts: a recast by a merger's exchange ratio
# or a recapitalization does not (AAL's 1.9922 is not 2).
SPLIT_EXACT = .0025


def exact_split_ratio(factor, old=None, new=None):
    """The stock-split ratio ``factor`` is (or its inverse) within 0.25%, else None, as a factor of the same direction. Given
    the two counts, the rounding of the later one counts too: 79,000 shown for 1,578,814 under a 1-for-20 split. A recast by a
    ratio that is not one of a split's (0.0930, 2.85, 1.9922) is a restatement."""
    if not factor or factor <= 0:
        return None
    tolerance = SPLIT_EXACT
    for ratio in SPLIT_RATIOS:
        for candidate in (ratio, 1 / ratio):
            if abs(factor / candidate - 1) <= tolerance:
                return candidate
            if old is not None and new is not None and \
                    abs(Decimal(str(new)) - Decimal(str(old)) * Decimal(str(candidate))) <= _half_unit(new) and abs(factor / candidate - 1) <= .02:
                return candidate
    return None


def _restatement_pairs(gaap, as_of=None):
    """[(earlier filing date, later filing date, factor)] of the share restatements at split-sized multiples (from 1.2 up)."""
    found = []
    for concept in evidence_tables.SPLIT_SHARE_CONCEPTS:
        found.extend(evidence_tables._vintage_pairs(gaap, concept, as_of, minimum=1.2))
    return found


def recast_events(gaap, as_of=None):
    """[(filing date, factor)] of the share restatements that are not stock splits: a merger's exchange ratio, a
    recapitalization (SiriusXM's recast of 2024, 0.093; Paramount's reverse-merger recasts). Share counts filed before one
    are on another basis than the filings after it."""
    groups = defaultdict(list)
    for _, filed, factor, old, new, (start, end) in _restatement_pairs(gaap, as_of):
        # Only a restated annual figure or a balance (not a quarter's weighted shares alone: Tyson's 10-Qs of 2024 show a prior-year
        # quarter at 0.80 of the first report, a class's count, while its annual figures stand) says the basis of the annual lines changed.
        if exact_split_ratio(factor, old, new) is None and (start is None or _annual(start, end)):
            groups[filed].append(factor)
    found = [(filed, round(sorted(factors)[len(factors) // 2], 4)) for filed, factors in sorted(groups.items())]
    # One recast shows in several filings (the 10-Q, then the 10-K): the first of a run is the basis change.
    starts = []
    for filed, factor in found:
        if not starts or _days(starts[-1][0], filed) is None or _days(starts[-1][0], filed) > 400:
            starts.append((filed, factor))
    return starts


def _split_events(gaap, as_of=None):
    """[(first filing date on the new basis, factor)] for each stock split, oldest first, factors the split's own ratio.

    Each pair of successive reports of one period that differ by a split's ratio (to the rounding) puts a split between the two
    filings. Pairs of one ratio are covered by as few splits as will do, each dated at the first filing that shows the new
    basis, so two splits of one ratio months apart (five-for-four, twice a year) stay two: a period presented in every filing
    (the year-end share count) dates a split to the adjacent filings, and a period shown once a year (weighted shares)
    only confirms a split an earlier date already holds. A pair at a product of two ratios (1.5625) is explained by the splits
    inside it, else it stands as one event."""
    single, compound = defaultdict(list), []
    for earlier, filed, factor, old, new, _ in _restatement_pairs(gaap, as_of):
        ratio = exact_split_ratio(factor, old, new)
        if ratio is None:
            continue
        if any(abs(ratio / base - 1) < 1e-9 or abs(ratio * base - 1) < 1e-9 for base in _SPLIT_BASE):
            single[round(ratio, 6)].append((earlier, filed))
        else:
            compound.append((earlier, filed, ratio))
    events = []
    for ratio, pairs in single.items():
        points = []
        for earlier, filed in sorted(pairs, key=lambda pair: (pair[1], pair[0])):
            if not any(earlier < point <= filed for point in points):
                points.append(filed)
        events.extend((point, ratio) for point in points)
    for earlier, filed, ratio in compound:
        inside = 1.0
        for point, split in events:
            if earlier < point <= filed:
                inside *= split
        if abs(inside / ratio - 1) > SPLIT_EXACT:
            events.append((filed, ratio))
    return sorted(events)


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
            # of 4,130,162 thousand and 10 million of 10,443 thousand; 1,000 is not a rounding of 970. It is a rounding
            # only where the fine reading rounds to it (half a unit) or the coarse one truncates it: 2,165,204 thousand
            # rounds to 2,165 million, so 2,166 million is a later reading, not a rounding of it.
            # A filer that truncates shows the coarser figure below the fine one (ITW's 2,030,634 thousand shown as 2,030
            # million), within a unit.
            truncated = abs(coarse) < abs(fine) and abs(coarse - fine) < unit
            if (abs(coarse - fine) <= unit / 2 or truncated) and unit < abs(coarse):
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


# Lines the face statements' own readers choose the statement for (an equity statement's opening balance, restated, is a
# presentation of equity); every other instant line is read only from a filing whose balance sheet presents the date.
STATEMENT_PRESENTED_LINES = frozenset({'equity', 'equity_including_noncontrolling', 'noncontrolling_interest', 'preferred_stock',
                                       'preferred_stock_liquidation_preference', 'shares_outstanding'})


def _balance_concepts(faces):
    """Every concept some read filing's balance sheet presents as a line."""
    out = set()
    for face in faces.values():
        out |= _face_concepts(face, 'balance') or set()
    return out


def _presented_readings(readings, faces, day):
    """(readings kept, readings left out, whether no filing read presents the date): a reading of a balance-sheet concept from a filing whose own balance sheet does
    not present ``day`` as a column is not a balance-sheet figure for the date, though the filing tags it there (the
    closing cash of a cash flow statement, restated for a discontinued business: Carrier's 3,298m for 2022-12-31 against
    the 3,520m of the 10-K whose balance sheet presents it). A concept the filing's balance sheet does not present as a
    line (a note's) is kept, and a filing whose statements were not read."""
    kept, left = [], []
    if not any(face_has_period(face, day) for face in faces.values() if 'balance' in (face.get('statements') or {})):
        # No filing read presents the date as a balance-sheet column (the first years of the history: the earliest
        # 10-K's balance sheet starts a year later): nothing to prefer, so the readings stand, flagged.
        return readings, [], True
    for reading in readings:
        face = faces.get(reading['accession'])
        concepts = _face_concepts(face, 'balance') if face and 'balance' in (face.get('statements') or {}) else None
        if concepts and not face_has_period(face, day) and any(
                concept in concepts for concept in reading['concept'].split(' + ')):
            left.append(reading)
        else:
            kept.append(reading)
    return kept, left, False


def annual_record(payload, *, cik, calendar, as_of=None, predecessors=(), issuer=None, faces=None):
    """Annual lines by fiscal year from the company-facts record (see the module docstring).

    ``predecessors`` is ``[(cik, payload)]`` for registrants the issuer
    succeeded; their filings count as earlier filings of the same history.
    ``issuer`` is ``issuer_kind``'s result (read from the record when not given):
    a bank's or insurer's operating income is not carried. ``faces`` maps an
    accession to its ``face_statements``: revenue, operating income and net income
    are read only under concepts the filing's own income statement presents, and
    the balance-sheet headline lines (total debt, cash and current investments,
    equity, preferred stock, shares outstanding) are taken from and tied to the
    balance sheet's lines; each such value says how (``face_check``).
    """
    as_of = validate_as_of(as_of)
    records = [(cik, ((payload or {}).get('facts') or {}).get('us-gaap') or {})]
    records += [(other, ((data or {}).get('facts') or {}).get('us-gaap') or {}) for other, data in predecessors]
    gaap = records[0][1]
    currency = _currency(gaap, as_of)
    issuer = issuer or issuer_kind(gaap, None, as_of)
    splits = sorted({event for _, facts in records for event in _split_events(facts, as_of)})
    report_ends = {id(facts): filing_period_ends(facts, as_of) for _, facts in records}
    faces = {accession: face for accession, face in (faces or {}).items() if face.get('status') == 'read'}
    income_concepts = {accession: {_local(concept) for concept in (_face_concepts(face, 'income') or ()) if
                                   concept.startswith('us-gaap:')} for accession, face in faces.items()
                       if _face_concepts(face, 'income')}
    for concepts in income_concepts.values():
        if 'NetIncomeLossAvailableToCommonStockholdersBasic' in concepts and not concepts & {'NetIncomeLoss', 'ProfitLoss'}:
            # Target presents 'Net earnings' as net income available to common stockholders: the statement's net income.
            concepts.update({'NetIncomeLoss', 'ProfitLoss'})
    lines, restatements, gaps = {}, [], []
    all_readings = {}
    by_year = issuer_by_year(gaap, issuer, calendar, as_of, faces)
    for name, kind, unit_kind, concepts, rule in ANNUAL_LINES:
        concepts = tuple(concepts)
        line = {'kind': kind, 'unit': {'money': currency, 'shares': 'shares', 'per_share': currency + '/shares',
                                       'pure': 'pure'}[unit_kind],
                'concepts': ['us-gaap:' + concept for concept in concepts], 'values': {}, 'sources': {}, 'gap_reasons': {}}
        guarded = name in FACE_INCOME_LINES and bool(income_concepts)
        for entry in calendar:
            period = (entry['start'], entry['end']) if kind == 'duration' else (None, entry['end'])
            rejected = []
            readings = sorted((dict(reading, cik=owner) for owner, facts in records
                               for reading in _readings(facts, concepts, rule, unit_kind, currency, period, as_of,
                                                        report_ends[id(facts)], income_concepts if guarded else None,
                                                        rejected)),
                              key=lambda item: (item['filed'], item['accession']))
            year = str(entry['fiscal_year'])
            unpresented, nowhere = [], False
            if kind == 'instant' and faces and name not in STATEMENT_PRESENTED_LINES:
                readings, unpresented, nowhere = _presented_readings(readings, faces, entry['end'])
                if unpresented and not readings:
                    line['gap_reasons'][year] = (
                        'The only readings of this balance figure on the date come from filings whose balance sheet does not '
                        'present it as a column (the figure there is an opening balance in the equity statement or a closing '
                        'balance in the cash flow statement, on a restated basis): ' + '; '.join(
                            f'{_plain(item["value"]):,} in {item["accession"]}' for item in unpresented) + '. A balance figure is carried only from a balance sheet that presents the date.')
            if guarded and rejected and (not readings or max(item['filed'] for item in rejected) > readings[-1]['filed']):
                newest = max(rejected, key=lambda item: item['filed'])
                tagged = ', '.join(f'{concept} {value:,}' for concept, value in newest['tagged'].items())
                note = (f'The income statement of filing {newest["accession"]} (filed {newest["filed"]}) does not present '
                        f'{" or ".join("us-gaap:" + concept for concept in FACE_INCOME_LINES[name])}; what it tags ({tagged}) '
                        'is a note or segment figure, not the statement line.')
                if not readings:
                    line['gap_reasons'][year] = note + ' No filing\'s income statement presents the line for this year.'
                    line.setdefault('face_rejected', {})[year] = newest
                    # The tagged figure stays visible beside the gap, as a not-carried value with its filings.
                    ordered = sorted(rejected, key=lambda item: (item['filed'], item['accession']))
                    tagged = [(item, next((item['tagged'][key] for key in ('us-gaap:' + name for name in concepts)
                                           if key in item['tagged']), None)) for item in ordered]
                    tagged = [(item, value) for item, value in tagged if value is not None]
                    if tagged:
                        last, value = tagged[-1]
                        source = {'concept': next(key for key in ('us-gaap:' + name for name in concepts) if key in last['tagged']),
                                  'accession': last['accession'], 'form': last.get('form'), 'filed': last['filed'],
                                  'filing_url': filing_index_url(cik, last['accession'])}
                        year_issuer = by_year.get(year) or issuer
                        line.setdefault('not_carried', {})[year] = {
                            'value': value, 'source': source,
                            'status': 'not_meaningful' if year_issuer.get('financial') and name == 'operating_income' else 'not_on_face',
                            'reason': (financial_reason(year_issuer) + ' ' if year_issuer.get('financial') and name == 'operating_income'
                                       else '') + note}
                        gaps.append({'line': name, 'fiscal_year': entry['fiscal_year'],
                                     'reason': line['not_carried'][year]['reason']})
                        if len({value for _, value in tagged}) > 1:
                            first_item, first_value = tagged[0]
                            restatements.append({
                                'line': name, 'fiscal_year': entry['fiscal_year'], 'kind': 'restatement', 'not_carried': True,
                                'first_reported': {'value': first_value, 'accession': first_item['accession'],
                                                   'filed': first_item['filed']},
                                'latest': {'value': value, 'accession': last['accession'], 'filed': last['filed']},
                                'value_used': None, 'difference': _plain(Decimal(str(value)) - Decimal(str(first_value))),
                                'concept_changed': False,
                                'versions': [{'value': item_value, 'accession': item['accession'], 'filed': item['filed']}
                                             for item, item_value in tagged]})
                    continue
                line.setdefault('face_rejected', {})[year] = dict(newest, note=note)
            if not readings:
                continue
            all_readings[(name, year)] = readings
            chosen, distinct, kinds, change = select_reading(readings, unit_kind, splits)
            latest = readings[-1]
            line['values'][year] = _plain(chosen['value'])
            line['sources'][year] = _source(cik, chosen)
            if nowhere and chosen['concept'].split(' + ')[0] in _balance_concepts(faces):
                line['sources'][year]['no_balance_sheet_presents_the_date'] = True
                _warn(line, year, 'unpresented_balance', (
                    f'No filing read presents {entry["end"]} as a balance-sheet column, so the figure ({_plain(chosen["value"]):,}, '
                    f'{chosen["concept"]}, {chosen["accession"]}) could not be checked against a balance sheet; it may be an opening '
                    'or closing balance from the equity or cash flow statement of a later filing.'))
            if unpresented:
                line['sources'][year]['unpresented_readings_left_out'] = [
                    {'value': _plain(item['value']), 'accession': item['accession'], 'filed': item['filed'],
                     'reason': 'the filing\'s balance sheet does not present the date as a column'} for item in unpresented]
            if guarded:
                face = faces.get(chosen['accession'])
                line['sources'][year]['face_check'] = (
                    {'status': 'on_face', 'statement': face['statements']['income']['title'], 'filing': chosen['accession']}
                    if face and 'income' in face['statements'] else
                    {'status': 'unchecked', 'reason': 'The face statements of the filing supplying this value were not read.'})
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
        if name in SHARE_LINES:
            # Each year as its own filing reported it: years before a split are on the older basis.
            line['values_basis'] = ('as reported: each year on the share basis of the filing that supplies it; '
                                    'values_split_adjusted puts every year on the latest basis')
            line.setdefault('values_split_adjusted', dict(line['values']))
        lines[name] = line
    _face_revenue(lines, calendar, faces, gaps, cik)
    _check_revenue(lines, calendar, faces, by_year, gaps, cik)
    _check_net_income(lines, calendar, faces, gaps, cik)
    _face_pretax(lines, calendar, faces, gaps, cik)
    _check_income_lines(lines, calendar, faces, gaps, cik)
    _check_restatements(lines, restatements, all_readings, splits, gaps)
    _derive(lines, calendar)
    _face_diluted_shares(lines, calendar, faces, cik)
    _check_eps_identity(lines, calendar, gaps)
    _check_operating_income(lines, calendar, by_year, gaps)
    _apply_jev_annual_checks(lines, calendar, faces, gaps)
    face_checks = _face_balance(lines, calendar, faces, records[0][1], as_of, currency,
                                ((payload or {}).get('facts') or {}).get('dei') or {}, splits, cik, issuer)
    _check_totals(lines, calendar, faces)
    _check_debt(lines, calendar, faces)
    _check_basis_mix(lines, calendar, faces, restatements)
    _check_recast_dates(lines, calendar, faces)
    _check_share_basis(lines, calendar, sorted({event for _, facts in records for event in recast_events(facts, as_of)}))
    annual_breaks = _annual_breaks(lines, calendar, all_readings, splits)
    for name, kind, unit_kind, concepts, rule in ANNUAL_LINES + DERIVED_LINES:
        for entry in calendar:
            year = str(entry['fiscal_year'])
            line = lines[name]
            if year in line['values'] or year in line.get('not_carried', {}):
                continue
            if line.get('gap_reasons', {}).get(year):
                reason = line['gap_reasons'][year]
            elif rule == 'derived':
                reason = f'Derived line: its inputs are not reported ({line["basis"]}).'
            else:
                reason = _line_gap_reason(name, kind, concepts, gaap, currency, entry, issuer, as_of)
            gaps.append({'line': name, 'fiscal_year': entry['fiscal_year'], 'reason': reason})
    for line in lines.values():
        line.pop('gap_reasons', None)
    warnings = [{'line': name, 'fiscal_year': int(year), 'invariant': item['invariant'], 'message': item['message']}
                for name, line in lines.items() for year, items in sorted((line.get('warnings') or {}).items(), key=lambda kv: int(kv[0]))
                for item in items]
    return {'currency': currency, 'issuer_kind': issuer, 'issuer_kind_by_year': by_year, 'lines': lines,
            'restatements': restatements, 'invariant_warnings': warnings,
            'splits': [{'first_filed_on_new_basis': filed, 'factor': factor} for filed, factor in splits], 'gaps': gaps,
            'annual_breaks': annual_breaks, 'face_checks': face_checks}


OPERATING_CHECK_LINES = ('revenue', 'operating_income', 'total_costs_and_expenses', 'cost_of_revenue', 'operating_expenses',
                         'gross_profit', 'pretax_income', 'interest_net', 'interest_expense', 'interest_income')
# Income-statement lines read only under a concept the filing's own income statement presents.
FACE_INCOME_LINES = {'revenue': REVENUE_LINE, 'operating_income': ('OperatingIncomeLoss',),
                     'net_income': ('NetIncomeLoss', 'ProfitLoss')}
DERIVED_LINES = (('total_debt', 'instant', 'money', (), 'derived'),
                 ('net_income_to_common', 'duration', 'money', (), 'derived'),
                 ('cash_and_current_investments', 'instant', 'money', (), 'derived'))
# A restatement of revenue by more than this, where no other income line of the same two
# filings moved with it, is a change of tag, not of the business, unless the face confirms it.
IMPLAUSIBLE_RESTATEMENT = .40
TREASURY_SHARES = ('TreasuryStockCommonShares', 'TreasuryStockShares')
# A share count further than this from both the cover count and the year's weighted shares
# is not carried (Boeing's 1,012m issued shares against 785m on the cover and 762m diluted).
SHARE_TIE_TOLERANCE = .15
# A tagged count the cover and weighted shares confirm within this needs no treasury count.
SHARE_CHECK = .03


FACE_REVENUE = re.compile(r'Revenue|Sales$|SalesNet$')
FACE_REVENUE_EXCLUDE = re.compile(r'Cost|Expense|Deferred|Unearned|Receivable|Gain|Loss|Proceeds|Percent|Margin|Allowance|'
                                  r'Reserve|Returns?(?!Net)|Discount|Remaining|Backlog|PerShare|Ratio|Recogni|Excise|Taxes(?!Net)|'
                                  r'Intersegment|Interest(?!AndDividendIncome)|Payable|Liabilit|Asset')


# A total named for revenue and other income ('Total revenues and other', 'Total revenues and other income'), not a revenue
# line that says 'other' (ConocoPhillips' and Murphy's 'Sales and other operating revenues').
FACE_REVENUE_AND_OTHER = re.compile(r'\band other\s*(?:income)?\s*$|\band other income\b', re.I)
# Lines a total of revenue must not hold for an operating company (Regulation S-X Article 5): gains on the sale of
# assets or businesses, derivative results, losses on properties sold (APA's 'Total revenues and other', 12,132 for
# 2022, holds a 1,180 gain on divestitures over its 11,075 of revenue). An insurer's revenue holds its realized
# investment gains (Article 7), and a bank's is its net interest and non-interest income: neither is read this way.
GAIN_CONCEPT = re.compile(r'^(?:GainLoss|GainsLosses|Gain|LossOn|DerivativeGain|DerivativeInstruments|GainOnSale|'
                          r'GainLossOnDerivative|GainLossOnSale|GainLossOnDisposition|DisposalGroup|ImpairmentOf)|'
                          r'(?:GainLoss|LossesNet|GainsNet)$|SoldProperties|Divestiture')
GAIN_LABEL = re.compile(r'\bgains?\b(?! share)|\blosses\b|\(loss\)|\bloss\b|derivative|divest|previously sold|disposal|'
                        r'\bother,?\s+net\b|\bimpairment', re.I)
BANK_NET_INTEREST = ('us-gaap:InterestIncomeExpenseNet',)
BANK_NONINTEREST = ('us-gaap:NoninterestIncome',)
BANK_TOTALS = ('us-gaap:RevenuesNetOfInterestExpense', 'us-gaap:Revenues')


def _income_value(face, concept, period, single=False):
    """One income-statement line's value on ``period``; a line read from one member of an axis the statement presents
    with several (a product's line) only where ``single`` (the caller confirms it is the statement's line)."""
    statement = ((face or {}).get('statements') or {}).get('income') or {}
    if any('DiscontinuedOperation' in _local(line['concept']) for line in statement.get('lines') or ()):
        # The statement shows continuing operations above a discontinued line: a line's figure is the instance's
        # continuing-operations cell where it has one (Yum's 2016 10-K tags the tax of 2015 at 325 on
        # us-gaap:SegmentContinuingOperationsMember and 161 on no member, the total with the discontinued part).
        cells = face['_index'].dimensioned.get((concept, period)) or {}
        for dims, (cell, _) in cells.items():
            if len(dims) == 1 and _local(next(iter(dims))[1]) == 'SegmentContinuingOperationsMember':
                return cell
    try:
        value, members = _face_read(face, 'income', concept, period)
    except ValueError:
        return None
    if value is None or ((members or {}).get('segment_detail') and not single):
        return None
    return value


def _confirmed_single(face, ordered, line, value, period):
    """Whether a revenue line read from one member is the statement's line: with the lines after it, it adds up to the
    next total of its group (APA's us-gaap:Revenues on its oil-and-gas member, 6,491 for 2019, plus derivatives,
    divestiture gains and other, 6,553, is its undimensioned 'Total revenues and other')."""
    group = [other for other in ordered if other['parent'] == line['parent'] and other['position'] > line['position']]
    total = Decimal(str(value))
    for other in group:
        amount = _income_value(face, other['concept'], period)
        is_total = 'total' in str(other.get('label') or '').lower() or str(other.get('text') or '').lower().startswith('total')
        if is_total:
            return amount is not None and abs(Decimal(str(amount)) - total) <= max(Decimal(1), abs(total) * Decimal('0.0005'))
        if amount is None:
            continue
        total += _signed(other) * Decimal(str(amount))
    return False


def income_presents(face, period):
    """Whether the face's income statement presents ``period`` as a column: at least three of its lines have a value for it. One
    stray fact of a statement line on another year's context (Salesforce's 2018 10-K tags 6,667m, its fiscal 2016 revenue, on fiscal
    2013) does not make the filing present that year."""
    statement = ((face or {}).get('statements') or {}).get('income')
    if not statement or not face.get('_index'):
        return False
    found = 0
    for line in statement['lines']:
        if _income_value(face, line['concept'], period) is not None:
            found += 1
            if found >= 3:
                return True
    return False


def _is_gain_line(line):
    return bool(GAIN_CONCEPT.search(_local(line['concept']))) or bool(GAIN_LABEL.search(line.get('text') or ''))


# A line that takes something off a revenue line above it before the statement's revenue total: excise taxes, promotional
# allowances, sales discounts, returns and rebates. Read by concept or label.
REVENUE_DEDUCTION_CONCEPT = re.compile(r'Excise|PromotionalAllowance|SalesReturn|SalesDiscount|SalesAllowance|Rebate|ConsumptionTax|'
                                       r'DiscountsAndAllowances|AssessedTax|SalesAndUseTax|Allowances')
REVENUE_DEDUCTION_LABEL = re.compile(r'\bless\b|\bexcise\b|\ballowances?\b|\bdiscounts?\b|\breturns\b|\brebates?\b|\bsales taxes?\b|'
                                     r'\bconsumption taxes?\b', re.I)


REVENUE_LINE_NOT = re.compile(r'Cost|Expense|Deferred|Unearned|Receivable|Gain|Loss|Proceeds|Percent|Margin|Reserve|Remaining|Backlog|'
                              r'PerShare|Ratio|Recogni|Intersegment|Payable|Liabilit|Asset|Abstract')


def _net_of_deductions(face, ordered, period):
    """The statement's revenue total where it is laid out as a gross revenue line, deductions, and a net line the figures tie
    to (MillerCoors-style 'Sales', 'Excise taxes', 'Net sales'; a casino's 'Gross revenues', 'Less: promotional allowances',
    'Net revenues'): {'value', 'concept', 'lines', 'basis', 'gross_values', 'gross_concept'} for the net line, or None.
    Only where gross less the deductions is the net line to the statement's rounding: a layout that does not tie is not read as
    this shape."""
    first_cost = next((line['position'] for line in ordered if re.search(r'Cost|Expense|GrossProfit|OperatingIncome', _local(line['concept']))),
                      None)
    # A revenue line by concept, whatever deduction its name says it excludes (ext:SalesRevenueGoodsNetExcludingExciseAndSalesTaxes).
    revenue = [line for line in ordered if FACE_REVENUE.search(_local(line['concept'])) and
               not REVENUE_LINE_NOT.search(_local(line['concept']))]
    for net in revenue:
        if first_cost is not None and net['position'] > first_cost:
            break
        before = [line for line in revenue if line['position'] < net['position'] and line['parent'] == net['parent']]
        if not before:
            continue
        gross = before[-1]
        between = [line for line in ordered if gross['position'] < line['position'] < net['position'] and line['parent'] == net['parent']]
        if not between or not all(REVENUE_DEDUCTION_CONCEPT.search(_local(line['concept'])) or
                                  REVENUE_DEDUCTION_LABEL.search(line.get('text') or '') for line in between):
            continue
        amounts = []
        for line in [gross, net] + between:
            value = _income_value(face, line['concept'], period)
            if value is None:
                amounts = None
                break
            amounts.append(Decimal(str(value)))
        if amounts is None:
            continue
        gross_value, net_value, taken = amounts[0], amounts[1], sum((abs(value) for value in amounts[2:]), Decimal(0))
        if net_value >= gross_value or abs(gross_value - taken - net_value) > max(Decimal(1), _half_unit(net_value) * 3,
                                                                                abs(net_value) * Decimal('0.0002')):
            continue
        return {'value': _plain(net_value), 'concept': net['concept'],
                'lines': [{'concept': net['concept'], 'label': net.get('text'), 'value': _plain(net_value)}],
                'basis': (f'The income statement\'s revenue total: the net line {net.get("text")!r}, which is the gross line '
                          f'{gross.get("text")!r} ({_plain(gross_value):,}) less ' +
                          ', '.join(f'{line.get("text")!r}' for line in between) + f' ({_plain(taken):,}).'),
                'gross_values': [_plain(gross_value)], 'gross_concept': gross['concept'], 'refused_totals': []}
    return None


def face_top_line(face, period, issuer=None):
    """The income statement's revenue on ``period`` as the statement itself presents it, or None where it cannot say.

    {'value', 'concept', 'lines', 'basis'}. A bank: its total revenue line where presented, else net interest income
    plus non-interest income. Any other issuer: the statement's revenue total, refusing for an operating company a
    total whose label is revenues 'and other' or whose lines include gains, derivative results or disposals (then the
    revenue lines above them: their total, or the one revenue line). A revenue line may be presented by member (APA
    presents us-gaap:Revenues by product).
    """
    statement = ((face or {}).get('statements') or {}).get('income')
    if not statement:
        return None
    kind = (issuer or {}).get('kind')
    concepts = [line['concept'] for line in statement['lines']]
    if kind == 'bank':
        for concept in BANK_TOTALS:
            if concept in concepts:
                value = _income_value(face, concept, period)
                if value is not None:
                    return {'value': value, 'concept': concept, 'lines': [{'concept': concept, 'value': _plain(value)}],
                            'basis': 'The bank\'s total revenue line on its income statement.'}
        parts = []
        for group in (BANK_NET_INTEREST, BANK_NONINTEREST):
            concept = next((name for name in group if name in concepts), None)
            value = _income_value(face, concept, period) if concept else None
            if value is None:
                return None
            parts.append({'concept': concept, 'value': _plain(value)})
        return {'value': _plain(sum(Decimal(str(part['value'])) for part in parts)),
                'concept': ' + '.join(part['concept'] for part in parts), 'lines': parts,
                'basis': 'Net interest income plus non-interest income, as the bank\'s income statement presents them: its total '
                         'revenue (never its ASC 606 fee revenue alone).'}
    ordered = sorted(statement['lines'], key=lambda line: line['position'])
    revenue = [line for line in ordered if FACE_REVENUE.search(_local(line['concept'])) and
               not FACE_REVENUE_EXCLUDE.search(_local(line['concept']))]
    if not revenue:
        return None
    operating = kind not in FINANCIAL_KINDS
    if operating:
        net = _net_of_deductions(face, ordered, period)
        if net is not None:
            return net
    first = revenue[0]['position']
    last_total, refused = None, []
    for line in revenue:
        text = line.get('text') or ''
        is_total = 'total' in str(line.get('label') or '').lower() or text.lower().startswith('total')
        if not is_total:
            continue
        between = [other for other in ordered if first <= other['position'] < line['position'] and other['parent'] == line['parent']]
        holds_gains = any(_is_gain_line(other) for other in between)
        if operating and (FACE_REVENUE_AND_OTHER.search(text) or holds_gains):
            # Every later total holds them too.
            refused = [{'concept': other['concept'], 'label': other.get('text'), 'position': other['position'],
                        'value': _income_value(face, other['concept'], period)} for other in revenue
                       if other['position'] >= line['position'] and ('total' in str(other.get('label') or '').lower() or
                                                                     str(other.get('text') or '').lower().startswith('total'))]
            break
        last_total = line
    if last_total is not None:
        chosen = [last_total]
        basis = 'The income statement\'s revenue total.'
    else:
        # No total that is revenue alone: the statement's revenue lines in the group before the refused total, gains and
        # 'and other' totals left out (GE 2014: sales of goods, sales of services and GE Capital revenues from services,
        # not its other income or GE Capital's earnings).
        limit = refused[0]['position'] if refused and 'position' in refused[0] else None
        if limit is None and refused:
            limit = next((line['position'] for line in revenue if line['concept'] == refused[0]['concept']), None)
        chosen = [line for line in revenue if (limit is None or line['position'] < limit) and not _is_gain_line(line) and
                  not FACE_REVENUE_AND_OTHER.search(line.get('text') or '') and
                  not ('total' in str(line.get('label') or '').lower() or str(line.get('text') or '').lower().startswith('total'))]
        if not chosen:
            return None
        basis = ('The income statement\'s revenue line' if len(chosen) == 1 else 'The sum of the income statement\'s revenue lines') + \
                (' without the gains and other income its total includes.' if refused else '.')
    values = []
    for line in chosen:
        value = _income_value(face, line['concept'], period)
        if value is None:
            value = _income_value(face, line['concept'], period, single=True)
            if value is None or not _confirmed_single(face, ordered, line, value, period):
                return None
        values.append({'concept': line['concept'], 'label': line.get('text'), 'value': _plain(value)})
    return {'value': _plain(sum(Decimal(str(item['value'])) for item in values)),
            'concept': ' + '.join(item['concept'] for item in values), 'lines': values, 'basis': basis,
            'refused_totals': [{key: value for key, value in item.items() if key != 'position'} for item in refused
                               if item['value'] is not None]}


def _same_figure(a, b):
    """Equal within 0.05%, or the same figure at two roundings (Nvidia's 630,587 thousand and 631 million)."""
    return _close(a, b) or change_kind({'value': a, 'filed': ''}, {'value': b, 'filed': ''}, 'money', []) == 'rounding'


def _check_revenue(lines, calendar, faces, by_year, gaps, cik):
    """Every year's revenue against the latest income statement presenting the year: its top line decides.

    The company-facts reading stands where it equals the statement's top line (``face_check`` 'top_line'); a reading
    the statement contradicts (a bank's ASC 606 fee revenue, a total holding divestiture gains) is replaced by the
    top line, the reading kept beside it; a year no reading supplies takes the top line ('face_only')."""
    line = lines['revenue']
    for entry in calendar:
        year = str(entry['fiscal_year'])
        period = (entry['start'], entry['end'])
        issuer = (by_year or {}).get(year)
        candidates = sorted((face for face in faces.values() if (face.get('statements') or {}).get('income')),
                            key=lambda face: (face.get('filed') or '', face['accession']), reverse=True)
        top, face = None, None
        for face in candidates:
            if not income_presents(face, period):
                continue
            top = face_top_line(face, period, issuer)
            if top is not None:
                break
        if top is None:
            continue
        before = line['values'].get(year)
        source = line['sources'].get(year) or {}
        if before is not None and _same_figure(before, top['value']):
            check = dict(source.get('face_check') or {}, status=(source.get('face_check') or {}).get('status') or 'on_face',
                         top_line={'value': top['value'], 'filing': face['accession'], 'basis': top['basis']})
            source['face_check'] = check
            continue
        if before is not None and (source.get('filed') or '') > (face.get('filed') or '') and source.get('accession') != face['accession']:
            # The reading is from a later filing than the statement found for the period: that filing presents the year under another
            # period (Yum's calendar-year columns after its 2017 change of fiscal year), and restated it. The later reading stands.
            continue
        bank = (issuer or {}).get('kind') == 'bank'
        holds_gains = before is not None and any(_close(before, item['value']) for item in top.get('refused_totals') or [])
        # The reading is the gross line the statement takes deductions from to reach its revenue total: not the revenue.
        gross_line = before is not None and any(_close(before, value) for value in top.get('gross_values') or [])
        on_face = (source.get('face_check') or {}).get('status') == 'on_face'
        # A reading from an earlier filing than the statement whose top line it differs from is the figure that statement
        # restated (Yum's 2014 and 2015 revenue before the spin-off, recast as continuing operations in the next 10-K).
        same_statement = source.get('accession') == face['accession']
        if before is not None and on_face and not bank and not holds_gains and not gross_line and same_statement:
            # The reading is a revenue line the statement itself presents (Philip Morris's revenues including excise taxes
            # beside its net revenues): it stands, and the statement's top line is stated beside it.
            source['face_check'] = dict(source['face_check'], top_line={
                'value': top['value'], 'concept': top['concept'], 'filing': face['accession'], 'basis': top['basis'],
                'note': 'The statement\'s top line differs from this reading, which is another revenue line it presents.'})
            continue
        new = {'concept': top['concept'], 'accession': face['accession'], 'form': face.get('form'), 'filed': face.get('filed'),
               'filing_url': filing_index_url(cik, face['accession']), 'face_lines': top['lines'],
               'face_check': {'status': 'replaced' if before is not None else 'face_only',
                              'statement': face['statements']['income']['title'], 'filing': face['accession'],
                              'basis': top['basis'], **({'companyfacts_reading': before,
                                                        'companyfacts_concept': source.get('concept')} if before is not None else {})}}
        _set(line, year, top['value'], new)
        if year in line.get('not_carried', {}):
            line.setdefault('face_rejected', {})[year] = line['not_carried'].pop(year)
        gaps[:] = [gap for gap in gaps if not (gap.get('line') == 'revenue' and str(gap.get('fiscal_year')) == year)]


NCI_INCOME = re.compile(r'^(?:NetIncomeLossAttributableTo\w*NoncontrollingInterest\w*|'
                        r'IncomeLossFromContinuingOperationsAttributableToNoncontrollingEntity|MinorityInterestInNetIncomeLoss\w*)$')
CONSOLIDATED_INCOME = ('us-gaap:ProfitLoss', 'us-gaap:NetIncomeLossIncludingPortionAttributableToNoncontrollingInterest',
                       'us-gaap:IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest')
AVAILABLE_TO_COMMON = re.compile(r'^NetIncomeLossAvailableToCommonStockholders(?:Basic)?$')
FACE_PREFERRED_DIVIDENDS = re.compile(r'^(?:PreferredStockDividendsIncomeStatementImpact|PreferredStockDividendsAndOtherAdjustments|'
                                      r'DividendsPreferredStock\w*|PreferredStockRedemptionPremium|PreferredStockAccretion\w*)$')


def face_net_income(face, period):
    """Net income attributable to the parent as the income statement presents it on ``period``, or None.

    {'value', 'lines', 'basis'}: the parent's net income line; else consolidated net income less every
    noncontrolling-interest line the statement presents (read by member where it is tagged by member: APA's
    nonredeemable and redeemable interests); else net income available to common stockholders plus the preferred
    dividends the statement deducts (APA's 'Net income attributable to common stock')."""
    statement = ((face or {}).get('statements') or {}).get('income')
    if not statement:
        return None
    concepts = [line['concept'] for line in sorted(statement['lines'], key=lambda line: line['position'])]
    if 'us-gaap:NetIncomeLoss' in concepts:
        value = _income_value(face, 'us-gaap:NetIncomeLoss', period)
        if value is not None:
            return {'value': value, 'lines': [{'concept': 'us-gaap:NetIncomeLoss', 'value': _plain(value)}],
                    'basis': 'The income statement\'s net income attributable to the parent.'}
    nci = [concept for concept in concepts if NCI_INCOME.search(_local(concept))]
    for total in CONSOLIDATED_INCOME:
        if total not in concepts:
            continue
        if total.endswith('IncludingPortionAttributableToNoncontrollingInterest') and 'ContinuingOperations' in total and \
                any('DiscontinuedOperation' in _local(concept) for concept in concepts):
            continue
        value = _income_value(face, total, period)
        if value is None:
            continue
        parts = [{'concept': total, 'value': _plain(value)}]
        for concept in nci:
            amount = _income_value(face, concept, period)
            if amount:
                parts.append({'concept': concept, 'value': -_plain(amount), 'subtracted': True})
        result = Decimal(str(value)) + sum((Decimal(str(part['value'])) for part in parts[1:]), Decimal(0))
        basis = ('Consolidated net income less the noncontrolling interests\' share the income statement presents.'
                 if len(parts) > 1 else 'Consolidated net income; the income statement presents no noncontrolling-interest '
                 'amount for the year.')
        return {'value': _plain(result), 'lines': parts, 'basis': basis}
    common = next((concept for concept in concepts if AVAILABLE_TO_COMMON.search(_local(concept))), None)
    if common:
        value = _income_value(face, common, period)
        if value is not None:
            parts = [{'concept': common, 'value': _plain(value)}]
            for concept in concepts:
                if FACE_PREFERRED_DIVIDENDS.search(_local(concept)):
                    amount = _income_value(face, concept, period)
                    if amount:
                        parts.append({'concept': concept, 'value': _plain(amount)})
            return {'value': _plain(sum(Decimal(str(part['value'])) for part in parts)), 'lines': parts,
                    'basis': 'Net income available to common stockholders plus the preferred dividends the income statement '
                             'deducts.'}
    return None


def _check_net_income(lines, calendar, faces, gaps, cik):
    """Net income attributable to the parent against the latest income statement presenting the year (face_net_income).

    The record's reading stands where the statement agrees; where it differs (a consolidated figure handed on as the
    parent's) or is missing, the statement's figure is used and the reading kept beside it."""
    line = lines['net_income']
    ordered = sorted((face for face in faces.values() if (face.get('statements') or {}).get('income')),
                     key=lambda face: (face.get('filed') or '', face['accession']), reverse=True)
    for entry in calendar:
        year = str(entry['fiscal_year'])
        period = (entry['start'], entry['end'])
        found, face = None, None
        for face in ordered:
            if not income_presents(face, period):
                continue
            found = face_net_income(face, period)
            if found is not None:
                break
        if found is None:
            continue
        before = line['values'].get(year)
        source = line['sources'].get(year) or {}
        if before is not None and _same_figure(before, found['value']):
            continue
        if before is not None and source.get('concept') == 'us-gaap:NetIncomeLoss':
            # The parent's own concept is the parent's net income; a statement that shows only consolidated income
            # (Mastercard presents net income with its small noncontrolling share elsewhere) does not replace it.
            continue
        _set(line, year, found['value'], {
            'concept': ' '.join(item['concept'] for item in found['lines']), 'accession': face['accession'], 'form': face.get('form'),
            'filed': face.get('filed'), 'filing_url': filing_index_url(cik, face['accession']), 'face_lines': found['lines'],
            'face_check': {'status': 'replaced' if before is not None else 'face_only', 'filing': face['accession'],
                           'statement': face['statements']['income']['title'], 'basis': found['basis'],
                           **({'companyfacts_reading': before, 'companyfacts_basis': source.get('basis') or source.get('concept')}
                              if before is not None else {})}})
        if year in line.get('not_carried', {}):
            line.setdefault('face_rejected', {})[year] = line['not_carried'].pop(year)
        gaps[:] = [gap for gap in gaps if not (gap.get('line') == 'net_income' and str(gap.get('fiscal_year')) == year)]


PRETAX_LABEL = re.compile(r'\bbefore (?:the )?(?:provision for |benefit from |provision \(benefit\) for |\(?benefit\)? ?(?:for|from) )?'
                          r'(?:income )?tax(?:es)?\b', re.I)
PRETAX_LABEL_NOT = re.compile(r'attributable|per share|discontinued|equity.method|noncontrolling|non-controlling', re.I)


def _face_pretax(lines, calendar, faces, gaps, cik):
    """Pretax income for a year with no figure, from a face income-statement line the filer labels as income before taxes
    though it tags it with another concept (Carvana tags its 'Net (loss) income before income taxes' with
    us-gaap:IncomeLossIncludingPortionAttributableToNoncontrollingInterest, net income including noncontrolling interests).
    The line is carried only where it ties to the statement: its figure less the statement's income tax line is the
    statement's net income line (us-gaap:ProfitLoss), to the statement's rounding, and the statement has no discontinued
    operation. The concept is stated."""
    line = lines['pretax_income']
    ordered = sorted((face for face in (faces or {}).values() if (face.get('statements') or {}).get('income')),
                     key=lambda face: (face.get('filed') or '', face['accession']), reverse=True)
    for entry in calendar:
        year = str(entry['fiscal_year'])
        if line['values'].get(year) is not None:
            continue
        period = (entry['start'], entry['end'])
        for face in ordered:
            statement = face['statements']['income']
            concepts = [item['concept'] for item in statement['lines']]
            if any('DiscontinuedOperation' in _local(concept) for concept in concepts):
                continue
            candidates = [item for item in statement['lines'] if PRETAX_LABEL.search(item.get('text') or '') and
                          not PRETAX_LABEL_NOT.search(item.get('text') or '') and
                          item['concept'] in ('us-gaap:IncomeLossIncludingPortionAttributableToNoncontrollingInterest', 'us-gaap:ProfitLoss')]
            if len(candidates) != 1:
                continue
            item = candidates[0]
            pretax = _income_value(face, item['concept'], period)
            tax = _income_value(face, 'us-gaap:IncomeTaxExpenseBenefit', period)
            net = _income_value(face, 'us-gaap:ProfitLoss', period) if item['concept'] != 'us-gaap:ProfitLoss' else None
            if pretax is None or tax is None or net is None:
                continue
            rounding = max(Decimal(1), _half_unit(pretax) * 2)
            if abs(Decimal(str(pretax)) - Decimal(str(tax)) - Decimal(str(net))) > rounding:
                continue
            _set(line, year, _plain(pretax), {
                'concept': item['concept'], 'accession': face['accession'], 'form': face.get('form'), 'filed': face.get('filed'),
                'filing_url': filing_index_url(cik, face['accession']),
                'face_lines': [{'concept': item['concept'], 'value': _plain(pretax)}],
                'basis': (f'The income statement line {item["text"]!r}, tagged {item["concept"]} (the filer\'s tag of net income including '
                          f'noncontrolling interests): its figure less income tax expense {_plain(tax):,} is net income {_plain(net):,}, so it is '
                          'income before income taxes.'),
                'face_check': {'status': 'face_only', 'filing': face['accession'], 'statement': statement['title']}})
            for key in ('not_carried',):
                (line.get(key) or {}).pop(year, None)
            gaps[:] = [gap for gap in gaps if not (gap.get('line') == 'pretax_income' and str(gap.get('fiscal_year')) == year)]
            break


PRETAX_CONCEPT = re.compile(r'Before(?:Income)?Tax')
# The money lines of the income statement read from the latest statement presenting the year (cost of revenue and the expense lines too,
# so a derived gross profit is not a recast revenue less an old cost).
INCOME_FACE_LINES_LATEST = ('operating_income', 'pretax_income', 'income_tax_expense', 'cost_of_revenue', 'selling_general_administrative',
                            'research_and_development', 'selling_and_marketing', 'general_and_administrative', 'operating_expenses',
                            'total_costs_and_expenses')


def _pretax_candidates(face, period):
    """[(line, value)] of the income statement's lines labelled income before taxes, under a pre-tax concept, with a value on
    ``period``. A label that stops short of equity-method earnings ('Income before income taxes and equity method earnings')
    is the pre-tax line, the earnings follow the tax; a label that names them first is not."""
    statement = ((face or {}).get('statements') or {}).get('income')
    found = []
    for item in (statement or {}).get('lines') or ():
        text = item.get('text') or ''
        match = PRETAX_LABEL.search(text)
        if not match or not PRETAX_CONCEPT.search(_local(item['concept'])):
            continue
        if re.search(r'attributable|per share|discontinued|noncontrolling|non-controlling', text, re.I):
            continue
        equity = re.search(r'equity.method|equity in|equity earnings|equity income', text, re.I)
        if equity and equity.start() < match.start():
            continue
        value = _income_value(face, item['concept'], period)
        if value is not None:
            found.append((item, value))
    return found


def _faces_with_income(faces):
    return sorted((face for face in faces.values() if (face.get('statements') or {}).get('income')),
                  key=lambda face: (face.get('filed') or '', face['accession']), reverse=True)


def _check_income_lines(lines, calendar, faces, gaps, cik):
    """Operating income, pretax income and income tax against the latest income statement presenting the year.

    Pretax income is the statement's own line labelled income before taxes, whatever concept the record carries it under
    (a concept that adds equity-method earnings, tagged on a comprehensive-income statement's net income row, is not the
    line the face presents). Every line is read from the latest statement that presents the year: a line whose reading comes
    from an earlier filing than that statement, and differs from the figure it presents, is replaced by it, so one year's income
    lines are all on the basis the latest statement gives (Yum's revenue and tax kept the spun-off business that its operating
    income and pretax income left out). The record's reading is kept beside the replacement."""
    ordered = _faces_with_income(faces)
    for name in INCOME_FACE_LINES_LATEST:
        line = lines[name]
        for entry in calendar:
            year = str(entry['fiscal_year'])
            period = (entry['start'], entry['end'])
            before = line['values'].get(year)
            source = line['sources'].get(year)
            if before is None and name == 'income_tax_expense' and year not in line.get('not_carried', {}):
                # No reading of the year (Yum's 2016 tax is tagged on the continuing-operations member only): the latest
                # statement presenting the tax line gives it.
                for face in ordered:
                    concept = next((item for item in line['concepts'] if item in (_face_concepts(face, 'income') or ())), None)
                    value = _income_value(face, concept, period) if concept else None
                    if value is not None:
                        _set(line, year, _plain(value), {
                            'concept': concept, 'accession': face['accession'], 'form': face.get('form'), 'filed': face.get('filed'),
                            'filing_url': filing_index_url(cik, face['accession']),
                            'face_lines': [{'concept': concept, 'value': _plain(value)}],
                            'face_check': {'status': 'face_only', 'filing': face['accession'],
                                           'statement': face['statements']['income']['title'],
                                           'basis': 'The income statement\'s income tax line, which the record does not carry for the year.'}})
                        gaps[:] = [gap for gap in gaps if not (gap.get('line') == name and str(gap.get('fiscal_year')) == year)]
                        break
                continue
            if before is None or not source:
                continue
            for face in ordered:
                new, shown, by = None, None, None
                if (face.get('filed') or '', face['accession']) < (source.get('filed') or '', source.get('accession') or ''):
                    break   # an earlier filing than the reading's cannot restate it
                if not income_presents(face, period):
                    continue
                if name == 'pretax_income':
                    candidates = _pretax_candidates(face, period)
                    if not candidates:
                        continue
                    figures = {value for _, value in candidates}
                    if len(figures) > 1:
                        if any(_same_figure(before, value) for value in figures):
                            break
                        _warn(line, year, 'pretax_on_face', (
                            f'The income statement of {face["accession"]} presents several lines labelled income before taxes '
                            f'({", ".join(sorted(f"{_plain(value):,}" for value in figures))}); the figure {_plain(before):,} '
                            'is none of them.'))
                        break
                    item, new = candidates[0]
                    by = item
                elif source.get('concept') in _face_concepts(face, 'income'):
                    if face['accession'] == source.get('accession'):
                        break
                    new = _income_value(face, source['concept'], period)
                    by = {'concept': source['concept'], 'text': None}
                if new is None:
                    continue
                if _same_figure(before, new):
                    break
                _set(line, year, _plain(new), {
                    'concept': by['concept'], 'accession': face['accession'], 'form': face.get('form'), 'filed': face.get('filed'),
                    'filing_url': filing_index_url(cik, face['accession']),
                    'face_lines': [{'concept': by['concept'], 'label': by.get('text'), 'value': _plain(new)}],
                    'face_check': {'status': 'replaced', 'filing': face['accession'],
                                   'statement': face['statements']['income']['title'],
                                   'basis': ('The income statement\'s line labelled income before taxes.' if name == 'pretax_income' else
                                             'The latest income statement presenting the year, which restates the earlier filing\'s figure.'),
                                   'companyfacts_reading': before, 'companyfacts_concept': source.get('concept'),
                                   'companyfacts_accession': source.get('accession')}})
                break


def _face_revenue(lines, calendar, faces, gaps, cik):
    """Revenue for a year no listed concept supplies, read from the income statement's own revenue line.

    Where the latest income statement presenting the year shows revenue under a
    concept the package's list lacks (an extension, or a standard concept for one
    industry), that line is the revenue: the statement's total revenue line, or its
    only revenue line. Marked face_only; a statement with several revenue lines and
    no total leaves the year a gap.
    """
    line = lines['revenue']
    for entry in calendar:
        year = str(entry['fiscal_year'])
        if year in line['values']:
            continue
        best = None
        for face in faces.values():
            statement = (face.get('statements') or {}).get('income')
            if not statement or (best and (face.get('filed') or '') <= (best[2].get('filed') or '')):
                continue
            candidates = [item for item in statement['lines'] if FACE_REVENUE.search(_local(item['concept'])) and
                          not FACE_REVENUE_EXCLUDE.search(_local(item['concept']))]
            totals = [item for item in candidates if (item.get('label') or '').startswith('total')]
            chosen = totals[:1] if totals else candidates if len(candidates) == 1 else []
            for item in chosen:
                for (concept, period), found in face['_index'].plain.items():
                    if concept == item['concept'] and period[1] == entry['end'] and period[0] and _annual(period[0], period[1]):
                        best = (found[0], concept, face, statement['title'])
                        break
        if not best:
            continue
        value, concept, face, title = best
        _set(line, year, value, {'concept': concept, 'accession': face['accession'], 'form': face.get('form'),
                                 'filed': face.get('filed'), 'filing_url': filing_index_url(cik, face['accession']),
                                 'face_check': {'status': 'face_only', 'statement': title, 'filing': face['accession'],
                                                'basis': ('The income statement presents revenue under this concept, which '
                                                          'the package\'s revenue list does not name: its value is read '
                                                          'from the statement.')}})
        if year in line.get('not_carried', {}):
            line.setdefault('face_rejected', {})[year] = line['not_carried'].pop(year)
        gaps[:] = [gap for gap in gaps if not (gap.get('line') == 'revenue' and str(gap.get('fiscal_year')) == year)]


def _check_restatements(lines, restatements, all_readings, splits, gaps):
    """Refuse a revenue 'restatement' that moves it by more than 40% while no other income line moves with it.

    Procter & Gamble's fiscal 2012 revenue went from $83,680m to $28,400m between two
    10-Ks; cost of products sold and operating income did not move: the later reading is
    a note tag. Where the face statements confirmed the later reading it stands.
    """
    line = lines['revenue']
    for item in restatements:
        if item['line'] != 'revenue' or item['kind'] != 'restatement':
            continue
        year = str(item['fiscal_year'])
        first, latest = Decimal(str(item['first_reported']['value'])), Decimal(str(item['latest']['value']))
        if not first or abs(latest / first - 1) <= Decimal(str(IMPLAUSIBLE_RESTATEMENT)):
            continue
        if (line['sources'].get(year) or {}).get('face_check', {}).get('status') in ('on_face', 'replaced', 'face_only'):
            continue
        ratio = latest / first
        moved = False
        # A separation (a spin-off recast as discontinued operations: GE's 2022 revenue from $76.6bn to $29.1bn) moves
        # costs and pretax income from continuing operations with revenue.
        for other in ('cost_of_revenue', 'operating_income', 'net_income', 'gross_profit', 'total_costs_and_expenses',
                      'operating_expenses', 'pretax_income'):
            readings = {reading['accession']: reading['value'] for reading in all_readings.get((other, year), [])}
            a, b = readings.get(item['first_reported']['accession']), readings.get(item['latest']['accession'])
            if a and b and abs(b / a - ratio) <= Decimal('0.15'):
                moved = True
        if moved:
            continue
        item['implausible'] = True
        reason = (f'Revenue for fiscal {year} moves from {_plain(first):,} ({item["first_reported"]["concept"]}, '
                  f'{item["first_reported"]["accession"]}) to {_plain(latest):,} ({item["latest"]["concept"]}, '
                  f'{item["latest"]["accession"]}), {float(ratio - 1):+.0%}, while no other income line of the two filings '
                  'moves with it: the later reading is taken for a different tag, not a restatement, and the year is not carried.')
        if year in line['values']:
            line['values'].pop(year)
            line.setdefault('not_carried', {})[year] = {'value': _plain(latest), 'source': line['sources'].pop(year),
                                                        'status': 'implausible_restatement', 'reason': reason}
            gaps.append({'line': 'revenue', 'fiscal_year': int(year), 'reason': reason})


def _face_for(faces, day):
    """The latest-filed face statements whose balance sheet presents ``day``, or None."""
    found = _faces_for(faces, day)
    return found[0] if found else None


def _faces_for(faces, day):
    """Every face whose balance sheet presents ``day``, latest filed first."""
    found = [face for face in (faces or {}).values() if 'balance' in (face.get('statements') or {}) and face_has_period(face, day)]
    return sorted(found, key=lambda face: (face['filed'] or '', face['accession']), reverse=True)


def _instant_row(gaap, concepts, day, as_of, unit='USD'):
    """The latest-filed observation on ``day`` among ``concepts`` in any annual or quarterly report, with its concept."""
    best = None
    for concept in concepts:
        for row_unit, row in _rows(gaap, concept, as_of=as_of, forms=ANNUAL_FORMS | {'10-Q', '10-Q/A'}):
            if row_unit != unit or 'start' in row or row['end'] != day:
                continue
            if best is None or row['filed'] > best[1]['filed']:
                best = (concept, row)
        if best:
            return best
    return None


def outstanding_shares(gaap, day, as_of, face=None, references=None, splits=()):
    """Common shares outstanding on ``day``: the face statements' parts, completed from the record's (any annual or
    quarterly report on the date), then share_count with the cover and weighted ``references``.

    Returns share_count's dict with a ``source`` of 'face' or 'companyfacts' and the latest ``filed`` date of its
    parts, or None.
    """
    found = {}
    by_class = None
    classes = {}
    precision = None
    net_label = None
    if face is not None:
        for name, item in face_share_parts(face, day).items():
            if name == '_label_precision':
                precision = item
                continue
            if name == '_by_class':
                by_class = item
                continue
            if name.startswith('_by_class_'):
                classes[name[len('_by_class_'):]] = item
                continue
            if name == '_net_of_treasury':
                net_label = item
                continue
            if name.startswith('_'):
                continue
            found[name] = (item[0], Decimal(str(item[1])), 'face')
    # Each class's own count on the face (outstanding, issued, issued less the treasury shares presented).
    class_counts, members_by_class = set(), set()
    for item in classes.values():
        for member, value in item[2]['members'].items():
            members_by_class.add(member)
            class_counts.add(Decimal(str(value)))
    held = found.get('treasury') or classes.get('treasury')
    if 'issued' in classes and held and not isinstance(held[1], dict):
        class_counts |= {Decimal(str(value)) - Decimal(str(held[1])) for value in classes['issued'][2]['members'].values()}
    for name, concepts in (('outstanding', ('CommonStockSharesOutstanding',)), ('issued', ('CommonStockSharesIssued',)),
                           ('treasury', TREASURY_SHARES)):
        if name in found or name in classes:
            # The record does not fill a part the face presents by class: an undimensioned figure there is one class's
            # count (Altice USA's record carries 287,413,647 at 2025, its class A, beside 183,019,831 class B on the face).
            continue
        row = _instant_row(gaap, concepts, day, as_of, 'shares')
        if row and name != 'treasury' and len(members_by_class) >= 2 and Decimal(str(row[1]['val'])) in class_counts:
            # Nor does a record figure equal to one class's own count stand for all of them (Constellation's record
            # carries 172,772,446 at 2026-02-28, its class A issued less treasury, beside 25,923 class 1 shares).
            continue
        if row:
            found[name] = ('us-gaap:' + row[0], Decimal(str(row[1]['val'])), 'companyfacts', row[1]['filed'])
    if 'treasury' not in found and face is not None and 'outstanding' in found and 'issued' in found and \
            found['outstanding'][1] == found['issued'][1]:
        # Treasury stock presented at cost with no share count tagged anywhere on the date.
        for concept in ('us-gaap:TreasuryStockValue', 'us-gaap:TreasuryStockCommonValue'):
            if concept in (_face_concepts(face, 'balance') or ()):
                value, _ = _face_read(face, 'balance', concept, (None, day))
                near = _nearest(found['outstanding'][1], references)
                if value and (near is None or near > SHARE_CHECK):
                    return {'value': None, 'status': 'gap', 'parts': {name: {'concept': item[0], 'value': _plain(item[1])}
                                                                       for name, item in found.items()},
                            'reason': (f'The outstanding tag equals the issued shares ({_plain(found["issued"][1]):,}) while '
                                       f'treasury stock of {_plain(value):,} is presented, no treasury share count is '
                                       'tagged on the date, and the cover count and weighted shares do not confirm the tag: '
                                       'shares outstanding cannot be read.')}
    if (by_class or 'issued' in classes) and 'outstanding' not in found:
        main = share_count({name: item[:3] for name, item in found.items() if name in ('issued', 'treasury', 'trust')})
        extra = classes.get('outstanding')
        if main and main.get('value') and extra and Decimal(str(extra[1])) < Decimal(str(main['value'])) / 2:
            # The main class presented without a class member and the other classes by class beside it (Simon's
            # 297,725,698 issued common shares less 3,877,448 in treasury, plus 8,000 class B shares in 2011): their sum.
            total = Decimal(str(main['value'])) + Decimal(str(extra[1]))
            parts = dict(main['parts'], **{f'outstanding_{_local(member)}': {'concept': extra[0], 'value': _plain(value)}
                                           for member, value in extra[2]['members'].items()})
            return {'value': _plain(total), 'status': 'derived', 'parts': parts, 'source': 'face',
                    'filed': face.get('filed') if face else None,
                    'basis': main['basis'] + ' Plus the other classes presented by class (' + ', '.join(
                        f'{_local(member)} {_plain(value):,}' for member, value in extra[2]['members'].items()) + ').'}
        return _class_count(face, day, found, classes, references, splits)
    if face is not None and 'outstanding' not in found and 'issued' in found and 'treasury' not in found:
        # Issued shares beside treasury stock presented at cost with no share count (FedEx): not the outstanding count.
        held = next((value for concept in ('us-gaap:TreasuryStockValue', 'us-gaap:TreasuryStockCommonValue')
                     for value in [_safe_read(face, 'balance', concept, day)] if value), None)
        if held:
            return {'value': None, 'status': 'gap', 'parts': {name: {'concept': item[0], 'value': _plain(item[1])}
                                                               for name, item in found.items()},
                    'reason': (f'Only issued shares ({_plain(found["issued"][1]):,}) are tagged on the date, while treasury '
                               f'stock of {_plain(held):,} is presented and no treasury share count is tagged: shares '
                               'outstanding cannot be read.')}
    extra = classes.get('outstanding')
    if extra and 'outstanding' in found and found['outstanding'][2] == 'face' and references:
        # An undimensioned count beside other classes presented by class (Altice USA's class A without a member and its
        # class B by member): the references (cover, weighted shares) decide whether the classes are added.
        alone = Decimal(str(found['outstanding'][1]))
        together = alone + Decimal(str(extra[1]))
        if _nearest(together, references) is not None and _nearest(together, references) < (_nearest(alone, references) or 1):
            parts = {'outstanding': {'concept': found['outstanding'][0], 'value': _plain(alone)},
                     **{f'outstanding_{_local(member)}': {'concept': extra[0], 'value': _plain(value)}
                        for member, value in extra[2]['members'].items()}}
            return {'value': _plain(together), 'status': 'derived', 'parts': parts, 'source': 'face',
                    'filed': face.get('filed') if face else None,
                    'basis': ('Shares outstanding as presented, plus the other classes presented by class (' + ', '.join(
                        f'{_local(member)} {_plain(value):,}' for member, value in extra[2]['members'].items()) +
                              '): the cover count and weighted shares agree with the sum.')}
    rounding = {}
    for name, item in found.items():
        if name in (precision or {}):
            rounding[name] = Decimal('0.5')
        elif item[2] == 'face' and face is not None:
            cell = face['_index'].plain.get((item[0], (None, day)))
            rounding[name] = _half_unit(item[1], cell[2] if cell else None)
    statement = None if (by_class or classes) else equity_statement_shares(face, day) if face is not None else None
    result = share_count({**{name: item[:3] for name, item in found.items()},
                          **({'_net_of_treasury': net_label} if net_label else {})},
                         references=references, rounding=rounding, statement=statement)
    if result is None and statement and references and not (set(found) & {'outstanding', 'issued'}):
        # No balance-sheet count: the parenthetical states none and the record tags none undimensioned (Archer-Daniels-Midland
        # tags us-gaap:CommonStockSharesOutstanding only in its equity statement's common stock column). That column's ending
        # count is the filing's own, carried where the cover count or the weighted basic shares agree with it; its rounding is stated.
        near = _nearest(statement['value'], {name: ref for name, ref in references.items()
                                             if name in ('cover', 'weighted_basic', 'weighted_basic_and_diluted')})
        if near is not None and near <= SHARE_BRACKET_MARGIN:
            half = statement['half_unit']
            result = {'value': _plain(statement['value']), 'status': 'read', 'source': 'face',
                      'parts': {'equity_statement': {'concept': statement['concept'], 'value': _plain(statement['value'])}},
                      'equity_statement': dict(_statement_note(statement, statement['value']), outcome='passed'),
                      'basis': (f'Shares outstanding as the equity statement presents them ({_plain(statement["value"]):,}, '
                                f'{statement["concept"]} on the common stock column of {statement["statement"]}): the balance sheet and '
                                'the record state no count. The count is rounded to the statement\'s unit '
                                f'(+/-{_plain(half):,} shares, {float(half / statement["value"]):.2%} of the count) and lies '
                                f'{near:.1%} from the nearest of the cover count and the weighted basic shares.')}
    if result is None and references and face is not None and not (set(found) & {'outstanding', 'issued'}) and \
            not (by_class or classes) and (references.get('cover') or {}).get('value'):
        # Still no count: the filing states none at the balance-sheet date anywhere in its statements (the equity statement's
        # shares are not tagged either). The cover count, dated within COVER_DAYS after the date, is the filing's own count
        # of the same shares; it is carried, stated as a later date's, only where the year's weighted basic shares agree
        # with it within SHARE_BRACKET_MARGIN, so a class missing from the cover or a different class cannot pass.
        cover = references['cover']
        near = _nearest(cover['value'], {name: ref for name, ref in references.items()
                                         if name in ('weighted_basic', 'weighted_basic_and_diluted')})
        if near is not None and near <= SHARE_BRACKET_MARGIN:
            result = {'value': _plain(Decimal(str(cover['value']))), 'status': 'cover_count', 'source': 'face',
                      'parts': {'cover': {'concept': 'dei:EntityCommonStockSharesOutstanding', 'value': _plain(Decimal(str(cover['value'])))}},
                      'source_date': cover.get('date'),
                      'basis': (f'The cover count ({_plain(Decimal(str(cover["value"]))):,}' + (f' on {cover["date"]}' if cover.get('date') else '') +
                                f'), a later date than the balance sheet\'s, not the balance-sheet-date count: the filing tags no shares '
                                f'outstanding on {day} in its balance sheet, its record or its equity statement. The year\'s weighted basic '
                                f'shares lie {near:.1%} from it.')}
    if result and precision:
        result['label_precision'] = precision
    if result:
        result['source'] = 'face' if any(item[2] == 'face' for item in found.values()) or result.get('source') == 'face' else 'companyfacts'
        dates = [item[3] for item in found.values() if len(item) > 3] + ([face['filed']] if face is not None else [])
        result['filed'] = max(dates) if dates else None
    return result


def _component_count(face, day, found, classes, references):
    """The common stock count on the equity-components axis (CommonStockMember) with the other classes presented by class,
    less the single treasury count where the independent references say the common count holds the treasury shares.

    Both candidates (with and without the treasury shares) are tested against the cover count and the weighted basic
    shares; the count is carried only if exactly one lies within SHARE_CHECK of one of them. None otherwise."""
    index = (face or {}).get('_index')
    outstanding, treasury = classes.get('outstanding'), found.get('treasury')
    if index is None or not outstanding or not treasury or isinstance(treasury[1], dict) or not references:
        return None
    cells = index.dimensioned.get(('us-gaap:CommonStockSharesOutstanding', (None, day))) or {}
    common = [Decimal(str(value)) for dims, (value, unit) in cells.items() if unit == 'shares' and len(dims) == 1 and
              _local(next(iter(dims))[1]) == 'CommonStockMember']
    if len(common) != 1 or common[0] <= 0:
        return None
    others = Decimal(str(outstanding[1]))
    held = Decimal(str(treasury[1]))
    candidates = {'common stock count plus the other classes, no treasury shares left out': common[0] + others,
                  'common stock count less the treasury shares, plus the other classes': common[0] - held + others}
    near = {label: value for label, value in candidates.items() if value > 0 and
            (_nearest(value, {name: ref for name, ref in references.items() if name in ('cover', 'weighted_basic')}) or 1) <= SHARE_CHECK}
    if len(near) != 1:
        return None
    label, value = next(iter(near.items()))
    parts = {'common_stock_member': {'concept': 'us-gaap:CommonStockSharesOutstanding', 'value': _plain(common[0])},
             'treasury': {'concept': treasury[0], 'value': _plain(held)},
             **{f'outstanding_{_local(member)}': {'concept': outstanding[0], 'value': _plain(amount)}
                for member, amount in outstanding[2]['members'].items()}}
    return {'value': _plain(value), 'status': 'classes', 'parts': parts, 'source': 'face', 'filed': face.get('filed'),
            'basis': (f'The {label}: {_plain(common[0]):,} on the common stock column, ' +
                      (f'less {_plain(held):,} treasury shares, ' if 'less' in label else '') +
                      f'plus {_plain(others):,} presented by class. Of the two candidates only this one lies within '
                      f'{SHARE_CHECK:.0%} of the cover count or the weighted basic shares ({_ratio_words(value, {k: v for k, v in references.items() if k in ("cover", "weighted_basic")})}).')}


def _earning_classes(members, references, extra=0):
    """('classes', set of members) where the weighted basic shares count only some of the classes presented (an Up-C's paired
    class is not in the earnings per share denominator), ('ambiguous', message) where the classes are too near in size for the
    weighted shares to say, else None. A class is in the denominator when the classes' sum lies near the weighted shares: the
    subset that does, clearly nearer than all the classes together."""
    weighted = next((references[name] for name in ('weighted_basic', 'weighted_basic_and_diluted') if (references or {}).get(name)), None)
    if weighted is None or len(members) < 2 or len(members) > 6:
        return None
    w = Decimal(str(weighted['value']))
    names = sorted(members, key=str)
    gaps = []
    for size in range(1, len(names) + 1):
        for combo in itertools.combinations(names, size):
            # ``extra``: shares the filing counts with common in every case (exchangeable shares), whichever classes earn.
            total = Decimal(str(extra)) + sum((Decimal(str(members[member])) for member in combo), Decimal(0))
            gaps.append((abs(total / w - 1), combo))
    full = next(gap for gap, combo in gaps if len(combo) == len(names))
    if full <= Decimal('0.03'):
        return None
    subsets = sorted((item for item in gaps if len(item[1]) < len(names)), key=lambda item: item[0])
    best = subsets[0]
    if best[0] > Decimal('0.06'):
        if full <= Decimal('0.06'):
            return None
        return 'ambiguous', (f'The weighted basic shares ({_plain(w):,}) lie {float(full):.1%} from the sum of every class and no smaller '
                             f'combination of the classes lies within 6% of them (the nearest, {", ".join(_local(m) for m in best[1])}, is '
                             f'{float(best[0]):.1%} away): they cannot say which classes earn.')
    # The subsets nearly as near as the best: the classes that earn are the smallest of them if every other is made of it and
    # more (a class that converts into another during the year is in the weighted shares for part of it).
    near = [set(combo) for gap, combo in subsets if gap <= best[0] + Decimal('0.04')]
    smallest = next((one for one in near if all(one <= other for other in near)), None)
    if smallest is not None and full - best[0] >= Decimal('0.04'):
        return 'classes', smallest
    if full <= Decimal('0.06'):
        return None   # the sum of every class is as near as any: no evidence that a class does not earn
    return 'ambiguous', (f'The weighted basic shares ({_plain(w):,}) lie {float(best[0]):.1%} from the sum of '
                         f'{", ".join(_local(member) for member in best[1])} and {float(full):.1%} from the sum of every class: too near '
                         'for them to say which classes earn.')


def _class_count(face, day, found, classes, references, splits=()):
    """Shares outstanding presented only by class of stock: their sum where the classes are one share each.

    The classes are added where every class earns the same per share (one
    earnings-per-share figure, or equal figures by class: Comcast's class A and B,
    Alphabet's A, B and C) and the sum ties to the cover count or the weighted
    shares; classes that earn different amounts may convert at different rates
    (Visa's A, B and C) and are not added: the tags state no conversion ratio.

    A filer that presents one class by class beside its common stock on the equity-components axis and a single treasury
    count (Regeneron: 136.0m common, 1.8m class A, 28.2m treasury shares of the common stock) has its count read from
    those parts where exactly one of the candidates (the common stock count with or without the treasury shares, plus the
    other classes) lies within 3% of the cover count or the weighted basic shares (``_component_count``).
    """
    component = _component_count(face, day, found, classes, references)
    if component:
        return component
    item = classes.get('outstanding') or classes.get('issued')
    name = 'outstanding' if 'outstanding' in classes else 'issued'
    members = item[2]['members']
    parts = {f'{name}_{_local(member)}': {'concept': item[0], 'value': value} for member, value in members.items()}
    eps = class_earnings_per_share(face, day)
    by_weighted, ambiguous = None, None
    later_split = any(date > ((face or {}).get('filed') or '') for date, _ in splits)
    if not eps and len(members) >= 2 and not later_split and name == 'outstanding':
        # No earnings per share by class (one figure for 'Class A common stock'): the weighted basic shares say which classes it
        # counts. A class they leave out earns nothing per share here (an Up-C's paired voting class). Only counts presented as
        # outstanding by class: issued counts have their treasury shares still to come off, and cannot be set beside the weighted shares.
        decided = _earning_classes(members, references, sum((Decimal(str(value)) for _, value in exchangeable_shares(face, day)), Decimal(0)))
        if decided and decided[0] == 'classes':
            by_weighted = decided[1]
            eps = {member: None for member in by_weighted}
        elif decided:
            ambiguous = decided[1]
    if len({Decimal(str(value)).quantize(Decimal('0.01')) for value in eps.values() if value is not None}) > 1:
        return {'value': None, 'status': 'gap', 'parts': parts, 'reason': (
            f'Shares outstanding are presented only by class ({len(members)} classes on {item[2]["axis"]}), and the '
            'classes earn different amounts per share (' + ', '.join(f'{_local(member)} {_plain(value)}' for member, value
                                                                     in sorted(eps.items())) +
            '): earnings per share differ by class for their dividend rights as well as for a conversion rate, and the '
            'statements\' tags state no conversion ratio, so the classes are not added into one count.')}
    total = Decimal(str(item[1]))
    basis = f'Sum of the {len(members)} classes of common stock presented by class'
    silent = [member for member in members if eps and member not in eps]
    if silent:
        # Earnings per share is tagged for some classes and not for others (Carvana's Class A has it, its Class B does not): the
        # classes without it are voting stock paired with a subsidiary's units (an Up-C structure) or hold no earnings claim,
        # and the filing gives no per-share figure that makes them share-for-share with the others. They are not inferred
        # to earn the same. Where the balance sheet carries a noncontrolling interest, that is the claim of those units'
        # holders: the shares are left out of the count, which keeps their claim counted once, and the basis says so.
        nci = face_noncontrolling(face, day) if face else None
        carried = nci and nci.get('status') == 'read' and nci.get('value') and Decimal(str(nci['value'])) != 0
        names = ', '.join(_local(member) for member in silent)
        if not carried:
            return {'value': None, 'status': 'gap', 'parts': parts, 'reason': (
                (f'Shares outstanding are presented only by class; the weighted basic shares count {", ".join(_local(m) for m in eps)} '
                 f'and not {names}' if by_weighted else
                 f'Shares outstanding are presented only by class; earnings per share are tagged for {", ".join(_local(m) for m in eps)} '
                 f'and not for {names}') +
                ', and the balance sheet carries no noncontrolling interest that could hold their claim: '
                'whether those shares earn like the others is not given, so no count is carried.')}
        total = sum((Decimal(str(value)) for member, value in members.items() if member not in silent), Decimal(0))
        if total <= 0:
            return {'value': None, 'status': 'gap', 'parts': parts, 'reason': (
                f'The classes with earnings per share add up to {_plain(total):,} shares: a count of zero is not the number '
                'of shares outstanding.')}
        left = {member: value for member, value in members.items() if member in silent}
        statement, searched = units_statement(face or {})
        if statement:
            # The filing says the units paired with the silent class can be exchanged for Class A stock: counted as if
            # converted, as lululemon's exchangeable shares are, and the noncontrolling interest that is their claim is marked
            # so the equity bridge does not subtract it again (the NCI line's ``units_claim_in_share_count``).
            total = sum((Decimal(str(value)) for value in members.values()), Decimal(0))
            ratio = re.search(r'\b(?:[a-z]+-to-[a-z]+|\d+\s*(?:to|:|-for-)\s*\d+)\s+(?:conversion\s+)?ratio\b|conversion ratio', statement, re.I) and \
                not re.search(r'one[- ]for[- ]one|one[- ]to[- ]one', statement, re.I)
            counted = {key: value for key, value in parts.items()}
            counted['units_counted_as_converted'] = {_local(member): _plain(value) for member, value in left.items()}
            basis = (f'Sum of the {len(members)} classes of common stock presented by class, counting {names} '
                     f'({", ".join(f"{_plain(Decimal(str(v))):,}" for v in left.values())} shares, which have no earnings per share'
                     + (f': the weighted basic shares count only {", ".join(_local(m) for m in eps)}' if by_weighted else '') + ') as if '
                     'converted: the filing says units of its operating subsidiary, paired with those shares, can be exchanged for '
                     f'Class A common stock ("{statement[:240]}"). The holders\' claim is in this count, so the noncontrolling interest that '
                     'represents it is not deducted again from the equity value' +
                     ('; the filing\'s exchange ratio is not one for one, so the as-converted count of the paired shares may differ '
                      'from the units\' as-exchanged count by that ratio' if ratio else ''))
            weighted = {name: ref for name, ref in (references or {}).items() if name != 'cover'}
            cover = {name: ref for name, ref in (references or {}).items() if name == 'cover'}
            miss = (share_tie(total, cover, splits) if cover else 'no cover count') and \
                   (share_tie(total - sum((Decimal(str(v)) for v in left.values()), Decimal(0)), weighted, splits) if weighted else 'no weighted shares')
            if miss or not references:
                return {'value': None, 'status': 'gap', 'parts': parts, 'reason': (
                    f'Shares outstanding are presented only by class; the classes add up to {_plain(total):,}, ' +
                    ('which does not tie to the cover count or the weighted shares: ' + miss if miss else
                     'which cannot be checked against a cover count or weighted shares') + '.')}
            return {'value': _plain(total), 'status': 'classes', 'basis': basis + '. The sum ties to the cover count, or the earning '
                    'classes to the weighted shares.', 'parts': counted, 'source': 'face', 'filed': face.get('filed') if face else None,
                    'units_counted_as_converted': {_local(member): _plain(value) for member, value in left.items()},
                    'exchange_statement': statement}
        parts = {key: value for key, value in parts.items() if not any(key.endswith(_local(member)) for member in silent)}
        parts['left_out'] = {_local(member): _plain(value) for member, value in left.items()}
        parts['units_statement_searched'] = (f'The text of {searched} was searched for a sentence saying units can be exchanged for Class A '
                                             'common stock; none was found.' if searched else
                                             'The filing\'s text was not available to search for a sentence saying units can be exchanged '
                                             'for Class A common stock.')
        basis = ((f'Shares of the classes that have an earnings per share figure ({", ".join(_local(m) for m in eps)}), one share each; '
                  if not by_weighted else
                  f'Shares of the classes the weighted basic shares count ({", ".join(_local(m) for m in eps)}; no earnings per share is tagged by '
                  f'class), one share each; ') +
                 f'{names} ({", ".join(f"{_plain(Decimal(str(v))):,}" for v in left.values())} shares) has none and is left out of the '
                 f'count: its holders\' economic claim is the noncontrolling interest the balance sheet carries '
                 f'({_plain(Decimal(str(nci["value"]))):,}), so that claim is counted once, there, and not again as shares')
        eps = {member: value for member, value in eps.items() if member not in silent}
        # The count of the classes that earn ties to the weighted shares (which count only them), or the sum of every class
        # ties to the cover count (which lists every class): either shows the presented counts are read right.
        weighted = {name: ref for name, ref in (references or {}).items() if name != 'cover'}
        cover = {name: ref for name, ref in (references or {}).items() if name == 'cover'}
        full = sum((Decimal(str(value)) for value in members.values()), Decimal(0))
        miss = (share_tie(total, weighted, splits) if weighted else 'no weighted shares') and \
               (share_tie(full, cover, splits) if cover else 'no cover count')
        if miss or not references:
            return {'value': None, 'status': 'gap', 'parts': parts, 'reason': (
                f'Shares outstanding are presented only by class; the classes with earnings per share add up to {_plain(total):,}, ' +
                ('which does not tie to the cover count or the weighted shares: ' + miss if miss else
                 'which cannot be checked against a cover count or weighted shares') + '.')}
        return {'value': _plain(total), 'status': 'classes', 'basis': basis + '. The count ties to the weighted shares, or the sum of every class to the cover count.',
                'parts': parts, 'source': 'face', 'filed': face.get('filed') if face else None,
                'classes_left_out': {_local(member): _plain(value) for member, value in left.items()}}
    if total <= 0:
        return {'value': None, 'status': 'gap', 'parts': parts, 'reason': (
            f'The classes of common stock presented by class add up to {_plain(total):,} shares: a count of zero is not '
            'the number of shares outstanding.')}
    issued = classes.get('issued')
    treasury = found.get('treasury') or classes.get('treasury')
    if name == 'outstanding' and issued and treasury and Decimal(str(treasury[1])) > 0 and \
            Decimal(str(issued[1])) == total:
        # The outstanding tag by class equals the issued count by class while treasury shares are tagged (Simon's
        # 343,060,687 common 'outstanding' are its issued shares; 16,675,701 are in treasury): the cover count and the
        # weighted shares decide whether the tag includes them, as for an undimensioned count.
        net = total - Decimal(str(treasury[1]))
        near_tag, near_net = _nearest(total, references), _nearest(net, references)
        parts['treasury'] = {'concept': treasury[0], 'value': _plain(treasury[1])}
        if near_tag is None:
            return {'value': None, 'status': 'gap', 'parts': parts, 'reason': (
                f'The outstanding shares by class equal the issued shares ({_plain(total):,}) while {_plain(treasury[1]):,} '
                'treasury shares are tagged, and no cover count or weighted share count tells whether they include them.')}
        if near_net < near_tag:
            total = net
            basis += (' (the outstanding tag equals the issued shares; less the treasury shares, as the cover count and '
                      'weighted shares agree)')
    if name == 'issued':
        treasury = found.get('treasury') or classes.get('treasury')
        if treasury:
            total -= Decimal(str(treasury[1]))
            parts['treasury'] = {'concept': treasury[0], 'value': _plain(treasury[1])}
            basis += ' (issued less treasury)'
        else:
            held = next((value for concept in ('us-gaap:TreasuryStockValue', 'us-gaap:TreasuryStockCommonValue')
                         for value in [_safe_read(face, 'balance', concept, day) if face else None] if value), None)
            if held:
                return {'value': None, 'status': 'gap', 'parts': parts, 'reason': (
                    f'Shares are presented only as issued, by class, while treasury stock of {_plain(held):,} is presented '
                    'and no treasury share count is tagged on the date: shares outstanding cannot be read.')}
    basis += ('; every class earns the same per share' + (' (' + ', '.join(f'{_local(member)} {_plain(value)}' for member, value
                                                              in sorted(eps.items())) + ')' if eps else ', one figure for all') +
              ', so each is one share.')
    miss = share_tie(total, references or {}, splits)
    if miss or not references:
        return {'value': None, 'status': 'gap', 'parts': parts, 'reason': (
            f'Shares outstanding are presented only by class; their sum, {_plain(total):,}, ' +
            ('does not tie to the cover count or the weighted shares: ' + miss if miss else
             'cannot be checked against a cover count or weighted shares') + '.')}
    result = {'value': _plain(total), 'status': 'classes', 'basis': basis + ' The sum ties to the cover count or the weighted '
              'shares.', 'parts': parts, 'source': 'face', 'filed': face.get('filed') if face else None}
    if ambiguous and not eps:
        nci = face_noncontrolling(face, day) if face else None
        if nci and nci.get('status') == 'read' and nci.get('value') and Decimal(str(nci['value'])) != 0:
            # Several classes with one earnings per share figure and a noncontrolling interest on the balance sheet: an Up-C is
            # possible, and the weighted shares cannot say whether a paired class is in the count.
            result['classes_ambiguous'] = ambiguous + (f' The balance sheet carries a noncontrolling interest of {_plain(Decimal(str(nci["value"]))):,}: '
                                                       'if one of the classes is paired with units of a subsidiary, its holders\' claim may be '
                                                       'counted in the shares and again there.')
    return result


COVER_DAYS = 100
# A count checked against both the year's weighted shares and the cover count must lie between them, within this
# margin: shares outstanding move from the year's average toward the next count, they do not overshoot both.
SHARE_BRACKET_MARGIN = .03


def _share_references(gaap, dei, day, as_of, faces=None):
    """The cover count dated within 100 days after ``day`` and the weighted shares of the period ending on it.

    The cover is the record's undimensioned dei count, else the annual report's own cover summed over its classes of
    common stock (Strategy's class A and B, Hershey's common and Class B), which the record does not carry."""
    refs = {}
    cover = _cover_reference(dei, day, as_of) or _face_cover_reference(faces, day)
    if cover:
        refs['cover'] = cover
    for name, concept in (('weighted_diluted', 'WeightedAverageNumberOfDilutedSharesOutstanding'),
                          ('weighted_basic', 'WeightedAverageNumberOfSharesOutstandingBasic'),
                          ('weighted_basic_and_diluted', 'WeightedAverageNumberOfShareOutstandingBasicAndDiluted')):
        for unit, row in _rows(gaap, concept, as_of=as_of, forms=ANNUAL_FORMS | {'10-Q', '10-Q/A'}):
            if unit == 'shares' and row['end'] == day and 'start' in row and row['val'] > 0 and _annual(row['start'], row['end']):
                if name not in refs or row['filed'] > refs[name]['filed']:
                    refs[name] = {'value': row['val'], 'filed': row['filed'], 'concept': 'us-gaap:' + concept,
                                  'accession': row['accn']}
    return refs


def _face_cover_reference(faces, day):
    """The cover count of the annual report for ``day`` (dated within 100 days after it), classes of common stock summed."""
    best = None
    for face in (faces or {}).values():
        index = face.get('_index')
        if index is None:
            continue
        labels = ((face.get('statements') or {}).get('cover') or {}).get('member_labels') or {}
        for (concept, period), item in list(index.plain.items()) + [((c, p), None) for (c, p) in index.dimensioned]:
            if concept != 'dei:EntityCommonStockSharesOutstanding' or period[0] is not None:
                continue
            days = _days(day, period[1])
            if days is None or not 0 <= days <= COVER_DAYS:
                continue
            if item is not None:
                value = Decimal(str(item[0]))
            else:
                cells = index.dimensioned.get((concept, period)) or {}
                classes = {next(iter(dims))[1]: amount for dims, (amount, _) in cells.items() if len(dims) == 1 and
                           'ClassOfStock' in next(iter(dims))[0] and _common_class(next(iter(dims))[1], labels)}
                if not classes or len(classes) != len(cells):
                    continue
                value = sum((Decimal(str(amount)) for amount in classes.values()), Decimal(0))
            if value > 0 and (best is None or period[1] < best['date']):
                best = {'value': value, 'date': period[1], 'concept': 'dei:EntityCommonStockSharesOutstanding' +
                        ('' if item is not None else ' (classes summed)'), 'accession': face['accession']}
    return best


def share_checks(count, references, day, statement=None):
    """What a carried share count was checked against: its date (the balance-sheet date), the cover count's date and
    distance in days, and each reference's ratio to the count."""
    out = {'count_date': day, 'tie_tolerance': SHARE_TIE_TOLERANCE, 'bracket_margin': SHARE_BRACKET_MARGIN}
    for name, ref in (references or {}).items():
        if ref and ref.get('value'):
            out[name] = {'value': _plain(Decimal(str(ref['value']))), 'ratio_to_count': round(float(ref['value']) / float(count), 4)
                         if count else None, **({'date': ref['date'], 'days_after_count': _days(day, ref['date'])} if ref.get('date') else {})}
    if statement:
        out['equity_statement'] = dict(statement)
    out['bracket'] = ('passed' if references.get('cover') and any(references.get(name) for name in
                      ('weighted_basic', 'weighted_basic_and_diluted', 'weighted_diluted')) else
                      'not run: the cover count and the weighted shares are not both known')
    return out


# A year-end count lies between the year's opening count and its closing count where the weighted average of the year
# is its anchor (buybacks and issuance move the count steadily): the weighted basic shares may fall outside that range
# by this margin of the count (timing within the year, a mid-year acquisition) and the count still stands.
SHARE_ANCHOR_MARGIN = .015
# Weighted shares below the range: shares outstanding in law include unvested restricted stock and the year's late
# issuance, which the weighted count leaves out or averages in, so the margin below is wider than the margin above (the
# direction a missing class of shares shows in).
SHARE_ANCHOR_BELOW = .04
# Without an opening count, the weighted shares and the count may differ by this much (a year of buybacks or issuance).
SHARE_ANCHOR_LOOSE = .05
# Weighted diluted shares sit above basic by the dilution; used only where no basic count is tagged.
SHARE_ANCHOR_DILUTION = .03
SHARE_ANCHOR_NAMES = ('weighted_basic', 'weighted_basic_and_diluted')


def share_anchor_check(count, references, prior=None, splits=(), from_cover=False):
    """{'outcome', 'anchor', 'ratio', ...}: whether the year's weighted shares bear out the year-end ``count``.

    The weighted basic shares of the income statement count every class the filing counts in earnings per share, and
    they do not come from the balance sheet: the count must agree with them to what the year's buybacks and issuance can
    explain, that is, the weighted shares lie between the prior year-end count (``prior``) and this one, within
    SHARE_ANCHOR_MARGIN of the count, or within SHARE_ANCHOR_LOOSE of it where no prior count is known. 'passed' only
    against such an anchor; with no weighted shares the cover count is used (it is a registrant's own common shares:
    a class that is not registered is not in it), unless the count was taken from the cover; with neither the outcome is
    'not run'. A reading on another split's basis is 'not checked' on that ground.
    """
    if not count:
        return {'outcome': 'not run: no count'}
    count = float(count)
    factors = [factor for _, factor in splits or ()]
    # A weighted count tagged in thousands or millions without scaling (Hershey's 227,740, McDonald's 746) is no anchor.
    references = {name: ref for name, ref in references.items() if not (ref and ref.get('value') and any(
        abs(float(ref['value']) / count / scale - 1) <= .1 for scale in (1e-3, 1e-6, 1e3, 1e6)) and name != 'cover')}
    anchor = next(((name, references[name]) for name in SHARE_ANCHOR_NAMES if (references.get(name) or {}).get('value')), None)
    slack, below = SHARE_ANCHOR_MARGIN, SHARE_ANCHOR_BELOW
    loose = SHARE_ANCHOR_LOOSE
    if anchor is None and (references.get('weighted_diluted') or {}).get('value'):
        anchor = ('weighted_diluted', references['weighted_diluted'])
        loose += SHARE_ANCHOR_DILUTION
        slack += SHARE_ANCHOR_DILUTION
        below += SHARE_ANCHOR_DILUTION
    if anchor is None:
        cover = references.get('cover')
        if cover and cover.get('value') and not from_cover:
            anchor, loose, slack = ('cover', cover), SHARE_ANCHOR_LOOSE, SHARE_ANCHOR_MARGIN
        else:
            return {'outcome': 'not run: no weighted shares or independent cover count to check against'}
    name, ref = anchor
    value = float(ref['value'])
    ratio = value / count
    out = {'anchor': name, 'anchor_value': _plain(Decimal(str(ref['value']))), 'ratio_to_count': round(value / count, 4)}
    prior = float(prior) if prior else None
    if prior:
        out['prior_count'] = _plain(Decimal(str(prior)))

    def fits(figure):
        gap = figure / count - 1
        if -below <= gap <= slack:
            return True
        if prior:
            return min(prior, count) * (1 - below) <= figure <= max(prior, count) * (1 + slack)
        return abs(gap) <= loose

    ratio = value / count
    if fits(value):
        return dict(out, outcome='passed')
    for factor in factors:
        # The anchor read on another stock split's basis than the count (the record restates the weighted shares, the
        # count is as the year's own filing reported it).
        if fits(value / factor) or fits(value * factor):
            return dict(out, outcome='passed', split_basis_factor=factor)
    return dict(out, outcome='warning: ' + (
        f'the year\'s {name.replace("_", " ")} shares ({value:,.0f}) are {ratio - 1:+.1%} from the count ({count:,.0f})' +
        (f', outside the range from the prior year-end count ({prior:,.0f}) to this one' if prior else
         f', more than {loose:.0%} apart') +
        ': buybacks and issuance do not explain it, ' + (
            'so a class of shares that earns in the EPS may be missing from the count, or the count is not the year-end count.'
            if ratio > 1 else
            'so the count may hold a class that is not in the EPS denominator (voting-only or paired shares, or shares that '
            'do not earn), or it is not the year-end count.')))


EXCHANGEABLE_CLASS = re.compile(r'Exchangeable|ExchangeableEquivalent', re.I)
NON_ECONOMIC_CLASS = re.compile(r'Voting|Proxy', re.I)


def exchangeable_shares(face, day):
    """[(concept, value)] of the exchangeable-share classes the balance sheet's parenthetical (or the balance sheet)
    presents as outstanding on ``day`` (lululemon's ext:ExchangeableStockSharesOutstanding): shares exchangeable for
    common one for one, which the filing may count with common in its earnings per share. A special voting class, which
    carries no economic rights, is never one."""
    found = []
    index = (face or {}).get('_index')
    if index is None:
        return found
    for kind in ('balance_parenthetical', 'balance', 'equity_parenthetical'):
        for concept in sorted(_face_concepts(face, kind) or ()):
            local = _local(concept)
            if not (EXCHANGEABLE_CLASS.search(local) and re.search(r'Shares?Outstanding$', local)) or NON_ECONOMIC_CLASS.search(local):
                continue
            cell = index.plain.get((concept, (None, day)))
            if cell and cell[1] == 'shares' and cell[0] and cell[0] > 0 and concept not in [c for c, _ in found]:
                found.append((concept, cell[0]))
            elif not cell:
                # Presented by class of stock, one cell per class (Molson Coors' Class A and Class B exchangeable shares): each
                # class is one exchangeable class, counted if the weighted shares count them.
                for dims, (value, unit) in sorted((index.dimensioned.get((concept, (None, day))) or {}).items(),
                                                  key=lambda item: sorted(map(str, item[0]))):
                    if len(dims) != 1 or unit != 'shares' or not value or value <= 0 or \
                            not re.search(r'ClassOfStock', _local(next(iter(dims))[0])):
                        continue
                    member = _local(next(iter(dims))[1])
                    if NON_ECONOMIC_CLASS.search(member) or PREFERRED_CLASS.search(member):
                        continue
                    found.append((f'{concept}#{member}', value))
    return found


def share_bracket(count, references, splits=()):
    """None where the count lies between the year's weighted shares and the cover count (within 3%), or where both
    are not known; else the reason. Independent of the count's own source: the weighted shares come from the income
    statement and the cover from the cover page. A count with the treasury shares left in (Simon's 343m against
    326m weighted and 325m on the cover) is above both."""
    weighted = next((references[name] for name in ('weighted_basic', 'weighted_basic_and_diluted', 'weighted_diluted')
                     if (references.get(name) or {}).get('value')), None)
    cover = references.get('cover')
    if not count or not weighted or not (cover or {}).get('value'):
        return None
    values = [float(weighted['value']), float(cover['value'])]
    low, high = min(values) / (1 + SHARE_BRACKET_MARGIN), max(values) * (1 + SHARE_BRACKET_MARGIN)
    count = float(count)
    if low <= count <= high:
        return None
    for _, factor in splits or ():
        if any(low <= count * f <= high for f in (factor, 1 / factor)):
            return None
    return (f'The count {count:,.0f} is outside the range of the year\'s weighted shares ({float(weighted["value"]):,.0f}, '
            f'{weighted["concept"]}) and the cover count ({float(cover["value"]):,.0f} on {cover.get("date")}), by more '
            f'than {SHARE_BRACKET_MARGIN:.0%}: a count read from the statements must lie between the year\'s average and '
            'the next count, so it is not carried.')


def _cover_reference(dei, day, as_of):
    best = None
    record = (dei or {}).get('EntityCommonStockSharesOutstanding') or {}
    for row in ((record.get('units') or {}).get('shares') or []):
        if not isinstance(row, dict) or not _day(row.get('end')) or not _day(row.get('filed')) or _number(row.get('val')) is None:
            continue
        if as_of and row['filed'] > as_of:
            continue
        days = _days(day, row['end'])
        if days is not None and 0 <= days <= 100 and (best is None or row['end'] < best['end']):
            best = row
    return {'value': best['val'], 'date': best['end'], 'concept': 'dei:EntityCommonStockSharesOutstanding',
            'accession': best['accn']} if best else None


def share_tie(count, references, splits=()):
    """None where the count ties to a reference (within 15%, or by the ratio of one of the issuer's stock ``splits``),
    else the reason it does not."""
    known = {name: ref for name, ref in references.items() if ref and ref.get('value')}
    if count is not None and Decimal(str(count)) <= 0:
        return f'The count is {_plain(count):,}: zero shares is not the number of shares outstanding, and it is not carried.'
    if not count or not known:
        return None
    factors = [factor for _, factor in splits or ()]
    misses = []
    for name, ref in known.items():
        ratio = float(count) / float(ref['value'])
        if abs(ratio - 1) <= SHARE_TIE_TOLERANCE or any(
                abs(ratio / factor - 1) <= .02 or abs(ratio * factor - 1) <= .02 for factor in factors):
            return None
        misses.append(f'{ref["value"]:,} ({name.replace("_", " ")}, {ref.get("date") or ref.get("accession")})')
    return (f'The count {_plain(count):,} is more than {SHARE_TIE_TOLERANCE:.0%} away from ' + ' and '.join(misses) +
            ', and no split explains it: it is not the number of shares outstanding, and it is not carried.')


def _set(line, year, value, source):
    line['values'][year] = _plain(value)
    line['sources'][year] = source
    line.get('gap_reasons', {}).pop(year, None)


def _drop(line, year, reason):
    line['values'].pop(year, None)
    old = line['sources'].pop(year, None)
    line.setdefault('gap_reasons', {})[year] = reason
    return old


def _replacement(record, day, before, before_source):
    """What a balance-sheet reading replaced and why: both figures, the replaced reading's concept and filing, and the
    statement (role) the replacing figure was read in, which presents ``day`` as one of its columns."""
    named = before_source.get('concept') or before_source.get('derived') or 'the record'
    return {'companyfacts_basis': named, 'companyfacts_filing': before_source.get('accession') or before_source.get('filing'),
            'reason': (f'The balance sheet of {record.get("filing")} ({record.get("statement")}, '
                       f'{record.get("role") or "role not named"}) presents {day} as a column and reads {_plain(record["value"]):,}; '
                       f'the company-facts reading was {_plain(before):,} ({named}). The balance-sheet reading stands.')}


def _face_source(record, formula):
    return {'derived': formula, 'face_lines': record.get('lines', []), 'filing': record.get('filing'),
            'statement': record.get('statement'), **({'role': record['role']} if record.get('role') else {}),
            **({'statement_kind': record['statement_kind']} if record.get('statement_kind') else {}), **({'face_note': record['note']} if record.get('note') else {}),
            **({'lines_covered_by_a_total': record['lines_covered_by_a_total']} if record.get('lines_covered_by_a_total') else {}),
            **({'jev_check': record['jev_check']} if record.get('jev_check') else {})}


def _close(a, b):
    if a is None or b is None:
        return False
    a, b = Decimal(str(a)), Decimal(str(b))
    return abs(a - b) <= max(Decimal(1), Decimal('0.0005') * max(abs(a), abs(b)))


# A member of a balance-sheet line that is a captive finance arm (Ford Credit, GM Financial, Caterpillar's Financial
# Products, PACCAR's Financial Services); "Company excluding Ford Credit" is the other side, not the arm.
CAPTIVE_MEMBER = re.compile(r'Financ|Credit(?!Card)|Capital(?!Lease|Stock)|Leasing|Acceptance|Lending')
CAPTIVE_NOT = re.compile(r'Excluding|Excl|Other|Elimination|Corporate|Parent')
# A finance arm is an entity or a segment. A member of the debt-instrument axis, or one named for an arrangement, facility,
# agreement, note or loan, is a borrowing.
INSTRUMENT_AXES = re.compile(r'DebtInstrument|DebtType|DebtByType|FinancingArrangement|CreditFacilit|LineOfCredit|SecuredDebt|'
                             r'ShortTermDebtType|LongtermDebtType|LongTermDebtType|NotesPayable|DebtInstrumentName')
INSTRUMENT_MEMBER = re.compile(r'Arrangement|Agreement|Facilit|Instrument|Notes|Loan|Fuel|Warehouse|Debenture|Bond|Revolv|TermLoan')
PREFERENCE_CARRY_DAYS = 456   # a preference tagged on a nearby date counts for this long (fifteen months)


def captive_finance_debt(record):
    """{'value', 'members', 'basis'} of the debt a captive finance arm carries, from the members a face debt reading
    used (Ford Credit's 46,517 + 71,200 of Ford's 138,092 at 2021-12-31), or None."""
    total, members = Decimal(0), {}
    for line in record.get('lines') or []:
        detail = line.get('members') or {}
        if INSTRUMENT_AXES.search(_local(detail.get('axis') or '')):
            # A member of a debt-instrument axis is an instrument, not an entity (American's 'Fuel financing' arrangement).
            continue
        for member, value in (detail.get('members') or {}).items():
            if CAPTIVE_MEMBER.search(_local(member)) and not CAPTIVE_NOT.search(_local(member)) and \
                    not INSTRUMENT_MEMBER.search(_local(member)):
                total += Decimal(str(value))
                members.setdefault(member, Decimal(0))
                members[member] += Decimal(str(value))
    if not members:
        # Debt lines the balance sheet names for the finance arm's own funding: non-recourse notes, securitization or
        # asset-backed debt, a finance subsidiary's (CarMax's non-recourse notes payable of CarMax Auto Finance).
        lines = {}
        for line in record.get('lines') or []:
            if ARM_DEBT_LINE.search(_local(line['concept'])) and not line.get('members'):
                lines[line['concept']] = lines.get(line['concept'], Decimal(0)) + Decimal(str(line['value']))
        if not lines:
            return None
        arm = sum(lines.values(), Decimal(0))
        whole = Decimal(str(record['value'])) if record.get('value') is not None else None
        return {'value': _plain(arm), 'lines': {concept: _plain(value) for concept, value in sorted(lines.items())},
                **({'operating_company_debt': _plain(whole - arm)} if whole is not None else {}),
                'basis': ('The debt lines the balance sheet names for the finance arm\'s own funding (' + ', '.join(
                    f'{_local(concept)} {_plain(value):,}' for concept, value in sorted(lines.items())) +
                    ')' + (f'; the rest, {_plain(whole - arm):,}, is the operating company\'s' if whole is not None else '') + '.')}
    return {'value': _plain(total), 'members': {member: _plain(value) for member, value in sorted(members.items())},
            'basis': 'The debt of the finance arm, from the members the balance sheet presents the debt lines by.'}


ARM_DEBT_LINE = re.compile(r'NonRecourse|Securitiz|AssetBacked|ReceivablesBacked|WarehouseFacilit|FinanceSubsidiar|FinancingSubsidiar|'
                           r'FinancialServices(?:Debt|Notes)|CaptiveFinanc', re.I)


def _later_statement(faces, face, day, reader, kinds=('equity', 'balance')):
    """The latest reading of ``day`` by ``reader(face, day, kind)`` in a filing after ``face`` (an equity statement's
    opening balance, restated): the latest presented value wins over the balance sheet that first presented it."""
    best = None
    for other in faces.values():
        if (other.get('filed') or '') <= (face.get('filed') or '') or other is face:
            continue
        for kind in kinds:
            found = reader(other, day, kind)
            if found and (best is None or (other.get('filed') or '') > (best.get('filed') or '')):
                best = found
                break
    return best


def _preference_on(faces, gaap, day, as_of, own=None):
    """(value, source) of the aggregate liquidation preference on ``day``: the date's own annual report first, then
    every other annual report's instance (latest first), then the record (any 10-K or 10-Q); or (None, None)."""
    ordered = sorted(faces.values(), key=lambda face: (face.get('report_date') != day, face is not own,
                                                       ''.join(chr(255 - ord(char)) for char in (face.get('filed') or ''))))
    for face in ordered:
        value, how = _instance_preference(face, day)
        if value:
            return value, {'filing': face['accession'], 'filed': face.get('filed'), 'basis': how}
    row = _instant_row(gaap, ('PreferredStockLiquidationPreferenceValue',), day, as_of)
    if row and row[1]['val']:
        return Decimal(str(row[1]['val'])), {'filing': row[1]['accn'], 'filed': row[1]['filed'], 'basis': 'company facts'}
    return None, None


def _preferred_shares(faces, gaap, day, as_of):
    for face in faces.values():
        value = face['_index'].plain.get(('us-gaap:PreferredStockSharesOutstanding', (None, day)))
        if value is not None:
            return value[0]
    for face in faces.values():
        # Preferred shares outstanding presented by class only (AT&T's series).
        by_class = _class_cells(face['_index'], 'us-gaap:PreferredStockSharesOutstanding', day)
        if by_class and 'all' not in by_class:
            return sum((Decimal(str(value)) for value in by_class.values()), Decimal(0))
    row = _instant_row(gaap, ('PreferredStockSharesOutstanding',), day, as_of, 'shares')
    return Decimal(str(row[1]['val'])) if row else None


def _nearest_preference(faces, gaap, day, as_of):
    """(value, date, source) of the preference tagged on the nearest other date within fifteen months, on the same
    number of preferred shares where both dates tag one; or (None, None, None)."""
    dates = set()
    for face in faces.values():
        for (concept, period) in list(face['_index'].plain) + list(face['_index'].dimensioned):
            if concept == 'us-gaap:PreferredStockLiquidationPreferenceValue' and period[0] is None:
                dates.add(period[1])
    for _, row in _rows(gaap, 'PreferredStockLiquidationPreferenceValue', as_of=as_of, forms=ANNUAL_FORMS | {'10-Q', '10-Q/A'}):
        if 'start' not in row:
            dates.add(row['end'])
    shares = _preferred_shares(faces, gaap, day, as_of)
    for other in sorted(dates, key=lambda when: abs(_days(day, when) or 10 ** 6)):
        if other == day or abs(_days(day, other) or 10 ** 6) > PREFERENCE_CARRY_DAYS:
            continue
        theirs = _preferred_shares(faces, gaap, other, as_of)
        if shares is not None and theirs is not None and shares != theirs:
            continue
        value, source = _preference_on(faces, gaap, other, as_of)
        if value:
            return value, other, source
    return None, None, None


def _earlier_if_unreadable(record, faces, day, reader):
    """The latest balance sheet's reading, or, where it cannot be read, the next latest one presenting the date that
    can, with the reason the latest could not (``latest_face_unreadable``)."""
    if record['status'] == 'read':
        return record
    latest = _faces_for(faces, day)[:1]
    for other in _faces_for(faces, day)[1:]:
        if latest and _basis_changed(latest[0], other, day):
            # The later filing presents the date with other totals: the earlier filing's figures were replaced, not
            # misread (a reverse merger's shell, an entity that changed in a business combination). They are not carried.
            return dict(record, reason=(f'{record.get("reason")} The earlier filing {other["accession"]} presents {day} with '
                                        f'different totals from the latest ({latest[0]["accession"]}): the reporting entity or basis '
                                        'changed, so its figures are not carried.'), reporting_basis_changed=other['accession'])
        found = reader(other)
        if found['status'] == 'read' and not found.get('zero_basis'):
            return dict(found, latest_face_unreadable={'filing': record.get('filing'), 'reason': record.get('reason')})
    return record


def _basis_changed(latest, other, day):
    """Whether two balance sheets present ``day`` with different totals (total assets, else total liabilities and equity):
    the later one replaced the earlier one's figures rather than restating a line."""
    for concept in ('us-gaap:Assets', 'us-gaap:LiabilitiesAndStockholdersEquity'):
        try:
            a, _ = _face_read(latest, 'balance', concept, (None, day))
            b, _ = _face_read(other, 'balance', concept, (None, day))
        except ValueError:
            continue
        if a is None or b is None:
            continue
        return abs(Decimal(str(a)) - Decimal(str(b))) > max(Decimal(1), abs(Decimal(str(a))) * Decimal('0.005'))
    return False


REDEEMABLE_NCI = re.compile(r'Redeemable|TemporaryEquity', re.I)


def _face_noncontrolling_line(line, year, day, face, faces):
    """Noncontrolling interests on ``day`` as the balance sheet presents them: the equity line (MinorityInterest) plus the
    redeemable noncontrolling interests presented between liabilities and equity, both a subsidiary's outside holders'
    claim. Where redeemable claims are presented the source says so (``redeemable_included``) and what the
    company-facts reading (the equity line alone) was. Returns the face_check status."""
    if not face:
        return 'unavailable'
    before = line['values'].get(year)
    record = _earlier_if_unreadable(face_noncontrolling(face, day), faces, day, lambda other: face_noncontrolling(other, day))
    if record['status'] != 'read' or record.get('zero_basis') or not record.get('value'):
        return 'unchecked'
    # Only lines that say they are a noncontrolling interest: the equity line, a redeemable noncontrolling interest, or a
    # line the filer labels so. A temporary-equity total "including the portion attributable to noncontrolling interests"
    # labelled 'Temporary equity' (Salesforce's convertible notes in 2012) is not one.
    labels = {item['concept']: item.get('text') or '' for item in _balance_lines(face)}
    kept = [item for item in record.get('lines', []) if not OWN_STOCK_LABEL.search(labels.get(item['concept'], '')) or
            NONCONTROLLING_LABEL.search(labels.get(item['concept'], ''))]
    record = dict(record, lines=kept) if len(kept) != len(record.get('lines', [])) else record
    kept = [item for item in record.get('lines', []) if re.match(r'^(?:MinorityInterest$|RedeemableNoncontrollingInterest)', _local(item['concept']))
            or (re.search(r'Noncontrolling|Minority', _local(item['concept'])) and 'IncludingPortion' not in _local(item['concept']))
            or NONCONTROLLING_LABEL.search(labels.get(item['concept'], ''))]
    if len(kept) != len(record.get('lines', [])):
        if not kept:
            return 'unchecked'
        record = dict(record, lines=kept, value=_plain(sum((Decimal(str(item['value'])) for item in kept), Decimal(0))))
    redeemable = [item['concept'] for item in record.get('lines', []) if REDEEMABLE_NCI.search(_local(item['concept']))]
    status = 'tied' if _close(before, record['value']) else 'replaced' if before is not None else 'face_only'
    if status == 'replaced' and not redeemable and abs(Decimal(str(before)) - Decimal(str(record['value']))) <= _half_unit(record['value']):
        status = 'tied'   # the same equity line to the precision of the statement's scale: the record's exact figure stands
    if status == 'tied':
        line['sources'][year] = dict(line['sources'].get(year) or {}, face_check={'status': 'tied'})
        return status
    own = line['sources'].get(year) or {}
    source = _face_source(record, 'face balance sheet: ' + ' + '.join(item['concept'] for item in record.get('lines', [])) or
                          'face balance sheet: noncontrolling interests')
    source['face_check'] = {'status': status, **({'companyfacts_reading': before, 'companyfacts_basis': own.get('concept') or 'the record'}
                                                 if status == 'replaced' else {})}
    if redeemable:
        source['redeemable_included'] = {
            'concepts': redeemable, 'value': _plain(sum((Decimal(str(item['value'])) for item in record['lines']
                                                          if REDEEMABLE_NCI.search(_local(item['concept']))), Decimal(0))),
            'basis': ('Redeemable noncontrolling interests, presented between liabilities and equity (temporary equity), are '
                      'the subsidiaries\' outside holders\' claim and are added to the noncontrolling interests in equity.')}
    for key in ('tagged_not_presented', 'basis', 'latest_face_unreadable'):
        if record.get(key):
            source[key] = record[key]
    _set(line, year, record['value'], source)
    return status


def _face_balance(lines, calendar, faces, gaap, as_of, currency, dei=None, splits=(), cik=0, issuer=None):
    """Balance-sheet headline lines taken from and tied to each year end's face balance sheet.

    total_debt (leases presented on their own lines excluded, as the derived line
    always has), cash_and_current_investments, equity, preferred_stock and
    shares_outstanding. Where the year's balance sheet was read, each value is the
    face figure, with ``face_check``: 'tied' (the company-facts reading agrees),
    'replaced' (it did not; it is kept as ``companyfacts_reading``), 'face_only',
    or 'restated_later' (a later filing restates the date and no later statement
    read presents it: the restated reading stands, the earlier face figure kept);
    where a face line cannot be read the year is a gap. A value is never zero by
    absence: a face reading of zero debt where the record carries debt is a gap.
    Equity is the latest statement presenting the date (an equity statement's
    opening balance restated in a later 10-K wins over the balance sheet that first
    presented it). Preferred stock is the claim: the liquidation preference where
    the carrying amount is par (a balance below the year's or next year's
    preferred dividends, or a preference tagged on the date above it), from the
    date's own filing first; with none on the date or within fifteen months, a gap.
    A captive finance arm's share of total debt is stated (``captive_finance_debt``).
    Where no balance sheet was read, company-facts rules apply and the check says
    'unavailable'. Returns a summary: per line, the count of each face_check status.
    """
    summary = defaultdict(Counter)
    cash = {'kind': 'instant', 'unit': currency, 'values': {}, 'sources': {}, 'gap_reasons': {},
            'basis': ('Cash and cash equivalents plus the short-term investments the balance sheet presents among current '
                      'assets (none on an unclassified balance sheet), restricted cash and equity stakes left out; from the '
                      'face balance sheet, else the record\'s cash plus current securities.')}
    lines['cash_and_current_investments'] = cash
    captive_kind = (issuer or {}).get('category') == 'captive_finance'
    for entry in calendar:
        year, day = str(entry['fiscal_year']), entry['end']
        face = _face_for(faces, day) if faces else None
        # Total debt.
        debt = lines['total_debt']
        before = debt['values'].get(year)
        if face:
            record = _earlier_if_unreadable(face_debt(face, day, leases=False), faces, day,
                                            lambda other: face_debt(other, day, leases=False))
            if record['status'] == 'read' and record.get('zero_basis') and before:
                record = {'status': 'gap', 'reason': (
                    f'The balance sheet of {face["accession"]} presents no debt on {day}, but the record carries '
                    f'{_plain(before):,} ({debt["sources"][year]["derived"]}): debt is not read as zero.')}
            if record['status'] == 'read':
                status = 'tied' if _close(before, record['value']) else 'replaced' if before is not None else 'face_only'
                source = _face_source(record, 'face balance sheet: ' + (' + '.join(
                    line['concept'] for line in record['lines']) or 'no debt line'))
                source['face_check'] = {'status': status, **({'companyfacts_reading': before,
                                                               'companyfacts_basis': debt['sources'][year]['derived']}
                                                              if status == 'replaced' else {})}
                for key in ('zero_basis', 'not_added', 'latest_face_unreadable', 'segment_details_left_out', 'includes_finance_leases',
                            'read_by_label', 'mixed_lines_left_out', 'mixed_lines_basis', 'totals_over_lines_left_out'):
                    if record.get(key):
                        source[key] = record[key]
                captive = captive_finance_debt(record)
                if captive or (captive_kind and record['value']):
                    source['captive_finance_debt'] = captive or {
                        'value': None, 'basis': ('Consolidated debt includes the captive finance arm\'s; no debt line or '
                                                 'member of the balance sheet names the arm\'s debt (none is non-recourse, '
                                                 'securitization or asset-backed, or a finance subsidiary\'s), so it is not '
                                                 'separated here. ' + ((issuer or {}).get('category_basis') or ''))}
                _set(debt, year, record['value'], source)
            else:
                status = 'gap'
                _drop(debt, year, record['reason'])
        else:
            status = 'unavailable'
            if before is not None:
                parts = debt['sources'][year]['derived']
                schedule = _instant_row(gaap, ('LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths',), day, as_of, currency)
                if schedule and schedule[1]['val'] > 0 and not {'debt_current', 'long_term_debt_current'} & set(parts.split(' + ')):
                    status = 'gap'
                    _drop(debt, year, f'Total debt would leave out current maturities: the maturity schedule shows '
                                      f'{_plain(schedule[1]["val"]):,} due within twelve months on {day} '
                                      f'({schedule[1]["accn"]}), but no current-maturities concept is tagged without a '
                                      'dimension, and the face balance sheet was not read.')
                else:
                    debt['sources'][year]['face_check'] = {'status': 'unavailable'}
        summary['total_debt'][status] += 1
        # Cash and current investments.
        if face:
            record = _earlier_if_unreadable(face_cash(face, day), faces, day, lambda other: face_cash(other, day))
            if record['status'] == 'read':
                source = _face_source(record, 'face balance sheet: ' + ' + '.join(line['concept'] for line in record['lines']))
                for key in ('cash_line_basis', 'latest_face_unreadable', 'segment_details_left_out', 'totals_over_lines_left_out',
                            'cash_lines_left_out', 'restricted_holdings_left_out', 'restricted_holdings_basis',
                            'restricted_parts_in_figure'):
                    if record.get(key):
                        source[key] = record[key]
                if source.get('restricted_parts_in_figure') and not any(item.get('subtracted') for item in record['lines']):
                    _warn(cash, year, 'restricted_in_cash', (
                        'The figure includes ' + ', '.join(source['restricted_parts_in_figure']) + ', which the balance sheet labels '
                        'restricted, retained or pledged, and no separate line shows the part to leave out: cash and current '
                        'investments may include money that cannot settle claims.'))
                before = lines['cash']['values'].get(year)
                own = (lines['cash_and_short_term_investments']['values'].get(year) if
                       lines['cash_and_short_term_investments']['values'].get(year) is not None else
                       (before + (lines['securities_current']['values'].get(year) or 0)) if before is not None else None)
                status = 'tied' if _close(own, record['value']) else 'replaced' if own is not None else 'face_only'
                source['face_check'] = {'status': status, **({'companyfacts_reading': own} if status == 'replaced' else {})}
                if status == 'replaced':
                    own_source = (lines['cash_and_short_term_investments']['sources'].get(year) if
                                  lines['cash_and_short_term_investments']['values'].get(year) is not None else
                                  lines['cash']['sources'].get(year)) or {}
                    source['face_check'].update(_replacement(record, day, own, own_source))
                _set(cash, year, record['value'], source)
            else:
                _drop(cash, year, record['reason'])
                status = 'gap'
        else:
            total = lines['cash_and_short_term_investments']['values'].get(year)
            own = lines['cash']['values'].get(year)
            securities = lines['securities_current']['values'].get(year)
            if total is not None:
                _set(cash, year, total, {'derived': 'cash_and_short_term_investments', 'face_check': {'status': 'unavailable'}})
            elif own is not None:
                _set(cash, year, own + (securities or 0), {'derived': 'cash' + (' + securities_current' if securities else ''),
                                                           'face_check': {'status': 'unavailable'}})
                if securities:
                    # No balance sheet was read, so the securities part's label cannot be seen: it may be a restricted, retained
                    # or pledged holding (Carvana's beneficial interests in securitizations, tagged as available-for-sale debt).
                    _warn(cash, year, 'restricted_in_cash', (
                        f'Cash and current investments add current securities of {_plain(Decimal(str(securities))):,} read from the record '
                        f'without a balance sheet: the parts cannot be seen, so the securities may include holdings the filer labels '
                        'restricted, retained or pledged.'))
            status = 'unavailable'
        summary['cash_and_current_investments'][status] += 1
        # Noncontrolling interests: the equity line and the redeemable claims presented between liabilities and equity.
        status = _face_noncontrolling_line(lines['noncontrolling_interest'], year, day, face, faces)
        summary['noncontrolling_interest'][status] += 1
        # Equity attributable to the parent: the latest statement presenting the date.
        equity = lines['equity']
        before = equity['values'].get(year)
        reading = equity['sources'].get(year) or {}
        if face:
            record = face_equity(face, day)
            later = _later_statement(faces, face, day, equity_statement_parent, kinds=('equity',)) if record else None
            if later and record and not _close(later['value'], record['value']):
                later = dict(later, restates={'value': record['value'], 'filing': record['filing'],
                                              'statement': record['statement']})
                record = later
            elif later:
                record = dict(record, also_presented_by=later['filing'])
            if record:
                later_reading = (before is not None and not _close(before, record['value']) and reading.get('filed') and
                                 reading['filed'] > (record.get('filed') or ''))
                if later_reading:
                    # A later filing restates the date and no later statement read presents it: the restatement stands.
                    status = 'restated_later'
                    source = dict(reading)
                    source['face_check'] = {'status': status, 'earlier_face_reading': record['value'],
                                            'earlier_face_filing': record['filing'], 'earlier_face_statement': record['statement']}
                    equity['sources'][year] = source
                else:
                    status = 'tied' if _close(before, record['value']) else 'replaced' if before is not None else 'face_only'
                    source = dict(reading) if status == 'tied' else _face_source(
                        record, record.get('basis') or f'face {record["statement_kind"]}: us-gaap:StockholdersEquity')
                    source.update(statement=record['statement'], filing=record['filing'])
                    if record.get('restates'):
                        source['restates_earlier_face'] = record['restates']
                    source['face_check'] = {'status': status, **({'companyfacts_reading': before} if status == 'replaced' else {})}
                    _set(equity, year, record['value'], source)
            else:
                status = 'unchecked'
        else:
            status = 'unavailable'
            if before is None and lines['equity_including_noncontrolling']['values'].get(year) is not None:
                total = lines['equity_including_noncontrolling']['values'][year]
                minority = lines['noncontrolling_interest']['values'].get(year)
                _set(equity, year, total - (minority or 0), {
                    'derived': 'equity_including_noncontrolling' + (' - noncontrolling_interest' if minority is not None else
                                                                   ' (no noncontrolling interest is tagged)'),
                    'face_check': {'status': 'unavailable'}})
        summary['equity'][status] += 1
        # Preferred stock: the claim ahead of common equity.
        preferred = lines['preferred_stock']
        before = preferred['values'].get(year)
        dividends = lines['preferred_dividends']['values'].get(year)
        dividends = Decimal(str(dividends)) if dividends else None
        if face:
            elsewhere = _instant_row(gaap, PREFERRED_BALANCES, day, as_of, currency)
            # Evidence of preferred stock outstanding on the date: the record's reading, any report's tag on the date, or
            # preferred dividends in the year (Kraft Heinz's $900m in 2015 on preferred it presents as temporary equity).
            evidence = before or (elsewhere[1]['val'] if elsewhere and elsewhere[1]['val'] else None) or dividends
            record = face_preferred(face, day, evidence)
            if record['status'] == 'read':
                carrying = Decimal(str(record.get('carrying_value') or 0))
                preference, where = (Decimal(str(record['liquidation_preference'])), {'filing': face['accession'], 'basis': 'face'}) \
                    if record.get('liquidation_preference') is not None else _preference_on(faces, gaap, day, as_of, face)
                if preference is not None and dividends is not None and preference < dividends:
                    # A preference below the year's dividends is mis-scaled (Broadcom's fiscal 2021 10-K tags its 2020
                    # preference as $3,738,000), not the claim.
                    record = dict(record, preference_refused=(f'A liquidation preference of {_plain(preference):,} is tagged, '
                                                              f'below the year\'s preferred dividends of {_plain(dividends):,}.'))
                    record.pop('liquidation_preference', None)
                    record['value'] = record.get('carrying_value')
                    preference, where = _preference_on({key: other for key, other in faces.items() if other is not face},
                                                       gaap, day, as_of)
                    if preference is not None and preference < dividends:
                        preference = None
                if preference is not None and preference > carrying and carrying * 100 < preference:
                    # A preference a hundred times the carrying amount needs the year's or the next year's preferred
                    # dividends to confirm it: Bristol-Myers tags $50m for 2,953 shares of $2 convertible preferred whose
                    # liquidation value is $50 a share (the per-share figure in millions), and pays no tagged dividends.
                    following = lines['preferred_dividends']['values'].get(str(int(year) + 1))
                    if not (dividends and dividends > 0) and not (following and following > 0):
                        record = dict(record, preference_refused=(
                            f'A liquidation preference of {_plain(preference):,} is tagged, far above the carrying amount of '
                            f'{_plain(carrying):,}, but no preferred dividends are tagged for fiscal {year} or the next year: '
                            'not confirmed as the claim; the carrying amount stands.'))
                        record.pop('liquidation_preference', None)
                        record['value'] = record.get('carrying_value')
                        preference = None
                # Par only for an instrument outstanding at the date: a carrying amount, or preferred shares outstanding
                # (MetLife's $0.01 par rounds to zero); a redeemed or converted one (Danaher 2023) is none.
                shares_out = _preferred_shares(faces, gaap, day, as_of)
                outstanding = carrying > 0 or (shares_out is not None and shares_out > 0)
                # Par where the dividends exceed the carrying amount (AT&T's series at $1 par round to 0 beside 202m of
                # dividends); a nil carrying amount with no dividends and no confirmed preference stands (Bristol-Myers'
                # 2,953 shares of $2 convertible preferred, about $0.15m).
                par = outstanding and dividends is not None and dividends > carrying
                if preference is not None and preference > carrying:
                    record = dict(record, value=_plain(preference), liquidation_preference=_plain(preference),
                                  preference_source=where, basis=(
                                      'The aggregate liquidation preference, above the carrying amount the balance sheet '
                                      'presents (par value, the proceeds in paid-in capital): the claim ahead of common equity.'))
                elif par and next((why for other in [face] + list(faces.values()) for why in [_class_preference_gap(other, day)]
                                   if why), None):
                    why = next(why for other in [face] + list(faces.values()) for why in [_class_preference_gap(other, day)] if why)
                    record = {'status': 'gap', 'reason': (
                        f'Preferred stock is carried at {_plain(carrying):,} on {day}, below the preferred dividends: par value, '
                        'not the claim; ' + why + ' The claim is not read from another date.')}
                elif par:
                    value, when, where = _nearest_preference(faces, gaap, day, as_of)
                    if value and value > carrying:
                        record = dict(record, value=_plain(value), liquidation_preference=_plain(value), preference_source=where,
                                      preference_date=when, basis=(
                                          f'Carried at {_plain(carrying):,}, ' + (f'below the preferred dividends of {_plain(dividends):,}'
                                          if dividends is not None else f'with {_plain(shares_out):,} preferred shares outstanding') +
                                          f': par value. The liquidation preference tagged on {when}, the nearest date (same '
                                          'preferred shares outstanding where both dates tag them), is the claim.'))
                    else:
                        record = {'status': 'gap', 'reason': (
                            f'Preferred stock is carried at {_plain(carrying):,} on {day}, ' +
                            (f'below the fiscal {year} preferred dividends of {_plain(dividends):,}' if dividends is not None and dividends > carrying
                             else f'with {_plain(shares_out):,} preferred shares outstanding') +
                            ': that is par value, not the claim, and no liquidation preference is tagged on the date or within '
                            'fifteen months (nor a preference per share for every class with shares).')}
            if record['status'] == 'read' and record.get('zero_basis') and evidence and evidence is not dividends:
                record = {'status': 'gap', 'reason': (
                    f'The balance sheet of {face["accession"]} presents no preferred stock on {day}, but the record carries '
                    f'{_plain(evidence):,} on the date' + (f' ({elsewhere[1]["form"]} {elsewhere[1]["accn"]})' if elsewhere and not before else '') +
                    ': preferred stock is not read as zero.')}
            if record['status'] == 'read':
                status = 'tied' if _close(before or 0, record['value']) else 'replaced' if before is not None else 'face_only'
                source = _face_source(record, record.get('basis') or ('face balance sheet: carrying amount' if record['lines']
                                                                      else 'face balance sheet: no preferred stock line'))
                source.update(carrying_value=record.get('carrying_value'),
                              liquidation_preference=record.get('liquidation_preference'),
                              face_check={'status': status, **({'companyfacts_reading': before} if status == 'replaced' else {})})
                for key in ('preference_source', 'preference_date', 'zero_basis', 'liquidation_preference_basis', 'preference_refused'):
                    if record.get(key):
                        source[key] = record[key]
                if not record.get('liquidation_preference') and record['value']:
                    source['claim_note'] = ('Carried at its carrying amount; no liquidation preference is tagged, so the '
                                            'claim ahead of common equity may differ.')
                _set(preferred, year, record['value'], source)
            else:
                status = 'gap'
                _drop(preferred, year, record['reason'])
        else:
            status = 'unavailable'
            preference = lines['preferred_stock_liquidation_preference']['values'].get(year)
            if before is None:
                # Preferred stock tagged on the year-end date only in a later 10-Q (Procter & Gamble: its 10-K
                # tags it by class of stock alone).
                row = _instant_row(gaap, PREFERRED_BALANCES, day, as_of, currency)
                if row and row[1]['val']:
                    before = row[1]['val']
                    _set(preferred, year, before, {'concept': 'us-gaap:' + row[0], 'accession': row[1]['accn'],
                                                   'form': row[1]['form'], 'filed': row[1]['filed'],
                                                   'filing_url': filing_index_url(cik, row[1]['accn']),
                                                   'face_check': {'status': 'unavailable'}})
            if preference is not None and preference > (before or 0):
                _set(preferred, year, preference, {
                    'derived': 'preferred_stock_liquidation_preference', 'carrying_value': before,
                    'basis': ('The liquidation preference, above the carrying amount (par value): the claim ahead of '
                              'common equity.'), 'face_check': {'status': 'unavailable'}})
            elif dividends is not None and before and Decimal(str(before)) < dividends:
                status = 'gap'
                _drop(preferred, year, (f'Preferred stock is carried at {_plain(before):,} on {day}, below the preferred '
                                        f'dividends of {_plain(dividends):,}: that is par value, not the claim, and no '
                                        'liquidation preference is tagged on the date.'))
        summary['preferred_stock'][status] += 1
        # Shares outstanding.
        shares = lines['shares_outstanding']
        before = shares['values'].get(year)
        references = _share_references(gaap, dei, day, as_of, faces)
        # The latest balance sheet presenting the date may leave its share counts to the year it is for (Ford's
        # parenthetical): the latest one presenting the counts on the date, else the date's own.
        share_face = next((other for other in _faces_for(faces, day) if face_share_parts(other, day)), face) if face else None
        counted = outstanding_shares(gaap, day, as_of, share_face, references, splits)
        if counted and counted.get('value') is not None and face:
            counted = _with_exchangeable(counted, faces, day, references)
        if counted and counted.get('status') == 'gap':
            _drop(shares, year, counted['reason'])
            status = 'gap'
        elif counted and counted.get('value') is not None:
            value = counted['value']
            # A count that leaves out classes with no earnings per share (an Up-C's paired class) is not the cover count's
            # (which lists every class): it is tied to the weighted shares by _class_count, and checked here against them only.
            # A count that includes units counted as converted is not the basic weighted shares' (which count the earning
            # classes only): the diluted weighted shares, which assume the exchange, and the cover count are its references.
            own = {name: ref for name, ref in references.items() if not name.startswith('weighted_basic')} \
                if counted.get('units_counted_as_converted') else references
            miss = None if counted.get('classes_left_out') else (share_tie(value, own, splits) or share_bracket(value, own, splits))
            changed = before is not None and not _close(before, value)
            status = ('replaced' if changed else 'face_only' if before is None else 'tied') if face else 'unavailable'
            if not changed and before is not None and _trailing_zeros(value) < _trailing_zeros(before):
                # The same count to more digits (Caterpillar tags 465,300,000; issued less treasury is 465,287,332).
                changed = True
                counted = dict(counted, basis=counted['basis'] + ' The record\'s own count is the same rounded.')
            if miss:
                _drop(shares, year, miss)
                status = 'gap'
            elif changed or before is None or counted['status'] in ('derived', 'classes', 'cover_count'):
                old = shares['sources'].get(year) or {}
                factor = 1.0
                for filed, split in splits:
                    if counted.get('filed') and counted['filed'] < filed:
                        factor *= split
                source = {'derived': counted['basis'], 'parts': counted['parts'],
                          **({'filing': (share_face or face)['accession']} if face else {}),
                          **({'jev_check': counted['jev_check']} if counted.get('jev_check') else {}),
                          'face_check': {'status': status, **({'companyfacts_reading': before,
                                                               'companyfacts_concept': old.get('concept')} if changed else {})}}
                if factor != 1.0:
                    source['split_factor_to_latest_basis'] = snap_split(factor)
                source['share_checks'] = share_checks(value, references, day, counted.get('equity_statement'))
                if counted.get('ambiguous_treasury'):
                    source['ambiguous_treasury'] = counted['ambiguous_treasury']
                if counted.get('classes_ambiguous'):
                    source['classes_ambiguous'] = counted['classes_ambiguous']
                if counted.get('exchangeable_not_added'):
                    source['exchangeable_not_added'] = counted['exchangeable_not_added']
                if counted.get('source_date'):
                    source['count_date_note'] = (f'The count is the cover count dated {counted["source_date"]}, not the balance-sheet '
                                                 f'date {day}.')
                if counted.get('label_precision'):
                    source['label_precision'] = counted['label_precision']
                _set(shares, year, value, source)
                shares.setdefault('values_split_adjusted', {})[year] = _plain(
                    (Decimal(str(value)) * Decimal(str(source.get('split_factor_to_latest_basis', 1)))).quantize(Decimal(1)))
            else:
                shares['sources'][year]['face_check'] = {'status': status}
                shares['sources'][year]['share_checks'] = share_checks(value, references, day, counted.get('equity_statement'))
        else:
            status = 'unavailable'
            if before is not None:
                miss = share_tie(before, references, splits) or share_bracket(before, references, splits)
                if miss:
                    _drop(shares, year, miss)
                    status = 'gap'
        if year not in shares['values']:
            shares.get('values_split_adjusted', {}).pop(year, None)
        elif counted and counted.get('exchangeable_not_added'):
            _warn(shares, year, 'share_class', counted['exchangeable_not_added'])
        elif counted and counted.get('classes_ambiguous'):
            _warn(shares, year, 'unit_claim', counted['classes_ambiguous'])
            _warn(lines['noncontrolling_interest'], year, 'unit_claim', counted['classes_ambiguous'])
        elif counted and counted.get('ambiguous_treasury'):
            _warn(shares, year, 'treasury_choice', counted['ambiguous_treasury'] + ' The count was chosen by nearness and may hold '
                                                                                   'or leave out the treasury shares.')
        summary['shares_outstanding'][status] += 1
    _share_anchors(lines['shares_outstanding'], calendar, splits)
    for year, source in lines['shares_outstanding']['sources'].items():
        left = (source.get('parts') or {}).get('left_out')
        converted = (source.get('parts') or {}).get('units_counted_as_converted')
        nci = lines['noncontrolling_interest']
        if converted and nci['values'].get(year) is not None:
            # The equity-line noncontrolling interest is the units' claim; a redeemable claim the line also carries is not.
            nci_source = nci['sources'].setdefault(year, {})
            redeemable = (nci_source.get('redeemable_included') or {}).get('value') or 0
            claim = Decimal(str(nci['values'][year])) - Decimal(str(redeemable))
            nci_source['units_claim_in_share_count'] = {
                'value': _plain(claim), 'shares_counted': converted, 'basis': (
                    'The shares outstanding line counts these shares, whose holders also own units of the operating subsidiary, as if '
                    'converted; this much of the noncontrolling interest is the units\' claim, and an equity bridge that divides by that '
                    'count does not subtract it again.')}
        elif left and nci['values'].get(year) is not None:
            nci['sources'].setdefault(year, {})['holders_not_in_share_count'] = {
                'shares_left_out': left, 'basis': (
                    'These shares have no earnings per share and are left out of the shares outstanding line; their holders\' claim '
                    'is this noncontrolling interest, so a per-share bridge that subtracts it divides by the count without them.')}
            searched = (source.get('parts') or {}).get('units_statement_searched') or ''
            message = (f'The shares {", ".join(left)} ({", ".join(f"{value:,}" for value in left.values())}) have no earnings per share and are '
                       f'left out of the count. {searched} Their claim is the noncontrolling interest at book and may be understated.')
            _warn(lines['shares_outstanding'], year, 'unit_claim', message)
            _warn(nci, year, 'unit_claim', message)
    return {line: dict(counts) for line, counts in summary.items()}


def _with_exchangeable(counted, faces, day, references):
    """``counted`` plus the exchangeable shares the balance sheet presents beside common, where the year's weighted basic
    shares show the filing counts them with common (lululemon's 5,116,000 exchangeable shares, "the economic equivalent of
    common shares", are in its EPS denominator): the count with them lies nearer the weighted basic shares than the count
    without, and within SHARE_ANCHOR_LOOSE of them. Without that anchor nothing is added, and the count carries a note."""
    extras = next((found for other in _faces_for(faces, day) for found in [exchangeable_shares(other, day)] if found), [])
    if not extras or counted.get('status') in ('cover_count', 'gap'):
        return counted
    added = sum((Decimal(str(value)) for _, value in extras), Decimal(0))
    base = Decimal(str(counted['value']))
    weighted = next((references[name] for name in SHARE_ANCHOR_NAMES if (references.get(name) or {}).get('value')), None)
    names = ', '.join(f'{_local(concept)} {_plain(value):,}' for concept, value in extras)
    if weighted is None:
        return dict(counted, exchangeable_not_added=(
            f'The balance sheet presents exchangeable shares ({names}) beside common, and no weighted basic count is tagged '
            'to show whether the filing counts them with common: they are not added.'))
    w = Decimal(str(weighted['value']))
    plain_gap, with_gap = abs(w / base - 1), abs(w / (base + added) - 1)
    if with_gap < plain_gap and with_gap <= Decimal(str(SHARE_ANCHOR_LOOSE)):
        parts = dict(counted.get('parts') or {})
        for concept, value in extras:
            parts['exchangeable_' + _local(concept)] = {'concept': concept, 'value': _plain(value)}
        return dict(counted, value=_plain(base + added), status='derived', parts=parts, exchangeable_included=[
            {'concept': concept, 'value': _plain(value)} for concept, value in extras], basis=(
            (counted.get('basis') or 'Shares outstanding as presented.') + f' Plus the exchangeable shares the balance sheet presents '
            f'beside common ({names}): the filing counts them with common in earnings per share (the year\'s weighted basic '
            f'shares, {_plain(w):,}, are {float(w / (base + added)):.3f} of the count with them and {float(w / base):.3f} of '
            'the common count alone). A special voting class, which has no economic rights, is not counted.'))
    return dict(counted, exchangeable_not_added=(
        f'The balance sheet presents exchangeable shares ({names}) beside common, but the year\'s weighted basic shares '
        f'({_plain(w):,}) are no nearer the count with them ({float(w / (base + added)):.3f} of it) than without ({float(w / base):.3f}): '
        'they are not added.'))


def _share_anchors(line, calendar, splits):
    """Check every carried year-end share count against the year's weighted basic shares, with the prior year's count as the
    range buybacks and issuance can explain (share_anchor_check); the outcome goes on the source (``share_checks.anchor``),
    the bracket says 'passed' only where the anchor passed, and a count no anchor bears out carries a warning."""
    for entry in calendar:
        year = str(entry['fiscal_year'])
        value, source = line['values'].get(year), line['sources'].get(year)
        if value is None or not source or not source.get('share_checks'):
            continue
        checks = source['share_checks']
        # A count without a class that has no earnings per share (an Up-C's paired class) is not the cover count's.
        left_out = bool((source.get('parts') or {}).get('left_out'))
        def converted_total(src):
            return sum((Decimal(str(v)) for v in ((src or {}).get('parts') or {}).get('units_counted_as_converted', {}).values()), Decimal(0))
        # Units counted as converted are checked as the earning classes alone: the weighted shares count only those (and the
        # diluted shares equal them in a loss year, when the exchange is antidilutive).
        references = {name: {'value': item['value']} for name, item in checks.items()
                      if isinstance(item, dict) and name in ('cover', 'weighted_basic', 'weighted_basic_and_diluted', 'weighted_diluted')
                      and item.get('value') and not ((left_out or converted_total(source)) and name == 'cover')}
        value = _plain(Decimal(str(value)) - converted_total(source)) if converted_total(source) else value
        prior_value = line['values'].get(str(int(year) - 1))
        prior_source = line['sources'].get(str(int(year) - 1)) or {}
        if prior_value and converted_total(prior_source):
            prior_value = _plain(Decimal(str(prior_value)) - converted_total(prior_source))
        if prior_value and prior_source.get('split_factor_to_latest_basis') != source.get('split_factor_to_latest_basis'):
            prior_value = None
        if prior_value and not .6 < float(prior_value) / float(value) < 1 / .6:
            prior_value = None
        anchor = share_anchor_check(value, references, prior_value, splits,
                                    from_cover=bool(source.get('count_date_note')))
        checks['anchor'] = anchor
        if anchor['outcome'] == 'passed':
            checks['bracket'] = 'passed' if checks.get('bracket') == 'passed' else checks.get('bracket')
        else:
            if checks.get('bracket') == 'passed':
                checks['bracket'] = 'range only, not borne out by the weighted shares: ' + anchor['outcome']
            if anchor['outcome'].startswith('warning'):
                _warn(line, year, 'share_anchor', anchor['outcome'][len('warning: '):])


RECAST_BALANCE_LINES = ('total_debt', 'cash_and_current_investments', 'shares_outstanding', 'noncontrolling_interest', 'preferred_stock')


def _entity_change_year(calendar, faces):
    """The first fiscal year whose balance-sheet date a later filing presents with totals far from an earlier filing's (more than a
    tenth), or None: from that year on the registrant's statements are another entity's than before (a reverse merger, a SPAC
    combination)."""
    for entry in calendar:
        day = entry['end']
        ordered = _faces_for(faces, day) if faces else []
        if len(ordered) < 2:
            continue
        for other in ordered[1:]:
            for concept in ('us-gaap:Assets', 'us-gaap:LiabilitiesAndStockholdersEquity'):
                try:
                    a, _ = _face_read(ordered[0], 'balance', concept, (None, day))
                    b, _ = _face_read(other, 'balance', concept, (None, day))
                except ValueError:
                    continue
                if a is not None and b is not None:
                    if abs(Decimal(str(a)) - Decimal(str(b))) > max(Decimal(1), abs(Decimal(str(a))) * Decimal('0.10')):
                        return entry['fiscal_year'], ordered[0]['accession'], other['accession']
                    break
    return None


def _check_recast_dates(lines, calendar, faces=None):
    """Warn where a later filing's equity statement presents a date's equity far from the balance sheet that first gave it (by more
    than a tenth of total assets: an accounting change applied retrospectively moves equity by a few percent of assets and may cross zero
    (American's 2016 equity, 3,785m to -284m, 8% of assets); a registrant recast by a merger moves it by the whole balance sheet): the registrant was recast (a merger whose
    accounting acquirer was another company, a reorganization). The date's equity is the later, recast figure; its debt, cash,
    share count and other balance lines are from the earlier filings, on the old registrant's basis, and carry the warning too."""
    equity = lines.get('equity') or {}
    changed = _entity_change_year(calendar, faces)
    if changed:
        for entry in calendar:
            if entry['fiscal_year'] < changed[0]:
                year = str(entry['fiscal_year'])
                message = (f'From fiscal {changed[0]} the registrant\'s statements are another entity\'s: the balance sheet of {changed[1]} '
                           f'presents its date with totals more than a tenth away from those of {changed[2]} (a reverse merger or a '
                           'combination with a shell). This figure is the earlier registrant\'s and does not describe the business of the later years.')
                for name in ('equity',) + RECAST_BALANCE_LINES:
                    if (lines.get(name) or {}).get('values', {}).get(year) is not None:
                        _warn(lines[name], year, 'recast_basis', message)
    for entry in calendar:
        year = str(entry['fiscal_year'])
        source = (equity.get('sources') or {}).get(year) or {}
        before = source.get('restates_earlier_face')
        value = equity.get('values', {}).get(year)
        assets = (lines.get('assets') or {}).get('values', {}).get(year)
        if not before or value is None or not assets or not before.get('value'):
            continue
        difference = abs(Decimal(str(value)) - Decimal(str(before['value'])))
        size = difference / abs(Decimal(str(assets)))
        if size > Decimal('0.10'):
            message = (f'The equity statement of {source.get("filing")} presents {entry["end"]} at {_plain(Decimal(str(value))):,}, where the '
                       f'balance sheet of {before.get("filing")} gives {_plain(Decimal(str(before["value"]))):,} ({float(size):.0%} of total '
                       'assets): the registrant was recast by a later filing (a merger or reorganization). The date\'s other balance lines '
                       'are from the earlier filings, on the old registrant\'s basis.')
            _warn(equity, year, 'recast_basis', message)
            for name in RECAST_BALANCE_LINES:
                if (lines.get(name) or {}).get('values', {}).get(year) is not None:
                    _warn(lines[name], year, 'recast_basis', message)


def _check_share_basis(lines, calendar, recasts):
    """Warn on a share or per-share figure that is on another basis than the latest filings, which no stock split explains.

    A later filing that recasts earlier share counts by a factor that is not a stock split's ratio (a merger's exchange ratio,
    a reverse acquisition, a recapitalization) leaves every figure filed before it on the old basis: it is not comparable with
    the years after and is not adjusted."""
    for name in sorted(SHARE_LINES):
        line = lines.get(name)
        if not line:
            continue
        for year in sorted(line['values'], key=int):
            filed = (line['sources'].get(year) or {}).get('filed') or ''
            if not filed:
                continue
            later = next(((date, factor) for date, factor in recasts if date > filed), None)
            if later:
                _warn(line, year, 'share_basis', (
                    f'The filings from {later[0]} on recast earlier share counts by a factor of {later[1]:g}, which is not a stock '
                    f'split\'s ratio (a merger\'s exchange ratio or a recapitalization); this figure, filed {filed}, is on the '
                    'basis before the recast and is not comparable with the later years.'))


# A total and the parts the balance sheet adds up to it: for one date the total equals the sum (within rounding).
TOTALS_OVER_PARTS = (('operating_lease_liability', ('operating_lease_current', 'operating_lease_noncurrent')),
                     ('finance_lease_liability', ('finance_lease_current', 'finance_lease_noncurrent')))
PARTS_TOLERANCE = .002


def _check_totals(lines, calendar, faces=None):
    """A total carried beside its own parts for the same date must equal their sum. Where the parts come from one later
    filing than the total's (a restatement that moved a discontinued business out: Dollar Tree's 2024-02-03 lease
    liability, 6,960.6m in its own 10-K, 899.8m + 3,042.3m in the next), the restated basis stands: the total is the sum
    of the parts, with the replaced reading named. Otherwise the disagreement is a warning on the total and on each part.
    A line carries cash and current investments at least as large as its plain cash: a smaller figure is a warning."""
    for total, parts in TOTALS_OVER_PARTS:
        line = lines[total]
        for entry in calendar:
            year = str(entry['fiscal_year'])
            value = line['values'].get(year)
            figures = [lines[part]['values'].get(year) for part in parts]
            if value is None and all(figure is not None for figure in figures) and year not in line.get('not_carried', {}):
                # A filer that presents the two parts and no total (Wendy's): the total is their sum.
                part_sources = [lines[part]['sources'].get(year) or {} for part in parts]
                if sum(Decimal(str(figure)) for figure in figures) > 0 and all(item.get('accession') for item in part_sources):
                    _set(line, year, _plain(sum((Decimal(str(figure)) for figure in figures), Decimal(0))), {
                        'derived': ' + '.join(parts), 'concept': ' + '.join(item.get('concept') or '' for item in part_sources),
                        'accession': part_sources[0]['accession'], 'filed': max(item.get('filed') or '' for item in part_sources),
                        'form': part_sources[0].get('form'), 'filing_url': part_sources[0].get('filing_url'),
                        'basis': f'The sum of {" and ".join(parts)}, both presented for the date; the filing tags no total.',
                        'face_check': {'status': 'derived_from_parts'}})
                continue
            if value is None or any(figure is None for figure in figures):
                continue
            added = sum((Decimal(str(figure)) for figure in figures), Decimal(0))
            if added <= 0:
                continue   # a part of nil is no figure (a date before the lease standard), and absence is not a disagreement
            # The parts and the total are rounded as their zeros show (Royal Caribbean's noncurrent 2,900m is to 0.1bn).
            rounding = sum((Decimal(10) ** _trailing_zeros(Decimal(str(figure))) / 2 for figure in figures + [value]), Decimal(0))
            if abs(Decimal(str(value)) - added) <= max(Decimal(1), rounding, Decimal(str(PARTS_TOLERANCE)) * abs(Decimal(str(value)))):
                continue
            source = line['sources'][year]
            part_sources = [lines[part]['sources'].get(year) or {} for part in parts]
            same = len({item.get('accession') for item in part_sources}) == 1 and part_sources[0].get('accession')
            later = same and source.get('filed') and all((item.get('filed') or '') > source['filed'] for item in part_sources)
            what = (f'{total} {_plain(Decimal(str(value))):,} ({source.get("accession")}, filed {source.get("filed")}) is not the sum '
                    f'of its parts {" + ".join(parts)} ({" + ".join(f"{_plain(Decimal(str(f))):,}" for f in figures)} = '
                    f'{_plain(added):,})')
            if later:
                new = dict(part_sources[0], concept=' + '.join(item['concept'] for item in part_sources),
                           derived_from=[{'concept': item['concept'], 'value': _plain(Decimal(str(f)))}
                                         for item, f in zip(part_sources, figures)],
                           basis=(f'The sum of {" and ".join(parts)}, read from {part_sources[0].get("accession")} (filed '
                                  f'{part_sources[0].get("filed")}), the latest filing presenting the date; the total tagged for the date '
                                  f'in the earlier filing {source.get("accession")} ({source.get("concept")}, {_plain(Decimal(str(value))):,}) is on '
                                  'the pre-restatement basis (a discontinued business or a restated scope) and is not carried.'),
                           restated_basis={'replaced_value': value, 'replaced_concept': source.get('concept'),
                                           'replaced_accession': source.get('accession'), 'replaced_filed': source.get('filed')})
                _set(line, year, added, new)
                _warn(line, year, 'total_vs_parts', what + '; the parts are from a later filing, so the restated basis stands and the total is their sum.',
                      replaced_value=value, carried_value=_plain(added))
            else:
                message = what + '; no later filing restates the parts, so the figure cannot be told from the parts.'
                _warn(line, year, 'total_vs_parts', message)
                for part in parts:
                    _warn(lines[part], year, 'total_vs_parts', message)
    for entry in calendar:
        # Assets less liabilities is equity including noncontrolling interests, plus any temporary equity (redeemable
        # claims presented between them): a difference beyond that is a mix of bases or of filings.
        year = str(entry['fiscal_year'])
        figures = [(lines.get(name) or {}).get('values', {}).get(year) for name in ('assets', 'liabilities', 'equity_including_noncontrolling')]
        if None in figures:
            continue
        gap = Decimal(str(figures[0])) - Decimal(str(figures[1])) - Decimal(str(figures[2]))
        # Redeemable claims presented between liabilities and equity (carried in the noncontrolling interest line) sit in the gap.
        redeemable = (((lines.get('noncontrolling_interest') or {}).get('sources') or {}).get(year) or {}).get('redeemable_included') or {}
        if redeemable.get('value') is not None:
            gap -= Decimal(str(redeemable['value']))
        if abs(gap) > max(Decimal(1), Decimal('0.005') * Decimal(str(figures[0]))):
            sources = [(lines[name]['sources'].get(year) or {}).get('accession') for name in ('assets', 'liabilities', 'equity_including_noncontrolling')]
            message = (f'assets {_plain(Decimal(str(figures[0]))):,} less liabilities {_plain(Decimal(str(figures[1]))):,} is not equity including '
                       f'noncontrolling interests {_plain(Decimal(str(figures[2]))):,} (difference {_plain(gap):,}; filings {", ".join(str(item) for item in sources)}): '
                       'temporary equity, or lines read from different filings or bases.')
            _warn(lines['equity_including_noncontrolling'], year, 'balance_identity', message)
            # Where the gap is a temporary-equity line the balance sheet presents between liabilities and equity (a redeemable
            # minority interest or preferred stock), the claim is missing from the noncontrolling interest or preferred line:
            # the warning goes on those lines too, where a reader of a valuation bridge would look.
            face = _face_for(faces, entry['end']) if faces else None
            claims = face_temporary_claims(face, entry['end']) if face else {}
            matching = [item for item in claims.get('lines', []) if abs(Decimal(str(item['value'])) - abs(gap)) <=
                        max(Decimal(1), Decimal('0.005') * Decimal(str(figures[0])))]
            if matching:
                names = ', '.join(f'{item["concept"]} ({item.get("text")!r}) {_plain(Decimal(str(item["value"]))):,}' for item in matching)
                note = (message + f' The balance sheet presents a temporary-equity line of that amount, {names}, that this line may leave out.')
                for name, pattern in (('noncontrolling_interest', r'Noncontrolling|Minority|noncontrolling|minority'),
                                      ('preferred_stock', r'Preferred|preferred')):
                    if year in lines[name]['values'] and any(re.search(pattern, f'{item["concept"]} {item.get("text") or ""}')
                                                              for item in matching):
                        _warn(lines[name], year, 'balance_identity', note)
    cash, combined = lines['cash'], lines['cash_and_current_investments']
    for entry in calendar:
        year = str(entry['fiscal_year'])
        carried = [item for item in (cash.get('warnings') or {}).get(year, []) if item['invariant'] == 'unpresented_balance']
        if carried and (combined['sources'].get(year) or {}).get('face_check', {}).get('status') == 'unavailable':
            _warn(combined, year, 'unpresented_balance', carried[0]['message'])
        plain, both = cash['values'].get(year), combined['values'].get(year)
        if plain is not None and both is not None and Decimal(str(plain)) > Decimal(str(both)) * Decimal('1.0005') + 1:
            message = (f'cash {_plain(Decimal(str(plain))):,} ({(cash["sources"].get(year) or {}).get("accession")}) exceeds cash and current '
                       f'investments {_plain(Decimal(str(both))):,} ({(combined["sources"].get(year) or {}).get("filing") or (combined["sources"].get(year) or {}).get("accession")}) '
                       'for the same date: the two come from different statements or bases.')
            _warn(cash, year, 'cash_vs_cash_and_investments', message)
            _warn(combined, year, 'cash_vs_cash_and_investments', message)


BASIS_INCOME_LINES = ('revenue', 'operating_income', 'pretax_income', 'net_income')
# An income line restated by less than this share of the restated figure is a correction, not a recast of the business.
BASIS_MATERIAL = .01


def income_restated_after(restatements, year, filed, carried=None):
    """[(line, as_filed_then, value_used, restating filing)] for the income lines of fiscal ``year`` whose figure in use is a
    restatement (not a rounding or split) of the figure the latest filing of ``filed`` or earlier gave: a discontinued
    operation or a recast after a balance sheet dated ``filed`` was filed. ``carried`` is {line: the figure the history carries}: a
    revenue the history carries from the statement's own total (net of excise taxes) is not restated by a later filing's gross line."""
    found = []
    for item in restatements or ():
        if item.get('line') not in BASIS_INCOME_LINES or str(item.get('fiscal_year')) != str(year) or item.get('kind') != 'restatement' \
                or item.get('value_used') is None:
            continue

        then = [version for version in item.get('versions') or () if version.get('filed') and version['filed'] <= filed]
        if not then:
            continue
        have = (carried or {}).get(item['line'])
        if have is not None and abs(Decimal(str(then[-1]['value'])) - Decimal(str(have))) <= abs(Decimal(str(have))) * Decimal('0.01'):
            continue   # the figure the history carries is the one the earlier filing gave: the later reading is another line (gross for net)
        old, used = then[-1], item['latest'] if item['latest'].get('value') == item['value_used'] else item['versions'][-1]
        if (used.get('filed') or '') > filed and history_change(old['value'], item['value_used']) == 'restatement' and \
                abs(Decimal(str(old['value'])) - Decimal(str(item['value_used']))) >= Decimal(str(BASIS_MATERIAL)) * abs(Decimal(str(item['value_used']))):
            found.append((item['line'], old['value'], item['value_used'], used.get('accession')))
    return found


def history_change(old, new):
    return change_kind({'value': Decimal(str(old)), 'filed': ''}, {'value': Decimal(str(new)), 'filed': ' '}, 'money', [])


def _check_debt(lines, calendar, faces):
    """Total debt against the balance sheet it was read from, by a count that does not use the collector's own debt rule.
    Every liabilities-section line the face presents with a debt concept or a label naming debt is a part. The carried
    figure may not exceed the sum of those parts (an amount counted twice, or a note amount added that a presented line
    already holds: Carvana's current portion, which its revolving facilities and current portion lines hold with their
    finance leases), and every nonzero line whose label names debt, borrowings or notes must be in the figure or left out
    by a rule the source names (a mixed line, a finance lease on its own line). A disagreement is a warning on the line."""
    debt = lines['total_debt']
    for entry in calendar:
        year, day = str(entry['fiscal_year']), entry['end']
        value, source = debt['values'].get(year), debt['sources'].get(year) or {}
        if not value or not source.get('face_lines'):
            continue
        face = (faces or {}).get(source.get('filing')) or (_face_for(faces, day) if faces else None)
        if not face or not _has_values(face, day):
            continue
        carried = {item['concept'] for item in source['face_lines']}
        left_out = {item['concept'] for item in source.get('mixed_lines_left_out') or ()}
        covered = set(source.get('lines_covered_by_a_total') or ()) | {item['concept'] for item in source.get('totals_over_lines_left_out') or ()}
        parts, missing, current = Decimal(0), [], Decimal(0)
        for line in _balance_lines(face):
            if line['section'] != 'liabilities':
                continue
            try:
                found, _ = _face_read(face, 'balance', line['concept'], (None, day))
            except ValueError:
                continue
            if not found:
                continue
            amount = Decimal(str(found))
            text = line.get('text') or ''
            if debt_line_kind(line) == 'debt':
                parts += amount
                if _debt_standard_line(line) == 'short_term_debt':
                    current += amount
            if line['concept'] in carried or line['concept'] in left_out or line['concept'] in covered:
                continue
            named = text and DEBT_LABEL.search(text) and not LABEL_NOT_DEBT.search(text) and not MIXED_LABEL.search(text) and \
                not lease_only_label(line) and not FACE_EQUITY_LINE.search(_local(line['concept'])) and \
                not re.search(r'Equity|Capitalization|Interest|Deferred|Dividend|Tax|Premium|Discount|Issuance|Unamortized',
                              _identity(_local(line['concept']))) and \
                not (re.search(r'Lease', _local(line['concept'])) and not re.search(r'Debt', _local(line['concept'])))
            if named and debt_line_kind(line) is not None:
                missing.append((line['concept'], text, _plain(amount)))
        total = Decimal(str(value))
        if missing:
            _warn(debt, year, 'debt_parts', (
                f'The balance sheet of {face["accession"]} presents ' + '; '.join(f'{concept} ({text!r}) {amount:,}' for concept, text, amount in missing) +
                f' on {day}, a line naming debt that is neither in the carried total debt of {_plain(total):,} nor left out by a stated rule: the figure may be short.'))
        elif parts and total > parts * Decimal('1.0005') + 1 and total - parts <= current * Decimal('1.0005') + 1:
            # The excess is no larger than the current debt the statement already presents: a current portion added from the
            # notes that a presented current line holds. (An excess no presented line could hold is a note amount from inside
            # another line, stated on the figure.)
            _warn(debt, year, 'debt_parts', (
                f'Total debt {_plain(total):,} exceeds the sum of the debt lines the balance sheet of {face["accession"]} presents on {day} '
                f'({_plain(parts):,}) by {_plain(total - parts):,}: a component may be counted twice, or a note amount added that a presented line holds.'))


# Instant lines no change of scope recasts: counts of shares and preferred stock are not moved by a recast of the income
# statement or by a business sold or spun off.
BASIS_UNMOVED_LINES = re.compile(r'^(?:shares\w*|preferred\w*)$')


def _check_basis_mix(lines, calendar, faces, restatements):
    """A balance line read from a filing earlier than the filing whose restated figures the same year's income lines use
    is on the pre-restatement basis (Conagra's FY2014 goodwill, 7,828.5m as its own 10-K presented it, beside income lines
    recast for a discontinued operation): the line carries a warning naming both filings and what was restated.

    The warning fires only where the restatement plausibly changed the balance sheet: revenue moved by at least
    BASIS_MATERIAL (a business sold or spun off, or a recast of the accounting). A reclassification that moves operating or
    pretax income (the 2017 pension-cost standard) and less than 1% of revenue leaves the balance sheet as it was. It goes
    only on lines a change of scope can move, not on share counts or preferred stock."""
    for entry in calendar:
        year = str(entry['fiscal_year'])
        for name, line in lines.items():
            if line.get('kind') != 'instant' or year not in line['values'] or BASIS_UNMOVED_LINES.match(name):
                continue
            source = line['sources'].get(year) or {}
            accession = source.get('filing') or source.get('accession')
            filed = source.get('filed') or ((faces or {}).get(accession) or {}).get('filed')
            if not accession or not filed:
                continue
            restated = income_restated_after(restatements, year, filed, {'revenue': (lines.get('revenue') or {}).get('values', {}).get(year)})
            if not restated:
                continue
            # Revenue is the test of a changed scope: a business sold, spun off or reported as discontinued moves revenue by
            # a good deal more than 1%. A restated operating, pretax or net income alone is a reclassification (the 2017
            # pension-cost standard moved operating income 1% and left revenue and the balance sheet as they were).
            by_revenue = [item for item in restated if item[0] == 'revenue']
            if not by_revenue:
                continue
            what = by_revenue[0]
            _warn(line, year, 'basis_mix', (
                f'{name} for fiscal {year} is read from {accession} (filed {filed}), earlier than {what[3]}, which restated the year\'s '
                f'revenue from {_plain(Decimal(str(what[1]))):,} to {_plain(Decimal(str(what[2]))):,} '
                f'({float(Decimal(str(what[2])) / Decimal(str(what[1])) - 1):+.1%}): a business sold, spun off or discontinued, or a '
                'change of accounting that recasts the balances. The balance figure is on the pre-restatement basis.'),
                balance_filing=accession, income_filing=what[3])


def _warn(line, year, invariant, message, **detail):
    """Record that a carried figure disagrees with an independent check: on the line and year, beside the value."""
    line.setdefault('warnings', {}).setdefault(year, []).append({'invariant': invariant, 'message': message, **detail})


ANNUAL_BREAK_LINES = ('revenue', 'cost_of_revenue', 'gross_profit', 'operating_income', 'pretax_income', 'net_income',
                      'diluted_eps', 'operating_cash_flow', 'capital_expenditure', 'depreciation_amortization', 'assets',
                      'equity', 'liabilities')


def _annual_breaks(lines, calendar, all_readings, splits):
    """Year boundaries where an annual line changes basis: the filing supplying the earlier year shows the later one differently.

    MetLife's 2015 revenue is from its 2017 10-K, restated for the Brighthouse
    separation; its 2014 revenue is from the 2016 10-K, which shows 2015 on the old
    basis. Growth between the two compares two bases; ``same_basis_growth`` is the
    earlier filing's own growth.
    """
    breaks = []
    years = [str(entry['fiscal_year']) for entry in calendar]
    for name in ANNUAL_BREAK_LINES:
        line = lines.get(name)
        if not line:
            continue
        unit_kind = 'per_share' if line['unit'].endswith('/shares') else 'shares' if line['unit'] == 'shares' else 'money'
        for earlier, later in zip(years, years[1:]):
            if earlier not in line['values'] or later not in line['values']:
                continue
            a, b = line['sources'][earlier], line['sources'][later]
            if 'accession' not in a or 'accession' not in b or a['accession'] == b['accession']:
                continue
            view = next((reading for reading in all_readings.get((name, later), []) if reading['accession'] == a['accession']), None)
            record = {'line': name, 'between': [int(earlier), int(later)],
                      'earlier_basis': {'filing': a['accession'], 'filed': a['filed']},
                      'later_basis': {'filing': b['accession'], 'filed': b['filed']}}
            if view is None:
                breaks.append(dict(record, kind='unverified', note=(f'The filing supplying fiscal {earlier} does not report '
                                                                    f'fiscal {later}, so the two years\' basis is not confirmed.')))
                continue
            used = Decimal(str(line['values'][later]))
            if view['value'] == used or change_kind({'value': view['value'], 'filed': view['filed']},
                                                    {'value': used, 'filed': b['filed']}, unit_kind, splits) != 'restatement':
                continue
            earlier_value = Decimal(str(line['values'][earlier]))
            record.update(kind='restatement', earlier_filing_reading=_plain(view['value']), later_filing_reading=_plain(used),
                          difference=_plain(used - view['value']),
                          note=(f'Fiscal {later} is on the basis of the filing that restated it; fiscal {earlier} was never '
                                'shown on that basis, so the change between them mixes two bases.'))
            if earlier_value and unit_kind == 'money':
                record['same_basis_growth'] = float(view['value'] / earlier_value - 1)
                record['mixed_basis_growth'] = float(used / earlier_value - 1)
            breaks.append(record)
            line.setdefault('basis_breaks', []).append(int(later))
    return breaks


def issuer_by_year(gaap, issuer, calendar, as_of=None, faces=None):
    """{fiscal year: issuer_kind on that year's balance sheet}. Every kind is read year by year from that year's
    statements: the SIC code is today's, the structure test is the year's (deposits, reserves, leverage, interest
    income and premiums on that balance sheet and income statement)."""
    if not issuer or 'evidence' not in issuer:
        return {str(entry['fiscal_year']): issuer for entry in calendar}
    out = {}
    for entry in calendar:
        face = _face_for(faces, entry['end']) if faces else None
        found = issuer_kind(gaap, issuer.get('sic'), as_of, end=entry['end'], face=face)
        if not found.get('evidence', {}).get('balance_sheet_date'):
            found = issuer
        out[str(entry['fiscal_year'])] = found
    return out


def _check_operating_income(lines, calendar, issuer, gaps):
    """Test each year's tagged operating income; a segment or non-GAAP total, or a bank's, is not carried.

    ``issuer`` is one issuer_kind result for every year, or {fiscal year: result}."""
    line = lines['operating_income']
    checks, kept = {}, {}
    for entry in calendar:
        year = str(entry['fiscal_year'])
        if year not in line['values']:
            continue
        values = {name: (lines[name]['values'].get(year) if not (name == 'gross_profit' and 'derived' in
                                                                   lines[name]['sources'].get(year, {})) else None)
                  for name in OPERATING_CHECK_LINES}
        check = check_operating_income(values, issuer.get(year) if issuer and year in issuer and 'kind' not in issuer else issuer)
        if check['status'] == 'not_carried' and (line['sources'][year].get('face_check') or {}).get('status') == 'on_face':
            # The filing's own income statement presents this line: the identities miss a line it includes
            # (Starbucks' income from equity investees inside operating income), so the statement stands.
            check = dict(check, status='consistent', identity_status='not_carried', reason=(
                'The income statement of the filing presents us-gaap:OperatingIncomeLoss; it includes lines the '
                'identities leave out. ' + check['reason']))
        checks[year] = check
        if check['status'] in ('not_carried', 'not_meaningful'):
            kept[year] = {'value': line['values'].pop(year), 'source': line['sources'].pop(year), 'status': check['status'],
                          'reason': check['reason']}
            gaps.append({'line': 'operating_income', 'fiscal_year': entry['fiscal_year'], 'reason': check['reason']})
    line['checks'] = checks
    if kept:
        line['not_carried'] = kept


EPS_IDENTITY_SHARE = .02


def _face_diluted_shares(lines, calendar, faces, cik):
    """Diluted shares where the record has none but the income statement gives them by class (Hershey: its common
    stock's diluted count, which assumes its Class B converts): the class whose diluted EPS times diluted shares is net
    income, within 2%. The identity is the check; a class that does not meet it is not used."""
    ordered = sorted((face for face in faces.values() if (face.get('statements') or {}).get('income')),
                     key=lambda face: (face.get('filed') or '', face['accession']), reverse=True)
    for entry in calendar:
        year = str(entry['fiscal_year'])
        income = lines['net_income']['values'].get(year)
        if year in lines['diluted_shares']['values'] or income is None:
            continue
        period = (entry['start'], entry['end'])
        for face in ordered:
            index = face['_index']
            shares = {next(iter(dims))[1]: value for dims, (value, unit) in
                      (index.dimensioned.get(('us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding', period)) or {}).items()
                      if len(dims) == 1 and 'ClassOfStock' in next(iter(dims))[0] and unit == 'shares'}
            eps = {next(iter(dims))[1]: value for dims, (value, unit) in
                   (index.dimensioned.get(('us-gaap:EarningsPerShareDiluted', period)) or {}).items()
                   if len(dims) == 1 and 'ClassOfStock' in next(iter(dims))[0]}
            fits = [(member, count) for member, count in shares.items() if member in eps and count and
                    abs(float(eps[member]) * float(count) - float(income)) <= max(EPS_IDENTITY_SHARE * abs(float(income)),
                                                                              .006 * float(count))]
            if fits:
                member, count = max(fits, key=lambda item: item[1])
                lines['diluted_shares']['values'][year] = _plain(count)
                lines['diluted_shares']['sources'][year] = {
                    'concept': 'us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding', 'member': member,
                    'accession': face['accession'], 'form': face.get('form'), 'filed': face.get('filed'),
                    'filing_url': filing_index_url(cik, face['accession']),
                    'basis': (f'Diluted shares are given only by class: {_local(member)}\'s diluted count, whose diluted EPS '
                              f'({_plain(eps[member])}) times it is net income within 2%.')}
                lines['diluted_shares'].get('gap_reasons', {}).pop(year, None)
                lines['diluted_shares'].setdefault('values_split_adjusted', {})[year] = _plain(count)
                break


def _apply_jev_annual_checks(lines, calendar, faces, gaps):
    """Apply Jev only after the existing face selection and accounting checks have selected each annual figure."""
    expected = {'revenue': 'revenue', 'operating_income': 'operating_income',
                'income_tax_expense': 'income_tax_expense', 'diluted_shares': 'diluted_shares'}
    for name, standard in expected.items():
        line = lines[name]
        for entry in calendar:
            year = str(entry['fiscal_year'])
            if year not in line['values']:
                continue
            source = line['sources'].get(year) or {}
            face = faces.get(source.get('accession'))
            statement = ((face or {}).get('statements') or {}).get('income')
            if not statement:
                continue
            concepts = [item.get('concept') for item in source.get('face_lines') or [] if item.get('concept')]
            if not concepts and source.get('concept'):
                concepts = [source['concept']]
            presented = [item for item in statement['lines'] if item['concept'] in concepts]
            check = _jev_line_check(presented, standard)
            if not check:
                continue
            if check['status'] == 'agree':
                source['jev_check'] = check
                continue
            detail = check['line']
            reason = (f'The {name.replace("_", " ")} row {detail["concept"]} has two high-confidence readings that '
                      f'disagree ({detail["reason"]}); the figure is not carried.')
            _drop(line, year, reason)


def _check_eps_identity(lines, calendar, gaps):
    """Diluted EPS times diluted shares against net income: a check independent of each figure's own source.

    Use the disclosed diluted numerator from the same filing when available. Otherwise compare net income to common
    and the parent's net income (the diluted numerator can add back convertible preferred dividends). Where the
    product agrees within the EPS tolerance, the year passes. Where only a share count a thousand or a million times larger passes,
    the share count is tagged out of scale (McDonald's 751.8 diluted shares for 2021, in millions) and is a stated gap.
    Any other failure is stated on both figures (``eps_check`` 'failed')."""
    for entry in calendar:
        year = str(entry['fiscal_year'])
        eps = lines['diluted_eps']['values'].get(year)
        shares = lines['diluted_shares']['values'].get(year)
        targets = [(name, lines[name]['values'][year]) for name in ('net_income_to_common', 'net_income')
                   if lines[name]['values'].get(year) is not None]
        disclosed = lines.get('diluted_eps_numerator') or {}
        numerator = (disclosed.get('values') or {}).get(year)
        accession = ((disclosed.get('sources') or {}).get(year) or {}).get('accession')
        if numerator is not None and accession and all(
                (lines[name]['sources'].get(year) or {}).get('accession') == accession
                for name in ('diluted_eps', 'diluted_shares')):
            targets = [('diluted_eps_numerator', numerator)]
        if eps is None or not shares or not targets:
            continue

        def passes(count):
            implied = float(eps) * float(count)
            return any(abs(implied - float(value)) <= max(EPS_IDENTITY_SHARE * abs(float(value)), .006 * float(count))
                       for _, value in targets)
        check = {'diluted_eps': _plain(Decimal(str(eps))), 'diluted_shares': _plain(Decimal(str(shares))),
                 'implied_net_income': round(float(eps) * float(shares)),
                 'net_income_to_common': lines['net_income_to_common']['values'].get(year, targets[0][1])}
        if passes(shares):
            name, _ = min(targets, key=lambda target: abs(float(eps) * float(shares) - float(target[1])))
            lines['diluted_shares']['sources'][year]['eps_check'] = dict(check, status='passed', numerator_line=name)
            continue
        scale = next((factor for factor in (1000, 1000000) if passes(float(shares) * factor)), None)
        if scale:
            reason = (f'Diluted EPS {eps} times the tagged diluted share count {_plain(Decimal(str(shares))):,} is '
                      f'{float(eps) * float(shares):,.0f}, against the earnings numerator of {targets[0][1]:,}: the count is tagged '
                      f'{scale:,} times too small (a figure in {"thousands" if scale == 1000 else "millions"} without its scale), '
                      'so it is not carried.')
            _drop(lines['diluted_shares'], year, reason)
            lines['diluted_shares'].get('values_split_adjusted', {}).pop(year, None)
            continue
        for name in ('diluted_shares', 'net_income'):
            if year in lines[name]['sources']:
                lines[name]['sources'][year]['eps_check'] = dict(check, status='failed', note=(
                    'Diluted EPS times diluted shares is not net income to common within 2%: one of the three is not the '
                    'statement\'s, or the diluted numerator differs (two-class method, discontinued operations).'))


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
                 'SegmentReportingInformationRevenueFromExternalCustomers',
                 # Health care organizations' revenue elements (HCA tags its segments' 2013-2015 revenue, net of the
                 # provision for doubtful accounts, under the second); revenue before that provision is not revenue.
                 'HealthCareOrganizationRevenue', 'HealthCareOrganizationPatientServiceRevenueLessProvisionForBadDebts') +
                # Every concept the annual record reads as revenue is segment revenue too.
                tuple(concept for concept in REVENUE_LINE if concept not in (
                    'RevenueFromContractWithCustomerExcludingAssessedTax', 'RevenueFromContractWithCustomerIncludingAssessedTax',
                    'Revenues', 'SalesRevenueNet', 'SalesRevenueGoodsNet', 'SalesRevenueServicesNet', 'RevenuesNetOfInterestExpense')),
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
    if len(words) >= 2 and words[-1] in ('eliminations', 'elimination', 'intersegment', 'reconciling') and \
            words[-2] not in RECONCILING_WORDS:
        # A group's own eliminations ('NBCUniversal Eliminations'): a reconciling item whatever names the group.
        return True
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


def _without_group_axis(facts):
    """Segment facts that also carry the segment's group on one more axis (Emerson from fiscal 2023 tags each segment's
    revenue with its business group, Intelligent Devices or Software and Control, on srt:ProductOrServiceAxis): where every
    segment of a concept and period has exactly one member of that axis and no fact without it, the group is a label of
    the segment, not a breakdown, and the fact is read as the segment's."""
    plain, grouped, axes_used = set(), defaultdict(set), defaultdict(set)
    for fact in facts:
        dims = fact['dims']
        segment = next(((axis, member) for axis, member in dims.items() if _local(axis) in SEGMENT_AXES), None)
        if not segment:
            continue
        extra = [axis for axis in dims if _local(axis) not in SEGMENT_AXES and _local(axis) != CONSOLIDATION_AXIS]
        key = (fact['concept'], fact['start'], fact['end'], segment)
        if not extra:
            plain.add(key)
        elif len(extra) == 1:
            grouped[key + (extra[0],)].add(dims[extra[0]])
            axes_used[key].add(extra[0])
    # A segment broken down on a second axis as well is not labelled by the first: Intel's FY2020 10-K tags IOTG's 2018
    # revenue by product (3,455 and 698) and by market category (4,153, the Internet of Things total with Mobileye).
    collapsible = {key for key, members in grouped.items() if len(members) == 1 and key[:4] not in plain and
                   len(axes_used[key[:4]]) == 1}
    by_axis = defaultdict(set)
    for key in grouped:
        by_axis[(key[0], key[1], key[2], key[4])].add(key in collapsible)
    out = []
    for fact in facts:
        dims = fact['dims']
        segment = next(((axis, member) for axis, member in dims.items() if _local(axis) in SEGMENT_AXES), None)
        extra = [axis for axis in dims if _local(axis) not in SEGMENT_AXES and _local(axis) != CONSOLIDATION_AXIS] if segment else []
        if segment and len(extra) == 1:
            key = (fact['concept'], fact['start'], fact['end'], segment, extra[0])
            if key in collapsible and by_axis[(key[0], key[1], key[2], key[4])] == {True}:
                fact = dict(fact, dims={axis: member for axis, member in dims.items() if axis != extra[0]})
        out.append(fact)
    return out


def _filing_observations(facts, ends, offset):
    """Per line and concept, the filing's segment-axis and reconciling observations by fiscal year."""
    facts = _without_group_axis(facts)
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


def _tie_year(line, concept, level, year, members, reconciling, subtotal, totals, other, annual_line, presented=None):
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
        if result.get('ties') in ('exact', 'within_rounding') and abs(Decimal(str(annual_value)) - target) > \
                max(Decimal(1000000), abs(Decimal(str(annual_value))) * Decimal('0.001')):
            # The segments tie to their own filing's total, which is not the annual record's figure for the year (the record takes the
            # latest statement presenting the year, or one that presents it under other dates: Yum's 2015 after its change of fiscal year).
            result['annual_record_note'] = (
                f'The segments add up to the filing\'s consolidated {line.replace("_", " ")} of {_plain(target):,}, which differs from the annual '
                f'record\'s {_plain(Decimal(str(annual_value))):,} by {_plain(Decimal(str(annual_value)) - target):,}: the record\'s figure is '
                'another filing\'s presentation of the year (a restatement, or a change of fiscal year).')
        # The segments must add up to the income statement's figure, not only to their own concept's total: Lindsay's
        # segment revenue from contracts with customers ties exactly to that concept's total, 16,073 short of its
        # operating revenues (lease revenue left out). A difference beyond the rounding of the two figures is a failed tie.
        rounding = Decimal(10) ** min(_trailing_zeros(annual_value), 6) / 2 + Decimal(10) ** min(_trailing_zeros(target), 6) / 2
        allowed = max(tolerance, rounding)
        own = ((presented or {}).get('revenue') or {}).get(year) if line == 'revenue' else None
        concepts = (presented or {}).get('concepts') if presented is not None else None
        if own is not None:
            # The filing's own top line: a later restatement of the year is not a failed tie.
            rounding_own = Decimal(10) ** min(_trailing_zeros(own), 6) / 2 + Decimal(10) ** min(_trailing_zeros(target), 6) / 2
            result['face_top_line'] = _plain(own)
            result['ties_to_face_top_line'] = abs(own - target) <= max(tolerance, rounding_own)
        if line == 'revenue' and own is not None and not result['ties_to_face_top_line'] and result.get('ties'):
            result['ties_to_annual_record'] = abs(Decimal(str(annual_value)) - target) <= allowed
            if concepts is not None and target_concept in concepts:
                result['annual_record_note'] = (f'The segments add up to {target_concept}, a line the filing\'s income '
                                                f'statement presents ({_plain(target):,}); its revenue top line of '
                                                f'{_plain(own):,} includes lines outside the segment note.')
            else:
                result['ties_to_concept_total'] = result['ties']
                result['ties'] = False
                result['unexplained_difference'] = _plain(own - total)
                result['note'] = (f'The segments add up to the filing\'s total of {target_concept} ({_plain(target):,}), a '
                                  'figure its income statement does not present, while its revenue top line is '
                                  f'{_plain(own):,}: the segment figures are a part of revenue (a contract, services or '
                                  'product slice), not the segments\' revenue, and the tie fails.')
        elif own is not None:
            result['ties_to_annual_record'] = abs(Decimal(str(annual_value)) - target) <= allowed or result['ties_to_face_top_line']
        elif line == 'revenue' and abs(Decimal(str(annual_value)) - target) > allowed and result.get('ties'):
            result['ties_to_annual_record'] = False
            if presented is None:
                result['annual_record_note'] = (f'The segments add up to the filing\'s total of {target_concept} '
                                                f'({_plain(target):,}), not the annual record\'s {line.replace("_", " ")} of '
                                                f'{_plain(Decimal(str(annual_value))):,}; the filing\'s income statement was not '
                                                'read, so whether that total is a line it presents is not checked.')
            elif target_concept in (presented.get('concepts') or ()):
                # The segments add up to a line the income statement itself presents (Walmart's net sales, without its
                # membership and other income): the tie holds to that reported line, and the rest of revenue is stated.
                result['annual_record_note'] = (f'The segments add up to {target_concept}, a line the filing\'s income '
                                                f'statement presents ({_plain(target):,}); the annual record\'s '
                                                f'{line.replace("_", " ")} of {_plain(Decimal(str(annual_value))):,} includes '
                                                'lines outside the segment note.')
            else:
                result['ties_to_concept_total'] = result['ties']
                result['ties'] = False
                result['unexplained_difference'] = _plain(Decimal(str(annual_value)) - total)
                result['note'] = (f'The segments add up to the filing\'s total of {target_concept} ({_plain(target):,}), a '
                                  'figure its income statement does not present, but the annual record\'s '
                                  f'{line.replace("_", " ")} is {_plain(Decimal(str(annual_value))):,}: the segment figures '
                                  'are a part of the line (a contract, services or product slice), not the segments\' '
                                  'figures, and the tie fails.')
        elif line in FAMILY_LINES:
            result['ties_to_annual_record'] = abs(Decimal(str(annual_value)) - target) <= allowed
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


def _options(line, observations, roles, totals, other, annual_line, presented=None):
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
            members, set_aside = _set_aside_members(line, concept, members, totals, reconciling)
            if not members:
                continue
            years = sorted({year for values in members.values() for year in values})
            ties, cells = {}, 0
            for year in years:
                present = {key: values[year] for key, values in members.items() if year in values}
                cells += len(present)
                recon = {key: values[year] for key, values in reconciling.items() if year in values}
                ties[year] = _tie_year(line, concept, level, year, present, recon, subtotal.get(year, {}).get('value'),
                                       totals, other, annual_line, presented)
                for key, why in set_aside.items():
                    if year in why['years']:
                        ties[year][0].setdefault('members_set_aside', {})[key] = {
                            'reason': why['reason'], 'value': _plain(why['years'][year])}
            tie_count = sum(1 for result, _ in ties.values() if result.get('ties'))
            # Options whose consolidated total is the annual record's figure come first (Lindsay's segment operating
            # revenues over its contract-revenue slice; Occidental's segment net sales over its ASC 606 table).
            # Only where the segments tie as well: a consolidated total equal to the annual record does not rank an option
            # whose segments miss it (Walmart's segment Revenues, 36m short of total revenues in fiscal 2026, against its
            # segment net sales, exact to the net sales line its income statement presents).
            annual_ties = sum(1 for result, _ in ties.values() if result.get('ties') and result.get('ties_to_annual_record'))
            # Where no option's segments tie, the one whose consolidated total is the annual record's figure still comes
            # first (Occidental 2022 to 2025: segment net sales over the ASC 606 table, both short of revenue).
            annual_totals = sum(1 for result, _ in ties.values() if result.get('ties_to_annual_record'))
            if len(members) < 2 and not tie_count:
                # One segment's figure is not a breakdown (Apple tags capital expenditure for Retail only).
                continue
            options.append({'concept': concept, 'level': level, 'members': members, 'reconciling': reconciling,
                            'years': years, 'ties': ties, 'cells': cells, 'tie_count': tie_count, 'annual_ties': annual_ties,
                            'annual_totals': annual_totals,
                            'rank': _concept_rank(concept, line),
                            'level_rank': ('segment', 'segment_with_breakdown', 'segment_group').index(level)})
    return options


def _set_aside_members(line, concept, members, totals, reconciling=None):
    """(segments, {member: why}) with segment-axis subtotals and all-zero members left out of the segments.

    A member equal to the sum of two or more of the others in a year, whose removal
    brings the segments closer to the consolidated total, is their subtotal (Pfizer's
    2011 'Reportable segment' member, $57,747m, is Primary Care, Specialty Care and
    Oncology and Established Products and Emerging Markets; its 2014-2018 'Innovative
    Health and Essential Health' member is the two segments). A member whose every
    value on the line is zero in the filing is a reconciling caption tagged on the
    segment axis (Pfizer's certain significant items, purchase accounting adjustments),
    not a segment. The test of closeness counts the filing's reconciling items for the year (Intel's intersegment
    eliminations of 17,288m in 2024): without them, a real segment ('Client Computing Group', 33,346m, near DCAI plus
    Intel Foundry) can look like a subtotal.
    """
    set_aside = {}
    for key, years in members.items():
        words = _words(key)
        if years and ('excluding' in words or 'excl' in words) and len(members) > 1:
            # Ford's 'Company excluding Ford Credit': a consolidating column named for what it leaves out, beside the
            # segments it contains.
            set_aside[key] = {'reason': ('Named for what it leaves out (a consolidating column beside the segments it '
                                         'contains), not a segment.'),
                              'years': {year: obs['value'] for year, obs in years.items()}}
            continue
        if years and all(obs['value'] == 0 for obs in years.values()) and len(members) > 2:
            set_aside[key] = {'reason': 'Every value of this member on the line is zero in the filing: a caption, not a segment.',
                              'years': {year: obs['value'] for year, obs in years.items()}}
    for key in sorted(members, key=lambda name: -max(abs(obs['value']) for obs in members[name].values())):
        if key in set_aside:
            continue
        for year, obs in members[key].items():
            value = obs['value']
            others = [(other, members[other][year]['value']) for other in members if other != key and other not in set_aside
                      and year in members[other] and members[other][year]['value'] and
                      abs(members[other][year]['value']) < abs(value)]
            if not value or len(others) < 2:
                continue
            decimals = [obs['decimals']] + [members[other][year]['decimals'] for other, _ in others]
            tolerance = _tolerance(decimals, len(others) + 1)
            subset = _subset_tie(others, value, tolerance)
            words = _words(key)
            if (not subset or len(subset) < 2) and words and (words[-1] in ('segments', 'group', 'groups') or words[0] == 'total'):
                # Also a member named as a total ('Total Optum', 101,280 for 2018: OptumHealth, OptumInsight and OptumRx
                # less their eliminations).
                # A group of segments named as such ('NBCUniversal Segments'): its parts add up to it within the group's
                # own eliminations, a few percent.
                subset = _subset_tie(others, value, max(tolerance, abs(value) * Decimal('0.03')))
            if not subset or len(subset) < 2:
                continue
            target = next((totals[name][year][0] for name in [concept] + ['us-gaap:' + local for local in SEGMENT_LINES[line][3]]
                           if year in totals.get(name, {})), None)
            everything = sum(members[other][year]['value'] for other in members if other not in set_aside and year in members[other])
            everything += sum((items[year]['value'] for items in (reconciling or {}).values() if year in items), Decimal(0))
            if target is not None and abs(everything - value - target) >= abs(everything - target):
                continue
            set_aside[key] = {'reason': ('The subtotal of ' + ', '.join(_label(other) for other, _ in subset) +
                                         f' (fiscal {year}), tagged on the segment axis: set aside, not a segment.'),
                              'years': {other_year: item['value'] for other_year, item in members[key].items()},
                              'subtotal_of': [other for other, _ in subset]}
            break
    kept = {key: years for key, years in members.items() if key not in set_aside}
    # A zero beside other members' figures is a caption's empty cell, not a segment's year (Pfizer's certain
    # significant items in fiscal 2011).
    for key in list(kept):
        zero_years = {year: obs for year, obs in kept[key].items() if obs['value'] == 0 and
                      any(other != key and year in kept[other] and kept[other][year]['value'] for other in kept)}
        if zero_years and len(zero_years) < len(kept[key]):
            kept[key] = {year: obs for year, obs in kept[key].items() if year not in zero_years}
            set_aside.setdefault(key, {'reason': 'Zero in this year beside the other members\' figures: left out of the year.',
                                       'years': {}})['years'].update({year: 0 for year in zero_years})
        elif zero_years:
            set_aside[key] = {'reason': 'Zero in every year it appears beside other members\' figures: a caption, not a segment.',
                              'years': {year: 0 for year in zero_years}}
            kept.pop(key)
    return kept, set_aside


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


def window_filings(filings, calendar, offset, first_year, last_year):
    """[(filing, fiscal year)] for the annual filings whose report date falls in the window."""
    ends = {entry['end']: entry['fiscal_year'] for entry in calendar}
    out = []
    for filing in filings:
        report = filing.get('report_date')
        year = ends.get(report) if report else None
        if year is None and report:
            year = _nominal_year(report) + offset
        if year is not None and first_year <= year <= last_year:
            out.append((filing, year))
    return out


def read_filings(cik, filings, retriever):
    """{accession: (facts, document) | HistoryUnavailable} for each XBRL filing of ``filings``."""
    out = {}
    for filing, _ in filings:
        if not filing.get('is_xbrl'):
            continue
        try:
            out[filing['accession']] = filing_facts(filing.get('cik', cik), filing, retriever)
        except (HistoryUnavailable, ValueError) as error:
            out[filing['accession']] = HistoryUnavailable(str(error))
    return out


def segment_history(cik, filings, retriever, calendar, offset, annual_lines, *, first_year, last_year, prefetched=None,
                    face_income=None):
    """Segment lines by fiscal year from each annual filing's XBRL (see the module docstring).

    ``prefetched`` is ``read_filings``' result where the caller already read the filings.
    """
    ends = {entry['end']: entry['fiscal_year'] for entry in calendar}
    records, gaps = [], []
    in_window = window_filings(filings, calendar, offset, first_year, last_year)
    prefetched = prefetched if prefetched is not None else read_filings(cik, in_window, retriever)
    for filing, year in in_window:
        report = filing.get('report_date')
        base = {'accession': filing['accession'], 'form': filing['form'], 'filed': filing['filed'],
                'report_date': report, 'fiscal_year': year, 'cik': filing.get('cik', cik),
                'index_url': filing_index_url(filing.get('cik', cik), filing['accession'])}
        if not filing.get('is_xbrl'):
            records.append(dict(base, status='no_xbrl', note='Filed without XBRL; not read.', reason='Filed without XBRL; not read.'))
            continue
        read = prefetched.get(filing['accession'])
        if read is None:
            try:
                read = filing_facts(filing.get('cik', cik), filing, retriever)
            except (HistoryUnavailable, ValueError) as error:
                read = HistoryUnavailable(str(error))
        if isinstance(read, Exception):
            error = read
            records.append(dict(base, status='unavailable', note=str(error), reason=f'XBRL could not be read: {error}'))
            gaps.append({'filing': filing['accession'], 'reason': f'XBRL could not be read: {error}'})
            continue
        facts, document = read
        facts = [fact for fact in facts if _keep(fact['concept'], fact['dims'])]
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
                               annual_lines.get(line) if line in FAMILY_LINES else None,
                               (face_income or {}).get(record['accession']))
            if not options:
                continue
            option = max(options, key=lambda item: (item['annual_ties'], item['tie_count'], item['annual_totals'],
                                                    _continuity(item, members, series),
                                                     item['cells'], -item['level_rank'], -item['rank']))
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
                                                  'index_url', 'document_url', 'document_kind', 'fact_count', 'segment_axis', 'note',
                                                  'reason')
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
        earlier_set = {canonical for canonical, entry in line_members.items() if str(earlier) in entry['values']}
        later_set = {canonical for canonical, entry in line_members.items() if str(later) in entry['values']}
        if earlier_record['accession'] == later_record['accession']:
            if earlier_set != later_set and earlier_set and later_set:
                # One filing presents the two years in different structures (Netflix's fiscal 2013 10-K: fiscal 2011
                # as Domestic and International, fiscal 2012 with streaming and DVD apart).
                found.append({'line': line, 'between': [earlier, later], 'kind': 'reorganization',
                              'earlier_basis': {'filing': earlier_record['accession'], 'filed': earlier_record['filed']},
                              'later_basis': {'filing': later_record['accession'], 'filed': later_record['filed']},
                              'segments_added': sorted(later_set - earlier_set), 'segments_removed': sorted(earlier_set - later_set),
                              'scope': 'segments', 'within_one_filing': True,
                              'note': (f'The series shows fiscal {earlier} and fiscal {later} in different segment structures '
                                       'though one filing supplies both: the two years are not comparable segment by segment.')})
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
        if not added and not removed and earlier_set and later_set and earlier_set != later_set:
            # The filing supplying the earlier year shows the later one as the later filing does, but the
            # series' own two years are in different structures (the earlier year from an older layout).
            added, removed = sorted(later_set - earlier_set), sorted(earlier_set - later_set)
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


UP_C_NAME = re.compile(r'LLCUnit|LLCInterest|ExchangeAgreement|Unitholder|CommonUnitsMember|TaxReceivable|ExchangeableUnit|HoldingsUnit', re.I)


def filing_shapes(faces, annual, calendar, predecessor_ciks=()):
    """The scope signals the annual reports give (see ``scope_shape``): the shell-company cover tag of each 10-K since 2019, the latest
    10-K's sentence on exchangeable units, exchangeable securities on a balance sheet, a class of shares with no earnings per share
    beside a noncontrolling interest, the registrants the company succeeded, and a change of reporting entity in its balance sheets."""
    ordered = sorted((face for face in (faces or {}).values() if face.get('status') == 'read'),
                     key=lambda face: (face.get('filed') or '', face['accession']))
    shell = []
    for face in ordered:
        if (face.get('filed') or '') >= '2019-06-01' and face.get('_primary_text'):
            text = face['_primary_text']()
            if text and shell_company_flag(text):
                shell.append(face['filed'])
    sentence = next((units_statement(face)[0] for face in reversed(ordered[-2:]) if units_statement(face)[0]), None)
    exchangeable = any(exchangeable_shares(face, day) for face in ordered[-3:] for day in sorted(face_dates(face))[-1:])
    paired = False
    shares = ((annual or {}).get('lines') or {}).get('shares_outstanding') or {}
    for source in (shares.get('sources') or {}).values():
        parts = source.get('parts') or {}
        if parts.get('units_counted_as_converted') or parts.get('left_out') or source.get('classes_ambiguous'):
            paired = True
    # A class with no earnings per share beside a noncontrolling interest is an Up-C only where the filing's facts also name the units
    # (LLC units, an exchange agreement, a tax receivable agreement): a dual-class company with joint-venture partners is not one.
    names = set()
    for face in ordered[-3:]:
        index = face.get('_index')
        if index is None:
            continue
        names |= {concept for concept, _ in list(index.plain) + list(index.dimensioned) if UP_C_NAME.search(_local(concept))}
        names |= {_local(member) for cells in index.dimensioned.values() for dims in cells for _, member in dims if UP_C_NAME.search(_local(member))}
    change = _entity_change_year(calendar, {face['accession']: face for face in ordered})
    return {'shell_covers': shell, 'units_statement': sentence, 'exchangeable_classes': exchangeable,
            'paired_class': paired and bool(names), 'up_c_names': sorted(names)[:4],
            'predecessors': [int(item) for item in predecessor_ciks or ()], 'entity_change': change}


def collect_history(cik, *, cache_dir, companyfacts=None, years=DEFAULT_YEARS, as_of=None, fetch=None, offline=False,
                    segments=True, predecessor_ciks=(), index_max_age_hours=INDEX_MAX_AGE_HOURS,
                    max_document_bytes=MAX_SOURCE_BYTES, statements=True, jev_client=None, business_text=None):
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
    limit on one sec.gov document (the largest bank 10-Ks are 25-60 MB). With
    ``statements`` (the default) each annual report's face statements are read
    (its schema, presentation linkbase and instance) and the annual record's
    headline lines are taken from and tied to them (``face_statements`` and
    ``annual.face_checks`` in the output). ``jev_client`` optionally supplies a
    second signal for those presented rows; ``business_text`` is the public Item
    1 business opening used by that client for filer scope. With no client the
    output and behavior are unchanged.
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
    filings, prefetched, faces = None, None, {}
    if segments or statements:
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
        except HistoryUnavailable as error:
            filings = None
            gaps.append({'reason': f'Annual filings unavailable: {error}' if statements and not segments else
                         f'Segment history unavailable: {error}'})
    if filings is not None:
        # The window reaches two years past the calendar: the 10-Ks that restate its last years.
        in_window = window_filings(filings, calendar, offset, calendar[0]['fiscal_year'], calendar[-1]['fiscal_year'] + 2)
        prefetched = read_filings(cik, in_window, retriever)
        if statements:
            for filing, _ in in_window:
                read = prefetched.get(filing['accession'])
                if isinstance(read, tuple):
                    faces[filing['accession']] = face_statements(cik, filing, retriever, read[0], jev_client=jev_client)
                elif filing.get('is_xbrl'):
                    faces[filing['accession']] = {'accession': filing['accession'], 'form': filing['form'],
                                                  'filed': filing['filed'], 'status': 'unavailable',
                                                  'reason': f'The filing\'s XBRL could not be read: {read}'}
    read_faces = {accession: face for accession, face in faces.items() if face.get('status') == 'read'}
    latest_face = _face_for(read_faces, calendar[-1]['end']) if read_faces else None
    if latest_face is not None:
        # The category (captive finance) needs the latest balance sheet as presented.
        issuer = issuer_kind(gaap, identity['sic'], as_of, face=latest_face)
        result['issuer_kind'] = issuer
    result['annual'] = annual_record(payload, cik=cik, calendar=calendar, as_of=as_of, predecessors=predecessors,
                                     issuer=issuer, faces=faces)
    try:
        # Version 1's scope, from what the company files and reports. report_stage.scope_gate refuses a filer whose
        # 'supported' is False, and stops on None, before any paid call (collect_before_plan and pipeline._run).
        submissions = retriever.json(f'{SUBMISSIONS}/CIK{cik:010d}.json', mutable=True)
        shapes = filing_shapes(read_faces, result['annual'], calendar, predecessor_ciks)
        if reviewed_predecessor_ciks(cik):
            result['reporting_continuity_checked'] = True
        continuity = _reporting_continuity(cik, payload, predecessors, as_of)
        if continuity:
            result['reporting_continuity'] = continuity
            shapes['continuity_verified_cik'] = cik
        result['filer_scope'] = scope_from_submissions(gaap, submissions, as_of=as_of, business_text=business_text,
                                                       jev_client=jev_client, shapes=shapes)
    except (HistoryUnavailable, ValueError, TypeError) as error:
        result['filer_scope'] = {'supported': None, 'category': None, 'reasons': [f'Scope not read: {error}'], 'evidence': {}}
    if statements:
        result['face_statements'] = [face_summary(face) for face in faces.values()]
        if not faces:
            gaps.append({'reason': 'No annual report\'s face statements were read; the headline lines are company-facts '
                                   'readings, not tied to the statements (face_check "unavailable").'})
    if segments and filings is not None:
        try:
            # Each filing's own income statement: the concepts it presents, and its revenue top line for each year it
            # presents (a segment note is tied to its own filing's statement, not to a later restatement).
            by_year = (result.get('annual') or {}).get('issuer_kind_by_year') or {}
            face_income = {}
            for accession, face in (faces or {}).items():
                if face.get('status') != 'read':
                    continue
                tops = {}
                for entry in calendar:
                    top = face_top_line(face, (entry['start'], entry['end']), by_year.get(str(entry['fiscal_year'])))
                    if top is not None:
                        tops[entry['fiscal_year']] = Decimal(str(top['value']))
                face_income[accession] = {'concepts': set(_face_concepts(face, 'income') or ()), 'revenue': tops}
            result['segments'] = segment_history(cik, filings, retriever, calendar, offset, result['annual']['lines'],
                                                 first_year=calendar[0]['fiscal_year'], last_year=calendar[-1]['fiscal_year'],
                                                 prefetched=prefetched, face_income=face_income)
        except HistoryUnavailable as error:
            result['segments'] = None
            gaps.append({'reason': f'Segment history unavailable: {error}'})
    elif segments:
        result['segments'] = None
    result['retrieval'] = _retrieval(retriever)
    return result


def _retrieval(retriever):
    return {'network_requests': retriever.network_requests, 'cache_hits': retriever.cache_hits,
            'stale_indexes_reused': retriever.stale_reuse, 'offline': retriever.offline,
            'not_found': getattr(retriever, 'not_found', 0)}

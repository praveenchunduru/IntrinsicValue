"""Peer comparison for the research report and its workbook; every figure is traced.

``collect_peers(subject, peers, valuation_date=...)`` returns, for the subject and
each peer, market values and multiples at the valuation date's close, the latest
fiscal year's margins and returns, and fifteen-year series of operating margin,
return on invested capital, capital expenditure over revenue and revenue growth,
with a median row of the peers (the subject excluded). It replaces the hand-built
Peers sheet of the Walmart prototype (2026-11-28), whose figures it reproduces.

Sources, and nothing else:
- Prices and split events: Yahoo Finance daily chart (``/v8/finance/chart``), the
  regular-session close of the valuation date (or the last session before it, stated).
- Everything else: the SEC companyfacts record (``data.sec.gov/api/xbrl``), each
  figure with its concept, accession, form and filing date; the submissions record
  for the industry code and the annual-report form. Annual figures come only from
  annual reports (10-K) over a 350-380 day fiscal year, never from quarterly sums.
- Debt, finance leases, cash, noncontrolling interests, preferred stock and the
  share count are the package's own equity bridge (``inputs.canonical_reported_inputs``)
  on the latest fiscal year's balance sheet; operating lease liabilities are read on
  the same date. Where the bridge declines a line, ``peer_reading`` reads it directly
  by stated rules and labels it. ``balance_sheet='latest'`` (the default) then reads
  those lines on the latest balance sheet filed by the valuation date (a 10-Q) with
  the latest reported share count; ``'fiscal_year_end'`` keeps the year-end bridge,
  as the prototype workbook did. A share count filed before a stock split is put on
  the price's basis using the chart's split events.
- ROIC is ``roic.history`` (Mauboussin and Callahan, 2022) on the inputs
  ``evidence_tables`` builds; this module adds no ROIC arithmetic.

Rules
- Fiscal-year alignment: each company is taken at its own latest completed fiscal
  year, the latest annual period whose 10-K was filed by the valuation date, and
  its end date is recorded. Column k of every fifteen-year series is the fiscal
  year k years before that one (within 21 days of the anniversary). A year with no
  annual figures stays blank and breaks growth and ROIC, which need the prior year.
- Not meaningful ("n.m."): a multiple whose denominator (earnings, operating income,
  revenue, invested capital) is zero or negative, whose numerator (market value or
  enterprise value) is zero or negative, or which exceeds 100x, which means the
  denominator is under 1% of the numerator (near-zero earnings). "n.a." means an
  input is missing. Medians use only calculated multiples.
- Enterprise value = market value of equity + debt (financial debt and finance
  leases) + operating lease liabilities + noncontrolling interests + preferred stock
  - cash and short-term investments (model-style 1.5, debt including leases).
  The value without operating lease liabilities is also given, with operating
  income over it: operating income is after the whole operating-lease cost.
- EV over invested capital uses invested capital at the balance-sheet date; the
  same over the year's average capital (the prototype's Peers sheet) is also given.
- One-time items: applied only where the caller supplies items the filing itself
  separates (an income-statement line or the company's reconciliation), each with
  its filing. Companyfacts cannot tell a separate line from a note amount, so tagged
  impairment and restructuring amounts are listed as candidates and never applied.
- A peer whose annual report is a 20-F or 40-F, or whose 10-K is not in US
  dollars, is listed as excluded with the reason. The SIC fallback
  (``propose_peers``) runs only when no peer list is given, and says so.

Schema (all amounts in US dollars, shares in shares, ratios as fractions)::

  {"schema": "intrinsicvalue.peers/1", "subject": "WMT", "valuation_date": "2026-11-25",
   "currency": "USD", "balance_sheet_basis": "fiscal_year_end" | "latest", "years": 15,
   "peer_set": {"basis": "explicit" | "sic_fallback", "requested": [...], "included": [...],
                "excluded": [{"ticker", "reason"}], "fallback": {...} (sic_fallback only)},
   "companies": [record, ...],          # subject first, then peers in the order given
   "median": {"basis", "tickers", "figures": {name: {"value", "count"}},
              "multiples": {name: {"value", "count"}},
              "history": {series: [{"value", "count"}] * 15}},   # oldest first
   "rules": {...}, "gaps": [...]}

  record = {"ticker", "role": "subject" | "peer", "status": "included" | "excluded" | "unavailable",
   "reason", "issuer", "cik", "sic", "sic_description", "annual_form", "companyfacts_url",
   "fiscal_year": {"start", "end", "revenue_concept", "accession", "form", "filed"},
   "balance_sheet": {"date", "basis", "fiscal_year_bridge_date", "days_before_valuation_date",
                     "shares_date", "shares_basis", "line_basis": {line: "package_bridge" | "peer_reading"},
                     "lines_carried_from_fiscal_year", "bridge_coverage"},
   "figures": {name: {"value", "unit", "source", "as_of"?, "basis"?}},  # FIGURES below
   "multiples": {name: {"value", "status": "ok" | "n.m." | "n.a.", "reason", "numerator",
                        "denominator", "formula"}},
   "history": {"offsets": [-14..0], "fiscal_year_end": [...], "operating_margin": [...],
               "return_on_invested_capital": [...], "capital_expenditure_to_revenue": [...],
               "revenue_growth": [...], "capital_turnover": [...], "rows": [year detail with sources]},
   "one_time_items": [...], "one_time_item_candidates": [...], "notes": [...]}

  source = {"kind": "sec_companyfacts", "concept", "value", "accession", "form", "filed",
            "start"/"end" or "instant", "url", "filing_index"}
         | {"kind": "yahoo_chart", "url", "retrieved_at", "close_date", "timestamp", "field"}
         | {"kind": "computed", "formula", "facts": [...]}
         | {"kind": "filing", "accession", "form", "filed", "url", "location"}   # supplied items
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import math
import re
import statistics
import time
from urllib.parse import quote, urlencode

from . import roic
from .companyfacts import normalize_companyfacts
from .evidence_tables import ANNUAL_FORMS, DURATIONS, REVENUE, _annual_rows, _roic_inputs
from .inputs import canonical_reported_inputs
from .sec_directory import load_directory

SCHEMA = 'intrinsicvalue.peers/1'
YEARS = 15
# Pre-2018 taxonomy name (ASC 606 retired it). Kroger and Dollar General tag their
# fiscal 2011-2015 sales only with it; used only where none of the package's
# revenue concepts is reported for the year.
LEGACY_REVENUE = ('SalesRevenueGoodsNet',)
REVENUE_CONCEPTS = tuple(REVENUE) + LEGACY_REVENUE
# Net income to common for P/E: net income attributable to the parent
# (us-gaap:NetIncomeLoss, as evidence_tables) less preferred dividends where the
# income statement deducts them. Not the two-class "available to common" amount:
# market value counts every outstanding share, including the participating
# restricted shares that method sets aside (Kroger fiscal 2025: $1,016m, not $1,009m).
PREFERRED_DIVIDENDS = ('PreferredStockDividendsIncomeStatementImpact',)
OPERATING_LEASE_TOTAL = 'OperatingLeaseLiability'
OPERATING_LEASE_PARTS = ('OperatingLeaseLiabilityCurrent', 'OperatingLeaseLiabilityNoncurrent')
NOT_MEANINGFUL_CEILING = 100.0
ANNIVERSARY_DAYS = 21
STALE_FISCAL_YEAR_DAYS = 456   # fifteen months
# A later balance sheet whose total assets differ by more than this from the fiscal
# year end is flagged: Keurig Dr Pepper's debt and noncontrolling interests rose
# after its fiscal 2025 year end, which its fiscal-year earnings do not reflect.
ASSET_CHANGE_NOTE = .15
FOREIGN_FORMS = ('20-F', '20-F/A', '40-F', '40-F/A')
DOMESTIC_ANNUAL = ('10-K', '10-K/A', '10-KT', '10-KT/A')
CHART = 'https://query1.finance.yahoo.com/v8/finance/chart/'
COMPANYFACTS = 'https://data.sec.gov/api/xbrl/companyfacts/CIK{:010d}.json'
SUBMISSIONS = 'https://data.sec.gov/submissions/CIK{:010d}.json'
BROWSE = 'https://www.sec.gov/cgi-bin/browse-edgar?'
FRAMES = 'https://data.sec.gov/api/xbrl/frames/us-gaap/{}/USD/CY{}.json'
FRAME_CONCEPTS = ('Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax')
# EDGAR lists every registrant ever filed under a code, alphabetically, 100 a page;
# 7372 (prepackaged software) ran past 12 pages, which cut the list at the letter
# where it stopped (no Salesforce). A truncated listing is reported as such.
MAX_SIC_PAGES = 60
# Tagged amounts that are often one-time. Listed for the reader, never applied.
ONE_TIME_CANDIDATES = ('RestructuringCostsAndAssetImpairmentCharges', 'RestructuringCharges', 'AssetImpairmentCharges',
                       'GoodwillImpairmentLoss', 'GoodwillAndIntangibleAssetImpairment',
                       'ImpairmentOfIntangibleAssetsExcludingGoodwill', 'ImpairmentOfLongLivedAssetsHeldForUse',
                       'BusinessCombinationIntegrationRelatedCosts', 'BusinessCombinationAcquisitionRelatedCosts',
                       'LitigationSettlementExpense', 'GainLossRelatedToLitigationSettlement', 'SeveranceCosts1')
SERIES = ('operating_margin', 'return_on_invested_capital', 'capital_expenditure_to_revenue', 'revenue_growth',
          'capital_turnover')
FIGURES = ('revenue', 'operating_income', 'one_time_items', 'operating_income_before_one_time_items', 'net_income',
           'operating_margin', 'operating_margin_before_one_time_items', 'capital_expenditure_to_revenue',
           'invested_capital', 'average_invested_capital', 'capital_turnover', 'invested_capital_per_sales',
           'return_on_invested_capital', 'return_on_invested_capital_five_year_average', 'price',
           'shares_outstanding', 'market_value', 'debt', 'operating_lease_liabilities', 'debt_including_leases',
           'cash', 'noncontrolling_interests', 'preferred_stock', 'enterprise_value',
           'enterprise_value_excluding_operating_leases')
MULTIPLES = {
    'price_to_earnings': ('market_value', 'net_income', 'market value / net income'),
    'ev_to_operating_income': ('enterprise_value', 'operating_income', 'enterprise value / operating income'),
    'ev_to_operating_income_before_one_time_items': ('enterprise_value', 'operating_income_before_one_time_items',
                                                     'enterprise value / operating income before one-time items'),
    'ev_to_sales': ('enterprise_value', 'revenue', 'enterprise value / revenue'),
    'ev_to_invested_capital': ('enterprise_value', 'invested_capital',
                               'enterprise value / invested capital at the balance-sheet date'),
    'ev_to_average_invested_capital': ('enterprise_value', 'average_invested_capital',
                                       "enterprise value / the year's average invested capital"),
    'ev_excluding_operating_leases_to_operating_income': (
        'enterprise_value_excluding_operating_leases', 'operating_income',
        'enterprise value without operating lease liabilities / operating income'),
}
RULES = {
    'alignment': ('Each company at its latest completed fiscal year (latest annual period whose 10-K was filed by the '
                  'valuation date), end date recorded; series column k is the fiscal year k years earlier, within '
                  f'{ANNIVERSARY_DAYS} days of the anniversary. Annual figures only, from annual reports over 350-380 '
                  'days; no trailing-twelve-month figure is used.'),
    'not_meaningful': ('n.m. when the denominator is zero or negative, the numerator is zero or negative, or the '
                       f'multiple exceeds {NOT_MEANINGFUL_CEILING:.0f}x (denominator under 1% of the numerator: near-zero '
                       'earnings). n.a. when an input is missing.'),
    'enterprise_value': ('market value of equity + debt (financial debt and finance leases) + operating lease '
                         'liabilities + noncontrolling interests + preferred stock - cash and short-term investments'),
    'invested_capital': ('roic.invested_capital (Mauboussin and Callahan, 2022, operating approach) at the fiscal '
                         'year end; ROIC divides NOPAT by the average of opening and closing capital'),
    'balance_sheet': ("latest (default): the latest balance sheet filed by the valuation date, read on the fiscal-year "
                      "bridge's concepts or else the peer-reading rules; operating leases, noncontrolling interests and "
                      "preferred stock keep the fiscal-year amount where a quarterly report leaves them untagged; if "
                      "debt and cash cannot both be read there, the whole fiscal-year bridge is kept. fiscal_year_end: "
                      "the package's equity bridge on the latest fiscal year's balance sheet."),
    'shares': ("The count that goes with the balance-sheet basis (latest: the latest balance-sheet or cover count filed "
               "by the valuation date); a count filed before a stock split is multiplied by the split ratio from the "
               "chart's split events; Yahoo's ordinary shares only where the SEC record holds no entity-wide count."),
    'net_income': ('us-gaap:NetIncomeLoss less preferred dividends; ProfitLoss less the noncontrolling share where '
                   'NetIncomeLoss is not tagged.'),
    'median': 'Median of the included peers; the subject is excluded; n.m. and n.a. are left out.',
    'one_time_items': ('Only items the caller supplies from the filing, each with its accession; tagged candidates are '
                       'listed and not applied.'),
}


# --------------------------------------------------------------------------- small helpers

def _day(value):
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def _finite(value):
    return (value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            else None)


def _number(value):
    """A JSON number (int when whole) from an int, float or Decimal, else None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    return int(number) if number == int(number) and abs(number) < 2 ** 53 else number


def _ratio(numerator, denominator):
    if numerator is None or denominator in (None, 0):
        return None
    return numerator / denominator


def _symbol(value):
    if not isinstance(value, str):
        raise ValueError('Tickers must be strings')
    value = value.strip()
    if not value.isascii() or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.\-]{0,14}', value):
        raise ValueError(f'Unsupported ticker: {value[:20]!r}')
    return value.upper().replace('.', '-')


def _filing_index(cik, accession):
    if not cik or not isinstance(accession, str):
        return None
    return f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace("-", "")}/{accession}-index.htm'


def _fact(row, concept, cik, url, unit=None):
    """Source record for one companyfacts observation."""
    namespace = 'dei' if concept.startswith('EntityCommon') else 'us-gaap'
    result = {'kind': 'sec_companyfacts', 'concept': concept if ':' in concept else f'{namespace}:{concept}',
              'value': _number(row.get('val')), 'accession': row.get('accn'), 'form': row.get('form'),
              'filed': row.get('filed')}
    if row.get('start'):
        result.update(start=row['start'], end=row['end'])
    else:
        result['instant'] = row.get('end')
    if unit:
        result['unit'] = unit
    result.update(url=url, filing_index=_filing_index(cik, row.get('accn')))
    return result


def _bridge_fact(fact, cik):
    """Source record for a fact the package's equity bridge selected."""
    result = {'kind': 'sec_companyfacts', 'concept': fact.get('concept'), 'value': _number(fact.get('value')),
              'accession': fact.get('accession_number'), 'form': fact.get('form'), 'filed': fact.get('filing_date')}
    if fact.get('instant'):
        result['instant'] = fact['instant']
    else:
        result.update(start=fact.get('start_date'), end=fact.get('end_date'))
    result.update(url=fact.get('source_url'), filing_index=_filing_index(cik, fact.get('accession_number')))
    return result


def _computed(formula, facts=()):
    return {'kind': 'computed', 'formula': formula, **({'facts': list(facts)} if facts else {})}


def _figure(value, unit, source, **extra):
    return {'value': _number(value) if unit != 'ratio' else _finite(value), 'unit': unit, 'source': source, **extra}


# --------------------------------------------------------------------------- annual facts

def _pick_duration(gaap, concepts, start, end, currency, as_of):
    """(value, concept, row) by evidence_tables._duration's rule: first concept, latest filing."""
    for concept in concepts:
        best = None
        for unit, row in _annual_rows(gaap, concept, as_of):
            if unit not in ({currency, 'shares', currency + '/shares'}):
                continue
            if row.get('start') == start and row['end'] == end and (best is None or row['filed'] > best['filed']):
                best = row
        if best is not None:
            return best['val'], concept, best
    return None, None, None


def _pick_instant(gaap, concepts, end, unit_name, as_of):
    """(value, concept, row) by evidence_tables._instant's rule (unit 'pure' for rates)."""
    for concept in concepts:
        best = None
        for unit, row in _annual_rows(gaap, concept, as_of):
            if unit != unit_name or 'start' in row:
                continue
            if row['end'] == end and (best is None or row['filed'] > best['filed']):
                best = row
        if best is not None:
            return best['val'], concept, best
    return None, None, None


def annual_periods(gaap, as_of=None):
    """Every annual revenue period, oldest first, by evidence_tables._fiscal_years's rule.

    The package's revenue concepts come first in its order; reported total revenues
    above every narrower amount for the period are selected. ``LEGACY_REVENUE`` is
    tried only where none of the package's concepts is reported for the year.
    """
    by_end = {}
    for concept in REVENUE_CONCEPTS:
        for unit, row in _annual_rows(gaap, concept, as_of):
            start, end = _day(row.get('start')), _day(row['end'])
            if len(unit) != 3 or not start or not 350 <= (end - start).days <= 380:
                continue
            options = by_end.setdefault(row['end'], {})
            current = options.get(concept)
            if current is None or row['filed'] > current[0]['filed']:
                options[concept] = (row, unit)
    periods = []
    for end in sorted(by_end):
        options = by_end[end]
        chosen = next(concept for concept in REVENUE_CONCEPTS if concept in options)
        total = options.get('Revenues')
        if (total and chosen != 'Revenues' and
                all(row['start'] == total[0]['start'] and unit == total[1] and row['val'] <= total[0]['val']
                    for row, unit in options.values()) and
                any(row['val'] != total[0]['val'] for row, _ in options.values())):
            chosen = 'Revenues'
        row, unit = options[chosen]
        periods.append({'start': row['start'], 'end': end, 'revenue': row['val'], 'revenue_concept': chosen,
                        'currency': unit, 'row': row})
    return periods


def _roic_sources(gaap, period, inputs, as_of, cik, url):
    """The companyfacts observations behind one year's ROIC inputs, checked against the values used."""
    start, end, currency = period['start'], period['end'], period['currency']
    facts, specs = [], []
    for name in ('operating_income', 'income_tax_expense', 'pretax_income'):
        specs.append((name, DURATIONS[name], 'duration'))
    specs += [(name, concepts, 'duration') for name, concepts in roic.DURATIONS.items()]
    specs += [(name, concepts, 'instant') for name, concepts in roic.INSTANTS.items()]
    specs += [(name, concepts, 'rate') for name, concepts in roic.RATES.items()]
    for name, concepts, kind in specs:
        value = inputs.get(name)
        if value is None:
            continue
        if kind == 'duration':
            found, concept, row = _pick_duration(gaap, concepts, start, end, currency, as_of)
        else:
            found, concept, row = _pick_instant(gaap, concepts, end, 'pure' if kind == 'rate' else currency, as_of)
        if row is not None and found == value:
            facts.append(dict(_fact(row, concept, cik, url), field=name))
        else:
            basis = inputs.get('deferred_tax_basis') if name == 'deferred_tax_expense' else None
            facts.append({'field': name, 'value': _number(value),
                          'basis': basis or ('derived: net income plus income tax expense' if name == 'pretax_income'
                                             else 'derived by evidence_tables')})
    return facts


def history(payload, *, as_of, years=YEARS, cik=None):
    """Fifteen fiscal years aligned on the latest completed one, oldest first, with sources."""
    gaap = ((payload or {}).get('facts') or {}).get('us-gaap') or {}
    url = COMPANYFACTS.format(int(cik)) if cik else None
    periods = annual_periods(gaap, as_of)
    if not periods:
        return None
    latest = _day(periods[-1]['end'])
    slots = {}
    for period in periods:
        gap = (latest - _day(period['end'])).days
        offset = round(gap / 365.2425)
        if 0 <= offset <= years and abs(gap - offset * 365.2425) <= ANNIVERSARY_DAYS:
            if offset not in slots or abs(gap - offset * 365.2425) < abs(
                    (latest - _day(slots[offset]['end'])).days - offset * 365.2425):
                slots[offset] = period
    chronological = [slots[offset] for offset in sorted(slots, reverse=True)]
    inputs = [_roic_inputs(gaap, period, as_of) for period in chronological]
    measures, _ = roic.history(inputs)
    by_end = {period['end']: (period, row, measure) for period, row, measure in zip(chronological, inputs, measures)}
    rows = []
    for offset in range(years - 1, -1, -1):
        period = slots.get(offset)
        if period is None:
            rows.append({'offset': -offset, 'fiscal_year_end': None, 'status': 'no annual figures for this fiscal year'})
            continue
        _, inputs_row, measure = by_end[period['end']]
        start, end, currency = period['start'], period['end'], period['currency']
        revenue = period['revenue']
        operating, oi_concept, oi_row = _pick_duration(gaap, DURATIONS['operating_income'], start, end, currency, as_of)
        capex, cx_concept, cx_row = _pick_duration(gaap, DURATIONS['capital_expenditure'], start, end, currency, as_of)
        net, ni_concept, ni_row = _pick_duration(gaap, DURATIONS['net_income'], start, end, currency, as_of)
        prior = slots.get(offset + 1)
        growth = None
        if prior and roic._consecutive({'fiscal_year_end': prior['end']}, {'fiscal_year_end': end}) and prior['revenue'] > 0:
            growth = (revenue - prior['revenue']) / prior['revenue']
        sources = {'revenue': _fact(period['row'], period['revenue_concept'], cik, url, currency)}
        for name, row, concept in (('operating_income', oi_row, oi_concept), ('capital_expenditure', cx_row, cx_concept),
                                   ('net_income', ni_row, ni_concept)):
            if row is not None:
                sources[name] = _fact(row, concept, cik, url, currency)
        if prior:
            sources['prior_revenue'] = _fact(prior['row'], prior['revenue_concept'], cik, url, currency)
        roic_value = measure.get('return_on_invested_capital')
        rows.append({
            'offset': -offset, 'fiscal_year_start': start, 'fiscal_year_end': end, 'currency': currency,
            'status': 'reported', 'revenue': _number(revenue), 'revenue_concept': period['revenue_concept'],
            'operating_income': _number(operating), 'net_income': _number(net), 'capital_expenditure': _number(capex),
            'operating_margin': _ratio(operating, revenue), 'capital_expenditure_to_revenue': _ratio(capex, revenue),
            'revenue_growth': growth, 'nopat': measure.get('nopat'), 'nopat_tax_rate': measure.get('nopat_tax_rate'),
            'nopat_tax_basis': measure.get('nopat_tax_basis'),
            'operating_lease_interest': measure.get('operating_lease_interest'),
            'invested_capital': measure.get('invested_capital'),
            'average_invested_capital': measure.get('average_invested_capital'),
            'capital_turnover': measure.get('capital_turnover'), 'return_on_invested_capital': roic_value,
            'return_on_capital_unbounded': bool(measure.get('return_on_capital_unbounded')),
            'sources': sources,
            'roic_source': _computed('roic.history: NOPAT / average of opening and closing invested capital '
                                     '(Mauboussin and Callahan, 2022)',
                                     _roic_sources(gaap, period, inputs_row, as_of, cik, url)),
        })
    return {'offsets': [row['offset'] for row in rows], 'latest_end': periods[-1]['end'],
            'fiscal_year_end': [row['fiscal_year_end'] for row in rows],
            **{series: [row.get(series) for row in rows] for series in SERIES},
            'rows': rows, 'latest_period': periods[-1]}


# --------------------------------------------------------------------------- market price

def chart_url(symbol, valuation_date, since=None):
    """Daily bars and split events from ``since`` (or two weeks before) through the valuation date."""
    day = _day(valuation_date)
    midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    start = midnight - timedelta(days=14)
    since = _day(since)
    if since and since < start.date():
        start = datetime(since.year, since.month, since.day, tzinfo=timezone.utc)
    query = urlencode({'interval': '1d', 'period1': int(start.timestamp()),
                       'period2': int((midnight + timedelta(days=1)).timestamp()), 'events': 'split'})
    return CHART + quote(symbol, safe='') + '?' + query


def splits(chart, after, through):
    """[(date, ratio)] of stock splits dated after ``after`` and on or before ``through`` (exchange dates)."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        result = chart['chart']['result'][0]
        zone = ZoneInfo(result['meta'].get('exchangeTimezoneName') or 'America/New_York')
        events = ((result.get('events') or {}).get('splits') or {}).values()
    except (KeyError, IndexError, TypeError, AttributeError, ZoneInfoNotFoundError, ValueError):
        return []
    found = []
    for event in events:
        stamp, top, bottom = (_finite(event.get(key)) for key in ('date', 'numerator', 'denominator'))
        if stamp is None or not top or not bottom or top <= 0 or bottom <= 0:
            continue
        day = datetime.fromtimestamp(stamp, zone).date()
        if _day(after) < day <= _day(through):
            found.append((day.isoformat(), top / bottom))
    return sorted(found)


def closing_price(chart, symbol, valuation_date, *, now=None):
    """(price, None) at the regular-session close on or before the valuation date, or (None, reason).

    The bar date is the exchange-local date of Yahoo's daily timestamp (the session
    open). A bar for a session still open at ``now`` is not a close. The close is
    Yahoo's ``close`` series (split-adjusted, not dividend-adjusted) rounded to the
    quote's own price precision (``priceHint``).
    """
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        result = chart['chart']['result'][0]
        meta, stamps = result['meta'], result['timestamp']
        closes = result['indicators']['quote'][0]['close']
    except (KeyError, IndexError, TypeError):
        return None, 'Yahoo chart has no daily closes'
    if str(meta.get('symbol', '')).upper() != symbol:
        return None, 'Yahoo chart identifies a different symbol'
    if meta.get('currency') != 'USD':
        return None, f'Yahoo quote currency is {meta.get("currency")}, not USD'
    try:
        zone = ZoneInfo(meta.get('exchangeTimezoneName') or '')
    except (ZoneInfoNotFoundError, ValueError):
        return None, 'Yahoo chart has no exchange timezone'
    day, now = _day(valuation_date), time.time() if now is None else now
    session = (meta.get('currentTradingPeriod') or {}).get('regular') or {}
    bars = []
    for stamp, close in zip(stamps or [], closes or []):
        if _finite(stamp) is None or _finite(close) is None or close <= 0:
            continue
        local = datetime.fromtimestamp(stamp, zone).date()
        open_session = (isinstance(session.get('start'), int) and isinstance(session.get('end'), int)
                        and session['start'] <= stamp < session['end'] and now < session['end'])
        if local <= day and not open_session:
            bars.append((local, stamp, close))
    if not bars:
        return None, f'No completed regular-session close on or before {day.isoformat()}'
    local, stamp, close = max(bars)
    hint = meta.get('priceHint')
    digits = hint if isinstance(hint, int) and not isinstance(hint, bool) and 0 <= hint <= 6 else 4
    return {'value': round(close, digits), 'close_date': local.isoformat(), 'timestamp': int(stamp),
            'exchange': meta.get('fullExchangeName') or meta.get('exchangeName'), 'rounded_to_decimals': digits}, None


# --------------------------------------------------------------------------- balance sheet

def _components_total(components):
    return sum(float(item.get('value') or 0) for item in (components or {}).values())


def _component_sources(components, cik):
    return [_bridge_fact(fact, cik) for item in (components or {}).values() for fact in item.get('facts') or []]


def _component_concepts(components):
    """One concept per bridge component (its observations repeat one concept), or None.

    A component that is zero on the bridge date is marked optional with a leading
    '?': on a later date it is added where reported and taken as still zero where
    not. None marks a line that cannot be read again by concept: a derived
    component (noncontrolling interests as total less parent equity) or one whose
    observations name more than one concept.
    """
    concepts = []
    for item in (components or {}).values():
        found = {fact.get('concept') for fact in item.get('facts') or [] if fact.get('concept')}
        stated = item.get('concept')
        if not float(item.get('value') or 0):
            concepts += ['?' + concept for concept in found]
            continue
        if len(found) != 1 or (stated is None and 'concept' in item):
            return None
        concepts.append(found.pop())
    return concepts


def _line(value, source, concepts):
    return {'value': value, 'source': source, 'concepts': concepts}


def _operating_leases(gaap, end, currency, as_of, cik, url):
    """(line, note) for operating lease liabilities on the balance-sheet date."""
    value, concept, row = _pick_instant(gaap, (OPERATING_LEASE_TOTAL,), end, currency, as_of)
    if row is not None:
        return _line(value, _fact(row, concept, cik, url, currency), ['us-gaap:' + concept]), None
    parts = [_pick_instant(gaap, (concept,), end, currency, as_of) for concept in OPERATING_LEASE_PARTS]
    if all(row is not None for _, _, row in parts):
        return _line(sum(value for value, _, _ in parts),
                     _computed('current + noncurrent operating lease liabilities',
                               [_fact(row, concept, cik, url, currency) for _, concept, row in parts]),
                     ['us-gaap:' + concept for concept in OPERATING_LEASE_PARTS]), None
    if parts[1][2] is not None:
        return (_line(parts[1][0], _fact(parts[1][2], parts[1][1], cik, url, currency), ['us-gaap:' + parts[1][1]]),
                'Only the noncurrent operating lease liability is tagged; the current part is not added.')
    return (_line(0, _computed('no operating lease liability concept reported on the date; zero by assumption'), []),
            'No operating lease liability is tagged on the balance-sheet date; taken as zero, an assumption.')


def _share_source(payload, count, instant, cik, as_of):
    """The observation behind the bridge's share count, by concept, date and value."""
    for namespace, concept in (('us-gaap', 'CommonStockSharesOutstanding'), ('dei', 'EntityCommonStockSharesOutstanding')):
        record = (((payload.get('facts') or {}).get(namespace) or {}).get(concept) or {})
        rows = [row for row in (record.get('units') or {}).get('shares') or []
                if isinstance(row, dict) and row.get('end') == instant and _number(row.get('val')) == count
                and str(row.get('filed', '')) <= as_of]
        if rows:
            row = min(rows, key=lambda item: item['filed'])
            return _fact(row, f'{namespace}:{concept}', cik, COMPANYFACTS.format(int(cik)))
    return _computed('share count selected by inputs.canonical_reported_inputs (by share class or derived)')


# Where the package's bridge declines a line (a conflict it will not resolve, or
# a concept it does not read), the peer table reads the balance sheet directly by
# these rules, in order, and labels the line ``peer_reading``. PepsiCo, Monster and
# Mondelez (2026-11-27) need it: a debt-scope conflict, no debt tagged at all, and
# cash tagged only with the concept that includes discontinued operations.
DEBT_READINGS = (
    ('DebtAndCapitalLeaseObligations',),
    ('LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities', 'SHORT_TERM'),
    ('LongTermDebtAndCapitalLeaseObligationsCurrent', 'LongTermDebtAndCapitalLeaseObligations', 'SHORT_TERM'),
    ('DebtCurrent', 'LongTermDebtAndCapitalLeaseObligations'),
    ('DebtCurrent', 'LongTermDebtNoncurrent', 'FINANCE_NONCURRENT'),
    # Last, and never beside a reported current-debt total: a short-term borrowings line
    # can repeat current debt including current maturities (PepsiCo: $6,861m both).
    ('LongTermDebt', 'SHORT_TERM', 'FINANCE_TOTAL'),
)
SHORT_TERM = (('ShortTermBorrowings',), ('CommercialPaper', 'OtherShortTermBorrowings'), ('CommercialPaper',))
CASH_READINGS = (('CashCashEquivalentsAndShortTermInvestments',),
                 ('CashAndCashEquivalentsAtCarryingValue', 'INVESTMENTS'),
                 ('CashAndCashEquivalentsAtCarryingValueIncludingDiscontinuedOperations', 'INVESTMENTS'))
SHORT_INVESTMENTS = ('ShortTermInvestments', 'MarketableSecuritiesCurrent', 'AvailableForSaleSecuritiesDebtSecuritiesCurrent')


def _balance_rows(gaap, concept, day, as_of, unit='USD'):
    """Observations of an instant concept on ``day`` filed by ``as_of`` (annual or quarterly forms)."""
    for row in (((gaap.get(concept) or {}).get('units') or {}).get(unit) or []):
        if (isinstance(row, dict) and 'start' not in row and row.get('end') == day and _day(row.get('filed')) and
                row['filed'] <= as_of and row.get('form') in ('10-Q', '10-Q/A', *ANNUAL_FORMS) and
                _finite(row.get('val')) is not None):
            yield row


def _balance(gaap, concept, day, as_of):
    """The latest-filed observation of ``concept`` on ``day`` (a restatement supersedes), or None."""
    rows = list(_balance_rows(gaap, concept, day, as_of))
    return max(rows, key=lambda row: row['filed']) if rows else None


def peer_reading(gaap, day, *, as_of, cik):
    """Debt, cash, noncontrolling interests and preferred stock read directly on ``day``, by DEBT_READINGS etc."""
    url = COMPANYFACTS.format(int(cik))
    def facts(names):
        return [_fact(row, name, cik, url, 'USD') for name, row in names]
    def short_term():
        for group in SHORT_TERM:
            found = [(name, _balance(gaap, name, day, as_of)) for name in group]
            if all(row is not None for _, row in found):
                return found
        return []
    out = {}
    current_debt = _balance(gaap, 'DebtCurrent', day, as_of) is not None
    for rule in DEBT_READINGS:
        if rule[0] == 'LongTermDebt' and current_debt:
            continue
        parts, complete = [], True
        for name in rule:
            if name == 'SHORT_TERM':
                parts += short_term()
            elif name == 'FINANCE_NONCURRENT':
                row = _balance(gaap, 'FinanceLeaseLiabilityNoncurrent', day, as_of)
                parts += [('FinanceLeaseLiabilityNoncurrent', row)] if row is not None else []
            elif name == 'FINANCE_TOTAL':
                row = _balance(gaap, 'FinanceLeaseLiability', day, as_of)
                parts += [('FinanceLeaseLiability', row)] if row is not None else []
            else:
                row = _balance(gaap, name, day, as_of)
                complete = complete and row is not None
                parts.append((name, row))
        if complete:
            out['debt'] = _line(sum(row['val'] for _, row in parts), _computed(
                'peer reading: ' + ' + '.join(name for name, _ in parts), facts(parts)),
                ['us-gaap:' + name for name, _ in parts])
            break
    else:
        from .inputs import FINANCING_ABSENCE_SCAN
        reported = sorted(concept for concept in FINANCING_ABSENCE_SCAN
                          if _balance(gaap, concept.split(':')[-1], day, as_of) is not None)
        if not reported:
            out['debt'] = _line(0, _computed('peer reading: no debt, borrowing or finance lease concept is reported on '
                                             'the date; zero by assumption'), [])
        else:
            out['debt_unread'] = reported
    for rule in CASH_READINGS:
        row = _balance(gaap, rule[0], day, as_of)
        if row is None:
            continue
        parts = [(rule[0], row)]
        if 'INVESTMENTS' in rule:
            extra = next(((name, found) for name in SHORT_INVESTMENTS
                          if (found := _balance(gaap, name, day, as_of)) is not None), None)
            parts += [extra] if extra else []
        out['cash'] = _line(sum(row['val'] for _, row in parts), _computed(
            'peer reading: ' + ' + '.join(name for name, _ in parts), facts(parts)),
            ['us-gaap:' + name for name, _ in parts])
        break
    nci = [(name, row) for name in ('MinorityInterest', 'RedeemableNoncontrollingInterestEquityCarryingAmount')
           if (row := _balance(gaap, name, day, as_of)) is not None]
    if not any(name == 'MinorityInterest' for name, _ in nci):
        row = _balance(gaap, 'NonredeemableNoncontrollingInterest', day, as_of)
        nci += [('NonredeemableNoncontrollingInterest', row)] if row is not None else []
    out['noncontrolling_interests'] = _line(sum(row['val'] for _, row in nci), _computed(
        'peer reading: ' + (' + '.join(name for name, _ in nci) if nci else
                            'no noncontrolling interest reported; zero by assumption'), facts(nci)),
        ['us-gaap:' + name for name, _ in nci])
    preferred = _balance(gaap, 'PreferredStockValue', day, as_of)
    out['preferred_stock'] = _line(preferred['val'] if preferred else 0, _computed(
        'peer reading: ' + ('PreferredStockValue' if preferred else 'no preferred stock reported; zero by assumption'),
        facts([('PreferredStockValue', preferred)] if preferred else [])),
        ['us-gaap:PreferredStockValue'] if preferred and preferred['val'] else [])
    return out


def shares_reading(payload, day, *, as_of, cik):
    """(count, source, date, basis) for outstanding shares on ``day``, or None.

    The balance-sheet count on the date, its latest filing (a split restatement
    supersedes the original); else the earliest annual-report cover count within
    60 days after the date.
    """
    url = COMPANYFACTS.format(int(cik))
    gaap = (payload.get('facts') or {}).get('us-gaap') or {}
    rows = list(_balance_rows(gaap, 'CommonStockSharesOutstanding', day, as_of, 'shares'))
    if rows:
        row = max(rows, key=lambda item: item['filed'])
        basis = 'balance-sheet count on the date, latest filing' + (
            ' (restated after the original report)' if len({item['val'] for item in rows}) > 1 else '')
        return row['val'], _fact(row, 'us-gaap:CommonStockSharesOutstanding', cik, url), day, basis
    cover = (((payload.get('facts') or {}).get('dei') or {}).get('EntityCommonStockSharesOutstanding') or {})
    limit = (_day(day) + timedelta(days=60)).isoformat()
    rows = [item for item in ((cover.get('units') or {}).get('shares') or [])
            if isinstance(item, dict) and day <= str(item.get('end')) <= limit and str(item.get('filed')) <= as_of
            and item.get('form') in ANNUAL_FORMS and _finite(item.get('val'))]
    if rows:
        first = min(item['end'] for item in rows)
        values = {item['val'] for item in rows if item['end'] == first}
        if len(values) == 1:
            row = max((item for item in rows if item['end'] == first), key=lambda item: item['filed'])
            return row['val'], _fact(row, 'dei:EntityCommonStockSharesOutstanding', cik, url), first, (
                f'annual-report cover count {(_day(first) - _day(day)).days} days after the date')
    return None


TIMESERIES = 'https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/'


def timeseries_url(symbol, valuation_date):
    day = _day(valuation_date)
    end = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(days=1)
    query = urlencode({'type': 'annualOrdinarySharesNumber,quarterlyOrdinarySharesNumber',
                       'period1': int((end - timedelta(days=3 * 366)).timestamp()), 'period2': int(end.timestamp())})
    return TIMESERIES + quote(symbol, safe='') + '?' + query


def yahoo_shares(payload, symbol, *, fiscal_end, valuation_date, basis, url):
    """(count, source, date, basis) from Yahoo's ordinary-share series, the secondary fallback, or None.

    Used only where the SEC record holds no entity-wide count: Block and
    Constellation Brands report outstanding shares only by class on their covers,
    which companyfacts does not carry. On the fiscal-year basis the annual count
    dated within a week of the fiscal year end (Yahoo dates month ends); on the
    latest basis the latest count dated by the valuation date.
    """
    rows = []
    try:
        records = payload['timeseries']['result']
    except (KeyError, TypeError):
        return None
    for record in records if isinstance(records, list) else []:
        meta = record.get('meta') if isinstance(record, dict) else None
        if not isinstance(meta, dict) or [str(item).upper() for item in meta.get('symbol') or []] != [symbol]:
            continue
        for kind in meta.get('type') or []:
            for row in record.get(kind) or []:
                value = _finite(((row or {}).get('reportedValue') or {}).get('raw'))
                when = _day((row or {}).get('asOfDate'))
                if value and value > 0 and when and when <= _day(valuation_date):
                    rows.append((when.isoformat(), kind, value))
    if basis == 'latest':
        chosen = max(rows) if rows else None
    else:
        near = [row for row in rows if row[1].startswith('annual') and abs((_day(row[0]) - _day(fiscal_end)).days) <= 7]
        chosen = min(near, key=lambda row: abs((_day(row[0]) - _day(fiscal_end)).days)) if near else None
    if not chosen:
        return None
    when, kind, value = chosen
    return (value, {'kind': 'yahoo_fundamentals_timeseries', 'url': url, 'type': kind, 'as_of_date': when,
                    'field': 'reportedValue.raw', 'filed': when,
                    'retrieved_at': datetime.now(timezone.utc).isoformat(timespec='seconds')},
            when, 'secondary: Yahoo ordinary shares, because the SEC record has no entity-wide count')


def fiscal_year_bridge(payload, identity, *, as_of):
    """The package's equity bridge on the latest fiscal year's balance sheet, by line, with sources."""
    cik = int(identity['cik_str'])
    source = normalize_companyfacts(payload, identity=identity, source_id='SEC-' + identity['ticker'], as_of=as_of,
                                    entity_record_complete=True)
    reported = canonical_reported_inputs([source], as_of=as_of)
    debt_bridge, claims = reported.get('net_debt_bridge') or {}, reported.get('other_claims_bridge') or {}
    coverage = reported.get('coverage') or {}
    out = {'date': debt_bridge.get('as_of') or claims.get('as_of'), 'currency': reported.get('currency'),
           'coverage': {key: coverage.get(key) for key in ('status', 'fields', 'conflicts', 'notes')}}
    if debt_bridge:
        components = dict(debt_bridge.get('debt_components') or {})
        lease_claim = claims.get('finance_lease_claim')
        if lease_claim and not claims.get('finance_leases_included_in_net_debt'):
            by_concept = {}
            for fact in claims.get('source_facts') or []:
                if 'Lease' in str(fact.get('concept')):
                    by_concept.setdefault(fact['concept'], []).append(fact)
            for concept, facts in by_concept.items():
                components['finance_lease ' + concept] = {'value': facts[0].get('value'), 'facts': facts}
        out['debt'] = _line(_components_total(components), _computed(
            'financial debt plus finance leases (inputs.canonical_reported_inputs; finance leases inside the debt '
            f'subtotal: {bool(claims.get("finance_leases_included_in_net_debt"))})', _component_sources(components, cik)),
            _component_concepts(components))
        if abs(out['debt']['value'] - float(debt_bridge['debt']) - float(
                0 if claims.get('finance_leases_included_in_net_debt') else (lease_claim or 0))) > 1:
            raise ValueError('Debt components do not add to the bridge debt and finance leases')
        cash = debt_bridge.get('cash_components') or {}
        out['cash'] = _line(float(debt_bridge['selected_cash_and_nonoperating_investments']), _computed(
            'cash and cash equivalents plus selected short-term investments (inputs.CASH_POLICY)',
            _component_sources(cash, cik)), _component_concepts(cash))
    components = claims.get('components') if isinstance(claims.get('components'), dict) else None
    if components is not None:
        nci = {name: item for name, item in components.items()
               if name in ('noncontrolling_interests', 'redeemable_noncontrolling_interests')}
        out['noncontrolling_interests'] = _line(_components_total(nci), _computed(
            'noncontrolling interests plus redeemable noncontrolling interests at carrying value' +
            ('' if nci else '; none reported, zero by assumption'), _component_sources(nci, cik)),
            _component_concepts(nci))
        preferred = components.get('preferred_stock')
        if preferred:
            amount = preferred.get('carrying_value_not_deducted', preferred.get('value'))
            item = dict(preferred, value=amount)
            out['preferred_stock'] = _line(float(amount or 0), _computed(
                'preferred stock at carrying value', _component_sources({'p': item}, cik)), _component_concepts({'p': item}))
        else:
            out['preferred_stock'] = _line(0, _computed('no preferred stock reported; zero by assumption'), [])
        benefits = components.get('defined_benefit_obligations')
        if benefits:
            out['memo_defined_benefit_obligations'] = _number(benefits.get('value'))
    nonoperating = reported.get('nonoperating_assets_bridge') or {}
    if nonoperating:
        out['memo_nonoperating_investments'] = _number(nonoperating.get('nonoperating_assets'))
    actuals, dates = reported.get('actuals') or {}, reported.get('input_dates') or {}
    if actuals.get('shares_outstanding'):
        instant = (dates.get('shares_outstanding') or {}).get('instant')
        out['shares'] = (actuals['shares_outstanding'],
                         _share_source(payload, actuals['shares_outstanding'], instant, cik, as_of),
                         instant, (dates.get('shares_outstanding') or {}).get('basis'))
    return out


# Short-term financing categories a later balance sheet can add although the
# fiscal-year bridge had none; inside these totals they are already counted.
LATER_SHORT_TERM = ('ShortTermBorrowings', 'CommercialPaper', 'OtherShortTermBorrowings', 'NotesAndLoansPayable',
                    'ShortTermBankLoansAndNotesPayable', 'ShortTermNonBankLoansAndNotesPayable', 'LineOfCredit')
COVERING_TOTALS = ('DebtCurrent', 'DebtAndCapitalLeaseObligations', 'DebtLongtermAndShorttermCombinedAmount')
# A total and the two parts that make it, where the parts are not the total's name
# with Current and Noncurrent appended.
PARTS = {'LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities':
         ('LongTermDebtAndCapitalLeaseObligationsCurrent', 'LongTermDebtAndCapitalLeaseObligations')}
# Concepts that may stand in for missing components: balance-sheet financing and cash lines.
STAND_IN = re.compile(r'Debt|Borrowing|CommercialPaper|NotesAndLoans|LoansPayable|NotesPayable|Lease|Cash|Investments')


def latest_bridge(payload, fiscal, *, as_of, cik):
    """The bridge read on the latest balance sheet filed by ``as_of`` (a 10-Q), line by line, on its own concepts.

    A concept missing on that date is read, in order: through its current and
    noncurrent parts; through a concept that reported exactly the missing
    components' amount on the bridge date (PepsiCo's short-term borrowings line
    equals its current debt; Coca-Cola's notes and loans payable equal its
    commercial paper and other short-term borrowings); for lease components, by
    carrying the bridge-date amount, stated. A short-term borrowing category that
    appears later is added only where the bridge had no short-term component.
    Operating leases, noncontrolling interests and preferred stock, which quarterly
    reports often leave untagged, keep their fiscal-year amount where not tagged.
    Returns (date, {line: line record}, shares or None, notes); the caller keeps the
    whole fiscal-year bridge unless debt and cash are both read.
    """
    url = COMPANYFACTS.format(int(cik))
    facts = payload.get('facts') or {}
    gaap = facts.get('us-gaap') or {}
    currency = fiscal.get('currency') or 'USD'
    anchor = str(fiscal.get('date'))
    assets = [row['end'] for row in _balance_rows_any(gaap, 'Assets', as_of, currency)]
    if not assets or max(assets) <= anchor:
        return None, {}, None, ['No balance sheet after the fiscal year end is filed by the valuation date.']
    target = max(assets)
    def read(name):
        row = _balance(gaap, name, target, as_of)
        if row is not None:
            return [(name, row)]
        parts = PARTS.get(name, (name + 'Current', name + 'Noncurrent'))
        found = [(part, _balance(gaap, part, target, as_of)) for part in parts]
        return found if all(row is not None for _, row in found) else None
    def stand_in(missing):
        """One concept, or two, equal on the bridge date to the missing components' sum; read on the target date.

        Oracle's combined debt total is untagged in its August 2026 10-Q; its current
        notes payable and long-term notes and loans summed to it on the bridge date.
        Ambiguous matches (different later amounts) give nothing.
        """
        amounts = [_balance(gaap, name, anchor, as_of) for name in missing]
        if any(row is None for row in amounts):
            return None
        total = sum(row['val'] for row in amounts)
        if not total:
            return None
        pairs = {}
        for name in gaap:
            if name in missing or not STAND_IN.search(name):
                continue
            before, later = _balance(gaap, name, anchor, as_of), _balance(gaap, name, target, as_of)
            if before is not None and later is not None and before['val'] > 0:
                pairs[name] = (before['val'], later)
        single = {name: [(name, later)] for name, (value, later) in pairs.items() if abs(value - total) <= .5}
        found = single
        if not single:
            names = sorted(pairs)
            found = {first + ' + ' + second: [(first, pairs[first][1]), (second, pairs[second][1])]
                     for index, first in enumerate(names) for second in names[index + 1:]
                     if abs(pairs[first][0] + pairs[second][0] - total) <= .5}
        sums = {sum(row['val'] for _, row in group) for group in found.values()}
        return next(iter(found.values())) if len(sums) == 1 else None
    lines, notes = {}, []
    for name in ('debt', 'cash', 'noncontrolling_interests', 'preferred_stock', 'operating_lease_liabilities'):
        line = fiscal.get(name)
        if not line:
            continue
        concepts = line.get('concepts')
        if concepts is None:
            lines[name] = dict(line, kept_fiscal_year_value=True)
            notes.append(f'{name.replace("_", " ").capitalize()}: a derived component cannot be read on {target}.')
            continue
        required = [concept.split(':')[-1] for concept in concepts if not concept.startswith('?')]
        optional = [concept[1:].split(':')[-1] for concept in concepts if concept.startswith('?')]
        observed, missing, carried, said = [], [], [], []
        for concept in required:
            found = read(concept)
            observed += found or []
            missing += [] if found else [concept]
        if missing:
            substitute = stand_in(missing)
            if substitute:
                observed += substitute
                said.append(f'{" + ".join("us-gaap:" + item for item, _ in substitute)} stands in for '
                            f'{", ".join("us-gaap:" + item for item in missing)} (the same amount on {anchor})')
                missing = []
        if missing and all('Lease' in concept for concept in missing):
            for concept in missing:
                row = _balance(gaap, concept, anchor, as_of)
                if row is not None:
                    carried.append((concept, row))
            if len(carried) == len(missing):
                said.append(f'{", ".join("us-gaap:" + item for item, _ in carried)} not tagged on {target}; '
                            f'the {anchor} amount is carried')
                missing = []
        observed += [pair for concept in optional for pair in (read(concept) or [])]
        if name == 'debt' and not missing:
            used = {concept for concept, _ in observed} | set(required)
            short = used & set(LATER_SHORT_TERM)
            new = [concept for concept in LATER_SHORT_TERM if concept not in used and
                   (row := _balance(gaap, concept, target, as_of)) is not None and row['val'] > 0]
            if new and not (used & set(COVERING_TOTALS)):
                if short:
                    missing = new
                    said.append(f'{", ".join("us-gaap:" + item for item in new)} appears on {target} beside the '
                                'bridge\'s own short-term lines, so the two cannot be told apart')
                else:
                    observed += [(concept, _balance(gaap, concept, target, as_of)) for concept in new]
                    said.append(f'{", ".join("us-gaap:" + item for item in new)} appears on {target} and is added')
        if not missing:
            lines[name] = _line(sum(row['val'] for _, row in observed + carried), _computed(
                f"the fiscal-year bridge's concepts on {target}" + ('; ' + '; '.join(said) if said else ''),
                [_fact(row, concept, cik, url, currency) for concept, row in observed] +
                [dict(_fact(row, concept, cik, url, currency), carried_from=anchor) for concept, row in carried]), concepts)
            lines[name]['basis'] = line.get('basis')
            if carried:
                lines[name]['carried_components'] = ['us-gaap:' + concept for concept, _ in carried]
            notes += [f'{name.replace("_", " ").capitalize()}: {text}.' for text in said]
        elif name in ('operating_lease_liabilities', 'noncontrolling_interests', 'preferred_stock'):
            lines[name] = dict(line, carried_from=anchor)
            notes.append(f'{name.replace("_", " ").capitalize()}: {", ".join("us-gaap:" + item for item in missing)} '
                         f'not tagged on {target}; the {anchor} amount is carried.')
        else:
            lines[name] = dict(line, kept_fiscal_year_value=True)
            notes.append(f'{name.capitalize()}: ' + ('; '.join(said) if said else
                                                     ', '.join('us-gaap:' + item for item in missing) +
                                                     f' not reported on {target}') + '.')
    later = []
    for namespace, concept in (('us-gaap', 'CommonStockSharesOutstanding'), ('dei', 'EntityCommonStockSharesOutstanding')):
        later += [(row['end'], namespace + ':' + concept, row) for row in
                  _balance_rows_any((facts.get(namespace) or {}), concept, as_of, 'shares') if row['end'] > anchor]
    shares = None
    if later:
        latest = max(end for end, _, _ in later)
        at_latest = [(concept, row) for end, concept, row in later if end == latest]
        if len({row['val'] for _, row in at_latest}) == 1:
            concept, row = max(at_latest, key=lambda pair: pair[1]['filed'])
            shares = (row['val'], _fact(row, concept, cik, url), latest,
                      'latest reported share count (balance sheet or cover page) filed by the valuation date')
    if shares is None:
        notes.append('No share count after the fiscal year end; the fiscal-year count is kept.')
    return target, lines, shares, notes


def _balance_rows_any(tags, concept, as_of, unit='USD'):
    """Every instant observation of ``concept`` filed by ``as_of`` in an annual or quarterly report."""
    for row in (((tags.get(concept) or {}).get('units') or {}).get(unit) or []):
        if (isinstance(row, dict) and 'start' not in row and _day(row.get('end')) and _day(row.get('filed')) and
                row['filed'] <= as_of and row.get('form') in ('10-Q', '10-Q/A', *ANNUAL_FORMS) and
                _finite(row.get('val')) is not None):
            yield row


# --------------------------------------------------------------------------- multiples

def multiple(numerator, denominator, formula, names=('numerator', 'denominator')):
    record = {'value': None, 'numerator': _number(numerator), 'denominator': _number(denominator), 'formula': formula}
    if numerator is None or denominator is None:
        return dict(record, status='n.a.', reason='An input is not available.')
    if denominator <= 0:
        return dict(record, status='n.m.', reason=f'{names[1].capitalize()} is zero or negative.')
    if numerator <= 0:
        return dict(record, status='n.m.', reason=f'{names[0].capitalize()} is zero or negative.')
    value = numerator / denominator
    if value > NOT_MEANINGFUL_CEILING:
        return dict(record, status='n.m.', computed_ratio=value,
                    reason=f'Above {NOT_MEANINGFUL_CEILING:.0f}x: {names[1]} is under 1% of {names[0]}, near zero.')
    return dict(record, value=value, status='ok', reason=None)


# --------------------------------------------------------------------------- validation

def _latest_annual_filing(submissions, as_of):
    """The newest annual report (10-K, 20-F or 40-F) filed by ``as_of``, from the submissions record."""
    recent = ((submissions or {}).get('filings') or {}).get('recent') or {}
    def column(name, index):
        values = recent.get(name)
        return values[index] if isinstance(values, list) and index < len(values) else None
    rows = [{'form': form, 'filed': column('filingDate', index), 'report_date': column('reportDate', index),
             'accession': column('accessionNumber', index)}
            for index, form in enumerate(recent.get('form') or []) if form in DOMESTIC_ANNUAL + FOREIGN_FORMS]
    rows = [row for row in rows if isinstance(row['filed'], str) and row['filed'] <= as_of]
    return max(rows, key=lambda row: row['filed']) if rows else None


def _reporting_currency(payload):
    """(taxonomy, currency) of the latest annual revenue in any taxonomy, for an exclusion reason."""
    best = None
    for namespace, tags in ((payload or {}).get('facts') or {}).items():
        if namespace not in ('us-gaap', 'ifrs-full') or not isinstance(tags, dict):
            continue
        for concept in (*REVENUE_CONCEPTS, 'Revenue', 'RevenueFromContractsWithCustomers'):
            for unit, rows in ((tags.get(concept) or {}).get('units') or {}).items():
                for row in rows if isinstance(rows, list) else []:
                    if isinstance(row, dict) and row.get('fp') == 'FY' and len(unit) == 3 and row.get('end'):
                        if best is None or row['end'] > best[2]:
                            best = (namespace, unit, row['end'])
    return best[:2] if best else (None, None)


def _exclusion(record, reason):
    record.update(status='excluded', reason=reason)
    return record


def _resolve(ticker, directory):
    plain = ticker.replace('-', '.')
    return next((row for row in directory.values() if str(row.get('ticker', '')).replace('-', '.') == plain), None)


# --------------------------------------------------------------------------- one company

def _supplied_items(items, ticker, fiscal_end):
    """Validated one-time items for the company's latest fiscal year, and rejections."""
    accepted, rejected = [], []
    for item in items or []:
        amount = _finite(item.get('amount')) if isinstance(item, dict) else None
        source = item.get('source') if isinstance(item, dict) else None
        if amount is None or not isinstance(source, dict) or not (source.get('accession') or source.get('url')):
            rejected.append({'item': item, 'reason': 'needs a finite amount and a filing source (accession or URL)'})
        elif item.get('fiscal_year_end') != fiscal_end:
            rejected.append({'item': item, 'reason': f'fiscal year {item.get("fiscal_year_end")} is not the aligned '
                                                     f'fiscal year {fiscal_end}'})
        else:
            accepted.append({'amount': amount, 'description': str(item.get('description') or '')[:400],
                             'fiscal_year_end': fiscal_end, 'source': dict(source, kind='filing')})
    return accepted, rejected


def _candidates(gaap, period, as_of, cik):
    found = []
    for concept in ONE_TIME_CANDIDATES:
        value, used, row = _pick_duration(gaap, (concept,), period['start'], period['end'], period['currency'], as_of)
        if row is not None and value:
            found.append(dict(_fact(row, used, cik, COMPANYFACTS.format(cik)), applied=False))
    return found


def company(ticker, role, *, valuation_date, fetch_json, directory, one_time_items=None,
            balance_sheet='latest', years=YEARS, now=None):
    """One company's record. Retrieval failures and exclusions are stated, never filled in."""
    record = {'ticker': ticker, 'role': role, 'status': 'included', 'reason': None, 'notes': []}
    identity = _resolve(ticker, directory)
    if identity is None:
        return _exclusion(record, 'Ticker is not in the SEC issuer directory; no CIK.')
    cik = int(identity['cik_str'])
    record.update(issuer=identity.get('title'), cik=cik, companyfacts_url=COMPANYFACTS.format(cik))
    try:
        submissions = fetch_json(SUBMISSIONS.format(cik))
        record.update(sic=str(submissions.get('sic') or '') or None, sic_description=submissions.get('sicDescription'),
                      issuer=submissions.get('name') or record['issuer'], submissions_url=SUBMISSIONS.format(cik))
    except (RuntimeError, OSError, ValueError, TypeError, AttributeError) as error:
        record.update(status='unavailable', reason=f'SEC submissions unavailable: {str(error)[:160]}')
        return record
    filing = _latest_annual_filing(submissions, valuation_date)
    record['annual_form'] = filing
    try:
        payload = fetch_json(COMPANYFACTS.format(cik))
        if int(payload.get('cik', -1)) != cik:
            raise ValueError('companyfacts issuer does not match the directory')
    except (RuntimeError, OSError, ValueError, TypeError, AttributeError) as error:
        if filing and filing['form'] in FOREIGN_FORMS:
            return _exclusion(record, f'Files annual reports on Form {filing["form"]} (latest filed {filing["filed"]}) '
                                      'as a foreign private issuer; the comparison needs a 10-K in US dollars.')
        record.update(status='unavailable', reason=f'SEC companyfacts unavailable: {str(error)[:160]}')
        return record
    if filing and filing['form'] in FOREIGN_FORMS:
        taxonomy, currency = _reporting_currency(payload)
        detail = (f' under {"IFRS" if taxonomy == "ifrs-full" else "US GAAP"}' if taxonomy else '') + (
            f' in {currency}' if currency else '')
        return _exclusion(record, f'Files annual reports on Form {filing["form"]} (latest filed {filing["filed"]}){detail} '
                                  'as a foreign private issuer; the comparison needs a 10-K in US dollars.')
    hist = history(payload, as_of=valuation_date, years=years, cik=cik)
    if hist is None:
        taxonomy, currency = _reporting_currency(payload)
        return _exclusion(record, 'No annual revenue in the US GAAP companyfacts record' +
                          (f' (it reports {currency} under {taxonomy})' if currency else '') + '.')
    period = hist.pop('latest_period')
    if period['currency'] != 'USD':
        return _exclusion(record, f'Latest annual report is in {period["currency"]}, not US dollars.')
    gaap = payload['facts']['us-gaap']
    end = period['end']
    record['fiscal_year'] = {'start': period['start'], 'end': end, 'revenue_concept': period['revenue_concept'],
                             'accession': period['row'].get('accn'), 'form': period['row'].get('form'),
                             'filed': period['row'].get('filed')}
    if (_day(valuation_date) - _day(end)).days > STALE_FISCAL_YEAR_DAYS:
        record['notes'].append(f'Latest completed fiscal year ends {end}, more than fifteen months before the '
                               'valuation date.')
    if any(row.get('revenue_concept') in LEGACY_REVENUE for row in hist['rows']):
        record['notes'].append('Revenue for fiscal years before 2018 is tagged only as us-gaap:SalesRevenueGoodsNet, '
                               'the pre-ASC 606 name; it is used for those years.')
    record['history'] = hist
    latest = hist['rows'][-1]
    url = record['companyfacts_url']
    figures = {}
    src = latest['sources']
    figures['revenue'] = _figure(latest['revenue'], 'USD', src['revenue'])
    figures['operating_income'] = _figure(latest['operating_income'], 'USD', src.get('operating_income') or
                                          _computed('us-gaap:OperatingIncomeLoss not reported for the year'))
    preferred, preferred_concept, preferred_row = _pick_duration(gaap, PREFERRED_DIVIDENDS, period['start'], end,
                                                                 'USD', valuation_date)
    if latest['net_income'] is None:
        # Monster tags its net income only as us-gaap:ProfitLoss (consolidated, before noncontrolling interests).
        profit, _, profit_row = _pick_duration(gaap, ('ProfitLoss',), period['start'], end, 'USD', valuation_date)
        minority, _, minority_row = _pick_duration(gaap, ('NetIncomeLossAttributableToNoncontrollingInterest',),
                                                   period['start'], end, 'USD', valuation_date)
        holders = (_balance(gaap, 'MinorityInterest', end, valuation_date) or
                   _balance(gaap, 'RedeemableNoncontrollingInterestEquityCarryingAmount', end, valuation_date))
        if profit_row is not None and (minority_row is not None or holders is None):
            facts = [_fact(profit_row, 'ProfitLoss', cik, url, 'USD')] + (
                [_fact(minority_row, 'NetIncomeLossAttributableToNoncontrollingInterest', cik, url, 'USD')]
                if minority_row is not None else [])
            latest['net_income'] = profit - (minority or 0)
            src['net_income'] = _computed('us-gaap:NetIncomeLoss not tagged: ProfitLoss - net income attributable to '
                                          'noncontrolling interests' + ('' if minority_row is not None else
                                                                         ' (no noncontrolling interest is reported)'), facts)
            record['notes'].append('Net income is tagged only as us-gaap:ProfitLoss; that less the noncontrolling '
                                   'interests\' share is used.')
    if latest['net_income'] is not None and preferred_row is not None and preferred:
        figures['net_income'] = _figure(latest['net_income'] - preferred, 'USD', _computed(
            'net income attributable to the parent - preferred dividends',
            [src['net_income'], _fact(preferred_row, preferred_concept, cik, url, 'USD')]))
    else:
        figures['net_income'] = _figure(latest['net_income'], 'USD', src.get('net_income') or
                                        _computed('us-gaap:NetIncomeLoss not reported for the year'))
    items, rejected = _supplied_items((one_time_items or {}).get(ticker), ticker, end)
    record['one_time_items'] = items
    if rejected:
        record['notes'].append(f'{len(rejected)} supplied one-time item(s) not applied: ' +
                               '; '.join(entry['reason'] for entry in rejected))
    record['one_time_item_candidates'] = _candidates(gaap, period, valuation_date, cik)
    operating = latest['operating_income']
    charges = sum(item['amount'] for item in items) if items else None
    figures['one_time_items'] = _figure(charges, 'USD', [item['source'] for item in items] if items else
                                        _computed('no one-time items supplied from the filing'))
    before = operating - charges if operating is not None and charges is not None else operating
    figures['operating_income_before_one_time_items'] = _figure(before, 'USD', _computed(
        'operating income - one-time items (charges negative)' if items else
        'equal to reported operating income: no items separated'))
    figures['operating_margin'] = _figure(latest['operating_margin'], 'ratio', _computed('operating income / revenue'))
    figures['operating_margin_before_one_time_items'] = _figure(_ratio(before, latest['revenue']), 'ratio', _computed(
        '(operating income - one-time items) / revenue' if items else 'equal to the reported operating margin'))
    figures['capital_expenditure_to_revenue'] = _figure(latest['capital_expenditure_to_revenue'], 'ratio', _computed(
        'capital expenditure / revenue', [src['capital_expenditure']] if 'capital_expenditure' in src else ()))
    see = {'see': 'history.rows[-1].roic_source'}
    figures['invested_capital'] = _figure(latest['invested_capital'], 'USD', _computed(
        'roic.invested_capital at the fiscal year end (operating approach)'), as_of=end, **see)
    figures['average_invested_capital'] = _figure(latest['average_invested_capital'], 'USD', _computed(
        'average of opening and closing invested capital'), **see)
    figures['capital_turnover'] = _figure(latest['capital_turnover'], 'ratio',
                                          _computed('revenue / average invested capital'), **see)
    figures['invested_capital_per_sales'] = _figure(_ratio(latest['average_invested_capital'], latest['revenue']),
                                                    'ratio', _computed('average invested capital / revenue'), **see)
    figures['return_on_invested_capital'] = _figure(latest['return_on_invested_capital'], 'ratio', _computed(
        latest['roic_source']['formula']), **see)
    window = [row for row in hist['rows'][-5:]]
    values = [row['return_on_invested_capital'] for row in window if row.get('return_on_invested_capital') is not None]
    figures['return_on_invested_capital_five_year_average'] = _figure(
        sum(values) / len(values) if values else None, 'ratio',
        _computed('mean of the latest five fiscal years\' ROIC that are reported', ()),
        years_used=[row['fiscal_year_end'] for row in window if row.get('return_on_invested_capital') is not None],
        count=len(values))
    if len(values) < 5:
        record['notes'].append(f'Five-year average ROIC uses {len(values)} of the five years.')
    # --- balance sheet and market value
    identity_row = dict(identity, ticker=identity.get('ticker') or ticker)
    try:
        fiscal = fiscal_year_bridge(payload, identity_row, as_of=valuation_date)
    except (ValueError, TypeError, KeyError, ArithmeticError, AttributeError) as error:
        fiscal = {'date': None, 'coverage': {'status': 'unavailable', 'notes': [str(error)[:200]]}}
    for key in ('debt', 'cash', 'noncontrolling_interests', 'preferred_stock'):
        if key in fiscal:
            fiscal[key]['basis'] = 'package_bridge'
    if fiscal.get('date') and fiscal['date'] != end:
        record['notes'].append(f'The equity bridge is dated {fiscal["date"]}, not the fiscal year end {end}.')
    day = fiscal.get('date') or end
    fiscal['date'] = day
    declined = [key for key in ('debt', 'cash', 'noncontrolling_interests', 'preferred_stock') if key not in fiscal]
    if declined:
        coverage = fiscal.get('coverage') or {}
        why = '; '.join((coverage.get('conflicts') or []) + (coverage.get('notes') or [])) or 'no reason given'
        reading = peer_reading(gaap, day, as_of=valuation_date, cik=cik)
        used = []
        if 'debt' in declined or 'cash' in declined:
            # Net debt is a pair: both lines come from one basis.
            if 'debt' in reading and 'cash' in reading:
                for key in ('debt', 'cash'):
                    fiscal[key] = dict(reading[key], basis='peer_reading')
                    used.append(key)
            else:
                fiscal.pop('debt', None), fiscal.pop('cash', None)
                missing = ('debt (reported: ' + ', '.join(reading['debt_unread']) + ')' if 'debt_unread' in reading
                           else 'debt' if 'debt' not in reading else 'cash')
                record['notes'].append(f'Net debt unavailable: the package bridge declined it ({why[:300]}) and no '
                                       f'peer-reading rule covers the {missing}.')
        for key in ('noncontrolling_interests', 'preferred_stock'):
            if key in declined:
                fiscal[key] = dict(reading[key], basis='peer_reading')
                used.append(key)
        if used:
            record['notes'].append(f'The package equity bridge declined {", ".join(name.replace("_", " ") for name in used)} '
                                   f'on {day} ({why[:300]}); read directly from the balance sheet (peer reading).')
    if 'shares' not in fiscal:
        found = shares_reading(payload, day, as_of=valuation_date, cik=cik)
        if found:
            fiscal['shares'] = found
            record['notes'].append(f'The package bridge selected no share count; {found[3]} is used (peer reading).')
    fiscal['operating_lease_liabilities'], lease_note = _operating_leases(gaap, day, 'USD', valuation_date, cik, url)
    fiscal['operating_lease_liabilities']['basis'] = 'reported'
    if lease_note:
        record['notes'].append(lease_note)
    lines = {key: fiscal[key] for key in ('debt', 'cash', 'noncontrolling_interests', 'preferred_stock',
                                          'operating_lease_liabilities') if key in fiscal}
    shares, sheet_date, basis = fiscal.get('shares'), day, 'fiscal_year_end'
    if balance_sheet == 'latest' and fiscal.get('debt'):
        later_date, later_lines, later_shares, later_notes = latest_bridge(
            payload, dict(fiscal, currency='USD'), as_of=valuation_date, cik=cik)
        record['notes'] += later_notes
        if later_date and len(later_lines) == len(lines) and not any(
                line.get('kept_fiscal_year_value') for line in later_lines.values()):
            lines = {key: dict(line, basis=line.get('basis') or lines[key].get('basis')) for key, line in later_lines.items()}
            sheet_date, basis = later_date, 'latest'
            if later_shares:
                shares = later_shares
            before, after = (_balance(gaap, 'Assets', when, valuation_date) for when in (day, later_date))
            if before and after and before['val'] > 0 and abs(after['val'] / before['val'] - 1) > ASSET_CHANGE_NOTE:
                record['notes'].append(
                    f'Total assets changed {after["val"] / before["val"] - 1:+.0%} between {day} and {later_date}: '
                    'the enterprise value is on the later balance sheet, the earnings on the fiscal year, so an '
                    'acquisition or disposal in between is in one and not the other.')
        elif later_date:
            record['notes'].append(f'Debt and cash cannot both be read on the {later_date} balance sheet; the whole '
                                   f'fiscal-year bridge ({day}) and its share count are kept, so the '
                                   'enterprise value has one date.')
    record['balance_sheet'] = {
        'date': sheet_date, 'basis': basis, 'fiscal_year_bridge_date': day,
        'days_before_valuation_date': (_day(valuation_date) - _day(sheet_date)).days if sheet_date else None,
        'shares_date': shares[2] if shares else None, 'shares_basis': shares[3] if shares else None,
        'line_basis': {key: line.get('basis') for key, line in lines.items()},
        'lines_carried_from_fiscal_year': sorted(key for key, line in lines.items()
                                                if line.get('carried_from') or line.get('carried_components')),
        'bridge_coverage': fiscal.get('coverage'),
        **{key: fiscal[key] for key in ('memo_defined_benefit_obligations', 'memo_nonoperating_investments') if key in fiscal}}
    for key in ('debt', 'operating_lease_liabilities', 'cash', 'noncontrolling_interests', 'preferred_stock'):
        line = lines.get(key)
        figures[key] = (_figure(line['value'], 'USD', line['source'], as_of=sheet_date, basis=line.get('basis'))
                        if line else _figure(None, 'USD', _computed('not available; see notes'), as_of=sheet_date))
    if shares is None:
        link = timeseries_url(ticker, valuation_date)
        try:
            shares = yahoo_shares(fetch_json(link), ticker, fiscal_end=day, valuation_date=valuation_date,
                                  basis=basis, url=link)
        except (RuntimeError, OSError, ValueError, TypeError):
            shares = None
        if shares:
            record['balance_sheet'].update(shares_date=shares[2], shares_basis=shares[3])
            record['notes'].append(f'No entity-wide share count in the SEC record; Yahoo\'s ordinary shares dated '
                                   f'{shares[2]} are used (secondary source).')
    # --- price, and the share count on the price's split basis
    filed = (shares[1].get('filed') if shares and isinstance(shares[1], dict) else None) or sheet_date
    chart_link = chart_url(ticker, valuation_date, since=filed)
    price, price_reason, chart = None, None, None
    try:
        chart = fetch_json(chart_link)
        price, price_reason = closing_price(chart, ticker, valuation_date, now=now)
    except (RuntimeError, OSError, ValueError, TypeError) as error:
        price_reason = f'Yahoo chart unavailable: {str(error)[:160]}'
    count, count_source = (shares[0], shares[1]) if shares else (None, _computed('no reported share count on the date'))
    if price and count and filed:
        events = splits(chart, filed, price['close_date'])
        if events:
            factor = math.prod(ratio for _, ratio in events)
            count_source = _computed(f'reported count x {factor:g} for stock splits after it was filed ({filed}): ' +
                                     ', '.join(f'{ratio:g}-for-1 on {when}' for when, ratio in events),
                                     [shares[1], {'kind': 'yahoo_chart', 'url': chart_link, 'events': events}])
            count = count * factor
            record['notes'].append(f'Share count adjusted x{factor:g} for splits after {filed}, to the basis of the price.')
    figures['shares_outstanding'] = _figure(count, 'shares', count_source, as_of=shares[2] if shares else None,
                                            basis=shares[3] if shares else None)
    if price:
        figures['price'] = _figure(price['value'], 'USD/share', {
            'kind': 'yahoo_chart', 'url': chart_link, 'retrieved_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'close_date': price['close_date'], 'timestamp': price['timestamp'],
            'field': 'chart.result[0].indicators.quote[0].close', 'rounded_to_decimals': price['rounded_to_decimals']},
            as_of=price['close_date'])
        if price['close_date'] != valuation_date:
            record['notes'].append(f'No session closed on {valuation_date}; the close of {price["close_date"]} is used.')
    else:
        figures['price'] = _figure(None, 'USD/share', _computed(price_reason or 'no price'))
        record['notes'].append(price_reason or 'No price.')
    def value(name):
        return (figures.get(name) or {}).get('value')
    market = value('price') * value('shares_outstanding') if value('price') and value('shares_outstanding') else None
    figures['market_value'] = _figure(market, 'USD', _computed('price x shares outstanding'))
    debt, leases = value('debt'), value('operating_lease_liabilities')
    figures['debt_including_leases'] = _figure(debt + (leases or 0) if debt is not None else None, 'USD',
                                               _computed('debt (financial and finance leases) + operating lease liabilities'),
                                               as_of=sheet_date)
    parts = [value(name) for name in ('debt', 'cash', 'noncontrolling_interests', 'preferred_stock')]
    excluding = (market + parts[0] - parts[1] + parts[2] + parts[3]
                 if market is not None and all(part is not None for part in parts) else None)
    figures['enterprise_value_excluding_operating_leases'] = _figure(excluding, 'USD', _computed(
        'market value + debt + noncontrolling interests + preferred stock - cash'))
    figures['enterprise_value'] = _figure(excluding + (leases or 0) if excluding is not None else None, 'USD',
                                          _computed(RULES['enterprise_value']))
    record['figures'] = {name: figures[name] for name in FIGURES if name in figures}
    record['multiples'] = {}
    for name, (numerator, denominator, formula) in MULTIPLES.items():
        words = (numerator.replace('_', ' '), denominator.replace('_', ' '))
        record['multiples'][name] = multiple(value(numerator), value(denominator), formula, words)
    return record


# --------------------------------------------------------------------------- peer set fallback

def propose_peers(subject, *, valuation_date, count=5, fetch_json=None, fetch_text=None, directory=None):
    """FALLBACK ONLY: propose peers from SEC industry codes and size when no list is given.

    Companies filed under the subject's four-digit SIC code (EDGAR company browse),
    widened to its three-digit group when too few, kept where the SEC ticker
    directory lists them, ranked by closeness of revenue to the subject's (SEC
    frames, the latest full calendar year). It proposes; ``collect_peers`` still
    validates each. A forecast plan's own peer list always takes precedence.
    """
    fetch_json, fetch_text = _fetchers(fetch_json, fetch_text)
    subject = _symbol(subject)
    if directory is None:
        directory, _ = load_directory(fetch_json)
    identity = _resolve(subject, directory)
    if identity is None:
        raise ValueError(f'{subject} is not in the SEC issuer directory')
    cik = int(identity['cik_str'])
    sic = str(fetch_json(SUBMISSIONS.format(cik)).get('sic') or '')
    if not re.fullmatch(r'\d{4}', sic):
        raise ValueError(f'{subject} has no SEC industry code')
    listed = {int(row['cik_str']): row['ticker'] for row in reversed(list(directory.values()))}
    sources, ciks, searched, pages, truncated = [], set(), [], 0, []
    def browse(code):
        nonlocal pages
        found, start = set(), 0
        while True:
            if pages >= MAX_SIC_PAGES:
                truncated.append(code)
                break
            link = BROWSE + urlencode({'action': 'getcompany', 'SIC': code, 'type': '10-K', 'dateb': '',
                                       'owner': 'include', 'count': 100, 'start': start, 'output': 'atom'})
            text = fetch_text(link)
            pages += 1
            sources.append(link)
            entries = re.findall(r'<cik>\s*(\d+)\s*</cik>', text)
            found.update(int(item) for item in entries)
            if len(entries) < 100:
                break
            start += 100
        searched.append(code)
        return found
    ciks |= browse(sic)
    candidates = {item for item in ciks if item in listed and item != cik}
    if len(candidates) < count:
        for code in (sic[:3] + str(digit) for digit in range(10)):
            if code != sic and pages < MAX_SIC_PAGES:
                ciks |= browse(code)
        candidates = {item for item in ciks if item in listed and item != cik}
    year = _day(valuation_date).year - 1
    sizes = {}
    for attempt in (year, year - 1):
        for concept in FRAME_CONCEPTS:
            link = FRAMES.format(concept, attempt)
            try:
                frame = fetch_json(link)
            except (RuntimeError, OSError, ValueError, TypeError):
                continue
            sources.append(link)
            for row in frame.get('data') or []:
                if _finite(row.get('val')) and row.get('cik'):
                    sizes[int(row['cik'])] = max(sizes.get(int(row['cik']), 0), row['val'])
        if cik in sizes:
            break
    if cik not in sizes:
        raise ValueError(f'No SEC frames revenue for {subject}; size ranking unavailable')
    ranked = sorted((abs(math.log(sizes[item] / sizes[cik])), listed[item], item, sizes[item])
                    for item in candidates if sizes.get(item, 0) > 0)
    return {'basis': 'sic_fallback', 'sic': sic, 'sic_codes_searched': searched,
            'listing_complete': not truncated, 'listing_truncated_codes': truncated, 'pages_read': pages,
            'size_measure': f'revenue, SEC frames CY{attempt} (Revenues or contract revenue, the larger)',
            'subject_revenue': sizes[cik],
            'candidates': [{'ticker': ticker, 'cik': item, 'revenue': size, 'size_ratio': size / sizes[cik]}
                           for _, ticker, item, size in ranked[:4 * count]],
            'unsized_candidates': sorted(listed[item] for item in candidates if not sizes.get(item)),
            'sources': sources,
            'note': ('Fallback: proposed from industry code and size only because no peer list was given. '
                     'Industry codes are broad and self-assigned; a forecast plan should name its peers.')}


# --------------------------------------------------------------------------- the peer set

def _fetchers(fetch_json, fetch_text):
    if fetch_json is None:
        from .core import request_json as fetch_json
    if fetch_text is None:
        from .research import fetch_official_text as fetch_text
    return fetch_json, fetch_text


def _median(values):
    values = [value for value in values if value is not None]
    return {'value': statistics.median(values) if values else None, 'count': len(values)}


def collect_peers(subject, peers=None, *, valuation_date, fetch_json=None, fetch_text=None, years=YEARS,
                  balance_sheet='latest', one_time_items=None, fallback_count=5, now=None):
    """The peer comparison for ``subject`` against ``peers`` at ``valuation_date``.

    ``peers`` is the explicit list (the forecast plan's). Only when it is None does
    the SIC fallback propose one, recorded as ``peer_set.basis = 'sic_fallback'``.
    ``one_time_items`` maps a ticker to items the filing separates:
    ``[{"amount": -2858e6, "fiscal_year_end": "2026-01-31", "description": ...,
    "source": {"accession": ..., "form": "10-K", "filed": ..., "url": ..., "location": ...}}]``
    (amount is the effect on operating income: a charge is negative).
    ``balance_sheet``: 'latest' (debt, cash, claims and shares on the latest balance
    sheet filed by the valuation date) or 'fiscal_year_end' (the prototype's basis).
    ``fetch_json(url)`` returns decoded JSON (default ``core.request_json``);
    ``fetch_text(url)`` returns text for the fallback's EDGAR browse. ``now`` (epoch
    seconds) only decides whether a session is still open. Returns the dict the
    module docstring describes; nothing is written to disk.
    """
    day = _day(valuation_date)
    if day is None:
        raise ValueError('valuation_date must be YYYY-MM-DD')
    if day > datetime.now(timezone.utc).date():
        raise ValueError('valuation_date cannot be in the future')
    if balance_sheet not in ('fiscal_year_end', 'latest'):
        raise ValueError("balance_sheet must be 'fiscal_year_end' or 'latest'")
    if not isinstance(years, int) or isinstance(years, bool) or not 1 <= years <= 30:
        raise ValueError('years must be an integer from 1 to 30')
    valuation_date = day.isoformat()
    fetch_json, fetch_text = _fetchers(fetch_json, fetch_text)
    subject = _symbol(subject)
    directory, snapshot_used = load_directory(fetch_json)
    gaps = ['The SEC ticker directory came from the bundled snapshot; financial facts were fetched live.'] if snapshot_used else []
    fallback = None
    if peers is None:
        fallback = propose_peers(subject, valuation_date=valuation_date, count=fallback_count, fetch_json=fetch_json,
                                 fetch_text=fetch_text, directory=directory)
        requested = [row['ticker'] for row in fallback['candidates']]
    else:
        if isinstance(peers, str) or not isinstance(peers, (list, tuple)):
            raise ValueError('peers must be a list of tickers, or None for the SIC fallback')
        requested = [_symbol(peer) for peer in peers]
    items = {_symbol(key): value for key, value in (one_time_items or {}).items()}
    records = [company(subject, 'subject', valuation_date=valuation_date, fetch_json=fetch_json, directory=directory,
                       one_time_items=items, balance_sheet=balance_sheet, years=years, now=now)]
    seen = {subject: records[0].get('cik')}
    excluded, included = [], []
    for ticker in requested:
        if fallback and len(included) >= fallback_count:
            break
        if ticker in seen:
            excluded.append({'ticker': ticker, 'reason': 'Listed twice, or the subject itself.'})
            continue
        record = company(ticker, 'peer', valuation_date=valuation_date, fetch_json=fetch_json, directory=directory,
                         one_time_items=items, balance_sheet=balance_sheet, years=years, now=now)
        if record.get('cik') and record['cik'] in seen.values():
            other = next(key for key, value in seen.items() if value == record['cik'])
            record = _exclusion({'ticker': ticker, 'role': 'peer', 'cik': record['cik'], 'notes': []},
                                f'Same issuer as {other} (another share class).')
        seen[ticker] = record.get('cik')
        records.append(record)
        if record['status'] == 'included':
            included.append(ticker)
        else:
            excluded.append({'ticker': ticker, 'reason': record['reason']})
    if records[0]['status'] != 'included':
        gaps.append(f'The subject {subject} is {records[0]["status"]}: {records[0]["reason"]}')
    rivals = [record for record in records[1:] if record['status'] == 'included']
    median = {'basis': RULES['median'], 'tickers': [record['ticker'] for record in rivals],
              'figures': {name: _median([((record.get('figures') or {}).get(name) or {}).get('value') for record in rivals])
                          for name in FIGURES},
              'multiples': {name: _median([record['multiples'][name]['value'] for record in rivals
                                           if record['multiples'][name]['status'] == 'ok'])
                            for name in MULTIPLES},
              'history': {series: [_median([record['history'][series][index] for record in rivals])
                                   for index in range(years)] for series in SERIES}}
    for record in records:
        if record['status'] == 'included' and not (record['figures'].get('enterprise_value') or {}).get('value'):
            gaps.append(f'{record["ticker"]}: enterprise value not available; see its notes.')
    return {'schema': SCHEMA, 'subject': subject, 'valuation_date': valuation_date, 'currency': 'USD',
            'balance_sheet_basis': balance_sheet, 'years': years,
            'peer_set': {'basis': 'sic_fallback' if fallback else 'explicit', 'requested': requested,
                         'included': included, 'excluded': excluded, **({'fallback': fallback} if fallback else {})},
            'companies': records, 'median': median, 'rules': RULES, 'gaps': gaps,
            'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}

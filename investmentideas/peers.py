"""Peer comparison for the research report and its workbook; every figure is traced.

``collect_peers(subject, peers, valuation_date=...)`` returns, for the subject and
each peer, market values and multiples at the valuation date's close, the latest
fiscal year's margins and returns, and fifteen-year series of operating margin,
return on invested capital, capital expenditure over revenue and revenue growth,
with a median row of the peers (the subject excluded). It replaces the hand-built
Peers sheet of the Walmart prototype (2026-11-28), whose figures it reproduces.

Sources, and nothing else:
- Prices and split events: Yahoo Finance daily chart (``/v8/finance/chart``), the
  regular-session close of the valuation date (or the last session before it, stated),
  read through today so that splits after the valuation date are seen: Yahoo restates
  the close for them, and the close is put back on the valuation date's basis.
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
  the valuation date's basis using the chart's split events; a count whose ratio to the
  latest diluted count is a split ratio is refused. A package bridge anchored before the
  latest fiscal year end (its revenue concepts stopped) is not used.
- Revenue, operating income, net income and preferred dividends are history.py's
  readings (``history.annual_record``) for each period, so the two modules give one
  figure; each record carries the check (``history_agreement``).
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
  dollars, is listed as excluded with the reason, as is one whose latest fiscal year
  ends more than STALE_FISCAL_YEAR_DAYS before the valuation date (its figures stay
  in the record). The SIC fallback (``propose_peers``) runs only when no peer list is
  given, and says so.
- Banks, insurers and broker-dealers (``history.issuer_kind``): EV, EV multiples,
  operating income and ROIC are n.m. with the reason; P/E, price to book and price to
  tangible book are given. Operating income that is a segment or non-GAAP total
  (``history.check_operating_income``) is n.m. with the reason.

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
   "reason", "issuer", "cik", "sic", "sic_description", "issuer_kind", "annual_form", "companyfacts_url",
   "stale"?,
   "fiscal_year": {"start", "end", "revenue_concept", "accession", "form", "filed", "days_before_valuation_date"},
   "balance_sheet": {"date", "basis", "fiscal_year_bridge_date", "days_before_valuation_date",
                     "shares_date", "shares_basis", "line_basis": {line: "package_bridge" | "peer_reading"},
                     "lines_carried_from_fiscal_year", "bridge_coverage"},
   "figures": {name: {"value", "unit", "source", "as_of"?, "basis"?, "status"?, "reason"?}},  # FIGURES below
   "multiples": {name: {"value", "status": "ok" | "n.m." | "n.a.", "reason", "numerator",
                        "denominator", "formula"}},
   "history": {"offsets": [-14..0], "fiscal_year_end": [...], "operating_margin": [...],
               "return_on_invested_capital": [...], "capital_expenditure_to_revenue": [...],
               "revenue_growth": [...], "capital_turnover": [...], "rows": [year detail with sources:
               ... preferred_dividends, preferred_stock_year_end, ebit_basis, days, fifty_three_weeks,
               revenue_growth_note?, operating_income_check?, operating_income_status?/_reason?,
               return_on_invested_capital_status?/_reason?]},
   "history_agreement": {"compared", "agree", "differences": [{fiscal_year_end, line, peers, history,
                         reason, explained?}], "unexplained", "shares", "basis"},
   "one_time_items": [...], "one_time_item_candidates": [...], "notes": [...]}

  median also carries "excluded_from_median" (stale peers) and marks figures whose median
  means nothing (price, share count, debt, cash, claims) {"value": None, "not_meaningful": True}.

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
from decimal import Decimal
import statistics
import time
from urllib.parse import quote, urlencode

from . import history as _history, roic
from .companyfacts import normalize_companyfacts
from .evidence_tables import ANNUAL_FORMS, DURATIONS, REVENUE, _annual_rows, _roic_inputs
from .inputs import canonical_reported_inputs
from .sec_directory import load_directory

SCHEMA = 'intrinsicvalue.peers/1'
YEARS = 15
# Pre-2018 taxonomy names (ASC 606 retired them). Kroger and Dollar General tag their
# fiscal 2011-2015 sales only with SalesRevenueGoodsNet; used only where none of the
# package's revenue concepts is reported for the year. The revenue concepts, their
# order and the selection rule are history.py's, so both modules give one figure.
LEGACY_REVENUE = tuple(_history.LEGACY['revenue'])
REVENUE_CONCEPTS = tuple(_history.REVENUE_LINE)
# Fiscal years are anchored on these where no revenue concept reports the year.
ANCHOR_CONCEPTS = ('NetIncomeLoss', 'ProfitLoss')
# Net income to common for P/E: net income attributable to the parent
# (us-gaap:NetIncomeLoss, else ProfitLoss less the noncontrolling share, history.py's
# rule) less preferred dividends, under any of the concepts filers use for them
# (JPMorgan and Citigroup: DividendsPreferredStock; Bank of America and Wells Fargo:
# PreferredStockDividendsAndOtherAdjustments). Not the two-class "available to
# common" amount: market value counts every outstanding share, including the
# participating restricted shares that method sets aside (Kroger fiscal 2025:
# $1,016m, not $1,009m).
PREFERRED_DIVIDENDS = tuple(_history.PREFERRED_DIVIDENDS)
PREFERRED_BALANCES = tuple(_history.PREFERRED_BALANCES)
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
           'cash', 'noncontrolling_interests', 'preferred_stock', 'temporary_equity_claims', 'enterprise_value',
           'enterprise_value_excluding_operating_leases', 'preferred_dividends', 'common_equity', 'goodwill',
           'intangible_assets', 'tangible_common_equity')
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
    'price_to_book': ('market_value', 'common_equity', 'market value / common equity (equity less preferred stock)'),
    'price_to_tangible_book': ('market_value', 'tangible_common_equity',
                               'market value / tangible common equity (common equity less goodwill and other intangibles)'),
}
# Multiples and figures that mean nothing for a bank, insurer or broker-dealer (history.issuer_kind).
EV_MULTIPLES = tuple(name for name, (numerator, _, _) in MULTIPLES.items() if numerator.startswith('enterprise_value'))
EV_FIGURES = ('enterprise_value', 'enterprise_value_excluding_operating_leases', 'debt_including_leases', 'invested_capital',
              'average_invested_capital', 'capital_turnover', 'invested_capital_per_sales', 'return_on_invested_capital',
              'return_on_invested_capital_five_year_average', 'operating_income', 'operating_margin',
              'operating_income_before_one_time_items', 'operating_margin_before_one_time_items')
# A bank's or insurer's cash and borrowings are its operating assets and funding (Aflac's 'cash' read by the
# bridge's policy is $66.5bn: its cash and its whole bond portfolio); printed n.m., the reading kept beside.
FINANCIAL_CLAIMS = ('debt', 'cash', 'operating_lease_liabilities')
# Medians of these would mean nothing beside the peers' own figures; they are left blank.
MEDIAN_NOT_MEANINGFUL = ('price', 'shares_outstanding', 'debt', 'operating_lease_liabilities', 'debt_including_leases',
                         'cash', 'noncontrolling_interests', 'preferred_stock', 'temporary_equity_claims', 'one_time_items',
                         'preferred_dividends',
                         'goodwill', 'intangible_assets')
RULES = {
    'alignment': ('Each company at its latest completed fiscal year (latest annual period whose 10-K was filed by the '
                  'valuation date), end date recorded; series column k is the fiscal year k years earlier, within '
                  f'{ANNIVERSARY_DAYS} days of the anniversary. Annual figures only, from annual reports over 350-380 '
                  'days; no trailing-twelve-month figure is used.'),
    'not_meaningful': ('n.m. when the denominator is zero or negative, the numerator is zero or negative, or the '
                       f'multiple exceeds {NOT_MEANINGFUL_CEILING:.0f}x (denominator under 1% of the numerator: near-zero '
                       'earnings). n.a. when an input is missing.'),
    'enterprise_value': ('market value of equity + debt (financial debt and finance leases) + operating lease '
                         'liabilities + noncontrolling interests + preferred stock + other claims the balance sheet '
                         'presents between its total liabilities and its equity - cash and short-term investments. '
                         'Debt is the consolidated debt the balance sheet presents, a captive finance arm\'s included '
                         '(Caterpillar, Cummins, Deere, PACCAR); cash and short-term investments are cash and the '
                         'investments presented among current assets, never noncurrent or unsplit securities; preferred '
                         'stock is the larger of its carrying amount and its liquidation preference.'),
    'face_statements': ('Each figure is taken from and tied to the face statements of the filing it comes from (the '
                        'latest 10-K and 10-Q: the statement roles its schema names, the lines its presentation linkbase '
                        'puts on the income statement and balance sheet, their values in its instance; a line tagged only '
                        'by member is the sum of the members the statement presents). A reading that disagrees is '
                        'replaced by the face figure (face_check "replaced", the reading kept); a face line that cannot be '
                        'read leaves the figure n.a. with the reason.'),
    'invested_capital': ('roic.invested_capital (Mauboussin and Callahan, 2022, operating approach) at the fiscal '
                         'year end; ROIC divides NOPAT by the average of opening and closing capital'),
    'balance_sheet': ("latest (default): the latest balance sheet filed by the valuation date, read on the fiscal-year "
                      "bridge's concepts or else the peer-reading rules; operating leases, noncontrolling interests and "
                      "preferred stock keep the fiscal-year amount where a quarterly report leaves them untagged; if "
                      "debt and cash cannot both be read there, the whole fiscal-year bridge is kept. fiscal_year_end: "
                      "the package's equity bridge on the latest fiscal year's balance sheet."),
    'shares': ("The count that goes with the balance-sheet basis (latest: the latest balance-sheet or cover count filed "
               "by the valuation date); a count filed before a stock split is multiplied by the split ratio from the "
               "chart's split events; Yahoo's ordinary shares only where the SEC record holds no entity-wide count. A "
               "balance-sheet tag that repeats issued shares is replaced by issued less treasury where the cover count and "
               "weighted shares agree with that; shares held in an employee benefit trust are taken out where they explain "
               "a gap of more than 3% to the latest quarter's basic weighted shares."),
    'net_income': ('us-gaap:NetIncomeLoss less preferred dividends (PreferredStockDividendsIncomeStatementImpact, '
                   'PreferredStockDividendsAndOtherAdjustments, DividendsPreferredStock or DividendsPreferredStockCash); '
                   'ProfitLoss less the noncontrolling share where NetIncomeLoss is not tagged (history.py\'s rule).'),
    'median': ('Median of the included peers; the subject is excluded; n.m. and n.a. are left out. A peer whose latest '
               f'fiscal year ends more than {STALE_FISCAL_YEAR_DAYS} days before the valuation date is excluded. Medians '
               'of price, share count, debt, cash and other claims are not given.'),
    'financial_issuers': ('Banks, insurers and broker-dealers (history.issuer_kind: SIC code and balance-sheet structure) '
                          'get P/E, price to book and price to tangible book; enterprise value, EV multiples, operating '
                          'income and ROIC are n.m. for them.'),
    'split_basis': ("Share count and price on one split basis at the valuation date: the count times the splits after its "
                    "basis date (its filing date; a cover count's own date) through the valuation date, and Yahoo's close, "
                    "which is restated for every later split, times the splits after the valuation date. A count whose ratio "
                    "to the latest diluted share count is a split ratio is refused."),
    'operating_income': ('us-gaap:OperatingIncomeLoss only where it is the income statement\'s operating income '
                         '(history.check_operating_income); a segment or non-GAAP total is not carried.'),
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


def _bare(concept):
    """A history.py concept string without the us-gaap prefix ('SalesRevenueGoodsNet + SalesRevenueServicesNet')."""
    return re.sub(r'\bus-gaap:', '', concept or '')


def _reading_row(reading, start, end):
    """A companyfacts-shaped row for a history.py reading, for ``_fact``."""
    return {'accn': reading['accession'], 'form': reading['form'], 'filed': reading['filed'], 'start': start, 'end': end,
            'val': _number(reading['value'])}


def annual_periods(gaap, as_of=None):
    """Every annual revenue period, oldest first, with history.py's revenue reading for it.

    Periods are the annual (350-380 day) spans the revenue concepts report, the
    start taken from the first concept in the package order. The figure for each
    is history.py's: each annual filing's reading by its rule (narrower concepts
    unless a total is above them all, the bank total, legacy concepts only alone),
    the latest filing's reading, or the more precise one where later filings only
    rounded it.
    """
    by_end = {}
    for concept in REVENUE_CONCEPTS + ANCHOR_CONCEPTS:
        for unit, row in _annual_rows(gaap, concept, as_of):
            start, end = _day(row.get('start')), _day(row['end'])
            if len(unit) != 3 or not start or not 350 <= (end - start).days <= 380:
                continue
            options = by_end.setdefault(row['end'], {})
            current = options.get(concept)
            if current is None or row['filed'] > current[0]['filed']:
                options[concept] = (row, unit)
    periods = []
    report_ends = _history.filing_period_ends(gaap, as_of)
    # Net income anchors a year only after the last year a revenue concept reports (Fifth Third from 2024) or where none
    # ever does (Truist); a year missing inside the revenue series stays missing.
    revenue_ends = [end for end, options in by_end.items() if any(concept in options for concept in REVENUE_CONCEPTS)]
    last_revenue = max(revenue_ends) if revenue_ends else ''
    by_end = {end: options for end, options in by_end.items() if end in revenue_ends or end > last_revenue}
    for end in sorted(by_end):
        options = by_end[end]
        chosen = next(concept for concept in REVENUE_CONCEPTS + ANCHOR_CONCEPTS if concept in options)
        row, unit = options[chosen]
        readings = _history._readings(gaap, REVENUE_CONCEPTS, 'revenue', 'money', unit, (row['start'], end), as_of,
                                      report_ends)
        if not readings:
            # No revenue concept reports the year (Truist, Fifth Third from 2024, APA's extension revenue): the fiscal year
            # is anchored on net income, and revenue comes from history.annual_record's face reading or is a stated gap.
            periods.append({'start': row['start'], 'end': end, 'revenue': None, 'revenue_concept': None, 'currency': unit,
                            'anchor': 'us-gaap:' + chosen,
                            'row': {'accn': row.get('accn'), 'form': row.get('form'), 'filed': row.get('filed'),
                                    'start': row['start'], 'end': end, 'val': None}})
            continue
        reading = _history.select_reading(readings, 'money', ())[0]
        periods.append({'start': row['start'], 'end': end, 'revenue': _number(reading['value']),
                        'revenue_concept': _bare(reading['concept']), 'currency': unit,
                        'row': _reading_row(reading, row['start'], end)})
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
                                             else 'history.py reading (see the row\'s sources)' if name == 'operating_income'
                                             else 'derived by evidence_tables')})
    return facts


ROW_LINES = ('revenue', 'operating_income', 'net_income', 'capital_expenditure', 'preferred_dividends', 'diluted_shares',
             'shares_outstanding')


def _line_source(line, year, period, cik, url, currency):
    """A peers source for one history.py annual value."""
    source = line['sources'].get(year) or (line.get('not_carried', {}).get(year) or {}).get('source')
    value = line['values'].get(year, (line.get('not_carried', {}).get(year) or {}).get('value'))
    if not source:
        return None
    if source.get('derived_from'):
        facts = [{'kind': 'sec_companyfacts', 'concept': part['concept'], 'value': part['value'],
                  'accession': source['accession'], 'form': source['form'], 'filed': source['filed'],
                  'start': period['start'], 'end': period['end'], 'unit': currency, 'url': url,
                  'filing_index': _filing_index(cik, source['accession'])} for part in source['derived_from']]
        return _computed('us-gaap:NetIncomeLoss not tagged: ProfitLoss - net income attributable to noncontrolling interests'
                         + ('' if len(source['derived_from']) > 1 else ' (no noncontrolling interest is reported)'), facts)
    row = {'accn': source.get('accession'), 'form': source.get('form'), 'filed': source.get('filed'), 'val': value}
    if line['kind'] == 'duration':
        row.update(start=period['start'], end=period['end'])
    else:
        row['end'] = period['end']
    fact = _fact(row, source['concept'], cik, url, currency if line['unit'] != 'shares' else None)
    if source.get('later_rounded_reading'):
        fact['later_rounded_reading'] = source['later_rounded_reading']
    return fact


def _lease_interest(row, inputs_row):
    """Operating lease interest is a figure only where the year's discount rate is tagged. roic.history adds none where it
    is not; that zero is an absence, so the row says n.a. with the reason (Apple tags its operating lease liability,
    12,912m at fiscal 2026, but no weighted-average discount rate)."""
    lease_rate = inputs_row.get('operating_lease_rate')
    if lease_rate is not None and 0 <= float(lease_rate) < .5:
        return
    row['operating_lease_interest'] = None
    row['operating_lease_interest_status'] = 'n.a.'
    row['operating_lease_interest_reason'] = (
        ('Operating lease liabilities are tagged, but no weighted-average discount rate '
         '(us-gaap:OperatingLeaseWeightedAverageDiscountRatePercent): the interest on them is not disclosed, so it '
         'is not added to EBITA, and NOPAT and ROIC leave it out.') if inputs_row.get('operating_lease_liability')
        else 'No operating lease liability or discount rate is tagged for the year: the interest is not known.')


def history(payload, *, as_of, years=YEARS, cik=None, issuer=None, faces=None):
    """Fifteen fiscal years aligned on the latest completed one, oldest first, with sources.

    Revenue, operating income, net income, capital expenditure and preferred
    dividends are history.annual_record's readings for each period, so the two
    modules agree; operating income that history.check_operating_income does not
    carry (a segment or non-GAAP total, or a bank's) is blank with its reason. ROIC
    is roic.history on evidence_tables' inputs, with that operating income; for a
    bank or insurer it is not meaningful.
    """
    gaap = ((payload or {}).get('facts') or {}).get('us-gaap') or {}
    url = COMPANYFACTS.format(int(cik)) if cik else None
    periods = annual_periods(gaap, as_of)
    if not periods:
        return None
    issuer = issuer or _history.issuer_kind(gaap, None, as_of)
    financial = _history.financial_reason(issuer)
    calendar = [{'fiscal_year': index, 'start': period['start'], 'end': period['end'],
                 'days': (_day(period['end']) - _day(period['start'])).days} for index, period in enumerate(periods)]
    annual = _history.annual_record(payload, cik=int(cik or 0), calendar=calendar, as_of=as_of, issuer=issuer, faces=faces)
    lines = annual['lines']
    for index, period in enumerate(periods):
        period['index'] = str(index)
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
    for period, row in zip(chronological, inputs):
        # The operating income ROIC is built on is the one the row shows; where it is not carried,
        # roic.history takes pretax income plus net interest.
        row['operating_income'] = lines['operating_income']['values'].get(period['index'])
    measures, _ = roic.history(inputs)
    by_end = {period['end']: (period, row, measure) for period, row, measure in zip(chronological, inputs, measures)}
    rows = []
    for offset in range(years - 1, -1, -1):
        period = slots.get(offset)
        if period is None:
            rows.append({'offset': -offset, 'fiscal_year_end': None, 'status': 'no annual figures for this fiscal year'})
            continue
        _, inputs_row, measure = by_end[period['end']]
        start, end, currency, year = period['start'], period['end'], period['currency'], period['index']
        # Revenue is history.annual_record's for the period (the face-checked reading), so the two modules agree; where
        # that record does not carry it (a note figure, an implausible restatement), neither does this row.
        revenue_line = lines['revenue']
        revenue_reason = None
        if year in revenue_line['values']:
            revenue = revenue_line['values'][year]
        elif year in revenue_line.get('not_carried', {}):
            revenue, revenue_reason = None, revenue_line['not_carried'][year]['reason']
        else:
            revenue = period['revenue']
        operating = lines['operating_income']['values'].get(year)
        check = lines['operating_income'].get('checks', {}).get(year)
        capex = lines['capital_expenditure']['values'].get(year)
        net = lines['net_income']['values'].get(year)
        preferred = lines['preferred_dividends']['values'].get(year)
        preferred_stock = lines['preferred_stock']['values'].get(year)
        prior = slots.get(offset + 1)
        growth = None
        prior_revenue = (revenue_line['values'].get(prior['index']) if prior and prior['index'] in revenue_line['values'] else
                         None if prior and prior['index'] in revenue_line.get('not_carried', {}) else
                         prior['revenue'] if prior else None)
        if prior and roic._consecutive({'fiscal_year_end': prior['end']}, {'fiscal_year_end': end}) and prior_revenue and \
                prior_revenue > 0 and revenue is not None:
            growth = (revenue - prior_revenue) / prior_revenue
        sources = {'revenue': (_line_source(revenue_line, year, period, cik, url, currency) if year in revenue_line['values']
                               else _fact(period['row'], period['revenue_concept'], cik, url, currency) if period['revenue_concept']
                               else _computed('no revenue concept or income-statement revenue line reports the fiscal year'))}
        for name in ('operating_income', 'capital_expenditure', 'net_income', 'preferred_dividends'):
            source = _line_source(lines[name], year, period, cik, url, currency)
            if source is not None:
                sources[name] = source
        if prior:
            sources['prior_revenue'] = (_fact(prior['row'], prior['revenue_concept'], cik, url, currency) if prior['revenue_concept']
                                        else _computed('no revenue concept reports the prior fiscal year'))
        days = (_day(end) - _day(start)).days
        prior_days = (_day(prior['end']) - _day(prior['start'])).days if prior else None
        row = {
            'offset': -offset, 'fiscal_year_start': start, 'fiscal_year_end': end, 'currency': currency,
            'status': 'reported', 'revenue': _number(revenue), 'revenue_concept': period['revenue_concept'],
            'operating_income': _number(operating), 'net_income': _number(net), 'capital_expenditure': _number(capex),
            'preferred_dividends': _number(preferred), 'preferred_stock_year_end': _number(preferred_stock),
            'operating_margin': _ratio(operating, revenue), 'capital_expenditure_to_revenue': _ratio(capex, revenue),
            'revenue_growth': growth, 'nopat': measure.get('nopat'), 'nopat_tax_rate': measure.get('nopat_tax_rate'),
            'nopat_tax_basis': measure.get('nopat_tax_basis'),
            'operating_lease_interest': measure.get('operating_lease_interest'),
            'invested_capital': measure.get('invested_capital'),
            'average_invested_capital': measure.get('average_invested_capital'),
            'capital_turnover': measure.get('capital_turnover'), 'return_on_invested_capital': measure.get('return_on_invested_capital'),
            'return_on_capital_unbounded': bool(measure.get('return_on_capital_unbounded')),
            'ebit_basis': measure.get('ebit_basis'), 'days': days, 'fifty_three_weeks': days >= 369,
            'sources': sources,
            'roic_source': _computed('roic.history: NOPAT / average of opening and closing invested capital '
                                     '(Mauboussin and Callahan, 2022)',
                                     _roic_sources(gaap, period, inputs_row, as_of, cik, url)),
        }
        if revenue_reason:
            row['revenue_status'], row['revenue_reason'] = 'n.a.', revenue_reason
        _lease_interest(row, inputs_row)
        if check and check['status'] != 'consistent':
            row['operating_income_check'] = check
        if operating is None and year in lines['operating_income'].get('not_carried', {}):
            row['operating_income_status'] = 'n.m.'
            row['operating_income_reason'] = lines['operating_income']['not_carried'][year]['reason']
        if prior is not None:
            crossing = next((item for item in annual.get('annual_breaks') or [] if item['line'] == 'revenue' and
                             item['kind'] == 'restatement' and item['between'] == [int(prior['index']), int(year)]), None)
            if crossing:
                # A series never mixes bases silently: this year's revenue is on a restated basis the prior year's is not.
                row['revenue_basis_break'] = {'earlier_basis': crossing['earlier_basis'], 'later_basis': crossing['later_basis'],
                                              'earlier_filing_reading': crossing['earlier_filing_reading'],
                                              'note': crossing['note']}
                row['revenue_growth_same_basis'] = crossing.get('same_basis_growth')
        if prior_days is not None and (days >= 369) != (prior_days >= 369):
            row['revenue_growth_note'] = (f'This fiscal year has {days + 1} days against {prior_days + 1} the year before: '
                                          'growth includes or omits a 53rd week (about 1.9% of a year).')
        if financial:
            for name in ('nopat', 'invested_capital', 'average_invested_capital', 'capital_turnover',
                         'return_on_invested_capital', 'operating_margin'):
                row[name] = None
            row['return_on_invested_capital_status'] = 'n.m.'
            row['return_on_invested_capital_reason'] = financial
        rows.append(row)
    return {'offsets': [row['offset'] for row in rows], 'latest_end': periods[-1]['end'],
            'fiscal_year_end': [row['fiscal_year_end'] for row in rows],
            **{series: [row.get(series) for row in rows] for series in SERIES},
            'rows': rows, 'latest_period': periods[-1], 'annual_record': annual}


# --------------------------------------------------------------------------- market price

def chart_url(symbol, valuation_date, since=None, through=None):
    """Daily bars and split events from ``since`` (or two weeks before the valuation date) through ``through``.

    ``through`` (default the valuation date) is today in collect_peers: Yahoo's
    close is restated for every split up to today, so the splits after the
    valuation date must be seen to put the close back on that date's basis.
    """
    day = _day(valuation_date)
    midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    start = midnight - timedelta(days=14)
    since = _day(since)
    if since and since < start.date():
        start = datetime(since.year, since.month, since.day, tzinfo=timezone.utc)
    through = _day(through)
    last = midnight if not through or through <= day else datetime(through.year, through.month, through.day, tzinfo=timezone.utc)
    query = urlencode({'interval': '1d', 'period1': int(start.timestamp()),
                       'period2': int((last + timedelta(days=1)).timestamp()), 'events': 'split'})
    return CHART + quote(symbol, safe='') + '?' + query


def _exchange_zone(meta):
    """The exchange's time zone; the chart's fixed GMT offset where zoneinfo has no data (Windows without tzdata)."""
    try:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    except ImportError:  # pragma: no cover - Python 3.8
        ZoneInfo, ZoneInfoNotFoundError = None, Exception
    name = (meta or {}).get('exchangeTimezoneName')
    if ZoneInfo is not None and name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            pass
    offset = _finite((meta or {}).get('gmtoffset'))
    if offset is not None and abs(offset) <= 14 * 3600:
        return timezone(timedelta(seconds=int(offset)))
    return None


def splits(chart, after, through):
    """[(date, ratio)] of stock splits dated after ``after`` and on or before ``through`` (exchange dates)."""
    try:
        result = chart['chart']['result'][0]
        zone = _exchange_zone(result.get('meta')) or timezone(timedelta(hours=-5))
        events = ((result.get('events') or {}).get('splits') or {}).values()
    except (KeyError, IndexError, TypeError, AttributeError, ValueError):
        return []
    found = []
    for event in events:
        stamp, top, bottom = (_finite(event.get(key)) for key in ('date', 'numerator', 'denominator'))
        if stamp is None or not top or not bottom or top <= 0 or bottom <= 0:
            continue
        ratio = top / bottom
        if _history.simple_ratio(ratio) is None:
            # Not a split: a price adjustment for a spin-off listed among split events (Honeywell's 1907:2000 on
            # 2026-06-29). Share counts are not multiplied by it.
            continue
        day = datetime.fromtimestamp(stamp, zone).date()
        if _day(after) < day <= _day(through):
            found.append((day.isoformat(), ratio))
    return sorted(found)


def closing_price(chart, symbol, valuation_date, *, now=None):
    """(price, None) at the regular-session close on or before the valuation date, or (None, reason).

    The bar date is the exchange-local date of Yahoo's daily timestamp (the session
    open). A bar for a session still open at ``now`` is not a close. The close is
    Yahoo's ``close`` series (restated for splits up to the request, not for
    dividends) rounded to the quote's own price precision (``priceHint``).
    """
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
    zone = _exchange_zone(meta)
    if zone is None:
        return None, 'Yahoo chart has no exchange timezone or GMT offset'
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
            'exchange': meta.get('fullExchangeName') or meta.get('exchangeName'), 'rounded_to_decimals': digits,
            'raw_close': close}, None


# A count whose ratio to the latest diluted share count is within this of a split ratio
# is on another split basis than the price (Nvidia, 2024-05-31: a count of 2,460m
# before the June 2024 10-for-1 split beside a close already restated for it).
SPLIT_BASIS_TOLERANCE = .05
SHARE_CHANGE_NOTE = .35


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


def _operating_leases(gaap, end, currency, as_of, cik, url, quarterly=False):
    """(line, note) for operating lease liabilities on the balance-sheet date; ``quarterly`` reads a 10-Q's date too."""
    def pick(concepts):
        if not quarterly:
            return _pick_instant(gaap, concepts, end, currency, as_of)
        for name in concepts:
            row = _balance(gaap, name, end, as_of)
            if row is not None:
                return row['val'], name, row
        return None, None, None
    value, concept, row = pick((OPERATING_LEASE_TOTAL,))
    if row is not None:
        return _line(value, _fact(row, concept, cik, url, currency), ['us-gaap:' + concept]), None
    parts = [pick((concept,)) for concept in OPERATING_LEASE_PARTS]
    if all(row is not None for _, _, row in parts):
        return _line(sum(value for value, _, _ in parts),
                     _computed('current + noncurrent operating lease liabilities',
                               [_fact(row, concept, cik, url, currency) for _, concept, row in parts]),
                     ['us-gaap:' + concept for concept in OPERATING_LEASE_PARTS]), None
    if parts[1][2] is not None:
        return (_line(parts[1][0], _fact(parts[1][2], parts[1][1], cik, url, currency), ['us-gaap:' + parts[1][1]]),
                'Only the noncurrent operating lease liability is tagged; the current part is not added.')
    line = _line(None, _computed('no operating lease liability concept reported on the date'), [])
    line.update(status='n.a.', reason=('No operating lease liability (us-gaap:OperatingLeaseLiability or its current and '
                                       'noncurrent parts) is tagged on the balance-sheet date: not known, and not taken as zero.'))
    return line, ('No operating lease liability is tagged on the balance-sheet date: it is a stated gap, not zero; the '
                  'enterprise value with leases is not available, the one without them is.')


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
    # The balance-sheet lines without a current-debt total: noncurrent long-term debt, its current
    # maturities and short-term borrowings where tagged, and finance leases (Tractor Supply,
    # 2025-12-27: $1,765m of long-term debt and $36m of finance leases; its us-gaap:LongTermDebt of
    # $150m is a note tag for one facility).
    ('LongTermDebtNoncurrent', '?LongTermDebtCurrent', 'SHORT_TERM', 'FINANCE_PARTS'),
    # Last, and never beside a reported current-debt total: a short-term borrowings line
    # can repeat current debt including current maturities (PepsiCo: $6,861m both). Refused
    # where LongTermDebt is below LongTermDebtNoncurrent on the date (a note tag).
    ('LongTermDebt', 'SHORT_TERM', 'FINANCE_TOTAL'),
)
SHORT_TERM = (('ShortTermBorrowings',), ('CommercialPaper', 'OtherShortTermBorrowings'), ('CommercialPaper',))
CASH_READINGS = (('CashCashEquivalentsAndShortTermInvestments',),
                 ('CashAndCashEquivalentsAtCarryingValue', 'INVESTMENTS'),
                 ('CashAndCashEquivalentsAtCarryingValueIncludingDiscontinuedOperations', 'INVESTMENTS'))
SHORT_INVESTMENTS = ('ShortTermInvestments', 'OtherShortTermInvestments', 'MarketableSecuritiesCurrent',
                     'AvailableForSaleSecuritiesDebtSecuritiesCurrent', 'AvailableForSaleSecuritiesCurrent', 'DebtSecuritiesCurrent')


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
    noncurrent = _balance(gaap, 'LongTermDebtNoncurrent', day, as_of)
    total = _balance(gaap, 'LongTermDebt', day, as_of)
    # LongTermDebt below LongTermDebtNoncurrent on one date is a note tag, not the total.
    note_tag = total is not None and noncurrent is not None and total['val'] < noncurrent['val']
    if note_tag:
        out['debt_refused'] = (f'us-gaap:LongTermDebt ({_number(total["val"])}) is below us-gaap:LongTermDebtNoncurrent '
                               f'({_number(noncurrent["val"])}) on {day}: a note tag, not the balance-sheet total, so it is '
                               'not used')
    for rule in DEBT_READINGS:
        if rule[0] in ('LongTermDebt', 'LongTermDebtNoncurrent') and current_debt:
            continue
        if rule[0] == 'LongTermDebtNoncurrent' and total is not None and not note_tag:
            # A long-term debt total that covers the noncurrent line is read by the last rule, with
            # its current maturities whatever concept tags them.
            continue
        if rule[0] == 'LongTermDebt' and note_tag:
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
            elif name == 'FINANCE_PARTS':
                row = _balance(gaap, 'FinanceLeaseLiability', day, as_of)
                if row is not None:
                    parts.append(('FinanceLeaseLiability', row))
                else:
                    parts += [(concept, found) for concept in ('FinanceLeaseLiabilityCurrent', 'FinanceLeaseLiabilityNoncurrent')
                              if (found := _balance(gaap, concept, day, as_of)) is not None]
            elif name.startswith('?'):
                row = _balance(gaap, name[1:], day, as_of)
                parts += [(name[1:], row)] if row is not None else []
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
    out['preferred_stock'] = preferred_reading(gaap, day, as_of=as_of, cik=cik) or _line(0, _computed(
        'peer reading: no preferred stock concept (' + ', '.join(PREFERRED_BALANCES) + ') reported; zero by assumption'), [])
    return out


def preferred_reading(gaap, day, *, as_of, cik):
    """Preferred stock on ``day``: the largest of the preferred balance concepts tagged, or None when none is.

    JPMorgan tags its $21,040m (2026-09-30) as PreferredStockIncludingAdditionalPaidInCapitalNetOfDiscount
    and Bank of America its $25,992m as PreferredStockIncludingAdditionalPaidInCapital; a filer
    can tag par value as PreferredStockValue beside the carrying amount, so the largest is taken.
    """
    url = COMPANYFACTS.format(int(cik))
    found = [(name, row) for name in PREFERRED_BALANCES if (row := _balance(gaap, name, day, as_of)) is not None]
    if not found:
        return None
    name, row = max(found, key=lambda pair: (pair[1]['val'], -PREFERRED_BALANCES.index(pair[0])))
    return _line(row['val'], _computed('peer reading: us-gaap:' + name + (
        ' (the largest of ' + ', '.join('us-gaap:' + other for other, _ in found) + ')' if len(found) > 1 else ''),
        [_fact(row, name, cik, url, 'USD')]), ['us-gaap:' + name] if row['val'] else [])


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
        kept, left_out = _short_term_cash(cash, payload, out['date'], as_of)
        total = (float(debt_bridge['selected_cash_and_nonoperating_investments']) if not left_out else
                 _components_total(kept))
        out['cash'] = _line(total, _computed(
            'cash and cash equivalents plus selected short-term investments (inputs.CASH_POLICY)' +
            (f'; left out as not short-term: {", ".join(left_out)}' if left_out else ''),
            _component_sources(kept, cik)), _component_concepts(kept))
        if left_out:
            out['cash']['left_out'] = left_out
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


# Securities that are not short-term investments: noncurrent ones (Merck's $1,603m of noncurrent marketable
# securities) and, unless they fit within current assets, current and noncurrent ones tagged as one total
# (Aflac's $60.9bn bond portfolio). Cash and short-term investments only, as the rule says.
NONCURRENT_SECURITIES = ('MarketableSecuritiesNoncurrent', 'AvailableForSaleSecuritiesDebtSecuritiesNoncurrent',
                         'AvailableForSaleSecuritiesNoncurrent', 'HeldToMaturitySecuritiesNoncurrent', 'LongTermInvestments')
UNSPLIT_SECURITIES = ('AvailableForSaleSecuritiesDebtSecurities', 'DebtSecuritiesAvailableForSaleExcludingAccruedInterest',
                      'MarketableSecurities', 'AvailableForSaleSecurities')


def _short_term_cash(components, payload, day, as_of):
    """(components kept, concepts left out): the bridge's cash less securities that are not short-term."""
    gaap = (payload.get('facts') or {}).get('us-gaap') or {}
    current = _balance(gaap, 'AssetsCurrent', day, as_of) if day else None
    kept, left_out = {}, []
    def concepts(item):
        return {str(fact.get('concept', '')).split(':')[-1] for fact in item.get('facts') or []}
    plain = sum(float(item.get('value') or 0) for item in components.values()
                if not concepts(item) & set(NONCURRENT_SECURITIES + UNSPLIT_SECURITIES))
    for name, item in components.items():
        names = concepts(item)
        amount = float(item.get('value') or 0)
        if names & set(NONCURRENT_SECURITIES) and amount:
            left_out.append(', '.join(sorted('us-gaap:' + concept for concept in names)))
            continue
        if names & set(UNSPLIT_SECURITIES) and amount and (current is None or plain + amount > current['val']):
            left_out.append(', '.join(sorted('us-gaap:' + concept for concept in names)) +
                            (' (no current assets total: an unclassified balance sheet)' if current is None else
                             ' (more than current assets less cash)'))
            continue
        kept[name] = item
    return kept, left_out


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
        if line.get('value') is None and line.get('status') == 'n.a.':
            # A stated gap on the fiscal year end (an untagged operating lease liability) stays a gap, never a sum of nothing.
            lines[name] = dict(line)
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
        if missing and name == 'operating_lease_liabilities':
            # The total is not tagged on the later date but its current and noncurrent parts are (Hershey's 10-Q for
            # 2026-09-27: 51,336k and 252,276k): the later date's figure, not the year end's.
            later, note = _operating_leases(gaap, target, currency, as_of, cik, url, quarterly=True)
            if later.get('value') is not None and note is None:
                lines[name] = dict(later, basis=line.get('basis'))
                continue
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
        values = sorted({row['val'] for _, row in at_latest}, key=lambda value: _history._trailing_zeros(value))
        # A balance-sheet count in millions beside the cover's exact count (Caterpillar, 457,600,000 and
        # 457,594,174 at 2026-09-30) is the same count: the precise one is used.
        if len(values) > 1 and all(abs(value - values[0]) < 10 ** _history._trailing_zeros(value) for value in values[1:]):
            at_latest = [(concept, row) for concept, row in at_latest if row['val'] == values[0]]
        if len({row['val'] for _, row in at_latest}) == 1:
            concept, row = max(at_latest, key=lambda pair: pair[1]['filed'])
            shares = (row['val'], _fact(row, concept, cik, url), latest,
                      'latest reported share count (balance sheet or cover page) filed by the valuation date')
    if shares is None:
        notes.append('No share count after the fiscal year end is read here; the count is checked against the fiscal '
                     'year end before market value uses it.')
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


def _statement_filings(submissions, as_of):
    """The latest 10-K (or 10-K/A with statements) and 10-Q filed by ``as_of``, as history.py filing rows."""
    recent = ((submissions or {}).get('filings') or {}).get('recent') or {}
    def column(name, index):
        values = recent.get(name)
        return values[index] if isinstance(values, list) and index < len(values) else None
    latest = {}
    for index, form in enumerate(recent.get('form') or []):
        kind = 'annual' if form in ('10-K', '10-KT') else 'quarterly' if form == '10-Q' else None
        filed = column('filingDate', index)
        if not kind or not isinstance(filed, str) or filed > as_of:
            continue
        row = {'form': form, 'accession': column('accessionNumber', index), 'filed': filed,
               'report_date': column('reportDate', index), 'primary_document': column('primaryDocument', index),
               'is_xbrl': bool(column('isXBRL', index)), 'is_inline': bool(column('isInlineXBRL', index))}
        if not isinstance(row['accession'], str) or not re.fullmatch(r'\d{10}-\d{2}-\d{6}', row['accession']):
            continue
        if not isinstance(row['primary_document'], str) or not re.fullmatch(r'[A-Za-z0-9._-]{1,200}', row['primary_document']):
            row['primary_document'] = None
        if kind not in latest or filed > latest[kind]['filed']:
            latest[kind] = row
    return latest


def _faces(cik, submissions, as_of, documents, jev_client=None):
    """{accession: face statements} of the latest 10-K and 10-Q (history.face_statements), and a summary."""
    if documents is None:
        return {}, {'status': 'not_read', 'reason': 'No sec.gov document fetcher was given (fetch_document), so the face '
                                                      'statements were not read and the figures are company-facts readings.'}
    faces, summary = {}, []
    for kind, filing in sorted(_statement_filings(submissions, as_of).items()):
        if not filing.get('is_xbrl'):
            summary.append({'accession': filing['accession'], 'form': filing['form'], 'status': 'unavailable',
                            'reason': 'Filed without XBRL.'})
            continue
        face = _history.face_statements(cik, filing, documents, jev_client=jev_client)
        faces[filing['accession']] = face
        summary.append(_history.face_summary(face))
    return faces, {'status': 'read' if any(face['status'] == 'read' for face in faces.values()) else 'unavailable',
                   'filings': summary}


def _face_on(faces, day):
    """The face statements whose balance sheet presents ``day``: the filing of that date's own balance sheet, else the
    latest filed that shows it as a comparative (a later 10-Q can recast it for a separation: Honeywell, 2026)."""
    found = [face for face in faces.values() if face.get('status') == 'read' and 'balance' in face['statements'] and
             _history.face_has_period(face, day)]
    return max(found, key=lambda face: (face.get('report_date') == day, face['filed'])) if found else None


def company(ticker, role, *, valuation_date, fetch_json, directory, one_time_items=None,
            balance_sheet='latest', years=YEARS, now=None, documents=None, jev_client=None, business_text=None):
    """One company's record. Retrieval failures and exclusions are stated, never filled in.

    ``documents`` is a history.py retriever for sec.gov filing documents: with it the
    latest 10-K's and 10-Q's face statements are read and the figures are taken from
    and tied to them (``face_statements`` and each line's ``face_check``).
    """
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
    gaap_all = (payload.get('facts') or {}).get('us-gaap') or {}
    faces, record['face_statements'] = _faces(cik, submissions, valuation_date, documents, jev_client)
    # The category needs the latest balance sheet as presented (a captive finance arm shown as a member).
    latest_face = max((face for face in faces.values() if face.get('status') == 'read' and 'balance' in face['statements']),
                      key=lambda face: face.get('filed') or '', default=None)
    issuer = _history.issuer_kind(gaap_all, record.get('sic'), valuation_date, face=latest_face)
    record['issuer_kind'] = issuer
    if jev_client is not None and isinstance(business_text, str) and business_text.strip():
        scope = _history.scope_from_submissions(gaap_all, submissions, face=latest_face, as_of=valuation_date,
                                                business_text=business_text, jev_client=jev_client)
        record['filer_scope'] = scope
        disagreement = (scope.get('evidence') or {}).get('jev_scope', {}).get('disagreement')
        if disagreement:
            return _exclusion(record, disagreement)
    financial = _history.financial_reason(issuer)
    hist = history(payload, as_of=valuation_date, years=years, cik=cik, issuer=issuer, faces=faces)
    if hist is None:
        taxonomy, currency = _reporting_currency(payload)
        return _exclusion(record, 'No annual revenue in the US GAAP companyfacts record under any of ' +
                          ', '.join('us-gaap:' + concept for concept in REVENUE_CONCEPTS) +
                          (f' (it reports {currency} under {taxonomy})' if currency else '') + '.')
    period = hist.pop('latest_period')
    annual = hist.pop('annual_record')
    if period['currency'] != 'USD':
        return _exclusion(record, f'Latest annual report is in {period["currency"]}, not US dollars.')
    gaap = payload['facts']['us-gaap']
    end = period['end']
    record['fiscal_year'] = {'start': period['start'], 'end': end, 'revenue_concept': period['revenue_concept'],
                             'accession': period['row'].get('accn'), 'form': period['row'].get('form'),
                             'filed': period['row'].get('filed'),
                             'days_before_valuation_date': (_day(valuation_date) - _day(end)).days}
    stale = (_day(valuation_date) - _day(end)).days > STALE_FISCAL_YEAR_DAYS
    if stale:
        record['stale'] = True
        record['notes'].append(f'Latest completed fiscal year with a 10-K filed by the valuation date ends {end}, '
                               f'{(_day(valuation_date) - _day(end)).days} days before it (more than fifteen months).')
    if any(row.get('revenue_concept') in LEGACY_REVENUE or '+' in str(row.get('revenue_concept'))
           for row in hist['rows']):
        record['notes'].append('Revenue for fiscal years before 2018 is tagged only as us-gaap:SalesRevenueGoodsNet, '
                               'the pre-ASC 606 name; it is used for those years.')
    record['history'] = hist
    latest = hist['rows'][-1]
    url = record['companyfacts_url']
    figures = {}
    src = latest['sources']
    figures['revenue'] = _figure(latest['revenue'], 'USD', src['revenue'])
    if latest.get('operating_income_status') == 'n.m.':
        figures['operating_income'] = _figure(None, 'USD', dict(src.get('operating_income') or {}, not_carried=True),
                                              status='n.m.', reason=latest['operating_income_reason'])
        if not financial:
            record['notes'].append('Operating income not carried: ' + latest['operating_income_reason'])
    else:
        figures['operating_income'] = _figure(latest['operating_income'], 'USD', src.get('operating_income') or
                                              _computed('us-gaap:OperatingIncomeLoss not reported for the year'))
    net = latest['net_income']
    if net is not None and 'ProfitLoss' in str((src.get('net_income') or {}).get('formula')):
        # Monster tags its net income only as us-gaap:ProfitLoss (consolidated, before noncontrolling interests).
        record['notes'].append('Net income is tagged only as us-gaap:ProfitLoss; that less the noncontrolling '
                               'interests\' share is used.')
    preferred = latest.get('preferred_dividends')
    if net is not None and preferred:
        figures['net_income'] = _figure(net - preferred, 'USD', _computed(
            'net income attributable to the parent - preferred dividends',
            [src['net_income'], src['preferred_dividends']]))
    else:
        figures['net_income'] = _figure(net, 'USD', src.get('net_income') or
                                        _computed('us-gaap:NetIncomeLoss not reported for the year'))
    if net is not None and not preferred and (latest.get('preferred_stock_year_end') or 0) > 0:
        record['notes'].append('Preferred stock is outstanding at the fiscal year end but no preferred dividend is tagged; '
                               'the P/E numerator is net income before any preferred dividends.')
    figures['preferred_dividends'] = _figure(preferred, 'USD', src.get('preferred_dividends') or _computed(
        'no preferred dividend concept (' + ', '.join(PREFERRED_DIVIDENDS) + ') reported for the year'))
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
    if len(values) < 5 and not financial:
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
    if fiscal.get('date') and _day(fiscal['date']) and (_day(end) - _day(fiscal['date'])).days > ANNIVERSARY_DAYS:
        # The package bridge anchors on the last year its own revenue concepts report (Wells Fargo:
        # 2019, before it moved to RevenuesNetOfInterestExpense); its lines and share count would
        # sit years before the earnings beside them.
        record['notes'].append(f'The package equity bridge is anchored on {fiscal["date"]}, before the latest fiscal year '
                               f'end {end}; it is not used, and the balance sheet on {end} is read by the peer-reading rules.')
        fiscal = {'date': end, 'coverage': dict(fiscal.get('coverage') or {}, status='not_used',
                                                notes=[f'bridge anchored on {fiscal["date"]}, before {end}'])}
    elif fiscal.get('date') and fiscal['date'] != end:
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
                if not financial:
                    record['notes'].append(f'Net debt unavailable: the package bridge declined it ({why[:300]}) and no '
                                           f'peer-reading rule covers the {missing}.')
            if reading.get('debt_refused'):
                record['notes'].append('Debt: ' + reading['debt_refused'] + '.')
        for key in ('noncontrolling_interests', 'preferred_stock'):
            if key in declined:
                fiscal[key] = dict(reading[key], basis='peer_reading')
                used.append(key)
        if used:
            record['notes'].append(f'The package equity bridge declined {", ".join(name.replace("_", " ") for name in used)} '
                                   f'on {day} ({why[:300]}); read directly from the balance sheet (peer reading).')
    _check_preferred(fiscal, gaap, day, valuation_date, cik, record)
    if 'shares' not in fiscal:
        found = shares_reading(payload, day, as_of=valuation_date, cik=cik)
        if found:
            fiscal['shares'] = found
            record['notes'].append(f'The package bridge selected no share count; {found[3]} is used (peer reading).')
    fiscal['operating_lease_liabilities'], lease_note = _operating_leases(gaap, day, 'USD', valuation_date, cik, url)
    fiscal['operating_lease_liabilities']['basis'] = 'reported' if fiscal['operating_lease_liabilities'].get('value') is not None \
        else 'not tagged'
    if lease_note and not financial:
        record['notes'].append(lease_note)
    lines = {key: fiscal[key] for key in ('debt', 'cash', 'noncontrolling_interests', 'preferred_stock',
                                          'operating_lease_liabilities') if key in fiscal}
    shares, sheet_date, basis = fiscal.get('shares'), day, 'fiscal_year_end'
    if balance_sheet == 'latest' and financial:
        # A bank's net debt is not read, but its equity, preferred stock and share count are, on the
        # latest balance sheet filed by the valuation date.
        later = _latest_balance_date(gaap, day, valuation_date)
        if later:
            sheet_date, basis = later, 'latest'
            later_date, later_lines, later_shares, _ = latest_bridge(payload, dict(fiscal, currency='USD'),
                                                                    as_of=valuation_date, cik=cik)
            for key in list(lines):
                line = later_lines.get(key) if later_date == later else None
                if line and not line.get('kept_fiscal_year_value') and not line.get('carried_from'):
                    lines[key] = dict(line, basis=line.get('basis') or lines[key].get('basis'))
                else:
                    lines[key] = dict(lines[key], carried_from=day)
            preferred_line = preferred_reading(gaap, later, as_of=valuation_date, cik=cik)
            if preferred_line is not None:
                lines['preferred_stock'] = dict(preferred_line, basis='peer_reading')
            if later_shares:
                shares = later_shares
    elif balance_sheet == 'latest' and (fiscal.get('debt') or _face_on(faces, _latest_balance_date(gaap, day, valuation_date)
                                                                       or '') is not None):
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
            _check_preferred(lines, gaap, later_date, valuation_date, cik, record)
        elif later_date and _face_on(faces, later_date) is not None:
            # The bridge's concepts are not on the later balance sheet, but the 10-Q's own statement is read.
            face = _face_on(faces, later_date)
            lines = {key: (dict(line, basis=line.get('basis') or lines[key].get('basis')) if not line.get('kept_fiscal_year_value')
                           else dict(lines[key], carried_from=day)) for key, line in later_lines.items() if key in lines}
            lines['debt'], lines['cash'] = {'value': None}, {'value': None}
            sheet_date, basis = later_date, 'latest'
            if later_shares:
                shares = later_shares
            record['notes'].append(f'The fiscal-year bridge\'s concepts are not on the {later_date} balance sheet; debt and '
                                   f'cash are read from that balance sheet\'s own lines ({face["form"]} {face["accession"]}).')
        elif later_date:
            if later_shares:
                # Market value on the latest count; the enterprise value's claims stay on the fiscal year end (stated).
                shares = later_shares
                record['notes'].append(f'Debt and cash cannot both be read on the {later_date} balance sheet; the fiscal-year '
                                       f'bridge ({day}) is kept for the claims, and market value uses the latest share count '
                                       f'({later_shares[2]}), so the enterprise value mixes the two dates.')
            else:
                record['notes'].append(f'Debt and cash cannot both be read on the {later_date} balance sheet; the whole '
                                       f'fiscal-year bridge ({day}) and its share count are kept, so the '
                                       'enterprise value has one date.')
    newest = max((item for item in faces.values() if item.get('status') == 'read' and 'balance' in item['statements'] and
                  item.get('report_date') and _history.face_has_period(item, item['report_date'])),
                 key=lambda item: item['report_date'], default=None)
    if balance_sheet == 'latest' and not financial and newest is not None and sheet_date and newest['report_date'] > sheet_date:
        # The bridges stop at an earlier date (Hershey's fiscal year end, where the bridge declined its debt): the latest
        # balance sheet's own lines are read with history's face readers, so the claims and the share count share its date.
        later = newest['report_date']
        record['notes'].append(f'The bridges stop at {sheet_date}; the claims are read from the {later} balance sheet\'s own '
                               f'lines ({newest["form"]} {newest["accession"]}).')
        lines = {key: dict(line, carried_from=sheet_date) for key, line in lines.items()}
        lines['debt'], lines['cash'] = {'value': None}, {'value': None}
        lease, lease_note = _operating_leases(gaap, later, 'USD', valuation_date, cik, COMPANYFACTS.format(int(cik)),
                                              quarterly=True)
        if lease.get('value') is not None and lease_note is None:
            # The later date's own operating lease liabilities where they are tagged (Hershey's 10-Q for 2026-09-27:
            # 303,612k against 335,508k at the year end).
            lines['operating_lease_liabilities'] = dict(lease, basis='reported')
        sheet_date, basis = later, 'latest'
        cover = _latest_cover(faces, valuation_date)
        if cover and cover[1] >= later:
            shares = (float(cover[0]), _computed('cover count of the latest filing read', [
                {'kind': 'sec_filing', 'concept': 'dei:EntityCommonStockSharesOutstanding', 'value': _number(cover[0]),
                 'accession': cover[2]['accession'], 'form': cover[2].get('form'), 'instant': cover[1],
                 'filing_index': _filing_index(cik, cover[2]['accession'])}]), cover[1], 'latest cover count')
    face = _face_on(faces, sheet_date) if sheet_date else None
    record['face_statements']['balance_sheet'] = _face_guard(lines, face, sheet_date, gaap, valuation_date, cik, record,
                                                            financial, (figures.get('preferred_dividends') or {}).get('value'))
    if shares:
        shares = _check_shares(shares, gaap, payload, valuation_date, faces, cik, record)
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
        figures[key] = (_figure(line['value'], 'USD', line['source'], as_of=sheet_date, basis=line.get('basis'),
                                **{name: line[name] for name in ('face_check', 'status', 'reason', 'captive_finance_debt',
                                                                 'claim_note', 'zero_basis', 'not_added', 'preference_refused',
                                                                 'book_value', 'units', 'units_basis', 'read_by_label',
                                                                 'mixed_lines_left_out', 'totals_over_lines_left_out')
                                   if line.get(name)})
                        if line else _figure(None, 'USD', _computed('not available; see notes'), as_of=sheet_date))
    _check_preferred_claim(figures, gaap, sheet_date, valuation_date, cik, record, faces)
    _temporary_claims(figures, faces, lines, sheet_date, cik, record)
    _equity_figures(figures, gaap, sheet_date, day, valuation_date, cik, url, record)
    if shares is None:
        shares = _face_class_shares(faces, gaap, basis, sheet_date, cik, record)
        if shares:
            record['balance_sheet'].update(shares_date=shares[2], shares_basis=shares[3])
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
    checked = _dated_share_count(shares, faces, gaap, payload, sheet_date, end, valuation_date, cik, record, basis)
    if checked is not shares:
        shares = checked
        record['balance_sheet'].update(shares_date=shares[2] if shares else None, shares_basis=shares[3] if shares else None)
    _market_value(record, figures, shares, sheet_date, ticker, valuation_date, gaap, fetch_json, now)
    _operating_partnership_units(figures, faces, gaap, sheet_date, valuation_date, cik, record)

    def value(name):
        return (figures.get(name) or {}).get('value')
    market = value('market_value')
    debt, leases = value('debt'), value('operating_lease_liabilities')
    figures['debt_including_leases'] = _figure(debt + leases if debt is not None and leases is not None else None, 'USD',
                                               _computed('debt (financial and finance leases) + operating lease liabilities'),
                                               as_of=sheet_date)
    parts = [value(name) for name in ('debt', 'cash', 'noncontrolling_interests', 'preferred_stock')]
    excluding = (market + parts[0] - parts[1] + parts[2] + parts[3] + (value('temporary_equity_claims') or 0)
                 if market is not None and all(part is not None for part in parts) else None)
    figures['enterprise_value_excluding_operating_leases'] = _figure(excluding, 'USD', _computed(
        'market value + debt + noncontrolling interests + preferred stock + other temporary equity claims - cash'))
    figures['enterprise_value'] = _figure(excluding + leases if excluding is not None and leases is not None else None, 'USD',
                                          _computed(RULES['enterprise_value']))
    if excluding is not None and leases is None:
        figures['enterprise_value'].update(status='n.a.', reason=(
            (figures.get('operating_lease_liabilities') or {}).get('reason') or 'Operating lease liabilities are not known.') +
            ' The enterprise value without operating leases is given.')
    if issuer.get('category') == 'captive_finance' and not financial:
        captive = (lines.get('debt') or {}).get('captive_finance_debt') or {}
        amount = captive.get('value')
        reason = ('Not comparable: consolidated debt includes the captive finance arm\'s' +
                  (f' ({_number(amount):,} of {_number(debt):,})' if amount and debt else '') +
                  ', which funds finance receivables rather than the operating business, so enterprise value over '
                  'operating earnings, sales or capital measures the finance arm. ' + (issuer.get('category_basis') or ''))
        figures['enterprise_value']['captive_finance'] = {'debt': amount, 'members': captive.get('members'),
                                                          'basis': issuer.get('category_basis'), 'note': reason}
        figures['enterprise_value_excluding_operating_leases']['captive_finance'] = figures['enterprise_value']['captive_finance']
        if amount is not None and figures['enterprise_value'].get('value') is not None:
            figures['enterprise_value']['excluding_captive_finance_debt'] = figures['enterprise_value']['value'] - amount
        record['captive_finance'] = {'debt': amount, 'members': captive.get('members'), 'reason': reason}
        record['notes'].append(reason)
    if financial:
        for name in EV_FIGURES + FINANCIAL_CLAIMS:
            if name in figures:
                reading = figures[name].get('value')
                figures[name] = dict(figures[name], value=None, status='n.m.', reason=financial,
                                     **({'reported_value': reading} if reading is not None and name in FINANCIAL_CLAIMS else {}))
        record['notes'].append(financial + ' Price to book and price to tangible book are given instead.')
    record['figures'] = {name: figures[name] for name in FIGURES if name in figures}
    record['multiples'] = {}
    for name, (numerator, denominator, formula) in MULTIPLES.items():
        words = (numerator.replace('_', ' '), denominator.replace('_', ' '))
        if financial and name in EV_MULTIPLES:
            record['multiples'][name] = {'value': None, 'numerator': None, 'denominator': None, 'formula': formula,
                                         'status': 'n.m.', 'reason': financial}
            continue
        if denominator.startswith('operating_income') and (figures.get('operating_income') or {}).get('status') == 'n.m.':
            record['multiples'][name] = {'value': None, 'numerator': _number(value(numerator)), 'denominator': None,
                                         'formula': formula, 'status': 'n.m.',
                                         'reason': figures['operating_income']['reason']}
            continue
        record['multiples'][name] = multiple(value(numerator), value(denominator), formula, words)
        if (figures.get('market_value') or {}).get('status') == 'n.a.' and numerator in ('market_value', 'enterprise_value',
                                                                                         'enterprise_value_excluding_operating_leases'):
            record['multiples'][name]['reason'] = figures['market_value'].get('reason')
        if record.get('captive_finance') and name in EV_MULTIPLES and record['multiples'][name]['status'] == 'ok':
            # Kept for the reader, out of the medians: the multiple measures the captive finance arm too.
            record['multiples'][name] = dict(record['multiples'][name], status='n.m.', comparable=False,
                                             value_including_captive_finance=record['multiples'][name]['value'], value=None,
                                             reason=record['captive_finance']['reason'])
    record['history_agreement'] = history_agreement(record, payload, annual, valuation_date, cik, faces)
    if stale and role == 'peer':
        record.update(status='excluded', reason=(
            f'Latest fiscal year with a 10-K filed by the valuation date ends {end}, '
            f'{(_day(valuation_date) - _day(end)).days} days before it: more than {STALE_FISCAL_YEAR_DAYS} days, so its '
            'figures would be stale beside the peers\'. Figures are kept in the record; it is left out of the median.'))
    return record


def _latest_balance_date(gaap, anchor, as_of):
    dates = [row['end'] for row in _balance_rows_any(gaap, 'StockholdersEquity', as_of, 'USD')]
    later = max(dates) if dates else None
    return later if later and later > anchor else None


def _check_preferred(lines, gaap, day, as_of, cik, record):
    """Preferred stock is never zero by assumption where a preferred balance concept is tagged on the date."""
    if not day:
        return
    reading = preferred_reading(gaap, day, as_of=as_of, cik=cik)
    current = lines.get('preferred_stock')
    if reading is None:
        return
    if current is None or reading['value'] > float(current.get('value') or 0) + 0.5:
        lines['preferred_stock'] = dict(reading, basis='peer_reading')
        record['notes'].append(f'Preferred stock on {day} read as {reading["source"]["formula"].replace("peer reading: ", "")}'
                               + (f' ({_number(reading["value"])}), not the bridge\'s {_number(current.get("value"))}'
                                  if current is not None else '') + '.')


FACE_LINES = {'debt': ('debt', lambda face, day: _history.face_debt(face, day, leases=True)),
              'cash': ('cash and short-term investments', _history.face_cash),
              'preferred_stock': ('preferred stock', _history.face_preferred),
              'noncontrolling_interests': ('noncontrolling interests', _history.face_noncontrolling)}


def _face_guard(lines, face, day, gaap, as_of, cik, record, financial=None, preferred_dividends=None):
    """Debt, cash and preferred stock taken from and tied to the balance sheet the filing itself presents on ``day``.

    Each line's reading (the package bridge, the peer-reading rules, the later
    10-Q's concepts) is compared with the face statement's own lines: where they
    agree it is marked 'tied'; where they differ the face figure replaces it
    (Caterpillar's current maturities, tagged only by product line; Pfizer's
    short-term investments beside its cash), the reading kept as
    ``previous_reading``; where a face line cannot be read the figure is n.a. with
    the reason. Without face statements the readings stand, marked 'unavailable'.
    Returns the summary for the record.
    """
    if face is None:
        for key in FACE_LINES:
            if lines.get(key):
                lines[key]['face_check'] = {'status': 'unavailable'}
        return {'status': 'unavailable', 'date': day,
                'reason': 'No face balance sheet read for this date; the lines are company-facts readings.'}
    url = COMPANYFACTS.format(int(cik))
    summary = {'status': 'read', 'date': day, 'filing': face['accession'], 'form': face['form'],
               'statement': face['statements']['balance']['title'], 'lines': {}}
    for key, (label, reader) in FACE_LINES.items():
        line = lines.get(key)
        old = line.get('value') if line else None
        found = reader(face, day)
        if found['status'] != 'read':
            lines[key] = {'value': None, 'source': _computed(found['reason']), 'concepts': None, 'basis': 'face_statement',
                          'status': 'n.a.', 'reason': found['reason'], 'face_check': {'status': 'gap', 'reason': found['reason']}}
            summary['lines'][key] = 'gap'
            if not financial:
                record['notes'].append(f'{label.capitalize()} not available: {found["reason"]}')
            continue
        if key == 'preferred_stock' and found.get('liquidation_preference') is not None and \
                float(found.get('carrying_value') or 0) * 100 < float(found['value']) and not (preferred_dividends or 0) > 0:
            # As history: a preference a hundred times the carrying amount needs the year's preferred dividends to confirm
            # it (Bristol-Myers tags $50m for 2,953 shares of $2 convertible preferred worth $50 a share).
            found = dict(found, value=found.get('carrying_value') or 0, liquidation_preference=None, preference_refused=(
                f'A liquidation preference of {_number(found["value"]):,} is tagged, far above the carrying amount of '
                f'{_number(found.get("carrying_value") or 0):,}, with no preferred dividends in the year: not confirmed '
                'as the claim; the carrying amount stands.'))
        value = float(found['value'])
        tied = old is not None and abs(float(old) - value) <= max(1.0, .0005 * abs(value))
        status = 'tied' if tied else 'replaced' if old is not None else 'face_only'
        summary['lines'][key] = status
        check = {'status': status, 'filing': face['accession'], 'statement': summary['statement']}
        if found.get('jev_check'):
            check['jev_check'] = found['jev_check']
        extra = {}
        if key == 'debt':
            captive = _history.captive_finance_debt(found)
            if captive:
                extra['captive_finance_debt'] = captive
        if key == 'preferred_stock' and value and found.get('liquidation_preference') is None:
            extra['claim_note'] = ('Carried at its carrying amount; no liquidation preference is tagged, so the claim ahead '
                                   'of common equity may differ.')
        for name in ('zero_basis', 'not_added', 'preference_refused'):
            if found.get(name):
                extra[name] = found[name]
        if tied:
            lines[key]['face_check'] = check
            lines[key].update(extra)
            continue
        facts = [dict({'kind': 'sec_filing', 'concept': item['concept'], 'value': item['value'], 'accession': face['accession'],
                       'form': face['form'], 'filed': face['filed'], 'instant': day,
                       'filing_index': _filing_index(cik, face['accession'])},
                      **({'members': item['members']} if item.get('members') else {}),
                      **({'within_another_line': True} if item.get('within_another_line') else {}),
                      **({'subtracted': True} if item.get('subtracted') else {})) for item in found['lines']]
        formula = (f'face balance sheet ({summary["statement"]}, {face["form"]} {face["accession"]}): ' +
                   (' + '.join(item['concept'] for item in found['lines']) or f'no {label} line'))
        if found.get('basis'):
            formula += '; ' + found['basis']
        if old is not None:
            check.update(previous_reading=_number(old), previous_basis=line.get('basis'))
        lines[key] = {'value': value, 'source': _computed(formula, facts), 'concepts': [item['concept'] for item in found['lines']],
                      'basis': 'face_statement', 'face_check': check, **extra}
        if old is not None and not financial:
            record['notes'].append(f'{label.capitalize()} on {day}: the balance sheet presents {_number(value):,}'
                                   f' ({", ".join(item["concept"] for item in found["lines"]) or "no line"}); the '
                                   f'{(line or {}).get("basis") or "earlier"} reading of {_number(old):,} is replaced.')
    return summary


def _temporary_claims(figures, faces, lines, day, cik, record):
    """Claims the balance sheet presents between its total liabilities and its equity that the debt, preferred stock
    and noncontrolling interest lines do not already hold (history.face_temporary_claims): added to the enterprise value
    as their own figure, never left out unseen. Without a face balance sheet on the date the figure is n.a."""
    face = _face_on(faces or {}, day) if day else None
    if face is None:
        figures['temporary_equity_claims'] = _figure(None, 'USD', _computed('no face balance sheet read on the date'),
                                                     as_of=day, status='n.a.', reason=(
                                                         'No face balance sheet is read on the date: claims presented '
                                                         'between liabilities and equity are not checked.'))
        return
    counted = {name for key in ('debt', 'preferred_stock', 'noncontrolling_interests')
               for concept in ((lines.get(key) or {}).get('concepts') or ()) if isinstance(concept, str)
               for name in (concept.lstrip('?'), 'us-gaap:' + concept.lstrip('?').split(':')[-1])}
    found = _history.face_temporary_claims(face, day, counted)
    if found['status'] != 'read':
        figures['temporary_equity_claims'] = _figure(0, 'USD', _computed(found['reason']), as_of=day,
                                                     zero_basis=found['reason'])
        return
    facts = [{'kind': 'sec_filing', 'concept': item['concept'], 'value': item['value'], 'accession': face['accession'],
              'form': face['form'], 'filed': face['filed'], 'instant': day, 'label': item['text'],
              'filing_index': _filing_index(cik, face['accession'])} for item in found['lines']]
    if not found['lines']:
        figures['temporary_equity_claims'] = _figure(0, 'USD', _computed(
            'no other line between total liabilities and equity on the balance sheet'), as_of=day,
            zero_basis='The balance sheet presents no other line with a value between its total liabilities and its equity.')
        return
    figures['temporary_equity_claims'] = _figure(found['value'], 'USD', _computed(
        'face balance sheet lines between total liabilities and equity not read as debt, preferred stock or '
        'noncontrolling interests: ' + ' + '.join(item['concept'] for item in found['lines']), facts), as_of=day)
    record['notes'].append('Claims presented between total liabilities and equity, ' + ', '.join(
        f'{item["text"] or item["concept"]} {_number(item["value"]):,}' for item in found['lines']) +
        ', are added to the enterprise value as other temporary equity claims.')


def _check_preferred_claim(figures, gaap, day, as_of, cik, record, faces=None):
    """Preferred stock is a claim at least as large as a year's preferred dividends; par value alone is refused.

    MetLife carries its preferred at $0.01 par ($2,905m liquidation preference;
    $194m of 2025 preferred dividends); Boeing its mandatory convertible at $6m
    ($5,750m preference, $345m dividends). Where the balance is below the year's
    dividends, the liquidation preference tagged on the date is used; with none,
    preferred stock, and the enterprise value and book multiples built on it, are n.a.
    """
    preferred = figures.get('preferred_stock') or {}
    dividends = (figures.get('preferred_dividends') or {}).get('value')
    value = preferred.get('value')
    face = _face_on(faces or {}, day) if day else None
    shares_out = _history._preferred_shares({face['accession']: face}, gaap, day, as_of) if face is not None else None
    # Par where it is below the year's dividends, or nil while preferred shares are outstanding (AT&T's series, PNC's).
    below = bool(dividends) and dividends > 0 and value is not None and value < dividends
    if not below:
        return
    row = _balance(gaap, 'PreferredStockLiquidationPreferenceValue', day, as_of) if day else None
    if row is None and face is not None:
        # The filing's own instance: the preference undimensioned or by class, or shares by class times the preference
        # per share of each class (history._instance_preference); else the latest other filing read within fifteen months
        # (the 10-K beside a 10-Q that leaves it untagged), on the same preferred shares where both tag them.
        amount, how = _history._instance_preference(face, day)
        if not amount:
            for other in sorted((item for item in (faces or {}).values() if item is not face and item.get('status') == 'read'
                                 and item.get('report_date') and item['report_date'] <= day and
                                 (_day(day) - _day(item['report_date'])).days <= STALE_FISCAL_YEAR_DAYS),
                                key=lambda item: item['report_date'], reverse=True):
                theirs = _history._preferred_shares({other['accession']: other}, gaap, other['report_date'], as_of)
                if shares_out is not None and theirs is not None and Decimal(str(theirs)) != Decimal(str(shares_out)):
                    continue
                amount, how = _history._instance_preference(other, other['report_date'])
                if amount:
                    how = f'{how}, tagged on {other["report_date"]} in {other.get("form")} {other["accession"]}'
                    break
        if amount:
            figures['preferred_stock'] = _figure(_number(amount), 'USD', _computed(
                f'liquidation preference on {day}, {how}: the claim ahead of common equity; the carrying amount '
                f'({_number(value):,}) is par value', [{'kind': 'sec_filing', 'accession': face['accession'],
                                                        'form': face.get('form'), 'instant': day,
                                                        'filing_index': _filing_index(cik, face['accession'])}]),
                as_of=day, basis='liquidation_preference', previous_reading=_number(value))
            record['notes'].append(f'Preferred stock on {day}: the liquidation preference of {_number(amount):,} ({how}) is used.')
            return
    carried = None
    if row is None and day:
        # A quarterly report that leaves the preference untagged: the latest one within fifteen months, stated.
        earlier = [item for item in _balance_rows_any(gaap, 'PreferredStockLiquidationPreferenceValue', as_of)
                   if item['end'] <= day and (_day(day) - _day(item['end'])).days <= STALE_FISCAL_YEAR_DAYS]
        if earlier:
            row = max(earlier, key=lambda item: (item['end'], item['filed']))
            carried = row['end']
    if row is not None and row['val'] > value:
        figures['preferred_stock'] = _figure(row['val'], 'USD', _computed(
            'us-gaap:PreferredStockLiquidationPreferenceValue: the claim ahead of common equity; the carrying amount '
            f'({_number(value):,}) is par value', [_fact(row, 'PreferredStockLiquidationPreferenceValue', cik,
                                                      COMPANYFACTS.format(int(cik)), 'USD')]),
            as_of=day, basis='liquidation_preference', previous_reading=_number(value))
        if carried:
            figures['preferred_stock']['carried_from'] = carried
        record['notes'].append(f'Preferred stock on {day}: the liquidation preference of {_number(row["val"]):,}'
                               + (f' (tagged on {carried}, the latest date it is)' if carried else '') +
                               f' is used; the carrying amount of {_number(value):,} is par value, below the year\'s '
                               f'preferred dividends of {_number(dividends):,}.')
        return
    reason = (f'Preferred stock is carried at {_number(value):,} on {day}, ' +
              f'below the year\'s preferred dividends of {_number(dividends):,}' +
              ': that is par value, not the claim, and no liquidation preference is tagged on the date (nor a preference '
              'per share in dollars for every class with shares).')
    figures['preferred_stock'] = dict(preferred, value=None, status='n.a.', reason=reason, previous_reading=_number(value))
    record['notes'].append(reason + ' Enterprise value and book multiples are not given.')


def _face_class_shares(faces, gaap, basis, sheet_date, cik, record):
    """(count, source, date, basis) from the cover count a filing tags only by class of stock, or None.

    Hyatt's and Comcast's covers give each class's count and companyfacts carries
    none; the classes are added where each class earns the same per share (one
    figure, or equal figures by class) and the sum ties to the latest weighted
    diluted shares (history._class_count's rule). On the latest basis the latest
    filing's cover; on the fiscal-year basis the 10-K's.
    """
    candidates = [face for face in faces.values() if face.get('status') == 'read' and
                  (basis == 'latest' or face.get('form') in DOMESTIC_ANNUAL)]
    for face in sorted(candidates, key=lambda item: item.get('filed') or '', reverse=True):
        by_class, when = {}, None
        for (concept, period), cells in face['_index'].dimensioned.items():
            if concept != 'dei:EntityCommonStockSharesOutstanding' or period[0] is not None:
                continue
            for dims, (value, unit) in cells.items():
                if len(dims) == 1 and re.search(r'ClassOfStock', next(iter(dims))[0]) and unit == 'shares':
                    if when is None or period[1] >= when:
                        if period[1] != when:
                            by_class = {}
                        when = period[1]
                        by_class[next(iter(dims))[1]] = value
        if not by_class:
            continue
        eps = _history.class_earnings_per_share(face, face.get('report_date') or sheet_date)
        if len({round(float(value), 2) for value in eps.values()}) > 1:
            record['notes'].append('The cover gives shares only by class, and the classes earn different amounts per share; '
                                   'they are not added into one count.')
            return None
        total = float(sum(by_class.values()))
        reference = _diluted_reference(gaap, face.get('filed') or sheet_date)
        miss = _history.share_tie(total, {'weighted_diluted': {'value': reference['count'], 'accession': reference['filed']}}
                                  if reference else {})
        if miss or not reference:
            record['notes'].append('The cover gives shares only by class; their sum ' + (miss or 'cannot be checked') + '.')
            return None
        facts = [{'kind': 'sec_filing', 'concept': 'dei:EntityCommonStockSharesOutstanding', 'member': member,
                  'value': _number(value), 'accession': face['accession'], 'form': face.get('form'), 'filed': face.get('filed'),
                  'instant': when, 'filing_index': _filing_index(cik, face['accession'])} for member, value in sorted(by_class.items())]
        record['notes'].append(f'Shares outstanding are the cover count of {face.get("form")} {face["accession"]} by class '
                               f'({", ".join(_history._local(member) for member in sorted(by_class))}), added: each class '
                               'earns the same per share.')
        return (total, _computed('cover count by class of stock, added (one share each: equal earnings per share)', facts),
                when, 'cover count by class (latest filing)' if basis == 'latest' else 'annual-report cover count by class')
    return None


def _check_shares(shares, gaap, payload, as_of, faces, cik, record):
    """A balance-sheet share count that repeats issued shares is replaced by issued less treasury (history.outstanding_shares)."""
    count, source, day, basis = shares
    if not isinstance(source, dict) or source.get('concept') != 'us-gaap:CommonStockSharesOutstanding' or not day:
        return shares
    dei = (payload.get('facts') or {}).get('dei') or {}
    references = _history._share_references(gaap, dei, day, as_of)
    counted = _history.outstanding_shares(gaap, day, as_of, _face_on(faces, day), references)
    if not counted or counted.get('value') is None or abs(float(counted['value']) - float(count)) <= .5:
        if counted and counted.get('status') == 'gap':
            record['notes'].append('Share count: ' + counted['reason'])
        return shares
    record['notes'].append(f'Share count on {day}: {counted["basis"]} {_number(counted["value"]):,} is used, not the tagged '
                           f'{_number(count):,}.')
    return (counted['value'], _computed('shares outstanding: ' + counted['basis'],
                                        [dict(part, kind='sec_companyfacts', instant=day) for part in counted['parts'].values()]),
            day, basis + '; issued less treasury')


INTANGIBLES = (('IntangibleAssetsNetExcludingGoodwill',),
               ('FiniteLivedIntangibleAssetsNet', 'IndefiniteLivedIntangibleAssetsExcludingGoodwill'),
               ('FiniteLivedIntangibleAssetsNet',), ('OtherIntangibleAssetsNet',))


def _equity_figures(figures, gaap, sheet_date, fiscal_date, as_of, cik, url, record):
    """Common equity, goodwill, other intangibles and tangible common equity on the balance-sheet date."""
    def read(concepts, day):
        found = [(name, _balance(gaap, name, day, as_of)) for name in concepts]
        return found if all(row is not None for _, row in found) else None
    def at(concept_groups):
        for day in dict.fromkeys(date for date in (sheet_date, fiscal_date) if date):
            for group in concept_groups:
                found = read(group, day)
                if found:
                    return day, found
        return None, None
    equity_day, equity = at((('StockholdersEquity',),))
    if not equity:
        # Equity tagged only including noncontrolling interests (Broadcom's February 2024 10-Q): less those interests.
        total_day, total = at((('StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest',),))
        nci = (figures.get('noncontrolling_interests') or {}).get('value')
        if total and nci is not None:
            equity_day, equity = total_day, [(name, dict(row, val=row['val'] - nci)) for name, row in total]
    goodwill_day, goodwill = at((('Goodwill',),))
    intangible_day, intangibles = at(INTANGIBLES)
    preferred = (figures.get('preferred_stock') or {}).get('value')
    refused = (figures.get('preferred_stock') or {}).get('status') == 'n.a.'
    def facts(found):
        return [_fact(row, name, cik, url, 'USD') for name, row in found or []]
    common = equity[0][1]['val'] - (preferred or 0) if equity and not refused else None
    figures['common_equity'] = _figure(common, 'USD', _computed(
        ('us-gaap:StockholdersEquity' if equity and equity[0][0] == 'StockholdersEquity' else
         'us-gaap:StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest - noncontrolling interests') +
        ' - preferred stock', facts(equity)), as_of=equity_day)
    figures['goodwill'] = _figure(goodwill[0][1]['val'] if goodwill else (0 if equity else None), 'USD', _computed(
        'us-gaap:Goodwill' if goodwill else 'no goodwill tagged; zero', facts(goodwill)), as_of=goodwill_day or equity_day)
    other = sum(row['val'] for _, row in intangibles) if intangibles else 0
    figures['intangible_assets'] = _figure(other if equity else None, 'USD', _computed(
        ' + '.join('us-gaap:' + name for name, _ in intangibles) + ' (mortgage servicing rights are not deducted)'
        if intangibles else 'no other intangible assets tagged; zero', facts(intangibles)), as_of=intangible_day or equity_day)
    tangible = common - figures['goodwill']['value'] - other if common is not None else None
    figures['tangible_common_equity'] = _figure(tangible, 'USD', _computed(
        'common equity - goodwill - other intangible assets, before the deferred tax liabilities issuers net in their '
        'own tangible book value'), as_of=equity_day)
    carried = [label for label, when in (('goodwill', goodwill_day), ('other intangibles', intangible_day))
               if when and equity_day and when != equity_day]
    if carried:
        record['notes'].append(f'Tangible book: {", ".join(carried)} not tagged on {equity_day}; the {fiscal_date} '
                               'amount is used.')


def _count_basis_day(shares):
    """The date a share count's split basis is set: its filing date, or a cover count's own date.

    A balance-sheet count in statements issued after a split is restated for it
    (SAB Topic 4C); a cover-page count is the number outstanding on its own date.
    """
    source = shares[1] if isinstance(shares[1], dict) else {}
    if str(source.get('concept', '')).startswith('dei:'):
        return shares[2]
    return source.get('filed') or shares[2]


OP_UNITS = re.compile(r'^LimitedPartnersCapitalAccountUnitsOutstanding$|OperatingPartnership\w*Units\w*Outstanding|'
                      r'^NoncontrollingInterest\w*Units\w*Outstanding$|^LimitedPartner\w*UnitsOutstanding$')


def _op_units(face, day):
    """(units, concept, member) of operating-partnership units held by limited partners on ``day``, or None: the count the
    REIT's filing tags (Simon: us-gaap:LimitedPartnersCapitalAccountUnitsOutstanding on its operating partnership's
    legal-entity member, 55,755,703 at 2026-09-30)."""
    index = (face or {}).get('_index')
    if index is None:
        return None
    for (concept, period), item in index.plain.items():
        if period == (None, day) and item[1] == 'shares' and OP_UNITS.search(_history._local(concept)) and item[0] > 0:
            return item[0], concept, None
    for (concept, period), cells in index.dimensioned.items():
        if period != (None, day) or not OP_UNITS.search(_history._local(concept)):
            continue
        for dims, (value, unit) in cells.items():
            if unit == 'shares' and value > 0 and len(dims) == 1 and next(iter(dims))[0].endswith('LegalEntityAxis'):
                return value, concept, next(iter(dims))[1]
    return None


def _operating_partnership_units(figures, faces, gaap, sheet_date, as_of, cik, record):
    """A REIT's operating-partnership units held by limited partners, valued at the share price in noncontrolling interests.

    The units exchange for common shares one for one (an UPREIT), so their claim on the company is the share price, not
    their book value: Simon's 55,755,703 units are worth about 13,118m at $235.27 against 1,055m of noncontrolling
    interests at book. Where no unit count is tagged the book value stands, and the figure says so."""
    if (record.get('issuer_kind') or {}).get('category') != 'reit':
        return
    nci = figures.get('noncontrolling_interests') or {}
    price = (figures.get('price') or {}).get('value')
    face = _face_on(faces, sheet_date) if sheet_date else None
    found = _op_units(face, sheet_date) if face is not None else None
    if not found:
        if nci.get('value'):
            nci['units_basis'] = ('Book value: the filing tags no count of operating-partnership units held by limited '
                                  'partners, so they are not valued at the share price.')
        return
    units, concept, member = found
    if not price:
        nci['units_basis'] = (f'{_number(units):,} operating-partnership units are tagged ({concept}), but no price is read: '
                              'noncontrolling interests stay at book.')
        return
    value = float(units) * float(price)
    figures['noncontrolling_interests'] = dict(nci, value=value, book_value=nci.get('value'), units=_number(units),
                                               source=_computed('operating-partnership units held by limited partners x the '
                                                                'share price (one-for-one exchange)', [
                                                   {'kind': 'sec_filing', 'concept': concept, 'member': member,
                                                    'value': _number(units), 'accession': face['accession'],
                                                    'form': face.get('form'), 'instant': sheet_date,
                                                    'filing_index': _filing_index(cik, face['accession'])}]),
                                               units_basis=('Units valued at the share price: they exchange for common shares '
                                                            'one for one. Other noncontrolling interests in the book figure '
                                                            f'({_number(nci.get("value")) if nci.get("value") is not None else "n.a."}) '
                                                            'are not presented apart and are not added.'))
    record['notes'].append(f'Noncontrolling interests: {_number(units):,} operating-partnership units at the share price, '
                           f'{value:,.0f}, in place of the book value of {nci.get("value")}.')


def _latest_cover(faces, as_of):
    """(count, date, face) of the latest cover count in the filings read (classes of common stock summed), or None."""
    best = None
    for face in faces.values():
        if face.get('status') != 'read' or not face.get('report_date'):
            continue
        found = _history._face_cover_reference({face['accession']: face}, face['report_date'])
        if found and found['date'] <= as_of and (best is None or found['date'] > best[1]):
            best = (found['value'], found['date'], face, found['concept'])
    return best


def _dated_share_count(shares, faces, gaap, payload, sheet_date, fiscal_end, as_of, cik, record, basis='latest'):
    """The count market value uses, never dated before the latest fiscal year end.

    A count dated before it (Brown-Forman's 472,669,000 of 2025-04-30 beside its fiscal 2026 year) is refused and
    replaced by the latest cover count of the filings read (classes of common stock summed: Brown-Forman tags its cover
    by class from fiscal 2026), else the balance sheet's own count on its date (history.outstanding_shares, classes
    included); with neither, the count is a stated gap. The count's date is stated on the figure."""
    secondary = bool(shares) and str(shares[3]).startswith('secondary')
    if shares and shares[2] and fiscal_end and shares[2] >= fiscal_end and not secondary:
        return shares
    stale = shares[2] if shares and not secondary else None
    cover = _latest_cover(faces, as_of) if basis == 'latest' else None
    if cover and cover[1] >= (fiscal_end or ''):
        count, when, face, concept = cover
        replacement = (float(count), _computed('cover count of the latest filing read' + (' (classes of common stock summed)'
                                                                                         if 'classes' in concept else ''),
                                               [{'kind': 'sec_filing', 'concept': 'dei:EntityCommonStockSharesOutstanding',
                                                 'value': _number(count), 'accession': face['accession'], 'form': face.get('form'),
                                                 'instant': when, 'filing_index': _filing_index(cik, face['accession'])}]),
                       when, 'latest cover count')
    else:
        face = _face_on(faces, sheet_date) if sheet_date else None
        counted = None
        if face is not None and sheet_date and sheet_date >= (fiscal_end or ''):
            dei = (payload.get('facts') or {}).get('dei') or {}
            references = _history._share_references(gaap, dei, sheet_date, as_of, faces)
            counted = _history.outstanding_shares(gaap, sheet_date, as_of, face, references)
        if counted and counted.get('value'):
            replacement = (float(counted['value']), _computed('shares outstanding on the balance sheet: ' + counted['basis'],
                                                              [dict(part, kind='sec_filing', instant=sheet_date)
                                                               for part in counted['parts'].values()]),
                           sheet_date, 'balance-sheet count (history.outstanding_shares)')
        else:
            replacement = None
    if replacement and 'classes' in str((replacement[1] or {}).get('formula')):
        record['notes'].append('The cover gives the count by class of common stock; every class is valued at the close of the '
                               'symbol priced here, so a class that trades at another price (or not at all) is valued at this one.')
    if shares and stale:
        record['notes'].append(f'The share count of {_number(shares[0]):,} is dated {stale}, before the latest fiscal year end '
                               f'{fiscal_end}: not used.' + (f' The {replacement[3]} of {replacement[2]} is used.' if replacement
                                                             else ' No count dated on or after the year end is read: market '
                                                                  'value is not given.'))
    if secondary and replacement:
        record['notes'].append(f'The SEC cover gives the count ({replacement[3]}, {replacement[2]}): it is used in place of '
                               'the secondary source.')
    return replacement if (replacement or (shares and stale)) else shares


def _market_value(record, figures, shares, sheet_date, ticker, valuation_date, gaap, fetch_json, now):
    """Price and share count on the valuation date's split basis, and the market value (rules['split_basis'])."""
    today = datetime.fromtimestamp(time.time() if now is None else now, timezone.utc).date()
    basis_day = _count_basis_day(shares) if shares else sheet_date
    reference = _diluted_reference(gaap, valuation_date)
    since = min(day for day in (basis_day, reference['filed'] if reference else None) if day) if basis_day else None
    chart_link = chart_url(ticker, valuation_date, since=since, through=today.isoformat())
    price, price_reason, chart = None, None, None
    try:
        chart = fetch_json(chart_link)
        price, price_reason = closing_price(chart, ticker, valuation_date, now=now)
    except (RuntimeError, OSError, ValueError, TypeError) as error:
        price_reason = f'Yahoo chart unavailable: {str(error)[:160]}'
    count, count_source = (shares[0], shares[1]) if shares else (None, _computed('no reported share count on the date'))
    if price and count and basis_day:
        events = splits(chart, basis_day, valuation_date)
        if events:
            factor = math.prod(ratio for _, ratio in events)
            count_source = _computed(f'reported count x {factor:g} for stock splits after its basis date ({basis_day}): ' +
                                     ', '.join(f'{ratio:g}-for-1 on {when}' for when, ratio in events),
                                     [shares[1], {'kind': 'yahoo_chart', 'url': chart_link, 'events': events}])
            count = count * factor
            record['notes'].append(f'Share count adjusted x{factor:g} for splits after {basis_day}, to the valuation '
                                   'date\'s basis.')
    unexplained = None
    if price and count and shares:
        count, count_source = _basic_check(count, count_source, shares, gaap, valuation_date, chart, today, record)
        unexplained = record.pop('_unexplained_share_gap', None)
    figures['shares_outstanding'] = _figure(count, 'shares', count_source, as_of=shares[2] if shares else None,
                                            basis=shares[3] if shares else None)
    if count and shares and _history._trailing_zeros(shares[0]) >= 5:
        record['notes'].append(f'The share count ({_number(shares[0]):,}) is stated to the nearest '
                               f'{10 ** _history._trailing_zeros(shares[0]):,} shares; market value is precise to about '
                               f'{10 ** _history._trailing_zeros(shares[0]) / 2 / shares[0]:.2%}.')
    refused = None
    if price:
        later = splits(chart, valuation_date, today.isoformat())
        factor = math.prod(ratio for _, ratio in later) if later else 1.0
        value = round(price['raw_close'] * factor, price['rounded_to_decimals']) if later else price['value']
        source = {'kind': 'yahoo_chart', 'url': chart_link, 'retrieved_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                  'close_date': price['close_date'], 'timestamp': price['timestamp'],
                  'field': 'chart.result[0].indicators.quote[0].close', 'rounded_to_decimals': price['rounded_to_decimals']}
        if later:
            source.update(yahoo_close=price['value'], splits_after_valuation_date=later, close_multiplied_by=factor,
                          basis=f"Yahoo's close is restated for later splits; x{factor:g} puts it on the "
                                f"{valuation_date} basis")
            record['notes'].append(f'Yahoo\'s close of {price["value"]} is on the basis after the '
                                   f'{", ".join(f"{ratio:g}-for-1 split on {when}" for when, ratio in later)}; '
                                   f'x{factor:g} gives {value} on the valuation date\'s basis.')
        figures['price'] = _figure(value, 'USD/share', source, as_of=price['close_date'])
        if price['close_date'] != valuation_date:
            record['notes'].append(f'No session closed on {valuation_date}; the close of {price["close_date"]} is used.')
        if count and reference:
            # The reference on the valuation date's basis too: splits after its own filing.
            reference_factor = math.prod(ratio_ for _, ratio_ in splits(chart, reference['filed'], valuation_date)) or 1.0
            ratio = count / (reference['count'] * reference_factor)
            known = [ratio_ for _, ratio_ in splits(chart, '1900-01-01', today.isoformat())]
            near = [r for r in known if abs(ratio / r - 1) <= SPLIT_BASIS_TOLERANCE or abs(ratio * r - 1) <= SPLIT_BASIS_TOLERANCE]
            if not near and abs(ratio - 1) > SHARE_CHANGE_NOTE and _history.simple_ratio(ratio):
                # A whole split ratio the chart does not list (a consolidation at a separation): the same refusal.
                near = [_history.simple_ratio(ratio)]
            if near and abs(ratio - 1) > SHARE_CHANGE_NOTE:
                refused = (f'The share count ({_number(count)}) is {ratio:.3g} times the latest diluted share count '
                           f'({_number(reference["count"])}, filed {reference["filed"]}, on the valuation date\'s basis), a '
                           'stock-split ratio: the count and the price are on different split bases, so no market value '
                           'is given.')
            elif abs(ratio - 1) > SHARE_CHANGE_NOTE:
                record['notes'].append(f'The share count is {ratio:.3g} times the latest diluted share count; check '
                                       'for an issue or buyback between them.')
    else:
        figures['price'] = _figure(None, 'USD/share', _computed(price_reason or 'no price'))
        record['notes'].append(price_reason or 'No price.')
    price_value, count_value = figures['price']['value'], figures['shares_outstanding']['value']
    refused = refused or unexplained
    if refused:
        figures['market_value'] = _figure(None, 'USD', _computed('price x shares outstanding'), status='n.a.', reason=refused)
        record['notes'].append(refused)
    else:
        market = price_value * count_value if price_value and count_value else None
        figures['market_value'] = _figure(market, 'USD', _computed('price x shares outstanding (one split basis, the '
                                                                   'valuation date\'s)'))


# Shares outstanding more than this from the latest quarter's basic weighted shares are checked for shares held in an
# employee benefit trust, which are outstanding but excluded from earnings per share (Lilly's 50.0m).
BASIC_SHARE_CHECK = .03
TRUST_SHARE_MATCH = .02


def _basic_check(count, source, shares, gaap, as_of, chart, today, record):
    """(count, source) with trust shares taken out where they explain a gap to the latest basic weighted shares."""
    basic = None
    for row in (((gaap.get('WeightedAverageNumberOfSharesOutstandingBasic') or {}).get('units') or {}).get('shares') or []):
        if (isinstance(row, dict) and row.get('start') and _day(row.get('end')) and _day(row.get('filed')) and
                row['filed'] <= as_of and _finite(row.get('val')) and row['val'] > 0 and row['end'] <= str(shares[2]) and
                (_day(row['end']) - _day(row['start'])).days <= 100):
            if basic is None or (row['end'], row['filed']) > (basic['end'], basic['filed']):
                basic = row
    if basic is None:
        return count, source
    factor = math.prod(ratio for _, ratio in splits(chart, basic['filed'], as_of)) or 1.0
    reference = basic['val'] * factor
    gap = count / reference - 1
    if abs(gap) <= BASIC_SHARE_CHECK:
        return count, source
    trust = None
    for row in (((gaap.get('CommonStockSharesHeldInEmployeeTrustShares') or {}).get('units') or {}).get('shares') or []):
        if (isinstance(row, dict) and 'start' not in row and _day(row.get('end')) and _day(row.get('filed')) and
                row['filed'] <= as_of and row['end'] <= str(shares[2]) and _finite(row.get('val'))):
            if trust is None or (row['end'], row['filed']) > (trust['end'], trust['filed']):
                trust = row
    if trust is not None and trust['val'] > 0 and (_day(str(shares[2])) - _day(trust['end'])).days <= STALE_FISCAL_YEAR_DAYS:
        net = count - trust['val'] * factor
        if abs(net / reference - 1) <= TRUST_SHARE_MATCH:
            record['notes'].append(
                f'The share count ({_number(count):,}) includes {_number(trust["val"] * factor):,} shares held in an employee '
                f'benefit trust (us-gaap:CommonStockSharesHeldInEmployeeTrustShares, {trust["end"]}), which earnings per share '
                f'leave out; {_number(net):,} is used, against {_number(reference):,} basic weighted shares for the quarter to '
                f'{basic["end"]}.')
            return net, _computed('shares outstanding less shares held in the employee benefit trust',
                                  [source, _fact(trust, 'us-gaap:CommonStockSharesHeldInEmployeeTrustShares', None, None),
                                   _fact(basic, 'us-gaap:WeightedAverageNumberOfSharesOutstandingBasic', None, None)])
    record['notes'].append(f'The share count ({_number(count):,}) is {gap:+.1%} from the basic weighted shares of the quarter to '
                           f'{basic["end"]} ({_number(reference):,}); no trust or treasury share line explains it.')
    if abs(gap) > _history.SHARE_TIE_TOLERANCE:
        # Tesla's cover count is 22% above the quarter's basic shares: unvested restricted award shares, outstanding in
        # law but not in earnings per share. A count that far from every reference is not a basis for market value.
        record['_unexplained_share_gap'] = (
            f'The share count ({_number(count):,}) is {gap:+.1%} from the basic weighted shares of the quarter to {basic["end"]} '
            f'({_number(reference):,}), more than {_history.SHARE_TIE_TOLERANCE:.0%}, and nothing in the filing explains '
            'the difference (unvested or newly issued shares may be in it): no market value is given.')
    return count, source


def _diluted_reference(gaap, as_of):
    """The latest weighted diluted share count filed by ``as_of`` (any report), with its filing date, or None."""
    best = None
    for row in (((gaap.get('WeightedAverageNumberOfDilutedSharesOutstanding') or {}).get('units') or {}).get('shares') or []):
        if (isinstance(row, dict) and row.get('start') and _day(row.get('end')) and _day(row.get('filed')) and
                row['filed'] <= as_of and _finite(row.get('val')) and row['val'] > 0):
            if best is None or (row['end'], row['filed']) > (best['end'], best['filed']):
                best = row
    return {'count': best['val'], 'filed': best['filed'], 'end': best['end']} if best else None


def history_agreement(record, payload, annual, as_of, cik, faces=None):
    """The record's revenue, operating income, net income and share count against history.py's on the same payload.

    history.collect_history labels each fiscal year with its own calendar; each
    row here is matched to it by fiscal-year end. The figures come from the same
    readings, so a difference means a different period or basis, and its reason is
    recorded.
    """
    gaap = ((payload or {}).get('facts') or {}).get('us-gaap') or {}
    calendar, _ = _history.fiscal_calendar(gaap, as_of)
    own = _history.annual_record(payload, cik=cik, calendar=calendar, as_of=as_of, issuer=record.get('issuer_kind'),
                                 faces=faces)
    by_end = {entry['end']: entry for entry in calendar}
    compared, differences = 0, []
    for row in record['history']['rows']:
        if row.get('status') != 'reported':
            continue
        entry = by_end.get(row['fiscal_year_end'])
        if entry is None:
            # Two annual periods under one label (Keurig Dr Pepper: Dr Pepper Snapple's calendar 2017
            # and Keurig's year to September 2017, the accounting acquirer's): history.py keeps one.
            year = _history._nominal_year(row['fiscal_year_end'])
            other = next((item for item in calendar if _history._nominal_year(item['end']) == year), None)
            differences.append({'fiscal_year_end': row['fiscal_year_end'], 'line': 'all', 'explained': other is not None,
                                'reason': (f'history.py\'s fiscal {other["fiscal_year"]} is the period {other["start"]} to '
                                           f'{other["end"]}, another annual period the record holds for that year; this '
                                           f'row is the period {row["fiscal_year_start"]} to {row["fiscal_year_end"]}'
                                           if other else 'history.py has no fiscal year ending on this date')})
            continue
        year = str(entry['fiscal_year'])
        for name in ('revenue', 'operating_income', 'net_income', 'capital_expenditure'):
            mine, theirs = row.get(name), own['lines'][name]['values'].get(year)
            compared += 1
            if mine is None and theirs is None or (mine is not None and theirs is not None and abs(mine - theirs) <= .5):
                continue
            reason = ('history.py\'s fiscal year runs from ' + entry['start'] + ', this period from ' + row['fiscal_year_start']
                      if entry['start'] != row['fiscal_year_start'] else 'the readings differ')
            differences.append({'fiscal_year_end': row['fiscal_year_end'], 'fiscal_year': entry['fiscal_year'], 'line': name,
                                'peers': mine, 'history': theirs, 'reason': reason})
    figures = record.get('figures') or {}
    latest = record['history']['rows'][-1]
    entry = by_end.get(latest.get('fiscal_year_end'))
    if entry:
        year = str(entry['fiscal_year'])
        common = own['lines']['net_income_to_common']['values'].get(year)
        compared += 1
        mine = (figures.get('net_income') or {}).get('value')
        if mine != common and not (common is not None and mine is not None and abs(mine - common) <= .5):
            preferred_untagged = common is None and own['lines']['net_income']['values'].get(year) is not None and \
                own['lines']['preferred_stock']['values'].get(year)
            differences.append({'fiscal_year_end': latest['fiscal_year_end'], 'line': 'net_income (P/E numerator)',
                                'peers': mine, 'history': common, 'explained': bool(preferred_untagged),
                                'reason': ('preferred stock is outstanding at the year end and no preferred dividend is '
                                           'tagged: the P/E numerator is net income before any preferred dividends, and '
                                           'history.py leaves net income to common blank' if preferred_untagged else
                                           'the P/E numerator and history.py\'s net_income_to_common differ')})
    shares = figures.get('shares_outstanding') or {}
    sheet = record.get('balance_sheet') or {}
    share_check = {'peers': shares.get('value'), 'peers_date': sheet.get('shares_date')}
    entry = by_end.get(sheet.get('shares_date'))
    if entry and str(entry['fiscal_year']) in own['lines']['shares_outstanding']['values']:
        year = str(entry['fiscal_year'])
        theirs = own['lines']['shares_outstanding']['values'][year]
        adjusted = own['lines']['shares_outstanding'].get('values_split_adjusted', {}).get(year)
        share_check.update(history=theirs, history_split_adjusted=adjusted)
        compared += 1
        def same_count(a, b):
            # Within the coarser count's rounding: a cover count of 465,287,332 is history's 465,300,000.
            if a is None or b is None:
                return False
            return abs(a - b) < 10 ** max(_history._trailing_zeros(round(a)), _history._trailing_zeros(round(b)))
        if not any(same_count(shares.get('value'), other) for other in (theirs, adjusted)):
            share_check['reason'] = ('the count is put on the valuation date\'s split basis' if 'stock splits' in str(
                (shares.get('source') or {}).get('formula')) else 'the counts differ')
            if share_check['reason'] == 'the counts differ':
                differences.append(dict(share_check, line='shares_outstanding', fiscal_year_end=sheet.get('shares_date')))
    else:
        share_check['reason'] = ('history.py carries the balance-sheet count at each fiscal year end; this count is dated '
                                 f'{sheet.get("shares_date")} ({sheet.get("shares_basis")}), so the two are not on one '
                                 'date and are not compared')
    return {'compared': compared, 'agree': compared - len([item for item in differences if item['line'] != 'all']),
            'differences': differences, 'unexplained': [item for item in differences if not item.get('explained')],
            'shares': share_check,
            'basis': ('history.annual_record on the same companyfacts payload and as_of, matched by fiscal-year end; '
                      'the P/E numerator against its net_income_to_common')}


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


class _SECCache:
    """SEC JSON responses (companyfacts, submissions, frames, the ticker directory) cached on disk.

    Each response is kept under ``cache_dir`` by a hash of its URL and reused for
    ``max_age_hours``; Yahoo responses are never cached. A failed fetch reuses a
    stale copy where one exists, and says so.
    """

    def __init__(self, fetch_json, cache_dir, max_age_hours=24):
        import hashlib
        from pathlib import Path
        self.fetch, self.root, self.max_age = fetch_json, Path(cache_dir), float(max_age_hours) * 3600
        self.hash = hashlib.sha256
        self.hits, self.requests, self.stale = 0, 0, []

    def __call__(self, url):
        import json
        import os
        if not re.match(r'https://(?:data|www)\.sec\.gov/', str(url)):
            return self.fetch(url)
        path = self.root / (self.hash(url.encode()).hexdigest()[:32] + '.json')
        if path.is_file() and time.time() - path.stat().st_mtime <= self.max_age:
            self.hits += 1
            return json.loads(path.read_text(encoding='utf-8'))
        try:
            value = self.fetch(url)
        except (RuntimeError, OSError, ValueError):
            if path.is_file():
                self.stale.append(url)
                self.hits += 1
                return json.loads(path.read_text(encoding='utf-8'))
            raise
        self.requests += 1
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + '.part')
        temporary.write_text(json.dumps(value), encoding='utf-8')
        os.replace(temporary, path)
        return value


def collect_peers(subject, peers=None, *, valuation_date, fetch_json=None, fetch_text=None, years=YEARS,
                  balance_sheet='latest', one_time_items=None, fallback_count=5, now=None, cache_dir=None,
                  cache_max_age_hours=24, fetch_document=None, statements=None, max_document_bytes=None,
                  jev_client=None, business_texts=None):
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
    seconds, default the clock) decides whether a session is still open and is the
    end of the price chart, whose later split events restate the close. With
    ``cache_dir``, SEC JSON responses are kept there for ``cache_max_age_hours``
    (Yahoo responses never are); otherwise nothing is written to disk. Returns the
    dict the module docstring describes.

    ``statements`` reads each company's latest 10-K and 10-Q face statements
    (schema, presentation linkbase, instance; history.face_statements) and takes
    the figures from and ties them to the statements' own lines. By default it is
    on unless the caller supplies ``fetch_json`` without ``fetch_document`` (a
    recorded replay, which holds no filing documents). ``fetch_document(url)``
    returns the bytes of one sec.gov document (default history.fetch_sec);
    documents are kept under ``cache_dir`` (indefinitely, as filings never change)
    or in a temporary folder removed at the end. ``max_document_bytes`` raises the
    20 MB limit on one filing document, as history.collect_history's does (the
    largest 10-Ks run past it; their face statements are otherwise not read).
    ``jev_client`` optionally supplies a second signal for each presented row;
    ``business_texts`` maps tickers to their public Item 1 business openings for
    the filer-scope comparison. With no client behavior is unchanged.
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
    if statements is None:
        statements = fetch_document is not None or fetch_json is None
    fetch_json, fetch_text = _fetchers(fetch_json, fetch_text)
    temporary = None
    documents = None
    if statements:
        from pathlib import Path
        import tempfile
        if cache_dir:
            folder = Path(cache_dir) / 'sec-documents'
        else:
            temporary = tempfile.TemporaryDirectory()
            folder = Path(temporary.name)
        limit = max_document_bytes or _history.MAX_SOURCE_BYTES
        documents = _history._Retriever(folder, fetch=fetch_document or (lambda url: _history.fetch_sec(url, limit)), max_bytes=limit)
    try:
        return _collect(subject, peers, valuation_date, fetch_json, fetch_text, years, balance_sheet, one_time_items,
                        fallback_count, now, cache_dir, cache_max_age_hours, documents, jev_client,
                        business_texts or {})
    finally:
        if temporary is not None:
            temporary.cleanup()


def _collect(subject, peers, valuation_date, fetch_json, fetch_text, years, balance_sheet, one_time_items, fallback_count,
             now, cache_dir, cache_max_age_hours, documents, jev_client, business_texts):
    cache = _SECCache(fetch_json, cache_dir, cache_max_age_hours) if cache_dir else None
    fetch_json = cache or fetch_json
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
                       one_time_items=items, balance_sheet=balance_sheet, years=years, now=now, documents=documents,
                       jev_client=jev_client, business_text=business_texts.get(subject))]
    seen = {subject: records[0].get('cik')}
    excluded, included = [], []
    for ticker in requested:
        if fallback and len(included) >= fallback_count:
            break
        if ticker in seen:
            excluded.append({'ticker': ticker, 'reason': 'Listed twice, or the subject itself.'})
            continue
        record = company(ticker, 'peer', valuation_date=valuation_date, fetch_json=fetch_json, directory=directory,
                         one_time_items=items, balance_sheet=balance_sheet, years=years, now=now, documents=documents,
                         jev_client=jev_client, business_text=business_texts.get(ticker))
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
    figure_medians = {}
    for name in FIGURES:
        entry = _median([((record.get('figures') or {}).get(name) or {}).get('value') for record in rivals])
        if name in MEDIAN_NOT_MEANINGFUL:
            entry = {'value': None, 'count': entry['count'], 'not_meaningful': True,
                     'reason': 'A median of this line across companies of different sizes means nothing.'}
        figure_medians[name] = entry
    median = {'basis': RULES['median'], 'tickers': [record['ticker'] for record in rivals],
              'excluded_from_median': [{'ticker': record['ticker'], 'reason': record['reason']} for record in records[1:]
                                       if record.get('stale') and record['status'] == 'excluded'],
              'figures': figure_medians,
              'multiples': {name: _median([record['multiples'][name]['value'] for record in rivals
                                           if record['multiples'][name]['status'] == 'ok'])
                            for name in MULTIPLES},
              'history': {series: [_median([record['history'][series][index] for record in rivals])
                                   for index in range(years)] for series in SERIES}}
    for record in records:
        if (record['status'] == 'included' and not (record['figures'].get('enterprise_value') or {}).get('value') and
                (record['figures'].get('enterprise_value') or {}).get('status') != 'n.m.'):
            gaps.append(f'{record["ticker"]}: enterprise value not available; see its notes.')
    if records[0].get('stale'):
        gaps.append(f'The subject {subject}\'s latest fiscal year is more than {STALE_FISCAL_YEAR_DAYS} days old at the '
                    'valuation date.')
    return {'schema': SCHEMA, 'subject': subject, 'valuation_date': valuation_date, 'currency': 'USD',
            'balance_sheet_basis': balance_sheet, 'years': years,
            'peer_set': {'basis': 'sic_fallback' if fallback else 'explicit', 'requested': requested,
                         'included': included, 'excluded': excluded, **({'fallback': fallback} if fallback else {})},
            'companies': records, 'median': median, 'rules': RULES, 'gaps': gaps,
            **({'cache': {'folder': str(cache_dir), 'sec_requests': cache.requests, 'cache_hits': cache.hits,
                          'stale_reused': cache.stale}} if cache else {}),
            'face_statements': ({'read': True, 'document_requests': documents.network_requests,
                                 'document_cache_hits': documents.cache_hits} if documents is not None else
                                {'read': False, 'reason': 'fetch_json was supplied without fetch_document (a replay); the '
                                                          'figures are company-facts readings, not tied to the statements.'}),
            'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}

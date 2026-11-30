"""Regression panel for the history and peers collectors: invariants checked on every year of a broad panel.

Usage:
  python3 tools/data_panel.py --cache DIR [--record] [--only F,GE] [--jobs 6] [--out DIR] [--no-peers]

The panel (PANEL, PEER_SETS) covers every company the three data reviews used and
new ones chosen for their statement shapes: banks, insurers, REITs, utilities,
captive-finance manufacturers, negative equity, spin-offs, 52/53-week and
non-December years, recent filers, heavy restaters and dual-class shares. Both
collectors run on every company (history.collect_history; peers.collect_peers on
the peer sets, both balance-sheet bases), and check_history / check_peers test
the invariants on every fiscal year:

  absent_is_not_zero   a headline line printed as zero has a face line reported as zero,
                       or no face line and no nonzero reading of the line on the date
  face_value           each headline value is the face statement's presented value (the
                       face lines it cites carry those values in the filing's instance),
                       or a gap with a reason
  complete             every debt or cash line the balance sheet presents (any number of
                       dimensions) is in the figure, covered by a total in it, or excluded
                       by a named rule; no "of which" member is taken as the line
  counted_once         no amount is counted twice (a note amount equal to a presented line);
                       a line left out as covered by a total has a line laid out as that total
  bounded              debt is within the balance sheet's liabilities, cash and investments
                       within its assets
  latest_value         a value is the latest filing's; a face check never reverts a restatement
  preferred_claim      preferred stock is never below the year's preferred dividends; a preference
                       far above the carrying amount has the year's or next year's dividends
  issuer_kind          the issuer's category is the expected one (bank, insurer, REIT, utility,
                       captive finance, operating), year by year where history applies it
  captive_finance      a captive finance arm's debt is flagged in history, and peers marks the
                       EV multiples with the reason
  same_basis           peers on the fiscal-year-end basis equals history for that year (debt
                       less presented finance leases, cash, preferred stock, shares), and the
                       record's history_agreement has no unexplained difference; history's
                       deferred tax is the run's reported history's (one cash tax rate for ROIC)
  summary_honest       face_checks counts equal the per-year statuses

Every SEC and Yahoo response goes through the package's own fetchers and is kept
under --cache (sec/ for documents and SEC indexes, json/ for peers' JSON and
Yahoo charts); without --record nothing is fetched, so a rerun is offline and
gives the same result. The report (report.json, report.md) lists every violation
and every gap with its reason.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from investmentideas import history, peers, roic  # noqa: E402

# The fixed clock of the panel's peers runs: the chart's end and the session test (2026-11-29 12:00 UTC).
NOW = 1795953600
VALUATION_DATE = '2026-11-27'
MAX_DOCUMENT_BYTES = 150_000_000

# ticker, CIK, sector, expected category, shapes; predecessors where the record starts with a successor.
PANEL = [
    # Retail and consumer
    ('WMT', 104169, 'retail', 'operating', ('non_december', 'walmart_proof')),
    ('COST', 909832, 'retail', 'operating', ('52_53_week', 'non_december')),
    ('TGT', 27419, 'retail', 'operating', ('52_53_week', 'non_december')),
    ('KR', 56873, 'retail', 'operating', ('52_53_week', 'non_december')),
    ('AMZN', 1018724, 'retail', 'operating', ()),
    ('HD', 354950, 'retail', 'operating', ('52_53_week', 'non_december')),
    ('LOW', 60667, 'retail', 'operating', ('52_53_week', 'non_december', 'negative_equity')),
    ('FND', 1507079, 'retail', 'operating', ('52_53_week', 'recent_filer')),
    ('TSCO', 916365, 'retail', 'operating', ('52_53_week',)),
    ('WSM', 719955, 'retail', 'operating', ('52_53_week', 'non_december')),
    ('AZO', 866787, 'retail', 'operating', ('52_53_week', 'non_december', 'negative_equity')),
    ('NKE', 320187, 'consumer', 'operating', ('non_december', 'dual_class')),
    ('KO', 21344, 'consumer', 'operating', ()),
    ('PG', 80424, 'consumer', 'operating', ('non_december', 'preferred')),
    ('CL', 21665, 'consumer', 'operating', ()),
    ('KMB', 55785, 'consumer', 'operating', ('negative_equity',)),
    ('KHC', 1637459, 'consumer', 'operating', ('heavy_restater', 'recent_filer')),
    ('KVUE', 1944048, 'consumer', 'operating', ('spin_off', 'recent_filer')),
    ('MO', 764180, 'consumer', 'operating', ('negative_equity',)),
    ('MCD', 63908, 'restaurants', 'operating', ('negative_equity',)),
    ('SBUX', 829224, 'restaurants', 'operating', ('52_53_week', 'non_december', 'negative_equity')),
    # Technology and media
    ('NVDA', 1045810, 'technology', 'operating', ('52_53_week', 'non_december', 'splits')),
    ('AMD', 2488, 'technology', 'operating', ('52_53_week',)),
    ('AVGO', 1730168, 'technology', 'operating', ('52_53_week', 'non_december', 'predecessor'), (1649338,)),
    ('MSFT', 789019, 'technology', 'operating', ('non_december',)),
    ('AAPL', 320193, 'technology', 'operating', ('52_53_week', 'non_december', 'splits')),
    ('ORCL', 1341439, 'technology', 'operating', ('non_december',)),
    ('IBM', 51143, 'technology', 'operating', ('spin_off',)),
    ('CRM', 1108524, 'technology', 'operating', ('non_december',)),
    ('GOOGL', 1652044, 'technology', 'operating', ('dual_class', 'predecessor', 'splits'), (1288776,)),
    ('META', 1326801, 'technology', 'operating', ('dual_class',)),
    ('NFLX', 1065280, 'media', 'operating', ('splits',)),
    ('DIS', 1744489, 'media', 'operating', ('52_53_week', 'non_december', 'predecessor'), (1001039,)),
    ('CMCSA', 1166691, 'media', 'operating', ('dual_class',)),
    ('RDDT', 1713445, 'technology', 'operating', ('recent_filer', 'dual_class')),
    ('ABNB', 1559720, 'technology', 'operating', ('recent_filer', 'dual_class')),
    # Industrials, autos and captive finance
    ('CAT', 18230, 'industrial', 'captive_finance', ('captive_finance',)),
    ('DE', 315189, 'industrial', 'captive_finance', ('captive_finance', '52_53_week', 'non_december')),
    ('CMI', 26172, 'industrial', 'operating', ()),
    ('PCAR', 75362, 'industrial', 'captive_finance', ('captive_finance',)),
    ('OSK', 775158, 'industrial', 'operating', ('year_end_change',)),
    ('F', 37996, 'autos', 'captive_finance', ('captive_finance', 'dual_class')),
    ('GM', 1467858, 'autos', 'captive_finance', ('captive_finance', 'preferred')),
    ('TSLA', 1318605, 'autos', 'operating', ('splits',)),
    ('HOG', 793952, 'autos', 'captive_finance', ('captive_finance', 'spin_off')),
    ('STLA', 1605484, 'autos', 'foreign', ('foreign',)),
    ('TM', 1094517, 'autos', 'foreign', ('foreign',)),
    ('BA', 12927, 'aerospace', 'operating', ('negative_equity', 'preferred')),
    ('LMT', 936468, 'aerospace', 'operating', ()),
    ('GD', 40533, 'aerospace', 'operating', ()),
    ('GE', 40545, 'industrial', 'operating', ('spin_off', 'heavy_restater', 'preferred', 'reverse_split')),
    ('HON', 773840, 'industrial', 'operating', ('spin_off',)),
    ('MMM', 66740, 'industrial', 'operating', ('spin_off',)),
    ('DHR', 313616, 'industrial', 'operating', ('spin_off', 'preferred')),
    ('UNP', 100885, 'transport', 'operating', ('splits',)),
    ('FDX', 1048911, 'transport', 'operating', ('non_december',)),
    ('CP', 16875, 'transport', 'operating', ('foreign_currency',)),
    ('MOS', 1285785, 'materials', 'operating', ('year_end_change',)),
    ('COP', 1163165, 'energy', 'operating', ('spin_off',)),
    # Health care
    ('PFE', 78003, 'health', 'operating', ('spin_off',)),
    ('MRK', 310158, 'health', 'operating', ('spin_off',)),
    ('BMY', 14272, 'health', 'operating', ()),
    ('ABBV', 1551152, 'health', 'operating', ('negative_equity',)),
    ('LLY', 59478, 'health', 'operating', ()),
    ('JNJ', 200406, 'health', 'operating', ('spin_off', '52_53_week')),
    # Hotels
    ('MAR', 1048286, 'hotels', 'operating', ('negative_equity',)),
    ('HLT', 1585689, 'hotels', 'operating', ('negative_equity', 'recent_filer', 'reverse_split')),
    ('H', 1468174, 'hotels', 'operating', ('dual_class',)),
    ('WH', 1722684, 'hotels', 'operating', ('spin_off', 'recent_filer')),
    # Utilities and REITs
    ('NEE', 753308, 'utility', 'utility', ('utility', 'splits')),
    ('DUK', 1326160, 'utility', 'utility', ('utility', 'preferred')),
    ('SO', 92122, 'utility', 'utility', ('utility',)),
    ('CEG', 1868275, 'utility', 'utility', ('utility', 'spin_off', 'recent_filer')),
    ('O', 726728, 'reit', 'reit', ('reit', 'preferred')),
    ('PLD', 1045609, 'reit', 'reit', ('reit',)),
    ('AMT', 1053507, 'reit', 'reit', ('reit',)),
    # Banks, brokers, cards and insurers
    ('JPM', 19617, 'bank', 'bank', ('bank', 'preferred')),
    ('BAC', 70858, 'bank', 'bank', ('bank', 'preferred')),
    ('C', 831001, 'bank', 'bank', ('bank', 'preferred', 'reverse_split')),
    ('WFC', 72971, 'bank', 'bank', ('bank', 'preferred')),
    ('USB', 36104, 'bank', 'bank', ('bank', 'preferred')),
    ('GS', 886982, 'broker', 'broker_dealer', ('broker_dealer', 'preferred')),
    ('AXP', 4962, 'cards', 'bank', ('bank', 'preferred')),
    ('V', 1403161, 'cards', 'operating', ('dual_class', 'non_december')),
    ('MA', 1141391, 'cards', 'operating', ()),
    ('MET', 1099219, 'insurance', 'insurer', ('insurer', 'preferred', 'heavy_restater', 'spin_off')),
    ('PRU', 1137774, 'insurance', 'insurer', ('insurer',)),
    ('AFL', 4977, 'insurance', 'insurer', ('insurer',)),
    ('TRV', 86312, 'insurance', 'insurer', ('insurer',)),
    ('ALL', 899051, 'insurance', 'insurer', ('insurer', 'preferred')),
    ('AIG', 5272, 'insurance', 'insurer', ('insurer', 'heavy_restater', 'preferred', 'spin_off')),
    # Recorded cases from review-data-4 (its 19 companies) and the round-4 hold-out (15), 2026-11-29.
    ('PNC', 713676, 'bank', 'bank', ('bank', 'preferred', 'review4')),
    ('COF', 927628, 'bank', 'bank', ('bank', 'preferred', 'review4')),
    ('HIG', 874766, 'insurance', 'insurer', ('insurer', 'review4')),
    ('SPG', 1063761, 'reit', 'reit', ('reit', 'op_units', 'review4')),
    ('D', 715957, 'utility', 'utility', ('utility', 'review4')),
    ('OXY', 797468, 'energy', 'operating', ('preferred', 'segments_slice', 'review4')),
    ('ALNY', 1178670, 'health', 'operating', ('losses', 'basic_and_diluted', 'review4')),
    ('CSCO', 858877, 'technology', 'operating', ('non_december', '52_53_week', 'review4')),
    ('T', 732717, 'telecom', 'operating', ('preferred_series', 'zero_by_class', 'review4')),
    ('BF-B', 14693, 'consumer', 'operating', ('dual_class', 'non_december', 'review4')),
    ('MSTR', 1050446, 'technology', 'operating', ('finance_code_not_bank', 'dual_class', 'review4')),
    ('LNN', 836157, 'industrial', 'operating', ('segments_slice', 'extension_treasury', 'review4')),
    ('UNH', 731766, 'health', 'insurer', ('managed_care', 'review4')),
    ('PM', 1413329, 'consumer', 'operating', ('negative_equity', 'review4')),
    ('FOXA', 1754301, 'media', 'operating', ('dual_class', 'non_december', 'review4')),
    ('DD', 1666700, 'materials', 'operating', ('spin_off', 'review4')),
    ('TMUS', 1283699, 'telecom', 'operating', ('related_party_debt', 'review4')),
    ('APA', 1841666, 'energy', 'operating', ('revenue_with_gains', 'nci_by_member', 'review4')),
    ('WEYS', 106532, 'consumer', 'operating', ('small_cap', 'review4')),
    ('RF', 1281761, 'bank', 'bank', ('bank', 'holdout4')),
    ('PGR', 80661, 'insurance', 'insurer', ('insurer', 'holdout4')),
    ('EQR', 906107, 'reit', 'reit', ('reit', 'op_units', 'merger', 'holdout4')),
    ('ATUS', 1702780, 'telecom', 'operating', ('related_party_debt', 'dual_class', 'holdout4')),
    ('MUR', 717423, 'energy', 'operating', ('divestitures', 'revenue_with_gains', 'holdout4')),
    ('HSY', 47111, 'consumer', 'operating', ('dual_class', 'holdout4')),
    ('GIS', 40704, 'consumer', 'operating', ('non_december', 'holdout4')),
    ('EMR', 32604, 'industrial', 'operating', ('segment_change', 'non_december', 'holdout4')),
    ('EEFT', 1029199, 'payments', 'operating', ('finance_code_not_bank', 'holdout4')),
    ('COIN', 1679788, 'technology', 'operating', ('finance_code_not_bank', 'dual_class', 'holdout4')),
    ('INTC', 50863, 'technology', 'operating', ('segment_change', 'holdout4')),
    ('HCA', 860730, 'health', 'operating', ('negative_equity', 'holdout4')),
    ('AEP', 4904, 'utility', 'utility', ('utility', 'co_registrants', 'holdout4')),
    ('DAL', 27904, 'transport', 'operating', ('leases', 'holdout4')),
    ('DG', 29534, 'retail', 'operating', ('52_53_week', 'non_december', 'holdout4')),
]
# The owner's v1 scope (2026-11-29): these categories are refused by history.filer_scope before any paid call.
OUT_OF_SCOPE = frozenset({'bank', 'insurer', 'broker_dealer', 'reit', 'utility', 'foreign'})
COMPANIES = {row[0]: {'ticker': row[0], 'cik': row[1], 'sector': row[2], 'category': row[3], 'shapes': list(row[4]),
                      'predecessors': list(row[5]) if len(row) > 5 else []} for row in PANEL}
# Companies no data review used before this panel (the hand checks of round 3 are on these).
NEW_THIS_ROUND = ('AZO', 'NKE', 'KHC', 'KVUE', 'MCD', 'IBM', 'META', 'ABNB', 'HOG', 'MMM', 'FDX', 'JNJ', 'DUK', 'SO', 'CEG',
                  'O', 'PLD', 'AMT', 'USB', 'ALL', 'AIG')
PEER_SETS = [
    ('WMT', ['COST', 'TGT', 'KR', 'AMZN']),
    ('HD', ['LOW', 'FND', 'TSCO', 'WSM', 'AZO']),
    ('PG', ['CL', 'KMB', 'KHC', 'KVUE']),
    ('MO', ['MCD', 'SBUX', 'KO', 'NKE']),
    ('NVDA', ['AMD', 'AVGO']),
    ('CRM', ['ORCL', 'IBM', 'MSFT', 'AAPL']),
    ('NFLX', ['DIS', 'CMCSA', 'GOOGL', 'META', 'RDDT', 'ABNB']),
    ('CAT', ['DE', 'CMI', 'PCAR', 'OSK']),
    ('F', ['GM', 'TSLA', 'HOG', 'STLA', 'TM']),
    ('BA', ['LMT', 'GD']),
    ('GE', ['HON', 'MMM', 'DHR']),
    ('UNP', ['CP', 'FDX', 'MOS', 'COP']),
    ('PFE', ['MRK', 'BMY', 'ABBV', 'LLY', 'JNJ']),
    ('MAR', ['HLT', 'H', 'WH']),
    ('NEE', ['DUK', 'SO', 'CEG']),
    ('O', ['PLD', 'AMT']),
    ('JPM', ['BAC', 'C', 'WFC', 'USB', 'GS', 'AXP']),
    ('V', ['MA']),
    ('MET', ['PRU', 'AFL', 'TRV', 'ALL', 'AIG']),
    # review-data-4's sets and the hold-out's (rivals outside the panel are read as peers only).
    ('PNC', ['TFC', 'FITB', 'KEY', 'MTB', 'COF']),
    ('CSCO', ['ANET', 'NOK', 'ERIC']),
    ('OXY', ['EOG', 'DVN', 'APA', 'CNQ']),
    ('BF-B', ['STZ', 'DEO', 'BF-A']),
    ('T', ['VZ', 'TMUS']),
    ('SPG', ['MAC', 'KIM', 'D', 'MSTR', 'ALNY']),
    ('HSY', ['GIS', 'MDLZ']),
    ('DAL', ['UAL']),
    ('OPTU', ['CHTR']),
]
# Peers that are not panel companies: their expected category for the peer checks.
RIVALS = {'TFC': 'bank', 'FITB': 'bank', 'KEY': 'bank', 'MTB': 'bank', 'NOK': 'foreign', 'ERIC': 'foreign', 'CNQ': 'foreign',
          'DEO': 'foreign', 'ANET': 'operating', 'EOG': 'operating', 'DVN': 'operating', 'STZ': 'operating', 'BF-A': 'operating',
          'VZ': 'operating', 'MAC': 'reit', 'KIM': 'reit', 'MDLZ': 'operating', 'UAL': 'operating', 'CHTR': 'operating',
          'OPTU': 'operating'}
for _ticker, _category in RIVALS.items():
    COMPANIES.setdefault(_ticker, {'ticker': _ticker, 'cik': 0, 'sector': '', 'category': _category, 'shapes': ['rival'],
                                   'predecessors': []})
BASES = ('latest', 'fiscal_year_end')


# --------------------------------------------------------------------------- cached fetching

class JSONCache:
    """Peers' JSON responses (SEC indexes and Yahoo charts) through the package's own fetcher, kept by URL hash.

    Only response bodies are written, never request headers. Offline, a URL not in the cache raises.
    """

    def __init__(self, root, record):
        self.root, self.record = Path(root), record
        self.hits, self.requests = 0, 0

    def path(self, url):
        return self.root / (hashlib.sha256(url.encode()).hexdigest()[:40] + '.json')

    def __call__(self, url):
        path = self.path(url)
        if path.is_file():
            self.hits += 1
            return json.loads(path.read_text(encoding='utf-8'))['body']
        if not self.record:
            raise RuntimeError('not in the panel cache (offline run)')
        from investmentideas.core import request_json
        if 'sec.gov' in url:
            time.sleep(0.25)
        body = request_json(url)
        self.requests += 1
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + '.part')
        temporary.write_text(json.dumps({'url': url, 'body': body}), encoding='utf-8')
        os.replace(temporary, path)
        return body


def _documents(cache, record):
    return history._Retriever(Path(cache) / 'sec', offline=not record, max_bytes=MAX_DOCUMENT_BYTES)


class _Encoder(json.JSONEncoder):
    def default(self, value):
        if isinstance(value, Decimal):
            return float(value)
        return str(value)


# --------------------------------------------------------------------------- the invariants

HEADLINE_BALANCE = ('total_debt', 'cash_and_current_investments', 'equity', 'preferred_stock', 'shares_outstanding')
HEADLINE_INCOME = ('revenue', 'operating_income', 'net_income')
# The panel's own vocabularies, broader than the collectors' patterns on purpose: a presented line that might be debt
# or cash and is not in the figure has to be accounted for by a named rule.
DEBT_WORDS = re.compile(r'Debt|Borrow|Loans?(?!Receivable|AndLeasesReceivable|sReceivable|HeldFor|Receivable)|Notes(?!Receivable)|'
                        r'NotePayable|CommercialPaper|Bonds?(?!Receivable)|Debenture|CreditFacilit|LineOfCredit|LinesOfCredit|'
                        r'FinanceLease(?:Liabilit|Obligation)|CapitalLease(?:Obligation|Liabilit)|Convertible|SecuredFinancing|'
                        r'Securitization|FederalHomeLoan|TermLoan|Overdraft')
DEBT_RULES = (  # (name, pattern on the concept's local name): presented lines left out of total debt on purpose
    ('operating leases, alone or combined with finance leases, are not debt', re.compile(r'Operating\w*Lease')),
    ('interest accrued or payable is not principal', re.compile(r'Interest')),
    ('receivables and assets are not debt', re.compile(r'Receivable|Asset|Investment|Securities(?!Sold)|Deposit')),
    ('finance leases are reported apart from total debt (history; peers include them)', re.compile(r'^(?:FinanceLease|CapitalLease)')),
    ('derivatives, guarantees and fair-value lines are not borrowings', re.compile(r'Derivative|Guarantee|FairValue')),
    ('deferred items, discounts and issuance costs adjust carrying amounts already presented',
     re.compile(r'Deferred|Discount|Premium|Issuance(?:Cost|Expense)|Unamortized')),
    ('a dividend or distribution payable is not debt', re.compile(r'Dividend|Distribution')),
    ('policyholder and customer funds are an insurer\'s or broker\'s operating liabilities', re.compile(r'Policyholder|Customer|Brokers|Dealers')),
    ('commitments and contingencies are not balances', re.compile(r'Commitment|Contingenc')),
    ('totals of liabilities are not debt', re.compile(r'^Liabilities|OtherLiabilit|OtherThan')),
    ('repurchase agreements and securities lending are a bank\'s or broker\'s funding', re.compile(r'Repurchase|SecuritiesLoaned|SecuritiesSold')),
    ('total capitalization and a convertible note\'s equity component are not debt', re.compile(r'Capitalization|Equity')),
)
CASH_WORDS = re.compile(r'Cash|(?i:ShortTerm)\w*Invest|MarketableSecurit|TimeDeposit|CertificatesOfDeposit|AvailableForSale\w*Current|'
                        r'HeldToMaturity\w*Current|TradingSecurit|ShortTermInvestments')
CASH_RULES = (
    ('restricted cash is not available cash', re.compile(r'Restricted')),
    ('noncurrent or long-term securities are not short-term investments', re.compile(r'Noncurrent|LongTerm')),
    ('equity stakes are investments, not cash', re.compile(r'EquitySecurities|EquityMethod')),
    ('collateral, segregated and customer cash belong to others',
     re.compile(r'Collateral|Segregated|Customer|Client|Custodial|Pledged|Escrow|Trust|Fiduciary|Settlement')),
    ('cash of a disposal group or a VIE section is part of another line',
     re.compile(r'^(?!\w*IncludingDisposal)\w*(?:Disposal|Discontinued)|HeldForSale(?!$)|VariableInterest')),
    ('cash surrender value, flows and dividends are not balances', re.compile(r'SurrenderValue|Flow|Dividend|Paid|Received|Proceeds')),
    ('liabilities named for cash are not cash', re.compile(r'Payable|Liabilit|Overdraft|Obligation')),
    ('an unclassified balance sheet\'s securities are not short-term investments', None),
)
PREFERRED_WORDS = re.compile(r'Preferred|TemporaryEquity')
PREFERRED_RULES = (
    ('shares, per-share amounts and authorizations are not the balance', re.compile(r'Shares|PerShare|Authorized|ParOrStated|Issued(?!AndOutstanding)')),
    ('dividends are not the balance', re.compile(r'Dividend')),
    ('redeemable noncontrolling interests are a subsidiary\'s claim, counted with noncontrolling interests', re.compile(r'NoncontrollingInterest|Minority')),
    ('a subsidiary\'s preferred stock is a noncontrolling interest', re.compile(r'(?i)Subsidiar')),
)
PARENT_PREFERRED = re.compile(r'^PreferredStock(?:Value|SharesOutstanding|LiquidationPreferenceValue)$')


def _parent_preferred_tagged(face, day):
    """Whether the instance tags the filer's own preferred stock on the date (not a co-registrant's or subsidiary's):
    a preferred balance, share count or preference, or temporary equity by a class of preferred stock."""
    index = face['_index']
    for (concept, period), item in index.plain.items():
        if period == (None, day) and PARENT_PREFERRED.search(_local(concept)) and item[0]:
            return True
    for (concept, period), cells in index.dimensioned.items():
        if period != (None, day):
            continue
        for dims, (value, _) in cells.items():
            if not value or any(_local(axis) == 'LegalEntityAxis' for axis, _ in dims):
                continue
            if PARENT_PREFERRED.search(_local(concept)) or (_local(concept).startswith('TemporaryEquity') and
                                                             any('Preferred' in _local(member) for _, member in dims)):
                return True
    return False
OF_WHICH = re.compile(r'VariableInterest|RelatedPart|Collateral|Pledged|FairValueBy|FairValueHierarchy|MeasurementBasis|HeldForSale|DisposalGroup')
TOLERANCE = Decimal('0.0005')


def _dec(value):
    return Decimal(str(value)) if value is not None else None


def _near(a, b, floor=Decimal(1)):
    if a is None or b is None:
        return False
    a, b = _dec(a), _dec(b)
    return abs(a - b) <= max(floor, TOLERANCE * max(abs(a), abs(b)))


class Checks:
    def __init__(self, ticker, collector):
        self.ticker, self.collector = ticker, collector
        self.violations, self.gaps, self.passed, self.notes = [], [], 0, []

    def ok(self):
        self.passed += 1

    def fail(self, invariant, line, year, detail):
        self.violations.append({'ticker': self.ticker, 'collector': self.collector, 'invariant': invariant, 'line': line,
                                'year': year, 'detail': detail})

    def gap(self, line, year, reason):
        self.gaps.append({'ticker': self.ticker, 'collector': self.collector, 'line': line, 'year': year, 'reason': reason})

    def result(self):
        return {'ticker': self.ticker, 'collector': self.collector, 'passed': self.passed, 'violations': self.violations,
                'gaps': self.gaps, 'notes': self.notes}


def _local(concept):
    return str(concept).split(':', 1)[-1]


QUALIFIER = re.compile(r'(?<=[a-z])(?:Excluding|NetOf)[A-Z]\w*$')


def _identity(concept):
    """The local name without a trailing 'Excluding...' or 'NetOf...' qualifier: Deere's
    LongTermDebtNoncurrentExcludingDebtIssuanceCosts is long-term debt, not an issuance cost."""
    local = _local(concept)
    return QUALIFIER.sub('', local) or local


def _face_lines_of(face, kind='balance'):
    statement = ((face or {}).get('statements') or {}).get(kind)
    return history._balance_lines(face, kind) if statement and kind == 'balance' else (statement or {}).get('lines', [])


def _read(face, concept, day, kind='balance'):
    """(value, members) of a face line on a date, or (None, None); ('error', reason) where it cannot be read."""
    statement = face['statements'].get(kind) or {}
    try:
        found = face['_index'].value(concept, (None, day), statement.get('members'))
    except ValueError as error:
        return 'error', str(error)
    return (found[0], found[2]) if found else (None, None)


def _companyfacts_instant(gaap, concepts, day):
    """{concept: value} of nonzero annual or quarterly readings of ``concepts`` on ``day`` in company facts."""
    out = {}
    for concept in concepts:
        for unit, rows in (((gaap.get(concept) or {}).get('units')) or {}).items():
            for row in rows:
                if row.get('end') == day and 'start' not in row and row.get('val') and row.get('form') in history.ANNUAL_FORMS | {'10-Q', '10-Q/A'}:
                    out[concept] = row['val']
    return out


COMPANYFACTS_DEBT = ('LongTermDebt', 'LongTermDebtNoncurrent', 'LongTermDebtCurrent', 'DebtCurrent', 'ShortTermBorrowings',
                     'CommercialPaper', 'DebtAndCapitalLeaseObligations', 'LongTermDebtAndCapitalLeaseObligations',
                     'ConvertibleDebtNoncurrent', 'ConvertibleNotesPayable', 'SeniorNotes', 'NotesPayable', 'LoansPayable',
                     'DebtLongtermAndShorttermCombinedAmount', 'OtherBorrowings')


def check_history(ticker, result, faces):
    """Every invariant on every fiscal year of one history output; ``faces`` are the face statements it read."""
    checks = Checks(ticker, 'history')
    company = COMPANIES[ticker]
    if result.get('error'):
        checks.fail('ran', None, None, result['error'])
        return checks.result()
    annual = result.get('annual') or {}
    lines = annual.get('lines') or {}
    gaps = {(gap.get('line'), str(gap.get('fiscal_year'))): gap['reason'] for gap in annual.get('gaps') or [] if gap.get('line')}
    read = {accession: face for accession, face in (faces or {}).items() if face.get('status') == 'read'}
    payload_gaap = result.get('_gaap') or {}
    # Issuer category, year by year where history applies it.
    expected = company['category']
    found = (result.get('issuer_kind') or {}).get('category') or (result.get('issuer_kind') or {}).get('kind')
    if expected == 'insurer' and found == 'operating' and 'managed_care' in company['shapes']:
        # Managed care keeps its operating income where its statement presents one (issuer_kind); v1 refuses it as an
        # insurer (filer_scope), checked below.
        checks.ok()
    elif found != expected:
        checks.fail('issuer_kind', None, None, f'category {found!r}, expected {expected!r}: {result.get("issuer_kind")}')
    else:
        checks.ok()
    for year, issuer in (annual.get('issuer_kind_by_year') or {}).items():
        if expected in ('bank', 'insurer', 'broker_dealer') and not issuer.get('financial') and 'managed_care' not in company['shapes']:
            checks.fail('issuer_kind', None, year, f'{expected} by SIC or structure, but operating in fiscal {year}')
        elif expected not in ('bank', 'insurer', 'broker_dealer') and issuer.get('financial'):
            checks.fail('issuer_kind', None, year, f'classed {issuer.get("kind")} in fiscal {year}: {issuer.get("basis")}')
        else:
            checks.ok()
    # Version 1 scope: refused exactly where the owner's list says (from what the company files and reports).
    scope = result.get('filer_scope') or {}
    if scope.get('supported') is False and scope.get('category') in history.SCOPE_SHAPES:
        # SPAC-born, merger successor or Up-C (owner decision, 30 November 2026): refused on signals the reading lists, whatever the
        # company's layout.
        evidence = scope.get('evidence') or {}
        if (evidence.get('filings') or any((evidence.get('company_facts') or {}).values())):
            checks.ok()
        else:
            checks.fail('filer_scope', None, None, f'refused as {scope["category"]} with no signal listed')
    elif scope.get('supported') is not None:
        if scope['supported'] == (expected in OUT_OF_SCOPE):
            checks.fail('filer_scope', None, None, f'supported={scope["supported"]} ({scope.get("category")}) for a {expected} '
                                                   f'company: {(scope.get("reasons") or [""])[0]}')
        else:
            checks.ok()
    calendar = result.get('fiscal_years') or []
    summary = defaultdict(Counter)
    for entry in calendar:
        year, day = str(entry['fiscal_year']), entry['end']
        for name in HEADLINE_BALANCE + HEADLINE_INCOME:
            line = lines.get(name) or {}
            value = (line.get('values') or {}).get(year)
            source = (line.get('sources') or {}).get(year) or {}
            status = (source.get('face_check') or {}).get('status')
            if name in HEADLINE_BALANCE:
                summary[name][status or ('gap' if value is None else 'none')] += 1
            if value is None:
                reason = gaps.get((name, year)) or ((line.get('not_carried') or {}).get(year) or {}).get('reason')
                if not reason:
                    checks.fail('gap_has_reason', name, year, 'blank with no stated reason')
                else:
                    checks.gap(name, year, reason)
                    checks.ok()
                if name in ('revenue', 'net_income'):
                    _check_income_gap(checks, name, year, entry, read, result)
                continue
            _check_value(checks, name, year, day, value, source, read, payload_gaap, lines, entry, result.get('_dei'))
        _check_eps_identity(checks, year, lines, payload_gaap, entry)
        _check_noncontrolling_complete(checks, year, day, lines, read)
        # A segment tie is exact only where the segments add up to the annual record's figure (Lindsay's contract slice).
        for seg_line in ('revenue',):
            tie = (((result.get('segments') or {}).get('tie_out') or {}).get(seg_line) or {}).get(year) or {}
            stated = tie.get('ties_to_face_top_line') or tie.get('annual_record_note')
            if tie.get('ties') in ('exact', 'within_rounding') and not stated and tie.get('annual_record_difference') not in (None, 0) and \
                    tie.get('annual_record') and abs(_dec(tie['annual_record_difference'])) > max(_dec(1e6),
                                                                                                abs(_dec(tie['annual_record'])) * Decimal('0.001')):
                checks.fail('independent_check', 'segment_' + seg_line, year,
                            f'segment tie {tie["ties"]!r} while the segments miss the annual record by {tie["annual_record_difference"]:,}')
            elif tie:
                checks.ok()
        # Preferred stock is never below the year's preferred dividends.
        preferred = (lines.get('preferred_stock') or {}).get('values', {}).get(year)
        dividends = (lines.get('preferred_dividends') or {}).get('values', {}).get(year)
        source = (lines.get('preferred_stock') or {}).get('sources', {}).get(year) or {}
        redeemed = _dec(preferred or 0) == 0 and (source.get('zero_basis') or any(_dec(item.get('value')) == 0 for item in source.get('face_lines') or [])) \
            and not _companyfacts_instant(payload_gaap, ('PreferredStockSharesOutstanding',), entry['end'])
        if preferred is not None and dividends and _dec(dividends) > 0 and _dec(preferred) < _dec(dividends) and not redeemed:
            checks.fail('preferred_claim', 'preferred_stock', year, f'{preferred:,} below the year\'s preferred dividends {dividends:,} '
                                                                    'while preferred stock is outstanding')
        else:
            checks.ok()
        # A preference taken far above the carrying amount is confirmed by the year's or the next year's dividends.
        following = (lines.get('preferred_dividends') or {}).get('values', {}).get(str(int(year) + 1))
        carrying = _dec(source.get('carrying_value') or 0)
        if source.get('liquidation_preference') and preferred and carrying * 100 < _dec(preferred) and \
                not (dividends and _dec(dividends) > 0) and not (following and _dec(following) > 0):
            checks.fail('preferred_claim', 'preferred_stock', year, f'a liquidation preference of {preferred:,} against a carrying '
                                                                    f'amount of {carrying:,}, with no preferred dividends to confirm it')
        else:
            checks.ok()
        # A captive finance arm's debt is flagged.
        debt_source = (lines.get('total_debt') or {}).get('sources', {}).get(year) or {}
        if expected == 'captive_finance' and (lines.get('total_debt') or {}).get('values', {}).get(year):
            if debt_source.get('captive_finance_debt') or debt_source.get('face_check', {}).get('status') == 'unavailable':
                checks.ok()
            else:
                checks.fail('captive_finance', 'total_debt', year, 'consolidated debt of a captive-finance manufacturer is not flagged')
    check_self_consistency(checks, calendar, lines, read, payload_gaap, annual.get('restatements'))
    check_second_reading(checks, calendar, lines, read, payload_gaap, annual)
    # One cash tax rate for ROIC: history's deferred tax is the one the run's reported history (evidence_tables) reads, so
    # a workbook's Historicals and the run's median return tie (Apple: 1.531 against 1.484 before the parts were summed).
    from investmentideas import evidence_tables
    for entry in calendar:
        year = str(entry['fiscal_year'])
        revenue = (lines.get('revenue') or {}).get('values', {}).get(year)
        if revenue is None or not payload_gaap:
            continue
        run_row = evidence_tables._roic_inputs(payload_gaap, {'start': entry['start'], 'end': entry['end'], 'currency':
                                                              (annual.get('currency') or 'USD'), 'revenue': revenue},
                                               result.get('as_of'))
        mine = (lines.get('deferred_tax_expense') or {}).get('values', {}).get(year)
        source = (lines.get('deferred_tax_expense') or {}).get('sources', {}).get(year) or {}
        theirs = run_row.get('deferred_tax_expense')
        if mine is None and theirs is None or (mine is not None and theirs is not None and _near(mine, theirs)):
            checks.ok()
            continue
        if mine is not None and theirs is not None and history.change_kind(
                {'value': mine, 'filed': ''}, {'value': theirs, 'filed': ''}, 'money', []) == 'rounding':
            checks.ok()      # history keeps the more precise reading where a later filing only rounded it
            continue
        if mine is not None and theirs is None and source.get('registrant_cik'):
            checks.ok()      # a predecessor registrant's filing, which the run's record does not hold
            continue
        _, _, their_filed = evidence_tables._duration(payload_gaap, roic.DURATIONS['deferred_tax_expense'], entry['start'],
                                                      entry['end'], annual.get('currency') or 'USD', result.get('as_of'))
        if mine is not None and their_filed and (source.get('filed') or '') > their_filed:
            # The latest filing presents only the parts (GE's 2019, recast): history keeps that restatement; the run's
            # record reads an older filing's total first. Stated, not a contradiction of the rule.
            checks.notes.append(f'deferred tax {year}: history {mine} from {source.get("accession")} (filed {source.get("filed")}), '
                                f'the reported history {theirs} from a filing of {their_filed}')
            checks.ok()
            continue
        checks.fail('same_basis', 'deferred_tax_expense', year, f'history {mine} against the reported history {theirs}')
    # face_checks counts equal the per-year statuses.
    reported = annual.get('face_checks') or {}
    for name in HEADLINE_BALANCE:
        mine = {key: count for key, count in summary[name].items() if key not in ('none',)}
        theirs = {key: count for key, count in (reported.get(name) or {}).items()}
        own_gaps = mine.pop('gap', 0)
        theirs_gaps = theirs.pop('gap', 0) + theirs.pop('unchecked', 0)
        if {key: value for key, value in mine.items() if key != 'unavailable'} != {key: value for key, value in theirs.items() if key != 'unavailable'}:
            checks.fail('summary_honest', name, None, f'face_checks {reported.get(name)} against the per-year statuses {dict(summary[name])}')
        else:
            checks.ok()
    return checks.result()


# The collector's own warnings: a figure the panel's independent check disagrees with must carry one on that line and year.
PARTS_OF_TOTALS = (('operating_lease_liability', ('operating_lease_current', 'operating_lease_noncurrent')),
                   ('finance_lease_liability', ('finance_lease_current', 'finance_lease_noncurrent')))
EXCHANGEABLE_OUTSTANDING = re.compile(r'Exchangeable\w*Shares?Outstanding$', re.I)
NO_ECONOMIC_RIGHTS = re.compile(r'Voting|Proxy', re.I)
ARM_DEBT_NAMES = re.compile(r'NonRecourse|Securitiz|AssetBacked|ReceivablesBacked|WarehouseFacilit|FinanceSubsidiar|FinancingSubsidiar', re.I)
# Lines read from the statement that presents them (an equity statement's opening balance is a presentation of equity).
STATEMENT_CHOSEN = frozenset({'equity', 'equity_including_noncontrolling', 'noncontrolling_interest', 'preferred_stock',
                              'preferred_stock_liquidation_preference', 'shares_outstanding'})
SPLIT_RATIOS = (2, 3, 4, 5, 6, 7, 8, 10, 15, 20, 25, 30, 40, 50, 100, 1.25, 1.5, 4 / 3, 5 / 3, 2.5)


def _warned(lines, name, year, *invariants):
    return any(item.get('invariant') in invariants for item in (((lines.get(name) or {}).get('warnings')) or {}).get(year, []))


def _presents(face, day):
    """Whether the balance sheet's own column count (not history's date rule) has values for ``day``."""
    own = _plain_value_count(face, face.get('report_date') or day)
    return not own or _plain_value_count(face, day) >= PRESENTED_COLUMN_SHARE * own


def _half_unit_of(value):
    value = _dec(value)
    if value != value.to_integral_value() or value == 0:
        return Decimal('0.5')
    number, zeros = abs(int(value)), 0
    while number % 10 == 0 and zeros < 15:
        number //= 10
        zeros += 1
    return Decimal(10) ** zeros / 2


def check_self_consistency(checks, calendar, lines, read, gaap, restatements=()):
    """The collector's output must agree with itself and with independent anchors, or say where it does not (a warning on
    that line and year):

      total_vs_parts   a lease total equals the sum of its own current and noncurrent parts (within their rounding)
      share_class      every exchangeable class the balance sheet presents beside common is in the count, or the line says why not
      share_anchor     the count agrees with the year's weighted basic shares to what buybacks and issuance explain
      face_value       any instant line read from company facts comes from a filing whose balance sheet presents the date
      honest_basis     a captive finance arm's debt is not said to be missing from the face when a face line names it
      basis_mix        a balance line read from a filing earlier than the one whose restated revenue the year uses carries a warning
      restricted_holding / debt_parts / share_pairing   cash holds nothing the balance sheet labels restricted or retained; total debt agrees
                       with the balance sheet's debt lines; no paired class with no earnings per share is counted beside its noncontrolling interest
    """
    values = lambda name: (lines.get(name) or {}).get('values') or {}
    for entry in calendar:
        year, day = str(entry['fiscal_year']), entry['end']
        for total, parts in PARTS_OF_TOTALS:
            value, figures = values(total).get(year), [values(part).get(year) for part in parts]
            if value is None or any(figure is None for figure in figures) or sum(_dec(figure) for figure in figures) <= 0:
                continue
            added = sum(_dec(figure) for figure in figures)
            slack = max(Decimal(1), Decimal('0.002') * abs(_dec(value)), sum(_half_unit_of(figure) for figure in figures + [value]))
            if abs(_dec(value) - added) <= slack or _warned(lines, total, year, 'total_vs_parts'):
                checks.ok()
            else:
                checks.fail('total_vs_parts', total, year, f'{value:,} is not the sum of {" + ".join(parts)} ({added:,}) for the same date, '
                                                          'and the line carries no warning')
        # Shares: classes and anchor.
        count = values('shares_outstanding').get(year)
        source = ((lines.get('shares_outstanding') or {}).get('sources') or {}).get(year) or {}
        if count:
            faces = [face for face in read.values() if 'balance' in (face.get('statements') or {}) and history.face_has_period(face, day)]
            extra, common = Decimal(0), None
            # Exchangeable classes tagged by class of stock (Molson Coors' Class A and Class B exchangeable shares) are in the count, or the
            # line says why not.
            for face in sorted(faces, key=lambda item: item.get('filed') or '', reverse=True)[:1]:
                by_class = sum((_dec(value) for concept, value in history.exchangeable_shares(face, day) if '#' in concept), Decimal(0))
                parts = source.get('parts') or {}
                if by_class and not any(key.startswith('exchangeable_') for key in parts) and not source.get('exchangeable_not_added') and \
                        not _warned(lines, 'shares_outstanding', year, 'share_anchor', 'unit_claim', 'share_class'):
                    checks.fail('share_class', 'shares_outstanding', year,
                                f'{count:,} leaves out the {by_class:,} exchangeable shares the balance sheet presents by class, and the line states no reason')
                elif by_class:
                    checks.ok()
            for face in sorted(faces, key=lambda item: item.get('filed') or '', reverse=True):
                index = face.get('_index')
                for kind in ('balance_parenthetical', 'balance'):
                    for line in ((face.get('statements') or {}).get(kind) or {}).get('lines', []):
                        concept = line['concept']
                        if EXCHANGEABLE_OUTSTANDING.search(_local(concept)) and not NO_ECONOMIC_RIGHTS.search(_local(concept)):
                            cell = index.plain.get((concept, (None, day))) if index else None
                            if cell and cell[1] == 'shares' and cell[0] and cell[0] > 0:
                                extra = max(extra, _dec(cell[0]))
                                cell = index.plain.get(('us-gaap:CommonStockSharesOutstanding', (None, day)))
                                common = _dec(cell[0]) if cell else common
                if extra:
                    break
            if extra and common and _dec(count) < (common + extra) * Decimal('0.999') and not source.get('exchangeable_not_added') \
                    and not _warned(lines, 'shares_outstanding', year, 'share_anchor'):
                checks.fail('share_class', 'shares_outstanding', year,
                            f'{count:,} leaves out the {extra:,} exchangeable shares the balance sheet presents beside {common:,} common, '
                            'and the line states no reason')
            elif extra:
                checks.ok()
            weighted = None
            for concept in ('WeightedAverageNumberOfSharesOutstandingBasic', 'WeightedAverageNumberOfShareOutstandingBasicAndDiluted'):
                rows = [row for row in (((gaap.get(concept) or {}).get('units') or {}).get('shares') or [])
                        if row.get('end') == day and row.get('start') == entry['start'] and row.get('val')]
                if rows:
                    weighted = float(max(rows, key=lambda row: row['filed'])['val'])
                    break
            if weighted:
                # Units counted as converted are not in the weighted basic shares (which count the earning classes only).
                def earning(figure, source_):
                    converted = sum((float(v) for v in ((source_ or {}).get('parts') or {}).get('units_counted_as_converted', {}).values()), 0.0)
                    return float(figure) - converted
                prior_source = ((lines.get('shares_outstanding') or {}).get('sources') or {}).get(str(int(year) - 1))
                prior_raw = values('shares_outstanding').get(str(int(year) - 1))
                count = earning(count, source)
                ratio, prior = weighted / float(count), (earning(prior_raw, prior_source) if prior_raw else None)
                has_prior = bool(prior) and .6 < float(prior) / float(count) < 1 / .6
                low = (min(float(prior), float(count)) if has_prior else float(count)) * (.96 if has_prior else .95)
                high = (max(float(prior), float(count)) if has_prior else float(count)) * (1.02 if has_prior else 1.05)
                scaled = any(abs(ratio / scale - 1) <= .1 for scale in (1e-3, 1e-6, 1e3, 1e6))
                split = any(abs(ratio / factor - 1) <= .08 or abs(ratio * factor - 1) <= .08 for factor in SPLIT_RATIOS)
                if low <= weighted <= high or scaled or split or _warned(lines, 'shares_outstanding', year, 'share_anchor'):
                    checks.ok()
                else:
                    checks.fail('share_anchor', 'shares_outstanding', year,
                                f'{count:,} against the year\'s weighted basic shares {weighted:,.0f} ({ratio - 1:+.1%}); no range of the prior '
                                'and this year-end count explains it, and the line carries no warning')
        # Every other balance figure comes from a filing whose balance sheet presents the date.
        for name, line in lines.items():
            if line.get('kind') != 'instant' or name in STATEMENT_CHOSEN or name in HEADLINE_BALANCE:
                continue
            source = (line.get('sources') or {}).get(year) or {}
            face = read.get(source.get('accession'))
            if not face or not source.get('concept') or 'balance' not in (face.get('statements') or {}):
                continue
            presented = {item['concept'] for item in ((face['statements'].get('balance')) or {}).get('lines', [])}
            if not any(concept in presented for concept in source['concept'].split(' + ')) or _presents(face, day):
                continue
            if any(_presents(other, day) and 'balance' in (other.get('statements') or {}) and history.face_has_period(other, day)
                   for other in read.values()) and not _warned(lines, name, year, 'unpresented_balance'):
                checks.fail('face_value', name, year, f'read from {source["accession"]}, whose balance sheet does not present {day}, while '
                                                      'another filing\'s balance sheet does')
            else:
                checks.ok()
        # A balance line on the pre-restatement basis of income lines restated later says so.
        # Revenue is the test of a changed scope (a reclassification of operating or pretax income leaves the balance sheet as
        # it was); share counts and preferred stock are not moved by a recast.
        restated = [item for item in restatements or () if item.get('line') == 'revenue'
                    and str(item.get('fiscal_year')) == year and item.get('kind') == 'restatement' and item.get('value_used') is not None]
        for name, line in lines.items():
            if not restated or line.get('kind') != 'instant' or year not in (line.get('values') or {}) or \
                    history.BASIS_UNMOVED_LINES.match(name):
                continue
            source = line['sources'].get(year) or {}
            accession = source.get('filing') or source.get('accession')
            filed = source.get('filed') or (read.get(accession) or {}).get('filed')
            if not filed:
                continue
            moved = []
            for item in restated:
                before = [version for version in item.get('versions') or () if (version.get('filed') or '9') <= filed]
                after = [version for version in item.get('versions') or () if (version.get('filed') or '') > filed]
                used, have = item['value_used'], values('revenue').get(year) if item['line'] == 'revenue' else None
                if before and after and abs(_dec(before[-1]['value']) - _dec(used)) >= abs(_dec(used)) * Decimal('0.01') and \
                        not (have is not None and abs(_dec(before[-1]['value']) - _dec(have)) <= abs(_dec(have)) * Decimal('0.01')):
                    moved.append(item['line'])
            if moved and not _warned(lines, name, year, 'basis_mix'):
                checks.fail('basis_mix', name, year, f'read from {accession} (filed {filed}), before the filing whose restated {", ".join(moved)} '
                                                    'the year uses, and the line carries no warning')
            else:
                checks.ok()
        _check_cash_parts(checks, year, day, lines, read)
        _check_debt_parts(checks, year, day, lines, read)
        _check_share_pairing(checks, year, day, lines, read)
        # The basis is true about the face.
        debt = (lines.get('total_debt') or {}).get('sources', {}).get(year) or {}
        captive = debt.get('captive_finance_debt')
        face = read.get(debt.get('filing'))
        if captive is not None and captive.get('value') is None and face is not None:
            named = sorted(item['concept'] for item in _face_lines_of(face) if ARM_DEBT_NAMES.search(_local(item['concept'])) and
                           (_read(face, item['concept'], day)[0] or 0) not in (0, 'error'))
            if named:
                checks.fail('honest_basis', 'total_debt', year,
                            f'the basis says the finance arm\'s debt is not separable, but the balance sheet presents {named} and the '
                            'line carries no value for it')
            else:
                checks.ok()


LEASE_CONCEPT = re.compile(r'Lease')
LEASE_DEBT_WORDS = re.compile(r'Debt|Borrowing|Notes|Loans?|CommercialPaper|Bonds|Debentures|CreditFacilit|LineOfCredit')
SHORT_LINE = re.compile(r'^(?:ShortTermBorrowings|ShortTermDebt|DebtCurrent|ShortTermBankLoansAndNotesPayable|CommercialPaper|'
                        r'OtherShortTermBorrowings|NotesPayableCurrent|LinesOfCreditCurrent)$')
NOTE_CURRENT = re.compile(r'^(?:LongTermDebtCurrent|LongTermDebtAndCapitalLeaseObligationsCurrent|LongTermNotesPayableCurrent|'
                          r'DebtInstrumentCarryingAmountCurrent)$')


def _filed_key(item):
    return (item.get('filed') or '', item.get('accession') or '')


def _latest_presenting(read, entry):
    """The latest face whose income statement presents the fiscal year as a column (history.income_presents), or None."""
    period = (entry['start'], entry['end'])
    faces = [face for face in read.values() if (face.get('statements') or {}).get('income') and history.income_presents(face, period)]
    return max(faces, key=_filed_key) if faces else None


def check_second_reading(checks, calendar, lines, read, gaap, annual):
    """The invariants review 8 found missing: each of its blockers would have failed one of them.

      lease_not_debt      no lease-only line (an operating or a combined operating-and-finance lease) is in total debt, whose basis
                          leaves leases out
      pretax_on_face      pretax income is the income statement's line labelled income before taxes (a concept that adds
                          equity-method earnings is another figure)
      latest_statement    an income line is the latest statement presenting the year, or the line carries a warning
      revenue_total       revenue is the statement's revenue total, not the gross line it takes excise taxes or allowances from
      same_entity         a balance line is not read from a filing whose balance sheet presents the date with other totals than a
                          later filing's (a reverse merger's shell), and no noncontrolling interest is the filer's own stock
      split_ratio         every split the record applies is a stock split's ratio, and a share figure filed before a recast that
                          is no split carries a warning
      treasury_net        a count the balance sheet labels net of treasury shares has none taken off
      share_pairing       classes the weighted shares leave out are not counted while their noncontrolling interest is deducted
      captive_member      a captive arm's member is an entity, not a debt instrument
    """
    values = lambda name: (lines.get(name) or {}).get('values') or {}
    sources = lambda name, year: ((lines.get(name) or {}).get('sources') or {}).get(year) or {}
    for entry in calendar:
        year, day = str(entry['fiscal_year']), entry['end']
        period = (entry['start'], entry['end'])
        # lease_not_debt
        debt = sources('total_debt', year)
        if values('total_debt').get(year) is not None and debt.get('face_lines'):
            bad = [item['concept'] for item in debt['face_lines']
                   if LEASE_CONCEPT.search(_local(item['concept'])) and not LEASE_DEBT_WORDS.search(_local(item['concept']))]
            # A finance or capital lease line the figure says it includes (CarMax's 'finance and capital lease obligations') is stated; an
            # operating lease, or a lease line the figure does not say it includes, is not debt.
            stated = bool(debt.get('includes_finance_leases')) and not any(re.search(r'Operating', _local(c)) for c in bad)
            if bad and not stated and not _warned(lines, 'total_debt', year, 'lease_in_debt'):
                checks.fail('lease_not_debt', 'total_debt', year, f'{bad} is a lease line in a total that leaves leases out, and the line '
                                                                    'carries no warning')
            else:
                checks.ok()
        # captive_member
        captive = debt.get('captive_finance_debt') or {}
        for item in debt.get('face_lines') or []:
            axis = (item.get('members') or {}).get('axis') or ''
            if captive.get('members') and set((item.get('members') or {}).get('members') or {}) & set(captive['members']) and \
                    history.INSTRUMENT_AXES.search(_local(axis)):
                checks.fail('captive_member', 'total_debt', year, f'{sorted(captive["members"])} on {axis} is a debt instrument, not an entity')
        # pretax_on_face and latest_statement
        latest = _latest_presenting(read, entry)
        pretax = values('pretax_income').get(year)
        if latest is not None and pretax is not None:
            source = sources('pretax_income', year)
            candidates = history._pretax_candidates(latest, period) if _filed_key(latest) >= (source.get('filed') or '', source.get('accession') or '') else []
            figures = {value for _, value in candidates}
            if figures and not any(history._same_figure(pretax, value) for value in figures) and \
                    not _warned(lines, 'pretax_income', year, 'pretax_on_face'):
                checks.fail('pretax_on_face', 'pretax_income', year,
                            f'{pretax:,} is not the income statement line labelled income before taxes of {latest["accession"]} '
                            f'({sorted(figures)}), and the line carries no warning')
            elif figures:
                checks.ok()
        for name in ('operating_income', 'income_tax_expense'):
            value, source = values(name).get(year), sources(name, year)
            if latest is None or value is None or not source.get('concept') or latest['accession'] == source.get('accession') or \
                    _filed_key(latest) <= (source.get('filed') or '', source.get('accession') or ''):
                continue
            if source['concept'] not in (history._face_concepts(latest, 'income') or ()):
                continue
            found = history._income_value(latest, source['concept'], period)
            if found is None:
                continue
            if history._same_figure(value, found) or _warned(lines, name, year, 'latest_statement'):
                checks.ok()
            else:
                checks.fail('latest_statement', name, year, f'{value:,} from {source.get("accession")}; the latest statement presenting the '
                                                            f'year, {latest["accession"]}, presents {_dec(found):,}, and the line carries no warning')
        # revenue_total
        revenue, source = values('revenue').get(year), sources('revenue', year)
        if revenue is not None:
            for face in sorted((f for f in read.values() if history.income_presents(f, period)), key=_filed_key, reverse=True)[:1]:
                statement = (face.get('statements') or {}).get('income') or {}
                ordered = sorted(statement.get('lines') or [], key=lambda line: line['position'])
                net = history._net_of_deductions(face, ordered, period)
                if net is None:
                    continue
                if history._same_figure(revenue, net['value']) or _warned(lines, 'revenue', year, 'revenue_total'):
                    checks.ok()
                else:
                    checks.fail('revenue_total', 'revenue', year, f'{revenue:,} against the statement\'s revenue total {net["value"]:,} '
                                                                f'({net["basis"]}) in {face["accession"]}')
        # same_entity
        later = None
        for name in ('total_debt', 'cash_and_current_investments', 'preferred_stock'):
            source = sources(name, year)
            accession = source.get('filing') or source.get('accession')
            faces_for = sorted((f for f in read.values() if (f.get('statements') or {}).get('balance') and history.face_has_period(f, day)),
                               key=_filed_key, reverse=True)
            if not accession or not faces_for or values(name).get(year) is None:
                continue
            later = faces_for[0]
            used = read.get(accession)
            if used is None or used['accession'] == later['accession']:
                continue
            if history._basis_changed(later, used, day) and not _warned(lines, name, year, 'recast_basis', 'unpresented_balance', 'basis_mix'):
                checks.fail('same_entity', name, year, f'read from {accession}, whose balance sheet presents {day} with other totals than '
                                                      f'{later["accession"]}\'s (a change of reporting entity), and the line carries no warning')
            else:
                checks.ok()
        source = sources('noncontrolling_interest', year)
        face = read.get(source.get('filing') or source.get('accession'))
        labels = {line['concept']: line.get('text') or '' for line in _face_lines_of(face)} if face else {}
        for item in source.get('face_lines') or []:
            text = labels.get(item['concept'], '')
            if text and history.OWN_STOCK_LABEL.search(text) and not history.NONCONTROLLING_LABEL.search(text):
                checks.fail('same_entity', 'noncontrolling_interest', year, f'{item["concept"]} is labelled {text!r}: the filer\'s own stock, not '
                                                                          'a noncontrolling interest')
        # treasury_net
        shares = sources('shares_outstanding', year)
        face = read.get(shares.get('filing')) if shares.get('filing') else None
        if face and re.search(r'Issued less treasury', shares.get('derived') or ''):
            net = [line.get('text') for kind in ('balance', 'balance_parenthetical')
                   for line in ((face.get('statements') or {}).get(kind) or {}).get('lines', [])
                   if history.NET_OF_TREASURY.search(line.get('text') or '') and re.search(r'outstanding|issued', line.get('text') or '', re.I)]
            if net and not _warned(lines, 'shares_outstanding', year, 'treasury_choice'):
                checks.fail('treasury_net', 'shares_outstanding', year, f'treasury shares are taken off a count the balance sheet labels {net[0]!r}')
            else:
                checks.ok()
        _check_share_classes(checks, year, day, lines, read, annual.get('splits') or ())
    # split_ratio
    for item in annual.get('splits') or []:
        if history.exact_split_ratio(item['factor']) is None:
            checks.fail('split_ratio', 'shares_outstanding', None, f'a split of {item["factor"]:.4f} first filed {item["first_filed_on_new_basis"]} '
                                                                  'is not a stock split\'s ratio: a restatement applied as a split')
        else:
            checks.ok()
    # split_missed: a restatement of one period by a split's ratio, between two filings, is a split the record applies: some split event
    # of the annual record lies between the two filings (HEICO's five-for-four of 2017 was missed).
    events = [item['first_filed_on_new_basis'] for item in annual.get('splits') or []]
    seen = set()
    for earlier, filed, factor, old, new, _ in (history._restatement_pairs(gaap) if gaap else []):
        if history.exact_split_ratio(factor, old, new) and (earlier, filed) not in seen:
            seen.add((earlier, filed))
            if any(earlier < date <= filed for date in events):
                checks.ok()
            else:
                checks.fail('split_missed', 'shares_outstanding', None,
                            f'a restatement by {factor:.4f} (a split\'s ratio) between the filings of {earlier} and {filed} has no split event of the record between them')
    recasts = history.recast_events(gaap) if gaap else []
    if recasts:
        for name in ('shares_outstanding', 'diluted_shares'):
            for year, source in ((lines.get(name) or {}).get('sources') or {}).items():
                filed = source.get('filed')
                if filed and any(date > filed for date, _ in recasts) and not _warned(lines, name, year, 'share_basis', 'recast_basis'):
                    checks.fail('split_ratio', name, year, f'filed {filed}, before a recast of share counts by {recasts[0][1]:g} that is no stock '
                                                           f'split ({recasts[0][0]}), and the line carries no warning')
                else:
                    checks.ok()


def _check_share_classes(checks, year, day, lines, read, splits=()):
    """share_pairing for a count of classes with no earnings per share by class: the weighted basic shares say which classes
    earn; a class they leave out is counted as converted (and the noncontrolling line says its claim is in the count), left out
    (and the line says so), or the lines warn."""
    source = ((lines.get('shares_outstanding') or {}).get('sources') or {}).get(year) or {}
    parts = source.get('parts') or {}
    classes = {key[len('outstanding_'):]: value['value'] for key, value in parts.items() if key.startswith('outstanding_') and isinstance(value, dict)}
    classes.update({key: value for key, value in (parts.get('left_out') or {}).items()})
    if len(classes) < 2:
        return
    face = read.get(source.get('filing'))
    if face is None or history.class_earnings_per_share(face, day):
        return
    if any(item['first_filed_on_new_basis'] > (face.get('filed') or '') for item in splits):
        return      # the weighted shares are on a later split's basis than the count: they cannot say which classes earn
    nci = ((lines.get('noncontrolling_interest') or {}).get('values') or {}).get(year)
    if not nci:
        return
    references = {name: {'value': ref['value']} for name, ref in ((source.get('share_checks') or {}).items())
                  if name in ('weighted_basic', 'weighted_basic_and_diluted') and isinstance(ref, dict) and ref.get('value')} or None
    decided = history._earning_classes({name: Decimal(str(value)) for name, value in classes.items()}, references or {},
                                       sum((Decimal(str(value)) for _, value in history.exchangeable_shares(face, day)), Decimal(0)))
    marked = (((lines.get('noncontrolling_interest') or {}).get('sources') or {}).get(year) or {}).get('units_claim_in_share_count')
    held = (((lines.get('noncontrolling_interest') or {}).get('sources') or {}).get(year) or {}).get('holders_not_in_share_count')
    if _warned(lines, 'shares_outstanding', year, 'unit_claim', 'share_anchor') and _warned(lines, 'noncontrolling_interest', year, 'unit_claim'):
        checks.ok()
    elif decided and decided[0] == 'classes' and decided[1] != set(classes):
        if (parts.get('units_counted_as_converted') and marked) or (parts.get('left_out') and held):
            checks.ok()
        else:
            checks.fail('share_pairing', 'shares_outstanding', year,
                        f'the weighted basic shares count only {sorted(decided[1])} of {sorted(classes)}, and the count and the noncontrolling '
                        f'interest of {nci:,} do not say whether the other classes are counted as converted or left out')
    elif decided and decided[0] == 'ambiguous':
        checks.fail('share_pairing', 'noncontrolling_interest', year,
                    f'{decided[1]} A noncontrolling interest of {nci:,} is carried, and the line carries no unit_claim warning')
    else:
        checks.ok()


def _check_cash_parts(checks, year, day, lines, read):
    """restricted_holding: no line of cash and current investments is one the balance sheet labels restricted, retained,
    pledged or held for risk retention (Carvana's beneficial interests in securitizations), unless the line warns."""
    source = ((lines.get('cash_and_current_investments') or {}).get('sources') or {}).get(year) or {}
    face = read.get(source.get('filing'))
    if not face or not source.get('face_lines'):
        return
    texts = {item['concept']: item.get('text') or '' for item in _face_lines_of(face)}
    named = [item['concept'] for item in source['face_lines'] if history.RESTRICTED_HOLDING_LABEL.search(texts.get(item['concept'], ''))]
    if named and not _warned(lines, 'cash_and_current_investments', year, 'restricted_in_cash') and \
            not any(item.get('subtracted') for item in source['face_lines']):
        checks.fail('restricted_holding', 'cash_and_current_investments', year,
                    f'the figure includes {named}, which the balance sheet labels restricted, retained or pledged, and the line carries no warning')
    else:
        checks.ok()


def _check_debt_parts(checks, year, day, lines, read):
    """debt_parts: total debt is not above the sum of the balance sheet's own debt lines by an amount a presented current line
    already holds (a note amount counted twice), and is not short of a liabilities line whose label says debt due within a year."""
    debt = (lines.get('total_debt') or {}).get('sources', {}).get(year) or {}
    value = ((lines.get('total_debt') or {}).get('values') or {}).get(year)
    face = read.get(debt.get('filing'))
    if not face or not value or not debt.get('face_lines') or 'balance' not in (face.get('statements') or {}):
        return
    used = {item['concept'] for item in debt['face_lines']}
    parts, current, missing = Decimal(0), Decimal(0), []
    for line in _face_lines_of(face):
        if line.get('section') != 'liabilities':
            continue
        got, members = _read(face, line['concept'], day)
        if got in (None, 'error') or not _dec(got):
            continue
        if history.debt_line_kind(line) == 'debt':
            parts += _dec(got)
            if history._debt_standard_line(line) == 'short_term_debt':
                current += _dec(got)
        if line['concept'] not in used and history.current_debt_by_label(line) and not members and \
                not history.lease_only_label(line) and not history.FACE_LEASE_ONLY.search(_local(line['concept'])):
            missing.append((line['concept'], _dec(got)))
    if _warned(lines, 'total_debt', year, 'debt_parts'):
        return
    if missing:
        checks.fail('debt_parts', 'total_debt', year, f'the balance sheet presents {missing}, a line labelled as debt due within a year, '
                                                      'that is not in the figure, and the line carries no warning')
    elif parts and _dec(value) > parts * Decimal('1.0005') + 1 and _dec(value) - parts <= current * Decimal('1.0005') + 1:
        checks.fail('debt_parts', 'total_debt', year, f'{value:,} exceeds the sum of the balance sheet\'s debt lines ({parts:,}) by '
                                                      f'{_dec(value) - parts:,}, no more than its presented current debt: counted twice')
    else:
        checks.ok()


def _check_share_pairing(checks, year, day, lines, read):
    """share_pairing: a share count made of classes presented by class does not include a class with no earnings per share
    (an Up-C's voting-only class) while the noncontrolling interest is also carried."""
    source = ((lines.get('shares_outstanding') or {}).get('sources') or {}).get(year) or {}
    parts = source.get('parts') or {}
    if not any(key.startswith('outstanding_') for key in parts) or len([key for key in parts if key.startswith('outstanding_')]) < 2:
        return
    face = read.get(source.get('filing'))
    eps = history.class_earnings_per_share(face, day) if face else {}
    if not eps:
        return
    classes = [key[len('outstanding_'):] for key in parts if key.startswith('outstanding_')]
    silent = [name for name in classes if not any(_local(member) == name for member in eps)]
    nci = ((lines.get('noncontrolling_interest') or {}).get('values') or {}).get(year)
    marked = ((lines.get('noncontrolling_interest') or {}).get('sources') or {}).get(year, {}).get('units_claim_in_share_count')
    if silent and nci and parts.get('units_counted_as_converted') and marked:
        checks.ok()      # counted as converted, and the noncontrolling line says the claim is in the count
    elif silent and nci and not _warned(lines, 'shares_outstanding', year, 'share_anchor'):
        checks.fail('share_pairing', 'shares_outstanding', year,
                    f'the count includes {silent}, with no earnings per share, while a noncontrolling interest of {nci:,} is carried: '
                    'the same holders\' claim is counted twice')
    else:
        checks.ok()


INCOME_FACE = {'revenue': re.compile(r'^(?:Revenues|RevenuesNetOfInterestExpense|RevenueFromContractWithCustomer\w*|SalesRevenueNet|'
                                     r'SalesRevenueGoodsNet|RegulatedAndUnregulatedOperatingRevenue)$'),
               'net_income': re.compile(r'^(?:NetIncomeLoss|ProfitLoss)$')}


def _income_presented(face, name, entry):
    """{concept: value} the face income statement presents for the year under the line's main concepts."""
    statement = (face.get('statements') or {}).get('income') or {}
    out = {}
    for line in statement.get('lines') or []:
        if not INCOME_FACE[name].search(_local(line['concept'])):
            continue
        for (concept, period), item in face['_index'].plain.items():
            if concept == line['concept'] and period[1] == entry['end'] and period[0] and history._annual(period[0], period[1]):
                out[concept] = item[0]
    return out


def _check_income_gap(checks, name, year, entry, faces, result):
    """A revenue or net income gap is a violation where the latest income statement presenting the year shows the line
    under one of the line's own concepts (one value) and the issuer is not a bank, insurer or broker."""
    if (result.get('issuer_kind') or {}).get('financial'):
        return
    latest = None
    for face in faces.values():
        found = _income_presented(face, name, entry)
        if found and (latest is None or (face.get('filed') or '') > (latest[0].get('filed') or '')):
            latest = (face, found)
    if latest and len(set(latest[1].values())) == 1:
        checks.fail('face_value', name, year, f'a gap, but the income statement of {latest[0]["accession"]} presents '
                                              f'{latest[1]} for the year')


def _check_value(checks, name, year, day, value, source, faces, gaap, lines, entry, result_dei=None):
    status = (source.get('face_check') or {}).get('status')
    # Absent is never zero.
    if _dec(value) == 0 and name in HEADLINE_BALANCE + HEADLINE_INCOME:
        zero_line = any(_dec(item.get('value')) == 0 for item in source.get('face_lines') or []) or \
            any(_dec(part.get('value')) == 0 for part in (source.get('parts') or {}).values())
        if name == 'total_debt':
            carried = _companyfacts_instant(gaap, COMPANYFACTS_DEBT, day)
            if carried:
                checks.fail('absent_is_not_zero', name, year, f'zero while company facts carry {carried}')
            elif not (source.get('zero_basis') or zero_line):
                checks.fail('absent_is_not_zero', name, year, 'zero with no stated basis')
            else:
                checks.ok()
        elif name == 'preferred_stock':
            carried = _companyfacts_instant(gaap, history.PREFERRED_BALANCES + ('PreferredStockLiquidationPreferenceValue',), day)
            if carried and not zero_line:
                checks.fail('absent_is_not_zero', name, year, f'zero while the record carries {carried}')
            elif not (source.get('zero_basis') or zero_line):
                checks.fail('absent_is_not_zero', name, year, 'zero with no stated basis')
            else:
                checks.ok()
        elif name == 'shares_outstanding':
            checks.fail('absent_is_not_zero', name, year, 'a share count of zero, whatever its parts say')
        elif not zero_line:
            checks.fail('absent_is_not_zero', name, year, 'zero with no face line reported as zero')
    filing = source.get('filing') or source.get('accession')
    face = faces.get(filing) if filing else None
    if filing and face is None and (source.get('face_lines') is not None or status in ('on_face', 'face_only')):
        # No silent pass: a value cites a face statement the panel cannot read.
        checks.fail('checked', name, year, f'the face statements of {filing}, which the value cites, could not be read by the panel')
    if name in HEADLINE_BALANCE and source.get('face_lines') is not None and face is not None:
        if source.get('statement_kind', 'balance') == 'balance':
            _check_presented_column(checks, name, year, day, source, face)   # an equity figure may cite an equity statement
        _check_face_lines(checks, name, year, day, value, source, face, faces)
        if name == 'total_debt':
            _check_label_debt(checks, year, day, value, source, face)
    elif name in HEADLINE_BALANCE and status not in (None, 'unavailable', 'restated_later', 'tied', 'replaced', 'face_only'):
        checks.fail('face_value', name, year, f'face check {status!r} without face lines')
    if name in HEADLINE_INCOME and status in ('on_face', 'face_only') and face is not None:
        concept = source.get('concept')
        statement = face['statements'].get('income') or {}
        presented = {line['concept'] for line in statement.get('lines') or []}
        # A statement that presents 'Net income' as net income available to common stockholders (SiriusXM's) presents the line.
        as_common = concept == 'us-gaap:NetIncomeLoss' and 'us-gaap:NetIncomeLossAvailableToCommonStockholdersBasic' in presented and \
            not presented & {'us-gaap:NetIncomeLoss', 'us-gaap:ProfitLoss'}
        if concept and concept.split(' ')[0] not in presented and 'ProfitLoss' not in concept and not as_common:
            checks.fail('face_value', name, year, f'{concept} is not on the income statement of {filing}')
        else:
            own = face['_index'].plain.get((concept, (entry['start'], entry['end'])))
            if own is not None and not _near(own[0], value) and status == 'face_only':
                checks.fail('face_value', name, year, f'{value:,} but the statement of {filing} presents {own[0]}')
            else:
                checks.ok()
    if name in ('revenue', 'net_income') and status in ('on_face', 'face_only', 'unchecked') and source.get('filed'):
        # The latest presented value: no later income statement shows the year differently under the line's concepts.
        for other in faces.values():
            if (other.get('filed') or '') <= source['filed']:
                continue
            shown = {concept: item for concept, item in _income_presented(other, name, entry).items()
                     if concept == source.get('concept') or name == 'revenue'}
            rounding = all(history.change_kind({'value': value, 'filed': ''}, {'value': item, 'filed': ''}, 'money', []) == 'rounding'
                           for item in shown.values())
            if shown and not rounding and not any(_near(item, value) for item in shown.values()) and len(set(shown.values())) == 1:
                checks.fail('latest_value', name, year, f'{value:,} from {filing}, but the later {other["accession"]} '
                                                         f'presents {shown}')
                break
        else:
            checks.ok()
    if name == 'shares_outstanding' and value:
        # Within 15% of a count the filer reports for the time: the cover count within 100 days after the date, or the
        # basic or diluted weighted shares of the year or the next (shares issued in a late acquisition), on any split basis.
        references = []
        for concept in ('WeightedAverageNumberOfSharesOutstandingBasic', 'WeightedAverageNumberOfDilutedSharesOutstanding'):
            for unit, rows in (((gaap.get(concept) or {}).get('units')) or {}).items():
                for row in rows:
                    if unit == 'shares' and row.get('start') and row.get('val') and \
                            0 <= (history._days(day, row['end']) or -1) <= 380:
                        references.append(float(row['val']))
        for key in ('values', 'values_split_adjusted'):
            own = ((lines.get('diluted_shares') or {}).get(key) or {}).get(year)
            if own:
                references.append(float(own))
        for row in (((((result_dei or {}).get('EntityCommonStockSharesOutstanding')) or {}).get('units') or {}).get('shares') or []):
            if row.get('val') and 0 <= (history._days(day, row.get('end')) or -1) <= 100:
                references.append(float(row['val']))
        _check_share_bracket(checks, year, day, value, gaap, result_dei, entry)
        _check_share_equity_statement(checks, year, day, value, source, face, faces, references, [
            float(row['val']) for row in (((((result_dei or {}).get('EntityCommonStockSharesOutstanding')) or {}).get('units') or {})
                                          .get('shares') or []) if row.get('val') and 0 <= (history._days(day, row.get('end')) or -1) <= 100])
        ratios = (1, 1.5, 2, 3, 4, 5, 7, 8, 10, 15, 20, 1000)   # 1000: a reference tagged in thousands
        if references and not any(abs(float(value) / (ref * factor) - 1) <= .15 or abs(float(value) * factor / ref - 1) <= .15
                                  for ref in references for factor in ratios):
            checks.fail('face_value', name, year, f'{value:,} is more than 15% from every cover count and weighted share count '
                                                  f'reported for the time ({sorted(set(int(ref) for ref in references))[:6]})')
        else:
            checks.ok()
    # A restatement of equity keeps its sign and order of size: a later equity statement's figure that flips the sign of
    # the balance sheet's, or is under a tenth of it, is a mis-tagged row (Allstate's -298 for 2020 against 30,217).
    earlier = (source.get('restates_earlier_face') or {}).get('value')
    if name == 'equity' and earlier:
        if ((_dec(earlier) < 0) != (_dec(value) < 0) or abs(_dec(value)) < abs(_dec(earlier)) / 10) and \
                not _warned(lines, 'equity', year, 'recast_basis'):
            checks.fail('latest_value', name, year, f'{value:,} from the equity statement of {filing} restates the balance '
                                                     f'sheet\'s {earlier:,}: a change of sign or of order of size')
        else:
            checks.ok()
    # The latest presented value: a later filing that presents the date differently would have to win.
    if name in ('equity',) and status not in ('unavailable', None) and face is not None:
        for other in faces.values():
            if (other.get('filed') or '') <= (face.get('filed') or ''):
                continue
            later = history.equity_statement_parent(other, day)
            if later and not _near(later['value'], value):
                checks.fail('latest_value', name, year, f'{value:,} from {filing}, but the later {other["accession"]} '
                                                         f'presents {later["value"]:,}')
                break
        else:
            checks.ok()
    if name in ('total_debt', 'cash_and_current_investments') and face is not None and not source.get('latest_face_unreadable'):
        newest = history._face_for(faces, day)
        if newest is not None and newest['accession'] != face['accession']:
            checks.fail('latest_value', name, year, f'read from {face["accession"]}, not the latest balance sheet presenting '
                                                     f'the date ({newest["accession"]})')
        else:
            checks.ok()


# Performance shares of the parent held as temporary equity (AEP's ext:RedeemableNoncontrollingInterestEquityPerformanceShares...) are not a subsidiary's claim.
# The panel's own reading of a label (not the collector's): a temporary-equity line a filer labels as a minority or noncontrolling interest.
NONCONTROLLING_LABEL_PANEL = re.compile(r'noncontrolling|non-controlling|minorit(?:y|ies)\b', re.I)
NONCONTROLLING_CLAIM = re.compile(r'^(?:MinorityInterest|RedeemableNoncontrollingInterest(?!\w*Shares)\w*)$')


def _check_noncontrolling_complete(checks, year, day, lines, faces):
    """complete: every noncontrolling-interest line the balance sheet presents on the date, the equity line and the
    redeemable claims between liabilities and equity, is in the carried noncontrolling interests (a redeemable claim of
    9,055m left out of Disney's 4,680m)."""
    face = history._face_for(faces, day) if faces else None
    if face is None:
        return
    presented, seen = [], set()
    source = ((lines.get('noncontrolling_interest') or {}).get('sources') or {}).get(year) or {}
    covered = set(source.get('lines_covered_by_a_total') or [])     # parts of a total the figure carries (AIG's 8,523 total)
    for line in _face_lines_of(face):
        if line['concept'] in seen or line['concept'] in covered:
            continue
        seen.add(line['concept'])      # one concept presented on two lines (Prologis) is one balance
        labelled = line['concept'].split(':')[-1].startswith(('TemporaryEquity', 'Redeemable')) and \
            NONCONTROLLING_LABEL_PANEL.search(line.get('text') or '') and line.get('section') in ('equity', 'liabilities')
        if history.own_stock_line(line):
            continue      # a SPAC's redeemable Class A stock is the filer's own stock, not a noncontrolling interest
        if NONCONTROLLING_CLAIM.search(_local(line['concept'])) or labelled:
            value, members = _read(face, line['concept'], day)
            if value not in (None, 'error') and not members and _dec(value):
                presented.append((line['concept'], _dec(value)))
    total = sum((value for _, value in presented), Decimal(0))
    carried = ((lines.get('noncontrolling_interest') or {}).get('values') or {}).get(year)
    if not presented:
        checks.ok()
    elif carried is None or total - _dec(carried) > max(abs(total) * Decimal('0.01'), Decimal(1),
                                                         sum((_half_unit_of(value) for _, value in presented), Decimal(0))):
        checks.fail('complete', 'noncontrolling_interest', year,
                    f'the balance sheet presents {", ".join(f"{concept} {value:,}" for concept, value in presented)} ({total:,}), '
                    f'but the carried noncontrolling interests are {carried if carried is None else format(carried, ",")}')
    else:
        checks.ok()


PRESENTED_COLUMN_SHARE = .75


def _plain_value_count(face, day):
    index = face.get('_index')
    concepts = {line['concept'] for line in ((face.get('statements') or {}).get('balance') or {}).get('lines', [])}
    return sum(1 for concept in concepts if index is not None and (concept, (None, day)) in index.plain)


def _check_presented_column(checks, name, year, day, source, face):
    """face_value: the face a balance figure cites presents the date as a column of its balance sheet. Counted here from
    the statement's lines against the report date's own column (not history's own date rule): a date that only the equity
    statement's opening balance or the cash flow statement's closing cash reaches is not a column (CSX's FY2024 10-K reaches
    2022-12-31 with 18 of 34 lines, and its closing cash is not the balance sheet's)."""
    own = _plain_value_count(face, face.get('report_date') or day)
    if not own:
        own = max((_plain_value_count(face, other) for other in {period[1] for _, period in face['_index'].plain if period[0] is None}), default=0)
    here = _plain_value_count(face, day)
    if own and here < PRESENTED_COLUMN_SHARE * own:
        checks.fail('face_value', name, year, f'the cited balance sheet of {face["accession"]} has values for {here} of {own} lines on '
                                              f'{day}: the date is not one of its columns, so a figure read there is not the balance sheet\'s')
    else:
        checks.ok()


EQUITY_COMMON_AXIS = 'StatementEquityComponentsAxis'


def _equity_statement_count(face, day):
    """The common stock column's ending share count in the equity statement on a date (CommonStockMember), or None."""
    statement = ((face or {}).get('statements') or {}).get('equity')
    index = (face or {}).get('_index')
    if not statement or index is None:
        return None
    presented = {line['concept'] for line in statement['lines']}
    for concept in ('us-gaap:CommonStockSharesOutstanding', 'us-gaap:SharesOutstanding'):
        if concept not in presented:
            continue
        found = [value for dims, (value, unit) in (index.dimensioned.get((concept, (None, day))) or {}).items()
                 if unit == 'shares' and len(dims) == 1 and _local(next(iter(dims))[0]) == EQUITY_COMMON_AXIS and
                 _local(next(iter(dims))[1]) == 'CommonStockMember']
        if len(found) == 1 and found[0]:
            return _dec(found[0])
    return None


def _check_share_equity_statement(checks, year, day, value, source, face, faces, references, covers=()):
    """independent_check: the carried share count against the equity statement's ending count where the statement presents
    one. The statement's count is an outstanding count where it lies within half a percent of the cover count dated within
    100 days after the date (``covers``) while the carried count is more than one percent from that cover count: then the
    carried count must follow the statement (Disney's 1,853 million against 1,812 million and a cover of 1,811 million). A
    statement count on another split's basis, or one that is the issued count (farther from the cover), is no check. Also
    a basis that says 'agree' only where the count is within half a percent of the nearest reference."""
    nearest = min((abs(float(value) / ref - 1) for ref in references if ref), default=None)
    if 'agree' in (source.get('derived') or '') and nearest is not None and nearest > .005:
        checks.fail('honest_basis', 'shares_outstanding', year, f'the basis says the references agree while the nearest is '
                                                                f'{nearest:.1%} away: {source["derived"][:160]}')
    candidates = [other for other in (faces or {}).values() if history.face_has_period(other, day)] if faces else []
    counts = [count for count in (_equity_statement_count(other, day) for other in candidates) if count]
    if not counts or not covers:
        return
    ours = counts[0]
    if any(abs(float(value) * factor / float(ours) - 1) <= .02 or abs(float(value) / factor / float(ours) - 1) <= .02
           for factor in (2, 3, 4, 5, 6, 7, 8, 10, 15, 20, 25, 30, 40, 50, 100)):
        checks.ok()      # the statement counts shares on another stock split's basis (Intuitive 3-for-1, Netflix 10-for-1)
        return
    follows = [cover for cover in covers if abs(float(ours) / cover - 1) <= .005 and abs(float(value) / cover - 1) > .01]
    if follows and abs(_dec(value) - ours) > ours * Decimal('0.005'):
        checks.fail('independent_check', 'shares_outstanding', year,
                    f'{value:,} against the equity statement\'s ending count {ours:,}, which is within 0.5% of the cover count '
                    f'{follows[0]:,.0f} while the carried count is {abs(float(value) / follows[0] - 1):.1%} from it: the count must '
                    'follow the statement within its rounding')
    else:
        checks.ok()


def _check_share_bracket(checks, year, day, value, gaap, dei, entry):
    """independent_check: a carried share count lies between the year's weighted basic shares (the income statement)
    and the cover count within 100 days after the date (the cover page), within 3%, where both are reported."""
    weighted = None
    for concept in ('WeightedAverageNumberOfSharesOutstandingBasic', 'WeightedAverageNumberOfShareOutstandingBasicAndDiluted'):
        rows = [row for row in (((gaap.get(concept) or {}).get('units') or {}).get('shares') or [])
                if row.get('end') == day and row.get('start') == entry['start'] and row.get('val')]
        if rows:
            weighted = float(max(rows, key=lambda row: row['filed'])['val'])
            break
    covers = [row for row in (((((dei or {}).get('EntityCommonStockSharesOutstanding')) or {}).get('units') or {}).get('shares') or [])
              if row.get('val') and 0 <= (history._days(day, row.get('end')) or -1) <= 100]
    if not weighted or not covers:
        return
    cover = float(min(covers, key=lambda row: row['end'])['val'])
    low, high = min(weighted, cover) / 1.03, max(weighted, cover) * 1.03
    if low <= float(value) <= high or any(low <= float(value) * f <= high for f in (2, 3, 4, 5, 10, .5, 1 / 3, .25, .2, .1)):
        checks.ok()
    else:
        checks.fail('independent_check', 'shares_outstanding', year,
                    f'{value:,} is outside the year\'s weighted basic shares ({weighted:,.0f}) and the cover count ({cover:,.0f}) '
                    'by more than 3%')


EPS_IDENTITY_SHARE = .02


def _check_eps_identity(checks, year, lines, gaap, entry):
    """independent_check: diluted EPS times diluted shares is net income to common, within 2% (or a cent a share). The
    EPS and the share count come from other lines of the statement than net income; a consolidated figure handed on
    as the parent's, or a share count out by a scale, breaks it. Recorded where all three are carried."""
    eps = (lines.get('diluted_eps') or {}).get('values', {}).get(year)
    shares = (lines.get('diluted_shares') or {}).get('values', {}).get(year)
    income = (lines.get('net_income_to_common') or {}).get('values', {}).get(year)
    parent = (lines.get('net_income') or {}).get('values', {}).get(year)
    if eps is None or not shares or income is None:
        return
    implied = float(eps) * float(shares)
    allowed = max(EPS_IDENTITY_SHARE * abs(float(income)), .006 * float(shares))
    # The diluted numerator adds back the dividends of convertible preferred counted in diluted shares (Procter & Gamble):
    # net income to common or net income attributable to the parent.
    if any(abs(implied - float(value)) <= max(allowed, EPS_IDENTITY_SHARE * abs(float(value)))
           for value in (income, parent) if value is not None):
        checks.ok()
    elif ((lines.get('diluted_shares') or {}).get('sources', {}).get(year) or {}).get('eps_check', {}).get('status') == 'failed':
        checks.notes.append(f'eps identity {year}: stated by the collector (diluted EPS {eps} x {shares:,} = {implied:,.0f} '
                            f'against {income:,})')
        checks.ok()
    else:
        checks.notes.append(f'eps identity {year}: diluted EPS {eps} x {shares:,} diluted shares = {implied:,.0f} against net '
                            f'income to common {income:,}')
        checks.fail('independent_check', 'net_income', year, f'diluted EPS {eps} x diluted shares {shares:,} = {implied:,.0f}, '
                                                             f'not net income to common {income:,} (beyond 2%)')


def _check_label_debt(checks, year, day, value, source, face):
    """independent_check: every liability line the balance sheet's own label calls debt (history.DEBT_LABEL, whatever
    the concept) is in the debt figure, covered by a total in it, or stated as a mixed line; a debt line by concept or
    label missing from all three is a violation (T-Mobile's 'Long-term debt to affiliates', us-gaap:DueToAffiliateNoncurrent)."""
    if face is None or (face.get('labels_status') or '') != 'read':
        return
    included = {item['concept'] for item in source.get('face_lines') or []}
    covered = set(source.get('lines_covered_by_a_total') or [])
    mixed = {item['concept'] for item in source.get('mixed_lines_left_out') or []}
    mixed |= set(source.get('segment_details_left_out') or [])
    over = {item['concept'] for item in source.get('totals_over_lines_left_out') or []}
    missing = []
    for line in history._balance_lines(face):
        if line['section'] != 'liabilities' or history.debt_line_kind(line) != 'debt':
            continue
        if history.FACE_LEASE_ONLY.search(history._local(line['concept'])) or line['concept'] in included | covered | mixed | over:
            continue
        try:
            amount, _ = history._face_read(face, 'balance', line['concept'], (None, day))
        except ValueError:
            continue
        if amount:
            missing.append(f'{line["concept"]} "{line.get("text")}" {amount:,}')
    if missing:
        checks.fail('independent_check', 'total_debt', year, 'debt lines by label or concept not in the figure: ' + '; '.join(missing))
    else:
        checks.ok()


def _check_face_lines(checks, name, year, day, value, source, face, faces):
    items = source.get('face_lines') or []
    total = sum((_dec(item['value']) for item in items), Decimal(0))
    if name in ('total_debt', 'cash_and_current_investments') and not _near(total, value):
        checks.fail('face_value', name, year, f'{value:,} is not the sum of its face lines ({total})')
        return
    # Every line in the figure is of its kind: no total of liabilities, lease, interest or receivable in debt.
    words, rules = {'total_debt': (DEBT_WORDS, DEBT_RULES[:4] + DEBT_RULES[5:]),
                    'cash_and_current_investments': (re.compile(CASH_WORDS.pattern + r'|AvailableForSale|HeldToMaturity|Securities|'
                                                                r'Investments?$|InvestmentsCurrent'), CASH_RULES[2:])}.get(name, (None, ()))
    texts = {line['concept']: line.get('text') or '' for line in _face_lines_of(face)} if face else {}
    for item in items:
        local = _identity(item['concept']) if name == 'total_debt' else _local(item['concept'])
        if words is None or _dec(item['value']) <= 0:
            continue
        rule = next((label for label, pattern in rules if pattern is not None and pattern.search(local)), None)
        # A line the filer's label calls debt is named for it whatever its concept (Netflix's 2011 note held by a related
        # party, us-gaap:RelatedPartyTransactionDueFromToRelatedParty).
        labelled = name == 'total_debt' and bool(history.DEBT_LABEL.search(texts.get(item['concept'], ''))) and \
            not history.LABEL_NOT_DEBT.search(texts.get(item['concept'], ''))
        if labelled and rule == 'totals of liabilities are not debt':
            rule = None      # a line the label names as a note or debt ('Note payable to DIRECTV', us-gaap:OtherLiabilitiesCurrent)
        if rule == 'receivables and assets are not debt' and re.search(r'Borrowings?$', local):
            rule = None      # borrowings of an asset are a liability (Coinbase's crypto asset borrowings, its short-term borrowings)
        if not (words.search(local) or labelled) or rule:
            checks.fail('of_its_kind', name, year, f'{item["concept"]} ({item["value"]:,}) is in the figure but is not '
                                                    + (f'of its kind: {rule}' if rule else 'named for it'))
        else:
            checks.ok()
    if name in ('total_debt', 'cash_and_current_investments'):
        _check_bounded(checks, name, year, day, value, face)
        _check_covered_layout(checks, name, year, day, source, face)
        _check_run_totals(checks, name, year, day, source, face)
    for item in items:
        concept = item['concept']
        if item.get('within_another_line'):
            # Counted once: a note amount added must not be the amount of a presented line.
            shown = []
            for line in _face_lines_of(face):
                got, _ = _read(face, line['concept'], day)
                if got not in (None, 'error') and got and abs(_dec(got)) == abs(_dec(item['value'])) and line['concept'] != concept:
                    shown.append(line['concept'])
            presented = sum((_dec(other['value']) for other in items if not other.get('within_another_line')), Decimal(0))
            totals = [face['_index'].plain.get(('us-gaap:' + total, (None, day))) for total in
                      ('LongTermDebt', 'DebtLongtermAndShorttermCombinedAmount', 'DebtAndCapitalLeaseObligations')]
            inside = [total[0] for total in totals if total and presented and _near(total[0], presented)]
            if shown:
                checks.fail('counted_once', name, year, f'{concept} {item["value"]:,} added from the notes is the amount of '
                                                         f'presented line(s) {shown}')
            elif name == 'total_debt' and re.search(r'Current|CommercialPaper|ShortTermBorrowings', concept) and any(
                    (re.search(r'ShortTerm|CommercialPaper|DebtCurrent|BorrowingsCurrent', other['concept']) or
                     (not re.search(r'LongTerm\w*Current|CurrentMaturit|CurrentPortion', other['concept']) and
                      _in_current(face, other['concept']))) and
                    not other.get('within_another_line') and _dec(other['value']) >= _dec(item['value']) for other in items):
                checks.fail('counted_once', name, year, f'{concept} {item["value"]:,} added from the notes beside a presented '
                                                         'short-term debt line large enough to hold it')
            elif inside and name == 'total_debt':
                checks.fail('counted_once', name, year, f'{concept} {item["value"]:,} added from the notes, but the notes\' '
                                                         f'total debt ({inside[0]}) equals the presented lines: it is inside them')
            else:
                checks.ok()
            continue
        detail = item.get('members') or {}
        if detail.get('members') and 'EquityComponents' in str(detail.get('axis')):
            # An equity statement's column: each member's fact.
            cells = face['_index'].dimensioned.get((concept, (None, day))) or {}
            values = {member: next((value for dims, (value, _) in cells.items() if dims == frozenset({(detail['axis'], member)})), None)
                      for member in detail['members']}
            if all(values[member] is not None and _near(values[member], amount) for member, amount in detail['members'].items()):
                checks.ok()
            else:
                checks.fail('face_value', name, year, f'{concept} columns cited as {detail["members"]}, the instance gives {values}')
            continue
        got, members = _read(face, concept, day)
        if got == 'error':
            checks.fail('face_value', name, year, f'{concept} cited but unreadable: {members}')
            continue
        expect = abs(_dec(item['value']))
        if got is None:
            # An equity-statement column or a shares parenthetical reading.
            checks.notes.append(f'{name} {year}: {concept} not on the balance sheet of {face["accession"]}')
            continue
        if not _near(abs(_dec(got)), expect):
            checks.fail('face_value', name, year, f'{concept} cited as {item["value"]:,}, the instance gives {got}')
        else:
            checks.ok()
        for member_detail in [item.get('members') or {}]:
            axis = member_detail.get('axis') or ''
            names = {_local(member) for member in (member_detail.get('members') or {})}
            # Related and nonrelated parties (and named parties beside them) together are the whole line, not an "of which" amount.
            status_partition = 'NonrelatedPartyMember' in names and 'RelatedPartyMember' in names and \
                _local(axis) == 'RelatedPartyTransactionsByRelatedPartyAxis'
            if (OF_WHICH.search(axis) and not status_partition) or \
                    any(OF_WHICH.search(axis_) for axis_ in (member_detail.get('with') or {})):
                checks.fail('complete', name, year, f'{concept} read on an "of which" axis {axis}')
    financial = COMPANIES[checks.ticker]['category'] in ('bank', 'insurer', 'broker_dealer')
    if name == 'preferred_stock':
        _check_complete(checks, name, year, day, source, face, PREFERRED_WORDS, PREFERRED_RULES, ('liabilities', 'equity'))
    if name == 'total_debt':
        _check_complete(checks, name, year, day, source, face, DEBT_WORDS, DEBT_RULES, ('liabilities',), financial)
    elif name == 'cash_and_current_investments':
        _check_complete(checks, name, year, day, source, face, CASH_WORDS, CASH_RULES, ('assets', 'current_assets'), financial)


def _face_total(face, day, concepts):
    for concept in concepts:
        got, _ = _read(face, 'us-gaap:' + concept, day)
        if got not in (None, 'error'):
            return _dec(got)
    return None


def _in_current(face, concept):
    line = next((line for line in _face_lines_of(face) if line['concept'] == concept), None)
    return bool(line) and any('Current' in _local(ancestor) for ancestor in line.get('ancestors') or [])


def _check_run_totals(checks, name, year, day, source, face):
    """Counted once: no line in the figure is the total of lines presented right above it that are in the figure too
    (Kroger's 6,145 after 6,141 and a hedge adjustment of 4; Cummins's 2,741 after 2,179 and 562)."""
    items = [item for item in source.get('face_lines') or [] if not item.get('within_another_line')]
    used = {item['concept'] for item in items if item.get('value')}   # a zero line counted twice adds nothing (Visa 2016)
    lines = _face_lines_of(face)
    for item in items:
        line = next((line for line in lines if line['concept'] == item['concept']), None)
        if line is None or not item.get('value') or _dec(item['value']) <= 0:
            continue
        above = sorted((other for other in lines if other['parent'] == line['parent'] and other['position'] < line['position']),
                       key=lambda other: -other['position'])
        total, run, hit = Decimal(0), [], None
        for other in above[:8]:
            got, _ = _read(face, other['concept'], day)
            if got in (None, 'error'):
                if got == 'error':
                    break
                continue
            sign = -1 if 'negated' in str(other.get('label') or '').lower() else 1
            total += sign * _dec(got)
            run.append(other['concept'])
            if (len(run) >= 2 or 'total' in str(line.get('label') or '').lower()) and _near(total, item['value']):
                hit = run
                break
        if hit and used.intersection(hit):
            checks.fail('counted_once', name, year, f'{item["concept"]} ({item["value"]:,}) is the total of the lines above it, '
                                                    f'and {sorted(used.intersection(hit))} of them are in the figure too')
        else:
            checks.ok()


def _check_bounded(checks, name, year, day, value, face):
    """A part is never above its whole: debt within the balance sheet's liabilities (total liabilities, else liabilities
    and equity less equity), cash and investments within total assets."""
    if name == 'total_debt':
        whole, what = _face_total(face, day, ('Liabilities',)), 'total liabilities'
        if whole is None:
            total = _face_total(face, day, ('LiabilitiesAndStockholdersEquity',))
            equity = _face_total(face, day, ('StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest',
                                             'StockholdersEquity'))
            whole, what = (total - equity if total is not None and equity is not None else None), 'liabilities and equity less equity'
    else:
        whole, what = _face_total(face, day, ('Assets',)), 'total assets'
    if whole is None:
        return
    if _dec(value) > whole + max(Decimal(1), TOLERANCE * abs(whole)):
        checks.fail('bounded', name, year, f'{value:,} is above the {what} of {face["accession"]} ({whole:,})')
    else:
        checks.ok()


def _check_covered_layout(checks, name, year, day, source, face):
    """A presented line left out as covered by a total needs a line in the figure laid out as that total, after it
    (Coca-Cola's marketable securities sit below its cash and short-term investments total). Equal amounts alone are not a total (NextEra 2018: short-term borrowings of 5,465 between
    commercial paper of 2,749 and current maturities of 2,716)."""
    covered = source.get('lines_covered_by_a_total') or []
    if not covered:
        return
    lines = {line['concept']: line for line in _face_lines_of(face)}
    used = [lines[item['concept']] for item in source.get('face_lines') or [] if item['concept'] in lines]
    for concept in covered:
        line = lines.get(concept)
        if line is None or line.get('position') is None:
            continue
        if any((other.get('position') or -1) > line['position'] for other in used):
            checks.ok()
        else:
            checks.fail('counted_once', name, year, f'{concept} is left out as covered by a total, but no line in the figure '
                                                    f'is laid out as its total ({face["accession"]})')


def _check_complete(checks, name, year, day, source, face, words, rules, sections, financial=False):
    used = {item['concept'] for item in source.get('face_lines') or []}
    # Lines the figure states it leaves out: segment details, and extension cash lines beside a standard cash line (Euronet's
    # cash in ATMs, Coinbase's customer custodial cash), named on the figure as cash_lines_left_out.
    covered = (set(source.get('lines_covered_by_a_total') or []) | set(source.get('segment_details_left_out') or []) |
               set(source.get('cash_lines_left_out') or []) | {item['concept'] for item in source.get('mixed_lines_left_out') or []})
    classified = any(line['concept'] == 'us-gaap:AssetsCurrent' for line in _face_lines_of(face))
    lines_all = _face_lines_of(face)
    current_total = next((line['position'] for line in lines_all if line['concept'] == 'us-gaap:AssetsCurrent'), None)
    if name == 'cash_and_current_investments':
        # Any issuer: a cash total presented in the group of a line in the figure, and larger than the figure, is the
        # figure (American Express's 'Total cash and cash equivalents', 2011-2018).
        parents = {line['parent'] for line in lines_all if line['concept'] in used}
        figure = sum((_dec(item['value']) for item in source.get('face_lines') or []), Decimal(0))
        for line in lines_all:
            if line['concept'] in used or line['parent'] not in parents or 'total' not in str(line.get('label') or '').lower() \
                    or not _local(line['concept']).startswith('Cash'):
                continue
            got, _ = _read(face, line['concept'], day)
            if got not in (None, 'error') and _dec(got) > figure + max(Decimal(1), TOLERANCE * abs(figure)):
                checks.fail('complete', name, year, f'the cash total {line["concept"]} ({got:,}) is presented in the group of the '
                                                    f'figure\'s lines but the figure is {figure:,} ({face["accession"]})')
            else:
                checks.ok()
    for line in lines_all:
        concept = line['concept']
        local = _identity(concept) if name == 'total_debt' else _local(concept)
        section = line['section']
        if name == 'cash_and_current_investments' and current_total is not None and section == 'assets' and \
                line['position'] < current_total:
            section = 'current_assets'   # above the current-assets total, whatever abstract it hangs from (Visa's securities)
        if section not in sections or not words.search(local) or concept in used or concept in covered:
            continue
        got, members = _read(face, concept, day)
        if got is None or got == 0 or (got != 'error' and _dec(got) == 0):
            continue
        rule = next((label for label, pattern in rules if pattern is not None and pattern.search(local)), None)
        if rule is None and name == 'preferred_stock' and local.startswith('TemporaryEquity') and not _parent_preferred_tagged(face, day):
            rule = ('temporary equity with none of the filer\'s own preferred stock tagged on the date (a convertible note\'s '
                    'equity component, a subsidiary\'s securities or a redeemable noncontrolling interest)')
        if rule is None and financial:
            rule = ('a bank\'s, insurer\'s or broker\'s cash, investments and secured funding are its operating assets and '
                    'liabilities (peers prints them n.m.)')
        if rule is None and name == 'cash_and_current_investments' and not classified and 'Cash' not in local:
            rule = rules[-1][0]
        if rule is None and name == 'cash_and_current_investments' and section == 'assets' and classified:
            rule = 'noncurrent or long-term securities are not short-term investments'
        if rule is None and name == 'cash_and_current_investments' and any(_local(other) .startswith('Cash') for other in used) and \
                re.search(r'^Cash', local) and any(_local(other).startswith(local) or local.startswith(_local(other)) for other in used):
            rule = 'a cash line beside the cash total it is part of'
        if rule:
            checks.ok()
            continue
        checks.fail('complete', name, year, f'presented line {concept} ({got if got != "error" else members}) is not in '
                                            f'the figure, covered by a total, or left out by a named rule ({face["accession"]})')


def _check_peer_debt_once(checks, ticker, figure):
    """counted_once for a peer's debt: no note-level current maturities beside a presented short-term line that holds them (the line
    is the same debt net of its issuance costs, within 1%)."""
    facts = [item for item in ((figure.get('source') or {}).get('facts') or []) if item.get('value')]
    # Only an amount the collector took from the notes (inside another line of the balance sheet) can be a second count of a presented line.
    notes = [item for item in facts if NOTE_CURRENT.search(_local(item.get('concept'))) and item.get('within_another_line')]
    shorts = [item for item in facts if SHORT_LINE.search(_local(item.get('concept')))]
    for note in notes:
        holder = next((item for item in shorts if _dec(item['value']) * Decimal('1.01') >= _dec(note['value'])), None)
        if holder:
            checks.fail('counted_once', ticker, 'debt', f'{note["concept"]} {note["value"]:,} is added beside {holder["concept"]} '
                                                      f'{holder["value"]:,}, a presented line that holds it')
            return
    checks.ok()


def check_peers(subject, basis, result, histories):
    checks = Checks(f'{subject}_{basis}', 'peers')
    if result.get('error'):
        checks.fail('ran', None, None, result['error'])
        return checks.result()
    for record in result.get('companies') or []:
        ticker = record['ticker']
        company = COMPANIES.get(ticker) or {}
        if record.get('status') != 'included':
            if company.get('category') == 'foreign' or record.get('stale'):
                checks.ok()
            else:
                checks.gap('record', ticker, f'{record.get("status")}: {record.get("reason")}')
            continue
        figures = record.get('figures') or {}
        expected = company.get('category')
        category = (record.get('issuer_kind') or {}).get('category')
        if expected and category != expected:
            checks.fail('issuer_kind', ticker, None, f'category {category!r}, expected {expected!r}')
        else:
            checks.ok()
        for key in ('debt', 'cash', 'preferred_stock', 'shares_outstanding', 'market_value', 'enterprise_value'):
            figure = figures.get(key) or {}
            if figure.get('value') is None:
                reason = figure.get('reason') or (figure.get('source') or {}).get('formula')
                if not reason:
                    checks.fail('gap_has_reason', ticker, key, 'blank with no stated reason')
                else:
                    checks.gap(f'{ticker}.{key}', None, reason)
                continue
            if figure['value'] == 0 and key in ('debt', 'cash', 'shares_outstanding', 'market_value'):
                if key == 'debt' and (figure.get('zero_basis') or (figure.get('face_check') or {}).get('status') in ('tied',)):
                    checks.ok()
                else:
                    checks.fail('absent_is_not_zero', ticker, key, f'zero ({figure.get("face_check")})')
        preferred = (figures.get('preferred_stock') or {}).get('value')
        dividends = (figures.get('preferred_dividends') or {}).get('value')
        if preferred is not None and dividends and dividends > 0 and preferred < dividends:
            checks.fail('preferred_claim', ticker, 'preferred_stock', f'{preferred:,} below preferred dividends {dividends:,}')
        else:
            checks.ok()
        if expected == 'captive_finance':
            multiples = record.get('multiples') or {}
            if not record.get('captive_finance') or any(multiples[name]['status'] == 'ok' for name in peers.EV_MULTIPLES if name in multiples):
                checks.fail('captive_finance', ticker, None, 'EV multiples of a captive-finance manufacturer are not marked')
            else:
                checks.ok()
        _check_peer_debt_once(checks, ticker, figures.get('debt') or {})
        agreement = record.get('history_agreement') or {}
        if agreement.get('unexplained'):
            checks.fail('same_basis', ticker, 'history_agreement', agreement['unexplained'][:3])
        else:
            checks.ok()
        if basis == 'fiscal_year_end':
            _same_basis(checks, record, histories.get(ticker))
    return checks.result()


def _same_basis(checks, record, hist):
    if not hist or hist.get('error') or not hist.get('annual'):
        return
    day = (record.get('balance_sheet') or {}).get('date')
    entry = next((item for item in hist.get('fiscal_years') or [] if item['end'] == day), None)
    if entry is None:
        checks.notes.append(f'{record["ticker"]}: balance sheet {day} is not a history fiscal year end')
        return
    year = str(entry['fiscal_year'])
    lines = hist['annual']['lines']
    figures = record['figures']
    pairs = (('debt', 'total_debt'), ('cash', 'cash_and_current_investments'), ('preferred_stock', 'preferred_stock'))
    for mine, theirs in pairs:
        figure = figures.get(mine) or {}
        value = figure.get('value') if figure.get('value') is not None else figure.get('reported_value')
        other = lines[theirs]['values'].get(year)
        if value is None or other is None:
            continue
        if mine == 'debt' and not (lines[theirs]['sources'].get(year) or {}).get('includes_finance_leases'):
            facts = (figure.get('source') or {}).get('facts') or []
            leases = {str(item.get('concept')): _dec(item.get('value') or 0) for item in facts
                      if re.match(r'(?:us-gaap:)?(?:FinanceLease|CapitalLease)', str(item.get('concept')))}
            total = next((amount for concept, amount in leases.items() if re.search(r'Liability$|Obligations$', concept)), None)
            value = _dec(value) - (total if total is not None else sum(leases.values(), Decimal(0)))
        if _near(value, other, Decimal(2)):
            checks.ok()
        else:
            checks.fail('same_basis', record['ticker'], mine, f'peers {value} against history {theirs} {other} for fiscal {year} ({day})')
    # Shares: a count peers dates on the fiscal year end is history's count for that year (Brown-Forman's stale count).
    shares_figure = figures.get('shares_outstanding') or {}
    count, when = shares_figure.get('value'), shares_figure.get('as_of')
    # A count dated on the fiscal year end is on that date's basis; history's split-adjusted figure is accepted too
    # (Honeywell's 635,300,000 at 2025-12-31 is 317,650,000 after its 2026 one-for-two reverse split).
    shares_line = lines.get('shares_outstanding') or {}
    candidates = [value for value in (shares_line.get('values', {}).get(year), shares_line.get('values_split_adjusted', {}).get(year))
                  if value]
    other = candidates[0] if candidates else None
    if count and other and when == day:
        if any(_near(count, value, Decimal(2)) or abs(_dec(count) / _dec(value) - 1) <= Decimal('0.001') for value in candidates):
            checks.ok()
        else:
            checks.fail('same_basis', record['ticker'], 'shares_outstanding', f'peers {count} on {when} against history {other} '
                                                                               f'for fiscal {year}')
    elif count and when and when < day:
        checks.fail('same_basis', record['ticker'], 'shares_outstanding', f'peers count dated {when}, before the fiscal year end {day}')


# --------------------------------------------------------------------------- runs

def collect_and_check(ticker, **kwargs):
    """(history result, checks) for one panel company: collect_history(**kwargs) with the face statements it reads
    captured, then check_history on every year. The company facts the checks compare with are the result's own."""
    company = COMPANIES[ticker]
    captured, payloads = {}, {}
    original, reader = history.face_statements, history._Retriever.json

    def capture(cik, filing, retriever, facts=None, **options):   # options: face_statements' keywords (jev_client)
        face = original(cik, filing, retriever, facts, **options)
        captured[face['accession']] = face
        return face

    def read_json(self, url, *, mutable=False):
        value = reader(self, url, mutable=mutable)
        if '/companyfacts/' in url:
            payloads[url] = value
        return value
    history.face_statements, history._Retriever.json = capture, read_json
    try:
        result = history.collect_history(company['cik'], predecessor_ciks=company['predecessors'], **kwargs)
    except Exception as error:   # the panel reports a failure rather than stopping
        result = {'error': f'{type(error).__name__}: {error}', 'trace': traceback.format_exc()}
    finally:
        history.face_statements, history._Retriever.json = original, reader
    payload = next((value for url, value in payloads.items() if url.endswith(f'CIK{company["cik"]:010d}.json')), {}) or {}
    result['_gaap'] = (payload.get('facts') or {}).get('us-gaap') or {}
    result['_dei'] = (payload.get('facts') or {}).get('dei') or {}
    checks = check_history(ticker, result, captured)
    result.pop('_gaap', None)
    result.pop('_dei', None)
    return result, checks


def run_history(ticker, cache, out, record=False):
    """collect_history for one panel company, checked; saved as out/history/TICKER.json and out/checks/TICKER.json."""
    company = COMPANIES[ticker]
    started = time.time()
    target = Path(out) / 'history' / f'{ticker}.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    (Path(out) / 'checks').mkdir(parents=True, exist_ok=True)
    if company['category'] == 'foreign':
        return ticker, 'skipped (foreign filer: no US GAAP 10-K)', 0
    result, checks = collect_and_check(ticker, cache_dir=Path(cache) / 'sec', offline=not record,
                                       max_document_bytes=MAX_DOCUMENT_BYTES,
                                       index_max_age_hours=24 * 365 if not record else 24)
    target.write_text(json.dumps(result, cls=_Encoder))
    (Path(out) / 'checks' / f'history_{ticker}.json').write_text(json.dumps(checks, cls=_Encoder))
    status = 'ok' if not result.get('error') else 'failed: ' + result['error'][:200]
    return ticker, f'{status}; {len(checks["violations"])} violations, {len(checks["gaps"])} gaps', time.time() - started


def run_peers(subject, rivals, basis, cache, out, record=False):
    started = time.time()
    target = Path(out) / 'peers' / f'{subject}_{basis}.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    fetch = JSONCache(Path(cache) / 'json', record)
    documents = _documents(cache, record)
    try:
        result = peers.collect_peers(subject, rivals, valuation_date=VALUATION_DATE, fetch_json=fetch,
                                     fetch_document=lambda url: documents.get(url), balance_sheet=basis, now=NOW,
                                     max_document_bytes=MAX_DOCUMENT_BYTES)
    except Exception as error:
        result = {'error': f'{type(error).__name__}: {error}', 'trace': traceback.format_exc()}
    if not result.get('error'):
        result['panel_cache'] = {'json_hits': fetch.hits, 'json_requests': fetch.requests,
                                 'document_requests': documents.network_requests, 'document_hits': documents.cache_hits}
    target.write_text(json.dumps(result, cls=_Encoder))
    histories = {}
    for ticker in [subject] + list(rivals):
        path = Path(out) / 'history' / f'{ticker}.json'
        if path.is_file():
            histories[ticker] = json.loads(path.read_text())
    checks = check_peers(subject, basis, json.loads(json.dumps(result, cls=_Encoder)), histories)
    (Path(out) / 'checks' / f'peers_{subject}_{basis}.json').parent.mkdir(parents=True, exist_ok=True)
    (Path(out) / 'checks' / f'peers_{subject}_{basis}.json').write_text(json.dumps(checks, cls=_Encoder))
    status = 'ok' if not result.get('error') else 'failed: ' + result['error'][:200]
    return f'{subject}_{basis}', f'{status}; {len(checks["violations"])} violations, {len(checks["gaps"])} gaps', time.time() - started


def recheck_history(ticker, cache, out):
    """The checks on a saved history output, with the face statements read again by this code (offline)."""
    company = COMPANIES[ticker]
    path = Path(out) / 'history' / f'{ticker}.json'
    if company['category'] == 'foreign' or not path.is_file():
        return ticker, 'skipped', 0
    started = time.time()
    result = json.loads(path.read_text())
    retriever = history._Retriever(Path(cache) / 'sec', offline=True, max_bytes=MAX_DOCUMENT_BYTES)
    faces = {}
    if not result.get('error'):
        rows = {}
        earliest = (result.get('fiscal_years') or [{}])[0].get('end')
        for cik in [company['cik']] + list(company['predecessors']):
            try:
                _, filings = history.annual_filings(cik, retriever, earliest=earliest)
                for row in filings:
                    # A joint filing is the registrant's own (Alphabet and Google Inc., fiscal 2015), as collect_history reads it.
                    rows.setdefault(row['accession'], dict(row, cik=cik))
            except history.HistoryUnavailable:
                pass
        for summary in result.get('face_statements') or []:
            row = rows.get(summary['accession'])
            if row:
                face = history.face_statements(row['cik'], row, retriever)
                faces[face['accession']] = face
        payload = json.loads((Path(cache) / 'sec' / 'data.sec.gov' / 'api' / 'xbrl' / 'companyfacts' /
                              f'CIK{company["cik"]:010d}.json').read_text())
        result['_gaap'] = (payload.get('facts') or {}).get('us-gaap') or {}
        result['_dei'] = (payload.get('facts') or {}).get('dei') or {}
    checks = check_history(ticker, result, faces)
    (Path(out) / 'checks').mkdir(parents=True, exist_ok=True)
    (Path(out) / 'checks' / f'history_{ticker}.json').write_text(json.dumps(checks, cls=_Encoder))
    return ticker, f'{len(checks["violations"])} violations, {len(checks["gaps"])} gaps', time.time() - started


def recheck_peers(subject, rivals, basis, out):
    path = Path(out) / 'peers' / f'{subject}_{basis}.json'
    if not path.is_file():
        return f'{subject}_{basis}', 'skipped', 0
    result = json.loads(path.read_text())
    histories = {ticker: json.loads((Path(out) / 'history' / f'{ticker}.json').read_text())
                 for ticker in [subject] + list(rivals) if (Path(out) / 'history' / f'{ticker}.json').is_file()}
    checks = check_peers(subject, basis, result, histories)
    (Path(out) / 'checks' / f'peers_{subject}_{basis}.json').write_text(json.dumps(checks, cls=_Encoder))
    return f'{subject}_{basis}', f'{len(checks["violations"])} violations, {len(checks["gaps"])} gaps', 0


# --------------------------------------------------------------------------- trimmed fixtures for CI

# (ticker, as_of, years): a representative slice of the panel, each case a shape a review found.
SLICE = (
    ('F', '2022-06-30', 4),       # debt on two axes, a segment total presented again, an undimensioned fact below its members
    ('GE', '2017-06-30', 3),      # an extension cash concept on an unclassified balance sheet; preferred at par
    ('CRM', None, 3),             # current maturities presented as convertible debt
    ('NEE', '2019-06-30', 3),     # a utility: operating revenues, a capitalization section
    ('KHC', '2017-03-31', 3),     # redeemable preferred in temporary equity
    ('BA', None, 2),              # a preference tagged by class in the date's own 10-K
    ('FDX', '2017-09-30', 2),     # issued shares beside treasury stock at cost
    ('DE', None, 1),              # captive finance by financing receivables, pledged and not pledged
    ('CMCSA', '2017-06-30', 2),   # a co-registrant's line; shares by class
    ('PFE', '2014-06-30', 2),     # a memo line after the balance sheet's grand total
    ('TMUS', '2014-06-30', 2),    # review-data-4 B3: long-term debt to affiliates under a due-to concept, read by its label
    ('T', '2026-06-30', 2),       # review-data-4 B1, M3: preferred series on the class axis, treasury rounded in the instance
    ('APA', '2026-06-30', 2),     # review-data-4 B6: revenue by product member, a total holding divestiture gains
)
FIXTURE_EXTRA = {'us-gaap:PreferredStockLiquidationPreferenceValue', 'us-gaap:PreferredStockSharesOutstanding',
                 'us-gaap:PreferredStockLiquidationPreference', 'dei:EntityCommonStockSharesOutstanding',
                 'us-gaap:RestrictedCash', 'us-gaap:RestrictedCashCurrent', 'us-gaap:RestrictedCashAndCashEquivalentsCurrent',
                 'us-gaap:RestrictedCashAndCashEquivalentsAtCarryingValue', 'us-gaap:LongTermDebtCurrent',
                 'us-gaap:LongTermDebtAndCapitalLeaseObligationsCurrent', 'us-gaap:ShortTermBorrowings', 'us-gaap:CommercialPaper',
                 'us-gaap:OtherShortTermBorrowings', 'us-gaap:FinanceLeaseLiability', 'us-gaap:FinanceLeaseLiabilityCurrent',
                 'us-gaap:FinanceLeaseLiabilityNoncurrent', 'us-gaap:LongTermDebt', 'us-gaap:CashAndCashEquivalentsAtCarryingValue',
                 'us-gaap:TreasuryStockShares', 'us-gaap:TreasuryStockCommonShares', 'us-gaap:EarningsPerShareBasic',
                 'us-gaap:EarningsPerShareDiluted', 'dei:EntityCommonStockSharesOutstanding', 'us-gaap:PreferredStockValue'}


def export_fixtures(target, cache, slice_spec=SLICE):
    """Trimmed copies of the cached SEC documents a slice of the panel reads, gzipped under ``target`` with a manifest.

    Each filing keeps its statement roles (schema roles and presentation links of the face statements) and, in an
    instance written here, the facts of the concepts those statements present (any dimensions) and the few the rules
    read from the notes; submissions and company facts keep the rows up to the slice's as_of date. The documents are
    served by URL in tests (tests/public_runner/test_data_panel.py), so a CI run reads the same filings offline.
    """
    import gzip
    import xml.etree.ElementTree as ET
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for ticker, as_of, years in slice_spec:
        company = COMPANIES[ticker]
        seen = []
        original = history._Retriever.get

        def get(self, url, *, mutable=False):
            seen.append(url)
            return original(self, url, mutable=mutable)
        history._Retriever.get = get
        captured = {}
        face_reader = history.face_statements

        def capture(cik, filing, retriever, facts=None, **options):   # options: face_statements' keywords (jev_client)
            found = face_reader(cik, filing, retriever, facts, **options)
            captured[found['accession']] = (filing, found, facts)
            return found
        history.face_statements = capture
        try:
            result = history.collect_history(company['cik'], cache_dir=Path(cache) / 'sec', offline=True, as_of=as_of, years=years,
                                             segments=False, max_document_bytes=MAX_DOCUMENT_BYTES, index_max_age_hours=24 * 365)
        finally:
            history._Retriever.get = original
            history.face_statements = face_reader
        first = result['fiscal_years'][0]['start']
        files = {}

        def put(url, raw):
            name = f'{ticker}/' + hashlib.sha256(url.encode()).hexdigest()[:20] + '.gz'
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            (target / name).write_bytes(gzip.compress(raw, mtime=0))
            files[url] = name
        retriever = history._Retriever(Path(cache) / 'sec', offline=True, max_bytes=MAX_DOCUMENT_BYTES)
        accessions = {accession for accession, (_, face, _) in captured.items() if face.get('status') == 'read'}
        for url in dict.fromkeys(seen):
            raw = retriever.get(url, mutable=True)
            if '/submissions/' in url:
                data = json.loads(raw)
                rows = history._submission_rows((data.get('filings') or {}).get('recent') or {})
                for page in (data.get('filings') or {}).get('files') or []:
                    page_url = f'{history.SUBMISSIONS}/{page.get("name")}'
                    if page_url in seen:
                        rows += history._submission_rows(json.loads(retriever.get(page_url, mutable=True)))
                if url.endswith(f'CIK{company["cik"]:010d}.json'):
                    rows = [row for row in rows if row['accession'] in accessions]
                    keys = ('accessionNumber', 'filingDate', 'reportDate', 'form', 'primaryDocument', 'isXBRL', 'isInlineXBRL')
                    recent = {key: [] for key in keys}
                    for row in rows:
                        for key, value in zip(keys, (row['accession'], row['filed'], row['report_date'] or '', row['form'],
                                                     row['primary_document'] or '', 1 if row['is_xbrl'] else 0, 0)):
                            recent[key].append(value)
                    data = {key: data.get(key) for key in ('cik', 'name', 'sic', 'sicDescription', 'tickers')}
                    data['filings'] = {'recent': recent, 'files': []}
                    put(url, json.dumps(data).encode())
                continue
            if '/companyfacts/' in url:
                data = json.loads(raw)
                keep = {name for row in history.ANNUAL_LINES for name in row[3]} | set(history.CALENDAR_CONCEPTS) | {
                    'Assets', 'Liabilities', 'StockholdersEquity', 'Deposits', 'PremiumsEarnedNet', 'InterestAndDividendIncomeOperating',
                    'WeightedAverageNumberOfSharesOutstandingBasic', 'WeightedAverageNumberOfDilutedSharesOutstanding',
                    'CommonStockSharesIssued', 'TreasuryStockShares', 'TreasuryStockCommonShares', 'PreferredStockSharesOutstanding',
                    'PreferredStockLiquidationPreferenceValue', 'LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths',
                    'RegulatedAndUnregulatedOperatingRevenue', 'ElectricUtilityRevenue', 'RealEstateInvestmentPropertyNet',
                    'StockholdersEquityNoteStockSplitConversionRatio1'} | set(history.INSURANCE_LIABILITIES) | set(history.PREMIUM_CONCEPTS)
                gaap = (data.get('facts') or {}).get('us-gaap') or {}
                trimmed = {}
                for concept, entry in gaap.items():
                    if concept not in keep:
                        continue
                    units = {unit: [row for row in rows if row.get('filed', '') <= (as_of or '9999') and row.get('end', '') >= first]
                             for unit, rows in (entry.get('units') or {}).items()}
                    units = {unit: rows for unit, rows in units.items() if rows}
                    if units:
                        trimmed[concept] = {'units': units}
                dei = ((data.get('facts') or {}).get('dei') or {}).get('EntityCommonStockSharesOutstanding')
                data = {'cik': data.get('cik'), 'entityName': data.get('entityName'),
                        'facts': {'us-gaap': trimmed, **({'dei': {'EntityCommonStockSharesOutstanding': dei}} if dei else {})}}
                put(url, json.dumps(data).encode())
                continue
            accession = next((item for item in accessions if item.replace('-', '') in url), None)
            if accession is None:
                continue
            filing, found, facts = captured[accession]
            folder = history._folder(filing.get('cik', company['cik']), accession)
            if url.endswith('-index.htm'):
                continue
            if url.endswith('_lab.xml'):
                root = ET.fromstring(raw)
                link = '{http://www.xbrl.org/2003/linkbase}'
                xlink = '{http://www.w3.org/1999/xlink}'
                presented = {line['concept'] for item in found['statements'].values() for line in item['lines']}
                presented |= {member for item in found['statements'].values() for members in (item.get('members') or {}).values()
                              for member in members}
                out = ET.Element(link + 'linkbase')
                for label_link in root.iter(link + 'labelLink'):
                    keep_link = ET.SubElement(out, link + 'labelLink', dict(label_link.attrib))
                    locs = {loc.get(xlink + 'label'): loc for loc in label_link.iter(link + 'loc')
                            if history._href_key(loc.get(xlink + 'href')) in presented}
                    targets = set()
                    for arc in label_link.iter(link + 'labelArc'):
                        if arc.get(xlink + 'from') in locs:
                            keep_link.append(arc)
                            targets.add(arc.get(xlink + 'to'))
                    for loc in locs.values():
                        keep_link.append(loc)
                    for element in label_link.iter(link + 'label'):
                        if element.get(xlink + 'label') in targets and (element.get('{http://www.w3.org/XML/1998/namespace}lang') or 'en').startswith('en'):
                            keep_link.append(element)
                files[url] = None
                put(url, ET.tostring(out))
                continue
            if url.endswith('.xsd') or url.endswith('_pre.xml'):
                root = ET.fromstring(raw)
                roles = {item['role'] for item in found['statements'].values()}
                link = '{http://www.xbrl.org/2003/linkbase}'
                if url.endswith('.xsd'):
                    out = ET.Element('{http://www.w3.org/2001/XMLSchema}schema')
                    holder = ET.SubElement(ET.SubElement(ET.SubElement(out, '{http://www.w3.org/2001/XMLSchema}annotation'),
                                                         '{http://www.w3.org/2001/XMLSchema}appinfo'), link + 'linkbase')
                    for element in root.iter(link + 'roleType'):
                        if element.get('roleURI') in roles:
                            holder.append(element)
                    for element in root.iter(link + 'presentationLink'):
                        if element.get('{http://www.w3.org/1999/xlink}role') in roles:
                            holder.append(element)
                else:
                    out = ET.Element(link + 'linkbase')
                    for element in root.iter(link + 'presentationLink'):
                        if element.get('{http://www.w3.org/1999/xlink}role') in roles:
                            out.append(element)
                files[url] = None
                put(url, ET.tostring(out))
                continue
        # One instance per filing, written from the facts the statements present.
        for accession in sorted(accessions):
            filing, found, facts = captured[accession]
            owner = filing.get('cik', company['cik'])
            folder = history._folder(owner, accession)
            if facts is None:
                facts, _ = history.filing_facts(owner, filing, retriever)
            presented = {line['concept'] for item in found['statements'].values() for line in item['lines']}
            presented |= {member for item in found['statements'].values() for members in (item.get('members') or {}).values() for member in members}
            wanted = [fact for fact in facts if history._concept_key(fact['concept']) in presented | FIXTURE_EXTRA]
            name = 'fixture-instance.xml'
            put(folder + name, _instance_xml(wanted))
            schema = next(url for url in files if url.startswith(folder) and url.endswith('.xsd'))
            pre = next((url for url in files if url.startswith(folder) and url.endswith('_pre.xml')), schema)
            lab = next((url for url in files if url.startswith(folder) and url.endswith('_lab.xml')), None)
            index = ('<html><body><table class="tableFile">' + ''.join(
                f'<tr><td>{n}</td><td>{description}</td><td><a href="/{link.split("/", 3)[3]}">{link.rsplit("/", 1)[1]}</a></td>'
                f'<td>{kind}</td><td>1</td></tr>' for n, (description, link, kind) in enumerate(
                    (('XBRL TAXONOMY EXTENSION SCHEMA DOCUMENT', schema, 'EX-101.SCH'),
                     ('XBRL TAXONOMY EXTENSION PRESENTATION LINKBASE DOCUMENT', pre, 'EX-101.PRE'),
                     ('XBRL INSTANCE DOCUMENT', folder + name, 'EX-101.INS')) +
                    ((('XBRL TAXONOMY EXTENSION LABEL LINKBASE DOCUMENT', lab, 'EX-101.LAB'),) if lab else ()), 1)) +
                     '</table></body></html>')
            put(history.filing_index_url(owner, accession), index.encode())
        manifest[ticker] = {'cik': company['cik'], 'as_of': as_of, 'years': years, 'files': {url: name for url, name in files.items() if name}}
    (target / 'manifest.json').write_text(json.dumps(manifest, indent=1, sort_keys=True))
    return manifest


def _instance_xml(facts):
    """A minimal XBRL instance holding ``facts`` (history's parsed shape): contexts, units and the facts."""
    import xml.etree.ElementTree as ET
    xbrli, xbrldi = 'http://www.xbrl.org/2003/instance', 'http://xbrl.org/2006/xbrldi'
    standard = {'us-gaap': 'http://fasb.org/us-gaap/2024', 'dei': 'http://xbrl.sec.gov/dei/2024', 'srt': 'http://fasb.org/srt/2024',
                'iso4217': 'http://www.xbrl.org/2003/iso4217'}
    prefixes = {}
    for fact in facts:
        for name in [fact['concept']] + [item for pair in fact['dims'].items() for item in pair]:
            prefix = name.split(':', 1)[0]
            prefixes.setdefault(prefix, standard.get(prefix, f'http://fixture.example/{prefix}'))
    prefixes.setdefault('iso4217', standard['iso4217'])
    lines = ['<?xml version="1.0" encoding="utf-8"?>',
             '<xbrli:xbrl xmlns:xbrli="%s" xmlns:xbrldi="%s" %s>' % (xbrli, xbrldi, ' '.join(
                 f'xmlns:{prefix}="{uri}"' for prefix, uri in sorted(prefixes.items())))]
    contexts, units = {}, {}
    body = []
    for fact in facts:
        key = (fact['start'], fact['end'], fact['instant'], tuple(sorted(fact['dims'].items())))
        if key not in contexts:
            contexts[key] = f'c{len(contexts)}'
            members = ''.join(f'<xbrldi:explicitMember dimension="{axis}">{member}</xbrldi:explicitMember>'
                              for axis, member in key[3])
            period = (f'<xbrli:instant>{fact["end"]}</xbrli:instant>' if fact['instant'] else
                      f'<xbrli:startDate>{fact["start"]}</xbrli:startDate><xbrli:endDate>{fact["end"]}</xbrli:endDate>')
            lines.append(f'<xbrli:context id="{contexts[key]}"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0</xbrli:identifier>'
                         + (f'<xbrli:segment>{members}</xbrli:segment>' if members else '') +
                         f'</xbrli:entity><xbrli:period>{period}</xbrli:period></xbrli:context>')
        unit = fact['unit']
        if unit not in units:
            units[unit] = f'u{len(units)}'
            if unit == 'shares':
                measure = '<xbrli:measure>xbrli:shares</xbrli:measure>'
            elif unit.endswith('/shares'):
                measure = (f'<xbrli:divide><xbrli:unitNumerator><xbrli:measure>iso4217:{unit.split("/")[0]}</xbrli:measure>'
                           '</xbrli:unitNumerator><xbrli:unitDenominator><xbrli:measure>xbrli:shares</xbrli:measure>'
                           '</xbrli:unitDenominator></xbrli:divide>')
            elif unit == 'pure':
                measure = '<xbrli:measure>xbrli:pure</xbrli:measure>'
            else:
                measure = f'<xbrli:measure>iso4217:{unit}</xbrli:measure>'
            lines.append(f'<xbrli:unit id="{units[unit]}">{measure}</xbrli:unit>')
        decimals = f' decimals="{fact["decimals"]}"' if fact.get('decimals') is not None else ' decimals="INF"'
        body.append(f'<{fact["concept"]} contextRef="{contexts[key]}" unitRef="{units[unit]}"{decimals}>{fact["value"]}</{fact["concept"]}>')
    return ('\n'.join(lines + body + ['</xbrli:xbrl>'])).encode()


def _recheck_job(args):
    return recheck_history(*args)


def _history_job(args):
    return run_history(*args)


def _peers_job(args):
    return run_peers(*args)


def report(out):
    """report.json and report.md from the saved checks: every violation and every gap."""
    out = Path(out)
    results = [json.loads(path.read_text()) for path in sorted((out / 'checks').glob('*.json'))]
    violations = [item for result in results for item in result['violations']]
    gaps = [item for result in results for item in result['gaps']]
    passed = sum(result['passed'] for result in results)
    by_invariant = Counter(item['invariant'] for item in violations)
    summary = {'companies': len([ticker for ticker in COMPANIES if COMPANIES[ticker]['category'] != 'foreign']),
               'peer_sets': len(PEER_SETS), 'checks_passed': passed, 'violations': len(violations),
               'violations_by_invariant': dict(by_invariant), 'gaps': len(gaps),
               'gaps_by_line': dict(Counter(item['line'] if item['collector'] == 'history' else str(item['line']).split('.')[-1]
                                            for item in gaps))}
    (out / 'report.json').write_text(json.dumps({'summary': summary, 'violations': violations, 'gaps': gaps}, indent=1, cls=_Encoder))
    lines = ['# Data panel report', '', f'Companies: {summary["companies"]} (plus {len(PANEL) - summary["companies"]} foreign '
             f'filers excluded by peers), peer sets: {summary["peer_sets"]} on two bases.', '',
             f'Checks passed: {passed:,}. Violations: {len(violations)}. Gaps (each with its reason): {len(gaps)}.', '']
    if violations:
        lines += ['## Violations', '', '| Company | Collector | Invariant | Line | Year | Detail |', '|---|---|---|---|---|---|']
        lines += [f'| {item["ticker"]} | {item["collector"]} | {item["invariant"]} | {item["line"]} | {item["year"]} | '
                  f'{str(item["detail"])[:300].replace("|", "/")} |' for item in violations]
        lines.append('')
    lines += ['## Gaps', '', '| Company | Collector | Line | Year | Reason |', '|---|---|---|---|---|']
    lines += [f'| {item["ticker"]} | {item["collector"]} | {item["line"]} | {item["year"]} | {str(item["reason"])[:400].replace("|", "/")} |'
              for item in gaps]
    (out / 'report.md').write_text('\n'.join(lines) + '\n')
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--cache', required=True)
    parser.add_argument('--out', default=None)
    parser.add_argument('--record', action='store_true', help='fetch what the cache lacks (sec.gov and Yahoo)')
    parser.add_argument('--only', default=None, help='comma-separated tickers')
    parser.add_argument('--jobs', type=int, default=1)
    parser.add_argument('--no-peers', action='store_true')
    parser.add_argument('--no-history', action='store_true')
    parser.add_argument('--check-only', action='store_true', help='check the saved outputs without rerunning')
    parser.add_argument('--fixtures', default=None, help='write the trimmed fixtures of the CI slice to this folder and stop')
    args = parser.parse_args(argv)
    if args.fixtures:
        manifest = export_fixtures(args.fixtures, args.cache)
        print(json.dumps({ticker: len(item['files']) for ticker, item in manifest.items()}))
        return 0
    out = Path(args.out or Path(args.cache) / 'out')
    only = set(args.only.split(',')) if args.only else None
    # Rivals (cik 0) are read only inside their peer sets, never as history cases of their own.
    tickers = [ticker for ticker in COMPANIES if COMPANIES[ticker]['cik'] and (not only or ticker in only)]
    if args.check_only:
        (out / 'checks').mkdir(parents=True, exist_ok=True)
        for stale in (out / 'checks').glob('*.json'):
            stale.unlink()
        if not args.no_history:
            with ProcessPoolExecutor(max_workers=max(1, args.jobs)) as pool:
                for ticker, status, seconds in pool.map(_recheck_job, [(ticker, args.cache, out) for ticker in tickers]):
                    print(f'recheck history {ticker:6} {status} ({seconds:.0f}s)', flush=True)
        if not args.no_peers:
            for subject, rivals in PEER_SETS:
                for basis in BASES:
                    if not only or subject in only or set(rivals) & only:
                        name, status, _ = recheck_peers(subject, rivals, basis, out)
                        print(f'recheck peers {name:24} {status}', flush=True)
    if not args.check_only and not args.no_history:
        jobs = [(ticker, args.cache, out, args.record) for ticker in tickers]
        with ProcessPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            for ticker, status, seconds in pool.map(_history_job, jobs):
                print(f'history {ticker:6} {status} ({seconds:.0f}s)', flush=True)
    if not args.check_only and not args.no_peers:
        sets = [(subject, rivals, basis, args.cache, out, args.record) for subject, rivals in PEER_SETS for basis in BASES
                if not only or subject in only or set(rivals) & only]
        with ProcessPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            for name, status, seconds in pool.map(_peers_job, sets):
                print(f'peers {name:24} {status} ({seconds:.0f}s)', flush=True)
    summary = report(out)
    print(json.dumps(summary, indent=1))
    return 0 if not summary['violations'] else 1


if __name__ == '__main__':
    sys.exit(main())

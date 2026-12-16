"""Optional, spend-capped client for TypeSafe Jev 1.14 via OpenRouter decisions.

Data boundary
-------------
Only public SEC-derived filing text may be sent through the filing client: the opening
of a 10-K Item 1 business description for scope classification, and public XBRL
face-statement titles, section headings, row labels, concept names, row
positions and first reported values for statement line mapping. Never send
unpublished report prose, drafts, user notes or credentials. Inputs exceeding
the module's byte or row limits are refused before any network request is made.

Key and error boundary
----------------------
The API key is read only from ``OPENROUTER_API_KEY`` and is held in a private
closure: it is never stored on instance attributes, printed, logged, included in
exception messages or saved to disk. Provider error bodies and headers are never
echoed. When there is no key, when the run is offline, when an input exceeds its
size limit, when a call would exceed the per-run spend cap ($0.25 by default),
or on any transport, HTTP or validation error, the functions return ``None`` so
that callers keep their deterministic rules. Spending reservations are persisted
to ``ledger.json`` in the cache directory before each request and retained
whenever billing is uncertain.

Question wordings
-----------------
Both prompts reuse the exact wordings that passed the 29 November 2026 bake-off
(at most 1% wrong at 0.9 confidence with at least 50% coverage):
1. ``SCOPE_QUESTIONS`` from ``run_scope.py`` (0 errors in 255 decided at 0.9,
   92.4% coverage).
2. ``LINE_QUESTIONS`` from ``run_lines2.py``, the second line-mapping wording,
   whose criteria distinguish balance-sheet amounts at a date from cash-flow
   statement flows for a period (0 errors in 814 decided at 0.9, 90.6%
   coverage). The first wording's separate ``role`` question (whole line vs part
   of a sum) failed the bake-off at 74.4% accuracy because sums depend on the
   other rows presented; ``Q2`` omits it, ``role`` is returned as ``None``, and
   code invariants decide totals and parts.

Call sites and caller rules for later wiring
--------------------------------------------
Do not trust Jev below ``CONFIDENCE_THRESHOLD`` (0.9) and never let Jev override
accounting identities or subtotal checks:

1. Scope classification (``history.filer_scope``, ``history.scope_from_submissions``
   and ``history.collect_history``; the reading is acted on before any paid
   call by ``report_stage.scope_gate`` (``report_stage.collect_before_plan``
   and ``pipeline._run``, before the router is built), which refuses a filer
   whose ``supported`` is False and stops when it is None; the SIC-code
   ``inputs.operating_company_gate`` runs beside it; ``peers.company`` uses it
   when screening peer filers):
   - Pass the opening of the registrant's latest 10-K Item 1 business section
     from ``dossier`` to ``classify_filer(business_text, client=jev_client,
     company=entity_name)``.
   - ``filer_scope`` runs its deterministic filing-and-statement rules first and
     uses Jev as a second signal. The three shapes added on 30 November 2026
     (SPAC-born registrants, merger successors, Up-C structures) are read from
     filings and figures only; Jev is not asked about them.
   - ``classify_filer`` returns ``None`` when Jev is unavailable or its
     confidence is below 0.9; in that case ``filer_scope`` keeps its rule
     decision.
   - When ``classify_filer`` returns a category (confidence >= 0.9), compare it
     with ``filer_scope``'s category (captive-finance manufacturers correspond
     to ``'operating'`` in Jev): any disagreement means refuse (mark the filer
     out of v1 scope and record both signals in ``reasons`` and ``evidence``).

2. Statement line mapping (``history.face_statements`` and face readers
   ``history.face_debt``, ``history.face_cash``, ``history.face_preferred``,
   ``history.face_equity``, ``history.face_share_parts``, and the income and
   cash-flow face guards in ``history.annual_record``, ``face_top_line`` and
   ``face_net_income``; reused by ``peers._face_guard`` and ``peers.company``):
   - Pass the statement's presented rows to
     ``map_statement_rows(rows, client=jev_client)``.
   - Take Jev's ``standard_line`` only at confidence 0.9 or above
     (``row['standard_line'] is not None``; ``'none'`` means Jev is >= 0.9
     confident the row belongs to none of the standard lines).
   - When ``map_statement_rows`` returns ``None`` or a row's confidence is below
     0.9 (``row['standard_line'] is None``), keep the concept-name and label
     rules.

3. Code invariants still decide:
   - Balance-sheet identity (``Assets = Liabilities + Equity``), contiguous and
     group subtotal elimination (``history._run_totals``,
     ``history._without_covered``), section placement guards, share-count
     reference brackets (``history.share_count``, ``history.share_tie``), and
     EPS and segment tie-outs remain authoritative over any individual row
     mapping.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import threading
from typing import Any, Callable, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.request import Request

from .sec_http import open_http, user_agent

_LOG = logging.getLogger(__name__)

MODEL = 'typesafe/jev-1.14'
DECISIONS_URL = 'https://openrouter.ai/api/alpha/decisions'
ALLOWED_HOSTS = frozenset({'openrouter.ai'})
API_KEY_ENV = 'OPENROUTER_API_KEY'

CONFIDENCE_THRESHOLD = 0.9
DEFAULT_SPEND_CAP = 0.25
DEFAULT_TIMEOUT = 60
INPUT_COST_PER_MILLION = 0.042
# Empirical minimum across all 899 bake-off line requests and 276 scope requests
# is 2.80 UTF-8 bytes per input token; 2.75 bounds every observed request above
# its billed token count without inflating small-cap budgets.
_BYTES_PER_TOKEN_FLOOR = 2.75

MAX_BUSINESS_BYTES = 32_768
MAX_COMPANY_BYTES = 512
MAX_ROW_FIELD_BYTES = 2_048
MAX_CONTEXT_ROWS = 20
MAX_ROWS = 500
MAX_STATE_BYTES = 40_960
MAX_RESPONSE_BYTES = 1_000_000

_SAFE_LABEL = re.compile(r'[A-Za-z0-9_./:@+\-]{1,200}\Z')

# Exact scope classification wording from jev-bakeoff-work/run_scope.py.
SCOPE_CRITERIA: dict[str, str] = {
    'bank': 'A bank or deposit-taker: takes deposits and makes loans, or is a bank holding company, savings institution, or a card issuer that funds itself with deposits.',
    'insurer': 'An insurer or reinsurer: its main business is writing insurance or annuity contracts and investing the premiums and reserves.',
    'other_financial': 'A financial company that is neither a bank nor an insurer: broker-dealer, asset manager, exchange, rating or index provider, private equity or alternative asset manager.',
    'reit': 'A real estate investment trust: owns and operates real property or real-estate assets and passes income to holders as a REIT.',
    'utility': 'A regulated or integrated electric, gas or water utility, or a power generator and retailer in the utility sector.',
    'partnership_or_trust': "A limited partnership, master limited partnership, or a royalty or other trust whose units are the registrant's securities.",
    'operating': 'An operating company that sells goods or services to customers: industry, technology, retail, health care, energy producer, telecom, media and the like, even where it also has a finance arm or holds investments.',
}

SCOPE_QUESTIONS: dict[str, dict[str, Any]] = {
    'category': {
        'type': 'choice',
        'instructions': 'From the opening of Item 1 (Business) of its annual report, what kind of company is the registrant?',
        'criteria': SCOPE_CRITERIA,
    },
}

# Exact passing (v2) statement line mapping wording from jev-bakeoff-work/run_lines.py + run_lines2.py.
LINE_CRITERIA: dict[str, str] = {
    'revenue': 'Total revenue or net sales of the company for the period (the top line of the income statement), not a part of it and not revenue net of costs.',
    'operating_income': 'Operating income, operating profit or earnings from operations: the profit after operating costs and before interest and income taxes.',
    'income_tax_expense': 'The income tax provision or expense (or benefit) for the period.',
    'net_income': 'Net income or net earnings for the period, including or attributable to the parent, as presented at the bottom of the income statement.',
    'operating_cash_flow': 'Net cash provided by (used in) operating activities, the total of the operating section of the cash flow statement.',
    'capital_expenditure': 'Cash paid to buy property, plant and equipment (capital expenditure).',
    'equity': "The total equity or total stockholders' equity line on the balance sheet (the total itself). Components such as retained earnings, paid-in capital or accumulated other comprehensive income are not this line.",
    'preferred_stock': 'The carrying value of preferred stock presented on the balance sheet.',
    'cash_and_equivalents': 'Cash and cash equivalents on the balance sheet.',
    'short_term_investments': 'Short-term investments or marketable securities held as current assets.',
    'short_term_debt': 'Balance sheet amount of borrowings due within a year: short-term debt, commercial paper, the current portion of long-term debt, current maturities. Not a cash flow (proceeds, issuance, repayment) and not an operating lease liability.',
    'long_term_debt': 'Balance sheet amount of long-term debt, notes, bonds, loans or borrowings due after one year, not owed to affiliates. Not a cash flow (proceeds, issuance, repayment) and not a lease.',
    'related_party_debt': 'Balance sheet amount of debt, notes or loans owed to affiliates, a parent company or other related parties.',
    'lease_liability': 'Balance sheet finance lease or capital lease obligation. An operating lease liability or a repayment of leases is not this line.',
    'shares_outstanding': 'The number of common shares outstanding at the balance sheet date.',
    'shares_issued': 'The number of common shares issued (before deducting treasury shares).',
    'treasury_shares': 'The number of common shares held in treasury.',
    'diluted_shares': 'The weighted average number of diluted shares used for diluted earnings per share (a share count, not a per-share amount).',
    'none': 'None of the standard lines above. This includes cash flow statement items other than the two cash flow lines (adjustments, working-capital changes, proceeds and repayments of debt, dividends), expenses, gross profit, income before taxes, interest, per-share amounts, retained earnings, paid-in capital, other assets and liabilities.',
}

LINE_QUESTIONS: dict[str, dict[str, Any]] = {
    'line': {
        'type': 'choice',
        'instructions': 'Which standard line of a company history does this statement row belong to? Use the statement title: balance sheet rows are amounts at a date; cash flow rows are flows for a period.',
        'criteria': LINE_CRITERIA,
    },
}

COARSE_LINE_OF: dict[str, str] = {
    'short_term_debt': 'total_debt',
    'long_term_debt': 'total_debt',
    'related_party_debt': 'total_debt',
    'lease_liability': 'total_debt',
    'cash_and_equivalents': 'cash_and_current_investments',
    'short_term_investments': 'cash_and_current_investments',
    'shares_issued': 'shares_outstanding',
    'treasury_shares': 'shares_outstanding',
}


def _valid_number(value: Any, *, integer: bool = False) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value) and value >= 0 and (not integer or value == int(value))
    except OverflowError:
        return False


def _unit_float(value: Any) -> float | None:
    if not _valid_number(value):
        return None
    number = float(value)
    return number if 0.0 <= number <= 1.0 else None


def _safe_label(value: Any, default: str = 'unknown') -> str:
    return value if isinstance(value, str) and _SAFE_LABEL.fullmatch(value) else default


def _utf8_bytes(text: str) -> bytes | None:
    if not isinstance(text, str):
        return None
    try:
        return text.encode('utf-8')
    except UnicodeEncodeError:
        return None


def _estimate_cost(body_byte_length: int) -> float:
    tokens = math.ceil(max(body_byte_length, 1) / _BYTES_PER_TOKEN_FLOOR)
    return tokens * (INPUT_COST_PER_MILLION / 1_000_000.0)


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'.{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
    text = json.dumps(payload, sort_keys=True, allow_nan=False)
    temporary.write_text(text, encoding='utf-8')
    os.replace(temporary, path)


def _default_transport(request: Request, timeout: float = DEFAULT_TIMEOUT):
    return open_http(request, timeout=timeout, allowed_hosts=ALLOWED_HOSTS)


def _sanitize_choice_answer(raw: Any, allowed_choices: Mapping[str, str]) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or raw.get('type') != 'choice':
        return None
    choice = raw.get('choice')
    if not isinstance(choice, str) or choice not in allowed_choices:
        return None
    confidence = _unit_float(raw.get('confidence'))
    if confidence is None:
        return None
    raw_probs = raw.get('probabilities')
    if not isinstance(raw_probs, dict):
        return None
    probabilities: dict[str, float] = {}
    for key in allowed_choices:
        prob = _unit_float(raw_probs.get(key, 0.0))
        if prob is None:
            return None
        probabilities[key] = prob
    if any(key not in allowed_choices for key in raw_probs):
        return None
    prob_sum = math.fsum(probabilities.values())
    if not (0.90 <= prob_sum <= 1.10):
        return None
    return {
        'type': 'choice',
        'choice': choice,
        'probabilities': probabilities,
        'confidence': confidence,
    }


def _sanitize_response(raw: Any, questions: Mapping[str, Mapping[str, Any]]) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    raw_answers = raw.get('answers')
    if not isinstance(raw_answers, dict):
        return None
    answers: dict[str, dict[str, Any]] = {}
    for q_name, q_spec in questions.items():
        if q_spec.get('type') != 'choice':
            return None
        criteria = q_spec.get('criteria')
        if not isinstance(criteria, Mapping):
            return None
        cleaned = _sanitize_choice_answer(raw_answers.get(q_name), criteria)
        if cleaned is None:
            return None
        answers[q_name] = cleaned

    raw_usage = raw.get('usage')
    usage: dict[str, Any] = {}
    if isinstance(raw_usage, dict):
        if _valid_number(raw_usage.get('cost')):
            usage['cost'] = float(raw_usage['cost'])
        if _valid_number(raw_usage.get('input_tokens'), integer=True):
            usage['input_tokens'] = int(raw_usage['input_tokens'])
        if _valid_number(raw_usage.get('output_tokens'), integer=True):
            usage['output_tokens'] = int(raw_usage['output_tokens'])

    return {
        'model': _safe_label(raw.get('model'), MODEL),
        'answers': answers,
        'usage': usage,
    }


class _DecisionTransport:
    """Shared billing and response validation. Each client pins its own route."""

    _endpoint = DECISIONS_URL
    _sanitize = staticmethod(_sanitize_response)
    _reserve = staticmethod(_estimate_cost)
    _max_state_bytes = MAX_STATE_BYTES

    def __init__(
        self,
        cache_dir: str | os.PathLike[str],
        *,
        spend_cap: float = DEFAULT_SPEND_CAP,
        offline: bool = False,
        environ: Mapping[str, str] | None = None,
        transport: Callable[..., Any] | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        if not isinstance(cache_dir, (str, os.PathLike)) or not str(cache_dir).strip():
            raise ValueError('cache_dir must be a non-empty path')
        if not _valid_number(spend_cap):
            raise ValueError('spend_cap must be a finite nonnegative number')
        if not _valid_number(timeout) or float(timeout) <= 0:
            raise ValueError('timeout must be a finite positive number')

        self.cache_dir = Path(cache_dir)
        self.spend_cap = float(spend_cap)
        self.offline = bool(offline)
        self.timeout = float(timeout)
        self.last_status: str = 'ready'

        env = os.environ if environ is None else environ
        raw_key = env.get(API_KEY_ENV, '') if isinstance(env, Mapping) else ''
        clean_key = raw_key.strip() if isinstance(raw_key, str) else ''
        if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in clean_key):
            clean_key = ''
        self._has_key = bool(clean_key)
        auth_value = ('Bearer ' + clean_key) if clean_key else None
        self._auth_header: Callable[[], str | None] = lambda: auth_value
        del raw_key, clean_key

        self._transport = _default_transport if transport is None else transport
        self._lock = threading.Lock()
        self._stopped = False
        self._ledger: list[dict[str, Any]] = []
        self._load_existing_ledger()

    def __repr__(self) -> str:
        return (
            f'JevClient(cache_dir={str(self.cache_dir)!r}, spend_cap={self.spend_cap!r}, '
            f'offline={self.offline!r}, has_key={self._has_key!r})'
        )

    __str__ = __repr__

    @property
    def has_key(self) -> bool:
        return self._has_key

    @property
    def stopped(self) -> bool:
        with self._lock:
            return self._stopped

    @property
    def available(self) -> bool:
        with self._lock:
            return self._has_key and not self.offline and not self._stopped

    @property
    def spent(self) -> float:
        with self._lock:
            return self._spent_locked()

    @property
    def ledger(self) -> list[dict[str, Any]]:
        with self._lock:
            return [json.loads(json.dumps(row)) for row in self._ledger]

    def _ledger_path(self) -> Path:
        return self.cache_dir / 'ledger.json'

    def _cache_path(self, digest: str) -> Path:
        return self.cache_dir / 'responses' / f'{digest}.json'

    def _spent_locked(self) -> float:
        return math.fsum(float(row.get('charged_or_reserved_usd', 0.0)) for row in self._ledger)

    def _load_existing_ledger(self) -> None:
        path = self._ledger_path()
        if not path.exists():
            return
        try:
            if path.stat().st_size > MAX_RESPONSE_BYTES * 5:
                self._stopped = True
                self.last_status = 'ledger_unreadable'
                return
            loaded = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(loaded, list):
                raise ValueError('ledger must be a list')
            cleaned: list[dict[str, Any]] = []
            for entry in loaded:
                if not isinstance(entry, dict):
                    raise ValueError('ledger row must be an object')
                charge = entry.get('charged_or_reserved_usd', entry.get('reserved_usd'))
                if not _valid_number(charge):
                    raise ValueError('ledger row missing valid charge')
                row = dict(entry)
                row['charged_or_reserved_usd'] = float(charge)
                cleaned.append(row)
            self._ledger = cleaned
        except (OSError, ValueError):
            # Uncertain prior spending in this cache folder: stop rather than reset spend to zero.
            self._stopped = True
            self.last_status = 'ledger_unreadable'
            _LOG.debug('Jev ledger unreadable; client stopped to preserve spend boundary')

    def _save_ledger_locked(self) -> None:
        _atomic_write_json(self._ledger_path(), self._ledger)

    def _record_refusal(self, status: str) -> None:
        with self._lock:
            self.last_status = status

    def decide(
        self,
        state: Any,
        questions: Mapping[str, Mapping[str, Any]],
        *,
        stage: str = 'jev_decide',
        model: str = MODEL,
        url: str = DECISIONS_URL,
    ) -> dict[str, Any] | None:
        """Run one Jev decisions request; return sanitized response or None."""
        if model != MODEL or url != self._endpoint:
            self._record_refusal('endpoint_refused')
            return None
        if self.offline:
            self._record_refusal('offline')
            return None
        auth = self._auth_header()
        if not auth:
            self._record_refusal('no_key')
            return None

        try:
            state_bytes = json.dumps(state, sort_keys=True, allow_nan=False).encode('utf-8')
        except (TypeError, ValueError, UnicodeEncodeError):
            self._record_refusal('invalid_input')
            return None
        if len(state_bytes) > self._max_state_bytes:
            self._record_refusal('size_refused')
            return None

        try:
            body_text = json.dumps(
                {'model': MODEL, 'state': state, 'questions': questions},
                sort_keys=True,
                allow_nan=False,
            )
            body_bytes = body_text.encode('utf-8')
        except (TypeError, ValueError, UnicodeEncodeError):
            self._record_refusal('invalid_input')
            return None

        digest = hashlib.sha256(body_bytes).hexdigest()
        cache_path = self._cache_path(digest)

        with self._lock:
            if self._stopped:
                self.last_status = 'cap_exceeded'
                return None
            if cache_path.is_file():
                try:
                    if cache_path.stat().st_size <= MAX_RESPONSE_BYTES:
                        cached_raw = json.loads(cache_path.read_text(encoding='utf-8'))
                        cached = self._sanitize(cached_raw, questions)
                        if cached is not None:
                            self.last_status = 'cache_hit'
                            return cached
                except (OSError, ValueError):
                    pass

            reserve = self._reserve(len(body_bytes))
            if self._spent_locked() + reserve > self.spend_cap:
                self._stopped = True
                self.last_status = 'cap_exceeded'
                _LOG.debug('Jev spend cap reached before request')
                return None

            ledger_row: dict[str, Any] = {
                'stage': _safe_label(stage, 'jev_decide'),
                'model': MODEL,
                'reserved_usd': reserve,
                'charged_or_reserved_usd': reserve,
                'status': 'pending',
            }
            self._ledger.append(ledger_row)
            try:
                self._save_ledger_locked()
            except OSError:
                self._ledger.pop()
                self.last_status = 'ledger_write_failed'
                return None

        request = Request(
            self._endpoint,
            data=body_bytes,
            method='POST',
            headers={
                'Authorization': auth,
                'Content-Type': 'application/json',
                'Accept': 'application/json',
                'User-Agent': user_agent(DECISIONS_URL),
            },
        )
        del auth

        try:
            with self._transport(request, timeout=self.timeout) as response:
                raw_bytes = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            code = int(exc.code) if isinstance(getattr(exc, 'code', None), int) else 0
            try:
                exc.close()
            except Exception:
                pass
            with self._lock:
                ledger_row['status'] = 'failed_http'
                ledger_row['http_status'] = code
                if code in (400, 401, 402, 403):
                    ledger_row['charged_or_reserved_usd'] = 0.0
                    ledger_row['released_reason'] = 'request refused before generation; not billable'
                try:
                    self._save_ledger_locked()
                except OSError:
                    pass
                self.last_status = 'http_error'
            _LOG.debug('Jev request failed with HTTP %d', code)
            return None
        except (URLError, TimeoutError, OSError, ValueError, RuntimeError, Exception) as exc:
            with self._lock:
                ledger_row['status'] = 'failed_transport'
                try:
                    self._save_ledger_locked()
                except OSError:
                    pass
                self.last_status = 'transport_error'
            _LOG.debug('Jev transport error: %s', type(exc).__name__)
            return None

        if not isinstance(raw_bytes, (bytes, bytearray)) or len(raw_bytes) > MAX_RESPONSE_BYTES:
            with self._lock:
                ledger_row['status'] = 'invalid_response'
                try:
                    self._save_ledger_locked()
                except OSError:
                    pass
                self.last_status = 'invalid_response'
            return None

        try:
            decoded = json.loads(bytes(raw_bytes).decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            with self._lock:
                ledger_row['status'] = 'invalid_response'
                try:
                    self._save_ledger_locked()
                except OSError:
                    pass
                self.last_status = 'invalid_response'
            return None

        cleaned = self._sanitize(decoded, questions)
        raw_usage = decoded.get('usage') if isinstance(decoded, dict) else None
        reported_cost = raw_usage.get('cost') if isinstance(raw_usage, dict) else None
        in_tokens = raw_usage.get('input_tokens') if isinstance(raw_usage, dict) else None
        out_tokens = raw_usage.get('output_tokens') if isinstance(raw_usage, dict) else None

        ledger_usage: dict[str, Any] = {}
        if _valid_number(reported_cost):
            ledger_usage['cost'] = float(reported_cost)
        if _valid_number(in_tokens, integer=True):
            ledger_usage['prompt_tokens'] = int(in_tokens)
        if _valid_number(out_tokens, integer=True):
            ledger_usage['completion_tokens'] = int(out_tokens)

        with self._lock:
            if ledger_usage:
                ledger_row['usage'] = ledger_usage
            if 'cost' in ledger_usage:
                ledger_row['charged_or_reserved_usd'] = ledger_usage['cost']
            if isinstance(decoded, dict) and decoded.get('model') is not None:
                ledger_row['actual_model'] = _safe_label(decoded.get('model'), MODEL)
            if cleaned is None:
                ledger_row['status'] = 'incomplete'
                try:
                    self._save_ledger_locked()
                except OSError:
                    pass
                self.last_status = 'invalid_response'
                return None

            ledger_row['status'] = 'complete'
            try:
                self._save_ledger_locked()
                _atomic_write_json(cache_path, cleaned)
            except OSError:
                pass
            self.last_status = 'ok'
            return cleaned


class JevClient(_DecisionTransport):
    """Filing checks on public Item 1 and statement rows only."""


Client = JevClient


def classify_filer(
    business_text: str,
    *,
    client: JevClient | None,
    company: str | None = None,
) -> dict[str, Any] | None:
    """Classify a filer from its public 10-K Item 1 business opening.

    Returns ``{'category', 'probabilities', 'confidence'}`` when Jev responds
    with confidence >= 0.9, or ``None`` (telling the caller to keep its rules)
    when confidence is below 0.9, when there is no key, when offline, when the
    input exceeds ``MAX_BUSINESS_BYTES``, when the spend cap would be exceeded,
    or on any error.
    """
    if client is None:
        return None
    if not isinstance(business_text, str):
        client._record_refusal('invalid_input')
        return None
    encoded = _utf8_bytes(business_text)
    if encoded is None:
        client._record_refusal('invalid_input')
        return None
    if len(encoded) > MAX_BUSINESS_BYTES:
        client._record_refusal('size_refused')
        return None
    if not business_text.strip():
        client._record_refusal('invalid_input')
        return None

    company_str = ''
    if company is not None:
        if not isinstance(company, str):
            client._record_refusal('invalid_input')
            return None
        company_bytes = _utf8_bytes(company)
        if company_bytes is None:
            client._record_refusal('invalid_input')
            return None
        if len(company_bytes) > MAX_COMPANY_BYTES:
            client._record_refusal('size_refused')
            return None
        company_str = company

    state = {
        'company': company_str,
        'item_1_business_opening': business_text,
    }
    response = client.decide(state, SCOPE_QUESTIONS, stage='jev_scope')
    if response is None:
        return None
    answer = (response.get('answers') or {}).get('category')
    if not isinstance(answer, dict):
        return None
    confidence = answer.get('confidence')
    if not _valid_number(confidence) or float(confidence) < CONFIDENCE_THRESHOLD:
        return None
    return {
        'category': answer['choice'],
        'probabilities': dict(answer['probabilities']),
        'confidence': float(confidence),
    }


def _bounded_str(value: Any, *, allow_empty: bool = True) -> tuple[str | None, str | None]:
    if value is None and allow_empty:
        return '', None
    if not isinstance(value, str):
        return None, 'invalid_input'
    raw = _utf8_bytes(value)
    if raw is None:
        return None, 'invalid_input'
    if len(raw) > MAX_ROW_FIELD_BYTES:
        return None, 'size_refused'
    if not allow_empty and not value.strip():
        return None, 'invalid_input'
    return value, None


def _bounded_str_list(value: Any) -> tuple[list[str] | None, str | None]:
    if value is None:
        return [], None
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        return None, 'invalid_input'
    if len(value) > MAX_CONTEXT_ROWS:
        return None, 'size_refused'
    items: list[str] = []
    for item in value:
        text, err = _bounded_str(item, allow_empty=True)
        if err is not None or text is None:
            return None, err or 'invalid_input'
        items.append(text)
    return items, None


def _prepare_row(row: Any, index: int, total_rows: int) -> tuple[Any, dict[str, Any] | None, str | None]:
    if not isinstance(row, Mapping):
        return None, None, 'invalid_input'

    if 'row_id' in row and row['row_id'] is not None:
        row_id = row['row_id']
    elif 'id' in row and row['id'] is not None:
        row_id = row['id']
    else:
        row_id = index
    if isinstance(row_id, str):
        id_bytes = _utf8_bytes(row_id)
        if id_bytes is None:
            return None, None, 'invalid_input'
        if len(id_bytes) > MAX_ROW_FIELD_BYTES:
            return None, None, 'size_refused'
    elif isinstance(row_id, bool) or not isinstance(row_id, int):
        return None, None, 'invalid_input'

    raw_label = row['row_label'] if 'row_label' in row else row.get('label')
    label, err = _bounded_str(raw_label, allow_empty=False)
    if err is not None or label is None:
        return None, None, err or 'invalid_input'

    raw_statement = row['statement_title'] if 'statement_title' in row else row.get('statement', '')
    statement_title, err = _bounded_str(raw_statement, allow_empty=True)
    if err is not None or statement_title is None:
        return None, None, err or 'invalid_input'

    raw_section = row['section_heading_above'] if 'section_heading_above' in row else row.get('section', '')
    section, err = _bounded_str(raw_section, allow_empty=True)
    if err is not None or section is None:
        return None, None, err or 'invalid_input'

    raw_concept = row['xbrl_concept'] if 'xbrl_concept' in row else row.get('concept')
    if raw_concept is None:
        concept: str | None = None
    else:
        concept, err = _bounded_str(raw_concept, allow_empty=True)
        if err is not None:
            return None, None, err

    raw_before = row['rows_before'] if 'rows_before' in row else row.get('before')
    before, err = _bounded_str_list(raw_before)
    if err is not None or before is None:
        return None, None, err or 'invalid_input'

    raw_after = row['rows_after'] if 'rows_after' in row else row.get('after')
    after, err = _bounded_str_list(raw_after)
    if err is not None or after is None:
        return None, None, err or 'invalid_input'

    if 'position' in row and isinstance(row['position'], str):
        position, err = _bounded_str(row['position'], allow_empty=False)
        if err is not None or position is None:
            return None, None, err or 'invalid_input'
    else:
        raw_idx = row.get('index', row.get('position', index))
        raw_total = row.get('n_rows', total_rows)
        if (isinstance(raw_idx, bool) or not isinstance(raw_idx, int) or raw_idx < 0 or
                isinstance(raw_total, bool) or not isinstance(raw_total, int) or raw_total < 1):
            return None, None, 'invalid_input'
        position = 'row %d of %d' % (raw_idx + 1, raw_total)

    raw_first = row['first_value_shown'] if 'first_value_shown' in row else row.get('first_value', '')
    if raw_first is None:
        first_value = ''
    elif isinstance(raw_first, (int, float)) and not isinstance(raw_first, bool):
        if not math.isfinite(raw_first):
            return None, None, 'invalid_input'
        first_value = str(raw_first)
    else:
        fv, err = _bounded_str(raw_first, allow_empty=True)
        if err is not None or fv is None:
            return None, None, err or 'invalid_input'
        first_value = fv

    state = {
        'statement_title': statement_title,
        'section_heading_above': section,
        'row_label': label,
        'xbrl_concept': concept,
        'rows_before': before,
        'rows_after': after,
        'position': position,
        'first_value_shown': first_value,
    }
    try:
        encoded_state = json.dumps(state, sort_keys=True, allow_nan=False).encode('utf-8')
    except (TypeError, ValueError, UnicodeEncodeError):
        return None, None, 'invalid_input'
    if len(encoded_state) > MAX_STATE_BYTES:
        return None, None, 'size_refused'
    return row_id, state, None


def map_statement_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    client: JevClient | None,
) -> list[dict[str, Any]] | None:
    """Map public SEC face-statement rows to standard history lines.

    Returns ``[{'row_id', 'standard_line', 'role', 'confidence'}, ...]`` in the
    order of ``rows``, or ``None`` when there is no key, when offline, when any
    input exceeds the size limits, when the spend cap would be exceeded, or on
    any error.

    For any row whose confidence is below ``CONFIDENCE_THRESHOLD`` (0.9),
    ``standard_line`` is ``None`` so that the caller keeps its deterministic
    concept and label rules. ``role`` is ``None`` because the passing v2 prompt
    omits the role question and leaves subtotal/part checks to code invariants.
    """
    if client is None:
        return None
    if client.offline:
        client._record_refusal('offline')
        return None
    if not client.has_key:
        client._record_refusal('no_key')
        return None
    if client.stopped:
        client._record_refusal('cap_exceeded')
        return None
    if isinstance(rows, (str, bytes, Mapping)) or not isinstance(rows, Sequence):
        client._record_refusal('invalid_input')
        return None
    if len(rows) > MAX_ROWS:
        client._record_refusal('size_refused')
        return None
    if not rows:
        return []

    prepared: list[tuple[Any, dict[str, Any]]] = []
    total = len(rows)
    for idx, row in enumerate(rows):
        row_id, state, err = _prepare_row(row, idx, total)
        if err is not None or state is None:
            client._record_refusal(err or 'invalid_input')
            return None
        prepared.append((row_id, state))

    mapped: list[dict[str, Any]] = []
    for row_id, state in prepared:
        response = client.decide(state, LINE_QUESTIONS, stage='jev_line_map')
        if response is None:
            return None
        answer = (response.get('answers') or {}).get('line')
        if not isinstance(answer, dict):
            return None
        confidence = answer.get('confidence')
        if not _valid_number(confidence):
            return None
        conf = float(confidence)
        standard_line = answer['choice'] if conf >= CONFIDENCE_THRESHOLD else None
        mapped.append({
            'row_id': row_id,
            'standard_line': standard_line,
            'role': None,
            'confidence': conf,
        })
    return mapped

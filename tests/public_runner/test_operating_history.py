"""Offline checks for discrete quarter amounts, share bases and archive replay."""
from copy import deepcopy
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from investmentideas import cash_record as cash, complete_edition, evidence_tables, fieldwork
from investmentideas import operating_history as record

M = 1_000_000


def fixture():
    plan = dict(currency='CAD', valuation_date='2026-01-31', source_refs={'revenue': 'S8'},
                input_dates={'revenue': {'start_date': '2024-07-01', 'end_date': '2025-06-30'}},
                actuals={'revenue': 1000*M})
    source = dict(id='S8', kind='sec_facts', source_tier='regulatory_primary',
                  data=dict(metadata=dict(cik=32)))
    tags = {}

    def add(tag, value, meta):
        unit = 'shares' if tag in evidence_tables.SPLIT_SHARE_CONCEPTS else 'CAD'
        tags.setdefault(tag, {'units': {unit: []}})['units'][unit].append(dict(meta, val=value*M))

    for year in range(2010, 2027):
        start = f'{year-1}-07-01'
        for q, end in enumerate((f'{year-1}-09-30', f'{year-1}-12-31', f'{year}-03-31', f'{year}-06-30'), 1):
            filed = (date.fromisoformat(end) + timedelta(days=32)).isoformat()
            meta = dict(end=end, filed=filed, form='10-K' if q == 4 else '10-Q',
                        accn=f'0000000032-{filed[2:4]}-{q:06d}')
            add(record.COMMON, 90, meta)
            meta['start'] = start
            add('Revenues', q*250, meta)
            add(cash.CFO, [10, 80, 90, 150][q-1], meta)
            add(cash.CAPEX, [20, 30, 40, 70][q-1], meta)
            if q == 4:
                add(record.DILUTED, 100, meta)
                if year == 2025:
                    add(evidence_tables.ACQUISITIONS[0], 13, meta)
    return plan, [source], dict(cik=32, facts={'us-gaap': tags})


class OperatingHistory(unittest.TestCase):
    def test_noncalendar_quarters_and_cutoff(self):
        plan, sources, payload = fixture()
        original = deepcopy((plan, sources, payload))
        study = record.study(plan, {}, sources, payload)
        text = study['text']
        self.assertIn('15 reported fiscal years', text)
        self.assertIn('61 of 61 identified quarters', text)
        self.assertIn('CAD millions', text)
        self.assertNotIn('2010-06-30', text)
        self.assertIn('| 2011-06-30 | 1,000.0 | 150.0 | 70.0 | 80.0 | — | 90.000 | 100.000 |', text)
        self.assertIn('| 2025-06-30 | 1,000.0 | 150.0 | 70.0 | 80.0 | 13.0 | 90.000 | 100.000 |', text)
        self.assertIn('| 2024-12-31 | 92 | 250.0† | 70.0† | 10.0† | 60.0 |', text)
        self.assertIn('| 2025-06-30 | 91 | 250.0† | 60.0† | 30.0† | 30.0 |', text)
        self.assertIn('| 2025-09-30 | 92 | 250.0 | 10.0 | 20.0 | -10.0 |', text)
        self.assertNotIn('2025-12-31', text)
        self.assertIn('four quarters ended 2025-09-30', text)
        self.assertIn('1 of 15 years', text)
        self.assertNotIn('store', text)
        self.assertEqual(original, (plan, sources, payload))

    def test_no_backfill_from_mismatched_or_conflicting_filings(self):
        plan, sources, payload = fixture()
        tags = payload['facts']['us-gaap']
        cash_rows = tags[cash.CFO]['units']['CAD']
        conflict = next(r for r in cash_rows if r['end'] == '2025-03-31')
        cash_rows.append(dict(conflict, val=500*M))
        latest = next(r for r in cash_rows if r['end'] == '2025-09-30')
        for override in (dict(filed='2027-01-31'), dict(filed='2025-08-01'), dict(val=True),
                         dict(form='8-K'), dict(accn='malformed')):
            cash_rows.append({**latest, 'val': 500*M, **override})
        capex_rows = tags[cash.CAPEX]['units']['CAD']
        next(r for r in capex_rows if r['end'] == '2024-12-31')['accn'] = '0000000032-24-900000'
        tags[cash.CAPEX]['units']['USD'] = [dict(r, val=999*M) for r in capex_rows]
        body = record.study(plan, {}, sources, payload)['text']
        for period in ('2024-12-31 | 92', '2025-03-31 | 90', '2025-06-30 | 91'):
            self.assertIn(f'| {period} | 250.0† | — | — | — |', body)
        self.assertIn('| 2025-09-30 | 92 | 250.0 | 10.0 | 20.0 | -10.0 |', body)
        self.assertNotIn('four quarters ended', body)
        self.assertNotIn('999.0', body)

    def test_direct_quarter_sales_and_weighted_shares_without_ytd_sales(self):
        plan, sources, payload = fixture()
        tags = payload['facts']['us-gaap']
        sales = tags['Revenues']['units']['CAD']
        shares = tags[record.DILUTED]['units']['shares']
        for end, start in (('2024-12-31', '2024-10-01'), ('2025-03-31', '2025-01-01')):
            item = next(r for r in sales if r['end'] == end)
            shares.append(dict(item, val=102*M))
            item.update(start=start, val=250*M)
            shares.append(dict(item, val=99*M))
        sales.append(dict(next(r for r in sales if r['end'] == '2025-06-30'), start='2025-04-01', val=250*M))
        body = record.study(plan, {}, sources, payload)['text']
        self.assertIn('| 2024-12-31 | 92 | 250.0 | 70.0† | 10.0† | 60.0 | 90.000 | 99.000 |', body)
        self.assertIn('| 2025-06-30 | 91 | 250.0 | 60.0† | 30.0† | 30.0 | 90.000 | — |', body)
        self.assertNotIn('102.000', body)

    def test_restatement_cannot_manufacture_fourth_quarter(self):
        plan, sources, payload = fixture()
        tags = payload['facts']['us-gaap']
        for tag, value in ((cash.CFO, 190), (cash.CAPEX, 70)):
            rows = tags[tag]['units']['CAD']
            old = next(r for r in rows if r['end'] == '2024-06-30')
            rows.append(dict(old, val=value*M, filed='2025-08-01', accn='0000000032-25-000004'))
        text = record.study(plan, {}, sources, payload)['text']
        self.assertIn('changed from 150.0 (filed 2024-08-01) to 190.0 (filed 2025-08-01)', text)
        self.assertIn('| 2024-06-30 | 91 | 250.0† | — | — | — |', text)
        self.assertIn('| 2024-06-30 | 1,000.0 | 190.0 | 70.0 | 120.0 |', text)

    def test_direct_quarter_disagreeing_with_annual_total(self):
        plan, sources, payload = fixture()
        tags = payload['facts']['us-gaap']
        rows = tags['Revenues']['units']['CAD']
        rows.append(dict(next(r for r in rows if r['end'] == '2025-03-31'), start='2025-01-01', val=500*M))
        text = record.study(plan, {}, sources, payload)['text']
        self.assertIn('| 2025-03-31 | 90 | — | 10.0† | 10.0† | 0.0 |', text)
        self.assertIn('| 2025-06-30 | 91 | — | 60.0† | 30.0† | 30.0 |', text)
        self.assertIn('| 2025-06-30 | 1,000.0 |', text)

    def test_direct_quarter_must_agree_with_ytd_before_trailing_cash_is_printed(self):
        for conflict in (None, cash.CFO, cash.CAPEX, 'Revenues'):
            with self.subTest(conflict=conflict):
                plan, sources, payload = fixture()
                plan['valuation_date'] = '2026-02-15'
                for tag, amount in ((cash.CFO, 70), (cash.CAPEX, 10), ('Revenues', 250)):
                    rows = payload['facts']['us-gaap'][tag]['units']['CAD']
                    ytd = next(r for r in rows if r['end'] == '2025-12-31')
                    rows.append(dict(ytd, start='2025-10-01', val=(1000 if conflict == tag else amount)*M))
                text = record.study(plan, {}, sources, payload)['text']
                sales = '—' if conflict == 'Revenues' else '250.0'
                if conflict in (cash.CFO, cash.CAPEX):
                    self.assertIn(f'| 2025-12-31 | 92 | {sales} | — | — | — |', text)
                    self.assertNotIn('Across the four quarters', text)
                else:
                    self.assertIn(f'| 2025-12-31 | 92 | {sales} | 70.0 | 10.0 | 60.0 |', text)
                    self.assertIn('Across the four quarters ended 2025-12-31, 150.0 of operating cash '
                                  'less 70.0 of capex left 80.0 million.', text)

    def test_share_split_applied_once_and_non_split_recast_withheld(self):
        for factor in (3, 2.85):
            plan, sources, payload = fixture()
            tags = payload['facts']['us-gaap']
            for tag in (record.COMMON, record.DILUTED):
                rows = tags[tag]['units']['shares']
                for row in rows:
                    if row['end'] >= '2025-06-30':
                        row['val'] *= factor
                old = next(row for row in rows if row['end'] == '2024-06-30')
                rows.append(dict(old, val=old['val']*factor, filed='2025-08-01', accn='0000000032-25-000004'))
                rows.append(dict(old, val=old['val']*9, filed='2026-03-01'))
            text = record.study(plan, {}, sources, payload)['text']
            if factor == 3:
                self.assertIn('3× first reflected in filings on 2025-08-01', text)
                self.assertEqual(text.count('| 270.000 | 300.000 |'), 15)
            else:
                self.assertIn('unresolved change of basis', text)
                self.assertIn('| 2023-06-30 | 1,000.0 | 150.0 | 70.0 | 80.0 | — | — | — |', text)
                self.assertIn('| 2024-06-30 | 1,000.0 | 150.0 | 70.0 | 80.0 | — | 256.500 | 285.000 |', text)

    def test_unsupported_and_mismatched_archives(self):
        plan, sources, payload = fixture()
        for overrides in (dict(actuals=dict(revenue=42)), dict(input_dates=dict(revenue=dict(end_date='2024-06-30'))),
                          dict(source_refs=dict(revenue='S3')), dict(currency='USD')):
            self.assertIsNone(record.study(dict(plan, **overrides), {}, sources, payload))
        self.assertIsNone(record.study(plan, {'valuation_date': '2026-01-30'}, sources, payload))
        self.assertIsNone(record.study(plan, {}, sources, dict(payload, cik=33)))
        self.assertIsNone(record.study(plan, {}, sources + sources, payload))
        peer = dict(id='S3', kind='market_snapshot', data=dict(symbol='MSFT'))
        self.assertIsNone(record.study(plan, {}, sources + [peer], payload))
        self.assertIsNone(record.study(plan, {}, sources))
        from tests.public_runner.test_cash_record import fixture as annual_only
        plan, sources, payload = annual_only()
        self.assertIsNone(record.study(plan, {}, sources, payload))

    def test_archive_and_chapter_replay(self):
        plan, sources, payload = fixture()
        result = dict(scenarios={'base': {}})
        raw = json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()
        digest = hashlib.sha256(raw).hexdigest()
        source = sources[0]
        source.update(archive='sources_raw/S8.json', archive_sha256=digest,
                      url='https://data.sec.gov/api/xbrl/companyfacts/CIK0000000032.json')
        source['data']['canonical_payload_sha256'] = digest
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            archive = folder/source['archive']
            archive.parent.mkdir()
            archive.write_bytes(raw)
            rows, receipt = fieldwork.assemble(folder, plan, result, sources, {}, None)
            self.assertIn('cash-record-periods', receipt['generated'])
            body, manifest = complete_edition.attach('Research', rows)
            saved = dict(studies=manifest, research=receipt)
            self.assertTrue(fieldwork.verify(folder, body, plan, result, sources, saved))
            changed = body.replace('250.0†', '259.0†')
            self.assertFalse(fieldwork.verify(folder, changed, plan, result, sources, saved))
            archive.write_bytes(raw + b' ')
            self.assertFalse(fieldwork.verify(folder, body, plan, result, sources, saved))

class QuarterLayoutTests(unittest.TestCase):
    def test_long_quarterly_series_retains_rows_and_repeats_labels(self):
        from investmentideas.operating_history import _quarter_table
        rows = [dict(end=f'period-{i}',days=90,sales=1,sales_derived=False,cash_derived=False,
                     operating=2,capex=1,after=1,common=1,diluted=1 if i>20 else None)
                for i in range(63)]
        tables = _quarter_table(rows).split('\n\n')
        self.assertEqual([len(t.splitlines())-2 for t in tables],[16,16,16,15])
        self.assertEqual(len({t.splitlines()[0] for t in tables}),1)
        self.assertEqual(sum(t.count('period-') for t in tables),63)

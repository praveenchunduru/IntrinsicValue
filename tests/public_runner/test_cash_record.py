"""Transfer tests for the offline historical cash study. No downloads or models."""
from copy import deepcopy
import unittest

from investmentideas import cash_record as cash, complete_edition, evidence_tables


def fixture(currency='USD', form='10-K'):
    plan = dict(valuation_date='2026-04-01', currency=currency, scenarios={'base': {'tax_rate': .25}},
                source_refs={'revenue': ['S8']})
    tags = {}
    for y in range(2015, 2026):
        i = y - 2015
        filing = dict(end=f'{y}-06-30', filed=f'{y}-08-05', form=form, fy=y, fp='FY',
                      accn=f'0000000032-{str(y)[-2:]}-000001')
        for tag, amount in [('Revenues', 1000 + 100*i), ('OperatingIncomeLoss', 100 + 10*i),
                            (cash.CFO, 150 + 5*i), (cash.CAPEX, 50), (cash.AP, -5),
                            (cash.BUYBACK, 180), (cash.INVENTORY, 100), (cash.PAYABLES, 100 + i),
                            ('Assets', 500 + 30*i), ('LiabilitiesCurrent', 200)]:
            item = dict(filing, val=amount * 1_000_000)
            if tag not in (cash.INVENTORY, cash.PAYABLES, 'Assets', 'LiabilitiesCurrent'):
                item['start'] = f'{y-1}-07-01'
            tags.setdefault(tag, {'units': {currency: []}})['units'][currency].append(item)
    facts = dict(cik=32, facts={'us-gaap': tags})
    source = dict(id='S8', kind='sec_facts', source_tier='regulatory_primary',
                  data=dict(metadata=dict(cik=32), selection={'as_of': plan['valuation_date']}))
    return plan, [source], facts


def table_source():
    years = list(range(2025, 2015, -1))
    lines = ['Fiscal years ended June 30', *map(str, years), '(In thousands, except ratios)',
             'Cash provided by operating activities ($) (g)', *[f'{(150 + 5*(y-2015))*1000:,}' for y in years],
             'Capital expenditures', *['50,000']*10, 'Free cash flow ($)', *['110,000']*9, '(1,000)',
             'Sales per weighted-average store ($) (a)(b)', *[str(1000+y-2015) for y in years],
             'Accounts payable to inventory (f)', *[str(100+y-2015) + '\n%' for y in years]]
    return dict(id='S9', kind='sec_filing', source_tier='regulatory_primary',
                data=dict(metadata=dict(cik=32, form='10-K', reportDate='2025-06-30', filingDate='2025-08-05'),
                          excerpts=[{'text': '\n'.join(lines)}]))


class CashRecord(unittest.TestCase):
    def test_issuer_table_full_and_short_baseline_round_trip(self):
        plan, sources, facts = fixture()
        sources[0]['data']['historical_baseline'] = evidence_tables.historical_baseline(facts)
        sources.append(table_source())
        original = deepcopy((plan, sources, facts))
        for payload in (facts, None):
            study = cash.study(plan, {}, sources, payload)
            body, receipt = complete_edition.attach('Memo', [study])
            self.assertTrue(complete_edition.verify(body, receipt))
            self.assertNotIn('| 2015 |', body)
            self.assertIn('| 2016 | 1,001 | 155.0 | 50.0 | 105.0 | -1.0 |', body)
            self.assertIn('| 2025 | 1,010 | 200.0 | 50.0 | 150.0 | 110.0 |', body)
            self.assertIn('110.0%', body)
            self.assertIn('[S8]', body)
            self.assertIn('[S9]', body)
            self.assertAlmostEqual(cash.latest_return(plan, sources, payload), .25)
            if payload:
                self.assertIn('| 2025 | 2,000.0 | 10.0% | 7.5% | 110.0% | -5.0 | 7.8% |', body)
                self.assertIn('USD 1.80bn', body)
                self.assertIn('USD 525.0m', body)
            else:
                self.assertIn('earlier years', body)
                self.assertNotIn('USD 1.80bn', body)
        self.assertEqual(original, (plan, sources, facts))

    def test_backdating_conflicts_and_not_mixing_vintages(self):
        plan, sources, facts = fixture()
        tags = facts['facts']['us-gaap']
        rows = tags[cash.CFO]['units']['USD']
        for field in (cash.CFO, cash.CAPEX, cash.AP, cash.BUYBACK):
            items = tags[field]['units']['USD']
            items.append(dict(items[-1], filed='2026-03-15', accn='0000000032-26-000001', form='10-K/A'))
        rows[-1]['val'] = 250_000_000
        for override in (dict(filed='2026-04-02'), dict(form='10-Q'), dict(filed='2025-01-01'),
                         dict(start='2025-04-01'), dict(filed='2026-03-18', val=True)):
            rows.append({**rows[-1], 'val': 999_000_000, **override})
        body = cash.study(plan, {}, sources, facts)['text']
        self.assertIn('| 2025 | 250.0 | 50.0 | 200.0 | 180.0 |', body)
        tags[cash.AP]['units']['USD'][-1]['accn'] = '0000000032-26-000002'
        self.assertIn('| 110.0% | — | — |', cash.study(plan, {}, sources, facts)['text'])
        rows.append(dict(rows[-6], val=999_000_000))
        body = cash.study(plan, {}, sources, facts)['text']
        self.assertIn('| 2025 | — | 50.0 | — | 180.0 |', body)
        self.assertNotIn('999.0', body)

    def test_foreign_currency_no_synthetic_retail_claims(self):
        plan, sources, facts = fixture('CAD', '40-F')
        tags = facts['facts']['us-gaap']
        for tag in (cash.INVENTORY, cash.AP, cash.PAYABLES, cash.BUYBACK):
            tags.pop(tag)
        tags[cash.CFO]['units']['USD'] = [dict(tags[cash.CFO]['units']['CAD'][-1], val=900_000_000)]
        body = cash.study(plan, {}, sources, facts)['text']
        self.assertIn('CAD millions', body)
        self.assertIn('separate cash flow series', body)
        for forbidden in ('900.0 | 50.0', 'USD', 'store', 'Issuer FCF', 'AP / inventory', 'Buybacks'):
            self.assertNotIn(forbidden, body)
        self.assertIsNone(cash.study(plan, {'currency': 'USD'}, sources, facts))
        self.assertIsNone(cash.study(plan, {}, sources, dict(facts, cik=33)))
        self.assertIsNone(cash.study(plan, {}, sources, dict(facts, facts={'ifrs-full': tags})))

    def test_bad_filing_table_cannot_change_archive(self):
        plan, sources, facts = fixture()
        for changes, change_text in [({'filingDate': '2026-04-02'}, None), ({'cik': 44}, None),
                                     ({'form': '10-Q'}, None), ({'reportDate': '2024-06-30'}, None),
                                     ({}, ('200,000', '255,000')), ({}, ('2024', '2023')),
                                     ({}, ('thousands', 'millions'))]:
            filing = table_source()
            filing['data']['metadata'].update(changes)
            if change_text:
                excerpt = filing['data']['excerpts'][0]
                excerpt['text'] = excerpt['text'].replace(*change_text)
            body = cash.study(plan, {}, sources + [filing], facts)['text']
            self.assertNotIn('[S9]', body)
            self.assertNotIn('Issuer FCF', body)
            self.assertIn('| 2025 | 200.0 | 50.0 | 150.0 | 180.0 |', body)

    def test_no_silent_fallback_to_older_window_or_later_data(self):
        plan, sources, facts = fixture()
        data = sources[0]['data']
        data['historical_baseline'] = evidence_tables.historical_baseline(facts)
        rows = data['historical_baseline']['rows']
        for value in (rows[-4]['invested_capital'] * 1.01, -1, None):
            rows[-1]['invested_capital'] = value
            self.assertIsNone(cash.latest_return(plan, sources))
        rows.pop(-2)
        self.assertIsNone(cash.latest_return(plan, sources))
        self.assertIn('ten consecutive', cash.study(plan, {}, sources)['text'])
        data['selection']['as_of'] = '2026-04-02'
        self.assertIsNone(cash.study(plan, {}, sources))
        self.assertIsNone(cash.study(plan, {}, []))

    def test_issuer_identity_and_evidence_integrity(self):
        plan, sources, facts = fixture()
        for invalid in (sources * 2, [dict(sources[0], source_tier='search_excerpt_unverified')],
                        [dict(sources[0], published_at='2026-04-02')]):
            self.assertIsNone(cash.study(plan, {}, invalid, facts))
        filing = table_source()
        filing['data']['excerpts'][0]['text_sha256'] = '0' * 64
        self.assertNotIn('[S9]', cash.study(plan, {}, sources + [filing], facts)['text'])
        plan['input_dates'] = dict(revenue={'end_date': '2024-06-30'})
        self.assertIsNone(cash.latest_return(plan, sources, facts))

    def test_timing_and_accounting_change_returns_separately(self):
        plan, sources, facts = fixture()
        tags = facts['facts']['us-gaap']
        tags['Assets']['units']['USD'][-1]['val'] += 60_000_000
        tags['IncomeTaxExpenseBenefit'] = {'units': {'USD': [
            dict(row, val=row['val']*.20) for row in tags['OperatingIncomeLoss']['units']['USD']]}}
        tags['IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest'] = (
            tags['OperatingIncomeLoss'])
        body = cash.study(plan, {}, sources, facts)['text']
        self.assertIn('2021–2024 gives 26.67%', body)
        self.assertIn('Matching the years gives 16.00%', body)
        self.assertIn('Changing the profit basis gives 15.00%', body)
        self.assertAlmostEqual(cash.latest_return(plan, sources, facts), .15)

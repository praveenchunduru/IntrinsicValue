"""Dated, fictional capacity and regulatory shocks. Offline on a frozen operating model."""
from copy import deepcopy
from datetime import date, timedelta
import unittest

from investmentideas import competition_sources, constraints, risk_package, valuation
from tests.public_runner.test_valuation import plan


def resource(name, available, per_unit=1, *, unit='units', extra=None):
    row = dict(name=name, available=available, per_unit=per_unit, unit=unit,
               basis='Assume the disclosed quantity is usable locally [S1].')
    if extra:
        row['addition'] = dict(zip(('quantity', 'on', 'stage'), extra))
    return row


def contract(*inputs, **changes):
    return dict(dict(mode='average', start='2028-02-27', end='2028-03-01', target=100,
                     inputs=list(inputs), sales_per_unit=20_000, contribution=.25), **changes)


def policy(**changes):
    return dict(dict(authority='Freight Board', jurisdiction='North Basin',
                     rule='Inspection charge', source='S2', status='effective', effective_on='2026-06-01',
                     gross_cost=500_000, pass_through=.30, embedded=120_000,
                     basis='The order applies to loaded outbound vehicles [S2].',
                     transmission='Assume contracted rates recover thirty percent from shippers [S1].'),
                **changes)


class UsableCapacity(unittest.TestCase):
    def test_power_then_permit_limits_billing_over_leap_day(self):
        # Four days, two different bottlenecks. An idle powered site earns nothing.
        power = resource('Grid', 60, 1.5, unit='MW', extra=(90, '2028-02-28', 'committed'))
        permit = resource('Certified racks', 80, extra=(20, '2028-03-01', 'committed'))
        case = contract(power, permit)
        actual = constraints.capacity(case)
        self.assertEqual([r['binding'] for r in actual['schedule']], [['Grid'], ['Certified racks'], []])
        self.assertEqual([r['weight'] for r in actual['schedule']], [.25, .50, .25])
        self.assertEqual(actual['deliverable'], (40 + 80 + 80 + 100) / 4)
        self.assertEqual(actual['sales_at_risk'], 500_000)
        self.assertEqual(actual['ebit_at_risk'], 125_000)
        case['mode'] = 'deadline'
        self.assertEqual(constraints.capacity(case)['shortfall'], 0)

    def test_shipments_depend_on_buyer_acceptance_and_count_one_shortfall(self):
        # OEM can build 100 kits. Two customer lines together accept 72. Shipping also caps at 72.
        assembly = resource('Plant', 300, 3)
        docks = resource('Loading bays', 144, 2)
        buyers = resource('Customer acceptance', 45 + 27)
        case = contract(assembly, docks, buyers, mode='deadline')
        result = constraints.capacity(case)
        self.assertEqual(result['shortfall'], 28)
        self.assertEqual(result['schedule'][0]['binding'], ['Loading bays', 'Customer acceptance'])
        buyers['available'] = 0
        self.assertEqual(constraints.capacity(case)['deliverable'], 0)

    def test_announcements_and_unqualified_supplies_are_only_upside(self):
        for stage in ('conditional', 'announced'):
            with self.subTest(stage=stage):
                crew = resource('Licensed staff', 50, extra=(80, '2028-02-29', stage))
                site = resource('Workstations', 90)
                result = constraints.capacity(contract(crew, site))
                self.assertEqual(result['deliverable'], 50)
                self.assertEqual(result['conditional'], 70)
                self.assertEqual(result['ebit_at_risk'], 250_000)
                crew['addition']['on'] = '2028-03-02'
                self.assertEqual(constraints.capacity(contract(crew, site))['conditional'], 50)

    def test_one_day_window_includes_usable_day_and_caps_at_demand(self):
        for mode in ('deadline', 'average'):
            for stamp, expected in [('2028-03-01', 100), ('2028-03-02', 60)]:
                line = resource('Qualified tooling', 60, extra=(60, stamp, 'committed'))
                case = contract(line, start='2028-03-01', mode=mode)
                result = constraints.capacity(case)
                self.assertEqual(result['deliverable'], expected)
                self.assertEqual(result['shortfall'], 100 - expected)

    def test_intervals_reconcile_to_independent_daily_simulation(self):
        start = date(2028, 2, 27)
        for first in range(5):
            for second in range(5):
                with self.subTest(first=first, second=second):
                    a = resource('Site', 12, extra=(60, str(start + timedelta(first)), 'committed'))
                    b = resource('Operators', 60, 2, extra=(180, str(start + timedelta(second)), 'committed'))
                    daily = [min(100, 12 + 60 * (d >= first), 30 + 90 * (d >= second)) for d in range(4)]
                    self.assertEqual(constraints.capacity(contract(a, b))['deliverable'], sum(daily)/4)
                    self.assertEqual(constraints.capacity(contract(a, b, mode='deadline'))['deliverable'], daily[-1])

    def test_large_output_preserves_small_gaps_and_small_supplies(self):
        for target,initial in [(10**12,10**12-1),(10**18,1)]:
            result = constraints.capacity(contract(resource('Units',initial),target=target))
            self.assertEqual(result['deliverable'],initial)
            self.assertEqual(result['shortfall'],float(target)-initial)
            self.assertGreaterEqual(result['conditional'],result['deliverable'])

    def test_bad_units_dates_and_unbounded_inputs(self):
        line = resource('Plant A', 40)
        for changes in (dict(target=True), dict(target=0), dict(target=float('inf')),
                        dict(contribution=-.2), dict(contribution=1.01), dict(contribution=float('nan')),
                        dict(sales_per_unit=1e308), dict(mode='sum'), dict(start='2028-03-02'),
                        dict(end='2027-02-29'), dict(end='2040-01-01'), dict(inputs=[]),
                        dict(inputs=[resource('site '+str(i), 1) for i in range(13)])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                constraints.capacity(contract(line, **changes))
        for item in (resource('Shop', -1), resource('Shop', 1, 0), resource('Shop', True),
                     resource('Shop', float('nan')), resource('Shop', 1e308, 1e-300),
                     resource('Shop', 2, extra=(30, '2028-02-26', 'committed')),
                     resource('Shop', 2, extra=(30, '2028-02-29', 'speculative')),
                     resource('Shop', 2, extra=(-10, '2028-02-29', 'committed')),
                     resource('plant  a', 40)):
            with self.subTest(item=item), self.assertRaises(ValueError):
                constraints.capacity(contract(line, item))


class Regulation(unittest.TestCase):
    def test_stage_is_distinct_from_adverse_sensitivity(self):
        for status, day in [('pending', None), ('proposed', None), ('adopted', '2026-07-01'),
                            ('effective', '2026-06-01'), ('contested', '2026-05-01'),
                            ('stayed', '2026-05-01'), ('repealed', '2026-05-01')]:
            with self.subTest(status=status):
                result = constraints.regulatory_stress(policy(status=status, effective_on=day), '2026-06-01')
                self.assertEqual(result['status'], status)
                self.assertEqual(result['net_cost'], 350_000)
                self.assertEqual(result['incremental'], 230_000)

    def test_already_priced_or_fully_recovered_cost_is_zero(self):
        for rate, embedded in [(0, 500_000), (.5, 250_000), (1, 0)]:
            row = policy(pass_through=rate, embedded=embedded)
            self.assertEqual(constraints.regulatory_stress(row, '2026-06-01')['incremental'], 0)

    def test_reject_wrong_stage_or_impossible_costs(self):
        for change in (dict(status='proposed'), dict(status='adopted'), dict(status='pending'),
                       dict(status='rumored'), dict(effective_on=None), dict(effective_on='2026-06-02'),
                       dict(embedded=350_001), dict(embedded=-1), dict(gross_cost=False),
                       dict(gross_cost=float('inf')), dict(pass_through=-.1),
                       dict(pass_through=float('nan')), dict(pass_through=1.01)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                constraints.regulatory_stress(policy(**change), '2026-06-01')


class DatedReview(unittest.TestCase):
    def setUp(self):
        self.plan = plan()
        self.plan.update(valuation_date='2026-06-01', market_price=25,
                         input_dates=dict(market_price=dict(observed_at='2026-05-29')))
        self.result = valuation.evaluate(self.plan)
        issuer = dict(id='S1', source_tier='issuer_primary', title='Operations',
                      url='https://issuer.example.org/operations',
                      data=dict(published_on='2026-05-28',
                                passage='We have 80 permitted vehicles and contracted orders for 100.'))
        self.notice = dict(actor='Freight Board', date='2026-05-18', title='Inspection order',
                           quote='Our inspection charge applies to outbound trucks from June 1.',
                           stage='authority', url='https://freight.example.org/fees')
        self.sources = competition_sources.attach([issuer], competition_sources.records([self.notice], '2026-06-01'))
        case = contract(resource('Truck permits', 80, unit='permits'), mode='deadline',
                        output='trucks', start='2027-01-01', end='2027-12-31',
                        basis='Orders cover one hundred contracted vehicles [S1].',
                        mitigation='The carrier pays idle drivers until the permits clear.')
        self.record = dict(capacity=case, regulation=policy(), review_by='2026-12-01',
                           overlap='Model inspection charges separately from delayed shipments.',
                           indicator='Reopen if reported loads fall 10% next quarter.',
                           decision='Reduce the shipment forecast before expanding the fleet.')

    def review(self):
        return constraints.review(self.plan, self.result, self.sources, self.record, issued_on='2026-06-02')

    def test_an_official_proposal_or_reported_activity_cannot_prove_an_effective_rule(self):
        for notice in (dict(self.notice, stage='observed'),
                       dict(self.notice, quote='The proposed charge applies to outbound trucks.')):
            with self.subTest(notice=notice):
                # Import each row afresh so a mismatched receipt cannot cause the expected hold.
                rows = competition_sources.records([notice], '2026-06-01')
                self.sources = competition_sources.attach(self.sources[:1], rows)
                self.assertTrue(self.review()['issues'])
        self.record['regulation'].update(status='proposed', effective_on=None,
                                         basis='The board proposed a charge on outbound trucks [S2].')
        self.assertFalse(self.review()['issues'])

    def test_exhibit_replays_each_loss_without_combining_or_changing_the_model(self):
        before = deepcopy(self.result)
        reviewed = self.review()
        self.assertFalse(reviewed['issues'])
        self.assertEqual(before, self.result)
        self.assertEqual(reviewed['computed']['regulation']['incremental'], 230_000)
        self.assertEqual(reviewed['computed']['capacity']['ebit_at_risk'], 100_000)
        self.assertIn('Freight Board', reviewed['markdown'])
        self.assertIn('230,000', reviewed['markdown'])
        self.assertNotIn('330,000', reviewed['markdown'])
        changed = reviewed['markdown'].replace('230,000', '330,000')
        issues = risk_package.verify(changed, {}, {'constraints': reviewed}, self.sources, '2026-06-01')
        self.assertIn('Missing or stale risk exhibit for constraints', issues)

    def test_announced_capacity_and_regulator_as_operating_evidence(self):
        row=self.record['capacity']['inputs'][0]
        row.update(addition=dict(quantity=20,stage='committed',on='2027-02-01'),
                   basis='The plant says commissioning is still a proposal [S3].')
        event=dict(self.notice,actor='Plant',stage='announced',quote='We intend to supply 20 more trucks.')
        self.sources=competition_sources.attach(self.sources,competition_sources.records([event],'2026-06-01'))
        self.assertTrue(self.review()['issues'])
        row['addition']['stage']='conditional'
        self.assertFalse(self.review()['issues'])
        self.sources[0]['source_tier']='regulator_primary'
        self.assertTrue(self.review()['issues'])

    def test_unadopted_proposal_does_not_set_a_future_rule(self):
        event=dict(self.notice,title='Proposed inspection order')
        self.sources=competition_sources.attach(self.sources[:1],competition_sources.records([event],'2026-06-01'))
        self.record['regulation'].update(status='adopted',effective_on='2027-07-01')
        self.assertTrue(self.review()['issues'])

    def test_rule_outside_cost_window_or_suspended_cannot_support_current_charge(self):
        for status in ('vacated','not in effect','enjoined','not yet effective','withdrawn','suspended'):
            item = dict(self.notice,quote='Our new inspection charge is '+status+'.')
            self.sources = competition_sources.attach(self.sources[:1],
                competition_sources.records([item],'2026-06-01'))
            self.assertTrue(self.review()['issues'])
        self.sources = competition_sources.attach(self.sources[:1],
            competition_sources.records([self.notice],'2026-06-01'))
        self.record['regulation'].update(status='adopted',effective_on='2028-01-01')
        self.assertTrue(self.review()['issues'])

    def test_missing_misattributed_tampered_or_stale_inputs_hold(self):
        record = self.record
        for obj, key, bad in [(record['regulation'], 'source', 'S1'),
                              (record['regulation'], 'authority', 'A different regulator'),
                              (record['regulation'], 'transmission', 'The company pays the fee [S2].'),
                              (record['capacity'], 'basis', 'A quantity appears in another report [S999].'),
                              (record['capacity']['inputs'][0], 'basis', 'A claim with no evidence.'),
                              (record, 'indicator', 'Read the report in 2027 [S1].'),
                              (record, 'review_by', '2026-06-02'),
                              (self.sources[0]['data'], 'published_on', '2026-06-02'),
                              (self.sources[1]['data'], 'passage', 'A forged version of the notice.'),
                              (self.result['scenarios']['base'], 'per_share_value', 999)]:
            with self.subTest(key=key, bad=bad):
                original = obj[key]
                obj[key] = bad
                self.assertTrue(self.review()['issues'])
                obj[key] = original
        self.record = {}
        self.assertTrue(self.review()['issues'])

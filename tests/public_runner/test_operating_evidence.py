"""Offline regression tests for funding evidence and finite-lived expansion."""
import hashlib
from pathlib import Path
import tempfile
import unittest

from investmentideas import operating_checks as checks
from tests.public_runner.test_operating_checks import obligation


CUTOFF = '2026-11-30'
PLAN = dict(valuation_date=CUTOFF, currency='USD')
RESULT = dict(scenarios=dict(base=dict(diluted_shares=1e9, explicit_forecast_years=1)))


def source(sid, published, text):
    return dict(id=sid, kind='sec_filing', source_tier='regulatory_primary',
                data=dict(metadata=dict(filingDate=published), excerpts=[dict(text=text)]))


class FundingTests(unittest.TestCase):
    def setUp(self):
        self.sources = [source('S4', '2026-02-20', 'The purchase commitment was $5.0 billion.'),
                        source('S5', '2026-10-22', 'The amended remaining commitment was $6,500 million.')]
        self.row = dict(obligation(),
                        basis='The original contract [S4] was amended in October [S5].',
                        limit='Future supplier negotiations could change the obligation.',
                        payments=[dict(as_of='2025-12-31', source='S4', remaining=5e9),
                                  dict(as_of='2026-09-30', source='S5', remaining=6.5e9)],
                        amendment_check=dict(through=CUTOFF, no_change={}))

    def issues(self, **kwargs):
        return checks.issues(dict(funding=self.row), self.sources, CUTOFF, **kwargs)

    def test_later_filing_must_contribute_even_when_uncited(self):
        self.assertEqual(self.issues(), [])
        self.row['payments'].pop()
        self.assertIn('S5', ' '.join(self.issues()))
        self.row['basis'] = 'The original purchase contract [S4] governs.'
        self.assertIn('S5', ' '.join(self.issues()))
        self.sources[1]['data']['metadata']['filingDate'] = '2026-12-01'
        self.assertEqual(self.issues(), [])
        self.row.pop('amendment_check')
        self.assertIn('amendment', ' '.join(self.issues()))

    def test_wrong_scale_unrelated_amount_and_silent_filing_do_not_match(self):
        self.row['payments'][1]['remaining'] = 123456789
        self.assertTrue(self.issues())
        self.row['payments'][1]['remaining'] = 6.5e9
        for quote in ('The commitment is $6.5 million.', 'Revenue was $6,500 million.',
                      'The sale commitment was 6.5 billion shares.', 'The remaining amount was $16.5bn.',
                      'The annual sales target is $6.5 billion. No commitment was disclosed.', ''):
            self.sources[1] = source('S5', '2026-10-22', quote)
            with self.subTest(quote=quote):
                self.assertIn('S5', ' '.join(self.issues()))
        for amount in ('$6.50bn', 'USD 6,500,000,000', '$6,500 million', '$6.5 billion'):
            self.sources[1] = source('S5', '2026-10-22', 'Purchase commitment of '+amount+'.')
            with self.subTest(amount=amount):
                self.assertEqual(self.issues(), [])

    def test_ambiguous_historical_or_wrong_currency_amount_is_not_current_evidence(self):
        for quote in ('The purchase commitment was EUR 6.5 billion.',
                      'The purchase commitment was EUR $6.5 billion.',
                      'The purchase commitment was 6,500 million.',
                      'Revenue was $6.5 billion, and the remaining debt was $100.',
                      'Revenue was $6.5 billion and the purchase commitment was undisclosed.',
                      'Revenue was $6.5 billion, but a purchase commitment was undisclosed.',
                      'The commitment fell from $6.5 billion to $100 million.',
                      'Outstanding commitments were $6.5 billion and $5.0 billion, respectively.',
                      'The purchase commitment was $6.5 billion in 2022.',
                      'As of June 30, 2026 the purchase commitment was $6.5 billion.',
                      'The purchase commitment was $6.5 billion as of 2026-08-30.',
                      'The purchase commitment was $6.5 billion as of 06/30/2026.',
                      'The Q2 2026 purchase commitment was $6.5 billion.',
                      'The purchase commitment was previously $6.5 billion.'):
            self.sources[1] = source('S5', '2026-10-22', quote)
            with self.subTest(quote=quote):
                self.assertIn('S5', ' '.join(self.issues()))
        self.sources[1] = source('S5', '2026-10-22', 'The purchase commitment was $6.5 billion.')
        self.sources[1]['data']['metadata']['reportDate'] = '2026-06-30'
        self.assertIn('S5', ' '.join(self.issues()))
        self.sources[0] = source('S4', '2026-02-20', 'The purchase commitment was EUR 5 billion.')
        self.sources[1] = source('S5', '2026-10-22',
                                 'As of September 30, 2026 the purchase commitment was €6.5 billion.')
        self.assertEqual(self.issues(currency='EUR'), [])
        self.assertTrue(self.issues(currency='USD'))

    def test_copy_only_the_two_balance_files_and_the_unchanged_filing(self):
        passage = 'The remaining purchase commitment is unchanged.'
        self.sources.extend([source('S6', '2026-11-15', passage),
                             source('S7', '2025-10-03', 'Unrelated material.')])
        self.row['basis'] += ' See the subsequent filing [S6].'
        self.row['amendment_check']['no_change'] = dict(S6=passage)
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as edition:
            root = Path(folder)/'sources_raw'
            root.mkdir()
            for row in self.sources:
                text = row['data']['excerpts'][0]['text'].encode()
                path = root/(row['id']+'.txt')
                path.write_bytes(text)
                row.update(archive='sources_raw/'+path.name, archive_sha256=hashlib.sha256(text).hexdigest())

            def copy():
                checks.copy_archives(dict(funding=self.row), self.sources, folder, edition)

            target = Path(edition)/'sources_raw'
            copy()
            copy()  # A matching asset-review archive may already exist.
            self.assertEqual(sorted(p.name for p in target.iterdir()), ['S4.txt','S5.txt','S6.txt'])
            self.assertEqual(self.issues(folder=edition), [])
            destination = target/'S5.txt'
            destination.write_bytes(b'Prior different edition')
            with self.assertRaises(ValueError):
                copy()
            self.assertEqual(destination.read_bytes(), b'Prior different edition')
            destination.unlink()
            destination.symlink_to(root/'S7.txt')
            with self.assertRaises(ValueError):
                copy()
            destination.unlink()
            (root/'S5.txt').write_bytes(b'Amended filing')
            with self.assertRaises(ValueError):
                copy()
            self.sources[1]['archive'] = 'sources_raw/../S5.txt'
            with self.assertRaises(ValueError):
                copy()

    def test_do_not_count_a_commitment_in_three_cash_uses(self):
        self.row.update(supplier_call=6.5e9, maturities=6.5e9)
        messages = ' '.join(self.issues())
        self.assertIn('double counting', messages)
        self.assertIn('supplier_call', messages)
        self.assertIn('commitment', messages)

    def test_positive_unchanged_evidence_and_review_date(self):
        passage = 'The remaining purchase commitment is unchanged.'
        self.sources.append(source('S6', '2026-11-15', passage))
        self.row['basis'] += ' See the subsequent filing [S6].'
        self.assertIn('S6', ' '.join(self.issues()))
        self.row['amendment_check']['no_change'] = dict(S6=passage)
        self.assertEqual(self.issues(), [])
        chapter, = checks.studies(PLAN, RESULT, self.sources, dict(funding=self.row))
        self.assertIn(passage, chapter['text'])
        self.assertIn(CUTOFF, chapter['text'])
        self.row['amendment_check']['through'] = '2026-09-30'
        self.assertTrue(self.issues())
        self.row['amendment_check']['through'] = CUTOFF
        self.sources[2]['data']['excerpts'][0]['text'] = 'The purchase commitment has increased.'
        self.assertTrue(self.issues())
        self.row['amendment_check']['no_change']['S6'] = self.sources[2]['data']['excerpts'][0]['text']
        self.assertTrue(self.issues())

    def test_check_raw_document_when_declared_and_fail_closed_on_tampering(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder)/'sources_raw'/'S5.html'
            archive.parent.mkdir()
            data = b'<p>The purchase commitment is <b>$6.5 billion</b>.</p>'
            self.sources[1].update(archive='sources_raw/S5.html', archive_sha256=hashlib.sha256(data).hexdigest())
            self.assertTrue(self.issues(folder=folder))
            archive.write_bytes(data)
            self.assertEqual(self.issues(folder=folder), [])
            archive.write_bytes(data+b' ')
            self.assertTrue(self.issues(folder=folder))
            # The official document overrules an unsupported saved excerpt.
            archive.write_bytes(b'<p>No financial terms were disclosed.</p>')
            self.sources[1]['archive_sha256'] = hashlib.sha256(archive.read_bytes()).hexdigest()
            self.assertTrue(self.issues(folder=folder))
            self.sources[1]['archive'] = '../S5.html'
            self.assertTrue(self.issues(folder=folder))


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(unit='cluster', price=9e6, variable_cost=3.6e6, existing_service=0,
                        new_service=.45e6, displaced=0, tax=.25, required_return=.10,
                        investment=30e9, annual_units=1000, life_years=5, salvage=0,
                        basis='Annual order economics in the 2025 filing [S4].',
                        limit='Realized order volume may be lower than expected.')

    def test_full_recovery_changes_the_investment_test(self):
        result = checks.transaction(self.row)
        self.assertEqual(result['annual_profit'], 3712500000)
        self.assertEqual(result['required_units'], 2132)
        self.assertGreater(result['hurdle'], result['annual_profit'])
        sources = [source('S4', '2026-02-20', 'Annual results.')]
        chapter, = checks.studies(PLAN, RESULT, sources, dict(transaction=self.row))
        self.assertIn('2,132 units', chapter['text'])
        self.assertIn('over 5 years', chapter['text'])
        self.assertEqual(checks.issues(dict(transaction=self.row), sources, CUTOFF), [])
        del self.row['life_years'], self.row['salvage']
        self.assertEqual(checks.transaction(self.row)['required_units'], 809)
        self.assertTrue(checks.issues(dict(transaction=self.row), sources, CUTOFF))

    def test_charge_recovers_principal_and_interest_net_of_salvage(self):
        for years in (1, 5, 15):
            for salvage in (0, 5e9, 30e9):
                charge = checks.transaction(dict(self.row, life_years=years, salvage=salvage))['hurdle']
                pv = sum(charge/1.1**t for t in range(1, years+1)) + salvage/1.1**years
                self.assertAlmostEqual(pv/30e9, 1)
        for change in (dict(life_years=0), dict(life_years=True), dict(life_years=4.5),
                       dict(salvage=-1), dict(salvage=31e9), dict(salvage=float('nan'))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                checks.transaction(dict(self.row, **change))

    def test_capacity_title_does_not_attest_to_funding(self):
        row = dict(unit='seats', base_year=2025, installed=10, retired=1, productivity=2,
                   years=[dict(year=2026, target=22, committed=2, opening_fraction=.5)],
                   basis=self.row['basis'], limit=self.row['limit'])
        for target in (19, 22):
            row['years'][0]['target'] = target
            chapter, = checks.studies(PLAN, RESULT, [source('S4', '2026-02-20', 'Annual results.')],
                                      dict(expansion=row))
            self.assertIn('Assumed capacity', chapter['title'])

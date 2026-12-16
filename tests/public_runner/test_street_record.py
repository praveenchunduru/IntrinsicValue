"""Offline analyst evidence stays separate from report generation."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from investmentideas.street_record import render


ROOT = Path(__file__).resolve().parents[2]


class StreetRecordTests(unittest.TestCase):
    def setUp(self):
        self.record = {
            'ticker': 'DEMO', 'as_of': '2026-03-10', 'observed_on': '2026-03-11',
            'source': 'Survey', 'url': 'https://example.org/survey',
            'ratings': {'Strong Buy': 1, 'Buy': 2, 'Hold': 1, 'Sell': 1, 'Strong Sell': 0},
            'total': 5,
            'targets': {'months': 12, 'low': 15, 'mean': 22, 'median': 22, 'high': 29},
            'actions': [dict(date='2026-03-08', firm='Example', analyst='Sam Lee',
                             prior_rating='Buy', rating='Buy', prior_target=24, target=26,
                             source='Bulletin', url='https://example.org/bulletin')],
            'unknowns': 'Individual horizons are unknown.',
        }

    def test_actions_are_separate_from_consensus(self):
        action = self.record['actions'][0]
        self.record['actions'].append(dict(action, date='2026-03-09', rating='Hold',
                                           prior_target=None, target=23))
        text = render(self.record)
        for phrase in ('2026-03-10', '2026-03-11', '5 ratings', '12-month', 'USD per share',
                       '| 1 | 2 | 1 | 1 | 0 |', 'Mean $22.00', 'Range $15.00–$29.00',
                       'Maintained Buy | $24.00 → $26.00', 'Buy → Hold | $23.00 |',
                       '[Survey](https://example.org/survey)', 'Individual horizons are unknown.'):
            self.assertIn(phrase, text)
        self.assertEqual(text.count('[Bulletin](https://example.org/bulletin)'), 2)
        self.assertLess(text.index('2026-03-09'), text.index('2026-03-08'))

    def test_rejects_invalid_fields(self):
        for section, key, bad in (
            ('', 'ticker', ['# Fake', 'KO\n', 3]), ('', 'total', [4, 5.0, True, 0]),
            ('', 'observed_on', ['2026-03-09', '2026-02-29', '20260311']),
            ('', 'url', ['file:///tmp/a', 'https://a@b.org', 'https://', 'https://a.org/)']),
            ('', 'unknowns', ['', ' ', '<b>test</b>']), ('', 'actions', [[], {}, [[]]]),
            ('ratings', 'Strong Buy', [True, 1.0, -1]), ('targets', 'months', [0, True, '12']),
            ('targets', 'mean', [30, float('nan'), float('inf'), 23.001]),
            ('targets', 'median', [14, None]), ('targets', 'low', [0, -1]),
            ('actions', 'date', ['2026-03-11']), ('actions', 'prior_rating', [None, []]),
            ('actions', 'analyst', ['', 'Sam | Lee']), ('actions', 'firm', ['  ', 'a\nb']),
            ('actions', 'prior_target', [False, 0]), ('actions', 'target', [None, '20']),
            ('actions', 'url', ['http://example.org', None]), ('actions', 'source', [None]),
        ):
            for value in bad:
                with self.subTest(section=section, key=key, value=value):
                    record = deepcopy(self.record)
                    obj = record[section] if section else record
                    if section == 'actions':
                        obj = obj[0]
                    obj[key] = value
                    with self.assertRaises(ValueError):
                        render(record)

    def test_no_omissions_extras_or_duplicate_actions(self):
        duplicate = self.record['actions'] * 2
        incomplete = dict(self.record['ratings'])
        del incomplete['Strong Sell']
        for record in (None, {}, dict(self.record, actions=duplicate),
                       dict(self.record, ratings=incomplete), dict(self.record, extra='x')):
            with self.assertRaises(ValueError):
                render(record)

    def test_documented_example_and_cli_errors(self):
        docs = (ROOT / 'docs' / 'street-record.md').read_text(encoding='utf-8')
        example = docs.split('```json\n')[1].split('```')[0]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'source.json'
            for payload in (example, example.replace('{', '{"ticker":"FAKE",', 1), '{'):
                source.write_text(payload, encoding='utf-8')
                result = subprocess.run([sys.executable, '-B', '-m', 'investmentideas.street_record',
                                         str(source)], cwd=ROOT, capture_output=True, encoding='utf-8')
                if payload == example:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, render(json.loads(example)))
                else:
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, '')
                    self.assertNotIn('Traceback', result.stderr)
                self.assertEqual(source.read_text(encoding='utf-8'), payload)
            self.assertEqual(list(Path(folder).iterdir()), [source])

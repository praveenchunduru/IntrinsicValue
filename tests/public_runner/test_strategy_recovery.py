"""Formatting can vary. The model must still identify its own hypotheses and evidence."""
import json
import unittest

from investmentideas import strategy


class StrategyRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.body = 'Orders rose in existing stores [S1].'
        self.choice = dict(primary='distribution', alternative='brand', sources=['S1'],
                           question='Will access lift repeat orders?',
                           reason='New shelves preceded the increase.',
                           driver='More stores would raise revenue.',
                           switch='Repeat orders rise without new stores next year.')
        self.record = json.dumps(self.choice)

    def test_example_is_a_valid_single_line_with_a_catalog_method(self):
        line = strategy.SELECTION.splitlines()[-1]
        self.assertTrue(line.startswith('STRATEGY '))
        example = json.loads(line.removeprefix('STRATEGY '))
        self.assertTrue(example['methods'])
        self.assertEqual(strategy.selection(line, set(example['sources'])), example)

    def test_explicit_strategy_with_markdown_and_no_inferred_method(self):
        for closing in ['## STRATEGY\n\n' + self.record, 'STRATEGY: ' + self.record,
                        'STRATEGY\n```json\n' + json.dumps(self.choice, indent=2) + '\n```']:
            with self.subTest(closing=closing[:15]):
                synthesis = self.body + '\n' + closing
                choice = strategy.selection(synthesis, {'S1'})
                self.assertEqual(choice, self.choice)
                self.assertEqual(strategy.brief(synthesis, choice), self.body + '\n' + strategy.handoff(choice))

    def test_wrapped_method_survives_only_with_primary_evidence(self):
        choice = dict(self.choice, methods=['discovery'])
        synthesis = '### STRATEGY\n' + json.dumps(choice)
        self.assertEqual(strategy.selection(synthesis, {'S1'}), choice)
        self.assertIsNone(strategy.selection(synthesis, {'S2'}))
        self.assertIsNone(strategy.selection(self.body + '\n' + self.record, {'S1'}))

    def test_business_headings_and_following_prose_survive(self):
        before = '## STRATEGY AND MOAT\n' + self.body + '\n## STRATEGY\nPricing power waned.'
        after = 'Orders then fell [S1].'
        synthesis = before + '\nSTRATEGY ' + self.record + '\n' + after
        self.assertEqual(strategy.selection(synthesis, {'S1'}), self.choice)
        self.assertEqual(strategy.brief(synthesis, self.choice),
                         before + '\n' + after + '\n' + strategy.handoff(self.choice))

    def test_reject_ambiguous_or_invalid_metadata_without_relaying_it(self):
        rejected = [json.dumps(dict(self.choice, **changes)) for changes in (
            dict(primary='A', alternative='B'), dict(methods=['unknown']),
            dict(sources=['S1', 'S2']), dict(reason='x' * 351))]
        rejected += ['{"primary":"brand",' + self.record[1:], self.record[:-1],
                     self.record + '\nSTRATEGY ' + self.record, self.record + '\n' + self.record,
                     self.record + ' extra text', ' ' * 4096 + self.record]
        for index, block in enumerate(rejected):
            with self.subTest(index=index):
                synthesis = self.body + '\n## STRATEGY\n\n' + block
                self.assertIsNone(strategy.selection(synthesis, {'S1'}))
                self.assertEqual(strategy.brief(synthesis, None), self.body + '\n' + strategy.handoff(None))

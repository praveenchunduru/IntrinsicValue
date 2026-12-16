"""A strategy reading cannot substitute for an issuer filing."""
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock, patch

from investmentideas import pipeline, strategy, strategy_library as lib, report_writer


class StrategyLibraryTests(unittest.TestCase):
    def test_coverage_and_access(self):
        data = lib.catalog()
        for author, n in [('Michael Porter',32), ('Ben Thompson',35), ('Hamilton Helmer',12)]:
            works = [r for r in data['works'] if r['author'] == author]
            self.assertGreaterEqual(len(works), n)
            self.assertGreaterEqual(len({k for r in works for k in r['lenses']}), 6)
        for key in data['methods']:
            self.assertIn(key + ': ', strategy.SELECTION)
        self.assertIn('2022/spotify-netflix-and-aggregation/',
                      ' '.join(data['methods']['aggregation']['sources']))
        self.assertIn('interchangeable', data['methods']['aggregation']['test'])

    def test_incomplete_readings_and_invalid_rules_stop_the_build(self):
        for key, val in [('url','javascript:1'), ('year',True), ('limit',''), ('lenses',['invalid'])]:
            data = deepcopy(lib.catalog())
            data['works'][0][key] = val
            with self.assertRaises(ValueError):
                lib.validate(data, strategy.LENSES)
        for key, val in [('sources', ['https://missing.example/']), ('reject', ''), ('test', 'a'*401)]:
            data = deepcopy(lib.catalog())
            data['methods']['fit'][key] = val
            with self.assertRaises(ValueError):
                lib.validate(data, strategy.LENSES)
        data = deepcopy(lib.catalog())
        data['works'].append(data['works'][0])
        with self.assertRaises(ValueError):
            lib.validate(data, strategy.LENSES)

    def test_restricted_handoff_and_primary_evidence(self):
        def select(ids, refs=('S2',)):
            hypothesis = dict(primary='distribution', alternative='brand', sources=['S2'],
                              question='Who chooses the pack?', reason='The store chooses the assortment.',
                              driver='Advertising costs could rise.', switch='Repeat demand rises after price.',
                              methods=ids)
            return strategy.selection('STRATEGY ' + json.dumps(hypothesis), refs)
        for ids in ([], 1, {}, 'fit', ['unknown'], [1], [[]], ['fit']*2, ['fit','premium','exit']):
            self.assertIsNone(select(ids))
        self.assertIsNone(select(['fit'], refs=('S1',)))
        item = select(['profit_split','premium'])
        for text in [strategy.handoff(item), strategy.brief('Check the shop.', item)]:
            for key in item['methods']:
                for field in ['test','reject']:
                    self.assertIn(lib.catalog()['methods'][key][field], text)
            self.assertNotIn(lib.catalog()['methods']['aggregation']['test'], text)
            self.assertNotIn('https://', text)
            self.assertNotIn('Helmer', text)
        self.assertIn('benefit', strategy.handoff(select(['premium'])))

    def test_catalog_changes_invalidate_reuse(self):
        old = pipeline._workflow_contract()
        original = type(lib.FILE).read_bytes
        def changed(p):
            return original(p) + (b' ' if p.name == lib.FILE.name else b'')
        with patch.object(type(lib.FILE), 'read_bytes', changed):
            self.assertNotEqual(old['implementation'], pipeline._workflow_contract()['implementation'])

    def test_owner_research_reaches_report(self):
        for wording in ['pay exclusions', 'matched exercises', 'without reproducing ratings', 'holdings snapshot']:
            self.assertIn(wording, report_writer.OPERATING_TESTS)
        self.assertIn('gross insider sales', report_writer.REPORT_RUBRIC)

    def test_invalidated_choice_is_not_reused(self):
        facts = [dict(id='S1',source_tier='issuer_primary')]
        item = dict(primary='brand', alternative='distribution', methods=['old_rule'],
                    reason='Coke tested price.', question='Mix or price?', driver='Lower sales.',
                    switch='Higher prices at unchanged volume.', sources=['S1'])
        self.assertIn('credible rival', strategy.checked_handoff(item, facts))
        item['methods'] = ['premium']
        self.assertIn('equal availability', strategy.checked_handoff(item, facts))
        self.assertIn('credible rival', strategy.checked_handoff(item, []))

    def test_windows_separate_primary_sources_from_unverified_leads(self):
        primary = dict(id='S2',source_tier='issuer_primary',
                       data=dict(excerpts=[dict(text='Performance shares depend on a calibration sample.')]))
        weak = dict(id='S3',source_tier='search_excerpt_unverified',
                    data=dict(excerpt='Consensus: an uncertain claim. ' + 'x'*5000))
        window = strategy.evidence_windows([None,weak,primary,dict(id='S4',title='proxy only')])
        self.assertIn('calibration sample', window)
        self.assertIn('unverified', window)
        self.assertIn('uncertain claim', window)
        self.assertNotIn('proxy only', window)
        self.assertLess(len(window), 1800)
        prefix, _ = report_writer.writer_prompt(company='A',ticker='A',reading=window,
                        catalog=Mock(available=lambda: [], skipped=lambda: []),
                        keys={'cases':['Base'],'engine':[50]},valuation_text='Base',
                        sources=[primary,weak],dossier={})
        self.assertIn('calibration sample', prefix)

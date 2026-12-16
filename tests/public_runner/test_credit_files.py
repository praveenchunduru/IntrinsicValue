"""Offline tests with synthetic filing text, including bad receipts and missing coverage."""
from copy import deepcopy
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from investmentideas import credit_files as cf, research, risk_package


DAY = '2026-10-01'


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root/'sources_raw').mkdir()
        self.text = ('A line of ordinary filing text. '*2200 +
                     'Supplier financing is part of trade payables. Construction contract commitments '
                     'total $100 million. A single-source supplier faces a shortage of components. '
                     'We disclose remaining performance obligations and private credit fund loans. '
                     'Our leverage ratio is 2.0 times. An expected ratings table follows.')
        self.annual = self.source('S1', self.text)
        self.sources = [self.annual]
        self.credit = {key:'A simulated '+key+' passage supported by an annual report [S1].' for key in cf.FIELDS}

    def source(self, sid, text, category='annual', tier='regulatory_primary', ext='.txt'):
        path = 'sources_raw/'+sid+ext
        (self.root/path).write_bytes(text.encode())
        data = dict(coverage_type=category, published_on=DAY, text_sha256=sha(text))
        if ext=='.html':
            data = dict(metadata=dict(form='10-K/A',filingDate=DAY),
                        cleaned_text_sha256=sha(research.html_to_text(text)))
        return dict(id=sid, source_tier=tier, archive=path, archive_sha256=sha(text), data=data)

    def scan(self):
        return cf.inventory(self.root,self.sources,DAY)

    def check(self, **updates):
        return cf.review(self.sources,self.credit,dict(self.scan(),**updates),DAY)

    def test_scans_to_end_and_preserves_locators(self):
        index = self.scan()
        for topic, hits in index['passages'].items():
            with self.subTest(topic=topic):
                self.assertTrue(hits)
                hit = hits[0]
                self.assertEqual(hit['text'],self.text[hit['start']:hit['end']])
        self.assertIn('conference',index['missing'])
        self.assertNotIn('annual',index['missing'])
        self.assertIn('untrusted',cf.context(index))
        self.assertLess(len(cf.context(index)),12000)
        self.assertEqual(self.check()['issues'],[])
        self.assertIn('lacks verified text',self.check()['markdown'])

    def test_alias_does_not_prove_two_documents(self):
        self.sources.append(self.source('S2',self.text,'quarterly'))
        index = self.scan()
        self.assertIn('quarterly',index['missing'])
        self.assertEqual(len(index['passages']['funding']),1)
        self.assertEqual(self.check()['issues'],[])

    def test_html_binds_both_digests(self):
        self.sources = [self.source('S3','<p>'+self.text+'</p>',ext='.html')]
        row = self.scan()['documents'][0]
        self.assertTrue(row['scanned'])
        self.assertEqual(row['sha256'],self.sources[0]['data']['cleaned_text_sha256'])
        self.sources[0]['data']['cleaned_text_sha256'] = '3'*64
        self.assertFalse(self.scan()['documents'][0]['scanned'])

    def test_excerpts_corruption_and_symlinks_do_not_count(self):
        path = self.root/self.annual['archive']
        for corruption in ('short','missing','alias','path'):
            if corruption=='short':
                path.write_text(self.text[:32],encoding='utf8')
            elif corruption=='missing':
                path.unlink()
            elif corruption=='alias':
                other = self.root/'other'
                other.write_bytes(self.text.encode())
                path.symlink_to(other)
            else:
                self.annual['archive']='other'
            with self.subTest(corruption=corruption):
                self.assertIn('annual',self.scan()['missing'])
                self.assertTrue(self.check()['issues'])

    def test_published_day_and_secondary_attribution(self):
        for stamp,tier in [('2026-10-02','regulatory_primary'),(None,'regulatory_primary'),
                           ('undated','regulatory_primary'),(DAY,'secondary')]:
            self.annual['data']['published_on']=stamp
            self.annual['source_tier']=tier
            with self.subTest(stamp=stamp):
                self.assertFalse(self.scan()['documents'][0]['scanned'])
                self.assertTrue(self.check()['issues'])

    def test_receipt_must_match_the_register(self):
        original=self.scan()['documents'][0]
        for updates in (dict(source='S2'),dict(sha256='7'*64),dict(category='conference'),
                        dict(published='2025-01-01'),dict(scanned=False)):
            with self.subTest(updates=updates):
                self.assertTrue(self.check(documents=[dict(original,**updates)])['issues'])
        self.sources.append(deepcopy(self.annual))
        with self.assertRaises(ValueError):
            self.scan()

    def test_issuer_financing_is_not_a_rating_action(self):
        self.assertIn('rating_action',self.scan()['missing'])
        self.sources.append(self.source('S2','BOND_ID|AGENCY|Baa2|2026-10-01',
                                        'rating_action','agency_primary'))
        self.assertIn('BOND_ID|AGENCY|Baa2',cf.context(self.scan()))
        self.sources[1]['data']['excerpts']=[{'text':'unsupported third party opinion'}]
        self.assertNotIn('unsupported third party opinion',cf.context(self.scan()))
        self.credit['ratings']='A simulated rating review identifies a single instrument [S2].'
        self.assertEqual(self.check()['issues'],[])
        self.assertTrue(self.check(documents=self.scan()['documents'][:1])['issues'])
        self.credit['commitments']='A simulated claim about an unrelated contract [S2].'
        self.assertTrue(self.check()['issues'])

    def test_missing_future_forged_and_repeated_citations(self):
        self.sources.append(self.source('S2','A future event.', 'conference'))
        self.sources[1]['data']['published_on']='2030-01-01'
        for text in ('',self.credit['obligations'],self.credit['ratings']+' [S999]',
                     'Funding via simulated credit facilities is limited [S2].'):
            self.credit['ratings']=text
            self.assertTrue(self.check()['issues'])

    def test_opening_and_printed_exhibits_are_rechecked(self):
        summary='A simulated funding shock would reduce available cash [S1].'
        opening='**Capital at risk.** '+summary
        groups={'credit':self.check()}
        body=opening+'\n## Evidence\n'+groups['credit']['markdown']
        def verify(text):
            return risk_package.verify(text,dict(risk_summary=summary),groups,self.sources,DAY)
        self.assertEqual(verify(body),[])
        self.assertTrue(verify('## Evidence\n'+body))
        self.assertTrue(verify(opening))
        self.annual['data']['published_on']='2030-01-01'
        self.assertTrue(verify(body))

"""No credentials or network needed. The scout must never attest its own leads."""
from contextlib import redirect_stdout, redirect_stderr
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from investmentideas import competition_scout as scout
from investmentideas import competition_sources


class ScoutTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.manifest = self.root/'public.json'
        self.text = self.root/'event.txt'
        self.row = dict(actor='Channel',date='2025-04-09',title='Launch note',
                        url='https://channel.example/releases',file='event.txt')
        self.text.write_text('We launched an open-source AI assistant.',encoding='utf-8')
        self.directory = {'0':dict(cik_str=123,title='Competitor',ticker='XX.B')}
        self.recent = dict(form=[],filingDate=[],reportDate=[],primaryDocument=[],accessionNumber=[],items=[])
        self.response = dict(cik='0000000123',tickers=['XX-B'],filings=dict(recent=self.recent))
        self.files = {}
        self.mock(patch.dict(os.environ,SEC_CONTACT_EMAIL='',SEC_USER_AGENT=''))
        self.api = self.mock(patch.object(scout.core,'request_json',side_effect=[self.directory,self.response]))
        self.fetch = self.mock(patch.object(scout.research,'fetch_official_text',
                               side_effect=lambda url:self.files[url.rsplit('/',1)[-1]]))

    def mock(self, context):
        self.addCleanup(context.stop)
        return context.start()

    def local(self,*rows):
        self.manifest.write_text(json.dumps(rows or [self.row]),encoding='utf-8')
        return scout.collect(as_of='2025-12-01',manifest=self.manifest)

    def filing(self,form,name,when,period='',text='AI assistant launched.'):
        acc = '0000000123-25-%06d' % len(self.files)
        for key,value in zip(self.recent,(form,when,period,name,acc,'2.03')):
            self.recent[key].append(value)
        self.files[name] = text

    def sec(self):
        with patch.dict(os.environ,SEC_CONTACT_EMAIL='reader@example.test'):
            return scout.collect(as_of='2025-12-01',sec=['xx.b','XX-B'])

    def test_unverified_even_with_strong_wording(self):
        report = self.local()
        self.api.assert_not_called()
        self.fetch.assert_not_called()
        self.assertEqual(report['status'],'unverified_leads')
        doc, = report['documents']
        self.assertEqual(doc['actor'],'Channel')
        self.assertEqual(doc['url'],self.row['url'])
        self.assertEqual(doc['date'],'2025-04-09')
        self.assertEqual(doc['text_sha256'],sha256(self.text.read_bytes()).hexdigest())
        lead, = doc['leads']
        self.assertEqual(lead['topics'],['ai','substitution'])
        self.assertEqual(lead['text'],self.text.read_text())
        self.assertIn('action',lead['cues'])
        self.assertNotIn('stage',doc)
        self.assertNotIn('stage',lead)
        with self.assertRaises(ValueError):
            competition_sources.records(report['documents'],'2025-12-01')

    def test_later_local_input_skipped_before_loading_file(self):
        report = self.local(dict(self.row,date='2025-12-02',file='missing.txt'),self.row)
        self.assertEqual(len(report['documents']),1)
        self.assertIn('after the cutoff',str(report['gaps']))

    def test_no_unmatched_as_absence_or_silent_duplicates(self):
        self.text.write_text('We hosted a call.')
        report = self.local(self.row,dict(self.row,actor='Other'))
        self.assertEqual(report['documents'][0]['leads'],[])
        self.assertIn('duplicates',str(report['gaps']))
        self.assertIn('ai',report['unmatched_topics'])
        self.assertIn('absence',report['scope'])

    def test_reject_local_traversal_links_secrets_markup_and_unsafe_urls(self):
        (self.root/'linked.txt').symlink_to(self.text)
        for key,value in [('file','../folder.txt'), ('file','linked.txt'), ('file',str(self.text)),
                          ('url','http://channel.example'), ('url','https://name:pw@channel.example/'),
                          ('url','https://channel.example/?access_token=hidden'), ('url','https://127.0.0.1/'),
                          ('actor','test\nactor'), ('date','2025-02-29'), ('stage','shipped')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.local(dict(self.row,**{key:value}))
        for content in ('AI <script>', 'AI password=hidden', 'AI\0', ''):
            self.text.write_text(content)
            with self.assertRaises(ValueError):
                self.local()
        self.api.assert_not_called()

    def test_financial_reporting_and_product_vocabulary_are_not_strategic_signals(self):
        self.assertEqual(scout.windows('Debt discount. Underwriting discount. Replacement parts. '
                                       'This is no substitute for GAAP measures. XBRL tags are embedded '
                                       'within the filing. Rights are not exclusive of other remedies.'),[])
        rows = scout.windows('The distributor negotiated volume discounts and embedded payments.')
        self.assertEqual(rows[0]['topics'],['adjacent','bargaining'])

    def test_permission_and_physical_capacity_are_separate(self):
        rows = scout.windows('The permit was suspended. Commissioning the line needs qualified labor.')
        self.assertEqual(rows[0]['topics'],['capacity','regulation'])
        self.assertIn('contrary',rows[0]['cues'])

    def test_arguments_checked_before_fetch(self):
        for args in (dict(),dict(sec=['A']*5),dict(sec='XX'),dict(sec=['bad/value']),
                     dict(manifest=self.manifest,sec=['XX'])):
            with self.subTest(args=args),self.assertRaises(ValueError):
                scout.collect(as_of='2025-12-01',**args)
        with self.assertRaises(ValueError):
            scout.collect(as_of='2999-12-31',sec=['XX'])
        with self.assertRaises(scout.SECContactRequired):
            scout.collect(as_of='2025-12-01',sec=['XX'])
        self.api.assert_not_called()
        self.fetch.assert_not_called()

    def test_bounded_windows_find_both_launch_and_counterexample(self):
        pad = 'Neutral text. '*40
        text = pad.join(['We may introduce artificial intelligence.', 'We launched AI assistants at 50 sites.',
                         'We discontinued the AI assistant.', 'Our startup aims to build a native offering.',
                         'Three qualified suppliers raised prices. We negotiated larger rebates.',
                         'Our channel partners signed agreements to migrate to in-house tools.'])
        rows = scout.windows(text)
        self.assertLessEqual(len(rows),12)
        for row in rows:
            self.assertEqual(row['text'],text[row['start_char']:row['end_char']])
            self.assertLessEqual(len(row['text']),360)
        self.assertTrue(any('50 sites' in r['text'] for r in rows))
        self.assertTrue(any('discontinued' in r['text'] and 'contrary' in r['cues'] for r in rows))
        self.assertEqual({label for r in rows for label in r['topics']},
                         {'ai','adjacent','entry','substitution','bargaining','concentration'})
        dense = scout.windows('AI '*5000)
        self.assertEqual(len(dense),1)

    def test_sec_identity_cutoff_accession_provenance_and_scope(self):
        self.filing('10-Q','stale.htm','2024-11-05','2024-09-30')
        self.filing('10-K','annual.htm','2025-02-10','2024-12-31','<p>AI pilot</p><script>test</script>')
        self.filing('10-Q','q.htm','2025-05-05','2025-03-31')
        self.filing('10-Q/A','amend.htm','2025-05-06','2025-03-31')
        self.filing('10-Q','late.htm','2025-12-02','2025-09-30')
        self.filing('10-Q','../escape.htm','2025-12-01','2025-09-30')
        self.filing('8-K','extra.htm','2025-06-01')
        self.filing('DEF 14A','proxy.htm','2025-06-01')
        report = self.sec()
        self.assertEqual(report['sec_tickers'],['XX-B'])
        annual,quarter = report['documents']
        self.assertEqual(annual['url'],'https://www.sec.gov/Archives/edgar/data/123/000000012325000001/annual.htm')
        self.assertEqual(annual['accession'],'0000000123-25-000001')
        self.assertEqual(annual['leads'][0]['text'],'AI pilot')
        self.assertIn('prospective',annual['leads'][0]['cues'])
        self.assertEqual(quarter['period_ended'],'2025-03-31')
        self.assertEqual(quarter['date'],'2025-05-05')
        self.assertIn('amendment',str(report['gaps']))
        self.assertIn('malformed',str(report['gaps']))
        self.assertNotIn('reader@example.test',str(report))
        self.assertEqual(self.fetch.call_count,2)
        self.assertEqual(self.api.call_count,2)

    def test_identity_mismatch_and_missing_ticker_fail_closed(self):
        for changes in (dict(cik=999),dict(tickers=['YY']),dict(tickers=[])):
            self.api.side_effect = [self.directory,dict(self.response,**changes)]
            self.filing('10-K','annual.htm','2025-02-10','2024-12-31')
            report = self.sec()
            self.assertIn('identity',str(report['gaps']))
            self.assertEqual(report['documents'],[])
        self.fetch.assert_not_called()

    def test_missing_filing_and_snapshot_visible_without_error_body(self):
        self.filing('10-K','annual.htm','2025-02-10','2024-12-31')
        self.api.side_effect = [self.response]
        self.fetch.side_effect = RuntimeError('secret or private contact')
        with patch.object(scout.sec_directory,'load_directory',return_value=(self.directory,True)), \
                patch.object(scout.sec_directory,'snapshot_metadata',return_value={'retrieved_at':'2025-01-01'}):
            report = self.sec()
        self.assertIn('snapshot',str(report))
        self.assertIn('unavailable',str(report['gaps']))
        self.assertNotIn('secret',str(report))
        self.assertEqual(report['documents'],[])

    def test_cli_no_network_empty_and_invalid_input(self):
        self.local()
        args = ['--manifest',str(self.manifest),'--as-of','2025-12-01']
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(scout.main(args),0)
        self.assertEqual(json.loads(out.getvalue())['status'],'unverified_leads')
        self.text.write_text('Nothing relevant')
        with redirect_stdout(StringIO()):
            self.assertEqual(scout.main(args),2)
        self.text.write_text('AI api_key=never-echo-secret')
        with redirect_stderr(StringIO()) as error,self.assertRaises(SystemExit):
            scout.main(args)
        self.assertNotIn('never-echo-secret',error.getvalue())
        self.api.assert_not_called()
        self.fetch.assert_not_called()

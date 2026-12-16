"""Offline SEC and local event archive integration checks."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from investmentideas import credit_archive as archive, credit_files, inputs, pipeline


class CreditArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manifest = self.root/'events.json'
        self.event = dict(title='Analyst conference',url='https://issuer.example/conf',file='event.txt',
                          category='conference',published_on='2025-04-01',source_tier='issuer_primary')
        (self.root/'event.txt').write_text('Supplier concentration reached 40%. Remaining performance obligations grew.')
        self.directory = {'0':dict(cik_str=123,title='Example',ticker='XX')}
        self.recent = dict(form=[],filingDate=[],reportDate=[],primaryDocument=[],accessionNumber=[],items=[])
        self.response = dict(cik='0000000123',tickers=['XX'],filings=dict(recent=self.recent))
        self.docs = {}
        self.enter(patch.dict(os.environ,SEC_CONTACT_EMAIL='reader@example.test',SEC_USER_AGENT=''))
        self.fetch = self.enter(patch.object(archive.research,'fetch_official_text',
                                            side_effect=lambda url:self.docs[url.rsplit('/',1)[-1]]))
        self.api = self.enter(patch.object(archive.core,'request_json',side_effect=[self.directory,self.response]))

    def enter(self, context):
        self.addCleanup(context.stop)
        return context.start()

    def filing(self, form, doc, text='', period='', filed='2025-11-01', items=''):
        accession = '0000000123-25-%06d' % len(self.docs)
        for key,value in zip(self.recent,(form,filed,period,doc,accession,items)):
            self.recent[key].append(value)
        self.docs[doc] = text or 'Report for '+doc

    def collect(self, **options):
        return archive.collect('xx',as_of='2025-12-01',**options)

    def local(self,*events):
        self.manifest.write_text(json.dumps(events))
        return self.collect(local_only=True, manifest=self.manifest)

    @staticmethod
    def exhibit(number, href, label):
        return f'<tr><td>{number}</td><td><a href="{href}">{label}</a></td></tr>'

    @staticmethod
    def presentation(title):
        return (f'<h1>{title}</h1><p>Long-term targets include 7% revenue growth and 12% operating margins.</p>'
                '<p>New product revenue depends on regional distribution partners qualifying alternate suppliers. '
                'We increased capacity at two facilities and plan to renew distribution contracts in 2027.</p>'
                '<p>Capital allocation starts with two new service sites. The combined operating budget assumes '
                'a 3% increase in wages and no additional price increases before the fourth quarter.</p>')

    def test_events_are_opt_in(self):
        self.filing('8-K','event.htm',self.exhibit('99.1','deck.htm','Investor day slides'),items='7.01,9.01')
        sources,report=self.collect()
        self.fetch.assert_not_called()
        self.assertEqual(sources,[])
        self.assertNotIn('event_scope',report)

    def test_facility_day_and_conference_share_filing_without_changing_reported_inputs(self):
        table=(self.exhibit('10.1','facility.htm','Revolving credit agreement')+
               self.exhibit('Exhibit 99.01','day.htm','Analyst Day presentation')+
               self.exhibit('EX-99.2','/ix?doc=/Archives/edgar/data/123/000000012325000000/conf.txt',
                            'Investor Conference transcript'))
        self.filing('8-K','event.htm',table,items='1.01, 7.01, 9.01')
        self.docs['facility.htm']='Loan agreement. Maximum leverage ratio shall be 3.50.'
        self.docs['day.htm']=self.presentation('2025 Analyst Day')
        self.docs['conf.txt']=self.presentation('Technology Investor Conference Transcript')
        sources,report=self.collect(include_events=True)
        self.assertEqual(report['included'],dict(credit_agreement=1,investor_day=1,conference=1))
        self.assertEqual(self.fetch.call_count,4)
        self.assertEqual(sources[1]['data']['metadata']['exhibit'],'EX-99.1')
        self.assertEqual(sources[1]['data']['excerpts'][0]['label'],'targets')
        self.assertTrue(sources[2]['data']['metadata']['filing_url'].endswith('/event.htm'))
        self.assertEqual(sources[2]['data']['metadata']['material'],'transcript')
        registered=[]
        for source in sources:
            pipeline._register(self.root,registered,source)
        self.assertEqual(inputs.canonical_reported_inputs(registered),inputs.canonical_reported_inputs([]))
        self.assertTrue(all(row['scanned'] for row in credit_files.inventory(
            self.root,registered,'2025-12-01')['documents']))

    def test_event_announcement_pdf_and_ambiguous_links_never_fetched(self):
        table=(self.exhibit('99.1','release.htm','Press release announcing investor conference presentation')+
               self.exhibit('99.2','slides.PDF','Investor day presentation')+
               self.exhibit('99.3','https://example.org/deck.htm','Analyst day slides')+
               self.exhibit('99.4','/Archives/edgar/data/123/000000012325000001/p.htm','Investor day slides')+
               self.exhibit('99.5','q.htm','Earnings conference call transcript')+
               self.exhibit('99.6','other.htm','Investor presentation')+
               self.exhibit('10.1','day.htm','Analyst day presentation')+
               self.exhibit('99.7','press.htm','Press conference transcript'))
        self.filing('8-K','event.htm',table,items='8.01,9.01')
        sources,report=self.collect(include_events=True)
        self.assertEqual(sources,[])
        self.assertEqual(self.fetch.call_count,1)
        for term in ('announcement','PDF','ambiguous'):
            self.assertIn(term,str(report['gaps']))

    def test_event_body_checks_for_announcements_images_mismatch_and_unavailability(self):
        self.filing('8-K','event.htm',self.exhibit('99.1','deck.htm','Investor day presentation')+
                    self.exhibit('99.2','blank.htm','Analyst day slides'),items='7.01')
        self.filing('8-K','event2.htm',self.exhibit('99.1','wrong.htm','Investor conference presentation')+
                    self.exhibit('99.2','gone.htm','Investor day transcript'),items='8.01')
        self.docs['deck.htm']=self.presentation('Company will host investor day on April 3')
        self.docs['blank.htm']=('<h1>Analyst Day</h1><img src="slide1.png"><img src="slide2.png">'+
                                'Forward-looking statements concern our growth targets. '*10)
        self.docs['wrong.htm']=self.presentation('Analyst Day')
        self.docs['gone.htm']='Access denied'
        sources,report=self.collect(include_events=True)
        self.assertEqual(sources,[])
        self.assertEqual(self.fetch.call_count,6)
        for term in ('announcement','image-only','mismatched','unavailable'):
            self.assertIn(term,str(report['gaps']))
        self.assertIn('conference',report['missing_in_supplement'])
        self.assertIn('investor_day',report['missing_in_supplement'])

    def test_readable_strategy_slides_without_quantified_targets(self):
        self.filing('8-K','event.htm',self.exhibit('99.1','deck.htm','Capital Markets Day slides'),items='8.01')
        self.docs['deck.htm']=('''<h1>Capital Markets Day</h1>
            <h2>Our strategy</h2>
            <p>New stores cannot generate sufficient sales without a local distribution center.
            We intend to cluster sites around the existing depots until the new inland route opens.</p>
            <h2>Supply chain</h2>
            <p>Replacement parts still ship through the same regional warehouse even when the customer
            chooses a different brand. During peak season we keep backup stock at each store.</p>''')
        sources,report=self.collect(include_events=True)
        self.assertEqual(report['included'],dict(investor_day=1))
        self.assertEqual(sources[0]['data']['metadata']['material'],'presentation')

    def test_event_limits_and_publication_cutoff_via_cli(self):
        for n in range(10):
            table=''.join(self.exhibit(f'99.{i}',f'day{n}-{i}.htm','Investor Day slides') for i in (1,2,3))
            self.filing('8-K',f'event{n}.htm',table,items='7.01',filed=f'2025-11-{n+1:02d}')
            for i in (1,2,3):
                self.docs[f'day{n}-{i}.htm']=self.presentation(f'Investor Day {n} Panel {i}')
        self.filing('8-K','future.htm',items='7.01',filed='2025-12-02')
        self.filing('8-K','old.htm',items='8.01',filed='2021-01-01')
        out=self.root/'archive'
        with redirect_stdout(StringIO()):
            self.assertEqual(archive.main(['XX','--include-events','--out',str(out),'--as-of','2025-12-01']),0)
        report=json.loads((out/'coverage.json').read_text())
        self.assertIn('8 of 10 eligible event filings',str(report['gaps']))
        self.assertIn('eight of 16 linked event exhibits',str(report['gaps']))
        self.assertEqual(report['included'],{'investor_day':8})
        self.assertEqual(self.fetch.call_count,16)
        self.assertTrue(report['documents'][0]['url'].endswith('/day9-1.htm'))

    def test_incremental_quarters_and_proxy_with_filing_cutoff(self):
        self.filing('10-Q','q2.htm',period='2025-06-30')
        self.filing('10-K','annual.htm',period='2024-12-31')
        self.filing('10-Q','prior.htm',period='2024-09-30')
        self.filing('10-Q','q1.htm',period='2025-03-31')
        self.filing('10-Q','q3.htm',period='2025-09-30')
        self.filing('10-Q/A','amend.htm',period='2025-06-30')
        self.filing('DEF 14A','proxy.htm')
        self.filing('DEF 14A','future.htm',filed='2025-12-02')
        self.filing('FWP','../invalid.htm')
        sources,report = self.collect()
        self.assertEqual([s['url'].split('/')[-1] for s in sources],['q2.htm','q1.htm','proxy.htm'])
        self.assertEqual(report['included'],{'quarterly':2,'proxy':1})
        self.assertIn('amendment',str(report['gaps']))
        self.assertIn('malformed',str(report['gaps']))
        self.assertNotIn('reader@example.test',str((sources,report)))
        self.assertTrue(self.api.call_args.args[0].endswith('CIK0000000123.json'))
        self.assertEqual(self.fetch.call_count,3)
        registered=[]
        for source in sources:
            self.assertEqual(pipeline._prepare_source(source),source)
            self.assertNotIn('form',source['data']['metadata'])
            pipeline._register(self.root,registered,source)
            self.assertEqual(registered[-1]['archive_sha256'],source['data']['text_sha256'])
        self.assertEqual(inputs.canonical_reported_inputs(registered),inputs.canonical_reported_inputs([]))

    def test_offerings_filtered_and_credit_exhibit_must_share_accession(self):
        self.filing('FWP','debt.htm','5.1% senior unsecured notes due 2031. Expected ratings BBB stable.')
        self.filing('FWP','equity.htm','Offering of 1 million common shares.')
        self.filing('FWP','old.htm','4% notes due 2027',filed='2020-01-01')
        self.filing('424B5','offer.htm','Senior notes due 2038. Use of proceeds for refinancing.')
        self.filing('8-K','announce.htm','''<table>
            <tr><td><a href="https://example.org/secret.htm">Credit agreement</a></td></tr>
            <tr><td><a href="/Archives/edgar/data/777/x.htm">Credit agreement</a></td></tr>
            <tr><td>10.1</td><td><a href="facility.htm">Revolving credit agreement</a></td></tr>
            </table>''',items='1.01, 2.03, 9.01')
        self.docs['facility.htm']='Credit agreement has leverage ratio not exceeding 3.50x.'
        sources,report = self.collect()
        self.assertEqual(report['included'],dict(bond_terms=1,bond_prospectus=1,credit_agreement=1))
        self.assertEqual(sources[0]['data']['excerpts'][0]['label'],'ratings')
        self.assertTrue(sources[-1]['url'].endswith('/facility.htm'))
        self.assertEqual(self.fetch.call_count,5)
        self.assertTrue(all(c.args[0].startswith('https://www.sec.gov/Archives/edgar/data/123/')
                            for c in self.fetch.call_args_list))
        self.assertIn('did not establish',str(report['gaps']))

    def test_current_documents_supply_chain_excerpts_and_staleness(self):
        self.filing('10-K','annual.htm','Our sole supplier accounts for 65% of orders.'+' z '*310+
                    'Purchase commitments rose 8%.',period='2023-06-30')
        self.filing('10-Q','q.htm','Supplier financing was 5%.',period='2025-09-30')
        self.filing('DEF 14A','proxy.htm','Access denied')
        sources,report = self.collect(include_current=True)
        self.assertIn('460 days',str(report['gaps']))
        self.assertIn('unavailable',str(report['gaps']))
        self.assertEqual(report['included'],dict(annual=1,quarterly=1))
        excerpts = sources[0]['data']['excerpts']
        self.assertEqual({e['label'] for e in excerpts},{'sourcing','commitments'})
        for e in excerpts:
            self.assertEqual(e['text'],sources[0]['raw_document'][e['start_char']:e['end_char']])

    def test_incorrect_issuer_or_missing_contact_stops_before_document_requests(self):
        with patch.dict(os.environ,SEC_CONTACT_EMAIL=''):
            with self.assertRaises(archive.SECContactRequired):
                self.collect()
        self.api.assert_not_called()
        self.response['cik']='0000000567'
        with self.assertRaisesRegex(ValueError,'issuer mismatch'):
            self.collect()
        self.fetch.assert_not_called()

    def test_bounded_offerings_fallback_and_missing_annual_are_disclosed(self):
        for n in range(7):
            self.filing('FWP',f'notes{n}.htm',f'Senior notes due 203{n}.',
                        filed=f'2025-03-0{n+1}')
        self.api.side_effect=[self.response]
        with patch.object(archive.sec_directory,'load_directory',return_value=(self.directory,True)), \
             patch.object(archive.sec_directory,'snapshot_metadata',return_value={'retrieved_at':'2024-09-01'}):
            sources,report=self.collect()
        self.assertEqual(report['directory_snapshot']['retrieved_at'],'2024-09-01')
        self.assertIn('No annual anchor',str(report['gaps']))
        self.assertIn('3 of 7 eligible FWP',str(report['gaps']))
        self.assertEqual([s['data']['published_on'] for s in sources],
                         ['2025-03-07','2025-03-06','2025-03-05'])
        self.assertEqual(self.fetch.call_count,3)

    def test_full_manifest_skips_sec_and_never_exceeds_runner_limit(self):
        events=[]
        for n in range(19):
            name=f'event{n}.txt'
            (self.root/name).write_text('Dated event '+str(n))
            events.append(dict(self.event,file=name,url=self.event['url']+str(n)))
        self.manifest.write_text(json.dumps(events))
        sources,report=self.collect(manifest=self.manifest)
        self.assertEqual(len(sources),19)
        self.assertIn('SEC search skipped',str(report['gaps']))
        self.api.assert_not_called()
        self.fetch.assert_not_called()

    def test_future_cutoff_and_local_mode_without_manifest_do_not_dispatch(self):
        with self.assertRaises(ValueError):
            self.collect(local_only=True)
        with self.assertRaises(ValueError):
            archive.collect('XX',as_of='9999-01-01')
        self.api.assert_not_called()
        self.fetch.assert_not_called()

    def test_local_sources_registered_and_scanned_without_network(self):
        (self.root/'rating.txt').write_text('Credit rating affirmed. Rating outlook remains stable.')
        rating = dict(self.event, category='rating_action',source_tier='agency_primary',title='Rating',
                      url='https://agency.example/rating',file='rating.txt')
        sources,report = self.local(self.event,rating,dict(self.event,published_on='2026-01-01'),
                                    dict(self.event,category='investor_day'))
        self.api.assert_not_called()
        self.fetch.assert_not_called()
        self.assertEqual(report['included'],dict(conference=1,rating_action=1))
        self.assertIn('Duplicate',str(report['gaps']))
        self.assertIn('after the cutoff',str(report['gaps']))
        registered=[]
        for source in sources:
            pipeline._register(self.root,registered,source)
            self.assertEqual(registered[-1]['archive_sha256'],source['data']['text_sha256'])
        results = credit_files.inventory(self.root,registered,'2025-12-01')
        self.assertTrue(all(row['scanned'] for row in results['documents']))
        for topic in ('obligations','ratings','supply'):
            self.assertTrue(results['passages'][topic])

    def test_regulator_register_can_supply_rating_action_and_digest_matches_persisted_file(self):
        (self.root/'event.txt').write_bytes('Credit rating affirmed.\r\nOutlook stable – EUR.'.encode())
        sources,_=self.local(dict(self.event,category='rating_action',source_tier='regulator_primary',
                                  url='https://regulator.example/ratings'))
        source=pipeline._register(self.root,[],sources[0])
        self.assertEqual(source['archive_sha256'],source['data']['text_sha256'])
        results=credit_files.inventory(self.root,[source],'2025-12-01')
        self.assertNotIn('rating_action',results['missing'])
        self.assertTrue(results['passages']['ratings'])

    def test_invalid_manifest_cannot_import_unsafe_paths_markup_or_attribution(self):
        (self.root/'link.txt').symlink_to(self.root/'event.txt')
        for change in [dict(url='file:///tmp/fake'),dict(url='https://user:pass@example.org'),
                       dict(file='../event.txt'),dict(file='link.txt'),dict(category='rating_action'),
                       dict(url='https://issuer.example?access_token=private'),
                       dict(source_tier='agency_primary'),dict(category='unknown'),dict(published_on='20250309')]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                self.local(dict(self.event,**change))
        with self.assertRaises(ValueError):
            self.local(*([self.event]*20))
        (self.root/'event.txt').write_text('<ix:nonFraction>999</ix:nonFraction>')
        with self.assertRaises(ValueError):
            self.local(self.event)
        self.api.assert_not_called()
        self.fetch.assert_not_called()

    def test_escaped_byte_limit_keeps_excerpt_and_discloses_partial_coverage(self):
        (self.root/'event.txt').write_text('€'*501000+' Lead times increased 35%.',encoding='utf-8')
        sources,report = self.local(self.event)
        self.assertLess(len(json.dumps(sources)),3000000)
        self.assertNotIn('raw_document',sources[0])
        self.assertIn('Lead times',sources[0]['data']['excerpts'][0]['text'])
        self.assertFalse(report['documents'][0]['full_text'])
        self.assertIn('Excerpts only',str(report['gaps']))

    def test_local_cli_writes_new_directory_and_refuses_to_overwrite(self):
        self.manifest.write_text(json.dumps([self.event]))
        out=self.root/'export'
        args=['XX','--manifest',str(self.manifest),'--local-only','--include-events',
              '--out',str(out),'--as-of','2025-12-01']
        with redirect_stdout(StringIO()),redirect_stderr(StringIO()):
            self.assertEqual(archive.main(args),0)
            with self.assertRaises(SystemExit):
                archive.main(args)
        self.assertEqual(json.loads((out/'coverage.json').read_text())['included'],dict(conference=1))
        self.assertEqual(len(json.loads((out/'sources.json').read_text())),1)
        self.api.assert_not_called()
        self.fetch.assert_not_called()

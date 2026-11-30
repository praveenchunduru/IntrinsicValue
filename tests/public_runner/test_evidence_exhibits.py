"""A writer's evidence table is an exhibit like any other: placed as "**Exhibit {key}. ...**" it is numbered and drawn, and a
reference to a key that is not drawn is a check finding for the writer, never a stopped run.

The real draft: the Walmart confirmation run (full-f82ba466e87f1d11) stopped at the report stage with "references to unknown
exhibit keys: margin_readings". Its writer placed two evidence tables (debate, margin_readings) and cited margin_readings;
the validator rejected both tables, so assemble drew no title for them and the HTML render raised on the dangling reference
that the markdown copy had already been written to tolerate. fixtures/report/wmt_evidence_exhibits.json holds that draft
trimmed to the key-variable section, the two tables as written and the source lines their quotes need.
No network, no paid call.
"""
import copy
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from investmentideas import exhibits, quality, report_html as rh, report_stage as R, report_writer as W  # noqa: E402

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / 'fixtures' / 'report' / 'wmt_evidence_exhibits.json'

with open(FIXTURE, encoding='utf-8') as handle:
    DRAFT = json.load(handle)
with open(HERE / 'fixtures' / 'exhibits' / 'WMT.json', encoding='utf-8') as handle:
    WMT = json.load(handle)


def inputs():
    dossier = {'documents': [{'doc_id': doc, 'sections': [{'key': key, 'text': text} for key, text in sections.items()]}
                             for doc, sections in DRAFT['sources'].items()]}
    return exhibits.Inputs(**WMT, dossier=dossier)


def records(tables, body=None):
    """(markdown, info, {key: record}) the stage's assemble step gives for the draft with these evidence tables."""
    data = inputs()
    catalog = exhibits.catalog(data)
    evidence = [exhibits.evidence_exhibit(spec, data)[0] for spec in tables]
    available = {r.key: r for r in catalog.available()}
    available.update({r.key: r for r in evidence if r.available})
    markdown, info = W.assemble({'body': body or DRAFT['body']}, available, meta_line='*Meta line.*', disclosure='*Disclosure.*')
    return markdown, info, available, evidence


class TheRealDraftTests(unittest.TestCase):
    def test_both_tables_are_rejected_so_no_title_is_drawn(self):
        markdown, info, available, evidence = records(DRAFT['evidence_tables'])
        self.assertEqual([r.status for r in evidence], ['rejected', 'rejected'])
        self.assertEqual(info['placed'], ['debate', 'margin_readings'])
        self.assertNotIn('**Exhibit {margin_readings}.', markdown)
        self.assertIn('Exhibit {margin_readings} sets out every reading', markdown)

    def test_the_html_render_reports_the_dangling_reference_and_does_not_stop(self):
        markdown, info, available, _ = records(DRAFT['evidence_tables'])
        report = rh.render_report(markdown, {}, strict=False)          # raised ReportError before the fix
        self.assertTrue(any('unknown exhibit keys: margin_readings' in p for p in report.problems), report.problems)
        self.assertIn('Exhibit {margin_readings} sets out every reading', str(report))
        with self.assertRaises(rh.ReportError):                        # the strict form still refuses it
            rh.render_report(markdown, {}, strict=True)

    def test_the_markdown_copy_keeps_the_key_and_the_stage_numbering_reports_nothing_fatal(self):
        markdown, _, _, _ = records(DRAFT['evidence_tables'])
        copy_md = R._markdown_copy(markdown, [], {'tables': []})
        self.assertIn('Exhibit {margin_readings} sets out', copy_md)

    def test_the_free_checks_send_the_writer_back_to_the_reference(self):
        markdown, info, available, evidence = records(DRAFT['evidence_tables'])
        material = {'placed': info['placed'], 'available': list(available), 'sections': W.numbered_sections(DRAFT['body']),
                    'tables': []}
        found = quality._reference_issues(material, DRAFT['body'], quality.strip_citations(DRAFT['body']))
        self.assertEqual([i['id'] for i in found], ['cross-reference'])
        self.assertEqual(found[0]['severity'], 'major')
        self.assertIn('Exhibit {margin_readings}', found[0]['items'])
        self.assertIn('Exhibit {debate}', found[0]['items'])

    def test_an_accepted_table_is_numbered_drawn_and_referenced(self):
        accepted = copy.deepcopy(DRAFT['evidence_tables'][1])
        accepted['rows'] = accepted['rows'][:3]                       # the reported readings; the adjusted rows were the faults
        body = DRAFT['body'].replace('## 8. ', '## 1. ')
        body = re.sub(r'\*\*Exhibit \{debate\}\. count\(debate\)\*\*\n\n', '', body)
        markdown, info, available, evidence = records([accepted], body)
        self.assertEqual(evidence[0].status, 'available', evidence[0].reason)
        self.assertIn('**Exhibit {margin_readings}.', markdown)
        self.assertIn('[[table:margin_readings]]', markdown)
        rendered = {'margin_readings': available['margin_readings'].render()}
        report = rh.render_report(markdown, rendered, strict=False)
        self.assertEqual(report.problems, [])
        self.assertEqual([e['key'] for e in report.exhibits], ['margin_readings'])
        self.assertEqual(report.exhibits[0]['number'], 1)
        text = rh.number_exhibits(markdown)[0]
        self.assertIn('**Exhibit 1. ', text)
        self.assertIn('Exhibit 1 sets out every reading', text)
        material = {'placed': info['placed'], 'available': list(available), 'sections': W.numbered_sections(body), 'tables': []}
        self.assertEqual(quality._reference_issues(material, body, quality.strip_citations(body)), [])


class UnknownKeysAreFindingsTests(unittest.TestCase):
    BODY = '# T\n\n**Exhibit {a}. One**\n\nSee Exhibit {a} and Exhibit {b}, and Exhibits {a} and {c}.\n'

    def test_number_exhibits_lists_the_unknown_keys_and_leaves_them_as_written(self):
        problems = []
        text, mapping = rh.number_exhibits(self.BODY, problems)
        self.assertEqual(mapping, {'a': 1})
        self.assertEqual(problems, ['references to unknown exhibit keys: b, c'])
        self.assertIn('See Exhibit 1 and Exhibit {b}, and Exhibits 1 and {c}.', text)
        with self.assertRaises(rh.ReportError):
            rh.number_exhibits(self.BODY)

    def test_the_other_numbering_faults_are_listed_too(self):
        problems = []
        rh.number_exhibits('**Exhibit {a}. One**\n\n**Exhibit {a}. Two**\n\n**Exhibit 3. Three**\n\nSee Exhibits {a} and {B}.\n', problems)
        self.assertEqual(len(problems), 3, problems)
        self.assertTrue(any('twice' in p for p in problems) and any('mixes' in p for p in problems)
                        and any('lower-case' in p for p in problems), problems)

    def test_render_body_reports_it_unless_strict(self):
        body = '# T\n\nSee Exhibit {nowhere}.\n'
        html, info = rh.render_body(body, {}, strict=False)
        self.assertTrue(any('nowhere' in p for p in info['problems']), info['problems'])
        with self.assertRaises(rh.ReportError):
            rh.render_body(body, {})

    def test_bold_share_does_not_stop_on_it(self):
        self.assertGreater(rh.bold_share(self.BODY)['words'], 0)


if __name__ == '__main__':
    unittest.main()

"""Printer integrity checks that need no browser, PDF package or network."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from investmentideas.initiation_charts import render

tool = Path(__file__).resolve().parents[2] / 'tools' / 'edition' / 'print_audit.py'
spec = importlib.util.spec_from_file_location('edition_print_audit', tool)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class PrinterInputs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.md = '# Example\n\nDraft\n\n| Exit | Annual return |\n|---|---:|\n| 10 years | 10.6% |\n\nRepeated 10.6% in a note.\n'
        self.html = render(self.md,{},dict(currency='USD'),[])
        (self.folder/'memo.md').write_text(self.md,encoding='utf-8')
        (self.folder/'memo.html').write_text(self.html,encoding='utf-8')
        for name,values in [('input-map',{}),('standard',dict(ticker='KO')),
                            ('analyst',dict(sections=[])),('valuation',dict(currency='USD'))]:
            (self.folder/(name+'.json')).write_text(json.dumps(values),encoding='utf-8')

    def test_html_cell_edit_fails_even_if_original_value_survives_elsewhere(self):
        proof = audit.preflight(self.folder)
        self.assertEqual(proof['ticker'],'KO')
        self.assertEqual(set(proof['files']),{'memo.md','memo.html','valuation.json',
                                              'analyst.json','input-map.json','standard.json'})
        edited = self.html.replace('10.6%','16.6%',1)
        self.assertIn('10.6%',edited)
        (self.folder/'memo.html').write_text(edited,encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'canonical rendering'):
            audit.preflight(self.folder)

    def test_stale_chart_or_source_is_not_printable(self):
        (self.folder/'memo.md').write_text(self.md.replace('10.6%','16.6%',1),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'canonical rendering'):
            audit.preflight(self.folder)
        (self.folder/'memo.md').write_text(self.md,encoding='utf-8')
        (self.folder/'input-map.json').write_text('{"cruxes":[{"case":"margin","delta":1}]}',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'canonical rendering'):
            audit.preflight(self.folder)

    def test_occurrences_cannot_be_reused_or_consumed_backwards(self):
        parts = ['Issuer | Return','Draft','Base','10.6%','Downside','6.1%','10.6%']
        audit.ordered(parts,'Draft Issuer Return Base 10.6% Downside 6.1% 10.6%')
        for bad in ('Base 10.6% Downside 6.1%', 'Downside 6.1% Base 10.6% 10.6%'):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,'out of order'):
                audit.ordered(parts,'Draft Issuer Return '+bad)
        audit.ordered(['Test','Draft','[S1] Source'],'Draft Test Source [S1]')

    def test_pdf_cell_must_match_its_page_row_and_column(self):
        slots = [[dict(box=[0,0,40,12],label='row 1 cell 1',text='10.6%'),
                  dict(box=[40,0,80,12],label='row 1 cell 2',text='6.1%'),
                  dict(box=[0,12,40,24],label='row 2 cell 1',text='16.6%')],[]]

        def printed(first,second,third):
            def word(x,y,value):
                return f'<word xMin="{x}" yMin="{y}" xMax="{x+8}" yMax="{y+6}">{value}</word>'
            return ('<doc><page>'+word(2,2,first)+word(45,2,second)+word(2,14,third)+
                    '</page><page>'+word(2,2,'10.6%')+'</page></doc>')

        self.assertEqual(audit.positions(slots,printed('10.6%','6.1%','16.6%')),3)
        for bad in [('16.6%','6.1%','16.6%'),('6.1%','10.6%','16.6%'),
                    ('16.6%','6.1%','10.6%'),('110.6%','6.1%','16.6%')]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,'page 1 at row 1 cell 1'):
                audit.positions(slots,printed(*bad))

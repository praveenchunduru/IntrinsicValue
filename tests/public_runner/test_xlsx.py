"""investmentideas.xlsx, the standard-library .xlsx writer.

Every test here reads the written file back with zipfile and xml.etree and needs
nothing outside the standard library. Two optional tests go further: one reads the
file with openpyxl when it is importable, one recalculates it with LibreOffice when
soffice is installed; each is skipped cleanly otherwise.
"""
import datetime as dt
import hashlib
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from investmentideas import xlsx
from investmentideas.xlsx import (Alignment, Border, Break, DataValidation, DefinedName, DifferentialStyle, Font,
                                  Hyperlink, PageMargins, PageSetupProperties, PatternFill, Rule, Side, Workbook,
                                  column_index_from_string, get_column_letter)

M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PR = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
ROOT = Path(__file__).resolve().parents[2]

# CT_Worksheet: the children of <worksheet> must appear in this order.
SHEET_ORDER = ["sheetPr", "dimension", "sheetViews", "sheetFormatPr", "cols", "sheetData", "sheetCalcPr",
               "sheetProtection", "protectedRanges", "scenarios", "autoFilter", "sortState", "dataConsolidate",
               "customSheetViews", "mergeCells", "phoneticPr", "conditionalFormatting", "dataValidations",
               "hyperlinks", "printOptions", "pageMargins", "pageSetup", "headerFooter", "rowBreaks", "colBreaks",
               "customProperties", "cellWatches", "ignoredErrors", "smartTags", "drawing", "legacyDrawing",
               "legacyDrawingHF", "picture", "oleObjects", "controls", "webPublishItems", "tableParts", "extLst"]
STYLE_ORDER = ["numFmts", "fonts", "fills", "borders", "cellStyleXfs", "cellXfs", "cellStyles", "dxfs",
               "tableStyles", "colors", "extLst"]

BLUE, GREEN = "0000FF", "008000"
F_M = '#,##0_);(#,##0);"-"_)'
F_PCT = '0.0%_);(0.0%);"-"_)'
OK_DXF = DifferentialStyle(font=Font(color="006100"), fill=PatternFill(bgColor="C6EFCE", fill_type="solid"))
ERR_DXF = DifferentialStyle(font=Font(color="9C0006"), fill=PatternFill(bgColor="FFC7CE", fill_type="solid"))


def sample_workbook():
    """A small workbook that uses every feature the valuation builder needs."""
    wb = Workbook()
    wb.remove(wb.active)
    for name in ("Cover", "Inputs", "Model's view"):
        wb.create_sheet(name)
    wb._named_styles["Normal"].font = Font(name="Arial", size=10)
    cover, ws, third = wb["Cover"], wb["Inputs"], wb["Model's view"]

    ws["B1"] = "Walmart Inc. (WMT)"
    ws["B1"].font = Font(name="Arial", size=14, bold=True)
    ws.row_dimensions[1].height = 20
    ws.cell(4, 2, "Revenue")
    ws.cell(4, 5, 680985.0).number_format = F_M
    ws.cell(4, 5).font = Font(name="Arial", size=10, color=BLUE)
    ws.cell(5, 2, "Growth")
    ws.cell(5, 5, 2.6999999999999997)
    ws.cell(6, 2, "Next year")
    ws.cell(6, 5, "=E4*(1+E5)").number_format = F_M
    ws.cell(6, 5).cached_value = 699372.6
    ws["E7"] = "=IF(E6>E4,\"OK\",\"ERROR\")"
    ws["E7"].cached_value = "OK"
    ws["E8"] = "=E6>E4"
    ws["E8"].cached_value = True
    ws["E9"] = "=NA()"
    ws["E9"].cached_value = "#N/A"
    ws["E10"] = "=IFNA(E9,0)&\" IFNA(x) & <tag>\""
    ws["E11"] = True
    ws["E12"] = dt.date(2026, 11, 28)
    ws["E12"].number_format = "d mmm yyyy"
    ws["E13"] = dt.datetime(2026, 11, 28, 18, 0)
    ws["E14"] = "#N/A"
    ws["E15"] = "Q&A <b> \"quoted\" 'single' é中"
    ws["E16"] = "  padded  "
    ws["E17"] = "bell\x07 and nul\x00 removed"
    ws["E18"] = "keep _x0041_ literal"
    ws["E19"] = "two\nlines"
    ws["E20"] = -0.000001
    ws["E21"] = 12345678901234567
    ws["E22"] = 0.1

    ws["B24"] = "Scenario"
    sw = ws["E24"]
    sw.value = "Base"
    sw.fill = PatternFill("solid", start_color="FFF2CC", end_color="FFF2CC")
    med = Side(style="medium", color="000000")
    sw.border = Border(top=med, bottom=med, left=med, right=med)
    dv = DataValidation(type="list", formula1='"Pessimistic,Base,Optimistic"', allow_blank=False)
    ws.add_data_validation(dv)
    dv.add("E24")
    dv.add("E25")
    quiet = DataValidation(type="whole", operator="between", formula1="0", formula2="10", showErrorMessage=False,
                           prompt="A count from 0 to 10")
    ws.add_data_validation(quiet)
    quiet.add("F24:F26")

    for r in range(30, 33):
        c = ws.cell(r, 9, '=IF(E4>0,"OK","ERROR")')
        c.alignment = Alignment(horizontal="center")
    ws.conditional_formatting.add("I30:I32", Rule(type="cellIs", operator="equal", formula=['"OK"'], dxf=OK_DXF))
    ws.conditional_formatting.add("I30:I32", Rule(type="cellIs", operator="equal", formula=['"ERROR"'], dxf=ERR_DXF))
    cover.conditional_formatting.add("C6:C7", Rule(type="cellIs", operator="equal", formula=['"OK"'], dxf=OK_DXF))

    thin = Side(style="thin", color="000000")
    dbl = Side(style="double", color="000000")
    for c in range(5, 8):
        cell = ws.cell(40, c, "=SUM(E4:E5)")
        cell.border = Border(top=thin, bottom=dbl)
        cell.font = Font(name="Arial", size=10, bold=True)
    ws["B41"] = "Note, indented and wrapped across two lines of the notes column"
    ws["B41"].alignment = Alignment(horizontal="left", vertical="top", wrap_text=True, indent=1)
    ws["B42"] = "Title across"
    ws["B42"].alignment = Alignment(horizontal="centerContinuous")
    ws.merge_cells("B44:D44")
    ws["B44"] = "Merged"

    for i, w in enumerate([2, 42, 9, 8, 12, 11], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[24].height = 39
    ws.freeze_panes = "F8"
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 85
    ws.sheet_properties.tabColor = "FFC000"
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_LETTER
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_margins = PageMargins(left=0.5, right=0.5, top=0.75, bottom=0.75)
    ws.print_options.gridLines = False
    ws.print_options.horizontalCentered = True
    ws.print_area = "B1:R44"
    ws.print_title_rows = "1:7"
    ws.oddHeader.left.text = "Walmart Inc. (WMT)"
    ws.oddHeader.right.text = "&A"
    ws.oddFooter.left.text = "&F"
    ws.oddFooter.center.text = "Page &P of &N"
    ws.row_breaks.append(Break(id=28))
    ws.row_breaks.append(Break(id=12))
    for view in ws.sheet_view.selection:
        view.activeCell = "A1"
        view.sqref = "A1"

    cover["B2"] = "Inputs"
    cover["B2"].hyperlink = Hyperlink(ref="B2", location="'Inputs'!A1", display="Inputs")
    cover["B2"].font = Font(name="Arial", size=10, underline="single")
    cover["B3"].hyperlink = "https://www.sec.gov/edgar?a=1&b=2"
    cover["B4"].hyperlink = "#'Model''s view'!A1"
    cover["C6"] = "=Inputs!$E$7"
    cover.freeze_panes = "A6"

    third["A1"] = "=Inputs!E4"
    third.col_breaks.append(Break(id=3))
    wb.defined_names["Growth"] = DefinedName("Growth", attr_text="Inputs!$E$5")
    third.defined_names.add(DefinedName("Local", attr_text="'Model''s view'!$A$1"))

    wb.active = 0
    for sheet in wb.worksheets:
        sheet.sheet_view.tabSelected = sheet.title == "Cover"
    wb.calculation.iterate = False
    wb.properties.title = "Test model"
    wb.properties.creator = "IntrinsicValue"
    return wb


class Book(object):
    """The written file, read back with the standard library."""

    def __init__(self, data):
        self.data = data
        self.zip = zipfile.ZipFile(io.BytesIO(data))
        self.parts = {n: self.zip.read(n) for n in self.zip.namelist()}
        self.xml = {n: ET.fromstring(b) for n, b in self.parts.items() if n.endswith((".xml", ".rels"))}
        self.workbook = self.xml["xl/workbook.xml"]
        self.styles = self.xml["xl/styles.xml"]
        sst = self.xml.get("xl/sharedStrings.xml")
        self.strings = ["".join(t.text or "" for t in si.iter(M + "t")) for si in sst] if sst is not None else []
        rels = self.xml["xl/_rels/workbook.xml.rels"]
        targets = {r.get("Id"): r.get("Target") for r in rels}
        self.sheets = {}
        for s in self.workbook.find(M + "sheets"):
            self.sheets[s.get("name")] = self.xml["xl/" + targets[s.get(R + "id")]]

    def cell(self, sheet, ref):
        for c in self.sheets[sheet].iter(M + "c"):
            if c.get("r") == ref:
                return c
        return None

    def value(self, sheet, ref):
        c = self.cell(sheet, ref)
        if c is None:
            return None
        v = c.find(M + "v")
        if c.get("t") == "s":
            return self.strings[int(v.text)]
        return None if v is None else v.text

    def formula(self, sheet, ref):
        f = self.cell(sheet, ref).find(M + "f")
        return None if f is None else f.text

    def xf(self, sheet, ref):
        s = int(self.cell(sheet, ref).get("s", "0"))
        return self.styles.find(M + "cellXfs")[s]

    def font(self, sheet, ref):
        return self.styles.find(M + "fonts")[int(self.xf(sheet, ref).get("fontId"))]

    def fill(self, sheet, ref):
        return self.styles.find(M + "fills")[int(self.xf(sheet, ref).get("fillId"))]

    def border(self, sheet, ref):
        return self.styles.find(M + "borders")[int(self.xf(sheet, ref).get("borderId"))]

    def number_format(self, sheet, ref):
        n = int(self.xf(sheet, ref).get("numFmtId"))
        for f in self.styles.iter(M + "numFmt"):
            if int(f.get("numFmtId")) == n:
                return f.get("formatCode")
        return n


def child(el, tag):
    return el.find(M + tag)


class XlsxPackageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = sample_workbook().to_bytes()
        cls.book = Book(cls.data)

    def test_zip_opens_and_every_part_parses(self):
        z = zipfile.ZipFile(io.BytesIO(self.data))
        self.assertIsNone(z.testzip())
        names = z.namelist()
        self.assertEqual(names[0], "[Content_Types].xml")
        for name in names:
            ET.fromstring(z.read(name))
        types = self.book.xml["[Content_Types].xml"]
        overrides = {o.get("PartName") for o in types.iter(CT + "Override")}
        defaults = {d.get("Extension") for d in types.iter(CT + "Default")}
        for name in names:
            if name != "[Content_Types].xml":
                self.assertTrue("/" + name in overrides or name.rsplit(".", 1)[-1] in defaults, name)
        for part in overrides:
            self.assertIn(part[1:], names)

    def test_every_relationship_resolves(self):
        for name, root in self.book.xml.items():
            if not name.endswith(".rels"):
                continue
            base = name.replace("_rels/", "").rsplit(".rels", 1)[0]
            folder = base.rsplit("/", 1)[0] + "/" if "/" in base else ""
            for rel in root.iter(PR + "Relationship"):
                if rel.get("TargetMode") == "External":
                    self.assertTrue(rel.get("Target").startswith("https://"))
                    continue
                self.assertIn(folder + rel.get("Target") if name != "_rels/.rels" else rel.get("Target"),
                              self.book.parts, (name, rel.get("Target")))

    def test_worksheet_and_style_elements_in_schema_order(self):
        for name, root in self.book.sheets.items():
            tags = [c.tag.replace(M, "") for c in root]
            positions = [SHEET_ORDER.index(t) for t in tags]
            self.assertEqual(positions, sorted(positions), (name, tags))
            repeated = [t for t in set(tags) if tags.count(t) > 1]
            self.assertTrue(set(repeated) <= {"conditionalFormatting"}, (name, tags))
        tags = [c.tag.replace(M, "") for c in self.book.styles]
        positions = [STYLE_ORDER.index(t) for t in tags]
        self.assertEqual(positions, sorted(positions), tags)
        wb_tags = [c.tag.replace(M, "") for c in self.book.workbook]
        self.assertEqual(wb_tags, ["workbookPr", "bookViews", "sheets", "definedNames", "calcPr"])

    def test_style_indices_resolve(self):
        st = self.book.styles
        counts = {t: len(st.find(M + t)) for t in ("fonts", "fills", "borders", "cellXfs", "dxfs")}
        for t in counts:
            self.assertEqual(int(st.find(M + t).get("count")), counts[t], t)
        custom = {int(f.get("numFmtId")) for f in st.iter(M + "numFmt")}
        self.assertTrue(all(i >= 164 for i in custom))
        for xf in list(st.find(M + "cellXfs")) + list(st.find(M + "cellStyleXfs")):
            self.assertLess(int(xf.get("fontId")), counts["fonts"])
            self.assertLess(int(xf.get("fillId")), counts["fills"])
            self.assertLess(int(xf.get("borderId")), counts["borders"])
            n = int(xf.get("numFmtId"))
            self.assertTrue(n in custom or n < 164, n)
        for root in self.book.sheets.values():
            for c in root.iter(M + "c"):
                self.assertLess(int(c.get("s", "0")), counts["cellXfs"])
            for rule in root.iter(M + "cfRule"):
                self.assertLess(int(rule.get("dxfId")), counts["dxfs"])
        fills = st.find(M + "fills")
        self.assertIsNone(fills[0].find(M + "patternFill").get("patternType"))
        self.assertEqual(fills[1].find(M + "patternFill").get("patternType"), "gray125")

    def test_values_round_trip(self):
        b = self.book
        self.assertEqual(b.value("Inputs", "B1"), "Walmart Inc. (WMT)")
        self.assertEqual(b.value("Inputs", "E4"), "680985")
        self.assertEqual(b.value("Inputs", "E5"), "2.6999999999999997")
        self.assertEqual(float(b.value("Inputs", "E5")), 2.6999999999999997)
        self.assertEqual(b.value("Inputs", "E20"), "-1e-06")
        self.assertEqual(b.value("Inputs", "E21"), "12345678901234567")
        self.assertEqual(b.value("Inputs", "E22"), "0.1")
        self.assertEqual(b.cell("Inputs", "E11").get("t"), "b")
        self.assertEqual(b.value("Inputs", "E11"), "1")
        self.assertEqual(b.value("Inputs", "E12"), "46354")                  # 28 November 2026
        self.assertEqual(b.number_format("Inputs", "E12"), "d mmm yyyy")
        self.assertEqual(b.value("Inputs", "E13"), "46354.75")
        self.assertEqual(b.number_format("Inputs", "E13"), "yyyy-mm-dd h:mm:ss")
        self.assertEqual(b.cell("Inputs", "E14").get("t"), "e")
        self.assertEqual(b.value("Inputs", "E14"), "#N/A")
        self.assertEqual(b.value("Inputs", "E15"), "Q&A <b> \"quoted\" 'single' é中")
        self.assertEqual(b.value("Inputs", "E16"), "  padded  ")
        self.assertIn(b'<t xml:space="preserve">  padded  </t>', b.parts["xl/sharedStrings.xml"])
        self.assertEqual(b.value("Inputs", "E17"), "bell and nul removed")
        self.assertEqual(b.value("Inputs", "E18"), "keep _x005F_x0041_ literal")   # Excel shows _x0041_
        self.assertEqual(b.value("Inputs", "E19"), "two\nlines")
        self.assertEqual(b.value("Inputs", "B44"), "Merged")

    def test_formulas_and_cached_values(self):
        b = self.book
        self.assertEqual(b.formula("Inputs", "E6"), "E4*(1+E5)")
        self.assertEqual(b.value("Inputs", "E6"), "699372.6")
        self.assertIsNone(b.cell("Inputs", "E6").get("t"))
        self.assertEqual(b.formula("Inputs", "E7"), 'IF(E6>E4,"OK","ERROR")')
        self.assertEqual((b.cell("Inputs", "E7").get("t"), b.value("Inputs", "E7")), ("str", "OK"))
        self.assertEqual((b.cell("Inputs", "E8").get("t"), b.value("Inputs", "E8")), ("b", "1"))
        self.assertEqual((b.cell("Inputs", "E9").get("t"), b.value("Inputs", "E9")), ("e", "#N/A"))
        self.assertIsNone(b.cell("Inputs", "E10").find(M + "v"))           # no cached value given
        self.assertEqual(b.formula("Inputs", "E10"), '_xlfn.IFNA(E9,0)&" IFNA(x) & <tag>"')
        self.assertIn(b"&amp; &lt;tag&gt;", b.parts["xl/worksheets/sheet2.xml"])
        self.assertEqual(b.formula("Model's view", "A1"), "Inputs!E4")
        calc = child(b.workbook, "calcPr")
        self.assertEqual(calc.get("fullCalcOnLoad"), "1")
        self.assertEqual(calc.get("iterate"), "0")

    def test_new_value_clears_cached_value_and_prefixes_once(self):
        wb = Workbook()
        c = wb.active["A1"]
        c.value = "=1+1"
        c.cached_value = 2
        c.value = "=2+2"
        self.assertIsNone(c.cached_value)
        self.assertEqual(xlsx._formula("=_xlfn.IFNA(A1,0)+xlookup(A1,B:B,C:C)+STDEV.S(A1:A3)+\"ifna(\""),
                         '_xlfn.IFNA(A1,0)+_xlfn.XLOOKUP(A1,B:B,C:C)+_xlfn.STDEV.S(A1:A3)+"ifna("')
        self.assertEqual(xlsx._formula("='IFNA(sheet'!A1+MY.IFNA(1)"), "'IFNA(sheet'!A1+MY.IFNA(1)")

    def test_styles_round_trip(self):
        b = self.book
        f = b.font("Inputs", "B1")
        self.assertIsNotNone(child(f, "b"))
        self.assertEqual(child(f, "sz").get("val"), "14")
        self.assertEqual(child(f, "name").get("val"), "Arial")
        f = b.font("Inputs", "E4")
        self.assertEqual(child(f, "color").get("rgb"), "FF0000FF")
        self.assertEqual(b.number_format("Inputs", "E4"), F_M)
        fill = b.fill("Inputs", "E24").find(M + "patternFill")
        self.assertEqual(fill.get("patternType"), "solid")
        self.assertEqual(fill.find(M + "fgColor").get("rgb"), "FFFFF2CC")
        border = b.border("Inputs", "E24")
        for edge in ("left", "right", "top", "bottom"):
            self.assertEqual(border.find(M + edge).get("style"), "medium")
        border = b.border("Inputs", "F40")
        self.assertEqual(border.find(M + "top").get("style"), "thin")
        self.assertEqual(border.find(M + "bottom").get("style"), "double")
        self.assertIsNone(border.find(M + "left").get("style"))
        xf = b.xf("Inputs", "B41")
        self.assertEqual(xf.get("applyAlignment"), "1")
        al = xf.find(M + "alignment")
        self.assertEqual((al.get("horizontal"), al.get("vertical"), al.get("wrapText"), al.get("indent")),
                         ("left", "top", "1", "1"))
        self.assertEqual(b.xf("Inputs", "B42").find(M + "alignment").get("horizontal"), "centerContinuous")
        self.assertEqual(child(b.font("Cover", "B2"), "u").get("val"), "single")
        normal = b.styles.find(M + "cellStyleXfs")[0]
        self.assertEqual(child(b.styles.find(M + "fonts")[int(normal.get("fontId"))], "name").get("val"), "Arial")

    def test_styles_are_deduplicated_and_frozen(self):
        wb = Workbook()
        ws = wb.active
        for r in range(1, 201):
            c = ws.cell(r, 1, r)
            c.font = Font(name="Arial", size=10, color=BLUE)
            c.alignment = Alignment(horizontal="right", vertical="bottom")
            c.number_format = F_PCT
        book = Book(wb.to_bytes())
        self.assertEqual(len(book.styles.find(M + "fonts")), 2)          # the default and one Arial
        self.assertEqual(len(book.styles.find(M + "cellXfs")), 2)
        self.assertEqual(len(list(book.styles.iter(M + "numFmt"))), 1)
        with self.assertRaises(AttributeError):
            ws["A1"].font.bold = True
        bold = ws["A1"].font.copy(bold=True)
        self.assertTrue(bold.bold and not ws["A1"].font.bold)
        loose = Font(name="Arial")
        ws["B1"].font = loose
        loose.size = 20                                              # changing it later leaves the cell alone
        self.assertIsNone(ws["B1"].font.size)
        self.assertEqual(xlsx._StyleTable(wb).numfmt_id("0.00%"), 10)
        self.assertEqual(xlsx._StyleTable(wb).numfmt_id("@"), 49)
        self.assertEqual(xlsx._StyleTable(wb).numfmt_id("mm-dd-yy"), 164)  # locale-dependent built-ins written out

    def test_data_validation(self):
        dvs = list(self.book.sheets["Inputs"].iter(M + "dataValidation"))
        self.assertEqual(len(dvs), 2)
        lst, quiet = dvs
        self.assertEqual(lst.get("type"), "list")
        self.assertEqual(lst.get("sqref"), "E24 E25")
        self.assertEqual(lst.get("showErrorMessage"), "1")            # refuses entries not on the list
        self.assertIsNone(lst.get("allowBlank"))
        self.assertIsNone(lst.get("showInputMessage"))
        self.assertEqual(lst.find(M + "formula1").text, '"Pessimistic,Base,Optimistic"')
        self.assertEqual((quiet.get("type"), quiet.get("operator"), quiet.get("sqref")), ("whole", "between", "F24:F26"))
        self.assertIsNone(quiet.get("showErrorMessage"))
        self.assertEqual(quiet.get("showInputMessage"), "1")
        self.assertEqual(quiet.find(M + "formula2").text, "10")
        wb = Workbook()
        dv = DataValidation(type="list", formula1='"%s"' % ",".join(["option"] * 40))
        wb.active.add_data_validation(dv)
        dv.add("A1")
        with self.assertRaises(ValueError):
            wb.to_bytes()

    def test_conditional_formatting(self):
        cfs = list(self.book.sheets["Inputs"].iter(M + "conditionalFormatting"))
        self.assertEqual([c.get("sqref") for c in cfs], ["I30:I32"])
        rules = list(cfs[0])
        self.assertEqual([(r.get("type"), r.get("operator"), r.get("priority"), r.find(M + "formula").text)
                          for r in rules], [("cellIs", "equal", "1", '"OK"'), ("cellIs", "equal", "2", '"ERROR"')])
        dxfs = self.book.styles.find(M + "dxfs")
        self.assertEqual(len(dxfs), 2)                                    # the Cover rule reuses OK_DXF
        cover_rule = next(self.book.sheets["Cover"].iter(M + "cfRule"))
        self.assertEqual((cover_rule.get("dxfId"), cover_rule.get("priority")), ("0", "1"))
        ok = dxfs[int(rules[0].get("dxfId"))]
        self.assertEqual(ok.find(M + "font").find(M + "color").get("rgb"), "FF006100")
        fill = ok.find(M + "fill").find(M + "patternFill")
        self.assertEqual(fill.find(M + "bgColor").get("rgb"), "FFC6EFCE")
        self.assertIsNone(fill.find(M + "fgColor"))

    def test_hyperlinks(self):
        links = {h.get("ref"): h for h in self.book.sheets["Cover"].iter(M + "hyperlink")}
        self.assertEqual(links["B2"].get("location"), "'Inputs'!A1")
        self.assertEqual(links["B2"].get("display"), "Inputs")
        self.assertIsNone(links["B2"].get(R + "id"))
        self.assertEqual(links["B4"].get("location"), "'Model''s view'!A1")
        rid = links["B3"].get(R + "id")
        rels = self.book.xml["xl/worksheets/_rels/sheet1.xml.rels"]
        rel = [r for r in rels if r.get("Id") == rid][0]
        self.assertEqual((rel.get("Target"), rel.get("TargetMode")), ("https://www.sec.gov/edgar?a=1&b=2", "External"))
        self.assertEqual(self.book.value("Cover", "B3"), "https://www.sec.gov/edgar?a=1&b=2")

    def test_views_widths_heights_and_merges(self):
        ws = self.book.sheets["Inputs"]
        view = ws.find(M + "sheetViews").find(M + "sheetView")
        self.assertEqual((view.get("showGridLines"), view.get("zoomScale"), view.get("tabSelected")), ("0", "85", None))
        pane = view.find(M + "pane")
        self.assertEqual((pane.get("xSplit"), pane.get("ySplit"), pane.get("topLeftCell"), pane.get("activePane"),
                          pane.get("state")), ("5", "7", "F8", "bottomRight", "frozen"))
        self.assertEqual([s.get("pane") for s in view.findall(M + "selection")], ["topRight", "bottomLeft", "bottomRight"])
        cover_view = self.book.sheets["Cover"].find(M + "sheetViews").find(M + "sheetView")
        self.assertEqual(cover_view.get("tabSelected"), "1")
        self.assertEqual(cover_view.find(M + "pane").get("ySplit"), "5")
        self.assertEqual(child(ws, "sheetPr").find(M + "tabColor").get("rgb"), "FFFFC000")
        cols = {c.get("min"): c.get("width") for c in ws.find(M + "cols")}
        self.assertEqual(cols, {"1": "2", "2": "42", "3": "9", "4": "8", "5": "12", "6": "11"})
        rows = {r.get("r"): (r.get("ht"), r.get("customHeight")) for r in ws.find(M + "sheetData")}
        self.assertEqual(rows["1"], ("20", "1"))
        self.assertEqual(rows["24"], ("39", "1"))
        self.assertEqual([m.get("ref") for m in ws.iter(M + "mergeCell")], ["B44:D44"])
        self.assertEqual(ws.find(M + "dimension").get("ref"), "B1:I44")

    def test_print_settings_breaks_and_names(self):
        ws = self.book.sheets["Inputs"]
        self.assertEqual(child(ws, "sheetPr").find(M + "pageSetUpPr").get("fitToPage"), "1")
        ps = child(ws, "pageSetup")
        self.assertEqual((ps.get("orientation"), ps.get("paperSize"), ps.get("fitToWidth"), ps.get("fitToHeight")),
                         ("landscape", "1", "1", "0"))
        pm = child(ws, "pageMargins")
        self.assertEqual([pm.get(k) for k in ("left", "right", "top", "bottom", "header", "footer")],
                         ["0.5", "0.5", "0.75", "0.75", "0.5", "0.5"])
        po = child(ws, "printOptions")
        self.assertEqual((po.get("gridLines"), po.get("horizontalCentered")), ("0", "1"))
        hf = child(ws, "headerFooter")
        self.assertEqual(hf.find(M + "oddHeader").text, "&LWalmart Inc. (WMT)&R&A")
        self.assertEqual(hf.find(M + "oddFooter").text, "&L&F&CPage &P of &N")
        rb = child(ws, "rowBreaks")
        self.assertEqual((rb.get("count"), rb.get("manualBreakCount")), ("2", "2"))
        self.assertEqual([(b.get("id"), b.get("max"), b.get("man")) for b in rb], [("12", "16383", "1"), ("28", "16383", "1")])
        cb = child(self.book.sheets["Model's view"], "colBreaks")
        self.assertEqual([(b.get("id"), b.get("max")) for b in cb], [("3", "1048575")])
        names = [(d.get("name"), d.get("localSheetId"), d.text) for d in self.book.workbook.iter(M + "definedName")]
        self.assertEqual(names, [("Growth", None, "Inputs!$E$5"),
                                 ("_xlnm.Print_Titles", "1", "'Inputs'!$1:$7"),
                                 ("_xlnm.Print_Area", "1", "'Inputs'!$B$1:$R$44"),
                                 ("Local", "2", "'Model''s view'!$A$1")])
        self.assertEqual(child(child(self.book.workbook, "bookViews"), "workbookView").get("activeTab"), "0")

    def test_document_properties(self):
        core = self.book.parts["docProps/core.xml"].decode()
        self.assertIn("<dc:title>Test model</dc:title>", core)
        self.assertIn("<dc:creator>IntrinsicValue</dc:creator>", core)
        self.assertNotIn("dcterms:created", core)                         # no clock time in the file
        wb = sample_workbook()
        wb.properties.created = dt.datetime(2026, 11, 28, 12, 0)
        self.assertIn(b'<dcterms:created xsi:type="dcterms:W3CDTF">2026-11-28T12:00:00Z</dcterms:created>',
                      Book(wb.to_bytes()).parts["docProps/core.xml"])

    def test_deterministic_bytes(self):
        first, second = sample_workbook().to_bytes(), sample_workbook().to_bytes()
        self.assertEqual(hashlib.sha256(first).hexdigest(), hashlib.sha256(second).hexdigest())
        for info in zipfile.ZipFile(io.BytesIO(first)).infolist():
            self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "model.xlsx")
            sample_workbook().save(path)
            with open(path, "rb") as f:
                self.assertEqual(f.read(), first)
            buf = io.BytesIO()
            sample_workbook().save(buf)
            self.assertEqual(buf.getvalue(), first)
            self.assertEqual(os.listdir(tmp), ["model.xlsx"])

    def test_references(self):
        self.assertEqual([get_column_letter(n) for n in (1, 26, 27, 52, 703, 16384)],
                         ["A", "Z", "AA", "AZ", "AAA", "XFD"])
        for n in (1, 26, 27, 702, 703, 16384):
            self.assertEqual(column_index_from_string(get_column_letter(n)), n)
        self.assertEqual(xlsx.coordinate_to_tuple("$U$266"), (266, 21))
        self.assertEqual(xlsx.range_boundaries("B1:U266"), (2, 1, 21, 266))
        for bad in (0, 16385, "A"):
            with self.assertRaises(ValueError):
                get_column_letter(bad)
        with self.assertRaises(ValueError):
            column_index_from_string("XFE")

    def test_refuses_what_excel_cannot_open(self):
        wb = Workbook()
        ws = wb.active
        for title in ("a" * 32, "Bad/Name", "'quoted'", ""):
            with self.assertRaises(ValueError):
                wb.create_sheet(title)
        with self.assertRaises(ValueError):
            wb.create_sheet("sheet")                                      # same name as "Sheet"
        for value in (float("nan"), float("inf"), "x" * 32768, "=" + "A" * 8193,
                      dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc), dt.date(1899, 12, 31)):
            with self.assertRaises(ValueError):
                ws["A1"] = value
        with self.assertRaises(TypeError):
            ws["A1"] = object()
        with self.assertRaises(ValueError):
            ws.cell(0, 1)
        with self.assertRaises(ValueError):
            ws.cell(1, 16385)
        with self.assertRaises(ValueError):
            Font(color="blue")
        with self.assertRaises(ValueError):
            Alignment(horizontal="middle")
        with self.assertRaises(ValueError):
            Side(style="heavy")
        ws.merge_cells("A1:B2")
        with self.assertRaises(ValueError):
            ws.merge_cells("B2:C3")
        with self.assertRaises(ValueError):
            ws.row_breaks.append(Break(id=0))
        with self.assertRaises(ValueError):
            ws.print_title_rows = "rows 1 to 5"
        with self.assertRaises(ValueError):
            DefinedName("A1", attr_text="Sheet!$A$1")
        with self.assertRaises(ValueError):
            DataValidation(type="list", errorTitle="t" * 33)
        ws.sheet_state = "hidden"
        with self.assertRaises(ValueError):
            wb.to_bytes()                                                 # the active sheet is hidden

    def test_leap_day_that_never_was(self):
        self.assertEqual(xlsx._serial(dt.date(1900, 1, 1)), 1)
        self.assertEqual(xlsx._serial(dt.date(1900, 2, 28)), 59)
        self.assertEqual(xlsx._serial(dt.date(1900, 3, 1)), 61)
        self.assertEqual(xlsx._serial(dt.time(12, 0)), 0.5)

    def test_runs_unchanged_under_openpyxl_import_paths(self):
        """A builder written against openpyxl runs after install_as_openpyxl(), with openpyxl absent."""
        script = r'''
import sys
sys.path.insert(0, sys.argv[1])
import investmentideas.xlsx as _xlsx; _xlsx.install_as_openpyxl()
from openpyxl import Workbook
from openpyxl.formatting.rule import Rule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.differential import DifferentialStyle
from openpyxl.utils import get_column_letter as CL
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.page import PageMargins
from openpyxl.worksheet.pagebreak import Break
from openpyxl.worksheet.properties import PageSetupProperties
import openpyxl
assert openpyxl.__version__ == "investmentideas.xlsx"
wb = Workbook()
wb.remove(wb.active)
ws = wb.create_sheet("Checks")
wb._named_styles["Normal"].font = Font(name="Arial", size=10)
c = ws[CL(2) + "1"]
c.value = "=IF(1>0,\"OK\",\"ERROR\")"
c.border = Border(top=Side(style="thin"), bottom=c.border.bottom)
ws.cell(2, 2).fill = PatternFill("solid", start_color="D9E1F2", end_color="D9E1F2")
ws.cell(2, 2).hyperlink = Hyperlink(ref="B2", location="'Checks'!A1", display="Checks")
ws.conditional_formatting.add("B1", Rule(type="cellIs", operator="equal", formula=['"OK"'],
    dxf=DifferentialStyle(font=Font(color="006100"), fill=PatternFill(bgColor="C6EFCE", fill_type="solid"))))
dv = DataValidation(type="list", formula1='"a,b"', allow_blank=False); ws.add_data_validation(dv); dv.add("C1")
ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
ws.page_margins = PageMargins(left=0.5, right=0.5, top=0.75, bottom=0.75)
ws.row_breaks.append(Break(id=1))
ws.column_dimensions["B"].width = (ws.column_dimensions["Z"].width or 8.43) + 30
for row in ws.iter_rows():
    for cell in row:
        cell.alignment.wrap_text
wb.calculation.fullCalcOnLoad = True
wb.save(sys.argv[2])
'''
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "shim.xlsx")
            done = subprocess.run([sys.executable, "-s", "-c", script, str(ROOT), out], capture_output=True,
                                  text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr)
            with open(out, "rb") as f:
                book = Book(f.read())
        self.assertIn(b"IntrinsicValue", book.parts["docProps/app.xml"])
        self.assertEqual(book.formula("Checks", "B1"), 'IF(1>0,"OK","ERROR")')
        self.assertEqual(child(book.sheets["Checks"], "cols")[0].get("width"), "38.43")


@unittest.skipUnless(importlib.util.find_spec("openpyxl"), "openpyxl is not installed")
class OpenpyxlReadsItBackTest(unittest.TestCase):
    def test_openpyxl_reads_values_styles_and_settings(self):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(sample_workbook().to_bytes()))
        values = openpyxl.load_workbook(io.BytesIO(sample_workbook().to_bytes()), data_only=True)
        self.assertEqual(wb.sheetnames, ["Cover", "Inputs", "Model's view"])
        ws = wb["Inputs"]
        self.assertEqual(ws["E5"].value, 2.6999999999999997)
        self.assertEqual(ws["E6"].value, "=E4*(1+E5)")
        self.assertEqual(values["Inputs"]["E6"].value, 699372.6)
        self.assertEqual(values["Inputs"]["E7"].value, "OK")
        self.assertEqual(ws["E12"].value, dt.datetime(2026, 11, 28))
        self.assertEqual(ws["E15"].value, "Q&A <b> \"quoted\" 'single' é中")
        self.assertEqual(ws["E16"].value, "  padded  ")
        self.assertEqual(ws["E4"].number_format, F_M)
        self.assertEqual((ws["B1"].font.name, ws["B1"].font.size, ws["B1"].font.bold), ("Arial", 14, True))
        self.assertEqual(ws["E4"].font.color.rgb, "FF0000FF")
        self.assertEqual(ws["E24"].fill.fgColor.rgb, "FFFFF2CC")
        self.assertEqual(ws["F40"].border.bottom.style, "double")
        self.assertEqual((ws["B41"].alignment.wrap_text, ws["B41"].alignment.indent), (True, 1))
        self.assertEqual(ws.column_dimensions["B"].width, 42)
        self.assertEqual(ws.row_dimensions[24].height, 39)
        self.assertEqual([str(m) for m in ws.merged_cells.ranges], ["B44:D44"])
        self.assertEqual(ws.freeze_panes, "F8")
        self.assertFalse(ws.sheet_view.showGridLines)
        self.assertEqual(ws.sheet_view.zoomScale, 85)
        dvs = ws.data_validations.dataValidation
        self.assertEqual((dvs[0].type, str(dvs[0].sqref), dvs[0].showErrorMessage), ("list", "E24 E25", True))
        rules = [r for cf in ws.conditional_formatting for r in cf.rules]
        self.assertEqual([r.formula for r in rules], [['"OK"'], ['"ERROR"']])
        self.assertEqual(wb["Cover"]["B2"].hyperlink.location, "'Inputs'!A1")
        self.assertEqual(wb["Cover"]["B3"].hyperlink.target, "https://www.sec.gov/edgar?a=1&b=2")
        self.assertEqual(ws.print_title_rows, "$1:$7")
        self.assertIn("$B$1:$R$44", ws.print_area)
        self.assertEqual((ws.page_setup.orientation, ws.page_setup.fitToHeight), ("landscape", 0))
        self.assertEqual([b.id for b in ws.row_breaks.brk], [12, 28])
        self.assertEqual(ws.oddFooter.center.text, "Page &P of &N")
        self.assertTrue(wb.calculation.fullCalcOnLoad)
        self.assertEqual(wb.defined_names["Growth"].attr_text, "Inputs!$E$5")


def _soffice():
    found = shutil.which("soffice")
    mac = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
    return found or (mac if os.path.exists(mac) else None)


@unittest.skipUnless(_soffice(), "LibreOffice (soffice) is not installed")
class LibreOfficeRecalculatesTest(unittest.TestCase):
    def test_formulas_evaluate_in_libreoffice(self):
        wb = Workbook()
        ws = wb.active
        ws.title = "Calc"
        other = wb.create_sheet("Other sheet")
        other["A1"] = 40
        ws["A1"], ws["A2"], ws["A3"] = 1.5, 2.5, dt.date(2026, 11, 28)
        ws["B1"] = "=A1*2"
        ws["B2"] = "=SUM(A1:A2)"
        ws["B3"] = '=IF(B2>3,"OK","ERROR")'
        ws["B4"] = "=IFNA(NA(),5)"
        ws["B5"] = "=YEAR(A3)"
        ws["B6"] = "='Other sheet'!A1+1"
        ws["B7"] = '=A1&" & <ok>"'
        ws["B8"] = "=SUMPRODUCT(--ISERROR(A1:A3))"
        ws["B9"] = "=1/0"
        # No cached values: LibreOffice computes a formula that has none. (It keeps one it is given,
        # whatever fullCalcOnLoad says; Excel recalculates.)
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "in", "calc.xlsx")
            os.makedirs(os.path.dirname(src))
            wb.save(src)
            outdir = os.path.join(tmp, "out")
            profile = Path(tmp, "profile").as_uri()
            done = subprocess.run([_soffice(), "-env:UserInstallation=" + profile, "--headless", "--convert-to",
                                   "xlsx", "--outdir", outdir, src], capture_output=True, text=True, timeout=180)
            path = os.path.join(outdir, "calc.xlsx")
            self.assertTrue(os.path.exists(path), done.stderr + done.stdout)
            with open(path, "rb") as f:
                book = Book(f.read())
        got = {ref: book.value("Calc", ref) for ref in ("B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "B9")}
        self.assertEqual(float(got["B1"]), 3.0)
        self.assertEqual(float(got["B2"]), 4.0)
        self.assertEqual(got["B3"], "OK")
        self.assertEqual(float(got["B4"]), 5.0)
        self.assertEqual(float(got["B5"]), 2026.0)
        self.assertEqual(float(got["B6"]), 41.0)
        self.assertEqual(got["B7"], "1.5 & <ok>")
        self.assertEqual(float(got["B8"]), 0.0)
        self.assertEqual(got["B9"], "#DIV/0!")


if __name__ == "__main__":
    unittest.main()

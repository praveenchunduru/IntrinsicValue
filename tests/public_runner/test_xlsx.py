"""investmentideas.xlsx, the standard-library .xlsx writer.

Every test here reads the raw file the writer produces, with zipfile and xml.etree, and needs
nothing outside the standard library. Three checks run on every workbook the tests build:

* schema_problems: each SpreadsheetML part against the ISO/IEC 29500-4 transitional schema, as
  fixtures/sml_subset.json records it (the order and number of every element's children, and the
  type of every attribute);
* package_problems: the package (content types and relationship types per part, ids, reachability)
  and the Excel rules a schema cannot express (counts, index ranges, ordering of rows and cells,
  limits, panes, prefixes on newer functions), ported from the independent review's excel_rules.py.

Three optional tests go further: one reads the file with openpyxl when it is importable, one
recalculates it with LibreOffice when soffice is installed, and one validates every part with
xmllint against the published schemas when INVESTMENTIDEAS_OOXML_SCHEMAS names a folder holding
them; each is skipped cleanly otherwise.
"""
import datetime as dt
import enum
import fractions
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from decimal import Decimal
from pathlib import Path

from investmentideas import xlsx
from investmentideas.xlsx import (Alignment, Border, Break, CellIsRule, Color, DataValidation, DefinedName,
                                  DifferentialStyle, Font, FormulaRule, Hyperlink, Outline, PageMargins,
                                  PageSetupProperties, PatternFill, Rule, Selection, Side, Workbook,
                                  column_index_from_string, escape_header_footer, get_column_letter)

M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PR = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
EP = "{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}"
VT = "{http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes}"
XMLNS = "{http://www.w3.org/XML/1998/namespace}"
ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures"

# CT_Worksheet: the children of <worksheet> must appear in this order.
SHEET_ORDER = ["sheetPr", "dimension", "sheetViews", "sheetFormatPr", "cols", "sheetData", "sheetCalcPr",
               "sheetProtection", "protectedRanges", "scenarios", "autoFilter", "sortState", "dataConsolidate",
               "customSheetViews", "mergeCells", "phoneticPr", "conditionalFormatting", "dataValidations",
               "hyperlinks", "printOptions", "pageMargins", "pageSetup", "headerFooter", "rowBreaks", "colBreaks",
               "customProperties", "cellWatches", "ignoredErrors", "smartTags", "drawing", "legacyDrawing",
               "legacyDrawingHF", "picture", "oleObjects", "controls", "webPublishItems", "tableParts", "extLst"]
STYLE_ORDER = ["numFmts", "fonts", "fills", "borders", "cellStyleXfs", "cellXfs", "cellStyles", "dxfs",
               "tableStyles", "colors", "extLst"]
# The order Excel itself writes a font's children in (CT_Font is a choice, so the schema allows any).
FONT_ORDER = ["b", "i", "strike", "condense", "extend", "outline", "shadow", "u", "vertAlign", "sz", "color",
              "name", "family", "charset", "scheme"]

# The oracle for future functions is not a copy of the module's list. It is XlsxWriter 3.2.9's copy of
# Microsoft's future-function table ([MS-XLSX] 2.2.2), taken from its Worksheet._prepare_formula into
# fixtures/future_functions_xlsxwriter.json (XlsxWriterCopyTest checks the copy against an installed
# XlsxWriter), and the functions XlsxWriter's copy leaves out, each named on Microsoft's own function
# pages: ENCODEURL (Excel 2013) and the Excel 365 functions released after that copy.
XLSXWRITER_FUTURE = json.loads((FIXTURES / "future_functions_xlsxwriter.json").read_text(encoding="utf-8"))["functions"]
LATER_FUTURE = dict.fromkeys("""
ENCODEURL COPILOT DETECTLANGUAGE FIELDVALUE GROUPBY PERCENTOF PIVOTBY REGEXEXTRACT REGEXREPLACE REGEXTEST
STOCKHISTORY TRANSLATE TRIMRANGE
""".split(), "_xlfn.")
FUTURE_ORACLE = dict(XLSXWRITER_FUTURE, **LATER_FUTURE)
# The same names by release, for the tests that walk them; test_the_module_list_is_microsofts_list holds
# these lists to the oracle above.
MS_FUTURE_2010_2019 = """
ACOT ACOTH AGGREGATE ARABIC BASE BETA.DIST BETA.INV BINOM.DIST BINOM.DIST.RANGE BINOM.INV BITAND BITLSHIFT
BITOR BITRSHIFT BITXOR CEILING.MATH CEILING.PRECISE CHISQ.DIST CHISQ.DIST.RT CHISQ.INV CHISQ.INV.RT CHISQ.TEST
COMBINA CONCAT CONFIDENCE.NORM CONFIDENCE.T COT COTH COVARIANCE.P COVARIANCE.S CSC CSCH DAYS DECIMAL ENCODEURL
ERF.PRECISE ERFC.PRECISE EXPON.DIST F.DIST F.DIST.RT F.INV F.INV.RT F.TEST FILTERXML FLOOR.MATH FLOOR.PRECISE
FORECAST.ETS FORECAST.ETS.CONFINT FORECAST.ETS.SEASONALITY FORECAST.ETS.STAT FORECAST.LINEAR FORMULATEXT GAMMA
GAMMA.DIST GAMMA.INV GAMMALN.PRECISE GAUSS HYPGEOM.DIST IFNA IFS IMCOSH IMCOT IMCSC IMCSCH IMSEC IMSECH IMSINH
IMTAN ISFORMULA ISOWEEKNUM LOGNORM.DIST LOGNORM.INV MAXIFS MINIFS MODE.MULT MODE.SNGL MUNIT NEGBINOM.DIST
NORM.DIST NORM.INV NORM.S.DIST NORM.S.INV NUMBERVALUE PDURATION PERCENTILE.EXC PERCENTILE.INC PERCENTRANK.EXC
PERCENTRANK.INC PERMUTATIONA PHI POISSON.DIST QUARTILE.EXC QUARTILE.INC QUERYSTRING RANK.AVG RANK.EQ RRI SEC
SECH SHEET SHEETS SKEW.P STDEV.P STDEV.S SWITCH T.DIST T.DIST.2T T.DIST.RT T.INV T.INV.2T T.TEST TEXTJOIN
UNICHAR UNICODE VAR.P VAR.S WEBSERVICE WEIBULL.DIST XOR Z.TEST
""".split()
MS_FUTURE_365 = """
ANCHORARRAY ARRAYTOTEXT BYCOL BYROW CHOOSECOLS CHOOSEROWS DROP EXPAND HSTACK IMAGE ISOMITTED LAMBDA LET
MAKEARRAY MAP RANDARRAY REDUCE SCAN SEQUENCE SINGLE SORTBY TAKE TEXTAFTER TEXTBEFORE TEXTSPLIT TOCOL TOROW
UNIQUE VALUETOTEXT VSTACK WRAPCOLS WRAPROWS XLOOKUP XMATCH
COPILOT DETECTLANGUAGE FIELDVALUE GROUPBY PERCENTOF PIVOTBY REGEXEXTRACT REGEXREPLACE REGEXTEST STOCKHISTORY
TRANSLATE TRIMRANGE
""".split()
MS_XLWS = ["FILTER", "SORT"]
MS_SPILLING = """
ANCHORARRAY BYCOL BYROW CHOOSECOLS CHOOSEROWS DROP EXPAND FILTER GROUPBY HSTACK MAKEARRAY MAP PIVOTBY
RANDARRAY SCAN SEQUENCE SORT SORTBY STOCKHISTORY TAKE TEXTSPLIT TOCOL TOROW TRIMRANGE UNIQUE VSTACK WRAPCOLS
WRAPROWS
""".split()
# In the original function list, so stored with no prefix (NETWORKDAYS.INTL, WORKDAY.INTL and ISO.CEILING
# were added to it during the ISO standardisation; the rest are Excel 2007 functions).
NOT_FUTURE = """
NETWORKDAYS.INTL WORKDAY.INTL ISO.CEILING SUM IF IFERROR VLOOKUP INDEX MATCH SUMIFS COUNTIFS AVERAGEIFS
CONCATENATE STDEV PERCENTILE RANK CEILING FLOOR FORECAST NETWORKDAYS WORKDAY DAYS360 NPV XNPV IRR XIRR
""".split()
ALL_FUTURE = set(FUTURE_ORACLE)
# Built-in number formats, from ECMA-376 Part 1, 18.8.30 (numFmt): the ones whose display is the same in
# every locale. Any other code must be written out as a custom format (id 164 and up).
ECMA_BUILTIN_FORMATS = {0: "General", 1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 9: "0%", 10: "0.00%",
                        11: "0.00E+00", 12: "# ?/?", 13: "# ??/??", 49: "@"}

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


class Level(enum.IntEnum):
    LOW = 1
    HIGH = -2


class Flags(enum.IntFlag):
    A = 4


class Ratio(float, enum.Enum):
    HALF = 0.5


class Kind(str, enum.Enum):
    BASE = "Base case"


class Shown(int):
    """An int subclass whose str() is not its value, as IntEnum's is on Python 3.9 and 3.10."""

    def __str__(self):
        return "Shown(%d)" % int(self)


def feature_workbook():
    """Every option the module offers, set at least once, for the whole-file checks."""
    wb = Workbook()
    cover = wb.active
    cover.title = "Cover"
    view, values, styles, hidden, very = (wb.create_sheet(n) for n in ("Model's view", "Values", "Styles",
                                                                          "Hidden", "Very hidden"))
    hidden.sheet_state = "hidden"
    very.sheet_state = "veryHidden"
    hidden["A1"], very["A1"] = "hidden", "very hidden"
    for r in range(2, 6):
        hidden.cell(r, 1, "repeated")                     # one shared string, four references

    # Cover: several external links, a tooltip, an internal link, and validations on the same sheet.
    cover["A1"], cover["A2"], cover["A3"] = "Pessimistic", "Base", "Optimistic"
    cover["B1"].hyperlink = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0000104169"
    cover["B2"].hyperlink = "https://example.com/données/a b?q=é"
    cover["B3"].hyperlink = Hyperlink(ref="B3", target="https://example.com/x", tooltip="Opens <x> & more",
                                      display="Example")
    cover["B4"].hyperlink = Hyperlink(ref="B4", location="'Model''s view'!A1", display="Model")
    pick = DataValidation(type="list", formula1="=$A$1:$A$3", promptTitle="Scenario",
                          prompt="Pick one\nof three", errorTitle="Not on the list", error="Choose from A1:A3",
                          errorStyle="warning")
    cover.add_data_validation(pick)
    pick.add("C1")
    for kind, op, f1, f2, where in (("decimal", "greaterThan", "0", None, "C2"),
                                    ("date", "between", "DATE(2020,1,1)", "DATE(2030,12,31)", "C3"),
                                    ("textLength", "lessThanOrEqual", "40", None, "C4"),
                                    ("custom", None, "ISNUMBER(C5)", None, "C5"),
                                    ("time", "notBetween", "0.25", "0.75", "C6")):
        dv = DataValidation(type=kind, operator=op, formula1=f1, formula2=f2, allow_blank=True)
        cover.add_data_validation(dv)
        dv.add(where)
    cover["D1"].set_text("= 15% of sales, per the 10-K")
    cover["D2"].set_text("#N/A")
    cover.cell(3, 4, "==A1", data_type="s")
    cover["D4"] = "+5%"
    cover["D4"].quotePrefix = True
    cover["D5"] = Kind.BASE
    cover.freeze_panes = "B2"
    cover.freeze_panes = "C3"                     # set twice: the view must still be valid
    cover.sheet_view.selection[-1].activeCell = "C3"
    cover.sheet_view.selection[-1].sqref = "C3"

    # Model's view: printing on a sheet whose name needs quotes.
    view["A1"] = "Header"
    view["H40"] = 1
    view.print_area = "A1:H40"
    view.print_title_rows = "1:2"
    view.print_title_cols = "A:B"
    view.oddHeader.left.text = escape_header_footer("AT&T Inc.")
    view.oddHeader.left.font, view.oddHeader.left.size, view.oddHeader.left.color = "Arial,Bold", 12, "1F4E78"
    view.oddHeader.right.text = "&D &T"
    view.oddFooter.center.text = "Page &P of &N"
    view.evenHeader.center.text = "Even"
    view.evenFooter.center.text = "&P"
    view.firstHeader.center.text = "First"
    view.firstFooter.right.text = "&F"
    view.HeaderFooter.differentOddEven = True
    view.HeaderFooter.differentFirst = True
    view.HeaderFooter.scaleWithDoc = False
    view.HeaderFooter.alignWithMargins = True
    ps = view.page_setup
    ps.orientation, ps.paperSize, ps.scale, ps.firstPageNumber = "portrait", view.PAPERSIZE_A4, 90, 3
    ps.useFirstPageNumber, ps.pageOrder, ps.blackAndWhite, ps.draft = True, "overThenDown", True, False
    ps.cellComments, ps.errors, ps.horizontalDpi, ps.verticalDpi, ps.copies = "atEnd", "blank", 300, 300, 2
    view.print_options.headings = True
    view.print_options.gridLines = True
    view.print_options.gridLinesSet = True
    view.print_options.verticalCentered = True
    view.row_breaks.append(Break(id=20))
    view.col_breaks.append(Break(id=4))
    view.sheet_properties.outlinePr = Outline(summaryBelow=False, summaryRight=False)
    view.sheet_properties.tabColor = Color(theme=5, tint=0.4)
    view.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True, autoPageBreaks=False)
    view.freeze_panes = "A3"
    view.freeze_panes = None                      # cleared: no selection may name a pane
    view.sheet_view.zoomScaleNormal = 90
    view.sheet_view.showZeros = False

    # Values: every kind of value, and formulas of every prefix category.
    rows = [-5, -12345678901234567, 0, 2 ** 53 + 1, Level.LOW, Level.HIGH, Flags.A, Ratio.HALF, Decimal("-1.25"),
            fractions.Fraction(1, 3), 1e-300, -0.0, dt.time(6, 30, 15), dt.datetime(2026, 1, 2, 3, 4, 5, 500000),
            dt.timedelta(days=1, hours=12), dt.date(1900, 2, 28), False, "#DIV/0!", "_x0041_ stays", "=",
            "  edge spaces ", "tab\there"]
    for r, v in enumerate(rows, 1):
        values.cell(r, 1, v)
    formulas = {
        "B1": "=CONCAT(A1,A2)", "B2": "=RRI(10,100,200)", "B3": "=TEXTJOIN(\",\",TRUE,A1:A3)",
        "B4": "=XLOOKUP(A1,A1:A3,A1:A3)", "B5": "=LET(x,A1,y,x*2,x+y)", "B6": "=LAMBDA(n,n*2)(A1)",
        "B7": "=NETWORKDAYS.INTL(A15,A15+10)", "B8": "=SUM(A1:A3)", "B9": "=IFS(A1>0,1,TRUE,0)",
        "B10": "='Model''s view'!H40*2", "B11": "=Values!$A$1+Values!A2", "B12": "=IFNA(1/0,\"none\")",
        "B13": "=SWITCH(A1,1,\"one\",\"other\")", "B14": "=STDEV.S(A1:A4)",
    }
    for ref, f in formulas.items():
        values[ref] = f
    values["B1"].cached_value = "-5-12345678901234567"
    values["B2"].cached_value = 0.07177346253629313
    values["B8"].cached_value = -12345678901234572
    values["B9"].cached_value = True
    values["B12"].cached_value = "#DIV/0!"
    values["B15"] = "=TODAY()"
    values["B15"].cached_value = dt.date(2026, 11, 28)
    values["B16"] = "=NOW()-TODAY()"
    values["B16"].cached_value = dt.timedelta(hours=6)
    # Text that needs escaping or cleaning on each path: cached text, a carriage return, non-characters.
    values["B17"] = '="A & B <x>"'
    values["B17"].cached_value = "A & B <x>\r\n\ufffe"
    values["B18"] = "=A1"
    values["B18"].cached_value = "#SPILL!"
    values["C1"] = "carriage\r\nreturn"
    values["C2"] = "non\ufffe\uffff\ufdd0\U0001fffe\ud800-characters"
    cover["D6"].set_text("0000104169")
    values.row_dimensions.group(3, 5, outline_level=2, hidden=True)
    values.row_dimensions[6].collapsed = True
    values.row_dimensions[6].outline_level = 1
    values.column_dimensions.group("D", "E", outline_level=1)
    values.column_dimensions["F"].hidden = True
    values.column_dimensions["G"].bestFit = True
    values.column_dimensions["G"].width = 14.5
    values.column_dimensions["E"].collapsed = True
    values.merge_cells("D20:E21")
    values["D20"] = "merged"
    values.merge_cells(start_row=1, start_column=10, end_row=1200, end_column=11)   # a tall merge
    values["Z50"].font = Font(bold=True)            # styled, no value: still inside the dimension
    values.sheet_view.selection = [Selection(activeCell="B2", sqref="B2:C4")]

    # Styles: every colour form, border and alignment option, and conditional formats of each kind.
    styles["A1"] = "theme"
    styles["A1"].font = Font(name="Calibri", size=11, color=Color(theme=4, tint=-0.25), vertAlign="superscript",
                             strike=True, u="double", i=True, outline=True, shadow=True, condense=True,
                             extend=True, family=2, charset=0, scheme="minor")
    styles["A2"] = "indexed"
    styles["A2"].fill = PatternFill("lightGrid", fgColor=Color(indexed=22), bgColor=Color(theme=1, tint=0.5))
    styles["A3"] = "diagonal"
    styles["A3"].border = Border(diagonal=Side(style="thin", color="FF0000"), diagonalUp=True, diagonalDown=True,
                                 left=Side(style="hair"), right=Side(style="dotted", color=Color(auto=True)))
    styles["A4"] = "rotated"
    styles["A4"].alignment = Alignment(text_rotation=45, shrink_to_fit=True, vertical="center", readingOrder=1)
    styles["A5"] = "vertical text"
    styles["A5"].alignment = Alignment(textRotation=255, horizontal="distributed", justifyLastLine=True)
    styles["A6"] = 0.25
    styles["A6"].number_format = "0.00%;[Red]-0.00%"
    rich = DifferentialStyle(font=Font(bold=True, color="FF0000"), numFmt="0.0%", fill=PatternFill(
        "solid", bgColor="FFFF00"), alignment=Alignment(horizontal="center"),
        border=Border(top=Side(style="thin"), vertical=Side(style="thin")))
    cf = styles.conditional_formatting
    cf.add("A6:A9", Rule(type="cellIs", operator="between", formula=["0", "1"], dxf=rich, stopIfTrue=True))
    cf.add("A6:A9", CellIsRule(operator=">", formula=["0.5"], font=Font(italic=True)))
    cf.add("A6:A9", FormulaRule(formula=["IFNA(A6,0)>0"], fill=PatternFill("solid", bgColor="DDEBF7")))
    cf.add("A6:A9", Rule(type="containsText", operator="containsText", text="OK", formula=['NOT(ISERROR(SEARCH("OK",A6)))'],
                         dxf=OK_DXF))
    cf.add("A6:A9", Rule(type="top10", rank=2, percent=True, bottom=True, dxf=ERR_DXF))
    cf.add("A6:A9", Rule(type="aboveAverage", aboveAverage=False, equalAverage=True, stdDev=1, dxf=OK_DXF))
    cf.add("A6:A9", Rule(type="duplicateValues", dxf=ERR_DXF))
    cf.add("A6:A9", Rule(type="containsBlanks", formula=["LEN(TRIM(A6))=0"], dxf=OK_DXF))
    cf.add("A6:A9", Rule(type="timePeriod", timePeriod="lastMonth", formula=["AND(MONTH(A6)=1,YEAR(A6)=2026)"],
                         dxf=OK_DXF))
    late = DifferentialStyle(font=Font(color="7030A0"))
    hidden.conditional_formatting.add("A1", Rule(type="expression", formula=["TRUE"], dxf=late))
    cover.conditional_formatting.add("C1", Rule(type="expression", formula=["C1<>\"\""], dxfId=5))

    # Names, properties and calculation settings.
    wb.defined_names["Données"] = DefinedName("Données", attr_text="Values!$A$1", comment="R&D <notes>")
    wb.defined_names["Secret"] = DefinedName("Secret", attr_text='"R&D"', hidden=True)
    wb.defined_names["Double"] = DefinedName("Double", attr_text="LAMBDA(x,x*2)")
    wb.defined_names["Kept"] = DefinedName("Kept", attr_text="SUM(FILTER(Values!$A$1:$A$4,Values!$A$1:$A$4>0))")
    wb.defined_names["Sorted"] = DefinedName("Sorted", attr_text="SORT(Values!$A$1:$A$4)")
    view.defined_names.add(DefinedName("Local", attr_text="'Model''s view'!$A$1"))
    p = wb.properties
    p.title, p.subject, p.creator, p.keywords, p.description = "Features", "Tests", "IntrinsicValue", "a, b", "All"
    p.lastModifiedBy, p.revision, p.category, p.contentStatus = "tests", "2", "Model", "Draft"
    p.identifier, p.language, p.version = "id-1", "en-US", "1.0"
    p.created = p.modified = dt.datetime(2026, 11, 28, 12, 0)
    p.lastPrinted = dt.datetime(2026, 11, 27, 9, 30)
    c = wb.calculation
    c.calcMode, c.iterate, c.iterateCount, c.iterateDelta, c.fullPrecision = "auto", True, 50, 0.0001, True
    c.calcOnSave, c.concurrentCalc, c.forceFullCalc = True, False, True
    wb.active = 0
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
        self.sheets, self.sheet_parts = {}, {}
        for s in self.workbook.find(M + "sheets"):
            target = targets[s.get(R + "id")]
            part = target.lstrip("/") if target.startswith("/") else "xl/" + target
            self.sheets[s.get("name")] = self.xml[part]
            self.sheet_parts[s.get("name")] = part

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

    def rels(self, part):
        folder, name = part.rsplit("/", 1)
        root = self.xml.get("%s/_rels/%s.rels" % (folder, name))
        return {} if root is None else {r.get("Id"): r for r in root}


def child(el, tag):
    return el.find(M + tag)


def local(tag):
    return tag.rsplit("}", 1)[-1]


# ---------------------------------------------------------------- the schema check

SCHEMA = json.loads((FIXTURES / "sml_subset.json").read_text(encoding="utf-8"))
_PATTERNS = {}


def _quantifier(lo, hi):
    if (lo, hi) == (1, 1):
        return ""
    if (lo, hi) == (0, 1):
        return "?"
    if hi is None:
        return "*" if lo == 0 else ("+" if lo == 1 else "{%d,}" % lo)
    return "{%d,%d}" % (lo, hi)


def _pattern(model):
    """A content model as a regular expression over '<tag>' tokens."""
    kind = model[0]
    if kind == "el":
        return "(?:<%s>)%s" % (re.escape(model[1]), _quantifier(model[2], model[3]))
    if kind == "any":
        return "(?:<[^>]+>)%s" % _quantifier(model[1], model[2])
    lo, hi, items = model[1], model[2], model[3]
    if kind in ("choice", "all"):
        # An optional branch inside a repeated choice adds nothing but backtracking: make each branch
        # required and the choice itself optional.
        parts = []
        for item in items:
            if item[0] == "el" and item[2] == 0:
                item = ["el", item[1], 1, item[3]]
                lo = 0
            parts.append(_pattern(item))
        return "(?:%s)%s" % ("|".join(parts), _quantifier(lo, None if kind == "all" else hi))
    return "(?:%s)%s" % ("".join(_pattern(m) for m in items), _quantifier(lo, hi))


def _builtin_problem(name, value):
    if name == "boolean":
        return None if value in ("true", "false", "1", "0") else "not a boolean"
    if name in ("unsignedInt", "unsignedByte", "unsignedShort", "nonNegativeInteger"):
        top = {"unsignedInt": 4294967295, "unsignedByte": 255, "unsignedShort": 65535}.get(name)
        if not re.match(r"^\+?[0-9]+$", value) or (top is not None and int(value) > top):
            return "not an %s" % name
        return None
    if name in ("int", "integer"):
        if not re.match(r"^[+-]?[0-9]+$", value) or (name == "int" and not -2 ** 31 <= int(value) < 2 ** 31):
            return "not an %s" % name
        return None
    if name == "double":
        try:
            x = float(value)
        except ValueError:
            return "not a double"
        return None if x == x and abs(x) != float("inf") else "not a finite double"
    if name == "hexBinary":
        return None if re.match(r"^(?:[0-9A-Fa-f]{2})*$", value) else "not hexBinary"
    if name in ("string", "token", "dateTime", "anyURI"):
        return None
    return "builtin type xsd:%s is not handled by the test" % name


def _simple_problem(spec, value):
    """Why value does not fit a simple type (a name, or an inline definition), or None."""
    if isinstance(spec, str):
        if spec.startswith("xsd:"):
            return _builtin_problem(spec[4:], value)
        if spec not in SCHEMA["simple"]:
            return "simple type %s is not in the fixture; regenerate it" % spec
        spec = SCHEMA["simple"][spec]
    if "list" in spec:
        for item in value.split():
            p = _simple_problem(spec["list"], item)
            if p:
                return p
        return None
    if "union" in spec:
        return None if any(_simple_problem(m, value) is None for m in spec["union"]) else "matches no member type"
    if spec.get("base"):
        p = _simple_problem(spec["base"], value)
        if p:
            return p
    if "enum" in spec and value not in spec["enum"]:
        return "not one of %s" % ", ".join(spec["enum"])
    if "pattern" in spec and not any(re.fullmatch(p, value) for p in spec["pattern"]):
        return "does not match %s" % spec["pattern"]
    length = len(value) // 2 if spec.get("base") == "xsd:hexBinary" else len(value)
    if "length" in spec and length != int(spec["length"]):
        return "length %d, not %s" % (length, spec["length"])
    if "maxLength" in spec and length > int(spec["maxLength"]):
        return "longer than %s" % spec["maxLength"]
    if "minLength" in spec and length < int(spec["minLength"]):
        return "shorter than %s" % spec["minLength"]
    for facet, ok in (("minInclusive", lambda x, b: x >= b), ("maxInclusive", lambda x, b: x <= b),
                      ("minExclusive", lambda x, b: x > b), ("maxExclusive", lambda x, b: x < b)):
        if facet in spec and not ok(float(value), float(spec[facet])):
            return "outside %s %s" % (facet, spec[facet])
    return None


def _check(el, ctype, path, problems):
    name = local(el.tag)
    path = "%s/%s" % (path, name)
    entry = SCHEMA["complex"].get(ctype)
    if entry is None:                                     # an element of simple type: text only
        if ctype not in SCHEMA["simple"] and not ctype.startswith("xsd:"):
            problems.append("%s: type %s is not in the fixture; regenerate it" % (path, ctype))
            return
        if len(el):
            problems.append("%s: a simple-typed element has children" % path)
        for attr, value in el.attrib.items():
            if not (name == "t" and attr == XMLNS + "space" and value == "preserve"):
                problems.append("%s: attribute %s on a simple-typed element" % (path, attr))
        return
    for attr, value in el.attrib.items():
        key = attr
        if attr.startswith(R):
            key = "r:" + local(attr)
        elif attr.startswith("{"):
            problems.append("%s: foreign attribute %s" % (path, attr))
            continue
        spec = entry["attrs"].get(key)
        if spec is None:
            problems.append("%s: attribute %s is not in the schema" % (path, key))
            continue
        p = _simple_problem(spec[0], value)
        if p:
            problems.append("%s@%s=%r: %s" % (path, key, value, p))
    for key, (_, required) in entry["attrs"].items():
        attr = R + key[2:] if key.startswith("r:") else key
        if required and attr not in el.attrib:
            problems.append("%s: required attribute %s is missing" % (path, key))
    if not entry["text"] and (el.text or "").strip():
        problems.append("%s: text where the schema allows none" % path)
    tags = []
    for ch in el:
        if not ch.tag.startswith(M):
            problems.append("%s: foreign element %s" % (path, ch.tag))
        tags.append(local(ch.tag))
    if ctype not in _PATTERNS:
        _PATTERNS[ctype] = re.compile(_pattern(entry["model"]) if entry["model"] else "")
    if not _PATTERNS[ctype].fullmatch("".join("<%s>" % t for t in tags)):
        problems.append("%s: children %s are not in the order or number the schema allows" % (path, tags))
    for ch in el:
        ctag = local(ch.tag)
        if ctag in entry["children"]:
            _check(ch, entry["children"][ctag], path, problems)


A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
THEME_COLORS = ["dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
                "hlink", "folHlink"]


def theme_problems(part, root):
    """A theme part (DrawingML, outside the SpreadsheetML fixture) against CT_OfficeStyleSheet's required
    structure; XmllintSchemaTest validates it in full against dml-main.xsd."""
    problems = []
    tags = lambda el: [c.tag.replace(A, "") for c in el]
    if root.tag != A + "theme" or tags(root)[:1] != ["themeElements"]:
        return ["%s: not a theme with themeElements first" % part]
    elements = root.find(A + "themeElements")
    if tags(elements) != ["clrScheme", "fontScheme", "fmtScheme"]:
        problems.append("%s: themeElements holds %s" % (part, tags(elements)))
        return problems
    colors = elements.find(A + "clrScheme")
    if tags(colors) != THEME_COLORS:
        problems.append("%s: the colour scheme holds %s" % (part, tags(colors)))
    for c in colors:
        if len(c) != 1 or c[0].tag not in (A + "srgbClr", A + "sysClr") or \
                not re.fullmatch(r"[0-9A-F]{6}", c[0].get("val") if c[0].tag == A + "srgbClr" else c[0].get("lastClr", "")):
            problems.append("%s: colour %s is not one RGB or system colour" % (part, local(c.tag)))
    for font in ("majorFont", "minorFont"):
        el = elements.find(A + "fontScheme").find(A + font)
        if el is None or tags(el)[:3] != ["latin", "ea", "cs"] or any(c.get("typeface") is None for c in el):
            problems.append("%s: %s needs latin, ea and cs typefaces" % (part, font))
    lists = elements.find(A + "fmtScheme")
    if tags(lists) != ["fillStyleLst", "lnStyleLst", "effectStyleLst", "bgFillStyleLst"] or any(len(x) < 3 for x in lists):
        problems.append("%s: the format scheme needs four lists of three styles or more" % part)
    return problems


def schema_problems(book):
    """Every SpreadsheetML part of the file against the schema fixture, and a theme part's structure."""
    problems = []
    for part, root in sorted(book.xml.items()):
        if root.tag.startswith(M) and local(root.tag) in SCHEMA["roots"]:
            _check(root, SCHEMA["roots"][local(root.tag)], part, problems)
        elif part.startswith("xl/theme/"):
            problems.extend(theme_problems(part, root))
        elif part.startswith("xl/") and not part.endswith(".rels"):
            problems.append("%s: no schema root for %s" % (part, root.tag))
    for name in ("worksheet", "styleSheet", "workbook"):
        if not any(local(r.tag) == name for r in book.xml.values()):
            problems.append("no %s part" % name)
    for root in book.xml.values():
        for font in root.iter(M + "font"):
            tags = [local(c.tag) for c in font]
            if tags != sorted(tags, key=FONT_ORDER.index) or len(tags) != len(set(tags)):
                problems.append("a font's children %s are not in Excel's order, once each" % tags)
    return problems


# ---------------------------------------------------------------- the package and Excel-rule check

_NSR = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
REL_TYPES = {
    _NSR + "officeDocument": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
    _NSR + "worksheet": "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml",
    _NSR + "styles": "application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml",
    _NSR + "sharedStrings": "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml",
    _NSR + "extended-properties": "application/vnd.openxmlformats-officedocument.extended-properties+xml",
    "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties":
        "application/vnd.openxmlformats-package.core-properties+xml",
    _NSR + "theme": "application/vnd.openxmlformats-officedocument.theme+xml",
    _NSR + "hyperlink": None,                             # external
}
REF_RE = re.compile(r"^\$?([A-Z]{1,3})\$?([0-9]{1,7})$")
ERRORS = ("#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A")
# The error values Excel 365 added, which a formula's cached result may hold (Microsoft's list of them).
NEWER_ERRORS = ("#SPILL!", "#CALC!", "#FIELD!", "#BLOCKED!", "#CONNECT!", "#BUSY!", "#UNKNOWN!", "#GETTING_DATA",
                "#PYTHON!")
CALL_RE = re.compile(r"(?<![\w.])([A-Za-z_][\w.]*)\s*\(")
STRING_RE = re.compile(r"\"(?:[^\"]|\"\")*\"|'(?:[^']|'')*'")


def len16(text):
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def ref_ok(text):
    m = REF_RE.match(text or "")
    return bool(m) and 1 <= column_index_from_string(m.group(1)) <= 16384 and 1 <= int(m.group(2)) <= 1048576


def box(text):
    a, _, b = text.partition(":")
    ma, mb = REF_RE.match(a), REF_RE.match(b or a)
    return (int(ma.group(2)), column_index_from_string(ma.group(1)),
            int(mb.group(2)), column_index_from_string(mb.group(1)))


def unprefixed_future(formula):
    """Future functions called without their prefix in a stored formula."""
    body = STRING_RE.sub('""', formula or "")
    found = []
    for m in CALL_RE.finditer(body):
        name = m.group(1)
        if name.upper() in ALL_FUTURE:
            found.append(name)
        elif name.upper().startswith("_XLFN.") and name.upper()[6:] in MS_XLWS:
            found.append(name)                            # FILTER and SORT need _xlfn._xlws.
    return found


def package_problems(book):
    """The package and the Excel rules that the schema does not express."""
    problems = []
    z = book.zip
    names = z.namelist()
    if len(names) != len(set(names)):
        problems.append("duplicate zip entries")
    if names[0] != "[Content_Types].xml":
        problems.append("[Content_Types].xml is not the first entry")
    types = book.xml["[Content_Types].xml"]
    defaults, overrides = {}, {}
    for el in types:
        if el.tag == CT + "Default":
            if el.get("Extension") in defaults:
                problems.append("two Defaults for .%s" % el.get("Extension"))
            defaults[el.get("Extension").lower()] = el.get("ContentType")
        elif el.tag == CT + "Override":
            if el.get("PartName") in overrides or not el.get("PartName", "").startswith("/"):
                problems.append("bad or repeated Override %s" % el.get("PartName"))
            overrides[el.get("PartName")[1:]] = el.get("ContentType")
        else:
            problems.append("unexpected element %s in [Content_Types].xml" % el.tag)
    if defaults.get("rels") != "application/vnd.openxmlformats-package.relationships+xml":
        problems.append("no Default content type for .rels")
    for n in names:
        if n != "[Content_Types].xml" and not n.endswith(".rels") and n not in overrides:
            problems.append("%s has no Override; a Default for its extension does not name its type" % n)
    for n in overrides:
        if n not in names:
            problems.append("an Override names the missing part %s" % n)

    reached = {"[Content_Types].xml"}
    by_type = {}
    for part in names:
        if not part.endswith(".rels"):
            continue
        reached.add(part)
        source = part.replace("_rels/", "").rsplit(".rels", 1)[0]
        folder = source.rsplit("/", 1)[0] + "/" if "/" in source else ""
        ids = set()
        for rel in book.xml[part]:
            rid, kind, target = rel.get("Id"), rel.get("Type"), rel.get("Target")
            if not rid or rid in ids or not re.match(r"^[A-Za-z_][\w.-]*$", rid):
                problems.append("%s: missing, repeated or malformed Id %r" % (part, rid))
            ids.add(rid)
            if kind not in REL_TYPES:
                problems.append("%s: unknown relationship type %s" % (part, kind))
                continue
            by_type.setdefault((source, kind), []).append(rel)
            if REL_TYPES[kind] is None:
                if rel.get("TargetMode") != "External":
                    problems.append("%s: a hyperlink relationship that is not External" % part)
                if len(target) > 2079 or re.search(r'[\s"<>{}|\\^`]', target):
                    problems.append("%s: hyperlink target %r is too long or not escaped" % (part, target))
                continue
            if rel.get("TargetMode") not in (None, "Internal"):
                problems.append("%s: internal relationship %s marked %s" % (part, rid, rel.get("TargetMode")))
            resolved = target.lstrip("/") if target.startswith("/") else folder + target
            reached.add(resolved)
            if resolved not in names:
                problems.append("%s: %s points at the missing part %s" % (part, rid, resolved))
            elif overrides.get(resolved) != REL_TYPES[kind]:
                problems.append("%s: %s has content type %r, but its %s relationship needs %r" % (
                    part, resolved, overrides.get(resolved), kind.rsplit("/", 1)[-1], REL_TYPES[kind]))
    for n in names:
        if n not in reached:
            problems.append("%s is not reached by any relationship" % n)
    office = by_type.get(("", _NSR + "officeDocument"), [])
    if len(office) != 1 or office[0].get("Target") != "xl/workbook.xml":
        problems.append("the package needs exactly one officeDocument relationship to xl/workbook.xml")
    if len(by_type.get(("xl/workbook.xml", _NSR + "styles"), [])) != 1:
        problems.append("the workbook needs exactly one styles relationship")

    wb = book.workbook
    wbrels = book.rels("xl/workbook.xml")
    sheets = list(wb.find(M + "sheets"))
    ids = [s.get("sheetId") for s in sheets]
    if len(ids) != len(set(ids)):
        problems.append("repeated sheetId: %s" % ids)
    lower = [s.get("name").lower() for s in sheets]
    if len(lower) != len(set(lower)):
        problems.append("repeated sheet names")
    rids = [s.get(R + "id") for s in sheets]
    if len(rids) != len(set(rids)):
        problems.append("two sheets share a relationship id")
    for s in sheets:
        rel = wbrels.get(s.get(R + "id"))
        if rel is None or rel.get("Type") != _NSR + "worksheet":
            problems.append("sheet %r does not point at a worksheet relationship" % s.get("name"))
        if len16(s.get("name")) > 31 or re.search(r"[\\/?*\[\]:]", s.get("name")):
            problems.append("sheet name %r cannot be an Excel sheet name" % s.get("name"))
    states = [s.get("state", "visible") for s in sheets]
    active = int(wb.find(M + "bookViews")[0].get("activeTab", "0"))
    if not 0 <= active < len(sheets) or states[active] != "visible":
        problems.append("the active tab %d is missing or hidden" % active)
    names_seen = set()
    for d in wb.iter(M + "definedName"):
        key = (d.get("name").lower(), d.get("localSheetId"))
        if key in names_seen:
            problems.append("defined name %r twice in one scope" % d.get("name"))
        names_seen.add(key)
        if d.get("localSheetId") is not None and not 0 <= int(d.get("localSheetId")) < len(sheets):
            problems.append("defined name %r on a missing sheet" % d.get("name"))
        if unprefixed_future(d.text):
            problems.append("defined name %r calls %s without its prefix" % (d.get("name"), unprefixed_future(d.text)))

    st = book.styles
    for tag in ("numFmts", "fonts", "fills", "borders", "cellStyleXfs", "cellXfs", "cellStyles", "dxfs",
                "tableStyles"):
        el = st.find(M + tag)
        if el is not None and el.get("count") is not None and int(el.get("count")) != len(el):
            problems.append("styles %s count %s but %d items" % (tag, el.get("count"), len(el)))
    counts = {t: len(st.find(M + t)) if st.find(M + t) is not None else 0
              for t in ("fonts", "fills", "borders", "cellStyleXfs", "cellXfs", "dxfs")}
    numfmts = st.find(M + "numFmts")
    custom = [int(f.get("numFmtId")) for f in numfmts] if numfmts is not None else []
    if len(custom) != len(set(custom)) or any(i < 164 for i in custom):
        problems.append("custom number formats must have distinct ids from 164: %s" % custom)
    if counts["cellXfs"] > 65490 or len(custom) > 250:
        problems.append("too many cell or number formats")
    for xf in list(st.find(M + "cellXfs")) + list(st.find(M + "cellStyleXfs")):
        for attr, table in (("fontId", "fonts"), ("fillId", "fills"), ("borderId", "borders")):
            if int(xf.get(attr, "0")) >= counts[table]:
                problems.append("an xf names %s %s of %d" % (attr, xf.get(attr), counts[table]))
        n = int(xf.get("numFmtId", "0"))
        if n >= 164 and n not in custom:
            problems.append("an xf names the undefined number format %d" % n)
        if xf.get("xfId") is not None and int(xf.get("xfId")) >= counts["cellStyleXfs"]:
            problems.append("an xf names a missing cell style")
    known = dict(ECMA_BUILTIN_FORMATS)                    # every id must mean one code across the file
    known.update((int(f.get("numFmtId")), f.get("formatCode")) for f in (numfmts if numfmts is not None else ()))
    for f in st.iter(M + "numFmt"):
        if known.get(int(f.get("numFmtId"))) != f.get("formatCode"):
            problems.append("number format %r has id %s, which is another code's" % (f.get("formatCode"),
                                                                                   f.get("numFmtId")))
    fills = st.find(M + "fills")
    if fills is None or len(fills) < 2 or fills[0].find(M + "patternFill").get("patternType") not in (None, "none") \
            or fills[1].find(M + "patternFill").get("patternType") != "gray125":
        problems.append("the first two fills must be none and gray125")
    for font in st.iter(M + "font"):
        name = font.find(M + "name")
        if name is not None and len16(name.get("val")) > 31:
            problems.append("font name %r is longer than 31" % name.get("val"))

    sst = book.xml.get("xl/sharedStrings.xml")
    nsst = len(sst) if sst is not None else 0
    if sst is not None:
        if int(sst.get("uniqueCount", "-1")) != nsst:
            problems.append("sst uniqueCount %s but %d items" % (sst.get("uniqueCount"), nsst))
        for text in book.strings:
            if len16(text) > 32767:
                problems.append("a shared string longer than 32,767")
        if len(set(book.strings)) != len(book.strings):
            problems.append("the shared-string table repeats a string")
    sst_refs = 0
    for name, part in book.sheet_parts.items():
        root = book.xml[part]
        tag = "%s (%s)" % (name, part)
        last_row = 0
        used = []
        row_levels = []
        for row in root.find(M + "sheetData"):
            r = int(row.get("r"))
            if r <= last_row or r > 1048576:
                problems.append("%s rows out of order at %d" % (tag, r))
            last_row = r
            row_levels.append(int(row.get("outlineLevel", "0")))
            last_col = 0
            for c in row:
                if not ref_ok(c.get("r")):
                    problems.append("%s: bad cell reference %r" % (tag, c.get("r")))
                    continue
                cr, cc, _, _ = box(c.get("r"))
                if cr != r or cc <= last_col:
                    problems.append("%s: cell %s out of order" % (tag, c.get("r")))
                last_col = cc
                used.append((cr, cc))
                if int(c.get("s", "0")) >= counts["cellXfs"]:
                    problems.append("%s: cell %s style out of range" % (tag, c.get("r")))
                v, f, t = c.find(M + "v"), c.find(M + "f"), c.get("t", "n")
                text = None if v is None else (v.text or "")
                if t == "s":
                    sst_refs += 1
                    if text is None or not text.isdigit() or int(text) >= nsst:
                        problems.append("%s: cell %s string index out of range" % (tag, c.get("r")))
                elif t == "n" and text is not None:
                    try:
                        x = float(text)
                        if x != x or abs(x) == float("inf"):
                            raise ValueError
                    except ValueError:
                        problems.append("%s: cell %s holds %r, which is not a number" % (tag, c.get("r"), text))
                elif t == "b" and text not in ("0", "1"):
                    problems.append("%s: boolean cell %s holds %r" % (tag, c.get("r"), text))
                elif t == "e" and text not in ERRORS + (NEWER_ERRORS if f is not None else ()):
                    problems.append("%s: error cell %s holds %r" % (tag, c.get("r"), text))
                elif t == "str" and f is None:
                    problems.append("%s: a str cell %s with no formula" % (tag, c.get("r")))
                if f is not None and unprefixed_future(f.text):
                    problems.append("%s: %s calls %s without its prefix" % (tag, c.get("r"), unprefixed_future(f.text)))
        if any(level > 7 for level in row_levels):
            problems.append("%s: a row outline level above 7" % tag)
        fmt = root.find(M + "sheetFormatPr")
        if row_levels and max(row_levels) and (fmt is None or int(fmt.get("outlineLevelRow", "0")) < max(row_levels)):
            problems.append("%s: sheetFormatPr outlineLevelRow is below the rows' level" % tag)
        cols = root.find(M + "cols")
        col_levels = []
        if cols is not None:
            last = 0
            for col in cols:
                a, b = int(col.get("min")), int(col.get("max"))
                if a <= last or b < a or b > 16384:
                    problems.append("%s: cols overlap or are out of order" % tag)
                last = b
                col_levels.append(int(col.get("outlineLevel", "0")))
                if col.get("width") is not None and not 0 <= float(col.get("width")) <= 255:
                    problems.append("%s: a column width outside 0 to 255" % tag)
        if col_levels and max(col_levels) and (fmt is None or int(fmt.get("outlineLevelCol", "0")) < max(col_levels)):
            problems.append("%s: sheetFormatPr outlineLevelCol is below the columns' level" % tag)
        if any(level > 7 for level in col_levels):
            problems.append("%s: a column outline level above 7" % tag)
        dim = root.find(M + "dimension")
        if dim is not None and used:
            first = "%s%d" % (get_column_letter(min(c for _, c in used)), min(r for r, _ in used))
            last = "%s%d" % (get_column_letter(max(c for _, c in used)), max(r for r, _ in used))
            want = first if first == last else "%s:%s" % (first, last)
            if dim.get("ref") != want:
                problems.append("%s: dimension %s but the cells span %s" % (tag, dim.get("ref"), want))
        merges = root.find(M + "mergeCells")
        if merges is not None:
            boxes = []
            for m in merges:
                if not all(ref_ok(p) for p in m.get("ref").split(":")) or ":" not in m.get("ref"):
                    problems.append("%s: bad merge %r" % (tag, m.get("ref")))
                    continue
                boxes.append(box(m.get("ref")))
            if int(merges.get("count", "-1")) != len(merges):
                problems.append("%s: mergeCells count %s but %d merges" % (tag, merges.get("count"), len(merges)))
            for i, x in enumerate(boxes):
                for y in boxes[i + 1:]:
                    if x[0] <= y[2] and y[0] <= x[2] and x[1] <= y[3] and y[1] <= x[3]:
                        problems.append("%s: merges overlap %s %s" % (tag, x, y))
        for view in root.iter(M + "sheetView"):
            pane = view.find(M + "pane")
            exists = {"topLeft"}
            if pane is not None:
                x, y = float(pane.get("xSplit", "0")), float(pane.get("ySplit", "0"))
                exists |= {"topRight"} if x else set()
                exists |= {"bottomLeft"} if y else set()
                exists |= {"bottomRight"} if x and y else set()
                if pane.get("activePane", "topLeft") not in exists:
                    problems.append("%s: the active pane %s does not exist" % (tag, pane.get("activePane")))
                if pane.get("topLeftCell") and not ref_ok(pane.get("topLeftCell")):
                    problems.append("%s: bad pane topLeftCell" % tag)
            sels = view.findall(M + "selection")
            panes = [s.get("pane", "topLeft") for s in sels]
            if len(sels) > 4 or len(panes) != len(set(panes)) or not set(panes) <= exists:
                problems.append("%s: selections %s for panes %s" % (tag, panes, sorted(exists)))
            for s in sels:
                if s.get("activeCell") and not ref_ok(s.get("activeCell")):
                    problems.append("%s: bad activeCell" % tag)
        priorities = []
        for cfs in root.iter(M + "conditionalFormatting"):
            for cf in cfs:
                priorities.append(cf.get("priority"))
                if cf.get("dxfId") is not None and int(cf.get("dxfId")) >= counts["dxfs"]:
                    problems.append("%s: cfRule dxfId out of range" % tag)
                if cf.get("type") == "cellIs" and not cf.get("operator"):
                    problems.append("%s: cellIs rule without operator" % tag)
                for f in cf.iter(M + "formula"):
                    if unprefixed_future(f.text) or (f.text or "").startswith("="):
                        problems.append("%s: CF formula %r keeps '=' or lacks a prefix" % (tag, f.text))
        if len(priorities) != len(set(priorities)):
            problems.append("%s: two conditional-format rules share a priority" % tag)
        dvs = root.find(M + "dataValidations")
        if dvs is not None:
            if int(dvs.get("count", "-1")) != len(dvs):
                problems.append("%s: dataValidations count %s but %d" % (tag, dvs.get("count"), len(dvs)))
            for dv in dvs:
                f1 = dv.find(M + "formula1")
                if dv.get("type") and dv.get("type") != "none" and f1 is None:
                    problems.append("%s: %s validation without formula1" % (tag, dv.get("type")))
                for f in (f1, dv.find(M + "formula2")):
                    if f is not None and ((f.text or "").startswith("=") or unprefixed_future(f.text)):
                        problems.append("%s: validation formula %r keeps '=' or lacks a prefix" % (tag, f.text))
                # The items as typed: a doubled quote is one character, one outside the BMP two.
                if f1 is not None and (f1.text or "").startswith('"') and len16(f1.text[1:-1].replace('""', '"')) > 255:
                    problems.append("%s: list validation longer than 255" % tag)
                for attr, limit in (("errorTitle", 32), ("promptTitle", 32), ("error", 255), ("prompt", 255)):
                    if dv.get(attr) is not None and len16(dv.get(attr)) > limit:
                        problems.append("%s: validation %s longer than %d" % (tag, attr, limit))
        hf = root.find(M + "headerFooter")
        if hf is not None:
            for part_ in hf:
                if len16(part_.text or "") > 255:
                    problems.append("%s: %s longer than 255" % (tag, local(part_.tag)))
        for brks, limit, span in (("rowBreaks", 1048575, 16383), ("colBreaks", 16383, 1048575)):
            b = root.find(M + brks)
            if b is not None:
                if int(b.get("count", "-1")) != len(b) or \
                        int(b.get("manualBreakCount", "-1")) != sum(1 for x in b if x.get("man") in ("1", "true")):
                    problems.append("%s: %s counts do not match" % (tag, brks))
                for brk in b:
                    if not 1 <= int(brk.get("id", "0")) <= limit or int(brk.get("max", "0")) > span:
                        problems.append("%s: %s id %s or max %s beyond the sheet" % (tag, brks, brk.get("id"),
                                                                                    brk.get("max")))
                if len(b) > 1026:
                    problems.append("%s: more than 1,026 breaks" % tag)
        links = root.find(M + "hyperlinks")
        sheet_rels = book.rels(part)
        if links is not None:
            seen = set()
            for h in links:
                rid = h.get(R + "id")
                if not ref_ok(h.get("ref").split(":")[0]):
                    problems.append("%s: hyperlink on a bad reference" % tag)
                if rid is None and h.get("location") is None:
                    problems.append("%s: hyperlink %s goes nowhere" % (tag, h.get("ref")))
                if len16(h.get("tooltip") or "") > 255:
                    problems.append("%s: hyperlink %s has a tooltip longer than 255" % (tag, h.get("ref")))
                if rid is not None:
                    if rid in seen:
                        problems.append("%s: two hyperlinks share %s" % (tag, rid))
                    seen.add(rid)
                    rel = sheet_rels.get(rid)
                    if rel is None or rel.get("Type") != _NSR + "hyperlink":
                        problems.append("%s: hyperlink %s names a missing relationship" % (tag, h.get("ref")))
            if len(links) > 65530:
                problems.append("%s: more than 65,530 hyperlinks" % tag)
    if sst is not None and int(sst.get("count", "-1")) != sst_refs:
        problems.append("sst count %s but %d string cells" % (sst.get("count"), sst_refs))
    if sst is None and sst_refs:
        problems.append("string cells but no shared-string part")

    app = book.xml.get("docProps/app.xml")
    if app is None or app.tag != EP + "Properties":
        problems.append("docProps/app.xml is missing or has the wrong root")
    else:
        tags = [local(c.tag) for c in app]
        if len(tags) != len(set(tags)):
            problems.append("app.xml repeats an element")
        titles = app.find(EP + "TitlesOfParts")
        if titles is not None:
            vector = titles.find(VT + "vector")
            if int(vector.get("size")) != len(vector) or len(vector) != len(sheets):
                problems.append("app.xml TitlesOfParts does not list the sheets")
        heads = app.find(EP + "HeadingPairs")
        if heads is not None:
            vector = heads.find(VT + "vector")
            if int(vector.get("size")) != len(vector) or int(vector[1][0].text) != len(sheets):
                problems.append("app.xml HeadingPairs does not count the sheets")
    core = book.xml.get("docProps/core.xml")
    if core is not None:
        tags = [c.tag for c in core]
        if len(tags) != len(set(tags)):
            problems.append("core.xml repeats an element")
        for c in core:
            if local(c.tag) in ("created", "modified"):
                if c.get("{http://www.w3.org/2001/XMLSchema-instance}type") != "dcterms:W3CDTF" or \
                        not re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", c.text or ""):
                    problems.append("core.xml %s is not a W3CDTF time" % local(c.tag))
    return problems


class CheckedTest(unittest.TestCase):
    def assertValidFile(self, data):
        book = Book(data)
        problems = schema_problems(book) + package_problems(book)
        self.assertEqual(problems, [], "\n".join(problems[:40]))
        return book


class XlsxPackageTest(CheckedTest):
    @classmethod
    def setUpClass(cls):
        cls.data = sample_workbook().to_bytes()
        cls.book = Book(cls.data)

    def test_sample_passes_schema_and_excel_rules(self):
        self.assertValidFile(self.data)

    def test_zip_opens_and_every_part_parses(self):
        z = zipfile.ZipFile(io.BytesIO(self.data))
        self.assertIsNone(z.testzip())
        names = z.namelist()
        self.assertEqual(names[0], "[Content_Types].xml")
        for name in names:
            ET.fromstring(z.read(name))
        types = self.book.xml["[Content_Types].xml"]
        overrides = {o.get("PartName") for o in types.iter(CT + "Override")}
        for name in names:
            if not name.endswith((".rels", "[Content_Types].xml")):
                self.assertIn("/" + name, overrides)
        for part in overrides:
            self.assertIn(part[1:], names)

    def test_every_relationship_resolves_with_its_type(self):
        types = {o.get("PartName")[1:]: o.get("ContentType") for o in self.book.xml["[Content_Types].xml"]
                 if o.tag == CT + "Override"}
        for name, root in self.book.xml.items():
            if not name.endswith(".rels"):
                continue
            base = name.replace("_rels/", "").rsplit(".rels", 1)[0]
            folder = base.rsplit("/", 1)[0] + "/" if "/" in base else ""
            for rel in root.iter(PR + "Relationship"):
                if rel.get("TargetMode") == "External":
                    self.assertTrue(rel.get("Target").startswith("https://"))
                    self.assertEqual(rel.get("Type"), _NSR + "hyperlink")
                    continue
                target = folder + rel.get("Target") if name != "_rels/.rels" else rel.get("Target")
                self.assertIn(target, self.book.parts, (name, rel.get("Target")))
                self.assertEqual(types[target], REL_TYPES[rel.get("Type")], (name, target))
        root_rels = {r.get("Type"): r.get("Target") for r in self.book.xml["_rels/.rels"]}
        self.assertEqual(root_rels[_NSR + "officeDocument"], "xl/workbook.xml")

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

    def test_counts_match_their_children(self):
        st = self.book.styles
        for tag in ("numFmts", "fonts", "fills", "borders", "cellStyleXfs", "cellXfs", "cellStyles", "dxfs"):
            self.assertEqual(int(st.find(M + tag).get("count")), len(st.find(M + tag)), tag)
        sst = self.book.xml["xl/sharedStrings.xml"]
        cells = sum(1 for root in self.book.sheets.values() for c in root.iter(M + "c") if c.get("t") == "s")
        self.assertEqual((int(sst.get("count")), int(sst.get("uniqueCount"))), (cells, len(sst)))
        inputs = self.book.sheets["Inputs"]
        self.assertEqual(child(inputs, "mergeCells").get("count"), "1")
        self.assertEqual(child(inputs, "dataValidations").get("count"), "2")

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
        self.assertEqual(quiet.get("prompt"), "A count from 0 to 10")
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
        self.assertEqual([s.get("pane") for s in cover_view.findall(M + "selection")], ["bottomLeft"])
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
        self.assertEqual(xlsx.range_boundaries("A:C"), (1, None, 3, None))           # as openpyxl
        self.assertEqual(xlsx.range_boundaries("$2:$4"), (None, 2, None, 4))
        for bad in (0, 16385, "A"):
            with self.assertRaises(ValueError):
                get_column_letter(bad)
        with self.assertRaises(ValueError):
            column_index_from_string("XFE")
        self.assertEqual(xlsx.quote_sheetname("Model's view"), "'Model''s view'")

    def test_refuses_what_excel_cannot_open(self):
        wb = Workbook()
        ws = wb.active
        for title in ("a" * 32, "Bad/Name", "'quoted'", "", "\U0001F600" * 16):
            with self.assertRaises(ValueError):
                wb.create_sheet(title)
        wb.create_sheet("\U0001F600" * 15)                                # 30 UTF-16 units is fine
        with self.assertRaises(ValueError):
            wb.create_sheet("sheet")                                      # same name as "Sheet"
        for value in (float("nan"), float("inf"), "x" * 32768, "\U0001F600" * 16384, "=" + "A" * 8193,
                      dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc), dt.date(1899, 12, 31), 10 ** 400,
                      fractions.Fraction(10 ** 400, 3), Decimal("1e400")):
            with self.assertRaises(ValueError, msg=repr(value)[:40]):
                ws["A1"] = value
        ws["A1"] = "\U0001F600" * 16383                                   # 32,766 UTF-16 units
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
                book = self.assertValidFile(f.read())
        self.assertIn(b"IntrinsicValue", book.parts["docProps/app.xml"])
        self.assertEqual(book.formula("Checks", "B1"), 'IF(1>0,"OK","ERROR")')
        self.assertEqual(child(book.sheets["Checks"], "cols")[0].get("width"), "38.43")


class XlsxFeatureTest(CheckedTest):
    """Every option at least once, checked against the schema, the package rules and by value."""

    @classmethod
    def setUpClass(cls):
        cls.data = feature_workbook().to_bytes()
        cls.book = Book(cls.data)

    def test_feature_workbook_passes_schema_and_excel_rules(self):
        self.assertValidFile(self.data)
        self.assertEqual(self.data, feature_workbook().to_bytes())

    def test_shared_strings_count_every_reference_once_each(self):
        sst = self.book.xml["xl/sharedStrings.xml"]
        cells = [c for root in self.book.sheets.values() for c in root.iter(M + "c") if c.get("t") == "s"]
        self.assertEqual(int(sst.get("count")), len(cells))
        self.assertEqual(int(sst.get("uniqueCount")), len(sst))
        self.assertEqual(len(cells) - len(sst), 3)                       # "repeated" is stored once
        self.assertEqual(self.book.strings.count("repeated"), 1)

    def test_sheet_ids_states_and_ids_are_unique(self):
        sheets = list(self.book.workbook.find(M + "sheets"))
        self.assertEqual([s.get("sheetId") for s in sheets], ["1", "2", "3", "4", "5", "6"])
        self.assertEqual([s.get(R + "id") for s in sheets], ["rId1", "rId2", "rId3", "rId4", "rId5", "rId6"])
        self.assertEqual([s.get("state") for s in sheets], [None, None, None, None, "hidden", "veryHidden"])

    def test_several_external_links_each_get_their_own_relationship(self):
        links = {h.get("ref"): h for h in self.book.sheets["Cover"].iter(M + "hyperlink")}
        rels = self.book.rels(self.book.sheet_parts["Cover"])
        targets = {ref: rels[h.get(R + "id")].get("Target") for ref, h in links.items() if h.get(R + "id")}
        self.assertEqual(targets, {
            "B1": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0000104169",
            "B2": "https://example.com/données/a%20b?q=é",                    # the space escaped, as Excel does
            "B3": "https://example.com/x"})
        self.assertEqual(len({h.get(R + "id") for h in links.values() if h.get(R + "id")}), 3)
        self.assertEqual(links["B3"].get("tooltip"), "Opens <x> & more")
        self.assertEqual(links["B3"].get("display"), "Example")
        self.assertEqual(links["B4"].get("location"), "'Model''s view'!A1")
        self.assertEqual(self.book.value("Cover", "B2"), "https://example.com/données/a b?q=é")

    def test_validations_of_every_kind(self):
        dvs = {dv.get("sqref"): dv for dv in self.book.sheets["Cover"].iter(M + "dataValidation")}
        pick = dvs["C1"]
        self.assertEqual(pick.find(M + "formula1").text, "$A$1:$A$3")            # the '=' stripped
        self.assertEqual((pick.get("prompt"), pick.get("promptTitle")), ("Pick one\nof three", "Scenario"))
        self.assertIn(b'prompt="Pick one&#10;of three"', self.book.parts[self.book.sheet_parts["Cover"]])
        self.assertEqual((pick.get("error"), pick.get("errorTitle"), pick.get("errorStyle")),
                         ("Choose from A1:A3", "Not on the list", "warning"))
        self.assertEqual((pick.get("showInputMessage"), pick.get("showErrorMessage")), ("1", "1"))
        self.assertEqual([(dvs[k].get("type"), dvs[k].get("operator")) for k in ("C2", "C3", "C4", "C5", "C6")],
                         [("decimal", "greaterThan"), ("date", "between"), ("textLength", "lessThanOrEqual"),
                          ("custom", None), ("time", "notBetween")])
        self.assertEqual(dvs["C3"].find(M + "formula2").text, "DATE(2030,12,31)")
        self.assertEqual(dvs["C5"].get("allowBlank"), "1")

    def test_text_that_looks_like_a_formula_or_an_error(self):
        b = self.book
        self.assertEqual((b.cell("Cover", "D1").get("t"), b.value("Cover", "D1")), ("s", "= 15% of sales, per the 10-K"))
        self.assertIsNone(b.cell("Cover", "D1").find(M + "f"))
        self.assertEqual(b.xf("Cover", "D1").get("quotePrefix"), "1")
        self.assertEqual((b.cell("Cover", "D2").get("t"), b.value("Cover", "D2")), ("s", "#N/A"))
        self.assertEqual(b.xf("Cover", "D2").get("quotePrefix"), "1")         # review 3, m6: #N/A stays text
        self.assertEqual((b.value("Cover", "D3"), b.xf("Cover", "D3").get("quotePrefix")), ("==A1", "1"))
        self.assertEqual((b.value("Cover", "D4"), b.xf("Cover", "D4").get("quotePrefix")), ("+5%", "1"))
        self.assertEqual(b.value("Cover", "D5"), "Base case")                     # a str Enum's value, not its name
        self.assertEqual(b.value("Values", "A20"), "=")
        self.assertEqual(b.xf("Values", "A20").get("quotePrefix"), "1")

    def test_numbers_of_every_kind_are_numbers(self):
        b = self.book
        got = [b.value("Values", "A%d" % r) for r in range(1, 12)]
        self.assertEqual(got, ["-5", "-12345678901234567", "0", "9007199254740993", "1", "-2", "4", "0.5", "-1.25",
                               "0.3333333333333333", "1e-300"])
        for r in range(1, 12):
            self.assertIsNone(b.cell("Values", "A%d" % r).get("t"), r)
        self.assertEqual(b.value("Values", "A12"), "0")                           # -0.0
        self.assertEqual((b.cell("Values", "A17").get("t"), b.value("Values", "A17")), ("b", "0"))
        self.assertEqual((b.cell("Values", "A18").get("t"), b.value("Values", "A18")), ("e", "#DIV/0!"))
        self.assertEqual(b.value("Values", "A19"), "_x005F_x0041_ stays")
        self.assertEqual(b.value("Values", "A21"), "  edge spaces ")
        self.assertEqual(b.value("Values", "A22"), "tab\there")

    def test_times_dates_and_durations(self):
        b = self.book
        self.assertAlmostEqual(float(b.value("Values", "A13")), (6 * 3600 + 30 * 60 + 15) / 86400, places=15)
        self.assertEqual(b.number_format("Values", "A13"), "h:mm:ss")
        serial = float(b.value("Values", "A14"))
        self.assertEqual(int(serial), 46024)                                      # 2 January 2026
        self.assertAlmostEqual(serial - 46024, (3 * 3600 + 4 * 60 + 5.5) / 86400, places=10)
        self.assertEqual((b.value("Values", "A15"), b.number_format("Values", "A15")), ("1.5", "[hh]:mm:ss"))
        self.assertEqual(b.value("Values", "A16"), "59")
        cached = b.cell("Values", "B15")
        self.assertEqual((cached.get("t"), b.value("Values", "B15")), (None, "46354"))   # a date as its serial
        self.assertEqual(b.value("Values", "B16"), "0.25")

    def test_formulas_with_each_prefix(self):
        b = self.book
        want = {
            "B1": "_xlfn.CONCAT(A1,A2)", "B2": "_xlfn.RRI(10,100,200)", "B3": '_xlfn.TEXTJOIN(",",TRUE,A1:A3)',
            "B4": "_xlfn.XLOOKUP(A1,A1:A3,A1:A3)", "B5": "_xlfn.LET(_xlpm.x,A1,_xlpm.y,_xlpm.x*2,_xlpm.x+_xlpm.y)",
            "B6": "_xlfn.LAMBDA(_xlpm.n,_xlpm.n*2)(A1)", "B7": "NETWORKDAYS.INTL(A15,A15+10)", "B8": "SUM(A1:A3)",
            "B9": "_xlfn.IFS(A1>0,1,TRUE,0)", "B10": "'Model''s view'!H40*2", "B11": "Values!$A$1+Values!A2",
            "B12": '_xlfn.IFNA(1/0,"none")', "B13": '_xlfn.SWITCH(A1,1,"one","other")',
            "B14": "_xlfn.STDEV.S(A1:A4)"}
        self.assertEqual({ref: b.formula("Values", ref) for ref in want}, want)
        self.assertEqual((b.cell("Values", "B1").get("t"), b.value("Values", "B1")), ("str", "-5-12345678901234567"))
        self.assertEqual(b.value("Values", "B8"), "-12345678901234572")
        self.assertEqual((b.cell("Values", "B9").get("t"), b.value("Values", "B9")), ("b", "1"))
        self.assertEqual((b.cell("Values", "B12").get("t"), b.value("Values", "B12")), ("e", "#DIV/0!"))
        names = {d.get("name"): d for d in b.workbook.iter(M + "definedName")}
        self.assertEqual(names["Double"].text, "_xlfn.LAMBDA(_xlpm.x,_xlpm.x*2)")
        self.assertEqual(names["Kept"].text, "SUM(_xlfn._xlws.FILTER(Values!$A$1:$A$4,Values!$A$1:$A$4>0))")
        self.assertEqual(names["Sorted"].text, "_xlfn._xlws.SORT(Values!$A$1:$A$4)")
        self.assertEqual(names["Secret"].text, '"R&D"')
        self.assertEqual(names["Secret"].get("hidden"), "1")
        self.assertEqual(names["Données"].get("comment"), "R&D <notes>")
        rules = list(b.sheets["Styles"].iter(M + "cfRule"))
        self.assertEqual(rules[2].find(M + "formula").text, "_xlfn.IFNA(A6,0)>0")

    def test_outlines_hidden_rows_and_columns(self):
        ws = self.book.sheets["Values"]
        fmt = child(ws, "sheetFormatPr")
        self.assertEqual((fmt.get("outlineLevelRow"), fmt.get("outlineLevelCol")), ("2", "1"))
        rows = {r.get("r"): r for r in child(ws, "sheetData")}
        self.assertEqual([(rows[k].get("outlineLevel"), rows[k].get("hidden")) for k in ("3", "4", "5")],
                         [("2", "1")] * 3)
        self.assertEqual((rows["6"].get("outlineLevel"), rows["6"].get("collapsed")), ("1", "1"))
        cols = {c.get("min"): c for c in child(ws, "cols")}
        self.assertEqual((cols["4"].get("outlineLevel"), cols["5"].get("collapsed")), ("1", "1"))
        self.assertEqual(cols["6"].get("hidden"), "1")
        self.assertEqual((cols["7"].get("bestFit"), cols["7"].get("width"), cols["7"].get("customWidth")),
                         ("1", "14.5", "1"))
        self.assertEqual(child(ws, "dimension").get("ref"), "A1:Z50")             # Z50 is styled, with no value
        self.assertEqual([m.get("ref") for m in ws.iter(M + "mergeCell")], ["D20:E21", "J1:K1200"])
        sel = ws.find(M + "sheetViews")[0].findall(M + "selection")
        self.assertEqual([(s.get("activeCell"), s.get("sqref")) for s in sel], [("B2", "B2:C4")])

    def test_colours_borders_and_alignment(self):
        b = self.book
        font = b.font("Styles", "A1")
        self.assertEqual([c.tag.replace(M, "") for c in font],
                         ["b", "i", "strike", "condense", "extend", "outline", "shadow", "u", "vertAlign", "sz",
                          "color", "name", "family", "charset", "scheme"][1:])
        color = child(font, "color")
        self.assertEqual((color.get("theme"), color.get("tint"), color.get("rgb")), ("4", "-0.25", None))
        self.assertEqual(child(font, "vertAlign").get("val"), "superscript")
        self.assertEqual(child(font, "u").get("val"), "double")
        fill = b.fill("Styles", "A2").find(M + "patternFill")
        self.assertEqual(fill.get("patternType"), "lightGrid")
        self.assertEqual([c.tag.replace(M, "") for c in fill], ["fgColor", "bgColor"])
        self.assertEqual((fill[0].get("indexed"), fill[1].get("theme"), fill[1].get("tint")), ("22", "1", "0.5"))
        border = b.border("Styles", "A3")
        self.assertEqual((border.get("diagonalUp"), border.get("diagonalDown")), ("1", "1"))
        self.assertEqual([c.tag.replace(M, "") for c in border], ["left", "right", "top", "bottom", "diagonal"])
        self.assertEqual(border.find(M + "diagonal").get("style"), "thin")
        self.assertEqual(border.find(M + "right").find(M + "color").get("auto"), "1")
        al = b.xf("Styles", "A4").find(M + "alignment")
        self.assertEqual((al.get("textRotation"), al.get("shrinkToFit"), al.get("readingOrder")), ("45", "1", "1"))
        al = b.xf("Styles", "A5").find(M + "alignment")
        self.assertEqual((al.get("textRotation"), al.get("justifyLastLine")), ("255", "1"))
        tab = child(child(b.sheets["Model's view"], "sheetPr"), "tabColor")
        self.assertEqual((tab.get("theme"), tab.get("tint")), ("5", "0.4"))
        self.assertEqual([c.tag.replace(M, "") for c in child(b.sheets["Model's view"], "sheetPr")],
                         ["tabColor", "outlinePr", "pageSetUpPr"])

    def test_conditional_formats_of_every_kind(self):
        rules = list(self.book.sheets["Styles"].iter(M + "cfRule"))
        self.assertEqual([r.get("type") for r in rules],
                         ["cellIs", "cellIs", "expression", "containsText", "top10", "aboveAverage",
                          "duplicateValues", "containsBlanks", "timePeriod"])
        self.assertEqual([r.get("priority") for r in rules], [str(i) for i in range(1, 10)])
        self.assertEqual((rules[0].get("operator"), rules[0].get("stopIfTrue")), ("between", "1"))
        self.assertEqual([f.text for f in rules[0].iter(M + "formula")], ["0", "1"])
        self.assertEqual(rules[1].get("operator"), "greaterThan")
        self.assertEqual((rules[3].get("operator"), rules[3].get("text")), ("containsText", "OK"))
        self.assertEqual((rules[4].get("rank"), rules[4].get("percent"), rules[4].get("bottom")), ("2", "1", "1"))
        self.assertEqual((rules[5].get("aboveAverage"), rules[5].get("equalAverage"), rules[5].get("stdDev")),
                         ("0", "1", "1"))
        self.assertEqual(rules[8].get("timePeriod"), "lastMonth")
        dxfs = self.book.styles.find(M + "dxfs")
        rich = dxfs[int(rules[0].get("dxfId"))]
        self.assertEqual([c.tag.replace(M, "") for c in rich], ["font", "numFmt", "fill", "alignment", "border"])
        self.assertEqual(rich.find(M + "numFmt").get("formatCode"), "0.0%")
        self.assertEqual([c.tag.replace(M, "") for c in rich.find(M + "border")],
                         ["left", "right", "top", "bottom", "diagonal", "vertical"])
        explicit = next(self.book.sheets["Cover"].iter(M + "cfRule"))           # names a dxf first used later
        late = dxfs[int(explicit.get("dxfId"))]
        self.assertEqual(late.find(M + "font").find(M + "color").get("rgb"), "FF7030A0")

    def test_printing_on_a_sheet_whose_name_needs_quotes(self):
        names = {(d.get("name"), d.get("localSheetId")): d.text for d in self.book.workbook.iter(M + "definedName")}
        self.assertEqual(names[("_xlnm.Print_Area", "1")], "'Model''s view'!$A$1:$H$40")
        self.assertEqual(names[("_xlnm.Print_Titles", "1")], "'Model''s view'!$A:$B,'Model''s view'!$1:$2")
        self.assertEqual(names[("Local", "1")], "'Model''s view'!$A$1")
        ws = self.book.sheets["Model's view"]
        hf = child(ws, "headerFooter")
        self.assertEqual({k: hf.get(k) for k in ("differentOddEven", "differentFirst", "scaleWithDoc",
                                                 "alignWithMargins")},
                         {"differentOddEven": "1", "differentFirst": "1", "scaleWithDoc": "0", "alignWithMargins": "1"})
        self.assertEqual(hf.find(M + "oddHeader").text, '&L&"Arial,Bold"&12 &K1F4E78AT&&T Inc.&R&D &T')
        self.assertEqual([c.tag.replace(M, "") for c in hf],
                         ["oddHeader", "oddFooter", "evenHeader", "evenFooter", "firstHeader", "firstFooter"])
        ps = child(ws, "pageSetup")
        self.assertEqual({k: ps.get(k) for k in ("paperSize", "scale", "firstPageNumber", "useFirstPageNumber",
                                                 "pageOrder", "orientation", "blackAndWhite", "draft",
                                                 "cellComments", "errors", "horizontalDpi", "verticalDpi", "copies")},
                         {"paperSize": "9", "scale": "90", "firstPageNumber": "3", "useFirstPageNumber": "1",
                          "pageOrder": "overThenDown", "orientation": "portrait", "blackAndWhite": "1", "draft": "0",
                          "cellComments": "atEnd", "errors": "blank", "horizontalDpi": "300", "verticalDpi": "300",
                          "copies": "2"})
        po = child(ws, "printOptions")
        self.assertEqual((po.get("headings"), po.get("gridLines"), po.get("verticalCentered")), ("1", "1", "1"))
        view = ws.find(M + "sheetViews")[0]
        self.assertIsNone(view.find(M + "pane"))
        self.assertEqual([s.get("pane") for s in view.findall(M + "selection")], [None])

    def test_freeze_set_twice_keeps_one_selection_per_pane(self):
        view = self.book.sheets["Cover"].find(M + "sheetViews")[0]
        pane = view.find(M + "pane")
        self.assertEqual((pane.get("xSplit"), pane.get("ySplit"), pane.get("topLeftCell")), ("2", "2", "C3"))
        sels = view.findall(M + "selection")
        self.assertEqual([(s.get("pane"), s.get("activeCell"), s.get("sqref")) for s in sels],
                         [("topRight", None, None), ("bottomLeft", None, None), ("bottomRight", "C3", "C3")])

    def test_text_paths_are_escaped_and_cleaned(self):
        b = self.book
        self.assertEqual(b.value("Values", "C1"), "carriage\r\nreturn")             # &#13; keeps the \r
        self.assertEqual(b.value("Values", "C2"), "non-characters")
        self.assertEqual((b.cell("Values", "B17").get("t"), b.value("Values", "B17")), ("str", "A & B <x>\r\n"))
        self.assertIn(b"<v>A &amp; B &lt;x&gt;&#13;\n</v>", b.parts[b.sheet_parts["Values"]])
        self.assertEqual((b.cell("Values", "B18").get("t"), b.value("Values", "B18")), ("e", "#SPILL!"))
        self.assertEqual((b.value("Cover", "D6"), b.xf("Cover", "D6").get("quotePrefix")), ("0000104169", "1"))

    def test_theme_colours_come_with_the_office_theme(self):
        theme = self.book.xml["xl/theme/theme1.xml"]
        elements = theme.find(A + "themeElements")
        colors = {local(c.tag): c[0].get("val") for c in elements.find(A + "clrScheme")}
        self.assertEqual([colors[k] for k in ("accent1", "accent2", "accent5", "accent6", "hlink")],
                         ["4472C4", "ED7D31", "5B9BD5", "70AD47", "0563C1"])
        fonts = elements.find(A + "fontScheme")
        self.assertEqual([fonts.find(A + f).find(A + "latin").get("typeface") for f in ("majorFont", "minorFont")],
                         ["Calibri Light", "Calibri"])
        rels = [r for r in self.book.xml["xl/_rels/workbook.xml.rels"] if r.get("Type") == _NSR + "theme"]
        self.assertEqual([r.get("Target") for r in rels], ["theme/theme1.xml"])
        self.assertNotIn("xl/theme/theme1.xml", Book(sample_workbook().to_bytes()).parts)   # RGB colours only

    def test_document_properties_and_calculation(self):
        core = self.book.xml["docProps/core.xml"]
        got = {local(c.tag): c.text for c in core}
        self.assertEqual(got["title"], "Features")
        self.assertEqual(got["created"], "2026-11-28T12:00:00Z")
        self.assertEqual(got["lastPrinted"], "2026-11-27T09:30:00Z")
        self.assertEqual(got["language"], "en-US")
        calc = child(self.book.workbook, "calcPr")
        self.assertEqual({k: calc.get(k) for k in ("iterate", "iterateCount", "iterateDelta", "forceFullCalc",
                                                   "concurrentCalc")},
                         {"iterate": "1", "iterateCount": "50", "iterateDelta": "0.0001", "forceFullCalc": "1",
                          "concurrentCalc": "0"})


class XlsxFormulaTest(unittest.TestCase):
    """M1 and M2: prefixes for newer functions, and text that must not become a formula."""

    def test_every_excel_2010_to_2019_function_gets_xlfn(self):
        for name in MS_FUTURE_2010_2019:
            self.assertEqual(xlsx._formula("=%s(1)" % name), "_xlfn.%s(1)" % name, name)
            self.assertEqual(xlsx._formula("=%s(1)" % name.lower()), "_xlfn.%s(1)" % name, name)

    def test_every_excel_365_function_gets_xlfn(self):
        for name in MS_FUTURE_365:
            if name in ("LET", "LAMBDA"):
                continue
            self.assertEqual(xlsx._formula("=%s(A1)" % name), "_xlfn.%s(A1)" % name, name)

    def test_filter_and_sort_get_xlws(self):
        for name in MS_XLWS:
            for given in ("=%s(A1:A3)", "=_xlfn.%s(A1:A3)", "=_xlfn._xlws.%s(A1:A3)", "=%s (A1:A3)"):
                text = given % name.lower()
                self.assertEqual(xlsx._formula(text).replace(" ", ""), "_xlfn._xlws.%s(A1:A3)" % name, text)
        self.assertEqual(xlsx._formula("=SORTBY(A1:A3,B1:B3)"), "_xlfn.SORTBY(A1:A3,B1:B3)")

    def test_let_and_lambda_names_get_xlpm(self):
        f = xlsx._formula
        self.assertEqual(f("=LET(x,2,x*3)"), "_xlfn.LET(_xlpm.x,2,_xlpm.x*3)")
        self.assertEqual(f("=LET(x, 2, y, x+1, x*y)"), "_xlfn.LET(_xlpm.x, 2, _xlpm.y, _xlpm.x+1, _xlpm.x*_xlpm.y)")
        self.assertEqual(f("=LET(x,1,x)+x"), "_xlfn.LET(_xlpm.x,1,_xlpm.x)+x")           # out of scope after LET
        self.assertEqual(f("=LET(x,x,x)"), "_xlfn.LET(_xlpm.x,x,_xlpm.x)")               # not in scope in its own value
        self.assertEqual(f('=LET(x,"x",x&"x")'), '_xlfn.LET(_xlpm.x,"x",_xlpm.x&"x")')    # strings untouched
        self.assertEqual(f("=LET(rate,5%,RATE(10,-100,rate))"), "_xlfn.LET(_xlpm.rate,5%,RATE(10,-100,_xlpm.rate))")
        self.assertEqual(f("=LET(sq,LAMBDA(v,v*v),sq(3))"),
                         "_xlfn.LET(_xlpm.sq,_xlfn.LAMBDA(_xlpm.v,_xlpm.v*_xlpm.v),_xlpm.sq(3))")
        self.assertEqual(f("=LAMBDA(a,b,a+b)(1,2)"), "_xlfn.LAMBDA(_xlpm.a,_xlpm.b,_xlpm.a+_xlpm.b)(1,2)")
        self.assertEqual(f("=LET(Données,1,Données+Sheet1!x)"), "_xlfn.LET(_xlpm.Données,1,_xlpm.Données+Sheet1!x)")
        self.assertEqual(f("=_xlfn.LET(_xlpm.x,1,_xlpm.x)"), "_xlfn.LET(_xlpm.x,1,_xlpm.x)")   # idempotent
        for bad in ("=LET(1,2,3)", "=LET(a1,2,a1)", "=LET(r,2,r)", "=LET(x,1)", "=LAMBDA(x+1,2)"):
            with self.assertRaises(ValueError, msg=bad):
                f(bad)

    def test_functions_in_the_original_list_get_no_prefix(self):
        for name in NOT_FUTURE:
            self.assertEqual(xlsx._formula("=%s(1)" % name), "%s(1)" % name, name)
        self.assertEqual(xlsx._formula("=MY.IFNA(1)+COUNTIFS(A:A,1)+DAYS360(A1,B1)+DAYS(A1,B1)"),
                         "MY.IFNA(1)+COUNTIFS(A:A,1)+DAYS360(A1,B1)+_xlfn.DAYS(A1,B1)")
        self.assertEqual(xlsx._formula("=IFNA+Sheet1!IFNA(1)"), "IFNA+Sheet1!IFNA(1)")    # names, not calls

    def test_the_module_list_is_microsofts_list(self):
        self.assertEqual(xlsx._FUTURE, FUTURE_ORACLE)                   # every name, with its prefix
        self.assertEqual(len(XLSXWRITER_FUTURE), 155)
        self.assertEqual(set(MS_FUTURE_2010_2019) | set(MS_FUTURE_365) | set(MS_XLWS), ALL_FUTURE)
        self.assertEqual({n for n, p in FUTURE_ORACLE.items() if p != "_xlfn."}, set(MS_XLWS))
        self.assertEqual(set(xlsx._SPILLING), set(MS_SPILLING))
        self.assertTrue(set(MS_SPILLING) <= ALL_FUTURE)

    def test_spilling_functions_are_refused_in_cells_and_allowed_in_names(self):
        ws = Workbook().active
        for name in MS_SPILLING:
            with self.assertRaises(NotImplementedError, msg=name):
                ws["A1"] = "=SUM(%s(B1:B3))" % name
        for text in ("=A1#", "=@A1:A3"):
            with self.assertRaises(NotImplementedError):
                ws["A1"] = text
        ws["A1"] = '=COUNTIF(B1:B3,"FILTER(")'                         # in a string, not a call
        self.assertEqual(ws["A1"].data_type, "f")

    def test_text_that_cannot_be_a_formula_is_refused_with_the_cell_named(self):
        ws = Workbook().active
        for text in ("=> see note 3", "==A1", "= 15% of sales", "=1st quarter", "=5 years of data", "=SUM(A1",
                     "=A1)", "=A1+", '="open', "='open", "=1,000 units", "=A1;B1", "= ", "=*2", "=A1 *",
                     "=(,1)", "={1,2", "=A1!", "=[1]Sheet1!A1", "=A1 ~ B1", '=A1 "x"',
                     # review 2, m5: what Excel cannot read either
                     "=$A$0", "=A1048577", "=XFE1", "=SUM(A1:XFE2)", "=Sheet1!$A$0", "=$XFE:$XFE", "=1:1048577",
                     "=Table1[Col]", "=Table1[[#Headers],[Col]]", "={A1,B1}", "={1,2;3}", "={1,,2}", "=A1!B1",
                     "=R1C1!A1", "='C:\\x\\[B.xlsx]S'!A1", "=SUM(1)(2)", "=(1)(2)", "=SUM (A1)", "=IFNA (A1,0)",
                     "=$A$1$"):
            with self.assertRaises(ValueError, msg=text) as caught:
                ws["C7"] = text
            self.assertIn("C7", str(caught.exception))
            self.assertIn("set_text", str(caught.exception))
        for text in ("=A1 B1", "=SUM(A1:A3) / 2", "=-(A1)", "=IF(A1,,B1)", "=SUM()", "={1,2;3,4}", "=A1:B2 C3:D4",
                     '="a"&"b"', "=TRUE", "=#N/A", "=IFERROR(A1,#REF!)", "=SUMPRODUCT(--ISERROR(A1:A3))", "=1E+5",
                     "=.5", "=5%", "=SUM(A:A)", "=SUM(1:1)", "=SUM('My Sheet'!A1:B2)", "=Données*2", "=A1\n+B1",
                     "=Sheet1:Sheet3!A1", "=LAMBDA(x,x*2)(3)", "=LET(f,LAMBDA(x,x*2),f)(3)",
                     "=IF(A1>0,\"a;b\",'x;y'!A1)", "=XFD1048576", "=SUM($A$1:$XFD$1048576)", "=SUM($A:$XFD)",
                     "=SUM(1:1048576)",
                     "='A1'!B1", '={1,-2.5;"a",TRUE}', "={#N/A,FALSE}", "=A1:B5 (B2:C6)", "=LOG10(100)",
                     "=SUM(Sheet1!A1, 'My Sheet'!$B$2)"):
            ws["C8"] = text
            self.assertEqual(ws["C8"].data_type, "f", text)

    def test_set_text_and_data_type_keep_text_as_text(self):
        wb = Workbook()
        ws = wb.active
        ws["A1"].set_text("= 15% of sales")
        ws.cell(2, 1, "=SUM(A1:A3)", data_type="s")
        ws["A3"] = "=1+1"
        ws["A3"].data_type = "s"                                       # as openpyxl
        ws["A4"].set_text("#N/A")
        ws["A5"].set_text("=")
        ws["A6"] = "plain"
        ws["A7"].set_text("'=leading apostrophe")
        for ref in ("A1", "A2", "A3", "A4", "A5"):
            self.assertEqual(ws[ref].data_type, "s", ref)
        self.assertEqual([ws[r].quotePrefix for r in ("A1", "A2", "A3", "A4", "A5", "A6", "A7")],
                         [True, True, True, True, True, False, False])
        ws["A1"].quotePrefix = False
        with self.assertRaises(TypeError):
            ws["A8"].set_text(5)
        with self.assertRaises(ValueError):
            ws.cell(9, 1, "x", data_type="f")
        with self.assertRaises(ValueError):
            ws["A6"].data_type = "n"
        ws["B1"] = 5
        with self.assertRaises(ValueError):
            ws["B1"].data_type = "s"                                   # a number is not text
        book = Book(wb.to_bytes())
        for ref, text in (("A1", "= 15% of sales"), ("A2", "=SUM(A1:A3)"), ("A3", "=1+1"), ("A4", "#N/A")):
            c = book.cell("Sheet", ref)
            self.assertEqual((c.get("t"), book.value("Sheet", ref), c.find(M + "f")), ("s", text, None))
        self.assertIsNone(book.xf("Sheet", "A1").get("quotePrefix"))
        self.assertEqual(book.xf("Sheet", "A2").get("quotePrefix"), "1")
        self.assertEqual(ws["A2"].value, "=SUM(A1:A3)")

    def test_prefixes_in_every_formula_the_file_holds(self):
        wb = Workbook()
        ws = wb.active
        ws.conditional_formatting.add("A1", FormulaRule(formula=["=IFNA(A1,0)>CONCAT(1)"], font=Font(bold=True)))
        dv = DataValidation(type="custom", formula1="=XOR(A1>0,A2>0)")
        ws.add_data_validation(dv)
        dv.add("A1")
        wb.defined_names["G"] = DefinedName("G", attr_text="=MAXIFS(Sheet!$A:$A,Sheet!$B:$B,1)")
        book = Book(wb.to_bytes())
        self.assertEqual(next(book.sheets["Sheet"].iter(M + "formula")).text, "_xlfn.IFNA(A1,0)>_xlfn.CONCAT(1)")
        self.assertEqual(next(book.sheets["Sheet"].iter(M + "formula1")).text, "_xlfn.XOR(A1>0,A2>0)")
        self.assertEqual(next(book.workbook.iter(M + "definedName")).text, "_xlfn.MAXIFS(Sheet!$A:$A,Sheet!$B:$B,1)")
        wb.defined_names["Bad"] = DefinedName("Bad", attr_text="LET(1,2,3)")
        with self.assertRaises(ValueError) as caught:
            wb.to_bytes()
        self.assertIn("Bad", str(caught.exception))

    def test_xstring_text_keeps_a_literal_escape_where_readers_agree(self):
        """Cell text and text attributes keep an _xHHHH_ run as typed (escaped as _x005F_), in upper or
        lower case hex; Excel and LibreOffice decode them alike."""
        wb = Workbook()
        ws = wb.active
        ws["A1"] = "_x0042_ and _x00e9_"
        ws.oddHeader.center.text = "_x0043_"
        dv = DataValidation(type="list", formula1='"a,b"', prompt="_x0044_")
        ws.add_data_validation(dv)
        dv.add("A2")
        wb.defined_names["N"] = DefinedName("N", attr_text="Sheet!$A$1", comment="_x0045_")
        book = Book(wb.to_bytes())
        root = book.sheets["Sheet"]
        self.assertEqual(book.value("Sheet", "A1"), "_x005F_x0042_ and _x005F_x00e9_")
        self.assertEqual(child(root, "headerFooter")[0].text, "&C_x005F_x0043_")
        self.assertEqual(next(root.iter(M + "dataValidation")).get("prompt"), "_x005F_x0044_")
        self.assertEqual(next(book.workbook.iter(M + "definedName")).get("comment"), "_x005F_x0045_")

    def test_an_escape_run_is_refused_where_readers_disagree(self):
        """review 3, m3: LibreOffice does not decode _xHHHH_ in a formula or a cached text value, and
        decodes it in sheet and defined-name attributes but not in the formulas naming them. So a run in
        a formula, a cached text value, a sheet name or a defined name is refused, in either case of hex."""
        wb = Workbook()
        ws = wb.active
        for text in ('="_x0042_"', '=LEN("_x0041_")', "='Q_x0031_'!A1+1", "=Note_x0031_", '=IFNA(1/0,"_x00e9_")'):
            with self.assertRaisesRegex(ValueError, "B1.*_xHHHH_", msg=text):
                ws["B1"] = text
        ws["B2"] = '="_"&"x0041_"'                                    # the way round it
        with self.assertRaisesRegex(ValueError, "B3: cached text.*_xHHHH_"):
            ws["B3"] = '="a"'
            ws["B3"].cached_value = "_x0041_"
        for title in ("Q_x0031_", "_x00e9_"):
            with self.assertRaisesRegex(ValueError, "sheet name.*_xHHHH_"):
                ws.title = title
            with self.assertRaisesRegex(ValueError, "sheet name.*_xHHHH_"):
                wb.create_sheet(title)
        with self.assertRaisesRegex(ValueError, "defined name.*_xHHHH_"):
            DefinedName("Note_x0031_", attr_text="Sheet!$A$1")
        name = DefinedName("Note", attr_text="Sheet!$A$1")
        wb.defined_names.add(name)
        name.name = "Note_x0031_"
        with self.assertRaisesRegex(ValueError, "defined name.*_xHHHH_"):
            wb.to_bytes()
        name.name = "Note"
        wb.to_bytes()
        for where, add in (
                ("a validation", lambda b: b.active.add_data_validation(
                    DataValidation(type="custom", formula1='"_x0041_"=A1', sqref="C1"))),
                ("a conditional format", lambda b: b.active.conditional_formatting.add(
                    "C2", FormulaRule(formula=['C2="_x0041_"'], font=Font(bold=True)))),
                ("a defined name", lambda b: b.defined_names.add(DefinedName("Text", attr_text='"_x0041_"')))):
            other = Workbook()
            add(other)
            with self.assertRaisesRegex(ValueError, "_xHHHH_", msg=where):
                other.to_bytes()


class XlsxValueTest(CheckedTest):
    """M3 and the value rules: numbers are numbers on every Python version."""

    def test_int_and_float_subclasses_are_written_as_numbers(self):
        wb = Workbook()
        ws = wb.active
        ws["A1"], ws["A2"], ws["A3"], ws["A4"] = Level.LOW, Level.HIGH, Flags.A, Ratio.HALF
        ws["A5"] = "=A1"
        ws["A5"].cached_value = Level.HIGH
        ws["A6"] = Shown(-3)
        ws.column_dimensions["A"].width = Level.LOW
        ws.page_setup.copies = Shown(2)
        book = self.assertValidFile(wb.to_bytes())
        self.assertEqual([book.value("Sheet", "A%d" % r) for r in range(1, 7)], ["1", "-2", "4", "0.5", "-2", "-3"])
        self.assertEqual(child(book.sheets["Sheet"], "cols")[0].get("width"), "1")
        self.assertEqual(child(book.sheets["Sheet"], "pageSetup").get("copies"), "2")
        self.assertEqual(xlsx._num(Level.HIGH), "-2")
        self.assertEqual(xlsx._num(Shown(7)), "7")
        self.assertEqual(xlsx._num(-7), "-7")

    def test_cached_values_are_checked_when_set(self):
        ws = Workbook().active
        ws["B2"] = "=1/3"
        for bad, kind in ((float("nan"), ValueError), (object(), TypeError), ("x" * 32768, ValueError)):
            with self.assertRaises(kind) as caught:
                ws["B2"].cached_value = bad
            self.assertIn("B2", str(caught.exception))
        ws["B3"] = 4
        ws["B3"].cached_value = 4                     # ignored on a cell without a formula, as documented
        book = Book(ws.parent.to_bytes())
        self.assertEqual(book.value("Sheet", "B3"), "4")

    def test_dimension_settings_are_checked_when_set(self):
        ws = Workbook().active
        ws.column_dimensions["B"].width = "12.5"
        ws.row_dimensions[3].height = "20"
        self.assertEqual((ws.column_dimensions["B"].width, ws.row_dimensions[3].height), (12.5, 20.0))
        for bad in ("wide", 256, -1, True):
            with self.assertRaises(ValueError):
                ws.column_dimensions["C"].width = bad
        for bad in ("tall", 410):
            with self.assertRaises(ValueError) as caught:
                ws.row_dimensions[4].height = bad
            self.assertIn("row 4", str(caught.exception))
        for bad in (8, 9, -1):
            with self.assertRaises(ValueError):
                ws.row_dimensions[5].outline_level = bad
            with self.assertRaises(ValueError):
                ws.column_dimensions["D"].outline_level = bad
        with self.assertRaises(ValueError):
            ws.row_dimensions.group(1, 3, outline_level=9)
        ws.row_dimensions[6].outline_level = 7

    def test_style_arguments_are_checked_plainly(self):
        self.assertEqual(Font(family="2").family, 2)
        self.assertEqual(Color(indexed="10").indexed, 10)
        for build in (lambda: Font(family="x"), lambda: Font(family=15), lambda: Font(charset=300),
                      lambda: Color(indexed=99), lambda: Color(theme=12), lambda: Color(rgb="00FF00", tint=2),
                      lambda: Font(name="N" * 32), lambda: Font(scheme="other"), lambda: Alignment(text_rotation=200),
                      lambda: Alignment(indent="many")):
            with self.assertRaises(ValueError):
                build()

    def test_style_copy_takes_openpyxl_short_names(self):
        base = Font(name="Arial", size=10)
        self.assertEqual((base.copy(b=True).bold, base.copy(i=True).italic, base.copy(sz=14).size,
                          base.copy(u="single").underline, base.copy(strikethrough=True).strike),
                         (True, True, 14, "single", True))
        fill = PatternFill("solid", start_color="FF0000")
        self.assertEqual(fill.copy(start_color="00FF00").fgColor.rgb, "FF00FF00")
        self.assertEqual(fill.copy(fill_type="gray125").patternType, "gray125")
        self.assertEqual(Side(style="thin").copy(border_style="thick").style, "thick")
        self.assertTrue(Alignment().copy(wrap_text=True).wrapText)
        self.assertEqual(Color(indexed=3).copy(index=5).indexed, 5)
        with self.assertRaises(TypeError):
            base.copy(b=True, bold=False)

    def test_merged_cells_refuse_a_value_off_the_anchor(self):
        ws = Workbook().active
        ws["B3"] = "gone"
        ws.merge_cells("A2:C4")
        self.assertIsNone(ws["B3"].value)
        ws["A2"] = "anchor"
        for ref in ("B2", "A3", "C4"):
            with self.assertRaises(ValueError):
                ws[ref] = 1
        ws["B3"].font = Font(bold=True)                 # styles are still allowed
        ws["D4"] = "outside"
        ws.merge_cells("A100:B2200")                    # taller than the row index
        with self.assertRaises(ValueError):
            ws["B1500"] = 1
        ws.unmerge_cells("A2:C4")
        ws["B3"] = "back"
        ws.unmerge_cells("A100:B2200")
        ws["B1500"] = 1

    def test_large_sheets_merge_and_append_in_linear_time(self):
        import time
        ws = Workbook().active
        for r in range(1, 20001):
            ws.append([r, r * 2, "x"])
        start = time.time()
        for r in range(1, 1001):
            ws.merge_cells(start_row=r * 3, start_column=5, end_row=r * 3, end_column=6)
        self.assertLess(time.time() - start, 5)                       # it took 12 s when merges scanned every cell
        self.assertEqual(ws.max_row, 20000)
        self.assertEqual(ws.max_column, 3)
        self.assertEqual(ws.cell(20000, 2).value, 40000)

    def test_api_reads_like_openpyxl(self):
        ws = Workbook().active
        self.assertEqual(list(ws.iter_rows()), [])
        ws.append([1, "two", None])                                 # as openpyxl, None still makes C1
        ws.append(["=A1*2"])
        self.assertEqual((ws.max_row, ws.max_column, ws.min_row, ws.min_column), (2, 3, 1, 1))
        self.assertEqual(list(ws.iter_rows(values_only=True)), [(1, "two", None), ("=A1*2", None, None)])
        self.assertEqual([c.coordinate for c in ws[1]], ["A1", "B1", "C1"])
        self.assertEqual([[c.coordinate for c in row] for row in ws["A1:B2"]], [["A1", "B1"], ["A2", "B2"]])
        self.assertEqual(ws.calculate_dimension(), "A1:C2")
        ws.append([7])
        self.assertEqual(ws["A3"].value, 7)
        ws.print_area = "A:C"
        self.assertEqual(ws.print_area, "'Sheet'!$A:$C")
        dv = DataValidation(type="whole", formula1="0", sqref="A:A")
        self.assertEqual(dv.sqref, "A1:A1048576")


class XlsxViewTest(CheckedTest):
    """M4 and MINOR 13: freeze panes and selections."""

    def selections(self, ws):
        return [(s.pane, s.activeCell, s.sqref) for s in ws.sheet_view.selection]

    def test_freeze_each_way_then_again_then_clear(self):
        wb = Workbook()
        ws = wb.active
        ws.freeze_panes = "B2"
        self.assertEqual(self.selections(ws), [("topRight", None, None), ("bottomLeft", None, None),
                                               ("bottomRight", "A1", "A1")])
        ws.sheet_view.selection[-1].activeCell = ws.sheet_view.selection[-1].sqref = "D9"
        ws.freeze_panes = "C3"
        self.assertEqual(self.selections(ws), [("topRight", None, None), ("bottomLeft", None, None),
                                               ("bottomRight", "D9", "D9")])
        ws.freeze_panes = "A4"
        self.assertEqual((self.selections(ws), ws.sheet_view.pane.activePane), ([("bottomLeft", "D9", "D9")],
                                                                                "bottomLeft"))
        ws.freeze_panes = "E1"
        self.assertEqual((self.selections(ws), ws.sheet_view.pane.xSplit, ws.sheet_view.pane.ySplit),
                         ([("topRight", "D9", "D9")], 4, None))
        self.assertValidFile(wb.to_bytes())
        ws.freeze_panes = None
        self.assertEqual((self.selections(ws), ws.sheet_view.pane, ws.freeze_panes), ([(None, "D9", "D9")], None, None))
        book = self.assertValidFile(wb.to_bytes())
        view = book.sheets["Sheet"].find(M + "sheetViews")[0]
        self.assertEqual([(s.get("pane"), s.get("activeCell")) for s in view], [(None, "D9")])
        ws.freeze_panes = "B2"
        ws.freeze_panes = "A1"                                         # A1 is no freeze
        self.assertEqual(self.selections(ws), [(None, "D9", "D9")])
        ws.freeze_panes = ws["C5"]
        self.assertEqual(ws.freeze_panes, "C5")
        self.assertValidFile(wb.to_bytes())

    def test_a_selection_set_by_hand_is_checked(self):
        for selection in ([Selection(pane="bottomRight")],
                          [Selection(), Selection()],
                          [Selection(pane=p) for p in ("topLeft", "topRight", "bottomLeft", "bottomRight", "topLeft")],
                          [Selection(pane="middle")]):
            wb = Workbook()
            wb.active.sheet_view.selection = selection
            with self.assertRaises(ValueError):
                wb.to_bytes()
        wb = Workbook()
        wb.active.freeze_panes = "A2"
        wb.active.sheet_view.selection.append(Selection(pane="topRight"))
        with self.assertRaises(ValueError):
            wb.to_bytes()
        wb = Workbook()
        wb.active.freeze_panes = "A2"
        wb.active.sheet_view.pane.activePane = "bottomRight"
        with self.assertRaises(ValueError):
            wb.to_bytes()


class XlsxLimitsTest(CheckedTest):
    """The MINOR findings: limits refused with plain messages, links escaped, saves that clean up."""

    def refuses(self, build, *words):
        wb = Workbook()
        with self.assertRaises(ValueError) as caught:
            build(wb)
            wb.to_bytes()
        for word in words:
            self.assertIn(word, str(caught.exception))

    def test_limits_excel_would_repair(self):
        def breaks(wb):
            wb.active.row_breaks.append(Break(id=1048576))
        self.refuses(breaks, "1048575")
        self.refuses(lambda wb: wb.active.col_breaks.append(Break(id=16384)), "16383")

        def mutated_break(wb):
            b = Break(id=5)
            wb.active.row_breaks.append(b)
            b.id = 2000000
        self.refuses(mutated_break, "Sheet")

        def list_without_formula(wb):
            dv = DataValidation(type="list")
            wb.active.add_data_validation(dv)
            dv.add("A1")
        self.refuses(list_without_formula, "formula1", "A1")

        def cellis_without_operator(wb):
            wb.active.conditional_formatting.add("A1", Rule(type="cellIs", formula=["1"], dxf=OK_DXF))
        self.refuses(cellis_without_operator, "operator", "A1")

        def between_with_one_formula(wb):
            wb.active.conditional_formatting.add("A1", Rule(type="cellIs", operator="between", formula=["1"],
                                                            dxf=OK_DXF))
        self.refuses(between_with_one_formula, "2 formulas")

        def expression_without_formula(wb):
            wb.active.conditional_formatting.add("A1", Rule(type="expression", dxf=OK_DXF))
        self.refuses(expression_without_formula, "one formula")

        def missing_dxf(wb):
            wb.active.conditional_formatting.add("A1", Rule(type="expression", formula=["TRUE"], dxfId=3))
        self.refuses(missing_dxf, "missing format")

        def many_formats(wb):
            for i in range(251):
                wb.active.cell(i + 1, 1, i).number_format = "0.%s" % ("0" * (i % 30 + 1)) + "_)" * (i // 30 + 1)
        self.refuses(many_formats, "number formats")

        def long_header(wb):
            wb.active.oddHeader.center.text = "\U0001F600" * 128          # 256 UTF-16 units
        self.refuses(long_header, "255")

        def long_link(wb):
            wb.active["A1"].hyperlink = "https://example.com/" + "a" * 2060
        self.refuses(long_link, "2079", "A1")
        for name in ("TRUE", "false"):
            with self.assertRaises(ValueError):
                DefinedName(name, attr_text="1")
        with self.assertRaises(ValueError):
            DataValidation(type="list", prompt="\U0001F600" * 128)
        with self.assertRaises(ValueError):
            Font(name="\U0001F600" * 16)
        wb = Workbook()
        wb.active.oddHeader.center.text = "x" * 253                      # with the &C code, 255 in all
        self.assertValidFile(wb.to_bytes())
        wb.active.oddHeader.center.text = "x" * 254
        with self.assertRaises(ValueError):
            wb.to_bytes()

    def test_cell_format_limit(self):
        table = xlsx._StyleTable(Workbook())
        table.xfs.extend([None] * (xlsx.MAX_CELL_FORMATS - len(table.xfs)))
        cell = Workbook().active["A1"]
        cell.number_format = "0.000"
        with self.assertRaises(ValueError):
            table.xf_id(cell)

    def test_header_codes(self):
        wb = Workbook()
        ws = wb.active
        ws.oddHeader.left.text = escape_header_footer("R&D at AT&T")
        ws.oddHeader.center.text, ws.oddHeader.center.font = "Title", "Arial,Bold Italic"
        ws.oddHeader.center.size, ws.oddHeader.center.color = "14", "#C00000"
        ws.oddFooter.right.text = "Page &P of &N"
        book = self.assertValidFile(wb.to_bytes())
        hf = child(book.sheets["Sheet"], "headerFooter")
        self.assertEqual(hf.find(M + "oddHeader").text, '&LR&&D at AT&&T&C&"Arial,Bold Italic"&14 &KC00000Title')
        for attr, bad in (("font", 'Arial "x"'), ("size", 410), ("size", "big"), ("color", "red")):
            wb = Workbook()
            part = wb.active.oddFooter.center
            part.text = "x"
            setattr(part, attr, bad)
            with self.assertRaises(ValueError):
                wb.to_bytes()

    def test_hyperlink_targets_are_escaped_once(self):
        wb = Workbook()
        ws = wb.active
        ws["A1"].hyperlink = 'https://example.com/a b"c<d>e{f}g|h\\i^j`k'
        ws["A2"].hyperlink = "https://example.com/already%20escaped/100% sure"
        ws["A3"].hyperlink = "mailto:someone@example.com?subject=Hello there"
        book = self.assertValidFile(wb.to_bytes())
        rels = self.book_targets(book)
        self.assertEqual(rels["A1"], "https://example.com/a%20b%22c%3Cd%3Ee%7Bf%7Dg%7Ch%5Ci%5Ej%60k")
        self.assertEqual(rels["A2"], "https://example.com/already%20escaped/100%25%20sure")
        self.assertEqual(rels["A3"], "mailto:someone@example.com?subject=Hello%20there")
        self.assertEqual(xlsx._uri(rels["A1"]), rels["A1"])

    @staticmethod
    def book_targets(book):
        rels = book.rels(book.sheet_parts["Sheet"])
        return {h.get("ref"): rels[h.get(R + "id")].get("Target") for h in book.sheets["Sheet"].iter(M + "hyperlink")}

    def test_failed_save_leaves_nothing_and_saves_do_not_share_a_temporary(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "model.xlsx")
            wb = sample_workbook()
            real = os.replace

            def boom(src, dst):
                raise OSError("disk full")
            try:
                os.replace = boom
                with self.assertRaises(OSError):
                    wb.save(path)
            finally:
                os.replace = real
            self.assertEqual(os.listdir(tmp), [])
            names = []
            real_open = os.open

            def spy(name, *args):
                names.append(name)
                return real_open(name, *args)
            try:
                os.open = spy
                wb.save(path)
                wb.save(path)
            finally:
                os.open = real_open
            self.assertEqual(len(set(names)), 2)
            self.assertEqual(os.listdir(tmp), ["model.xlsx"])
            if os.name == "posix":
                mask = os.umask(0)
                os.umask(mask)
                self.assertEqual(os.stat(path).st_mode & 0o777, 0o666 & ~mask)

    def test_unicode_defined_names_and_timedelta_values(self):
        wb = Workbook()
        wb.defined_names["Données"] = DefinedName("Données", attr_text="Sheet!$A$1")
        wb.defined_names["Ölpreis_2026"] = DefinedName("Ölpreis_2026", attr_text="Sheet!$A$2")
        wb.active["A1"] = dt.timedelta(minutes=90)
        book = self.assertValidFile(wb.to_bytes())
        self.assertEqual([d.get("name") for d in book.workbook.iter(M + "definedName")], ["Données", "Ölpreis_2026"])
        self.assertEqual(book.value("Sheet", "A1"), "0.0625")
        for bad in ("1abc", "a b", "R1C1", "c"):
            with self.assertRaises(ValueError):
                DefinedName(bad, attr_text="1")


class XlsxReview2Test(CheckedTest):
    """The second review: formulas outside cells, openpyxl's dict append and date formats, every text
    path, built-in format ids and style keys (M1 to M4), and the MINOR findings."""

    def refuses(self, build, *words):
        wb = Workbook()
        with self.assertRaises(ValueError) as caught:
            build(wb)
            wb.to_bytes()
        for word in words:
            self.assertIn(word, str(caught.exception))
        return str(caught.exception)

    @staticmethod
    def validation(formula1, kind="list"):
        def build(wb):
            dv = DataValidation(type=kind, formula1=formula1)
            wb.active.add_data_validation(dv)
            dv.add("B2:B4")
        return build

    def test_formulas_outside_cells_get_the_cell_checks(self):
        self.refuses(self.validation('"a,b'), "Sheet", "B2:B4", "quote")
        self.refuses(self.validation("a,b,c"), "B2:B4", '"a,b,c"')                     # the quoted form to write
        self.refuses(self.validation("$A$1:$A$3,$C$1:$C$3"), "B2:B4", "quoted")
        self.refuses(self.validation("A1>", kind="custom"), "custom", "B2:B4")
        self.refuses(self.validation("$A$0"), "outside the sheet")
        self.refuses(self.validation("Missing!$A$1:$A$3"), "Missing")
        self.refuses(lambda wb: wb.active.conditional_formatting.add(
            "C1:C3", FormulaRule(formula=["A1>"], font=Font(bold=True))), "expression", "C1:C3")
        self.refuses(lambda wb: wb.active.conditional_formatting.add(
            "C1", CellIsRule(operator="between", formula=["1", "SUM (A1)"], font=Font(bold=True))), "C1", "space")
        for text in ("Sheet!$A$1:", "'My Sheet!$A$1", "1st quarter", "Sheet!XFE1", "Missing!$A$1", "Book1.xlsx!Name",
                     "Table1[Col]", "SUM(1)(2)"):
            self.refuses(lambda wb, t=text: wb.defined_names.add(DefinedName("N", attr_text=t)), "'N'")
        wb = Workbook()
        ws = wb.active
        for formula1, ref in (('"a,b,c"', "A1"), ("=$D$1:$D$3", "A2"), ("Choices", "A3")):
            dv = DataValidation(type="list", formula1=formula1)
            ws.add_data_validation(dv)
            dv.add(ref)
        wb.defined_names.add(DefinedName("Choices", attr_text="Sheet!$D$1:$D$3"))
        wb.defined_names.add(DefinedName("Both", attr_text="Sheet!$A$1:$A$2,Sheet!$C$1"))   # a union is a name
        ws.conditional_formatting.add("A4", FormulaRule(formula=["AND(A4>0,IFNA(A4,0)<5)"], font=Font(bold=True)))
        book = self.assertValidFile(wb.to_bytes())
        self.assertEqual([f.text for f in book.sheets["Sheet"].iter(M + "formula1")], ['"a,b,c"', "$D$1:$D$3", "Choices"])
        self.assertEqual(next(book.sheets["Sheet"].iter(M + "formula")).text, "AND(A4>0,_xlfn.IFNA(A4,0)<5)")
        names = {d.get("name"): d.text for d in book.workbook.iter(M + "definedName")}
        self.assertEqual(names["Both"], "Sheet!$A$1:$A$2,Sheet!$C$1")

    def test_append_takes_a_dict_as_openpyxl_does(self):
        ws = Workbook().active
        ws.append({"B": 5, 3: "x"})
        ws.append({1: "=B1*2", "d": None})
        ws.append([7, 8])
        self.assertEqual([(c.coordinate, c.value) for row in ws.iter_rows() for c in row if c.value is not None],
                         [("B1", 5), ("C1", "x"), ("A2", "=B1*2"), ("A3", 7), ("B3", 8)])
        self.assertEqual((ws.max_row, ws.max_column), (3, 4))
        for bad, kind in (({1.5: "x"}, TypeError), ({True: "x"}, TypeError), ({"XFE": 1}, ValueError)):
            with self.assertRaises(kind):
                ws.append(bad)

    def test_a_date_into_a_number_format_switches_it_to_a_date_format(self):
        wb = Workbook()
        ws = wb.active
        for ref, fmt, value in (("A1", "#,##0", dt.date(2026, 11, 28)), ("A2", "0.0%", dt.datetime(2026, 11, 28, 6)),
                                ("A3", "d mmm yyyy", dt.date(2026, 11, 28)), ("A4", "[h]:mm", dt.timedelta(hours=30)),
                                ("A5", '"Q"0', dt.time(6)), ("A6", "General", dt.timedelta(minutes=5))):
            ws[ref].number_format = fmt
            ws[ref] = value
        ws["A7"] = dt.date(2026, 1, 2)
        ws["A7"].number_format = "0"                                    # set after the date: it wins
        self.assertEqual([ws["A%d" % r].number_format for r in range(1, 8)],
                         ["yyyy-mm-dd", "yyyy-mm-dd h:mm:ss", "d mmm yyyy", "[h]:mm", "h:mm:ss", "[hh]:mm:ss", "0"])
        book = self.assertValidFile(wb.to_bytes())
        self.assertEqual((book.number_format("Sheet", "A1"), book.value("Sheet", "A1")), ("yyyy-mm-dd", "46354"))
        for code, is_date in (("General", False), ("#,##0_);(#,##0)", False), ('0 "days"', False), ("[Red]0.0", False),
                              ("0.00E+00", False), ("@", False), ("\\d0", False), ("_m0", False), ("*s0", False),
                              ("[$-409]0", False), ('0;"x";d', False), ('"d";0', False), ("yyyy", True),
                              ("d-mmm", True), ("h:mm AM/PM", True), ("[hh]:mm:ss", True), ("[ss]", True),
                              ("[$-409]d mmm yyyy", True), ("mm:ss.0", True)):
            self.assertEqual(xlsx._is_date_format(code), is_date, code)

    def test_every_text_path_is_escaped_and_cleaned(self):
        nasty = "A & B <x> \"q\" 'a'\r\n\tz\ufffe\uffff\ufdd0\U0001fffe\ud800"
        clean = "A & B <x> \"q\" 'a'\r\n\tz"
        name = "A & B <x>"
        wb = Workbook()
        ws = wb.active
        ws.title = name
        ws["A1"] = nasty                                                # a shared string
        ws["A2"].set_text("=" + nasty)
        ws["A3"] = '="x"'
        ws["A3"].cached_value = nasty                                   # cached text
        ws["A4"] = '="%s"' % nasty.replace('"', '""')                   # a string in a formula
        ws["A5"].hyperlink = Hyperlink(ref="A5", target="https://example.com/?a=1&b=<2>", tooltip=nasty, display=nasty)
        ws["A6"].hyperlink = Hyperlink(ref="A6", location="'%s'!A1" % name)
        ws["B1"] = 1
        ws["B1"].number_format = '"%s"0' % name
        ws["B1"].font = Font(name=name)
        dv = DataValidation(type="list", formula1='"a,b"', prompt=nasty, promptTitle=nasty, error=nasty,
                            errorTitle=nasty)
        ws.add_data_validation(dv)
        dv.add("C1")
        ws.conditional_formatting.add("C1", Rule(type="containsText", operator="containsText", text=nasty,
                                                 formula=['NOT(ISERROR(SEARCH("x",C1)))'], dxf=OK_DXF))
        ws.oddHeader.center.text = escape_header_footer(nasty)
        wb.defined_names.add(DefinedName("Note", attr_text="'%s'!$A$1" % name, comment=nasty))
        wb.properties.title, wb.properties.lastPrinted = nasty, "2026 & <x>"
        book = self.assertValidFile(wb.to_bytes())
        self.assertEqual([book.value(name, r) for r in ("A1", "A2", "A3")], [clean, "=" + clean, clean])
        self.assertEqual(book.cell(name, "A3").get("t"), "str")
        self.assertEqual(book.formula(name, "A4"), '"%s"' % clean.replace('"', '""'))
        links = {h.get("ref"): h for h in book.sheets[name].iter(M + "hyperlink")}
        self.assertEqual((links["A5"].get("tooltip"), links["A5"].get("display")), (clean, clean))
        self.assertEqual(links["A6"].get("location"), "'%s'!A1" % name)
        self.assertEqual(self.book_target(book, name), "https://example.com/?a=1&b=%3C2%3E")
        got = next(book.sheets[name].iter(M + "dataValidation"))
        self.assertEqual([got.get(k) for k in ("prompt", "promptTitle", "error", "errorTitle")], [clean] * 4)
        self.assertEqual(next(book.sheets[name].iter(M + "cfRule")).get("text"), clean)
        self.assertEqual(book.number_format(name, "B1"), '"%s"0' % name)
        self.assertEqual(child(book.font(name, "B1"), "name").get("val"), name)
        self.assertEqual(child(book.sheets[name], "headerFooter")[0].text, "&C" + escape_header_footer(clean))
        self.assertEqual(next(book.workbook.iter(M + "definedName")).get("comment"), clean)
        core = {local(c.tag): c.text for c in book.xml["docProps/core.xml"]}
        self.assertEqual((core["title"], core["lastPrinted"]), (clean, "2026 & <x>"))
        self.assertEqual(book.xml["docProps/app.xml"].find(EP + "TitlesOfParts")[0][0].text, name)

    @staticmethod
    def book_target(book, sheet):
        rels = book.rels(book.sheet_parts[sheet])
        return [r.get("Target") for r in rels.values()][0]

    def test_builtin_number_formats_use_their_ecma_ids(self):
        wb = Workbook()
        ws = wb.active
        table = sorted(ECMA_BUILTIN_FORMATS.items())
        for r, (_, code) in enumerate(table, 1):
            ws.cell(r, 1, 1.5).number_format = code
        ws.cell(20, 1, 1.5).number_format = "0.000"
        book = self.assertValidFile(wb.to_bytes())
        self.assertEqual([int(book.xf("Sheet", "A%d" % r).get("numFmtId")) for r in range(1, len(table) + 1)],
                         [n for n, _ in table])
        self.assertEqual(book.number_format("Sheet", "A20"), "0.000")
        for code, n in xlsx._BUILTIN_FORMATS.items():
            self.assertEqual(ECMA_BUILTIN_FORMATS[n], code)

    def test_a_conditional_format_number_format_has_its_own_id(self):
        wb = Workbook()
        ws = wb.active
        ws["A1"] = 1
        ws["A1"].number_format = "0.000"
        for ref, code in (("A1", "0.0000%"), ("A2", "0.000"), ("A3", "0.00")):
            ws.conditional_formatting.add(ref, Rule(type="expression", formula=["TRUE"],
                                                    dxf=DifferentialStyle(numFmt=code)))
        book = self.assertValidFile(wb.to_bytes())
        ids = {f.get("formatCode"): f.get("numFmtId") for f in book.styles.find(M + "dxfs").iter(M + "numFmt")}
        self.assertEqual(ids["0.000"], book.xf("Sheet", "A1").get("numFmtId"))
        self.assertNotEqual(ids["0.0000%"], ids["0.000"])
        self.assertEqual(ids["0.00"], "2")

    def test_cells_that_differ_in_one_style_detail_keep_their_own_format(self):
        wb = Workbook()
        ws = wb.active
        ws["A1"].fill = PatternFill("lightGrid", fgColor="FF0000", bgColor="00FF00")
        ws["A2"].fill = PatternFill("lightGrid", fgColor="FF0000", bgColor="0000FF")
        ws["B1"].alignment = Alignment(horizontal="left")
        ws["B2"].alignment = Alignment(horizontal="left", indent=2)
        ws["C1"].border = Border(top=Side(style="thin", color="FF0000"))
        ws["C2"].border = Border(top=Side(style="thin", color="0000FF"))
        ws["D1"].font = Font(name="Arial", bold=True)
        ws["D1"].number_format = "0.0"
        for ref in ("A1", "A2", "B1", "B2", "C1", "C2", "D1"):
            ws[ref].value = 1
        book = self.assertValidFile(wb.to_bytes())
        bg = lambda ref: book.fill("Sheet", ref).find(M + "patternFill").find(M + "bgColor").get("rgb")
        self.assertEqual((bg("A1"), bg("A2")), ("FF00FF00", "FF0000FF"))
        self.assertEqual([book.xf("Sheet", r).find(M + "alignment").get("indent") for r in ("B1", "B2")], [None, "2"])
        top = lambda ref: book.border("Sheet", ref).find(M + "top").find(M + "color").get("rgb")
        self.assertEqual((top("C1"), top("C2")), ("FFFF0000", "FF0000FF"))
        self.assertEqual([book.xf("Sheet", r).get(a) for r, a in (("A1", "applyFill"), ("C1", "applyBorder"),
                                                                 ("D1", "applyFont"), ("D1", "applyNumberFormat"))],
                         ["1"] * 4)

    def test_page_setup_margins_and_view_values_are_checked(self):
        ps = Workbook().active.page_setup
        for name, bad in (("paperSize", "A4"), ("scale", 90.5), ("scale", 5), ("pageOrder", "sideways"),
                          ("cellComments", "bottom"), ("errors", "zero"), ("fitToWidth", 1.5), ("copies", -1),
                          ("firstPageNumber", -5), ("horizontalDpi", "high"), ("orientation", "upright"),
                          ("blackAndWhite", "yes"), ("paperHeight", "297")):
            with self.assertRaises(ValueError, msg=name):
                setattr(ps, name, bad)
        ps.paperSize, ps.scale, ps.fitToWidth, ps.paperHeight = "9", 90.0, 0, "297mm"
        self.assertEqual((ps.paperSize, ps.scale, ps.fitToWidth), (9, 90, 0))
        margins = PageMargins()
        for bad in (None, -0.1, "wide", 50):
            with self.assertRaises(ValueError):
                margins.left = bad
        with self.assertRaises(ValueError):
            PageMargins(top=None)
        for name, bad in (("view", "pageBreakPreviewX"), ("topLeftCell", "nonsense"), ("topLeftCell", "XFE1")):
            wb = Workbook()
            setattr(wb.active.sheet_view, name, bad)
            with self.assertRaises(ValueError) as caught:
                wb.to_bytes()
            self.assertIn("Sheet", str(caught.exception))
        wb = Workbook()
        wb.active.sheet_view.view, wb.active.sheet_view.topLeftCell = "pageLayout", "B3"
        wb.active.page_margins.left = "0.25"
        book = self.assertValidFile(wb.to_bytes())
        self.assertEqual(child(book.sheets["Sheet"], "pageMargins").get("left"), "0.25")

    def test_validation_texts_set_later_are_checked_when_written(self):
        for name, text in (("errorTitle", "x" * 40), ("promptTitle", "y" * 33), ("prompt", "z" * 300),
                           ("error", "e" * 256)):
            def build(wb, name=name, text=text):
                dv = DataValidation(type="list", formula1='"a,b"')
                setattr(dv, name, text)
                wb.active.add_data_validation(dv)
                dv.add("A1")
            self.refuses(build, name, "A1", "Sheet")

        def bad_type(wb):
            dv = DataValidation(type="list", formula1='"a,b"')
            dv.type = "lists"
            wb.active.add_data_validation(dv)
            dv.add("A1")
        self.refuses(bad_type, "type")

    def test_a_rule_added_to_two_ranges_gets_a_priority_for_each(self):
        wb = Workbook()
        ws = wb.active
        rule = CellIsRule(operator="equal", formula=['"OK"'], font=Font(color="006100"))
        other = FormulaRule(formula=["A1>1"], font=Font(bold=True))
        ws.conditional_formatting.add("A1:A5", rule)
        ws.conditional_formatting.add("C1:C5", rule)
        ws.conditional_formatting.add("D1", other)
        self.assertEqual((rule.priority, other.priority), (1, 3))       # as openpyxl: the next number, when added
        book = self.assertValidFile(wb.to_bytes())
        got = [(cf.get("sqref"), r.get("priority")) for cf in book.sheets["Sheet"].iter(M + "conditionalFormatting")
               for r in cf]
        self.assertEqual(got, [("A1:A5", "1"), ("C1:C5", "2"), ("D1", "3")])

    def test_a_name_scoped_to_a_missing_sheet_is_refused(self):
        for local in (5, -1, True):
            self.refuses(lambda wb, n=local: wb.defined_names.add(DefinedName("N", attr_text="Sheet!$A$1",
                                                                              localSheetId=n)), "'N'", "0 to 0")
        wb = Workbook()
        wb.create_sheet("Two")
        wb.defined_names.add(DefinedName("N", attr_text="Two!$A$1", localSheetId=1))
        self.assertValidFile(wb.to_bytes())

    def test_a_formula_naming_a_missing_sheet_is_refused_when_written(self):
        for text in ("=Missing!A1", "=Book1.xlsx!Name", "='Gone sheet'!A1+1", "=SUM(Sheet:Nope!A1)", "='Sheet:Nope'!A1"):
            wb = Workbook()
            wb.active["B2"] = text
            with self.assertRaises(ValueError, msg=text) as caught:
                wb.to_bytes()
            self.assertIn("Sheet!B2", str(caught.exception))
            self.assertIn("external link", str(caught.exception))
        wb = Workbook()
        ws = wb.active
        ws["A1"] = "=Later!A1"                                          # a sheet made afterwards
        wb.create_sheet("Later")
        ws["A2"] = "='later'!B2+'Sheet:Later'!C3"                       # any case, and a 3-D range
        self.assertValidFile(wb.to_bytes())

    def test_newer_error_codes_are_cached_as_errors(self):
        wb = Workbook()
        ws = wb.active
        for r, code in enumerate(xlsx._CACHED_ERRORS, 1):
            ws.cell(r, 1, "=1").cached_value = code
            self.assertEqual([k for k, _ in xlsx._tokens(code)], ["err"], code)
        ws["B1"] = "#SPILL!"                                            # a value, as openpyxl: text
        book = self.assertValidFile(wb.to_bytes())
        self.assertEqual(set(xlsx._CACHED_ERRORS), set(ERRORS + NEWER_ERRORS))
        for r, code in enumerate(xlsx._CACHED_ERRORS, 1):
            self.assertEqual((book.cell("Sheet", "A%d" % r).get("t"), book.value("Sheet", "A%d" % r)), ("e", code))
        self.assertEqual(book.cell("Sheet", "B1").get("t"), "s")

    def test_hyperlinks_need_a_place_and_a_short_tooltip(self):
        def link(value, *sheets):
            def build(wb):
                for s in sheets:
                    wb.create_sheet(s)
                wb.active["A1"].hyperlink = value
            return build
        self.refuses(link(Hyperlink(ref="A1", display="nothing")), "Sheet!A1", "target")
        self.refuses(link(Hyperlink(ref="A1", target="https://x.example/", tooltip="t" * 256)), "Sheet!A1", "255")
        self.refuses(link(Hyperlink(ref="A1", location="Model's view!A1"), "Model's view"), "location")
        self.refuses(link(Hyperlink(ref="A1", location="SUM(A1)")), "location")
        self.refuses(link("#Nowhere!A1"), "Nowhere")
        wb = Workbook()
        wb.create_sheet("Model's view")
        ws = wb.active
        ws["A1"].hyperlink = Hyperlink(ref="A1", location="'Model''s view'!B2:C3", tooltip="t" * 255)
        wb.defined_names.add(DefinedName("Target", attr_text="Sheet!$A$1"))
        ws["A2"].hyperlink = Hyperlink(ref="A2", location="Target")
        self.assertValidFile(wb.to_bytes())

    def test_number_format_codes_are_checked(self):
        c = Workbook().active["A1"]
        for bad in ('"abc', "0;0;0;0;0", "[Red", "0]", "0_", "0\\", '0.0"x'):
            with self.assertRaises(ValueError, msg=bad) as caught:
                c.number_format = bad
            self.assertIn("A1", str(caught.exception))
        with self.assertRaises(ValueError):
            DifferentialStyle(numFmt="[Red")
        for good in ('#,##0_);(#,##0);"-"_)', "0.00%;[Red]-0.00%", "[$-409]d mmm yyyy;@", "0;0;0;@", '"a;b"0',
                     "\\;0", "[>=100]0;0"):
            c.number_format = good
        wb = Workbook()
        wb._named_styles["Normal"].number_format = "0;0;0;0;0"
        with self.assertRaises(ValueError):
            wb.to_bytes()

    def test_numbers_beyond_excels_range(self):
        ws = Workbook().active
        for bad in (1e308, -1e308, 10 ** 308, Decimal("1e308")):
            with self.assertRaises(ValueError):
                ws["A1"] = bad
        ws["A2"] = "=1"
        with self.assertRaises(ValueError):
            ws["A2"].cached_value = 1e308
        ws["A3"], ws["A4"], ws["A5"], ws["A6"] = 9.99999999999999e307, 5e-324, -1e-310, 2.2250738585072014e-308
        book = self.assertValidFile(ws.parent.to_bytes())
        self.assertEqual([book.value("Sheet", "A%d" % r) for r in range(3, 7)],
                         ["9.99999999999999e+307", "0", "0", "2.2250738585072014e-308"])

    def test_theme_colours_and_fonts_bring_a_theme_part(self):
        uses = (lambda ws: setattr(ws["A1"], "font", Font(color=Color(theme=4))),
                lambda ws: setattr(ws["A1"], "font", Font(name="Calibri", scheme="minor")),
                lambda ws: setattr(ws["A1"], "fill", PatternFill("solid", fgColor=Color(theme=1))),
                lambda ws: setattr(ws["A1"], "border", Border(left=Side(style="thin", color=Color(theme=2)))),
                lambda ws: setattr(ws.sheet_properties, "tabColor", Color(theme=5)),
                lambda ws: ws.conditional_formatting.add("A1", Rule(type="expression", formula=["TRUE"], dxf=(
                    DifferentialStyle(font=Font(color=Color(theme=3)))))))
        for use in uses:
            wb = Workbook()
            use(wb.active)
            book = self.assertValidFile(wb.to_bytes())
            self.assertIn("xl/theme/theme1.xml", book.parts)
        wb = Workbook()
        wb.active["A1"].font = Font(color="FF0000")
        self.assertNotIn("xl/theme/theme1.xml", Book(wb.to_bytes()).parts)

    def test_set_text_quotes_what_excel_would_read_as_a_formula_or_number(self):
        wb = Workbook()
        ws = wb.active
        quoted = ["-5% versus plan", "+ see note", "@risk", "0000104169", "1,234", "12.5", "5%", "1e5", "=x",
                  # review 3, m6: what Excel reads as a boolean or an error value, in any case
                  "#N/A", "TRUE", "false", "True", " FALSE ", "#div/0!", "#VALUE!", "#SPILL!"]
        plain = ["note", "", "Q1 2026", "'apostrophe", "TRUE story", "#N/A here", "#1"]
        for r, text in enumerate(quoted + plain, 1):
            ws.cell(r, 1).set_text(text)
        self.assertEqual([ws.cell(r, 1).quotePrefix for r in range(1, len(quoted + plain) + 1)],
                         [True] * len(quoted) + [False] * len(plain))
        ws["B1"], ws["B2"] = "-5% versus plan", "0000104169"            # the value path, as openpyxl: none
        self.assertEqual((ws["B1"].quotePrefix, ws["B2"].quotePrefix), (False, False))
        ws["A5"].quotePrefix = False
        ws["A6"] = 5                                                    # a number is never quoted
        book = self.assertValidFile(wb.to_bytes())
        self.assertEqual([book.xf("Sheet", r).get("quotePrefix") for r in ("A1", "A4", "A5", "A6", "B1")],
                         ["1", "1", None, None, None])

    def test_the_application_name_has_libreoffice_lay_out_as_excel(self):
        app = Book(Workbook().to_bytes()).xml["docProps/app.xml"]
        self.assertTrue(app.find(EP + "Application").text.startswith("Microsoft"))


class XlsxReview3Test(CheckedTest):
    """The third review's findings (m1 to m9) and the behaviours its surviving mutants showed untested."""

    def test_a_range_where_excel_takes_one_value_is_refused_in_a_cell(self):
        """m1: written as a plain formula, Excel (and LibreOffice) cut such a range to the cell in the
        formula's row or column, so the cached value would be one Excel does not compute."""
        wb = Workbook()
        ws = wb.active
        for r, v in enumerate((1, 2, 3), 2):
            ws.cell(r, 1, v)
            ws.cell(r, 2, v * 10)
        refused = ["=SUM(A2:A4*2)", "=A2:A4*2", "=MAX(ABS(A2:A4-5))", "=A2:A4", "=(A2:A4)", "=-A2:A4", "=A2:A4%",
                   "=2^A2:A4", "=ABS(A2:A4)", "=YEAR(A2:A4)", "=IF(A2:A4>1,1,0)", "=IF(A2:A4,1,0)", "=AND(A2:A4>0)",
                   "=SUM(IF(A2:A4>1,1,0))", "=IFERROR(A2:A4/B2:B4,0)", "=MATCH(1,(A2:A4=1)*(B2:B4=20),0)",
                   "=MATCH(A2:A4,B2:B4,0)", "=COUNTIF(A2:A4,B2:B4)", "=ROUND(A:A,0)", "=SUM(2:2*2)",
                   "=Sheet!A2:A4+1", "=SUM((A2:A4,B2:B4)*2)", "=SUM((A2:A4)*2)", "=OFFSET(A1,1,0,3,1)*2",
                   "=SUM(A2:A4&\"x\")", "=A2:A4=1", "=_xlfn.IFNA(A2:A4*1,0)", "=SUM(INDEX(B2:B4,1)*A2:A4)",
                   # Excel's table makes these arrays, but LibreOffice cuts them to one cell
                   "=INDEX(A2:A4*2,2)", "=SUM(INDEX(A2:A4*2,0))", "=CHITEST(A2:A4*2,B2:B4)", "=SERIESSUM(2,0,1,A2:A4*1)",
                   # LibreOffice works these out whole; Excel's table does not make them arrays
                   "=TREND(B2:B4,A2:A4*2,8)", "=LINEST(B2:B4,A2:A4*2)", "=_xlfn.T.TEST(A2:A4*2,B2:B4,2,1)"]
        for text in refused:
            with self.assertRaisesRegex(ValueError, "C1: in .*implicit intersection.*SUMPRODUCT", msg=text):
                ws["C1"] = text
        accepted = ["=SUMPRODUCT(A2:A4*2)", "=SUMPRODUCT(--(A2:A4>1))", "=SUMPRODUCT(ABS(A2:A4-5))",
                    "=SUMPRODUCT(--ISERROR(A2:B4))", "=SUMPRODUCT(A2:A4,(1+A2)^-B2:B4)", "=SUM(A2:A4)*2",
                    "=SUM(A2:A4,B2)", "=SUM((A2:A4))", "=SUM((A2:A4,B2:B4))", "=SUMPRODUCT(INDEX(A2:A4*2,0))",
                    "=INDEX(B2:B4,MATCH(1,INDEX((A2:A4=1)*(B2:B4=10),0),0))", '=LOOKUP(2,1/(A2:A4<>""),A2:A4)',
                    "=MMULT(A2:B3*2,A2:A3)", "=ROWS(A2:A4)*2", "=COUNT(A2:A4)=COUNTA(A2:A4)", "=A2:A4 A3",
                    "=A2:B4 B2:B3", "=IF(COUNT(A2:A4)=3,MAX(A2:A4),\"n.a.\")", "=COUNTIF(A2:A4,\">\"&B2)",
                    "=SUMIF(A2:A4,\">1\",B2:B4)", "=SUM(OFFSET(A1,1,0,3,1))", "=OFFSET(A1,1,0,1,1)*2",
                    "=MEDIAN(A2:A4)-MIN(A2:A4)", "=AND(A2>0,A3>0)", "=CORREL(A2:A4*2,B2:B4)", "=A2*2", "=-A2",
                    "=FORECAST(4,B2:B4,A2:A4*2)", "=_xlfn.AGGREGATE(14,6,A2:A4/(B2:B4>0),1)", "=MODE(A2:A4*0+1)",
                    "=_xlfn.XLOOKUP(1,(A2:A4>1)*1,B2:B4)", "=TTEST(A2:A4*2,B2:B4,2,1)", "=LINEST(B2:B4,A2:A4)"]
        for text in accepted:
            ws["C1"] = text
            self.assertEqual(ws["C1"].data_type, "f", text)
        # Outside a cell (a conditional format, a validation, a name) Excel works ranges out its own way.
        ws.conditional_formatting.add("A2:A4", FormulaRule(formula=["SUM($A$2:$A$4*2)>A2"], font=Font(bold=True)))
        wb.defined_names.add(DefinedName("Doubled", attr_text="Sheet!$A$2:$A$4*2"))
        self.assertValidFile(wb.to_bytes())

    def test_formulas_excel_cannot_load_are_refused(self):
        """m2: argument counts of the functions Excel knows, 255 arguments, 64 levels of nesting and 255
        characters in a text value: Excel refuses each of these when it reads the file."""
        ws = Workbook().active
        refused = {
            "=IF(1,2,3,4)": "IF takes 2 to 3 arguments, and it is given 4",
            "=ABS()": "ABS takes 1 argument, and it is given 0",
            "=ROUND(1.5)": "ROUND takes 2 arguments", "=PI(1)": "PI takes no arguments", "=TODAY(1)": "TODAY takes no",
            "=_xlfn.IFNA(1)": "IFNA takes 2 arguments", "=xlookup(1,A1:A2)": "xlookup takes 3 to 6 arguments",
            "=SUM(%s)" % ",".join(["1"] * 256): "SUM is given 256 arguments; Excel allows 255",
            "=FOO(%s)" % ",".join(["1"] * 256): "FOO is given 256 arguments",
            "=COUNTIFS(A1:A2)": "COUNTIFS takes at least 2 arguments", "=LET(abs,5,ABS(abs,1))": "ABS takes 1",
            "=" + "ABS(" * 65 + "1" + ")" * 65: "nested more than 64 deep",
            '="%s"' % ("a" * 256): "limited to 255 characters and one here has 256",
            '="%s"' % ("\U0001F600" * 128): "one here has 256",
            '=IF(A1,{"%s"},0)' % ("b" * 300): "one here has 300",
        }
        for text, why in refused.items():
            with self.assertRaises(ValueError, msg=text[:40]) as caught:
                ws["B2"] = text
            self.assertIn("B2: ", str(caught.exception))
            self.assertIn("is not a formula Excel can read", str(caught.exception))
            self.assertIn(why, str(caught.exception))
        accepted = ["=IF(1,2)", "=IF(1,2,3)", "=IF(A1,,)", "=SUM()", "=FIXED(1.5)", "=NOW()", "=CHOOSE(2,1,2,3)",
                    "=SUM(%s)" % ",".join(["1"] * 255), "=" + "ABS(" * 64 + "1" + ")" * 64,
                    '="%s"' % ("a" * 255), '="%s"' % ('""' * 255), '="%s"' % ("\U0001F600" * 127 + "x"),
                    "=FOO(1,2,3)", "=LET(f,LAMBDA(x,x),f(1))", "=LAMBDA(x,y,x+y)(1,2)", "=LET(rate,5%,RATE(3,-1,rate))",
                    "=LOG10(100)", "=_xlfn.IFNA(1/0,2)", "=" + "(" * 70 + "1" + ")" * 70]
        for text in accepted:
            ws["B2"] = text
            self.assertEqual(ws["B2"].data_type, "f", text[:40])
        long_text = '"%s"' % ("c" * 256)
        for where, build in (
                ("conditional format", lambda wb: wb.active.conditional_formatting.add(
                    "A1", Rule(type="cellIs", operator="equal", formula=[long_text], dxf=OK_DXF))),
                ("validation", lambda wb: wb.active.add_data_validation(
                    DataValidation(type="custom", formula1="IF(A1,%s)=1" % long_text, sqref="A1"))),
                ("defined name", lambda wb: wb.defined_names.add(DefinedName("Long", attr_text=long_text))),
                ("arguments in a name", lambda wb: wb.defined_names.add(DefinedName("Odd", attr_text="IF(1,2,3,4)")))):
            wb = Workbook()
            build(wb)
            with self.assertRaisesRegex(ValueError, "is not a formula Excel can read", msg=where):
                wb.to_bytes()

    def test_settings_are_checked_against_the_schema(self):
        """m4: enumerations, booleans and references written as attributes."""
        def refused(build, *words):
            wb = Workbook()
            with self.assertRaises(ValueError) as caught:
                build(wb)
                wb.to_bytes()
            for word in words:
                self.assertIn(word, str(caught.exception))

        def pane(wb):
            wb.active.freeze_panes = "B2"
            wb.active.sheet_view.pane.state = "thawed"
        refused(pane, "Sheet", "state", "thawed")
        refused(lambda wb: setattr(wb.active.sheet_view.selection[0], "activeCell", "not a cell"), "activeCell")
        refused(lambda wb: setattr(wb.active.sheet_view.selection[0], "sqref", "A1:??"), "sqref")
        refused(lambda wb: setattr(wb.active.sheet_view.selection[0], "sqref", "A1,B2"), "sqref")
        refused(lambda wb: setattr(wb.active.sheet_view.selection[0], "activeCellId", 1), "activeCellId")
        refused(lambda wb: DataValidation(type="list", formula1='"a"', imeMode="sometimes"), "imeMode")
        refused(lambda wb: wb.active.conditional_formatting.add(
            "A1", Rule(type="timePeriod", timePeriod="someday", formula=["TODAY()"], dxf=OK_DXF)), "timePeriod")
        refused(lambda wb: wb.active.conditional_formatting.add(
            "A1", Rule(type="containsText", operator="containsText", text="x", dxf=OK_DXF)), "formula")
        refused(lambda wb: wb.active.conditional_formatting.add("A1", Rule(type="top10", dxf=OK_DXF)), "rank")
        refused(lambda wb: wb.active.conditional_formatting.add(
            "A1", Rule(type="aboveAverage", aboveAverage="maybe", dxf=OK_DXF)), "aboveAverage")
        refused(lambda wb: setattr(wb.calculation, "calcMode", "sometimes"), "calculation", "calcMode")
        refused(lambda wb: setattr(wb.calculation, "iterateCount", -1), "iterateCount")
        refused(lambda wb: setattr(wb.active.print_options, "gridLines", "yes"), "gridLines")
        refused(lambda wb: setattr(wb.active.HeaderFooter, "differentFirst", 2), "differentFirst")
        refused(lambda wb: setattr(wb.active.sheet_properties, "outlinePr", Outline(summaryBelow="no")), "summaryBelow")
        refused(lambda wb: setattr(wb.active.sheet_properties.pageSetUpPr, "fitToPage", "yes"), "fitToPage")
        wb = Workbook()
        ws = wb.active
        ws.freeze_panes = "C3"
        ws.sheet_view.selection[-1].activeCell, ws.sheet_view.selection[-1].sqref = "D4", "D4:E5 G7"
        ws.sheet_view.selection[-1].activeCellId = 1
        ws.print_options.gridLines, ws.print_options.headings = 1, "true"
        wb.calculation.calcMode, wb.calculation.refMode = "manual", "R1C1"
        ws.add_data_validation(DataValidation(type="list", formula1='"a,b"', imeMode="hiragana", sqref="A1"))
        ws.conditional_formatting.add("A1", Rule(type="top10", rank=3, percent=False, dxf=OK_DXF))
        book = self.assertValidFile(wb.to_bytes())
        sel = book.sheets["Sheet"].find(M + "sheetViews")[0].findall(M + "selection")[-1]
        self.assertEqual((sel.get("activeCell"), sel.get("sqref"), sel.get("activeCellId")), ("D4", "D4:E5 G7", "1"))

    def test_a_date_in_a_validation_formula_is_written_as_its_serial(self):
        """m5: a date was written as 2026-01-01, which Excel reads as 2026 - 1 - 1."""
        wb = Workbook()
        ws = wb.active
        for ref, kind, f1, f2 in (("A1", "date", dt.date(2026, 1, 1), None), ("A2", "time", dt.time(12), dt.time(18)),
                                  ("A3", "date", dt.datetime(2026, 1, 1, 6), None), ("A4", "decimal", 5.0, 0.25),
                                  ("A5", "whole", Decimal("3"), "=B1")):
            ws.add_data_validation(DataValidation(type=kind, operator="between" if f2 is not None else "greaterThan",
                                                  formula1=f1, formula2=f2, sqref=ref))
        book = self.assertValidFile(wb.to_bytes())
        got = [[f.text for f in dv if local(f.tag).startswith("formula")]
               for dv in book.sheets["Sheet"].iter(M + "dataValidation")]
        self.assertEqual(got, [["46023"], ["0.5", "0.75"], ["46023.25"], ["5", "0.25"], ["3", "B1"]])
        for bad, error in ((True, TypeError), (object(), TypeError), (dt.date(1899, 1, 1), ValueError),
                           (float("nan"), ValueError)):
            wb = Workbook()
            wb.active.add_data_validation(DataValidation(type="date", operator="greaterThan", formula1=bad, sqref="A1"))
            with self.assertRaises(error, msg=repr(bad)) as caught:
                wb.to_bytes()
            self.assertIn("formula1", str(caught.exception))

    def test_a_typed_list_is_limited_to_255_characters_as_excel_counts_them(self):
        """m8, and the boundary the third review's mutant M19 moved: the items as typed, with a doubled
        quote counted once and a character outside the BMP twice."""
        for items, ok in (("a" * 255, True), ("a" * 256, False), ("a" * 254 + '""', True), ("a" * 255 + '""', False),
                          ("\U0001F600" * 127 + "x", True), ("\U0001F600" * 128, False)):
            wb = Workbook()
            wb.active.add_data_validation(DataValidation(type="list", formula1='"%s"' % items, sqref="A1"))
            if ok:
                self.assertValidFile(wb.to_bytes())
            else:
                with self.assertRaisesRegex(ValueError, "Sheet: .*a list typed into a validation is limited to 255",
                                            msg=items[:10]):
                    wb.to_bytes()

    def test_more_than_512_fonts_are_refused(self):
        """m9: Excel keeps 512 fonts in a workbook; the default font is one of them."""
        for count, ok in ((511, True), (512, False)):
            wb = Workbook()
            for i in range(count):
                wb.active.cell(i + 1, 1, i).font = Font(name="Arial", size=1 + i * 0.25)
            if ok:
                self.assertEqual(len(self.assertValidFile(wb.to_bytes()).styles.find(M + "fonts")), 512)
            else:
                with self.assertRaisesRegex(ValueError, "more than 512 distinct fonts"):
                    wb.to_bytes()

    def test_the_active_sheet_is_the_selected_tab_by_default(self):
        """m7 (mutants M07, M08): activeTab names the active sheet, and that sheet alone is selected
        unless tabSelected is set by hand."""
        wb = Workbook()
        for title in ("Two", "Three"):
            wb.create_sheet(title)
        wb.active = 1
        book = self.assertValidFile(wb.to_bytes())
        self.assertEqual(book.workbook.find(M + "bookViews")[0].get("activeTab"), "1")
        self.assertEqual([book.sheets[t].find(M + "sheetViews")[0].get("tabSelected")
                          for t in ("Sheet", "Two", "Three")],
                         [None, "1", None])
        wb.active = wb["Three"]
        wb["Sheet"].sheet_view.tabSelected = True
        book = self.assertValidFile(wb.to_bytes())
        self.assertEqual(book.workbook.find(M + "bookViews")[0].get("activeTab"), "2")
        self.assertEqual([book.sheets[t].find(M + "sheetViews")[0].get("tabSelected")
                          for t in ("Sheet", "Two", "Three")],
                         ["1", None, "1"])

    def test_fractions_of_a_second_are_kept(self):
        """m7 (mutants M20, M62): microseconds in a time and in a duration."""
        wb = Workbook()
        ws = wb.active
        ws["A1"], ws["A2"] = dt.time(12, 0, 0, 500000), dt.timedelta(days=2, seconds=1, microseconds=250000)
        ws["A3"] = "=A1"
        ws["A3"].cached_value = dt.time(0, 0, 0, 1000)
        book = self.assertValidFile(wb.to_bytes())
        self.assertAlmostEqual(float(book.value("Sheet", "A1")), (43200 + 0.5) / 86400, places=13)
        self.assertAlmostEqual(float(book.value("Sheet", "A2")), 2 + 1.25 / 86400, places=13)
        self.assertAlmostEqual(float(book.value("Sheet", "A3")), 0.001 / 86400, places=15)
        self.assertNotEqual(float(book.value("Sheet", "A3")), 0)

    def test_a_sheet_name_cannot_end_with_an_apostrophe(self):
        """m7 (mutant M29): Excel refuses a sheet name that starts or ends with an apostrophe."""
        wb = Workbook()
        for title in ("'Lead", "Trail'", "'"):
            with self.assertRaisesRegex(ValueError, "apostrophe", msg=title):
                wb.active.title = title
            with self.assertRaisesRegex(ValueError, "apostrophe", msg=title):
                wb.create_sheet(title)
        wb.active.title = "Model's view"
        self.assertValidFile(wb.to_bytes())


@unittest.skipUnless(importlib.util.find_spec("xlrd"), "xlrd is not installed")
class XlrdFunctionTableTest(unittest.TestCase):
    """The module's function table against the 1997-2003 file format's, as xlrd reproduces it: the same
    counts and argument kinds for every function both know, but for the changes the table names."""

    CHANGED = {"FIXED", "GETPIVOTDATA", "RTD", "PHONETIC", "LOOKUP", "CHITEST", "SERIESSUM"}

    def test_counts_and_kinds_match_the_biff8_table(self):
        from xlrd.formula import func_defs
        seen = 0
        for name, lo, hi, _flags, _known, _ret, kinds in func_defs.values():
            if name not in xlsx._FUNCTIONS:
                continue                                                  # the Thai functions, DBCS and the like
            seen += 1
            mine = xlsx._FUNCTIONS[name]
            width = max(len(kinds), len(mine[2]), 1)
            expand = lambda k: [(k or "-")[min(i, len(k or "-") - 1)] for i in range(width)]
            same = (mine[0], mine[1], expand(mine[2])) == (lo, 255 if hi == 30 else hi, expand(kinds.lower()))
            self.assertEqual(same, name not in self.CHANGED, name)
        self.assertGreater(seen, 240)


class XlsxCheckersCatchBreakage(unittest.TestCase):
    """The whole-file checks themselves: each refuses a file broken in a way Excel would repair."""

    def broken(self, part, old, new):
        data = sample_workbook().to_bytes()
        src = zipfile.ZipFile(io.BytesIO(data))
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for info in src.infolist():
                body = src.read(info.filename)
                if info.filename == part:
                    self.assertIn(old, body, (part, old))
                    body = body.replace(old, new, 1)
                z.writestr(info, body)
        book = Book(out.getvalue())
        return schema_problems(book) + package_problems(book)

    def test_each_breakage_is_found(self):
        cases = [
            ("xl/styles.xml", b'<numFmts count="', b'<numFmts count="9'),
            ("xl/styles.xml", b"<fgColor", b"<bgColor rgb=\"FF000000\"/><fgColor"),
            ("xl/worksheets/sheet2.xml", b"<pane ", b'<selection pane="topLeft"/><pane '),
            ("xl/worksheets/sheet2.xml", b'<sheetPr><tabColor rgb="FFFFC000"/>', b'<sheetPr><pageSetUpPr/><tabColor rgb="FFFFC000"/>'),
            ("xl/worksheets/sheet2.xml", b'sqref="E24 E25"', b'sqref="E24 E25" bogus="1"'),
            ("xl/worksheets/sheet2.xml", b'showErrorMessage="1"', b'showErrorMessage="yes"'),
            ("xl/workbook.xml", b'sheetId="2"', b'sheetId="1"'),
            ("[Content_Types].xml", b'<Override PartName="/xl/sharedStrings.xml"', b'<Override PartName="/xl/sharedStringsX.xml"'),
            ("xl/_rels/workbook.xml.rels", b"relationships/styles", b"relationships/worksheet"),
            ("_rels/.rels", b"relationships/officeDocument", b"relationships/metadata/core-properties"),
            ("xl/sharedStrings.xml", b'count="', b'count="1'),
            ("xl/worksheets/sheet2.xml", b'<mergeCells count="1"', b'<mergeCells count="2"'),
            ("xl/worksheets/sheet2.xml", b"_xlfn.IFNA", b"IFNA"),
            ("xl/worksheets/sheet2.xml", b'<c r="E5"', b'<c r="E3"'),
            ("xl/worksheets/sheet2.xml", b'<brk id="28"', b'<brk id="1048576"'),
        ]
        for part, old, new in cases:
            self.assertNotEqual(self.broken(part, old, new), [], (part, new))


@unittest.skipUnless(importlib.util.find_spec("xlsxwriter"), "XlsxWriter is not installed")
class XlsxWriterCopyTest(unittest.TestCase):
    """fixtures/future_functions_xlsxwriter.json is a faithful copy of XlsxWriter's list."""

    def test_fixture_is_xlsxwriters_future_function_list(self):
        # New versions can change how the substitutions are implemented.
        # Check the actual OOXML for every function, independent of the source layout.
        import xlsxwriter
        stream = io.BytesIO()
        with xlsxwriter.Workbook(stream, {"use_future_functions": True, "in_memory": True}) as book:
            sheet = book.add_worksheet()
            for row, name in enumerate(XLSXWRITER_FUTURE):
                sheet.write_formula(row, 0, "=" + name + "(1)")
        with zipfile.ZipFile(stream) as archive:
            root = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
        actual = [cell.text for cell in root.iter(M + "f")]
        self.assertEqual(actual, [prefix + name + "(1)" for name, prefix in XLSXWRITER_FUTURE.items()])
        # Keep exact set equality for the original fixture's source release.
        if xlsxwriter.__version__ != "3.2.9":
            return
        source = Path(importlib.util.find_spec("xlsxwriter").origin).with_name("worksheet.py").read_text(encoding="utf-8")
        body = source[source.index("def _prepare_formula"):]
        body = body[:body.index("\n    def ", 10)]
        found = dict(re.findall(r're\.sub\(\s*r"\\b?\\?([A-Z][A-Z0-9.]*)\\\(",\s*"(_xlfn\.(?:_xlws\.)?)\1\(",'
                                r'\s*formula\s*\)', body))
        self.assertTrue(set(XLSXWRITER_FUTURE.items()) <= set(found.items()))
        version = re.search(r'__version__\s*=\s*"([^"]+)"', Path(importlib.util.find_spec("xlsxwriter").origin)
                            .read_text(encoding="utf-8"))
        if version and version.group(1) == "3.2.9":
            self.assertEqual(found, XLSXWRITER_FUTURE)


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

    def test_openpyxl_reads_the_feature_workbook(self):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(feature_workbook().to_bytes()))
        self.assertEqual(wb.sheetnames, ["Cover", "Model's view", "Values", "Styles", "Hidden", "Very hidden"])
        self.assertEqual([wb[n].sheet_state for n in ("Hidden", "Very hidden")], ["hidden", "veryHidden"])
        self.assertEqual(wb["Values"]["A1"].value, -5)
        self.assertEqual(wb["Cover"]["D1"].value, "= 15% of sales, per the 10-K")
        self.assertTrue(wb["Cover"]["D1"].quotePrefix)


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
        ws["B10"] = "=RRI(10,100,200)"
        ws["B11"] = "=LET(x,2,x*3)"
        ws["B12"] = '=CONCAT("a",A1)'
        ws["B13"] = "=XLOOKUP(2.5,A1:A2,A1:A2)"
        ws["B14"] = "=NETWORKDAYS.INTL(A3,A3+7)"
        ws["B15"] = '=SWITCH(2,1,"one",2,"two")'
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
        got = {ref: book.value("Calc", "B%d" % ref) for ref in range(1, 16)}
        self.assertEqual(float(got[1]), 3.0)
        self.assertEqual(float(got[2]), 4.0)
        self.assertEqual(got[3], "OK")
        self.assertEqual(float(got[4]), 5.0)
        self.assertEqual(float(got[5]), 2026.0)
        self.assertEqual(float(got[6]), 41.0)
        self.assertEqual(got[7], "1.5 & <ok>")
        self.assertEqual(float(got[8]), 0.0)
        self.assertEqual(got[9], "#DIV/0!")
        self.assertAlmostEqual(float(got[10]), 0.0717734625, places=8)
        self.assertEqual(float(got[11]), 6.0)
        self.assertEqual(got[12], "a1.5")
        self.assertEqual(float(got[13]), 2.5)
        self.assertEqual(float(got[14]), 5.0)                     # Saturday 28 November to the next Saturday
        self.assertEqual(got[15], "two")


def _schema_folder():
    folder = os.environ.get("INVESTMENTIDEAS_OOXML_SCHEMAS")
    if not folder or not os.path.isdir(folder):
        return None
    found = {}
    for dirpath, _, files in os.walk(folder):
        for name in files:
            found.setdefault(name, os.path.join(dirpath, name))
    need = ("sml.xsd", "opc-relationships.xsd", "opc-contentTypes.xsd", "shared-documentPropertiesExtended.xsd")
    return found if all(n in found for n in need) else None


@unittest.skipUnless(shutil.which("xmllint") and _schema_folder(),
                     "xmllint, or the ISO/IEC 29500 schemas named by INVESTMENTIDEAS_OOXML_SCHEMAS, are not present")
class XmllintSchemaTest(unittest.TestCase):
    """Every part of the raw files against the published schemas (as the review's validate.sh)."""

    def validate(self, data, schemas):
        problems = []
        with tempfile.TemporaryDirectory() as tmp:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                z.extractall(tmp)
            for dirpath, _, files in os.walk(tmp):
                for name in files:
                    path = os.path.join(dirpath, name)
                    rel = os.path.relpath(path, tmp).replace(os.sep, "/")
                    if rel.startswith("xl/theme/"):
                        if "dml-main.xsd" not in schemas:
                            problems.append("%s: dml-main.xsd is not in the schema folder" % rel)
                            continue
                        xsd = schemas["dml-main.xsd"]
                    elif rel.startswith("xl/") and rel.endswith(".xml"):
                        xsd = schemas["sml.xsd"]
                    elif rel.endswith(".rels"):
                        xsd = schemas["opc-relationships.xsd"]
                    elif rel == "[Content_Types].xml":
                        xsd = schemas["opc-contentTypes.xsd"]
                    elif rel == "docProps/app.xml":
                        xsd = schemas["shared-documentPropertiesExtended.xsd"]
                    else:
                        continue                                  # core.xml: Dublin Core needs the network
                    done = subprocess.run(["xmllint", "--nonet", "--noout", "--schema", xsd, path],
                                          capture_output=True, text=True, timeout=120)
                    for line in done.stderr.splitlines():
                        # The schema types <t> as a plain string, so it refuses the xml:space that Excel writes.
                        if line.endswith(("validates", "fails to validate")) or (
                                "XML/1998/namespace}space" in line and "element t:" in line):
                            continue
                        problems.append("%s: %s" % (rel, line.split(":", 1)[-1].strip()))
        return problems

    def test_raw_files_validate(self):
        schemas = _schema_folder()
        for build in (sample_workbook, feature_workbook):
            self.assertEqual(self.validate(build().to_bytes(), schemas), [], build.__name__)

    def test_fixture_matches_the_schema(self):
        schemas = _schema_folder()
        done = subprocess.run([sys.executable, "-I", str(FIXTURES / "make_sml_subset.py"),
                               os.path.dirname(schemas["sml.xsd"])], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), SCHEMA)


if __name__ == "__main__":
    unittest.main()

"""Write .xlsx workbooks with live formulas, using the Python standard library only.

The API is the part of openpyxl that a valuation workbook builder needs, with the
same names and call shapes: Workbook, create_sheet, ``ws.cell(row, column, value)``
and ``ws["A1"]``; Font, PatternFill, Border, Side and Alignment; number formats;
column widths and row heights; merged cells; frozen panes, gridlines, zoom and
tab colour; list validation; conditional formatting (DifferentialStyle and Rule);
internal and external hyperlinks; defined names; page setup, margins, print
titles, print area, manual page breaks, print options, headers and footers;
``get_column_letter`` and ``column_index_from_string``.

A builder written against openpyxl runs unchanged after one line::

    import investmentideas.xlsx as xlsx; xlsx.install_as_openpyxl()

which registers this module under the openpyxl import paths for the rest of the
process. New code can import the names from here directly.

What it adds to openpyxl:

* Cached values. ``cell.cached_value`` holds a formula's computed result, which
  is written beside the formula, so the file shows the engine's numbers in a
  viewer that does not recalculate. The workbook is always set to recalculate
  fully on load (``calcPr fullCalcOnLoad="1"``).
* Data validation shows its error alert by default, so a list refuses an entry
  that is not on it. (openpyxl's default lets any entry through.)
* Byte-identical output for the same workbook: fixed zip timestamps and part
  order, and no creation time unless one is set. (The deflate stream comes from
  zlib, so a different zlib build, such as zlib-ng, gives other bytes for the
  same parts.)
* Functions Excel added after the original file format (IFNA, XLOOKUP, LET,
  STDEV.S and the rest of Microsoft's future-function list) get the prefix the
  file format requires: ``_xlfn.``, ``_xlfn._xlws.`` for FILTER and SORT, and
  ``_xlpm.`` on the names a LET or LAMBDA declares. Without it Excel reads
  #NAME?. Functions that spill an array (FILTER, SORT, UNIQUE, SEQUENCE, VSTACK
  and the like) are refused in cell formulas, because a spilled result needs a
  dynamic-array cell, which this module does not write.

Text and formulas. As in openpyxl, a string that starts with "=" is a formula.
Before it is accepted it is checked, and text that cannot be a formula (for
example "=> see note" or "= 15% of sales") is refused with the cell named,
because Excel would otherwise repair the file and drop the cell. The formulas
of validations, conditional formats and defined names get the same checks when
the file is written, and so does every sheet a formula names: a reference to a
sheet the workbook does not have, or to another workbook, is refused. So is a
formula Excel would not load: a known function given too few or too many
arguments, a call with more than 255 arguments, functions nested more than 64
deep, or a text value longer than 255 characters. In a cell formula, a range
where Excel takes one value (=SUM(A2:A4*2), =ABS(A2:A4), =A2:A4) is refused too:
Excel would use only the cell in the formula's own row or column (implicit
intersection), so the file would hold a cached value Excel does not compute.
Inside SUMPRODUCT, the vectors of LOOKUP and the other arguments that Excel and
LibreOffice both work out as arrays, such an expression is accepted. An
_xHHHH_ run in a formula, a cached text value, a sheet name or a defined name is
refused, since Excel and LibreOffice decode it differently there; in cell text
and the other text attributes it is kept as typed. Text that must be stored as written, whatever it starts with, goes through
``cell.set_text(s)`` or ``ws.cell(row, column, s, data_type="s")``: it is never
read as a formula or an error code. Text that starts with "=" gets the quote
prefix, so it stays text when edited in Excel; on that text path, so does text
that starts with "+", "-" or "@", reads as a number (an ID such as a CIK), or is
TRUE, FALSE or an error code such as #N/A. A
builder should use that path for every string it did not write itself, such as
notes and source titles from a model.

A date, time or duration written into a cell gives it a date format unless it
already has one, as in openpyxl; a number format set afterwards wins.

Text is XML-escaped, and characters that XML 1.0 forbids are dropped, with the
Unicode non-characters (U+FFFE, U+FDD0 and the like). Lengths are counted as
Excel counts them, in UTF-16 units. Strings go in a shared-string table, which
is how Excel itself stores them. Numbers beyond Excel's range (above
9.99999999999999E+307) are refused, and subnormal ones are stored as 0. A theme
part (Excel's Office theme, as Excel 2013 to 2022 write it) is written when a
theme colour or a theme font is used, so they show the same in every
application. Reading workbooks is not supported. The sheet name "History",
which Excel's user interface reserves for change tracking, is accepted: the
file format does not reserve it.
"""
import datetime as _dt
import io
import math
import numbers
import os
import re
import sys
import types
import zipfile
from collections.abc import Mapping
from decimal import Decimal

__all__ = [
    "Workbook", "Worksheet", "Cell", "Color", "Font", "PatternFill", "Side", "Border",
    "Alignment", "NamedStyle", "DifferentialStyle", "Rule", "CellIsRule", "FormulaRule",
    "DataValidation", "Hyperlink", "DefinedName", "DefinedNameDict", "PageMargins",
    "PrintPageSetup", "PrintOptions", "PageSetupProperties", "WorksheetProperties",
    "Outline", "SheetView", "Pane", "Selection", "Break", "RowBreak", "ColBreak",
    "CalcProperties", "DocumentProperties", "get_column_letter", "column_index_from_string",
    "coordinate_to_tuple", "range_boundaries", "quote_sheetname", "install_as_openpyxl",
    "escape_header_footer",
]

MAX_ROW = 1048576
MAX_COLUMN = 16384
MAX_STRING = 32767           # UTF-16 units in one cell
MAX_FORMULA = 8192           # UTF-16 units in one formula
MAX_BREAKS = 1026            # manual page breaks per sheet
MAX_CELL_FORMATS = 65490     # distinct cell formats in a workbook
MAX_NUMBER_FORMATS = 250     # custom number formats in a workbook (200 to 250, by language)
MAX_URL = 2079               # characters in a hyperlink target
MAX_LINKS = 65530            # hyperlinks on one sheet
MAX_OUTLINE = 7              # outline (group) levels
MAX_FONTS = 512              # fonts in a workbook
MAX_LITERAL = 255            # UTF-16 units in a text value inside a formula
MAX_ARGUMENTS = 255          # arguments in one function call
MAX_NESTING = 64             # levels of functions nested inside one another
ERROR_CODES = ("#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A")
# A formula's cached result may also be one of the error values Excel 365 added.
_CACHED_ERRORS = ERROR_CODES + ("#GETTING_DATA", "#SPILL!", "#CALC!", "#FIELD!", "#BLOCKED!", "#UNKNOWN!",
                                "#BUSY!", "#CONNECT!", "#PYTHON!")
_MAX_NUMBER = 9.99999999999999e307    # Excel's largest number
_MIN_NORMAL = 2.2250738585072014e-308  # Excel's smallest; a smaller magnitude is stored as 0

_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
_REL_DOC = _NS_R + "/officeDocument"
_REL_SHEET = _NS_R + "/worksheet"
_REL_STYLES = _NS_R + "/styles"
_REL_SST = _NS_R + "/sharedStrings"
_REL_LINK = _NS_R + "/hyperlink"
_REL_APP = _NS_R + "/extended-properties"
_REL_CORE = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
_CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
_CT_BOOK = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
_CT_SHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
_CT_STYLES = "application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"
_CT_SST = "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"
_CT_CORE = "application/vnd.openxmlformats-package.core-properties+xml"
_CT_APP = "application/vnd.openxmlformats-officedocument.extended-properties+xml"
_XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_ZIP_TIME = (1980, 1, 1, 0, 0, 0)

# ---------------------------------------------------------------- text and numbers

# Characters XML 1.0 forbids (controls, lone surrogates, U+FFFE and U+FFFF), and the other Unicode
# non-characters (U+FDD0 to U+FDEF and the last two code points of every plane), which are reserved
# for internal use and never text.
_NONCHARACTERS = "".join(chr(plane * 0x10000 + 0xFFFE) + chr(plane * 0x10000 + 0xFFFF) for plane in range(1, 17))
_XML_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufdd0-\ufdef\ufffe\uffff%s]" % _NONCHARACTERS)
_EXCEL_ESCAPE = re.compile("_(x[0-9A-Fa-f]{4}_)")


def _s(text):
    """A plain str. A str subclass (a str-valued Enum, numpy.str_) gives its characters, not its name."""
    return str.__str__(text) if isinstance(text, str) else str(text)


def _clean(text):
    """Drop the characters XML 1.0 does not allow."""
    return _XML_ILLEGAL.sub("", text)


def _len16(text):
    """Length as Excel counts it: UTF-16 code units, so a character outside the BMP counts twice."""
    if text.isascii():
        return len(text)
    return len(text) + sum(1 for ch in text if ord(ch) > 0xFFFF)


def _xml_escape(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\r", "&#13;")


def _plain(text):
    """Escape text for element content outside SpreadsheetML (relationships, document properties)."""
    return _xml_escape(_clean(_s(text)))


def _esc(text):
    """Escape SpreadsheetML text (ST_Xstring), which Excel decodes: XML escapes, and a literal
    _xHHHH_ written as _x005F_xHHHH_ so it is shown as typed rather than decoded."""
    return _xml_escape(_EXCEL_ESCAPE.sub(r"_x005F_\1", _clean(_s(text))))


def _quote(escaped):
    return escaped.replace('"', "&quot;").replace("\n", "&#10;").replace("\t", "&#9;")


def _att(text):
    """Escape SpreadsheetML text for an attribute value."""
    return _quote(_esc(text))


def _att_plain(text):
    """Escape text for an attribute value outside SpreadsheetML."""
    return _quote(_plain(text))


def _cell_text(text):
    """Element text of a string cell: escaped, with a literal _xHHHH_ protected from decoding."""
    return _esc(text)


def _t(text):
    """A <t> element, keeping leading and trailing white space."""
    body = _cell_text(text)
    if text[:1].isspace() or text[-1:].isspace():
        return '<t xml:space="preserve">%s</t>' % body
    return "<t>%s</t>" % body


def _num(v):
    """A number as the file stores it: integers without a decimal point, floats in shortest form.

    An int subclass (IntEnum, IntFlag, numpy integers) is written as its value on every Python version."""
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, numbers.Integral):
        whole = int(v)
        _float(whole)
        return str(whole)
    f = _float(v)
    if f.is_integer() and abs(f) < 1e15:
        return str(int(f))
    if abs(f) < _MIN_NORMAL:
        return "0"                      # a subnormal number, which Excel holds as 0
    return repr(f)


def _float(v):
    """float(v), refusing what Excel cannot hold (beyond 9.99999999999999E+307) with a ValueError."""
    try:
        f = float(v)
    except OverflowError:
        f = math.inf
    if not math.isfinite(f) or abs(f) > _MAX_NUMBER:
        raise ValueError("Excel cannot store %r (its numbers end at 9.99999999999999E+307)" % (v,))
    return f


def _int_in(label, v, lo, hi):
    """An integer setting: None, an int or a string of digits, from lo to hi."""
    if v is None:
        return None
    if isinstance(v, str) and re.match(r"^\s*-?\d+\s*$", v):
        v = int(v)
    if isinstance(v, bool) or not isinstance(v, numbers.Integral) or not lo <= v <= hi:
        raise ValueError("%s must be a whole number from %d to %d: %r" % (label, lo, hi, v))
    return int(v)


def _measure(label, v, lo, hi):
    """A size setting (points, characters): None, a number or a numeric string, from lo to hi."""
    if v is None:
        return None
    if isinstance(v, str):
        try:
            v = float(v)
        except ValueError:
            raise ValueError("%s must be a number from %s to %s: %r" % (label, lo, hi, v))
    if isinstance(v, bool) or not isinstance(v, (numbers.Real, Decimal)) or not lo <= float(v) <= hi:
        raise ValueError("%s must be a number from %s to %s: %r" % (label, lo, hi, v))
    return v


def _bool(v):
    return "1" if v else "0"


_EPOCH = _dt.datetime(1899, 12, 30)


def _serial(v):
    """Excel's 1900-system serial number for a date, datetime or time, or a timedelta in days."""
    if isinstance(v, _dt.timedelta):
        return v.days + (v.seconds + v.microseconds / 1e6) / 86400.0
    if isinstance(v, _dt.time):
        if v.tzinfo is not None:
            raise ValueError("times with a time zone cannot be stored; convert to local time first")
        return (v.hour * 3600 + v.minute * 60 + v.second + v.microsecond / 1e6) / 86400.0
    if isinstance(v, _dt.datetime):
        if v.tzinfo is not None:
            raise ValueError("datetimes with a time zone cannot be stored; convert to local time first")
        whole = v
    else:
        whole = _dt.datetime(v.year, v.month, v.day)
    if whole < _dt.datetime(1900, 1, 1):
        raise ValueError("Excel cannot store dates before 1 January 1900: %r" % (v,))
    delta = whole - _EPOCH
    days = delta.days + (delta.seconds + delta.microseconds / 1e6) / 86400.0
    if whole < _dt.datetime(1900, 3, 1):
        days -= 1                       # Excel counts a 29 February 1900 that never was
    return days


# Future functions: every function Excel added after the original file format's function list
# (ECMA-376 1st edition, ISO/IEC 29500 18.17.7) is stored with a prefix, or Excel reads #NAME?.
# The list is Microsoft's future-function table ([MS-XLSX] 2.2.2, Formulas), as XlsxWriter 3.2.9
# reproduces it, with ENCODEURL, which that copy leaves out, and the Excel 365 functions released
# after it. NETWORKDAYS.INTL, WORKDAY.INTL and ISO.CEILING are in the original list and take no prefix.
_XLFN_2010_2019 = """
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
"""
_XLFN_365 = """
ANCHORARRAY ARRAYTOTEXT BYCOL BYROW CHOOSECOLS CHOOSEROWS DROP EXPAND HSTACK IMAGE ISOMITTED LAMBDA LET
MAKEARRAY MAP RANDARRAY REDUCE SCAN SEQUENCE SINGLE SORTBY TAKE TEXTAFTER TEXTBEFORE TEXTSPLIT TOCOL TOROW
UNIQUE VALUETOTEXT VSTACK WRAPCOLS WRAPROWS XLOOKUP XMATCH
COPILOT DETECTLANGUAGE FIELDVALUE GROUPBY PERCENTOF PIVOTBY REGEXEXTRACT REGEXREPLACE REGEXTEST STOCKHISTORY
TRANSLATE TRIMRANGE
"""
_XLWS = "FILTER SORT"                    # stored as _xlfn._xlws.FILTER and _xlfn._xlws.SORT
_FUTURE = dict.fromkeys((_XLFN_2010_2019 + _XLFN_365).split(), "_xlfn.")
_FUTURE.update(dict.fromkeys(_XLWS.split(), "_xlfn._xlws."))
_FUTURE_FUNCTIONS = sorted(_FUTURE, key=len, reverse=True)
# Functions whose result spills over neighbouring cells. A spilled result needs a dynamic-array cell
# (the cm attribute and a metadata part), which this module does not write; without one, Excel 365
# shows the formula with an implicit-intersection @ and a single value.
_SPILLING = frozenset("""
ANCHORARRAY BYCOL BYROW CHOOSECOLS CHOOSEROWS DROP EXPAND FILTER GROUPBY HSTACK MAKEARRAY MAP PIVOTBY
RANDARRAY SCAN SEQUENCE SORT SORTBY STOCKHISTORY TAKE TEXTSPLIT TOCOL TOROW TRIMRANGE UNIQUE VSTACK WRAPCOLS
WRAPROWS
""".split())

# What Excel's formula parser knows of each function: the fewest and most arguments it takes, and what
# each argument takes, one letter an argument, the last repeating: v one value (a range there is cut to
# the one cell in the formula's row or column, by implicit intersection), r a reference or a value, as
# given, a an array (an expression over a range is worked out whole, as in SUMPRODUCT), - no argument.
# The functions of the 1997-2003 file format follow its function table (BIFF8, as xlrd 2.0 reproduces
# it), with these changes: the most arguments of a variadic function is 255, as from Excel 2007 (30
# before); FIXED takes 1 to 3, GETPIVOTDATA and RTD 2 or more, as Excel 2007 and later do; PHONETIC
# takes a reference. An argument is marked a only where both Excel and LibreOffice work an expression
# over a range out whole in an ordinary cell: Excel's table marks it an array (or, for the vectors of
# LOOKUP, Excel documents it so) and LibreOffice 26.2 computes it whole. So CHITEST and the coefficients
# of SERIESSUM, arrays in Excel's table that LibreOffice cuts to one cell, take r. Functions added
# later (the Analysis ToolPak, Excel 2007 and the future-function list) take r, except the array
# arguments of AGGREGATE, COVARIANCE.P and .S, FORECAST.ETS and its SEASONALITY and STAT forms,
# MODE.MULT, MODE.SNGL, XLOOKUP and XMATCH, which both work out whole. INDEX's first argument is
# worked out whole when the INDEX is the lookup array of MATCH (MATCH(1,INDEX((A1:A9=1)*(B1:B9=2),0),0)),
# as both do, but not elsewhere: LibreOffice cuts it. A function not listed is checked only against
# the 255-argument limit.
_FUNCTION_TABLE = """
ABS 1 1 v       ACCRINT 6 8 r       ACCRINTM 3 5 r      ACOS 1 1 v          ACOSH 1 1 v         ACOT 1 1 r
ACOTH 1 1 r     ADDRESS 2 5 v       AGGREGATE 3 255 vva AMORDEGRC 6 7 r     AMORLINC 6 7 r      AND 1 255 r
ANCHORARRAY 1 1 r ARABIC 1 1 r      AREAS 1 1 r         ARRAYTOTEXT 1 2 r   ASC 1 1 v           ASIN 1 1 v
ASINH 1 1 v     ATAN 1 1 v          ATAN2 2 2 v         ATANH 1 1 v         AVEDEV 1 255 r      AVERAGE 1 255 r
AVERAGEA 1 255 r AVERAGEIF 2 3 r    AVERAGEIFS 3 255 r  BAHTTEXT 1 1 v      BASE 2 3 r          BESSELI 2 2 r
BESSELJ 2 2 r   BESSELK 2 2 r       BESSELY 2 2 r       BETA.DIST 4 6 r     BETA.INV 3 5 r      BETADIST 3 5 v
BETAINV 3 5 v   BIN2DEC 1 1 r       BIN2HEX 1 2 r       BIN2OCT 1 2 r       BINOM.DIST 4 4 r    BINOM.DIST.RANGE 3 4 r
BINOM.INV 3 3 r BINOMDIST 4 4 v     BITAND 2 2 r        BITLSHIFT 2 2 r     BITOR 2 2 r         BITRSHIFT 2 2 r
BITXOR 2 2 r    BYCOL 1 2 r         BYROW 1 2 r         CEILING 2 2 v       CEILING.MATH 1 3 r  CEILING.PRECISE 1 2 r
CELL 1 2 vr     CHAR 1 1 v          CHIDIST 2 2 v       CHIINV 2 2 v        CHISQ.DIST 3 3 r    CHISQ.DIST.RT 2 2 r
CHISQ.INV 2 2 r CHISQ.INV.RT 2 2 r  CHISQ.TEST 2 2 r    CHITEST 2 2 r       CHOOSE 2 255 vr     CHOOSECOLS 2 255 r
CHOOSEROWS 2 255 r CLEAN 1 1 v      CODE 1 1 v          COLUMN 0 1 r        COLUMNS 1 1 r       COMBIN 2 2 v
COMBINA 2 2 r   COMPLEX 2 3 r       CONCAT 1 255 r      CONCATENATE 0 255 v CONFIDENCE 3 3 v    CONFIDENCE.NORM 3 3 r
CONFIDENCE.T 3 3 r CONVERT 3 3 r    CORREL 2 2 a        COS 1 1 v           COSH 1 1 v          COT 1 1 r
COTH 1 1 r      COUNT 0 255 r       COUNTA 0 255 r      COUNTBLANK 1 1 r    COUNTIF 2 2 rv      COUNTIFS 2 255 r
COUPDAYBS 3 4 r COUPDAYS 3 4 r      COUPDAYSNC 3 4 r    COUPNCD 3 4 r       COUPNUM 3 4 r       COUPPCD 3 4 r
COVAR 2 2 a     COVARIANCE.P 2 2 a  COVARIANCE.S 2 2 a  CRITBINOM 3 3 v     CSC 1 1 r           CSCH 1 1 r
CUBEKPIMEMBER 3 4 r CUBEMEMBER 2 3 r CUBEMEMBERPROPERTY 3 3 r CUBERANKEDMEMBER 3 4 r CUBESET 2 5 r CUBESETCOUNT 1 1 r
CUBEVALUE 1 255 r CUMIPMT 6 6 r     CUMPRINC 6 6 r      DATE 3 3 v          DATEDIF 3 3 v       DATEVALUE 1 1 v
DAVERAGE 3 3 r  DAY 1 1 v           DAYS 2 2 r          DAYS360 2 3 v       DB 4 5 v            DCOUNT 3 3 r
DCOUNTA 3 3 r   DDB 4 5 v           DEC2BIN 1 2 r       DEC2HEX 1 2 r       DEC2OCT 1 2 r       DECIMAL 2 2 r
DEGREES 1 1 v   DELTA 1 2 r         DEVSQ 1 255 r       DGET 3 3 r          DISC 4 5 r          DMAX 3 3 r
DMIN 3 3 r      DOLLAR 1 2 v        DOLLARDE 2 2 r      DOLLARFR 2 2 r      DPRODUCT 3 3 r      DROP 2 3 r
DSTDEV 3 3 r    DSTDEVP 3 3 r       DSUM 3 3 r          DURATION 5 6 r      DVAR 3 3 r          DVARP 3 3 r
ECMA.CEILING 2 2 r EDATE 2 2 r      EFFECT 2 2 r        ENCODEURL 1 1 r     EOMONTH 2 2 r       ERF 1 2 r
ERF.PRECISE 1 1 r ERFC 1 1 r        ERFC.PRECISE 1 1 r  ERROR.TYPE 1 1 v    EVEN 1 1 v          EXACT 2 2 v
EXP 1 1 v       EXPAND 2 4 r        EXPON.DIST 3 3 r    EXPONDIST 3 3 v     F.DIST 4 4 r        F.DIST.RT 3 3 r
F.INV 3 3 r     F.INV.RT 3 3 r      F.TEST 2 2 r        FACT 1 1 v          FACTDOUBLE 1 1 r    FALSE 0 0 -
FDIST 3 3 v     FILTER 2 3 r        FILTERXML 2 2 r     FIND 2 3 v          FINDB 2 3 v         FINV 3 3 v
FISHER 1 1 v    FISHERINV 1 1 v     FIXED 1 3 v         FLOOR 2 2 v         FLOOR.MATH 1 3 r    FLOOR.PRECISE 1 2 r
FORECAST 3 3 vaa FORECAST.ETS 3 6 raar FORECAST.ETS.CONFINT 3 7 r    FORECAST.ETS.SEASONALITY 2 4 aar
FORECAST.ETS.STAT 3 6 aar FORECAST.LINEAR 3 3 r   FORMULATEXT 1 1 r FREQUENCY 2 2 r FTEST 2 2 a      FV 3 5 v
FVSCHEDULE 2 2 r GAMMA 1 1 r        GAMMA.DIST 4 4 r    GAMMA.INV 3 3 r     GAMMADIST 4 4 v     GAMMAINV 3 3 v
GAMMALN 1 1 v   GAMMALN.PRECISE 1 1 r GAUSS 1 1 r       GCD 1 255 r         GEOMEAN 1 255 r     GESTEP 1 2 r
GETPIVOTDATA 2 255 rv GROWTH 1 4 rrrv HARMEAN 1 255 r   HEX2BIN 1 2 r       HEX2DEC 1 1 r       HEX2OCT 1 2 r
HLOOKUP 3 4 vrrv HOUR 1 1 v         HSTACK 1 255 r      HYPERLINK 1 2 v     HYPGEOM.DIST 5 5 r  HYPGEOMDIST 4 4 v
IF 2 3 vrr      IFERROR 2 2 r       IFNA 2 2 r          IFS 2 255 r         IMABS 1 1 r         IMAGINARY 1 1 r
IMARGUMENT 1 1 r IMCONJUGATE 1 1 r  IMCOS 1 1 r         IMCOSH 1 1 r        IMCOT 1 1 r         IMCSC 1 1 r
IMCSCH 1 1 r    IMDIV 2 2 r         IMEXP 1 1 r         IMLN 1 1 r          IMLOG10 1 1 r       IMLOG2 1 1 r
IMPOWER 2 2 r   IMPRODUCT 1 255 r   IMREAL 1 1 r        IMSEC 1 1 r         IMSECH 1 1 r        IMSIN 1 1 r
IMSINH 1 1 r    IMSQRT 1 1 r        IMSUB 2 2 r         IMSUM 1 255 r       IMTAN 1 1 r         INDEX 2 4 rvvv
INDIRECT 1 2 v  INFO 1 1 v          INT 1 1 v           INTERCEPT 2 2 a     INTRATE 4 5 r       IPMT 4 6 v
IRR 1 2 rv      ISBLANK 1 1 v       ISERR 1 1 v         ISERROR 1 1 v       ISEVEN 1 1 r        ISFORMULA 1 1 r
ISLOGICAL 1 1 v ISNA 1 1 v          ISNONTEXT 1 1 v     ISNUMBER 1 1 v      ISO.CEILING 1 2 r   ISODD 1 1 r
ISOMITTED 1 1 r ISOWEEKNUM 1 1 r    ISPMT 4 4 v         ISREF 1 1 r         ISTEXT 1 1 v        JIS 1 1 r
KURT 1 255 r    LAMBDA 1 255 r      LARGE 2 2 rv        LCM 1 255 r         LEFT 1 2 v          LEFTB 1 2 v
LEN 1 1 v       LENB 1 1 v          LET 3 255 r         LINEST 1 4 rrvv     LN 1 1 v            LOG 1 2 v
LOG10 1 1 v     LOGEST 1 4 rrvv     LOGINV 3 3 v        LOGNORM.DIST 4 4 r  LOGNORM.INV 3 3 r   LOGNORMDIST 3 3 v
LOOKUP 2 3 vaa  LOWER 1 1 v         MAKEARRAY 3 3 r     MAP 2 255 r         MATCH 2 3 vrr       MAX 1 255 r
MAXA 1 255 r    MAXIFS 3 255 r      MDETERM 1 1 a       MDURATION 5 6 r     MEDIAN 1 255 r      MID 3 3 v
MIDB 3 3 v      MIN 1 255 r         MINA 1 255 r        MINIFS 3 255 r      MINUTE 1 1 v        MINVERSE 1 1 a
MIRR 3 3 rvv    MMULT 2 2 a         MOD 2 2 v           MODE 1 255 a        MODE.MULT 1 255 a   MODE.SNGL 1 255 a
MONTH 1 1 v     MROUND 2 2 r        MULTINOMIAL 1 255 r MUNIT 1 1 r         N 1 1 r             NA 0 0 -
NEGBINOM.DIST 4 4 r NEGBINOMDIST 3 3 v NETWORKDAYS 2 3 r NETWORKDAYS.INTL 2 4 r NOMINAL 2 2 r     NORM.DIST 4 4 r
NORM.INV 3 3 r  NORM.S.DIST 2 2 r   NORM.S.INV 1 1 r    NORMDIST 4 4 v      NORMINV 3 3 v       NORMSDIST 1 1 v
NORMSINV 1 1 v  NOT 1 1 v           NOW 0 0 -           NPER 3 5 v          NPV 2 255 vr        NUMBERVALUE 1 3 r
OCT2BIN 1 2 r   OCT2DEC 1 1 r       OCT2HEX 1 2 r       ODD 1 1 v           ODDFPRICE 8 9 r     ODDFYIELD 8 9 r
ODDLPRICE 7 8 r ODDLYIELD 7 8 r     OFFSET 3 5 rvvvv    OR 1 255 r          PDURATION 3 3 r     PEARSON 2 2 a
PERCENTILE 2 2 rv PERCENTILE.EXC 2 2 r PERCENTILE.INC 2 2 r PERCENTRANK 2 3 rv PERCENTRANK.EXC 2 3 r
PERCENTRANK.INC 2 3 r
PERMUT 2 2 v    PERMUTATIONA 2 2 r  PHI 1 1 r           PHONETIC 1 1 r      PI 0 0 -            PMT 3 5 v
POISSON 3 3 v   POISSON.DIST 3 3 r  POWER 2 2 v         PPMT 4 6 v          PRICE 6 7 r         PRICEDISC 4 5 r
PRICEMAT 5 6 r  PROB 3 4 aav        PRODUCT 0 255 r     PROPER 1 1 v        PV 3 5 v            QUARTILE 2 2 rv
QUARTILE.EXC 2 2 r QUARTILE.INC 2 2 r QUOTIENT 2 2 r    RADIANS 1 1 v       RAND 0 0 -          RANDARRAY 0 5 r
RANDBETWEEN 2 2 r RANK 2 3 vrv      RANK.AVG 2 3 r      RANK.EQ 2 3 r       RATE 3 6 v          RECEIVED 4 5 r
REDUCE 2 3 r    REPLACE 4 4 v       REPLACEB 4 4 v      REPT 2 2 v          RIGHT 1 2 v         RIGHTB 1 2 v
ROMAN 1 2 v     ROUND 2 2 v         ROUNDDOWN 2 2 v     ROUNDUP 2 2 v       ROW 0 1 r           ROWS 1 1 r
RRI 3 3 r       RSQ 2 2 a           RTD 2 255 v         SCAN 2 3 r          SEARCH 2 3 v        SEARCHB 2 3 v
SEC 1 1 r       SECH 1 1 r          SECOND 1 1 v        SEQUENCE 1 4 r      SERIESSUM 4 4 vvvr  SHEET 0 1 r
SHEETS 0 1 r    SIGN 1 1 v          SIN 1 1 v           SINGLE 1 1 r        SINH 1 1 v          SKEW 1 255 r
SKEW.P 1 255 r  SLN 3 3 v           SLOPE 2 2 a         SMALL 2 2 rv        SORT 1 4 r          SORTBY 2 255 r
SQRT 1 1 v      SQRTPI 1 1 r        STANDARDIZE 3 3 v   STDEV 1 255 r       STDEV.P 1 255 r     STDEV.S 1 255 r
STDEVA 1 255 r  STDEVP 1 255 r      STDEVPA 1 255 r     STEYX 2 2 a         SUBSTITUTE 3 4 v    SUBTOTAL 2 255 vr
SUM 0 255 r     SUMIF 2 3 rvr       SUMIFS 3 255 r      SUMPRODUCT 1 255 a  SUMSQ 0 255 r       SUMX2MY2 2 2 a
SUMX2PY2 2 2 a  SUMXMY2 2 2 a       SWITCH 3 255 r      SYD 4 4 v           T 1 1 r             T.DIST 3 3 r
T.DIST.2T 2 2 r T.DIST.RT 2 2 r     T.INV 2 2 r         T.INV.2T 2 2 r      T.TEST 4 4 r        TAKE 2 3 r
TAN 1 1 v       TANH 1 1 v          TBILLEQ 3 3 r       TBILLPRICE 3 3 r    TBILLYIELD 3 3 r    TDIST 3 3 v
TEXT 2 2 v      TEXTAFTER 2 6 r     TEXTBEFORE 2 6 r    TEXTJOIN 3 255 r    TEXTSPLIT 2 6 r     TIME 3 3 v
TIMEVALUE 1 1 v TINV 2 2 v          TOCOL 1 3 r         TODAY 0 0 -         TOROW 1 3 r         TRANSPOSE 1 1 a
TREND 1 4 rrrv  TRIM 1 1 v          TRIMMEAN 2 2 rv     TRUE 0 0 -          TRUNC 1 2 v         TTEST 4 4 aavv
TYPE 1 1 v      UNICHAR 1 1 r       UNICODE 1 1 r       UNIQUE 1 3 r        UPPER 1 1 v         VALUE 1 1 v
VALUETOTEXT 1 2 r VAR 1 255 r       VAR.P 1 255 r       VAR.S 1 255 r       VARA 1 255 r        VARP 1 255 r
VARPA 1 255 r   VDB 5 7 v           VLOOKUP 3 4 vrrv    VSTACK 1 255 r      WEBSERVICE 1 1 r    WEEKDAY 1 2 v
WEEKNUM 1 2 r   WEIBULL 4 4 v       WEIBULL.DIST 4 4 r  WORKDAY 2 3 r       WORKDAY.INTL 2 4 r  WRAPCOLS 2 3 r
WRAPROWS 2 3 r  XIRR 2 3 r          XLOOKUP 3 6 raar    XMATCH 2 4 rar      XNPV 3 3 r          XOR 1 255 r
YEAR 1 1 v      YEARFRAC 2 3 r      YIELD 6 7 r         YIELDDISC 4 5 r     YIELDMAT 5 6 r      Z.TEST 2 3 r
ZTEST 2 3 rv
"""
_FUNCTIONS = {}
_rows = _FUNCTION_TABLE.split()
for _i in range(0, len(_rows), 4):
    _FUNCTIONS[_rows[_i]] = (int(_rows[_i + 1]), int(_rows[_i + 2]), _rows[_i + 3])
del _rows, _i
_INDEX_IN_MATCH = (2, 4, "avvv")           # INDEX as the lookup array of MATCH

# A formula as tokens. Every character lands in exactly one token, so joining the tokens gives
# back the text unchanged.
_TOKEN_RE = re.compile(r"""
    (?P<str>"(?:[^"]|"")*")
  | (?P<badstr>".*)
  | (?P<sheet>'(?:[^']|'')*')
  | (?P<badsheet>'.*)
  | (?P<arr>\{(?:"(?:[^"]|"")*"|[^"{}])*\})
  | (?P<ws>\s+)
  | (?P<err>\#(?:NULL!|DIV/0!|VALUE!|REF!|NAME\?|NUM!|N/A|GETTING_DATA|SPILL!|CALC!|FIELD!|BLOCKED!|UNKNOWN!
              |BUSY!|CONNECT!|PYTHON!))
  | (?P<num>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)
  | (?P<name>(?:[^\W\d]|[\\$])(?:[\w.$?\\!]|\[(?:[^\[\]]|\[[^\[\]]*\])*\])*)
  | (?P<op><=|>=|<>|[-+*/^&=<>%:,;(){}@#!])
  | (?P<other>.)
""", re.VERBOSE | re.DOTALL | re.IGNORECASE)
_BINARY_OPS = frozenset(("+", "-", "*", "/", "^", "&", "=", "<", ">", "<=", ">=", "<>", ":"))
_OPERANDS = frozenset(("str", "sheet", "arr", "err", "num", "name"))


def _tokens(text):
    """(kind, text) pairs; a quoted sheet name, '!' and the reference after it become one name."""
    out, pos, n = [], 0, len(text)
    while pos < n:
        m = _TOKEN_RE.match(text, pos)
        out.append((m.lastgroup, m.group()))
        pos = m.end()
    merged = []
    for kind, tok in out:
        if merged and merged[-1][0] == "sheet!" and kind == "name":
            merged[-1] = ("name", merged[-1][1] + tok)
        elif merged and merged[-1][0] == "sheet" and tok == "!":
            merged[-1] = ("sheet!", merged[-1][1] + tok)
        else:
            merged.append((kind, tok))
    return [("name", t) if k == "sheet!" else (k, t) for k, t in merged]


def _function_name(tok):
    """The function a name token calls, upper case and without a future-function prefix."""
    upper = tok.upper()
    for prefix in ("_XLFN._XLWS.", "_XLFN."):
        if upper.startswith(prefix):
            return upper[len(prefix):]
    return upper


def _bare(tok):
    """A name with no sheet, no $ and no brackets, so it can be a LET or LAMBDA name."""
    return not any(ch in tok for ch in "!$[]'")


def _translate(toks):
    """Prefix future functions and LET/LAMBDA names in a token list; returns the stored text."""
    return "".join(_translated(toks))


def _translated(toks):
    """The tokens' texts as stored: future functions and LET/LAMBDA names prefixed."""
    texts = [t for _, t in toks]
    close, stack = {}, []
    for i, (kind, tok) in enumerate(toks):
        if tok == "(" and kind == "op":
            stack.append(i)
        elif tok == ")" and kind == "op" and stack:
            close[stack.pop()] = i

    def nxt(i, end):
        i += 1
        while i < end and toks[i][0] == "ws":
            i += 1
        return i

    def args(open_, end):
        """Token ranges of the arguments between a '(' and its ')'."""
        out, depth, start = [], 0, open_ + 1
        for i in range(open_ + 1, end):
            tok = toks[i][1] if toks[i][0] == "op" else None
            if tok == "(":
                depth += 1
            elif tok == ")":
                depth -= 1
            elif tok == "," and depth == 0:
                out.append((start, i))
                start = i + 1
        out.append((start, end))
        return out

    def param(span, func, k):
        """Prefix the LET or LAMBDA name in an argument; return it upper case."""
        idx = [i for i in range(*span) if toks[i][0] != "ws"]
        if len(idx) != 1 or toks[idx[0]][0] != "name" or not _bare(toks[idx[0]][1]):
            raise ValueError("argument %d of %s must be a name" % (k + 1, func))
        name = toks[idx[0]][1]
        if name.lower().startswith("_xlpm."):
            name = name[6:]
        if not _NAME_RE.match(name) or _CELL_RE.match(name) or _R1C1_RE.match(name):
            raise ValueError("%r cannot be a %s name" % (name, func))
        texts[idx[0]] = "_xlpm." + name
        return name.upper()

    def is_lambda(span):
        idx = [i for i in range(*span) if toks[i][0] != "ws"]
        return len(idx) > 1 and toks[idx[0]][0] == "name" and _function_name(toks[idx[0]][1]) == "LAMBDA" \
            and toks[idx[1]] == ("op", "(")

    def walk(start, end, scope):
        """scope maps each LET or LAMBDA name in force to whether it can be called: a LAMBDA
        parameter, or a LET name bound to a LAMBDA. Another LET name followed by '(' is the
        function of that name (LET(rate, 5%, RATE(...)) calls RATE)."""
        i = start
        while i < end:
            kind, tok = toks[i]
            if kind != "name":
                i += 1
                continue
            j = nxt(i, end)
            call = j < end and toks[j] == ("op", "(") and j in close
            local = tok[6:] if tok.lower().startswith("_xlpm.") else tok
            if _bare(tok) and local.upper() in scope and (scope[local.upper()] or not call):
                texts[i] = "_xlpm." + local
                i += 1
                continue
            if not call:
                i += 1
                continue
            func = _function_name(tok)
            if func in _FUTURE and _bare(tok):
                texts[i] = _FUTURE[func] + func
            if func in ("LET", "LAMBDA") and _bare(tok):
                spans = args(j, close[j])
                inner = dict(scope)
                if func == "LET":
                    if len(spans) < 3 or len(spans) % 2 == 0:
                        raise ValueError("LET takes pairs of a name and a value, then a calculation")
                    for k in range(0, len(spans) - 1, 2):
                        name = param(spans[k], "LET", k)
                        walk(spans[k + 1][0], spans[k + 1][1], inner)
                        inner[name] = is_lambda(spans[k + 1])
                    walk(spans[-1][0], spans[-1][1], inner)
                else:
                    for k, span in enumerate(spans[:-1]):
                        inner[param(span, "LAMBDA", k)] = True
                    walk(spans[-1][0], spans[-1][1], inner)
                i = close[j] + 1
                continue
            i += 1

    walk(0, len(toks), {})
    return texts


def _formula(text):
    """A formula as stored: no leading '=', future functions prefixed, LET and LAMBDA names prefixed
    with _xlpm., string literals and quoted sheet names untouched."""
    text = _s(text)
    if text.startswith("="):
        text = text[1:]
    return _translate(_tokens(text))


_QUOTED_SHEET = re.compile(r"^'((?:[^']|'')*)'!(.*)$", re.DOTALL)
_REF_COL = re.compile(r"^\$?([A-Za-z]{1,3})$")
_REF_ROW = re.compile(r"^\$?([0-9]+)$")
_REF_PART = re.compile(r"^\$?[A-Za-z]{1,3}(?:\$?[0-9]+)?$|^\$?[0-9]+$")   # a cell, a column or a row
_ARRAY_ITEM = re.compile(r'^\s*(?:"(?:[^"]|"")*"|[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|TRUE|FALSE|#N/A|#NULL!'
                         r'|#DIV/0!|#VALUE!|#REF!|#NAME\?|#NUM!)\s*$', re.IGNORECASE)


def _split_sheet(tok):
    """(sheet, quoted, rest) of a name token: the sheet it names (None if none) and what follows the '!'."""
    m = _QUOTED_SHEET.match(tok)
    if m:
        return m.group(1).replace("''", "'"), True, m.group(2)
    sheet, sep, rest = tok.partition("!")
    return (sheet, False, rest) if sep else (None, False, tok)


def _off_grid(letters=None, row=None):
    """Whether a column (letters) or row (digits) lies outside the sheet."""
    if letters is not None and _COLUMN_INDEX.get(letters.upper(), MAX_COLUMN + 1) > MAX_COLUMN:
        return True
    return row is not None and not 1 <= int(row) <= MAX_ROW


def _name_problem(tok, call):
    """Why a name token cannot be read, or None. call: the token is a function name, directly before '('."""
    sheet, quoted, ref = _split_sheet(tok)
    if sheet is not None:
        if "[" in sheet or "]" in sheet:
            return "%r refers to another workbook, which needs an external link that this module does not write" % tok
        if not quoted and (_CELL_RE.match(sheet) or _R1C1_RE.match(sheet)):
            return "the sheet name %r looks like a cell reference, so it must be quoted: %s!%s" % (
                sheet, quote_sheetname(sheet), ref)
        if "!" in ref:
            return "%r names a sheet twice" % tok
    if "[" in ref:
        return "%r is a structured reference to a table, which this module does not write" % tok
    if call:
        return None
    m = _CELL_RE.match(ref)
    if m:
        return "%r is outside the sheet, whose last cell is XFD1048576" % tok if _off_grid(*m.groups()) else None
    if "$" in ref:
        m, n = _REF_COL.match(ref), _REF_ROW.match(ref)
        if m or n:
            off = _off_grid(letters=m.group(1)) if m else _off_grid(row=n.group(1))
            return "%r is outside the sheet, whose last cell is XFD1048576" % tok if off else None
        return "%r is not a cell reference" % tok
    return None


def _array_problem(tok):
    """Why an array constant ({1,2;3,4}) cannot be read, or None: it holds only constants, in rows of
    one length."""
    rows, row, item = [], [], ""
    for piece in re.findall(r'"(?:[^"]|"")*"|[^",;]+|[,;]', tok[1:-1]):
        if piece in (",", ";"):
            row.append(item)
            item = ""
            if piece == ";":
                rows.append(row)
                row = []
        else:
            item += piece
    row.append(item)
    rows.append(row)
    for row in rows:
        for item in row:
            if not _ARRAY_ITEM.match(item):
                return "an array constant holds only numbers, text, TRUE, FALSE and error values, not %r" % item.strip()
    if len({len(r) for r in rows}) > 1:
        return "the rows of an array constant are not all the same length"
    return None


def _formula_problem(toks, union=False):
    """Why a token list cannot be a formula Excel reads, or None. Deliberately conservative: it
    refuses only what no formula can be, such as text with a stray operator, an unclosed bracket, a
    number followed by a word or a reference outside the sheet. union allows a ',' outside brackets
    (the union operator), which a defined name, a validation or a conditional format may hold."""
    if all(k == "ws" for k, _ in toks):
        return "there is nothing after the '='"
    sig = [(i, k, t) for i, (k, t) in enumerate(toks) if k != "ws"]
    # parens holds one entry per open bracket: the function's name for an argument list, where an
    # argument may be empty, and "" for grouping, where ',' is the union operator. closed is the
    # entry of the bracket closed last.
    parens, expect, left, prev, sig_kind, closed = [], "operand", None, None, None, None
    for n, (i, kind, tok) in enumerate(sig):
        spaced = i > 0 and toks[i - 1][0] == "ws"
        nxt = sig[n + 1] if n + 1 < len(sig) else None
        before_bracket = nxt is not None and nxt[1:] == ("op", "(")
        if kind in ("badstr", "badsheet"):
            return "a quote is never closed"
        if kind == "other" or tok in (";", "{", "}", "!"):
            return "%r cannot appear outside a string" % tok
        if kind == "name":
            if tok.endswith("!") or "!!" in tok:
                return "%r names a sheet but no cell" % tok
            problem = _name_problem(tok, before_bracket and nxt[0] == i + 1)
            if problem:
                return problem
            if before_bracket and nxt[0] != i + 1 and _bare(tok) and not _CELL_RE.match(tok):
                return "a space comes between %s and its '(' (write %s(...))" % (tok, tok)
        elif kind == "arr":
            problem = _array_problem(tok)
            if problem:
                return problem
        elif kind == "num" and tok.isdigit() and ":" in (prev, nxt and nxt[2]) and _off_grid(row=tok):
            return "row %s is outside the sheet, whose last row is %d" % (tok, MAX_ROW)
        if expect == "operand":
            if kind in _OPERANDS:
                expect, left = "operator", ("value" if kind in ("num", "str", "err", "arr") else "ref")
            elif tok == "(":
                parens.append("")
            elif tok in ("+", "-", "@"):
                pass
            elif tok in (",", ")") and prev in ("(", ",") and parens and parens[-1]:
                if tok == ")":                                    # an empty argument list or argument
                    closed = parens.pop()
                    expect, left = "operator", "ref"
            else:
                return "%r comes where a value should be" % tok if prev is not None else "it starts with %r" % tok
        else:
            if kind in _OPERANDS or tok == "(":
                if tok == "(" and not spaced and (prev == ")" or sig_kind == "name"):
                    if sig_kind == "name":
                        parens.append(_function_name(prev))       # a function call
                    elif closed in ("LAMBDA", "LET"):
                        parens.append("()")                       # LAMBDA(...)(...): calling the function it returns
                    else:
                        return "'(' follows a closed bracket, but only LAMBDA(...) and LET(...) return a " \
                               "function that can be called"
                    expect = "operand"
                elif spaced and left == "ref" and (kind == "name" or tok == "("):
                    if tok == "(":                                # an intersection: A1:B5 (B2:C6)
                        parens.append("")
                        expect = "operand"
                    else:
                        left = "ref"
                else:
                    return "%r follows %r with no operator between them" % (tok, prev)
            elif tok in _BINARY_OPS:
                expect = "operand"
            elif tok == "%":
                left = "value"
            elif tok == "#":
                pass                                              # a spill reference, A1#
            elif tok == ")":
                if not parens:
                    return "a ')' has no matching '('"
                closed = parens.pop()
                left = "ref"
            elif tok == ",":
                if not parens and not union:
                    return "a ',' outside brackets cannot join a cell formula"
                expect = "operand"
            else:
                return "%r follows %r with no operator between them" % (tok, prev)
        prev, sig_kind = tok, kind
    if parens:
        return "a '(' is never closed"
    if expect == "operand":
        return "it ends with %r" % prev
    return None


class _Frame(object):
    """One level of brackets while _structure_problem reads a formula: a function's argument list or
    a bracketed group. elems holds the current argument's (or the group's) operands and operators."""

    __slots__ = ("call", "name", "func", "spec", "start", "base", "array", "kind", "nargs", "elems", "expect",
                 "numbers")

    def __init__(self, call, name, func, spec, start, base):
        self.call, self.name, self.func, self.spec, self.start, self.base = call, name, func, spec, start, base
        self.nargs, self.elems, self.expect, self.numbers = 0, [], True, []
        self.argument()

    def argument(self):
        """Start the next argument: what it takes, and whether it is worked out as an array."""
        kinds = self.spec[2] if self.spec is not None and self.spec[2] != "-" else "r"
        self.kind = kinds[min(self.nargs, len(kinds) - 1)] if self.call else "r"
        self.array = self.base or self.kind == "a"


def _structure_problem(toks, texts, cell):
    """Why Excel would not load a formula whose syntax is sound, or, for a cell formula, why it would
    compute something other than what the formula says. Returns (problem, intersection) or None.

    Excel refuses a text value longer than 255 characters, a call with more than 255 arguments,
    functions nested more than 64 deep, and a function in _FUNCTIONS given too few or too many
    arguments. In a cell formula, a range where Excel takes one value is cut to the one cell in the
    formula's row or column (implicit intersection): a range met by an operator (A2:A4*2, -A2:A4,
    A2:A4>0), given to an argument that takes one value (ABS(A2:A4)), or making up the whole formula
    (=A2:A4), unless it lies inside an argument Excel works out as an array (SUMPRODUCT's). Such a
    problem comes back with intersection True. texts are the tokens as stored (_translated), so a LET
    or LAMBDA name (_xlpm.) is not taken for the function of the same name."""
    sig = [i for i, (k, _) in enumerate(toks) if k != "ws"]
    for i in sig:
        kind, tok = toks[i]
        if kind in ("str", "arr"):
            for lit in [tok] if kind == "str" else re.findall(r'"(?:[^"]|"")*"', tok):
                length = _len16(lit[1:-1].replace('""', '"'))
                if length > MAX_LITERAL:
                    return ("a text value in a formula is limited to %d characters and one here has %d; join "
                            "shorter pieces with & or keep the text in a cell" % (MAX_LITERAL, length), False)

    def text(a, b):
        return "".join(t for _, t in toks[sig[a]:sig[b] + 1]).strip()

    def check(f):
        """Check the current argument of f (or the group f): whether it is exactly one range, and
        what it does with a range where Excel takes one value."""
        elems, whole, bad, j = f.elems, False, None, 0
        while j < len(elems):
            if elems[j][0] != "atom":
                j += 1
                continue
            s, ops = j, set()
            while j + 2 < len(elems) and elems[j + 1][0] in ("range", "isect", "union") and elems[j + 2][0] == "atom":
                ops.add(elems[j + 1][0])
                j += 2
            refs = all(elems[x][5] for x in range(s, j + 1, 2))      # not a 3-D reference: Sheet1:Sheet3!A1
            if "isect" not in ops and (("range" in ops and refs) or "union" in ops or (s == j and elems[s][3])):
                whole = s == 0 and j == len(elems) - 1
                if bad is None and cell and not f.array:
                    before = elems[s - 1] if s else None
                    after = elems[j + 1] if j + 1 < len(elems) else None
                    if before is not None and before[0] in ("prefix", "binary"):
                        bad = "it applies %s to the range %s" % (before[1], text(elems[s][1], elems[j][2]))
                    elif after is not None and (after[0] == "binary" or after[:2] == ("postfix", "%")):
                        bad = "it applies %s to the range %s" % (after[1], text(elems[s][1], elems[j][2]))
                    elif whole and f.kind == "top":
                        bad = "the whole formula is the range %s" % text(elems[s][1], elems[j][2])
                    elif whole and f.kind == "v":
                        bad = "it gives the range %s to argument %d of %s, which takes one value" % (
                            text(elems[s][1], elems[j][2]), f.nargs + 1, f.name)
            j += 1
        return whole, bad

    frames = [_Frame(False, None, None, None, 0, False)]
    frames[0].kind = "top" if cell else "r"
    p, n, depth = 0, len(sig), 0                                      # depth: calls open
    while p < n:
        i = sig[p]
        kind, tok = toks[i]
        op = tok if kind == "op" else None
        f = frames[-1]
        if op == "," and f.call:
            whole, bad = check(f)
            if bad:
                return bad, True
            f.numbers.append(f.elems[0][4] if len(f.elems) == 1 and f.elems[0][0] == "atom" else None)
            f.nargs += 1
            f.elems, f.expect = [], True
            f.argument()
        elif op == ")" and len(frames) > 1:
            if f.call:
                if f.nargs or f.elems:                                # not an empty argument list
                    whole, bad = check(f)
                    if bad:
                        return bad, True
                    f.numbers.append(f.elems[0][4] if len(f.elems) == 1 and f.elems[0][0] == "atom" else None)
                    f.nargs += 1
                name = f.name or "the function it returns"
                if f.nargs > MAX_ARGUMENTS:
                    return "%s is given %d arguments; Excel allows %d" % (name, f.nargs, MAX_ARGUMENTS), False
                if f.spec is not None and not f.spec[0] <= f.nargs <= f.spec[1]:
                    lo, hi = f.spec[:2]
                    takes = ("no arguments" if hi == 0 else "%d argument%s" % (lo, "" if lo == 1 else "s") if lo == hi
                             else "at least %d argument%s" % (lo, "" if lo == 1 else "s") if hi == MAX_ARGUMENTS
                             else "%d to %d arguments" % (lo, hi))
                    return "%s takes %s, and it is given %d" % (name, takes, f.nargs), False
                # OFFSET with a height or width above 1 returns a range.
                is_range = f.func == "OFFSET" and any(
                    v is not None and v > 1 for v in f.numbers[3:5])
            else:
                is_range, bad = check(f)
                if bad:
                    return bad, True
            depth -= f.call
            frames.pop()
            frames[-1].elems.append(("atom", f.start, p, is_range, None, True))
            frames[-1].expect = False
        elif op == "," and not f.call:
            f.elems.append(("union",))                               # the union operator: (A1:A3,C1:C3)
            f.expect = True
        elif f.expect:
            if op in ("+", "-", "@"):
                f.elems.append(("prefix", tok))
            elif op == "(":
                frames.append(_Frame(False, None, None, None, p, f.array))  # a bracketed group
            elif kind == "name" and p + 1 < n and toks[sig[p + 1]] == ("op", "(") and sig[p + 1] == i + 1:
                depth += 1
                if depth > MAX_NESTING:
                    return "functions are nested more than %d deep, which Excel refuses" % MAX_NESTING, False
                func = _function_name(texts[i])
                in_match = func == "INDEX" and f.func == "MATCH" and f.nargs == 1
                spec = _INDEX_IN_MATCH if in_match else _FUNCTIONS.get(func)
                frames.append(_Frame(True, tok, func, spec, p, f.array))
                p += 1                                                # past the '('
            else:
                # An operand: (atom, first, last, a range, its number, a reference ':' can join)
                f.elems.append(("atom", p, p, False, float(tok) if kind == "num" else None,
                                tok.isdigit() if kind == "num" else
                                kind == "name" and _REF_PART.match(tok.rpartition("!")[2]) is not None))
                f.expect = False
        elif op == ":":
            f.elems.append(("range",))
            f.expect = True
        elif op in _BINARY_OPS:
            f.elems.append(("binary", tok))
            f.expect = True
        elif op in ("%", "#"):
            f.elems.append(("postfix", tok))
        elif op == "(" and sig[p - 1] == i - 1 and toks[sig[p - 1]] == ("op", ")"):
            depth += 1
            if depth > MAX_NESTING:
                return "functions are nested more than %d deep, which Excel refuses" % MAX_NESTING, False
            start = f.elems.pop()[1]                                  # LAMBDA(...)(...): a call on its result
            frames.append(_Frame(True, None, None, None, start, f.array))
        else:
            f.elems.append(("isect",))                                # an operand after a space: A1:B5 B2:C6
            f.expect = True
            continue
        p += 1
    if len(frames) == 1:
        whole, bad = check(frames[0])
        if bad:
            return bad, True
    return None


def _missing_sheet(toks, sheets):
    """The first sheet a formula names that is not in sheets (lower-case titles), or None."""
    for kind, tok in toks:
        if kind == "name" and "!" in tok:
            sheet = _split_sheet(tok)[0]
            if sheet.lower() in sheets:
                continue
            for part in sheet.split(":"):                         # a 3-D reference: 'Q1:Q4'!A1
                if part.lower() not in sheets:
                    return part
    return None


def _no_missing_sheet(where, text, toks, sheets):
    missing = _missing_sheet(toks, sheets) if sheets is not None else None
    if missing is not None:
        raise ValueError("%s: %r names the sheet %r, which this workbook does not have (a reference to another "
                         "workbook needs an external link, which this module does not write)" % (where, text, missing))


def _outside_formula(where, text, union=True, sheets=None):
    """A formula outside a cell (a validation, a conditional format, a defined name) as stored, after
    the checks a cell formula gets; where names it in the error. sheets, the workbook's sheet titles in
    lower case, checks every sheet the formula names."""
    text = _s(text)
    if text.startswith("="):
        text = text[1:]
    toks = _tokens(text)
    problem = _formula_problem(toks, union)
    if problem:
        raise ValueError("%s: %r is not a formula Excel can read (%s)" % (where, text, problem))
    _no_escape_run(where, text)
    _no_missing_sheet(where, text, toks, sheets)
    try:
        texts = _translated(toks)
    except ValueError as e:
        raise ValueError("%s: %s" % (where, e))
    found = _structure_problem(toks, texts, False)
    if found:
        raise ValueError("%s: %r is not a formula Excel can read (%s)" % (where, text, found[0]))
    return "".join(texts)


def _no_escape_run(where, text):
    """Refuse an _xHHHH_ run in a formula, a cached text value, a sheet name or a defined name. Excel
    decodes the escape in SpreadsheetML text; LibreOffice does not decode it in a formula or a cached
    text value, and its sheet and defined-name attributes are decoded where the formulas naming them are
    not, so the two would read different text or names."""
    m = _EXCEL_ESCAPE.search(_s(text))
    if m:
        raise ValueError("%s: %r holds %r, an _xHHHH_ escape that Excel and LibreOffice read differently "
                         "there; write it another way (in a formula, \"_\"&\"%s\")" % (where, text, m.group(),
                                                                                       m.group()[1:]))


def _cell_formula(coordinate, text):
    """The stored text of a cell formula, after refusing what Excel cannot read, what needs a
    dynamic-array cell, and a range where Excel takes one value."""
    toks = _tokens(text[1:])
    problem = _formula_problem(toks)
    if problem:
        raise ValueError("%s: %r is not a formula Excel can read (%s). To store it as text, use "
                         "cell.set_text() or ws.cell(row, column, value, data_type='s')." % (coordinate, text, problem))
    _no_escape_run(coordinate, text)
    sig = [(k, t) for k, t in toks if k != "ws"]
    for i, (kind, tok) in enumerate(sig):
        if kind == "name" and i + 1 < len(sig) and sig[i + 1] == ("op", "(") and _bare(tok) \
                and _function_name(tok) in _SPILLING:
            raise NotImplementedError("%s: %s returns an array that spills into neighbouring cells, which needs a "
                                      "dynamic-array cell that this module does not write" % (coordinate, tok))
        if (kind, tok) == ("op", "#"):
            raise NotImplementedError("%s: a spill reference (A1#) needs dynamic arrays, which this module does "
                                      "not write" % coordinate)
        if (kind, tok) == ("op", "@"):
            raise NotImplementedError("%s: the @ operator is not supported; a formula without it already "
                                      "returns one value" % coordinate)
    try:
        texts = _translated(toks)
    except ValueError as e:
        raise ValueError("%s: %s" % (coordinate, e))
    found = _structure_problem(toks, texts, True)
    if found and found[1]:
        raise ValueError("%s: in %r, %s, where Excel takes one value, so Excel would use only the cell in the "
                         "formula's own row or column (implicit intersection). Work the range out inside "
                         "SUMPRODUCT, as in =SUMPRODUCT(A2:A4*2), or give each cell its own formula."
                         % (coordinate, text, found[0]))
    if found:
        raise ValueError("%s: %r is not a formula Excel can read (%s)." % (coordinate, text, found[0]))
    return "".join(texts)


# ---------------------------------------------------------------- references

_COLUMNS = [""]
for _i in range(1, MAX_COLUMN + 1):
    _n, _letters = _i, ""
    while _n:
        _n, _r = divmod(_n - 1, 26)
        _letters = chr(65 + _r) + _letters
    _COLUMNS.append(_letters)
_COLUMN_INDEX = {s: i for i, s in enumerate(_COLUMNS) if s}
del _i, _n, _letters, _r

_CELL_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?([0-9]+)$")
_COLS_RE = re.compile(r"^\$?([A-Za-z]{1,3}):\$?([A-Za-z]{1,3})$")
_ROWS_RE = re.compile(r"^\$?([0-9]+):\$?([0-9]+)$")


def get_column_letter(idx):
    """Column number (1 = A) to letters."""
    if isinstance(idx, bool) or not isinstance(idx, numbers.Integral) or not 1 <= idx <= MAX_COLUMN:
        raise ValueError("column number must be 1 to %d: %r" % (MAX_COLUMN, idx))
    return _COLUMNS[int(idx)]


def column_index_from_string(letters):
    """Column letters to a number (A = 1)."""
    try:
        return _COLUMN_INDEX[letters.upper()]
    except (KeyError, AttributeError):
        raise ValueError("not a column: %r" % (letters,))


def coordinate_to_tuple(coordinate):
    """'B3' to (3, 2): row, then column."""
    m = _CELL_RE.match(coordinate.strip()) if isinstance(coordinate, str) else None
    if not m:
        raise ValueError("not a cell reference: %r" % (coordinate,))
    row, col = int(m.group(2)), column_index_from_string(m.group(1))
    if not 1 <= row <= MAX_ROW:
        raise ValueError("row out of range: %r" % (coordinate,))
    return row, col


def _parse_range(range_string):
    """(min_col, min_row, max_col, max_row, kind): kind is 'cells', 'cols' ('A:C') or 'rows' ('1:3')."""
    text = range_string.strip() if isinstance(range_string, str) else ""
    m = _COLS_RE.match(text)
    if m:
        a, b = column_index_from_string(m.group(1)), column_index_from_string(m.group(2))
        return min(a, b), 1, max(a, b), MAX_ROW, "cols"
    m = _ROWS_RE.match(text)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if not (1 <= a <= MAX_ROW and 1 <= b <= MAX_ROW):
            raise ValueError("row out of range: %r" % (range_string,))
        return 1, min(a, b), MAX_COLUMN, max(a, b), "rows"
    first, _, last = text.partition(":")
    r1, c1 = coordinate_to_tuple(first)
    r2, c2 = coordinate_to_tuple(last) if last else (r1, c1)
    return min(c1, c2), min(r1, r2), max(c1, c2), max(r1, r2), "cells"


def range_boundaries(range_string):
    """'A1:C4' to (min_col, min_row, max_col, max_row); a single cell is a one-cell range.
    As in openpyxl, whole columns ('A:C') have no rows (None) and whole rows ('1:3') no columns."""
    c1, r1, c2, r2, kind = _parse_range(range_string)
    if kind == "cols":
        return c1, None, c2, None
    if kind == "rows":
        return None, r1, None, r2
    return c1, r1, c2, r2


def _bounds(range_string):
    """(min_col, min_row, max_col, max_row) with whole columns and rows filled out to the sheet's edge."""
    return _parse_range(range_string)[:4]


def _range_text(range_string):
    """Normalise one range to 'A1' or 'A1:C4' (whole columns and rows written out, as a sqref needs)."""
    c1, r1, c2, r2 = _bounds(range_string)
    a = "%s%d" % (_COLUMNS[c1], r1)
    return a if (c1, r1) == (c2, r2) else "%s:%s%d" % (a, _COLUMNS[c2], r2)


def _sqref(text):
    """Normalise a space- or comma-separated list of ranges."""
    if not isinstance(text, str):
        text = " ".join(text)
    items = [_range_text(p) for p in re.split(r"[\s,]+", text.strip()) if p]
    if not items:
        raise ValueError("no range given")
    return items


def _absolute(range_string):
    c1, r1, c2, r2, kind = _parse_range(range_string)
    if kind == "cols":
        return "$%s:$%s" % (_COLUMNS[c1], _COLUMNS[c2])
    if kind == "rows":
        return "$%d:$%d" % (r1, r2)
    a = "$%s$%d" % (_COLUMNS[c1], r1)
    return a if (c1, r1) == (c2, r2) else "%s:$%s$%d" % (a, _COLUMNS[c2], r2)


def quote_sheetname(title):
    """A sheet name as it appears in a reference: always quoted, with quotes doubled."""
    return "'%s'" % title.replace("'", "''")


# ---------------------------------------------------------------- style values

def _alias(name):
    """An openpyxl alternative name for an attribute, readable and settable."""
    return property(lambda s: getattr(s, name), lambda s, v: setattr(s, name, v))


class _Value(object):
    """A style value. Once a cell holds it, it is frozen; .copy(**changes) makes a new one."""

    _frozen = False
    _ALIASES = {}                # openpyxl's other names for an argument, mapped to the one _kwargs uses

    def __setattr__(self, name, value):
        if self._frozen:
            raise AttributeError("%s held by a cell is frozen; assign a new one, for example with .copy(%s=...)"
                                 % (type(self).__name__, name))
        if name in ("color", "fgColor", "bgColor"):
            value = _color(value)
        object.__setattr__(self, name, value)

    def _kwargs(self):
        raise NotImplementedError

    def _key(self):
        raise NotImplementedError

    def key(self):
        k = self.__dict__.get("_k")
        return k if k is not None else self._key()

    def _freeze(self):
        object.__setattr__(self, "_k", self._key())
        object.__setattr__(self, "_frozen", True)
        return self

    def _frozen_copy(self):
        return self if self._frozen else type(self)(**self._kwargs())._freeze()

    def copy(self, **changes):
        """A new value with some arguments changed; openpyxl's short names (b=, sz=, ...) work too."""
        kw = self._kwargs()
        for name, value in changes.items():
            canonical = self._ALIASES.get(name, name)
            if canonical != name and canonical in changes:
                raise TypeError("%s.copy() got both %s and %s" % (type(self).__name__, name, canonical))
            kw[canonical] = value
        return type(self)(**kw)

    def __eq__(self, other):
        return type(self) is type(other) and self.key() == other.key()

    def __ne__(self, other):
        return not self == other

    def __hash__(self):
        return hash((type(self).__name__, self.key()))

    def __repr__(self):
        shown = ", ".join("%s=%r" % kv for kv in self._kwargs().items() if kv[1] not in (None, False, 0, ""))
        return "%s(%s)" % (type(self).__name__, shown)


class Color(_Value):
    """An RGB, theme or indexed colour. 'RRGGBB' gets an opaque alpha: 'FFRRGGBB'."""

    _ALIASES = {"index": "indexed"}

    def __init__(self, rgb=None, indexed=None, auto=None, theme=None, tint=0.0, index=None, type=None):
        if index is not None and indexed is None:
            indexed = index
        indexed = _int_in("indexed colour", indexed, 0, 65)
        theme = _int_in("theme colour", theme, 0, 11)
        if rgb is None and indexed is None and theme is None and not auto:
            rgb = "FF000000"
        if rgb is not None:
            text = _s(rgb).lstrip("#").upper()
            if len(text) == 6:
                text = "FF" + text
            if len(text) != 8 or re.search("[^0-9A-F]", text):
                raise ValueError("colour must be 6 or 8 hex digits: %r" % (rgb,))
            rgb = text
        tint = _measure("tint", tint or 0.0, -1, 1)
        self.rgb, self.indexed, self.theme = rgb, indexed, theme
        self.auto, self.tint = bool(auto) if auto is not None else None, float(tint)
        self._freeze()

    def _kwargs(self):
        return dict(rgb=self.rgb, indexed=self.indexed, auto=self.auto, theme=self.theme, tint=self.tint)

    def _key(self):
        return (self.rgb, self.indexed, self.theme, self.auto, self.tint)

    def _xml(self, tag):
        a = ""
        if self.auto:
            a += ' auto="1"'
        if self.rgb is not None:
            a += ' rgb="%s"' % self.rgb
        if self.indexed is not None:
            a += ' indexed="%d"' % self.indexed
        if self.theme is not None:
            a += ' theme="%d"' % self.theme
        if self.tint:
            a += ' tint="%s"' % _num(self.tint)
        return "<%s%s/>" % (tag, a)


def _color(value):
    if value is None or isinstance(value, Color):
        return value
    if isinstance(value, str):
        return Color(rgb=value)
    raise TypeError("expected a colour string or Color, got %r" % (value,))


_UNDERLINES = ("single", "double", "singleAccounting", "doubleAccounting")


class Font(_Value):
    """Cell font. Same arguments and aliases as openpyxl (size/sz, bold/b, italic/i, underline/u)."""

    _ALIASES = {"sz": "size", "b": "bold", "i": "italic", "u": "underline", "strikethrough": "strike"}

    def __init__(self, name=None, sz=None, b=None, i=None, charset=None, u=None, strike=None, color=None,
                 scheme=None, family=None, size=None, bold=None, italic=None, strikethrough=None,
                 underline=None, vertAlign=None, outline=None, shadow=None, condense=None, extend=None):
        if name is not None:
            name = _s(name)
            if not name or _len16(name) > 31 or _clean(name) != name:
                raise ValueError("font name must be 1 to 31 characters: %r" % (name,))
        if scheme not in (None, "major", "minor"):
            raise ValueError("font scheme must be major or minor: %r" % (scheme,))
        family = _int_in("font family", family, 0, 14)
        charset = _int_in("font charset", charset, 0, 255)
        self.name = name
        size = size if size is not None else sz
        if size is not None:
            if isinstance(size, bool) or not isinstance(size, numbers.Real) or not 1 <= size <= 409:
                raise ValueError("font size must be 1 to 409 points: %r" % (size,))
        self.size = size
        self.bold = bool(bold if bold is not None else b)
        self.italic = bool(italic if italic is not None else i)
        underline = underline if underline is not None else u
        if underline is True:
            underline = "single"
        if underline in (False, "none"):
            underline = None
        if underline is not None and underline not in _UNDERLINES:
            raise ValueError("underline must be one of %s: %r" % (_UNDERLINES, underline))
        self.underline = underline
        self.strike = bool(strikethrough if strikethrough is not None else strike)
        self.color = _color(color)
        if vertAlign not in (None, "superscript", "subscript", "baseline"):
            raise ValueError("vertAlign must be superscript, subscript or baseline: %r" % (vertAlign,))
        self.vertAlign = vertAlign
        self.charset, self.family, self.scheme = charset, family, scheme
        self.outline, self.shadow = bool(outline), bool(shadow)
        self.condense, self.extend = bool(condense), bool(extend)

    sz = _alias("size")
    b = _alias("bold")
    i = _alias("italic")
    u = _alias("underline")
    strikethrough = _alias("strike")

    def _kwargs(self):
        return dict(name=self.name, size=self.size, bold=self.bold, italic=self.italic, underline=self.underline,
                    strike=self.strike, color=self.color, vertAlign=self.vertAlign, charset=self.charset,
                    family=self.family, scheme=self.scheme, outline=self.outline, shadow=self.shadow,
                    condense=self.condense, extend=self.extend)

    def _key(self):
        return (self.name, None if self.size is None else float(self.size), self.bold, self.italic, self.underline,
                self.strike, None if self.color is None else self.color.key(), self.vertAlign, self.charset,
                self.family, self.scheme, self.outline, self.shadow, self.condense, self.extend)

    def _xml(self):
        p = []
        for flag, tag in ((self.bold, "b"), (self.italic, "i"), (self.strike, "strike"), (self.condense, "condense"),
                          (self.extend, "extend"), (self.outline, "outline"), (self.shadow, "shadow")):
            if flag:
                p.append("<%s/>" % tag)
        if self.underline:
            p.append('<u val="%s"/>' % self.underline)
        if self.vertAlign:
            p.append('<vertAlign val="%s"/>' % self.vertAlign)
        if self.size is not None:
            p.append('<sz val="%s"/>' % _num(self.size))
        if self.color is not None:
            p.append(self.color._xml("color"))
        if self.name is not None:
            p.append('<name val="%s"/>' % _att(self.name))
        if self.family is not None:
            p.append('<family val="%d"/>' % self.family)
        if self.charset is not None:
            p.append('<charset val="%d"/>' % self.charset)
        if self.scheme is not None:
            p.append('<scheme val="%s"/>' % _att(self.scheme))
        return "<font>%s</font>" % "".join(p)


_PATTERNS = ("none", "solid", "darkDown", "darkGray", "darkGrid", "darkHorizontal", "darkTrellis", "darkUp",
             "darkVertical", "gray0625", "gray125", "lightDown", "lightGray", "lightGrid", "lightHorizontal",
             "lightTrellis", "lightUp", "lightVertical", "mediumGray")


class PatternFill(_Value):
    """Cell fill. PatternFill("solid", start_color="D9E1F2") as in openpyxl; start_color is fgColor."""

    _ALIASES = {"fill_type": "patternType", "start_color": "fgColor", "end_color": "bgColor"}

    def __init__(self, patternType=None, fgColor=None, bgColor=None, fill_type=None, start_color=None,
                 end_color=None):
        pattern = fill_type if fill_type is not None else patternType
        if pattern is not None and pattern not in _PATTERNS:
            raise ValueError("unknown fill pattern: %r" % (pattern,))
        self.patternType = pattern
        self.fgColor = _color(start_color if start_color is not None else fgColor)
        self.bgColor = _color(end_color if end_color is not None else bgColor)

    fill_type = _alias("patternType")
    start_color = _alias("fgColor")
    end_color = _alias("bgColor")

    def _kwargs(self):
        return dict(patternType=self.patternType, fgColor=self.fgColor, bgColor=self.bgColor)

    def _key(self):
        return (self.patternType, self.fgColor and self.fgColor.key(), self.bgColor and self.bgColor.key())

    def _xml(self):
        a = ' patternType="%s"' % self.patternType if self.patternType else ""
        inner = ""
        if self.fgColor is not None:
            inner += self.fgColor._xml("fgColor")
        if self.bgColor is not None:
            inner += self.bgColor._xml("bgColor")
        return "<fill><patternFill%s%s</fill>" % (a, (">%s</patternFill>" % inner) if inner else "/>")


_BORDER_STYLES = ("dashDot", "dashDotDot", "dashed", "dotted", "double", "hair", "medium", "mediumDashDot",
                  "mediumDashDotDot", "mediumDashed", "slantDashDot", "thick", "thin")


class Side(_Value):
    """One edge of a cell border."""

    _ALIASES = {"border_style": "style"}

    def __init__(self, style=None, color=None, border_style=None):
        style = border_style if border_style is not None else style
        if style is not None and style not in _BORDER_STYLES:
            raise ValueError("unknown border style: %r" % (style,))
        self.style = style
        self.color = _color(color)

    border_style = _alias("style")

    def _kwargs(self):
        return dict(style=self.style, color=self.color)

    def _key(self):
        return (self.style, self.color and self.color.key())

    def _xml(self, tag):
        if self.style is None:
            return "<%s/>" % tag
        inner = self.color._xml("color") if self.color is not None else ""
        if not inner:
            return '<%s style="%s"/>' % (tag, self.style)
        return '<%s style="%s">%s</%s>' % (tag, self.style, inner, tag)


class Border(_Value):
    """Cell border. Missing edges are empty Side() objects, so border.top.style reads None."""

    _ALIASES = {"start": "left", "end": "right"}

    def __init__(self, left=None, right=None, top=None, bottom=None, diagonal=None, diagonal_direction=None,
                 vertical=None, horizontal=None, diagonalUp=False, diagonalDown=False, outline=True,
                 start=None, end=None):
        def side(s):
            if s is None:
                return Side()
            if not isinstance(s, Side):
                raise TypeError("border edges must be Side objects: %r" % (s,))
            return s
        self.left, self.right = side(left if left is not None else start), side(right if right is not None else end)
        self.top, self.bottom, self.diagonal = side(top), side(bottom), side(diagonal)
        self.vertical, self.horizontal = side(vertical), side(horizontal)
        self.diagonalUp, self.diagonalDown, self.outline = bool(diagonalUp), bool(diagonalDown), bool(outline)

    _EDGES = ("left", "right", "top", "bottom", "diagonal", "vertical", "horizontal")

    def _kwargs(self):
        kw = {e: getattr(self, e)._frozen_copy() for e in self._EDGES}
        kw.update(diagonalUp=self.diagonalUp, diagonalDown=self.diagonalDown, outline=self.outline)
        return kw

    def _key(self):
        return tuple(getattr(self, e).key() for e in self._EDGES) + (self.diagonalUp, self.diagonalDown, self.outline)

    def _freeze(self):
        for e in self._EDGES:
            object.__setattr__(self, e, getattr(self, e)._frozen_copy())
        return _Value._freeze(self)

    def _xml(self, inner_edges=False):
        a = ""
        if self.diagonalUp:
            a += ' diagonalUp="1"'
        if self.diagonalDown:
            a += ' diagonalDown="1"'
        edges = ["left", "right", "top", "bottom", "diagonal"]
        if inner_edges:
            edges += [e for e in ("vertical", "horizontal") if getattr(self, e).style]
        return "<border%s>%s</border>" % (a, "".join(getattr(self, e)._xml(e) for e in edges))


_HORIZONTAL = ("general", "left", "center", "right", "fill", "justify", "centerContinuous", "distributed")
_VERTICAL = ("top", "center", "bottom", "justify", "distributed")


class Alignment(_Value):
    """Cell alignment, with openpyxl's names (wrap_text, shrink_to_fit, text_rotation, indent)."""

    _ALIASES = {"text_rotation": "textRotation", "wrap_text": "wrapText", "shrink_to_fit": "shrinkToFit"}

    def __init__(self, horizontal=None, vertical=None, textRotation=0, wrapText=None, shrinkToFit=None, indent=0,
                 relativeIndent=0, justifyLastLine=None, readingOrder=0, text_rotation=None, wrap_text=None,
                 shrink_to_fit=None, mergeCell=None):
        if horizontal not in (None,) + _HORIZONTAL:
            raise ValueError("horizontal alignment must be one of %s: %r" % (_HORIZONTAL, horizontal))
        if vertical not in (None,) + _VERTICAL:
            raise ValueError("vertical alignment must be one of %s: %r" % (_VERTICAL, vertical))
        rotation = _int_in("text rotation", text_rotation if text_rotation is not None else textRotation or 0, 0, 255)
        if 180 < rotation < 255:
            raise ValueError("text rotation must be 0 to 180, or 255: %r" % (rotation,))
        indent = _int_in("indent", indent or 0, 0, 250)
        self.horizontal, self.vertical = horizontal, vertical
        self.textRotation = rotation
        self.wrapText = bool(wrap_text if wrap_text is not None else wrapText)
        self.shrinkToFit = bool(shrink_to_fit if shrink_to_fit is not None else shrinkToFit)
        self.indent, self.relativeIndent = indent, _int_in("relative indent", relativeIndent or 0, -250, 250)
        self.justifyLastLine = bool(justifyLastLine)
        self.readingOrder = _int_in("reading order", readingOrder or 0, 0, 2)

    wrap_text = _alias("wrapText")
    shrink_to_fit = _alias("shrinkToFit")
    text_rotation = _alias("textRotation")

    def _kwargs(self):
        return dict(horizontal=self.horizontal, vertical=self.vertical, textRotation=self.textRotation,
                    wrapText=self.wrapText, shrinkToFit=self.shrinkToFit, indent=self.indent,
                    relativeIndent=self.relativeIndent, justifyLastLine=self.justifyLastLine,
                    readingOrder=self.readingOrder)

    def _key(self):
        return tuple(self._kwargs().values())

    def _xml(self):
        a = ""
        if self.horizontal:
            a += ' horizontal="%s"' % self.horizontal
        if self.vertical:
            a += ' vertical="%s"' % self.vertical
        if self.textRotation:
            a += ' textRotation="%d"' % self.textRotation
        if self.wrapText:
            a += ' wrapText="1"'
        if self.indent:
            a += ' indent="%d"' % self.indent
        if self.relativeIndent:
            a += ' relativeIndent="%d"' % self.relativeIndent
        if self.justifyLastLine:
            a += ' justifyLastLine="1"'
        if self.shrinkToFit:
            a += ' shrinkToFit="1"'
        if self.readingOrder:
            a += ' readingOrder="%d"' % self.readingOrder
        return "<alignment%s/>" % a


_DEFAULT_ALIGNMENT_KEY = Alignment()._key()


class NamedStyle(object):
    """The workbook's Normal style. Only 'Normal' is written, with the font, fill, border, alignment and
    number format given here. As in openpyxl, a cell does not inherit them: a cell that sets no font of
    its own uses the workbook's first font (Calibri 11), so give every cell the font it should show."""

    def __init__(self, name="Normal", font=None, fill=None, border=None, alignment=None, number_format=None):
        self.name, self.font, self.fill, self.border = name, font, fill, border
        self.alignment, self.number_format = alignment, number_format


class _NumberFormat(object):
    def __init__(self, formatCode, numFmtId=None):
        self.formatCode, self.numFmtId = formatCode, numFmtId


class DifferentialStyle(_Value):
    """The format a conditional-formatting rule applies (font, fill, border, number format, alignment)."""

    def __init__(self, font=None, numFmt=None, fill=None, alignment=None, border=None, protection=None):
        if protection is not None:
            raise NotImplementedError("protection in a conditional format is not supported")
        for obj, cls in ((font, Font), (fill, PatternFill), (alignment, Alignment), (border, Border)):
            if obj is not None and not isinstance(obj, cls):
                raise TypeError("expected %s, got %r" % (cls.__name__, obj))
        self.font, self.fill, self.alignment, self.border = font, fill, alignment, border
        if numFmt is not None and not isinstance(numFmt, str):
            numFmt = numFmt.formatCode
        if numFmt is not None and _numfmt_problem(numFmt):
            raise ValueError("Excel cannot read the number format %r (%s)" % (numFmt, _numfmt_problem(numFmt)))
        self.numFmt = numFmt

    def _kwargs(self):
        f = lambda o: None if o is None else o._frozen_copy()
        return dict(font=f(self.font), numFmt=self.numFmt, fill=f(self.fill), alignment=f(self.alignment),
                    border=f(self.border))

    def _key(self):
        k = lambda o: None if o is None else o.key()
        return (k(self.font), self.numFmt, k(self.fill), k(self.alignment), k(self.border))


# ---------------------------------------------------------------- number formats

# Only formats whose built-in display is the same in every locale use the built-in id;
# every other code is written out, so it shows exactly as given.
_BUILTIN_FORMATS = {"General": 0, "0": 1, "0.00": 2, "#,##0": 3, "#,##0.00": 4, "0%": 9, "0.00%": 10,
                    "0.00E+00": 11, "# ?/?": 12, "# ??/??": 13, "@": 49}
_DATE_FORMATS = {_dt.datetime: "yyyy-mm-dd h:mm:ss", _dt.date: "yyyy-mm-dd", _dt.time: "h:mm:ss",
                 _dt.timedelta: "[hh]:mm:ss"}
_DATE_TYPES = (_dt.datetime, _dt.date, _dt.time, _dt.timedelta)
# What a format code shows literally: quoted text, an escaped or padding character, and brackets
# other than the elapsed-time ones ([h], [mm], [ss]).
_FMT_LITERAL = re.compile(r'"[^"]*"|\\.|[_*].|\[(?![hH]+\]|[mM]+\]|[sS]+\])[^\]]*\]', re.DOTALL)


def _is_date_format(code):
    """Whether a number format shows a date or time: a d, m, y, h or s outside literals in its first
    section (openpyxl's test, with literals removed before the sections are split)."""
    if code is None:
        return False
    return re.search("[dmyhsDMYHS]", _FMT_LITERAL.sub("", code).split(";")[0]) is not None


def _numfmt_problem(code):
    """Why Excel cannot read a number format code, or None: a quote or bracket never closed, a
    character escape or padding code with nothing after it, or more than four sections."""
    i, n, sections = 0, len(code), 1
    while i < n:
        ch = code[i]
        if ch == '"':
            end = code.find('"', i + 1)
            if end < 0:
                return "a quote is never closed"
            i = end + 1
            continue
        if ch == "[":
            end = code.find("]", i + 1)
            if end < 0:
                return "a '[' is never closed"
            i = end + 1
            continue
        if ch == "]":
            return "a ']' has no matching '['"
        if ch in "\\_*":
            if i + 1 >= n:
                return "%r at the end needs a character after it" % ch
            i += 2
            continue
        if ch == ";":
            sections += 1
            if sections > 4:
                return "more than four sections"
        i += 1
    return None


# Text that Excel reads as a number when the cell is edited: 0000104169, 1,234, 12.5, 5%, 1e5.
_NUMBER_TEXT = re.compile(r"^\s*(?:[0-9][0-9,]*(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?%?\s*$")
# Text that Excel reads as a boolean or an error value when the cell is edited, in any case.
_LITERAL_TEXT = frozenset(("TRUE", "FALSE") + _CACHED_ERRORS)


# ---------------------------------------------------------------- cells

class Hyperlink(object):
    """A link from a cell: location for a place in this workbook ("'Sheet'!A1"), target for a URL."""

    def __init__(self, ref=None, location=None, tooltip=None, display=None, id=None, target=None):
        self.ref, self.location, self.tooltip, self.display = ref, location, tooltip, display
        self.id, self.target = id, target


class Cell(object):
    """One cell. value may be a number, string, bool, date, time, timedelta, None or a formula string
    starting with '='. A formula is checked when it is set; set_text() stores any string as text.

    cached_value is the formula's computed result, stored beside it (set it after the formula; a new
    value clears it). On a cell without a formula it is not written, since the value is the result."""

    __slots__ = ("parent", "row", "column", "_value", "_data_type", "_font", "_fill", "_border", "_alignment",
                 "_number_format", "_hyperlink", "_cached", "_ftext", "_quote", "_astext")

    def __init__(self, worksheet, row, column, value=None):
        self.parent, self.row, self.column = worksheet, row, column
        self._value, self._data_type, self._ftext, self._quote, self._astext = None, "n", None, None, False
        self._font = self._fill = self._border = self._alignment = self._number_format = None
        self._hyperlink = self._cached = None
        if value is not None:
            self.value = value

    @property
    def coordinate(self):
        return "%s%d" % (_COLUMNS[self.column], self.row)

    @property
    def column_letter(self):
        return _COLUMNS[self.column]

    col_idx = property(lambda s: s.column)

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, v):
        self._set(v, False)

    def set_text(self, text):
        """Store text exactly as given. It is never read as a formula, an error code or a number, even
        when it starts with '=' or is '#N/A'. Text that Excel would read as something else when the cell
        is edited gets the quote prefix, so it stays text: text that starts with '=', '+', '-' or '@',
        text that reads as a number, such as a CIK with leading zeros, and TRUE, FALSE or an error
        code such as #N/A, in any case. (For other text, such as a
        date, set cell.quotePrefix = True.) Use it for any string the builder did not write itself."""
        if not isinstance(text, str):
            raise TypeError("%s: set_text() takes a string, not %s" % (self.coordinate, type(text).__name__))
        self._set(text, True)
        return self

    def _set(self, v, as_text):
        ftext, fmt = None, None
        if v is not None and self.parent._covered(self.row, self.column):
            raise ValueError("%s is inside a merged range; only its top-left cell can hold a value" % self.coordinate)
        if v is None:
            kind = "n"
        elif isinstance(v, bool):
            kind = "b"
        elif isinstance(v, str):
            v = _s(v)
            if not as_text and len(v) > 1 and v[0] == "=":
                if _len16(v) - 1 > MAX_FORMULA:
                    raise ValueError("%s: formula longer than %d characters" % (self.coordinate, MAX_FORMULA))
                ftext, kind = _cell_formula(self.coordinate, v), "f"
            elif not as_text and v in ERROR_CODES:
                kind = "e"
            else:
                if _len16(v) > MAX_STRING:
                    raise ValueError("%s: text longer than %d characters" % (self.coordinate, MAX_STRING))
                kind = "s"
        elif isinstance(v, _DATE_TYPES):
            _serial(v)                      # refuses what Excel cannot store
            kind = "d"
            if not _is_date_format(self._number_format):     # as openpyxl: a number format would show a serial
                fmt = _DATE_FORMATS[next(t for t in _DATE_TYPES if isinstance(v, t))]
        elif isinstance(v, (numbers.Real, Decimal)):
            try:
                _num(v)
            except ValueError:
                raise ValueError("%s: Excel cannot store %r" % (self.coordinate, v))
            kind = "n"
        else:
            raise TypeError("%s: cannot store a value of type %s" % (self.coordinate, type(v).__name__))
        self._value, self._data_type, self._ftext, self._cached = v, kind, ftext, None
        self._astext = as_text
        if fmt is not None:
            self._number_format = fmt

    @property
    def data_type(self):
        """'n' number or empty, 's' text, 'f' formula, 'b' boolean, 'e' error code, 'd' date or time."""
        return self._data_type

    @data_type.setter
    def data_type(self, kind):
        if kind == self._data_type:
            return
        if kind == "s" and isinstance(self._value, str):
            self._set(self._value, True)            # as openpyxl: keep a formula or error code as text
            return
        raise ValueError("%s: data_type can be changed only to 's', for a string value: %r" % (self.coordinate, kind))

    @property
    def quotePrefix(self):
        """Whether Excel keeps the cell as text when it is edited. Text starting with '=' gets it, and
        text stored with set_text() that Excel would read as a formula, a number, a boolean or an
        error value (see set_text),
        unless it is set to False."""
        if self._quote is not None:
            return self._quote
        if self._data_type != "s" or not self._value:
            return False
        if self._value[0] == "=":
            return True
        return self._astext and (self._value[0] in "+-@" or _NUMBER_TEXT.match(self._value) is not None
                                 or self._value.strip().upper() in _LITERAL_TEXT)

    @quotePrefix.setter
    def quotePrefix(self, value):
        self._quote = None if value is None else bool(value)

    @property
    def cached_value(self):
        return self._cached

    @cached_value.setter
    def cached_value(self, value):
        if value is not None:
            try:
                _cached(value)
            except (TypeError, ValueError) as e:
                raise type(e)("%s: %s" % (self.coordinate, e))
        self._cached = value

    def _book(self):
        return self.parent.parent

    @property
    def font(self):
        return self._font if self._font is not None else self._book()._default_font

    @font.setter
    def font(self, value):
        self._font = self._book()._intern(value, Font)

    @property
    def fill(self):
        return self._fill if self._fill is not None else self._book()._default_fill

    @fill.setter
    def fill(self, value):
        self._fill = self._book()._intern(value, PatternFill)

    @property
    def border(self):
        return self._border if self._border is not None else self._book()._default_border

    @border.setter
    def border(self, value):
        self._border = self._book()._intern(value, Border)

    @property
    def alignment(self):
        return self._alignment if self._alignment is not None else self._book()._default_alignment

    @alignment.setter
    def alignment(self, value):
        self._alignment = self._book()._intern(value, Alignment)

    @property
    def number_format(self):
        return self._number_format if self._number_format is not None else "General"

    @number_format.setter
    def number_format(self, value):
        if value is None:
            self._number_format = None
            return
        if not isinstance(value, str) or not value:
            raise TypeError("number format must be a non-empty string: %r" % (value,))
        if len(value) > 255:
            raise ValueError("number format longer than 255 characters")
        problem = _numfmt_problem(value)
        if problem:
            raise ValueError("%s: Excel cannot read the number format %r (%s)" % (self.coordinate, value, problem))
        self._number_format = value

    @property
    def hyperlink(self):
        return self._hyperlink

    @hyperlink.setter
    def hyperlink(self, val):
        if val is None:
            self._hyperlink = None
            return
        if not isinstance(val, Hyperlink):
            val = Hyperlink(ref="", target=val)
        if val.target and val.target.startswith("#") and not val.location:
            val.location, val.target = val.target[1:], None
        val.ref = self.coordinate
        self._hyperlink = val
        if self._value is None:
            self.value = val.target or val.location

    @property
    def is_date(self):
        return self.data_type == "d"

    @property
    def has_style(self):
        return any(x is not None for x in (self._font, self._fill, self._border, self._alignment,
                                           self._number_format, self._quote))

    def offset(self, row=0, column=0):
        return self.parent.cell(self.row + row, self.column + column)

    def __repr__(self):
        return "<Cell %r.%s>" % (self.parent.title, self.coordinate)


# ---------------------------------------------------------------- sheet settings

class _Dimension(object):
    """What rows and columns share: hidden, collapsed and an outline level from 0 to 7."""

    @property
    def outline_level(self):
        return self._level

    @outline_level.setter
    def outline_level(self, value):
        self._level = _int_in("%s outline level" % self._label(), value or 0, 0, MAX_OUTLINE)

    outlineLevel = property(lambda s: s.outline_level, lambda s, v: setattr(s, "outline_level", v))


class RowDimension(_Dimension):
    """Height (points), hidden and outline level of one row."""

    def __init__(self, index=0, height=None, hidden=False, outline_level=0, collapsed=False):
        self.index, self.height, self.hidden = index, height, hidden
        self.outline_level, self.collapsed = outline_level, collapsed

    def _label(self):
        return "row %s" % (self.index,)

    @property
    def height(self):
        return self._height

    @height.setter
    def height(self, value):
        self._height = _measure("row %s height (points)" % (self.index,), value, 0, 409)

    ht = property(lambda s: s.height, lambda s, v: setattr(s, "height", v))

    @property
    def customHeight(self):
        return self.height is not None


class ColumnDimension(_Dimension):
    """Width (characters), hidden and outline level of one column. An unset width reads None."""

    def __init__(self, index="A", width=None, hidden=False, outline_level=0, collapsed=False, bestFit=False):
        self.index, self.width, self.hidden = index, width, hidden
        self.outline_level, self.collapsed, self.bestFit = outline_level, collapsed, bestFit

    def _label(self):
        return "column %s" % (self.index,)

    @property
    def width(self):
        return self._width

    @width.setter
    def width(self, value):
        self._width = _measure("column %s width (characters)" % (self.index,), value, 0, 255)

    @property
    def customWidth(self):
        return self.width is not None


class _Dimensions(dict):
    def __init__(self, factory, normalise):
        dict.__init__(self)
        self._factory, self._normalise = factory, normalise

    def __missing__(self, key):
        key = self._normalise(key)
        if key in self:
            return dict.__getitem__(self, key)
        dim = self._factory(key)
        dict.__setitem__(self, key, dim)
        return dim

    def __getitem__(self, key):
        return dict.__getitem__(self, key) if dict.__contains__(self, key) else self.__missing__(key)

    def group(self, start, end=None, outline_level=1, hidden=False):
        """Give rows (numbers) or columns (letters) start to end an outline level."""
        end = start if end is None else end
        if isinstance(start, str):
            span = [_COLUMNS[i] for i in range(column_index_from_string(start), column_index_from_string(end) + 1)]
        else:
            span = range(start, end + 1)
        for key in span:
            self[key].outline_level, self[key].hidden = outline_level, hidden


def _row_key(key):
    if isinstance(key, bool) or not isinstance(key, numbers.Integral) or not 1 <= key <= MAX_ROW:
        raise ValueError("row must be 1 to %d: %r" % (MAX_ROW, key))
    return int(key)


def _col_key(key):
    return _COLUMNS[column_index_from_string(key)]


class Selection(object):
    def __init__(self, pane=None, activeCell="A1", activeCellId=None, sqref="A1"):
        self.pane, self.activeCell, self.activeCellId, self.sqref = pane, activeCell, activeCellId, sqref


class Pane(object):
    def __init__(self, xSplit=None, ySplit=None, topLeftCell=None, activePane="topLeft", state="split"):
        self.xSplit, self.ySplit, self.topLeftCell = xSplit, ySplit, topLeftCell
        self.activePane, self.state = activePane, state


class SheetView(object):
    """What the sheet looks like on screen: gridlines, zoom, selected tab, frozen pane, selection."""

    def __init__(self, showGridLines=None, zoomScale=None, zoomScaleNormal=None, tabSelected=None,
                 showRowColHeaders=None, showZeros=None, rightToLeft=None, view=None, topLeftCell=None,
                 workbookViewId=0, pane=None, selection=None, showFormulas=None):
        self.showGridLines, self.zoomScale, self.zoomScaleNormal = showGridLines, zoomScale, zoomScaleNormal
        self.tabSelected, self.showRowColHeaders, self.showZeros = tabSelected, showRowColHeaders, showZeros
        self.rightToLeft, self.view, self.topLeftCell = rightToLeft, view, topLeftCell
        self.workbookViewId, self.pane, self.showFormulas = workbookViewId, pane, showFormulas
        self.selection = list(selection) if selection is not None else [Selection()]


class PageSetupProperties(object):
    """sheetPr/pageSetUpPr: fitToPage must be True for fitToWidth and fitToHeight to apply."""

    def __init__(self, autoPageBreaks=None, fitToPage=None):
        self.autoPageBreaks, self.fitToPage = autoPageBreaks, fitToPage


class Outline(object):
    def __init__(self, applyStyles=None, summaryBelow=None, summaryRight=None, showOutlineSymbols=None):
        self.applyStyles, self.summaryBelow = applyStyles, summaryBelow
        self.summaryRight, self.showOutlineSymbols = summaryRight, showOutlineSymbols


class WorksheetProperties(object):
    def __init__(self, tabColor=None, pageSetUpPr=None, outlinePr=None):
        self.tabColor = tabColor
        self.pageSetUpPr = pageSetUpPr if pageSetUpPr is not None else PageSetupProperties()
        self.outlinePr = outlinePr

    @property
    def tabColor(self):
        return self._tab

    @tabColor.setter
    def tabColor(self, value):
        self._tab = _color(value)


_PAGE_CHOICES = {"orientation": ("default", "portrait", "landscape"), "pageOrder": ("downThenOver", "overThenDown"),
                 "cellComments": ("none", "asDisplayed", "atEnd"), "errors": ("displayed", "blank", "dash", "NA")}
_UINT = 4294967295
_PAGE_WHOLE = {"paperSize": (1, _UINT), "scale": (10, 400), "firstPageNumber": (0, _UINT), "fitToWidth": (0, _UINT),
               "fitToHeight": (0, _UINT), "horizontalDpi": (1, _UINT), "verticalDpi": (1, _UINT), "copies": (1, _UINT)}
_PAGE_FLAGS = ("usePrinterDefaults", "blackAndWhite", "draft", "useFirstPageNumber")
_MEASURE_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?(?:mm|cm|in|pt|pc|pi)$")


class PrintPageSetup(object):
    """pageSetup: orientation, paper size, scale and fit to pages wide and tall (0 = as many as needed)."""

    def __init__(self, worksheet=None, orientation=None, paperSize=None, scale=None, fitToHeight=None,
                 fitToWidth=None, firstPageNumber=None, useFirstPageNumber=None, paperHeight=None, paperWidth=None,
                 pageOrder=None, usePrinterDefaults=None, blackAndWhite=None, draft=None, cellComments=None,
                 errors=None, horizontalDpi=None, verticalDpi=None, copies=None):
        object.__setattr__(self, "_ws", worksheet)
        self.orientation, self.paperSize, self.scale = orientation, paperSize, scale
        self.fitToHeight, self.fitToWidth = fitToHeight, fitToWidth
        self.firstPageNumber, self.useFirstPageNumber = firstPageNumber, useFirstPageNumber
        self.paperHeight, self.paperWidth, self.pageOrder = paperHeight, paperWidth, pageOrder
        self.usePrinterDefaults, self.blackAndWhite, self.draft = usePrinterDefaults, blackAndWhite, draft
        self.cellComments, self.errors = cellComments, errors
        self.horizontalDpi, self.verticalDpi, self.copies = horizontalDpi, verticalDpi, copies

    def __setattr__(self, name, value):
        """Each setting is checked against the file format when set, and whole numbers are stored as
        int, as openpyxl stores them."""
        if value is not None:
            if name in _PAGE_CHOICES and value not in _PAGE_CHOICES[name]:
                raise ValueError("page setup %s must be one of %s: %r" % (name, ", ".join(_PAGE_CHOICES[name]), value))
            if name in _PAGE_WHOLE:
                lo, hi = _PAGE_WHOLE[name]
                value = _int_in("page setup %s" % name, int(value) if isinstance(value, float) and value.is_integer()
                                else value, lo, hi)
            elif name in _PAGE_FLAGS:
                if not isinstance(value, bool) and value not in (0, 1):
                    raise ValueError("page setup %s must be True or False: %r" % (name, value))
                value = bool(value)
            elif name in ("paperHeight", "paperWidth") and not (isinstance(value, str) and _MEASURE_RE.match(value)):
                raise ValueError("page setup %s must be a length such as '297mm' or '11in': %r" % (name, value))
        object.__setattr__(self, name, value)

    @property
    def fitToPage(self):
        return self._ws.sheet_properties.pageSetUpPr.fitToPage if self._ws is not None else None

    @fitToPage.setter
    def fitToPage(self, value):
        self._ws.sheet_properties.pageSetUpPr.fitToPage = value

    _ORDER = ("paperSize", "paperHeight", "paperWidth", "scale", "firstPageNumber", "fitToWidth", "fitToHeight",
              "pageOrder", "orientation", "usePrinterDefaults", "blackAndWhite", "draft", "cellComments",
              "useFirstPageNumber", "errors", "horizontalDpi", "verticalDpi", "copies")


class PageMargins(object):
    """Margins in inches; the defaults are openpyxl's."""

    def __init__(self, left=0.75, right=0.75, top=1, bottom=1, header=0.5, footer=0.5):
        self.left, self.right, self.top, self.bottom = left, right, top, bottom
        self.header, self.footer = header, footer

    def __setattr__(self, name, value):
        if name in ("left", "right", "top", "bottom", "header", "footer"):
            if value is None:
                raise ValueError("the %s margin is required; give it in inches" % name)
            value = _measure("%s margin (inches)" % name, value, 0, 49)
        object.__setattr__(self, name, value)


class PrintOptions(object):
    def __init__(self, horizontalCentered=None, verticalCentered=None, headings=None, gridLines=None,
                 gridLinesSet=None):
        self.horizontalCentered, self.verticalCentered = horizontalCentered, verticalCentered
        self.headings, self.gridLines, self.gridLinesSet = headings, gridLines, gridLinesSet


def escape_header_footer(text):
    """Text for a header or footer with every '&' doubled, so it prints as written: Excel reads
    '&T' as the time and '&D' as the date, so 'AT&T' or 'R&D' would not survive unescaped."""
    return _s(text).replace("&", "&&")


class _HeaderFooterPart(object):
    """One third of a header or footer. text may hold Excel's codes (&P page, &N pages, &A sheet,
    &F file, &D date, &T time); pass literal text through escape_header_footer() first."""

    def __init__(self, text=None, font=None, size=None, color=None):
        self.text, self.font, self.size, self.color = text, font, size, color

    def __str__(self):
        fmt = []
        if self.font:
            font = _s(self.font)
            if '"' in font:
                raise ValueError("a header or footer font cannot contain a double quote: %r" % (font,))
            fmt.append('&"%s"' % font)
        if self.size:
            fmt.append("&%d " % _int_in("header or footer font size", self.size, 1, 409))
        if self.color:
            color = _s(self.color).lstrip("#").upper()
            if len(color) == 8:
                color = color[2:]
            if not re.match(r"^[0-9A-F]{6}$", color):
                raise ValueError("a header or footer colour must be 6 hex digits: %r" % (self.color,))
            fmt.append("&K%s" % color)
        return "".join(fmt + [_s(self.text or "")])


class _HeaderFooterItem(object):
    def __init__(self):
        self.left, self.center, self.right = _HeaderFooterPart(), _HeaderFooterPart(), _HeaderFooterPart()

    def __str__(self):
        return "".join("&%s%s" % (k, p) for k, p in zip("LCR", (self.left, self.center, self.right))
                       if p.text is not None)

    def __bool__(self):
        return bool(str(self))


class HeaderFooter(object):
    def __init__(self):
        self.oddHeader, self.oddFooter = _HeaderFooterItem(), _HeaderFooterItem()
        self.evenHeader, self.evenFooter = _HeaderFooterItem(), _HeaderFooterItem()
        self.firstHeader, self.firstFooter = _HeaderFooterItem(), _HeaderFooterItem()
        self.differentOddEven = self.differentFirst = self.scaleWithDoc = self.alignWithMargins = None


class Break(object):
    """A manual page break after row (or column) id."""

    def __init__(self, id=0, min=0, max=None, man=True, pt=None):
        self.id, self.min, self.max, self.man, self.pt = id, min, max, man, pt


class RowBreak(object):
    _tag, _limit = "rowBreaks", MAX_COLUMN - 1
    _id_limit, _what = MAX_ROW - 1, "row"

    def __init__(self, brk=()):
        self.brk = []
        for b in brk:
            self.append(b)

    def _check(self, brk):
        if not isinstance(brk, Break):
            raise TypeError("expected a Break: %r" % (brk,))
        if isinstance(brk.id, bool) or not isinstance(brk.id, numbers.Integral) or not 1 <= brk.id <= self._id_limit:
            raise ValueError("a page break goes after %s 1 to %d: id=%r" % (self._what, self._id_limit, brk.id))

    def append(self, brk=None):
        brk = brk if brk is not None else Break(id=len(self.brk) + 1)
        self._check(brk)
        self.brk.append(brk)

    def __len__(self):
        return len(self.brk)

    def __iter__(self):
        return iter(self.brk)

    count = property(__len__)
    manualBreakCount = property(lambda s: sum(1 for b in s.brk if b.man))


class ColBreak(RowBreak):
    _tag, _limit = "colBreaks", MAX_ROW - 1
    _id_limit, _what = MAX_COLUMN - 1, "column"


PageBreak = RowBreak


# ---------------------------------------------------------------- validation and conditional formats

_DV_TYPES = ("whole", "decimal", "list", "date", "time", "textLength", "custom")
_DV_OPERATORS = ("between", "notBetween", "equal", "notEqual", "lessThan", "lessThanOrEqual", "greaterThan",
                 "greaterThanOrEqual")


class DataValidation(object):
    """A validation rule over one or more ranges. The error alert is on unless showErrorMessage=False,
    so a list refuses an entry that is not on it. The input message shows when a prompt is given."""

    def __init__(self, type=None, formula1=None, formula2=None, showErrorMessage=True, showInputMessage=None,
                 showDropDown=False, allowBlank=False, sqref=(), promptTitle=None, errorStyle=None, error=None,
                 prompt=None, errorTitle=None, imeMode=None, operator=None, allow_blank=None, hide_drop_down=None):
        self.type, self.operator, self.formula1, self.formula2 = type, operator, formula1, formula2
        self.showErrorMessage, self.showInputMessage = showErrorMessage, showInputMessage
        self.showDropDown = hide_drop_down if hide_drop_down is not None else showDropDown
        self.allowBlank = allow_blank if allow_blank is not None else allowBlank
        self.promptTitle, self.prompt, self.errorTitle, self.error = promptTitle, prompt, errorTitle, error
        self.errorStyle, self.imeMode = errorStyle, imeMode
        self._check()
        self._ranges = []
        if sqref:
            self.add(sqref)

    def _check(self):
        """Refuse what Excel would repair. Run when the rule is made and again when it is written,
        since openpyxl code often sets the titles and messages afterwards (dv.errorTitle = ...)."""
        if self.type not in (None,) + _DV_TYPES:
            raise ValueError("validation type must be one of %s: %r" % (_DV_TYPES, self.type))
        if self.operator not in (None,) + _DV_OPERATORS:
            raise ValueError("validation operator must be one of %s: %r" % (_DV_OPERATORS, self.operator))
        if self.errorStyle not in (None, "stop", "warning", "information"):
            raise ValueError("errorStyle must be stop, warning or information: %r" % (self.errorStyle,))
        _check_settings("validation", self, [("imeMode", _IME_MODES)])
        for name, limit in (("errorTitle", 32), ("promptTitle", 32), ("error", 255), ("prompt", 255)):
            text = getattr(self, name)
            if text is not None and _len16(_s(text)) > limit:
                raise ValueError("%s longer than %d characters, which Excel refuses" % (name, limit))

    allow_blank = property(lambda s: s.allowBlank, lambda s, v: setattr(s, "allowBlank", v))
    hide_drop_down = property(lambda s: s.showDropDown, lambda s, v: setattr(s, "showDropDown", v))

    def add(self, cell):
        """Apply to a cell, a coordinate or a range ('E10', 'E10:E20', 'A1 B2')."""
        text = cell.coordinate if isinstance(cell, Cell) else cell
        for r in _sqref(text):
            if r not in self._ranges:
                self._ranges.append(r)

    @property
    def sqref(self):
        return " ".join(self._ranges)

    @sqref.setter
    def sqref(self, value):
        self._ranges = []
        if value:
            self.add(value)

    @property
    def ranges(self):
        return list(self._ranges)

    def __contains__(self, coordinate):
        r, c = coordinate_to_tuple(coordinate)
        for rng in self._ranges:
            c1, r1, c2, r2 = range_boundaries(rng)
            if c1 <= c <= c2 and r1 <= r <= r2:
                return True
        return False


class _DataValidationList(object):
    def __init__(self):
        self.dataValidation = []

    def append(self, dv):
        if not isinstance(dv, DataValidation):
            raise TypeError("expected a DataValidation: %r" % (dv,))
        self.dataValidation.append(dv)

    def __iter__(self):
        return iter(self.dataValidation)

    def __len__(self):
        return len(self.dataValidation)

    count = property(__len__)


_CF_TYPES = ("expression", "cellIs", "colorScale", "dataBar", "iconSet", "top10", "uniqueValues",
             "duplicateValues", "containsText", "notContainsText", "beginsWith", "endsWith", "containsBlanks",
             "notContainsBlanks", "containsErrors", "notContainsErrors", "timePeriod", "aboveAverage")
_CF_OPERATORS = ("lessThan", "lessThanOrEqual", "equal", "notEqual", "greaterThanOrEqual", "greaterThan",
                 "between", "notBetween", "containsText", "notContains", "beginsWith", "endsWith")


class Rule(object):
    """A conditional-formatting rule: Rule(type="cellIs", operator="equal", formula=['"OK"'], dxf=...)."""

    def __init__(self, type, dxfId=None, priority=0, stopIfTrue=None, aboveAverage=None, percent=None,
                 bottom=None, operator=None, text=None, timePeriod=None, rank=None, stdDev=None,
                 equalAverage=None, formula=(), colorScale=None, dataBar=None, iconSet=None, dxf=None):
        if type not in _CF_TYPES:
            raise ValueError("rule type must be one of %s: %r" % (_CF_TYPES, type))
        if operator not in (None,) + _CF_OPERATORS:
            raise ValueError("rule operator must be one of %s: %r" % (_CF_OPERATORS, operator))
        if colorScale is not None or dataBar is not None or iconSet is not None:
            raise NotImplementedError("colour scales, data bars and icon sets are not supported")
        if dxf is not None and not isinstance(dxf, DifferentialStyle):
            raise TypeError("dxf must be a DifferentialStyle: %r" % (dxf,))
        formula = [formula] if isinstance(formula, str) else list(formula or ())
        if len(formula) > 3:
            raise ValueError("a rule holds at most three formulas")
        self.type, self.dxfId, self.priority, self.stopIfTrue = type, dxfId, priority, stopIfTrue
        self.aboveAverage, self.percent, self.bottom, self.operator = aboveAverage, percent, bottom, operator
        self.text, self.timePeriod, self.rank, self.stdDev = text, timePeriod, rank, stdDev
        self.equalAverage, self.formula, self.dxf = equalAverage, formula, dxf


_OPERATOR_WORDS = {">": "greaterThan", ">=": "greaterThanOrEqual", "<": "lessThan", "<=": "lessThanOrEqual",
                   "=": "equal", "==": "equal", "!=": "notEqual"}


def CellIsRule(operator=None, formula=None, stopIfTrue=None, font=None, border=None, fill=None):
    """A cellIs rule with its format, as openpyxl.formatting.rule.CellIsRule."""
    return Rule(type="cellIs", operator=_OPERATOR_WORDS.get(operator, operator), formula=formula,
                stopIfTrue=stopIfTrue, dxf=DifferentialStyle(font=font, border=border, fill=fill))


def FormulaRule(formula=None, stopIfTrue=None, font=None, border=None, fill=None):
    """An expression rule with its format, as openpyxl.formatting.rule.FormulaRule."""
    return Rule(type="expression", formula=formula, stopIfTrue=stopIfTrue,
                dxf=DifferentialStyle(font=font, border=border, fill=fill))


class ConditionalFormatting(object):
    def __init__(self, sqref, rules=None):
        self.sqref, self.rules = sqref, list(rules or [])


class ConditionalFormattingList(object):
    """Rules grouped by range; each rule added gets the next priority on the sheet unless it has one."""

    def __init__(self):
        self._cf = {}
        self.max_priority = 0

    def add(self, range_string, cfRule):
        if not isinstance(cfRule, Rule):
            raise TypeError("only Rule objects can be added: %r" % (cfRule,))
        key = " ".join(_sqref(range_string))
        self.max_priority += 1
        if not cfRule.priority:
            cfRule.priority = self.max_priority
        self._cf.setdefault(key, ConditionalFormatting(key)).rules.append(cfRule)

    def __iter__(self):
        return iter(self._cf.values())

    def __len__(self):
        return len(self._cf)


# ---------------------------------------------------------------- defined names

_NAME_RE = re.compile(r"^(?:[^\W\d]|\\)[\w.\\?]*$")         # a letter (any script), _ or \ first
_R1C1_RE = re.compile(r"^[RrCc]$|^[Rr][0-9]*[Cc][0-9]*$")


class DefinedName(object):
    """A defined name. attr_text (or value) is its formula, e.g. "'Inputs'!$E$10"."""

    def __init__(self, name, comment=None, customMenu=None, description=None, help=None, statusBar=None,
                 localSheetId=None, hidden=None, function=None, vbProcedure=None, xlm=None, functionGroupId=None,
                 shortcutKey=None, publishToServer=None, workbookParameter=None, attr_text=None, value=None):
        if not isinstance(name, str) or not name or len(name) > 255 or not (
                _NAME_RE.match(name) or name.startswith("_xlnm.")):
            raise ValueError("not a valid defined name: %r" % (name,))
        if _CELL_RE.match(name) or _R1C1_RE.match(name):
            raise ValueError("a defined name cannot look like a cell reference: %r" % (name,))
        if name.upper() in ("TRUE", "FALSE"):
            raise ValueError("a defined name cannot be TRUE or FALSE: %r" % (name,))
        _no_escape_run("defined name", name)
        self.name, self.comment, self.localSheetId, self.hidden = name, comment, localSheetId, hidden
        self.attr_text = attr_text if attr_text is not None else value
        self.description, self.function = description, function

    value = property(lambda s: s.attr_text, lambda s, v: setattr(s, "attr_text", v))


class DefinedNameDict(dict):
    """Names by name, as openpyxl 3.1; add() and append() take a DefinedName."""

    def __setitem__(self, key, value):
        if not isinstance(value, DefinedName):
            raise TypeError("expected a DefinedName: %r" % (value,))
        if key != value.name:
            raise ValueError("key %r does not match the name %r" % (key, value.name))
        dict.__setitem__(self, key, value)

    def add(self, value):
        self[value.name] = value

    append = add


# ---------------------------------------------------------------- worksheets

_SHEET_TITLE_BAD = re.compile(r"[\\/?*\[\]:]")


def _check_title(title):
    if not isinstance(title, str) or not title or _len16(title) > 31:
        raise ValueError("sheet name must be 1 to 31 characters: %r" % (title,))
    if _SHEET_TITLE_BAD.search(title) or title[0] == "'" or title[-1] == "'":
        raise ValueError("sheet name cannot contain \\ / ? * [ ] : or start or end with an apostrophe: %r"
                         % (title,))
    if _clean(title) != title:
        raise ValueError("sheet name holds a control character: %r" % (title,))
    _no_escape_run("sheet name", title)


class Worksheet(object):
    """One sheet. Cells are created on first access with ws.cell(row, column) or ws['A1']."""

    PAPERSIZE_LETTER = "1"
    PAPERSIZE_LETTER_SMALL = "2"
    PAPERSIZE_TABLOID = "3"
    PAPERSIZE_LEDGER = "4"
    PAPERSIZE_LEGAL = "5"
    PAPERSIZE_STATEMENT = "6"
    PAPERSIZE_EXECUTIVE = "7"
    PAPERSIZE_A3 = "8"
    PAPERSIZE_A4 = "9"
    PAPERSIZE_A4_SMALL = "10"
    PAPERSIZE_A5 = "11"
    ORIENTATION_PORTRAIT = "portrait"
    ORIENTATION_LANDSCAPE = "landscape"
    SHEETSTATE_VISIBLE = "visible"
    SHEETSTATE_HIDDEN = "hidden"
    SHEETSTATE_VERYHIDDEN = "veryHidden"

    def __init__(self, parent, title):
        self.parent = parent
        self._title = title
        self._cells = {}
        self.row_dimensions = _Dimensions(lambda k: RowDimension(index=k), _row_key)
        self.column_dimensions = _Dimensions(lambda k: ColumnDimension(index=k), _col_key)
        self.sheet_view = SheetView()
        self.sheet_properties = WorksheetProperties()
        self.page_setup = PrintPageSetup(self)
        self.page_margins = PageMargins()
        self.print_options = PrintOptions()
        self.HeaderFooter = HeaderFooter()
        self.row_breaks = RowBreak()
        self.col_breaks = ColBreak()
        self.conditional_formatting = ConditionalFormattingList()
        self.data_validations = _DataValidationList()
        self.defined_names = DefinedNameDict()
        self._merged = []                   # merged ranges as text, in the order they were made
        self._merged_bounds = []            # the same ranges as (min_col, min_row, max_col, max_row)
        self._merged_rows = {}              # row -> merges that cover it, for ranges up to _TALL rows
        self._merged_tall = []              # merges taller than that
        self._max_row = self._max_col = 0
        self._sheet_state = "visible"
        self._print_area = None
        self._print_rows = None
        self._print_cols = None

    # -- naming and state
    @property
    def title(self):
        return self._title

    @title.setter
    def title(self, value):
        _check_title(value)
        for ws in self.parent._sheets:
            if ws is not self and ws.title.lower() == value.lower():
                raise ValueError("a sheet named %r already exists" % (value,))
        self._title = value

    @property
    def sheet_state(self):
        return self._sheet_state

    @sheet_state.setter
    def sheet_state(self, value):
        if value not in ("visible", "hidden", "veryHidden"):
            raise ValueError("sheet state must be visible, hidden or veryHidden: %r" % (value,))
        self._sheet_state = value

    # -- cells
    def cell(self, row, column, value=None, data_type=None):
        """The cell at row and column (both from 1), created if new; value is set when not None.
        data_type='s' stores a string as text even when it starts with '=' (see Cell.set_text)."""
        if data_type not in (None, "s"):
            raise ValueError("data_type must be None or 's' (text): %r" % (data_type,))
        key = (_row_key(row), column)
        c = self._cells.get(key)
        if c is None:
            if isinstance(column, bool) or not isinstance(column, numbers.Integral) or not 1 <= column <= MAX_COLUMN:
                raise ValueError("column must be 1 to %d: %r" % (MAX_COLUMN, column))
            c = self._cells[key] = Cell(self, key[0], int(column))
            if key[0] > self._max_row:
                self._max_row = key[0]
            if c.column > self._max_col:
                self._max_col = c.column
        if value is not None:
            if data_type == "s":
                c.set_text(value)
            else:
                c.value = value
        return c

    _TALL = 1000

    def _covered(self, row, column):
        """Whether a cell lies inside a merged range without being its top-left cell."""
        if not self._merged_bounds:
            return False
        for c1, r1, c2, r2 in self._merged_rows.get(row, ()):
            if c1 <= column <= c2:
                return (row, column) != (r1, c1)
        for c1, r1, c2, r2 in self._merged_tall:
            if c1 <= column <= c2 and r1 <= row <= r2:
                return (row, column) != (r1, c1)
        return False

    def __getitem__(self, key):
        if isinstance(key, numbers.Integral) and not isinstance(key, bool):
            return tuple(self.cell(key, c) for c in range(1, self.max_column + 1))
        if isinstance(key, str):
            if ":" in key:
                c1, r1, c2, r2 = range_boundaries(key)
                return tuple(tuple(self.cell(r, c) for c in range(c1, c2 + 1)) for r in range(r1, r2 + 1))
            return self.cell(*coordinate_to_tuple(key))
        raise TypeError("index a sheet with 'A1', 'A1:B2' or a row number: %r" % (key,))

    def __setitem__(self, key, value):
        self[key].value = value

    def __iter__(self):
        return self.iter_rows()

    @property
    def min_row(self):
        return min(k[0] for k in self._cells) if self._cells else 1

    @property
    def max_row(self):
        return self._max_row or 1

    @property
    def min_column(self):
        return min(k[1] for k in self._cells) if self._cells else 1

    @property
    def max_column(self):
        return self._max_col or 1

    def calculate_dimension(self):
        if not self._cells:
            return "A1:A1"
        return "%s%d:%s%d" % (_COLUMNS[self.min_column], self.min_row, _COLUMNS[self.max_column], self.max_row)

    dimensions = property(calculate_dimension)

    def iter_rows(self, min_row=None, max_row=None, min_col=None, max_col=None, values_only=False):
        """Rows of cells, as openpyxl: from A1 to the last used cell unless bounds are given.
        Like openpyxl, it creates the cells it passes over."""
        if not self._cells and not any([min_row, max_row, min_col, max_col]):
            return iter(())
        min_col, min_row = min_col or 1, min_row or 1
        max_col, max_row = max_col or self.max_column, max_row or self.max_row

        def rows():
            for r in range(min_row, max_row + 1):
                cells = tuple(self.cell(r, c) for c in range(min_col, max_col + 1))
                yield tuple(c.value for c in cells) if values_only else cells
        return rows()

    def append(self, iterable):
        """Write values into the row after the last used one: a list or other iterable from column A,
        or, as in openpyxl, a dict whose keys are columns as letters ('B') or numbers (2)."""
        r = self._max_row + 1
        if isinstance(iterable, Mapping):
            items = []
            for key, v in iterable.items():
                if isinstance(key, str):
                    c = column_index_from_string(key)
                elif isinstance(key, numbers.Integral) and not isinstance(key, bool):
                    c = int(key)
                else:
                    raise TypeError("append() takes a dict keyed by column letters or numbers, not %r" % (key,))
                items.append((c, v))
        else:
            items = enumerate(iterable, 1)
        for c, v in items:
            self.cell(r, c, v)

    # -- merged cells
    def merge_cells(self, range_string=None, start_row=None, start_column=None, end_row=None, end_column=None):
        """Merge a range. The cells other than the top-left lose their values, as in openpyxl, and
        refuse a value from then on."""
        if range_string is None:
            range_string = "%s%d:%s%d" % (_COLUMNS[start_column], start_row, _COLUMNS[end_column], end_row)
        box = c1, r1, c2, r2 = _bounds(range_string)
        if (c1, r1) == (c2, r2):
            raise ValueError("a merge needs more than one cell: %r" % (range_string,))
        for other, (o1, p1, o2, p2) in zip(self._merged, self._merged_bounds):
            if c1 <= o2 and o1 <= c2 and r1 <= p2 and p1 <= r2:
                raise ValueError("%s overlaps the merged range %s" % (range_string, other))
        self._merged.append(_range_text(range_string))
        self._merged_bounds.append(box)
        if r2 - r1 < self._TALL:
            for r in range(r1, r2 + 1):
                self._merged_rows.setdefault(r, []).append(box)
        else:
            self._merged_tall.append(box)
        if (r2 - r1 + 1) * (c2 - c1 + 1) <= len(self._cells):
            cells = (self._cells.get((r, c)) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1))
        else:
            cells = (cell for (r, c), cell in self._cells.items() if r1 <= r <= r2 and c1 <= c <= c2)
        for cell in list(cells):
            if cell is not None and (cell.row, cell.column) != (r1, c1):
                cell.value = None

    def unmerge_cells(self, range_string=None, start_row=None, start_column=None, end_row=None, end_column=None):
        if range_string is None:
            range_string = "%s%d:%s%d" % (_COLUMNS[start_column], start_row, _COLUMNS[end_column], end_row)
        i = self._merged.index(_range_text(range_string))
        del self._merged[i]
        box = self._merged_bounds.pop(i)
        if box in self._merged_tall:
            self._merged_tall.remove(box)
        else:
            for r in range(box[1], box[3] + 1):
                self._merged_rows[r].remove(box)
                if not self._merged_rows[r]:
                    del self._merged_rows[r]

    @property
    def merged_cells(self):
        return _MergedCells(self._merged)

    # -- validation
    def add_data_validation(self, data_validation):
        self.data_validations.append(data_validation)

    # -- panes
    @property
    def freeze_panes(self):
        return self.sheet_view.pane.topLeftCell if self.sheet_view.pane is not None else None

    @freeze_panes.setter
    def freeze_panes(self, top_left_cell):
        """Freeze the rows above and the columns left of a cell, with the selections Excel writes:
        one per pane, the active cell kept on the active pane. Setting it again, or to None or 'A1'
        (no freeze), rebuilds them, so the sheet view stays valid."""
        if isinstance(top_left_cell, Cell):
            top_left_cell = top_left_cell.coordinate
        view = self.sheet_view
        active = view.pane.activePane if view.pane is not None else None
        keep = [s for s in view.selection if (s.pane or "topLeft") == (active or "topLeft")]
        keep = keep[-1] if keep else (view.selection[-1] if view.selection else Selection())
        if not top_left_cell or top_left_cell == "A1":
            view.pane = None
            view.selection = [Selection(activeCell=keep.activeCell, activeCellId=keep.activeCellId, sqref=keep.sqref)]
            return
        row, column = coordinate_to_tuple(top_left_cell)
        if row > 1 and column > 1:
            panes = ["topRight", "bottomLeft", "bottomRight"]
        elif column > 1:
            panes = ["topRight"]
        else:
            panes = ["bottomLeft"]
        view.pane = Pane(xSplit=column - 1 if column > 1 else None, ySplit=row - 1 if row > 1 else None,
                         topLeftCell=top_left_cell, activePane=panes[-1], state="frozen")
        view.selection = [Selection(pane=p, activeCell=None, sqref=None) for p in panes[:-1]]
        view.selection.append(Selection(pane=panes[-1], activeCell=keep.activeCell, activeCellId=keep.activeCellId,
                                        sqref=keep.sqref))

    # -- print
    @property
    def print_area(self):
        if not self._print_area:
            return None
        return ",".join("%s!%s" % (quote_sheetname(self.title), _absolute(r)) for r in self._print_area)

    @print_area.setter
    def print_area(self, value):
        if value is None:
            self._print_area = None
            return
        if isinstance(value, str):
            value = [v for v in re.split(r"[\s,]+", value) if v]
        areas = []
        for v in value:
            text = v.split("!")[-1].replace("$", "")
            kind = _parse_range(text)[4]
            areas.append(text.upper() if kind != "cells" else _range_text(text))
        self._print_area = areas

    @property
    def print_title_rows(self):
        return self._print_rows

    @print_title_rows.setter
    def print_title_rows(self, value):
        if value is not None:
            if isinstance(value, numbers.Integral):
                value = "%d:%d" % (value, value)
            m = _ROWS_RE.match(value)
            if not m or not 1 <= int(m.group(1)) <= int(m.group(2)) <= MAX_ROW:
                raise ValueError("print title rows look like '1:6': %r" % (value,))
            value = "%d:%d" % (int(m.group(1)), int(m.group(2)))
        self._print_rows = value

    @property
    def print_title_cols(self):
        return self._print_cols

    @print_title_cols.setter
    def print_title_cols(self, value):
        if value is not None:
            m = _COLS_RE.match(value)
            if not m or column_index_from_string(m.group(1)) > column_index_from_string(m.group(2)):
                raise ValueError("print title columns look like 'A:B': %r" % (value,))
            value = "%s:%s" % (m.group(1).upper(), m.group(2).upper())
        self._print_cols = value

    @property
    def print_titles(self):
        parts = []
        q = quote_sheetname(self.title)
        if self._print_cols:
            a, b = self._print_cols.split(":")
            parts.append("%s!$%s:$%s" % (q, a, b))
        if self._print_rows:
            a, b = self._print_rows.split(":")
            parts.append("%s!$%s:$%s" % (q, a, b))
        return ",".join(parts) or None

    oddHeader = property(lambda s: s.HeaderFooter.oddHeader)
    oddFooter = property(lambda s: s.HeaderFooter.oddFooter)
    evenHeader = property(lambda s: s.HeaderFooter.evenHeader)
    evenFooter = property(lambda s: s.HeaderFooter.evenFooter)
    firstHeader = property(lambda s: s.HeaderFooter.firstHeader)
    firstFooter = property(lambda s: s.HeaderFooter.firstFooter)
    header_footer = property(lambda s: s.HeaderFooter)

    def __repr__(self):
        return "<Worksheet %r>" % self.title


class _MergedCells(object):
    def __init__(self, ranges):
        self.ranges = [_MergedRange(r) for r in ranges]

    def __iter__(self):
        return iter(self.ranges)

    def __len__(self):
        return len(self.ranges)

    def __contains__(self, coordinate):
        r, c = coordinate_to_tuple(coordinate)
        return any(m.min_row <= r <= m.max_row and m.min_col <= c <= m.max_col for m in self.ranges)


class _MergedRange(object):
    def __init__(self, coord):
        self.coord = coord
        self.min_col, self.min_row, self.max_col, self.max_row = range_boundaries(coord)

    def __str__(self):
        return self.coord

    __repr__ = __str__


# ---------------------------------------------------------------- workbook

class CalcProperties(object):
    """calcPr. fullCalcOnLoad is on by default, so Excel recalculates every formula when it opens the file."""

    def __init__(self, calcId=124519, calcMode=None, fullCalcOnLoad=True, refMode=None, iterate=None,
                 iterateCount=None, iterateDelta=None, fullPrecision=None, calcCompleted=None, calcOnSave=None,
                 concurrentCalc=None, concurrentManualCount=None, forceFullCalc=None):
        self.calcId, self.calcMode, self.fullCalcOnLoad, self.refMode = calcId, calcMode, fullCalcOnLoad, refMode
        self.iterate, self.iterateCount, self.iterateDelta = iterate, iterateCount, iterateDelta
        self.fullPrecision, self.calcCompleted, self.calcOnSave = fullPrecision, calcCompleted, calcOnSave
        self.concurrentCalc, self.concurrentManualCount = concurrentCalc, concurrentManualCount
        self.forceFullCalc = forceFullCalc

    _ORDER = ("calcId", "calcMode", "fullCalcOnLoad", "refMode", "iterate", "iterateCount", "iterateDelta",
              "fullPrecision", "calcCompleted", "calcOnSave", "concurrentCalc", "concurrentManualCount",
              "forceFullCalc")


class DocumentProperties(object):
    """Core document properties. created and modified are left out unless set, so output is repeatable."""

    def __init__(self, creator=None, title=None, description=None, subject=None, identifier=None, language=None,
                 created=None, modified=None, lastModifiedBy=None, category=None, contentStatus=None,
                 version=None, revision=None, keywords=None, lastPrinted=None):
        self.creator, self.title, self.description, self.subject = creator, title, description, subject
        self.identifier, self.language, self.created, self.modified = identifier, language, created, modified
        self.lastModifiedBy, self.category, self.contentStatus = lastModifiedBy, category, contentStatus
        self.version, self.revision, self.keywords, self.lastPrinted = version, revision, keywords, lastPrinted


class Workbook(object):
    """A workbook with one sheet named 'Sheet', as openpyxl starts."""

    def __init__(self, write_only=False, iso_dates=False):
        if write_only:
            raise NotImplementedError("write-only mode is not supported")
        self._sheets = []
        self._active = 0
        self._styles = {}
        self.defined_names = DefinedNameDict()
        self.calculation = CalcProperties()
        self.properties = DocumentProperties()
        self._named_styles = {"Normal": NamedStyle("Normal")}
        self._default_font = self._intern(Font(name="Calibri", size=11, family=2), Font)
        self._default_fill = self._intern(PatternFill(), PatternFill)
        self._default_border = self._intern(Border(), Border)
        self._default_alignment = self._intern(Alignment(), Alignment)
        self.create_sheet()

    def _intern(self, value, cls):
        """One frozen object per distinct style, shared by every cell that uses it."""
        if value is None:
            return None
        if not isinstance(value, cls):
            raise TypeError("expected %s, got %r" % (cls.__name__, value))
        key = (cls, value.key())
        found = self._styles.get(key)
        if found is None:
            found = self._styles[key] = value._frozen_copy()
        return found

    # -- sheets
    def create_sheet(self, title=None, index=None):
        if title is None:
            taken = {ws.title.lower() for ws in self._sheets}
            title, n = "Sheet", 0
            while title.lower() in taken:
                n += 1
                title = "Sheet%d" % n
        _check_title(title)
        if any(ws.title.lower() == title.lower() for ws in self._sheets):
            raise ValueError("a sheet named %r already exists" % (title,))
        ws = Worksheet(self, title)
        if index is None:
            self._sheets.append(ws)
        else:
            self._sheets.insert(index, ws)
        return ws

    def remove(self, worksheet):
        idx = self._sheets.index(worksheet)
        del self._sheets[idx]
        if self._active >= len(self._sheets):
            self._active = max(len(self._sheets) - 1, 0)

    def __delitem__(self, key):
        self.remove(self[key])

    def __getitem__(self, key):
        for ws in self._sheets:
            if ws.title == key:
                return ws
        raise KeyError("no sheet named %r" % (key,))

    def __contains__(self, key):
        return any(ws.title == key for ws in self._sheets)

    def __iter__(self):
        return iter(self._sheets)

    def __len__(self):
        return len(self._sheets)

    @property
    def worksheets(self):
        return list(self._sheets)

    @property
    def sheetnames(self):
        return [ws.title for ws in self._sheets]

    def index(self, worksheet):
        return self._sheets.index(worksheet)

    def move_sheet(self, sheet, offset=0):
        ws = self[sheet] if isinstance(sheet, str) else sheet
        idx = self._sheets.index(ws)
        del self._sheets[idx]
        self._sheets.insert(idx + offset, ws)

    @property
    def active(self):
        return self._sheets[self._active] if self._sheets else None

    @active.setter
    def active(self, value):
        idx = value if isinstance(value, numbers.Integral) else self._sheets.index(value)
        if not 0 <= idx < len(self._sheets):
            raise IndexError("no sheet at index %r" % (value,))
        self._active = int(idx)

    # -- output
    def save(self, filename):
        """Write the workbook to a path (replaced atomically) or a binary file object. The bytes go to
        a temporary file of a name no other save uses, which is removed if the write fails."""
        data = _write_workbook(self)
        if hasattr(filename, "write"):
            filename.write(data)
            return
        path = os.fspath(filename)
        folder, base = os.path.split(os.path.abspath(path))
        tmp = None
        try:
            while True:
                tmp = os.path.join(folder, ".%s.%d.%s.tmp" % (base, os.getpid(), os.urandom(4).hex()))
                try:
                    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o666)
                    break
                except FileExistsError:
                    continue
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
            tmp = None
        finally:
            if tmp is not None and os.path.exists(tmp):
                os.unlink(tmp)

    def to_bytes(self):
        """The .xlsx file as bytes."""
        return _write_workbook(self)


# ---------------------------------------------------------------- writer

class _StyleTable(object):
    """Deduplicated fonts, fills, borders, number formats, cell formats and differential formats."""

    def __init__(self, wb):
        self.fonts, self.font_ix = [], {}
        self.fills, self.fill_ix = [], {}
        self.borders, self.border_ix = [], {}
        self.numfmts, self.numfmt_ix = [], {}
        self.xfs, self.xf_ix = [], {}
        self.dxfs, self.dxf_ix = [], {}
        self.font_id(wb._default_font)
        self.fill_id(wb._default_fill)
        self.fill_id(PatternFill(patternType="gray125"))
        self.border_id(wb._default_border)
        normal = wb._named_styles.get("Normal") or NamedStyle()
        self.normal = (self.numfmt_id(normal.number_format), self.font_id(normal.font), self.fill_id(normal.fill),
                       self.border_id(normal.border), self._align(normal.alignment))
        self.xf_ix[(0, 0, 0, 0, None, False)] = 0
        self.xfs.append((0, 0, 0, 0, None, False))

    @staticmethod
    def _add(obj, items, index):
        k = obj.key()
        found = index.get(k)
        if found is None:
            found = index[k] = len(items)
            items.append(obj)
        return found

    def font_id(self, font):
        if font is None:
            return 0
        if len(self.fonts) >= MAX_FONTS and font.key() not in self.font_ix:
            raise ValueError("more than %d distinct fonts, which Excel cannot keep in one workbook" % MAX_FONTS)
        return self._add(font, self.fonts, self.font_ix)

    def fill_id(self, fill):
        return 0 if fill is None else self._add(fill, self.fills, self.fill_ix)

    def border_id(self, border):
        return 0 if border is None else self._add(border, self.borders, self.border_ix)

    def numfmt_id(self, code):
        if code is None or code == "General":
            return 0
        if code in _BUILTIN_FORMATS:
            return _BUILTIN_FORMATS[code]
        found = self.numfmt_ix.get(code)
        if found is None:
            if _numfmt_problem(code):
                raise ValueError("Excel cannot read the number format %r (%s)" % (code, _numfmt_problem(code)))
            found = self.numfmt_ix[code] = 164 + len(self.numfmts)
            self.numfmts.append(code)
        return found

    @staticmethod
    def _align(alignment):
        if alignment is None or alignment.key() == _DEFAULT_ALIGNMENT_KEY:
            return None
        return alignment

    def xf_id(self, cell):
        align = self._align(cell._alignment)
        key = (self.numfmt_id(cell._number_format), self.font_id(cell._font), self.fill_id(cell._fill),
               self.border_id(cell._border), None if align is None else align.key(), cell.quotePrefix)
        found = self.xf_ix.get(key)
        if found is None:
            if len(self.xfs) >= MAX_CELL_FORMATS:
                raise ValueError("more than %d distinct cell formats, which Excel refuses" % MAX_CELL_FORMATS)
            found = self.xf_ix[key] = len(self.xfs)
            self.xfs.append(key[:4] + (align, key[5]))
        return found

    def dxf_id(self, dxf):
        return self._add(dxf, self.dxfs, self.dxf_ix)

    def _dxf_xml(self, d):
        p = []
        if d.font is not None:
            p.append(d.font._xml())
        if d.numFmt is not None:
            p.append('<numFmt numFmtId="%d" formatCode="%s"/>' % (self.numfmt_id(d.numFmt), _att(d.numFmt)))
        if d.fill is not None:
            p.append(d.fill._xml())
        if d.alignment is not None:
            p.append(d.alignment._xml())
        if d.border is not None:
            p.append(d.border._xml(inner_edges=True))
        return "<dxf>%s</dxf>" % "".join(p)

    def xml(self):
        dxfs = [self._dxf_xml(d) for d in self.dxfs]      # may add number formats
        if len(self.numfmts) > MAX_NUMBER_FORMATS:
            raise ValueError("%d custom number formats; Excel allows %d at most" % (len(self.numfmts),
                                                                                    MAX_NUMBER_FORMATS))
        out = [_XML_HEAD, '<styleSheet xmlns="%s">' % _NS_MAIN]
        if self.numfmts:
            out.append('<numFmts count="%d">' % len(self.numfmts))
            out.extend('<numFmt numFmtId="%d" formatCode="%s"/>' % (164 + i, _att(c))
                       for i, c in enumerate(self.numfmts))
            out.append("</numFmts>")
        out.append('<fonts count="%d">%s</fonts>' % (len(self.fonts), "".join(f._xml() for f in self.fonts)))
        out.append('<fills count="%d">%s</fills>' % (len(self.fills), "".join(f._xml() for f in self.fills)))
        out.append('<borders count="%d">%s</borders>' % (len(self.borders),
                                                          "".join(b._xml() for b in self.borders)))
        n, fo, fi, bo, al = self.normal
        out.append('<cellStyleXfs count="1"><xf numFmtId="%d" fontId="%d" fillId="%d" borderId="%d"%s</cellStyleXfs>'
                   % (n, fo, fi, bo, (">%s</xf>" % al._xml()) if al is not None else "/>"))
        out.append('<cellXfs count="%d">' % len(self.xfs))
        for n, fo, fi, bo, al, quote in self.xfs:
            a = '<xf numFmtId="%d" fontId="%d" fillId="%d" borderId="%d" xfId="0"' % (n, fo, fi, bo)
            if quote:
                a += ' quotePrefix="1"'
            if n:
                a += ' applyNumberFormat="1"'
            if fo:
                a += ' applyFont="1"'
            if fi:
                a += ' applyFill="1"'
            if bo:
                a += ' applyBorder="1"'
            if al is not None:
                a += ' applyAlignment="1">%s</xf>' % al._xml()
            else:
                a += "/>"
            out.append(a)
        out.append("</cellXfs>")
        out.append('<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>')
        out.append('<dxfs count="%d">%s</dxfs>' % (len(dxfs), "".join(dxfs)))
        out.append('<tableStyles count="0" defaultTableStyle="TableStyleMedium9" defaultPivotStyle="PivotStyleLight16"/>')
        out.append("</styleSheet>")
        return "".join(out)


class _SharedStrings(object):
    def __init__(self):
        self.index, self.items, self.refs = {}, [], 0

    def add(self, text):
        text = _clean(text)
        self.refs += 1
        found = self.index.get(text)
        if found is None:
            found = self.index[text] = len(self.items)
            self.items.append(text)
        return found

    def xml(self):
        return "%s<sst xmlns=\"%s\" count=\"%d\" uniqueCount=\"%d\">%s</sst>" % (
            _XML_HEAD, _NS_MAIN, self.refs, len(self.items), "".join("<si>%s</si>" % _t(s) for s in self.items))


def _cached(value):
    """(type attribute, text) of a formula's cached result."""
    if isinstance(value, bool):
        return ' t="b"', _bool(value)
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        return "", _num(_serial(value))
    if isinstance(value, _dt.timedelta):
        return "", _num(_serial(value))
    if isinstance(value, (numbers.Real, Decimal)):
        return "", _num(value)
    if isinstance(value, str):
        if value in _CACHED_ERRORS:
            return ' t="e"', value
        if _len16(_s(value)) > MAX_STRING:
            raise ValueError("cached text longer than %d characters" % MAX_STRING)
        _no_escape_run("cached text", value)
        return ' t="str"', _plain(value)
    raise TypeError("cannot store a cached value of type %s" % type(value).__name__)


def _cell_xml(cell, s, sst):
    a = ' r="%s%d"' % (_COLUMNS[cell.column], cell.row)
    if s:
        a += ' s="%d"' % s
    v, kind = cell._value, cell.data_type
    if v is None:
        return "<c%s/>" % a
    if kind == "s":
        return '<c%s t="s"><v>%d</v></c>' % (a, sst.add(v))
    if kind == "n":
        return "<c%s><v>%s</v></c>" % (a, _num(v))
    if kind == "f":
        f = "<f>%s</f>" % _plain(cell._ftext if cell._ftext is not None else _formula(v))
        if cell.cached_value is None:
            return "<c%s>%s</c>" % (a, f)
        t, text = _cached(cell.cached_value)
        return "<c%s%s>%s<v>%s</v></c>" % (a, t, f, text)
    if kind == "d":
        return "<c%s><v>%s</v></c>" % (a, _num(_serial(v)))
    if kind == "b":
        return '<c%s t="b"><v>%s</v></c>' % (a, _bool(v))
    return '<c%s t="e"><v>%s</v></c>' % (a, v)


def _attrs(obj, order, names=None):
    a = ""
    for name in order:
        v = getattr(obj, name, None)
        if v is None:
            continue
        a += ' %s="%s"' % ((names or {}).get(name, name), _bool(v) if isinstance(v, bool) else _att(_num(v) if isinstance(v, numbers.Number) else v))
    return a


_PANES = ("topLeft", "topRight", "bottomLeft", "bottomRight")
# The schema's enumerations for the settings written as attributes.
_PANE_STATES = ("split", "frozen", "frozenSplit")
_IME_MODES = ("noControl", "off", "on", "disabled", "hiragana", "fullKatakana", "halfKatakana", "fullAlpha",
              "halfAlpha", "fullHangul", "halfHangul")
_TIME_PERIODS = ("today", "yesterday", "tomorrow", "last7Days", "thisMonth", "lastMonth", "nextMonth", "thisWeek",
                 "lastWeek", "nextWeek")
_CALC_MODES = ("manual", "auto", "autoNoTable")
_REF_MODES = ("A1", "R1C1")


def _check_settings(where, obj, rules):
    """Refuse a setting the schema does not allow, which Excel would repair. rules pairs each attribute
    with 'bool' (True or False; 0, 1 and the schema's 'true', 'false', '1', '0' too), 'uint' (a whole
    number from 0 to 4294967295), 'int', 'number' (zero or more) or a tuple of the allowed strings."""
    for name, rule in rules:
        v = getattr(obj, name, None)
        if v is None:
            continue
        number = isinstance(v, (numbers.Real, Decimal)) and not isinstance(v, bool)
        if rule == "bool":
            ok = isinstance(v, bool) or (number and v in (0, 1)) or (
                isinstance(v, str) and v in ("true", "false", "1", "0"))
            what = "True or False"
        elif rule == "uint":
            ok = number and isinstance(v, numbers.Integral) and 0 <= v <= _UINT
            what = "a whole number from 0 to %d" % _UINT
        elif rule == "int":
            ok, what = number and isinstance(v, numbers.Integral) and -2 ** 31 <= v < 2 ** 31, "a whole number"
        elif rule == "number":
            ok, what = number and math.isfinite(float(v)) and v >= 0, "a number, zero or more"
        else:
            ok, what = isinstance(v, str) and v in rule, "one of %s" % ", ".join(rule)
        if not ok:
            raise ValueError("%s: %s must be %s: %r" % (where, name, what, v))


def _cell_ref(where, name, text):
    """Refuse a cell reference attribute (activeCell, topLeftCell) that is not a cell on the sheet."""
    try:
        coordinate_to_tuple(text)
    except (ValueError, TypeError):
        raise ValueError("%s: %s must be a cell such as A1: %r" % (where, name, text))


def _check_view(ws):
    """Refuse a sheet view Excel would repair: more than four selections, two for one pane, or a
    selection or active pane naming a pane the split does not make."""
    v = ws.sheet_view
    exists = {"topLeft"}
    if v.pane is not None:
        x, y = v.pane.xSplit or 0, v.pane.ySplit or 0
        if x:
            exists.add("topRight")
        if y:
            exists.add("bottomLeft")
        if x and y:
            exists.add("bottomRight")
        if (v.pane.activePane or "topLeft") not in exists:
            raise ValueError("%s: the active pane %r does not exist with this split" % (ws.title, v.pane.activePane))
    if len(v.selection) > 4:
        raise ValueError("%s: %d selections; a sheet view holds at most four" % (ws.title, len(v.selection)))
    seen = set()
    for sel in v.selection:
        pane = sel.pane or "topLeft"
        if pane not in _PANES or pane not in exists:
            raise ValueError("%s: a selection names the %r pane, which this sheet view does not have" % (ws.title, pane))
        if pane in seen:
            raise ValueError("%s: two selections name the %r pane" % (ws.title, pane))
        seen.add(pane)


_CELLIS_OPERATORS = ("lessThan", "lessThanOrEqual", "equal", "notEqual", "greaterThanOrEqual", "greaterThan",
                     "between", "notBetween")


def _check_rule(ws, cf, rule):
    """Refuse a conditional-formatting rule Excel cannot use: a cellIs rule without an operator or with
    the wrong number of formulas, an expression rule without exactly one formula."""
    where = "%s: the %s rule on %s" % (ws.title, rule.type, cf.sqref)
    if rule.type == "cellIs":
        if rule.operator not in _CELLIS_OPERATORS:
            raise ValueError("%s needs an operator (one of %s), not %r" % (where, ", ".join(_CELLIS_OPERATORS),
                                                                           rule.operator))
        need = 2 if rule.operator in ("between", "notBetween") else 1
        if len(rule.formula) != need:
            raise ValueError("%s with operator %s takes %d formula%s, not %d" % (
                where, rule.operator, need, "s" if need > 1 else "", len(rule.formula)))
    elif rule.type == "expression" and len(rule.formula) != 1:
        raise ValueError("%s takes one formula, not %d" % (where, len(rule.formula)))
    if rule.type not in _CF_TYPES:
        raise ValueError("%s: the rule type must be one of %s" % (where, ", ".join(_CF_TYPES)))
    _check_settings(where, rule, [("stopIfTrue", "bool"), ("aboveAverage", "bool"), ("percent", "bool"),
                                  ("bottom", "bool"), ("equalAverage", "bool"), ("operator", _CF_OPERATORS),
                                  ("timePeriod", _TIME_PERIODS), ("rank", "uint"), ("stdDev", "int")])
    # Excel tests these rules with their formula (it writes NOT(ISERROR(SEARCH("x",A1))) for containsText).
    if rule.type in ("containsText", "notContainsText", "beginsWith", "endsWith") and (
            not rule.text or len(rule.formula) != 1):
        raise ValueError("%s needs the text it looks for and one formula that tests it, such as "
                         "NOT(ISERROR(SEARCH(\"x\",A1)))" % where)
    if rule.type == "timePeriod" and (rule.timePeriod is None or len(rule.formula) != 1):
        raise ValueError("%s needs a timePeriod (one of %s) and one formula that tests it" % (
            where, ", ".join(_TIME_PERIODS)))
    if rule.type == "top10" and not rule.rank:
        raise ValueError("%s needs a rank, the number of items (or percent) to format, from 1" % where)


def _uri(target):
    """A hyperlink target as a relationship stores it: spaces and the other characters a URI cannot
    hold percent-encoded, as Excel writes them, and an existing %XX escape left alone."""
    target = re.sub(r"%(?![0-9A-Fa-f]{2})", "%25", _s(target))
    return re.sub(r'[\s"<>{}|\\^`]', lambda m: "".join("%%%02X" % b for b in m.group().encode("utf-8")), target)


def _dv_formula(where, val, is_list, sheets):
    """A validation formula as stored, after the cell-formula checks. A list's source is one quoted
    string of items or one range: a ',' outside quotes would make Excel read a union of names, which
    a list cannot use, so it is refused with the quoted form to write instead. Typed into a list, the
    items take at most 255 characters, as Excel counts them. A date, time or duration is written as its
    serial number, as Excel stores it, and a number as a cell stores it."""
    if isinstance(val, bool):
        raise TypeError("%s: a validation formula is text, a number or a date, not %r" % (where, val))
    if isinstance(val, _DATE_TYPES):
        try:
            text = _num(_serial(val))
        except ValueError as e:
            raise ValueError("%s: %s" % (where, e))
    elif isinstance(val, (numbers.Real, Decimal)):
        try:
            text = _num(val)
        except ValueError as e:
            raise ValueError("%s: %s" % (where, e))
    elif isinstance(val, str):
        text = _s(val)
    else:
        raise TypeError("%s: a validation formula is text, a number or a date, not %s" % (where, type(val).__name__))
    if text.startswith("="):
        text = text[1:]
    if is_list:
        depth = 0
        toks = _tokens(text)
        for kind, tok in toks:
            if kind == "op" and tok in ("(", ")"):
                depth += 1 if tok == "(" else -1
            elif (kind, tok) == ("op", ",") and depth == 0:
                raise ValueError('%s: %r is not a list Excel can read; put the items in one quoted string: %s' % (
                    where, text, '"%s"' % text.replace('"', "")))
        sig = [(kind, tok) for kind, tok in toks if kind != "ws"]
        if len(sig) == 1 and sig[0][0] == "str" and _len16(sig[0][1][1:-1].replace('""', '"')) > 255:
            raise ValueError("%s: a list typed into a validation is limited to 255 characters" % where)
    return _outside_formula(where, text, not is_list, sheets)


def _check_location(where, location, sheets):
    """Refuse a hyperlink location that is not a place in the workbook: a reference such as
    'Sheet name'!A1, a range, or a defined name."""
    text = _s(location)
    toks = _tokens(text)
    sig = [(k, t) for k, t in toks if k != "ws"]
    problem = _formula_problem(toks)
    if not problem and not all(k == "name" or (k, t) == ("op", ":") for k, t in sig):
        problem = "it is not a reference"
    if problem:
        raise ValueError("%s: the hyperlink location %r is not a place in the workbook (%s); write it as "
                         "'Sheet name'!A1 or a defined name" % (where, text, problem))
    _no_missing_sheet(where, text, toks, sheets)


def _sheet_xml(ws, styles, sst, active, sheets=None):
    """One worksheet part, its elements in the order the schema requires, and its relationships.
    sheets, the workbook's sheet titles in lower case, checks the sheets its formulas name."""
    rels = []
    out = [_XML_HEAD, '<worksheet xmlns="%s" xmlns:r="%s">' % (_NS_MAIN, _NS_R)]

    # sheetPr
    props, pr = ws.sheet_properties, ""
    if props.tabColor is not None:
        pr += props.tabColor._xml("tabColor")
    o = props.outlinePr
    if o is not None:
        _check_settings("%s: the outline settings" % ws.title, o, [(k, "bool") for k in (
            "applyStyles", "summaryBelow", "summaryRight", "showOutlineSymbols")])
        pr += "<outlinePr%s/>" % _attrs(o, ("applyStyles", "summaryBelow", "summaryRight", "showOutlineSymbols"))
    psp = props.pageSetUpPr
    if psp is not None:
        _check_settings("%s: the page setup" % ws.title, psp, [("autoPageBreaks", "bool"), ("fitToPage", "bool")])
    if psp is not None and (psp.autoPageBreaks is not None or psp.fitToPage is not None):
        pr += "<pageSetUpPr%s/>" % _attrs(psp, ("autoPageBreaks", "fitToPage"))
    if pr:
        out.append("<sheetPr>%s</sheetPr>" % pr)

    # sheetData first, into a buffer, so the dimension and styles are known
    rows, used = {}, []
    for (r, c) in sorted(ws._cells):
        cell = ws._cells[(r, c)]
        if cell._data_type == "f" and "!" in cell._value and sheets is not None:
            _no_missing_sheet("%s!%s" % (ws.title, cell.coordinate), cell._value, _tokens(cell._value[1:]), sheets)
        s = styles.xf_id(cell)
        if cell._value is None and not s:
            continue
        rows.setdefault(r, []).append(_cell_xml(cell, s, sst))
        used.append((r, c))
    for r, dim in ws.row_dimensions.items():
        if dim.height is not None or dim.hidden or dim.outline_level or dim.collapsed:
            rows.setdefault(r, [])
    data = ["<sheetData>"]
    for r in sorted(rows):
        dim = ws.row_dimensions.get(r) if dict.__contains__(ws.row_dimensions, r) else None
        a = ' r="%d"' % r
        if dim is not None:
            if dim.height is not None:
                if not 0 <= dim.height <= 409:
                    raise ValueError("%s row %d: height must be 0 to 409 points" % (ws.title, r))
                a += ' ht="%s" customHeight="1"' % _num(dim.height)
            if dim.hidden:
                a += ' hidden="1"'
            if dim.outline_level:
                a += ' outlineLevel="%d"' % dim.outline_level
            if dim.collapsed:
                a += ' collapsed="1"'
        cells = rows[r]
        data.append("<row%s>%s</row>" % (a, "".join(cells)) if cells else "<row%s/>" % a)
    data.append("</sheetData>")

    if used:
        rs = [k[0] for k in used]
        cs = [k[1] for k in used]
        ref = "%s%d" % (_COLUMNS[min(cs)], min(rs))
        if (min(rs), min(cs)) != (max(rs), max(cs)):
            ref += ":%s%d" % (_COLUMNS[max(cs)], max(rs))
    else:
        ref = "A1"
    out.append('<dimension ref="%s"/>' % ref)

    # sheetViews
    v = ws.sheet_view
    if v.view not in (None, "normal", "pageBreakPreview", "pageLayout"):
        raise ValueError("%s: the sheet view must be normal, pageBreakPreview or pageLayout: %r" % (ws.title, v.view))
    if v.topLeftCell:
        try:
            coordinate_to_tuple(v.topLeftCell)
        except ValueError:
            raise ValueError("%s: the sheet view's topLeftCell must be a cell such as A1: %r" % (ws.title, v.topLeftCell))
    a = ""
    for name in ("showFormulas", "showGridLines", "showRowColHeaders", "showZeros", "rightToLeft"):
        val = getattr(v, name)
        if val is not None:
            a += ' %s="%s"' % (name, _bool(val))
    if v.tabSelected or (v.tabSelected is None and active):
        a += ' tabSelected="1"'
    if v.view:
        a += ' view="%s"' % _att(v.view)
    if v.topLeftCell:
        a += ' topLeftCell="%s"' % _att(v.topLeftCell)
    for name in ("zoomScale", "zoomScaleNormal"):
        val = getattr(v, name)
        if val is not None:
            if not 10 <= int(val) <= 400:
                raise ValueError("%s: zoom must be 10 to 400: %r" % (ws.title, val))
            a += ' %s="%d"' % (name, int(val))
    a += ' workbookViewId="%d"' % (v.workbookViewId or 0)
    _check_view(ws)
    inner = ""
    if v.pane is not None:
        p = v.pane
        _check_settings("%s: the pane" % ws.title, p, [("xSplit", "number"), ("ySplit", "number"),
                                                        ("activePane", _PANES), ("state", _PANE_STATES)])
        if p.topLeftCell is not None:
            _cell_ref("%s: the pane" % ws.title, "topLeftCell", p.topLeftCell)
        inner += "<pane%s/>" % _attrs(p, ("xSplit", "ySplit", "topLeftCell", "activePane", "state"))
    for sel in v.selection:
        where = "%s: the selection" % ws.title
        _check_settings(where, sel, [("activeCellId", "uint")])
        if sel.activeCell is not None:
            _cell_ref(where, "activeCell", sel.activeCell)
        if sel.sqref is not None:
            try:
                ranges = [_range_text(r) for r in sel.sqref.split()]
            except (ValueError, TypeError, AttributeError):
                ranges = []
            if not ranges:
                raise ValueError("%s: sqref must be cells or ranges separated by spaces, such as A1 or B2:C4 E5: %r"
                                 % (where, sel.sqref))
            if sel.activeCellId is not None and sel.activeCellId >= len(ranges):
                raise ValueError("%s: activeCellId %r names a range sqref does not have" % (where, sel.activeCellId))
        inner += "<selection%s/>" % _attrs(sel, ("pane", "activeCell", "activeCellId", "sqref"))
    out.append("<sheetViews><sheetView%s>%s</sheetView></sheetViews>" % (a, inner) if inner else
               "<sheetViews><sheetView%s/></sheetViews>" % a)

    # sheetFormatPr and cols
    row_levels = [d.outline_level for d in ws.row_dimensions.values() if d.outline_level]
    col_levels = [d.outline_level for d in ws.column_dimensions.values() if d.outline_level]
    fmt = '<sheetFormatPr baseColWidth="8" defaultRowHeight="15"'
    if row_levels:
        fmt += ' outlineLevelRow="%d"' % max(row_levels)
    if col_levels:
        fmt += ' outlineLevelCol="%d"' % max(col_levels)
    out.append(fmt + "/>")
    cols = []
    for letter, dim in sorted(ws.column_dimensions.items(), key=lambda kv: column_index_from_string(kv[0])):
        if dim.width is None and not (dim.hidden or dim.outline_level or dim.bestFit or dim.collapsed):
            continue
        i = column_index_from_string(letter)
        a = ' min="%d" max="%d"' % (i, i)
        if dim.width is not None:
            if not 0 <= dim.width <= 255:
                raise ValueError("%s column %s: width must be 0 to 255 characters" % (ws.title, letter))
            a += ' width="%s" customWidth="1"' % _num(dim.width)
        else:
            a += ' width="8.43"'
        if dim.hidden:
            a += ' hidden="1"'
        if dim.bestFit:
            a += ' bestFit="1"'
        if dim.outline_level:
            a += ' outlineLevel="%d"' % dim.outline_level
        if dim.collapsed:
            a += ' collapsed="1"'
        cols.append("<col%s/>" % a)
    if cols:
        out.append("<cols>%s</cols>" % "".join(cols))

    out.extend(data)

    # mergeCells
    if ws._merged:
        out.append('<mergeCells count="%d">%s</mergeCells>' % (
            len(ws._merged), "".join('<mergeCell ref="%s"/>' % m for m in ws._merged)))

    # conditionalFormatting. Priorities are written 1, 2, 3 ... in the order the rules' own priorities
    # give, ties in the order the rules were added, so each is unique even when one Rule object was
    # added to two ranges (openpyxl gives both the same number).
    cfs = list(ws.conditional_formatting)
    ranked = sorted((int(rule.priority or 0), n, key) for n, (key, rule) in enumerate(
        ((i, j), rule) for i, cf in enumerate(cfs) for j, rule in enumerate(cf.rules)))
    written = {key: p for p, (_, _, key) in enumerate(ranked, 1)}
    for i, cf in enumerate(cfs):
        body = []
        for j, rule in enumerate(cf.rules):
            _check_rule(ws, cf, rule)
            where = "%s: the %s rule on %s" % (ws.title, rule.type, cf.sqref)
            dxf_id = styles.dxf_id(rule.dxf) if rule.dxf is not None else rule.dxfId
            a = ' type="%s"' % rule.type
            if dxf_id is not None:
                if not 0 <= dxf_id < len(styles.dxfs):
                    raise ValueError("%s: rule on %s refers to a missing format" % (ws.title, cf.sqref))
                a += ' dxfId="%d"' % dxf_id
            a += ' priority="%d"' % written[(i, j)]
            a += _attrs(rule, ("stopIfTrue", "aboveAverage", "percent", "bottom", "operator", "text", "timePeriod",
                               "rank", "stdDev", "equalAverage"))
            f = "".join("<formula>%s</formula>" % _plain(_outside_formula(where, x, True, sheets))
                        for x in rule.formula)
            body.append("<cfRule%s>%s</cfRule>" % (a, f) if f else "<cfRule%s/>" % a)
        out.append('<conditionalFormatting sqref="%s">%s</conditionalFormatting>' % (cf.sqref, "".join(body)))

    # dataValidations
    dvs = [dv for dv in ws.data_validations if dv._ranges]
    if dvs:
        out.append('<dataValidations count="%d">' % len(dvs))
        for dv in dvs:
            if dv.type and dv.formula1 is None:
                raise ValueError("%s: the %s validation on %s has no formula1" % (ws.title, dv.type, dv.sqref))
            try:
                dv._check()
            except ValueError as e:
                raise ValueError("%s: the validation on %s: %s" % (ws.title, dv.sqref, e))
            a = ""
            if dv.type:
                a += ' type="%s"' % dv.type
            if dv.errorStyle:
                a += ' errorStyle="%s"' % dv.errorStyle
            if dv.imeMode:
                a += ' imeMode="%s"' % _att(dv.imeMode)
            if dv.operator:
                a += ' operator="%s"' % dv.operator
            if dv.allowBlank:
                a += ' allowBlank="1"'
            if dv.showDropDown:
                a += ' showDropDown="1"'
            if dv.showInputMessage or (dv.showInputMessage is None and (dv.prompt or dv.promptTitle)):
                a += ' showInputMessage="1"'
            if dv.showErrorMessage:
                a += ' showErrorMessage="1"'
            for name in ("errorTitle", "error", "promptTitle", "prompt"):
                val = getattr(dv, name)
                if val is not None:
                    a += ' %s="%s"' % (name, _att(val))
            a += ' sqref="%s"' % dv.sqref
            f = ""
            for tag, val in (("formula1", dv.formula1), ("formula2", dv.formula2)):
                if val is not None:
                    text = _dv_formula("%s: the %s of the %s validation on %s" % (ws.title, tag, dv.type, dv.sqref),
                                       val, dv.type == "list" and tag == "formula1", sheets)
                    f += "<%s>%s</%s>" % (tag, _plain(text), tag)
            out.append("<dataValidation%s>%s</dataValidation>" % (a, f) if f else "<dataValidation%s/>" % a)
        out.append("</dataValidations>")

    # hyperlinks
    links = []
    for key in sorted(ws._cells):
        link = ws._cells[key]._hyperlink
        if link is None:
            continue
        where = "%s!%s" % (ws.title, ws._cells[key].coordinate)
        if not link.target and not link.location:
            raise ValueError("%s: a hyperlink needs a target (a URL) or a location in the workbook" % where)
        if link.location:
            _check_location(where, link.location, sheets)
        if link.tooltip and _len16(_s(link.tooltip)) > 255:
            raise ValueError("%s: a hyperlink tooltip longer than 255 characters, which Excel refuses" % where)
        a = ' ref="%s"' % ws._cells[key].coordinate
        if link.target:
            target = _uri(link.target)
            if len(target) > MAX_URL:
                raise ValueError("%s!%s: a hyperlink target longer than %d characters, which Excel refuses"
                                 % (ws.title, ws._cells[key].coordinate, MAX_URL))
            rels.append(('rId%d' % (len(rels) + 1), _REL_LINK, target, True))
            a += ' r:id="%s"' % rels[-1][0]
        if link.location:
            a += ' location="%s"' % _att(link.location)
        if link.tooltip:
            a += ' tooltip="%s"' % _att(link.tooltip)
        if link.display:
            a += ' display="%s"' % _att(link.display)
        links.append("<hyperlink%s/>" % a)
    if len(links) > MAX_LINKS:
        raise ValueError("%s: %d hyperlinks; Excel allows %d on a sheet" % (ws.title, len(links), MAX_LINKS))
    if links:
        out.append("<hyperlinks>%s</hyperlinks>" % "".join(links))

    # print settings
    _check_settings("%s: the print options" % ws.title, ws.print_options, [(k, "bool") for k in (
        "horizontalCentered", "verticalCentered", "headings", "gridLines", "gridLinesSet")])
    po = _attrs(ws.print_options, ("horizontalCentered", "verticalCentered", "headings", "gridLines", "gridLinesSet"))
    if po:
        out.append("<printOptions%s/>" % po)
    out.append("<pageMargins%s/>" % _attrs(ws.page_margins, ("left", "right", "top", "bottom", "header", "footer")))
    ps = _attrs(ws.page_setup, PrintPageSetup._ORDER)
    if ps:
        out.append("<pageSetup%s/>" % ps)
    hf = ws.HeaderFooter
    parts = ""
    for name in ("oddHeader", "oddFooter", "evenHeader", "evenFooter", "firstHeader", "firstFooter"):
        text = str(getattr(hf, name))
        if text:
            if _len16(text) > 255:
                raise ValueError("%s: %s longer than 255 characters, which Excel refuses" % (ws.title, name))
            parts += "<%s>%s</%s>" % (name, _esc(text), name)
    _check_settings("%s: the header and footer" % ws.title, hf, [(k, "bool") for k in (
        "differentOddEven", "differentFirst", "scaleWithDoc", "alignWithMargins")])
    hfa = _attrs(hf, ("differentOddEven", "differentFirst", "scaleWithDoc", "alignWithMargins"))
    if parts or hfa:
        out.append("<headerFooter%s>%s</headerFooter>" % (hfa, parts))
    for breaks in (ws.row_breaks, ws.col_breaks):
        if not len(breaks):
            continue
        by_id = {}
        for b in breaks:
            try:
                breaks._check(b)
            except (TypeError, ValueError) as e:
                raise type(e)("%s: %s" % (ws.title, e))
            by_id[int(b.id)] = b
        if len(by_id) > MAX_BREAKS:
            raise ValueError("%s: more than %d manual page breaks" % (ws.title, MAX_BREAKS))
        items = []
        for i in sorted(by_id):
            b = by_id[i]
            a = ' id="%d"' % i
            if b.min:
                a += ' min="%d"' % b.min
            a += ' max="%d"' % (b.max if b.max is not None else breaks._limit)
            if b.man:
                a += ' man="1"'
            if b.pt:
                a += ' pt="1"'
            items.append("<brk%s/>" % a)
        man = sum(1 for b in by_id.values() if b.man)
        out.append('<%s count="%d" manualBreakCount="%d">%s</%s>' % (breaks._tag, len(items), man, "".join(items),
                                                                      breaks._tag))
    out.append("</worksheet>")
    return "".join(out), rels


def _rels_xml(rels):
    items = []
    for rid, kind, target, external in rels:
        items.append('<Relationship Id="%s" Type="%s" Target="%s"%s/>' % (
            rid, kind, _att_plain(target), ' TargetMode="External"' if external else ""))
    return '%s<Relationships xmlns="%s">%s</Relationships>' % (_XML_HEAD, _NS_PKG_REL, "".join(items))


def _w3c(value):
    if isinstance(value, _dt.datetime):
        if value.tzinfo is not None:
            value = value.astimezone(_dt.timezone.utc).replace(tzinfo=None)
        return value.strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, _dt.date):
        return value.strftime("%Y-%m-%dT00:00:00Z")
    return _plain(value)


def _core_xml(p):
    items = []
    for tag, name in (("dc:title", "title"), ("dc:subject", "subject"), ("dc:creator", "creator"),
                      ("cp:keywords", "keywords"), ("dc:description", "description"),
                      ("cp:lastModifiedBy", "lastModifiedBy"), ("cp:revision", "revision"),
                      ("cp:category", "category"), ("cp:contentStatus", "contentStatus"),
                      ("dc:identifier", "identifier"), ("dc:language", "language"), ("cp:version", "version")):
        v = getattr(p, name)
        if v is not None:
            items.append("<%s>%s</%s>" % (tag, _plain(v), tag))
    for tag, name in (("dcterms:created", "created"), ("dcterms:modified", "modified")):
        v = getattr(p, name)
        if v is not None:
            items.append('<%s xsi:type="dcterms:W3CDTF">%s</%s>' % (tag, _w3c(v), tag))
    if p.lastPrinted is not None:
        items.append("<cp:lastPrinted>%s</cp:lastPrinted>" % _w3c(p.lastPrinted))
    return ('%s<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"'
            ' xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/"'
            ' xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            '%s</cp:coreProperties>' % (_XML_HEAD, "".join(items)))


def _app_xml(wb):
    # LibreOffice lays out a file whose Application starts with "Microsoft" as Excel does (row heights in
    # whole pixels); without it, a row set to 20 points prints half a point taller than Excel shows it.
    # openpyxl and XlsxWriter name the application the same way for the same reason.
    titles = "".join("<vt:lpstr>%s</vt:lpstr>" % _plain(t) for t in wb.sheetnames)
    n = len(wb.sheetnames)
    return ('%s<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"'
            ' xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
            '<Application>Microsoft Excel Compatible / IntrinsicValue</Application>'
            '<DocSecurity>0</DocSecurity><ScaleCrop>false</ScaleCrop>'
            '<HeadingPairs><vt:vector size="2" baseType="variant"><vt:variant><vt:lpstr>Worksheets</vt:lpstr>'
            '</vt:variant><vt:variant><vt:i4>%d</vt:i4></vt:variant></vt:vector></HeadingPairs>'
            '<TitlesOfParts><vt:vector size="%d" baseType="lpstr">%s</vt:vector></TitlesOfParts>'
            '<LinksUpToDate>false</LinksUpToDate><SharedDoc>false</SharedDoc>'
            '<HyperlinksChanged>false</HyperlinksChanged><AppVersion>16.0300</AppVersion></Properties>'
            % (_XML_HEAD, n, n, titles))


def _defined_names_xml(wb):
    seen, items = set(), []
    sheets = {ws.title.lower() for ws in wb._sheets}

    def add(name, text, local=None, hidden=None, comment=None):
        k = (name.lower(), local)
        if k in seen:
            raise ValueError("defined name %r is defined twice in the same scope" % name)
        seen.add(k)
        _no_escape_run("defined name", name)
        a = ' name="%s"' % _att(name)
        if comment:
            a += ' comment="%s"' % _att(comment)
        if local is not None:
            if isinstance(local, bool) or not isinstance(local, numbers.Integral) or not 0 <= local < len(wb._sheets):
                raise ValueError("defined name %r is scoped to sheet %r, but the sheets are numbered 0 to %d"
                                 % (name, local, len(wb._sheets) - 1))
            a += ' localSheetId="%d"' % local
        if hidden:
            a += ' hidden="1"'
        stored = _outside_formula("defined name %r" % name, text, True, sheets)
        items.append("<definedName%s>%s</definedName>" % (a, _plain(stored)))

    for dn in wb.defined_names.values():
        if dn.attr_text is None:
            raise ValueError("defined name %r has no formula" % dn.name)
        add(dn.name, dn.attr_text, dn.localSheetId, dn.hidden, dn.comment)
    for i, ws in enumerate(wb._sheets):
        for dn in ws.defined_names.values():
            if dn.attr_text is None:
                raise ValueError("defined name %r on %s has no formula" % (dn.name, ws.title))
            add(dn.name, dn.attr_text, i, dn.hidden, dn.comment)
        if ws.print_titles:
            add("_xlnm.Print_Titles", ws.print_titles, i)
        if ws.print_area:
            add("_xlnm.Print_Area", ws.print_area, i)
    return "<definedNames>%s</definedNames>" % "".join(items) if items else ""


def _workbook_xml(wb):
    sheets = "".join('<sheet name="%s" sheetId="%d"%s r:id="rId%d"/>' % (
        _att(ws.title), i + 1, "" if ws.sheet_state == "visible" else ' state="%s"' % ws.sheet_state, i + 1)
        for i, ws in enumerate(wb._sheets))
    _check_settings("the workbook's calculation settings", wb.calculation, [
        ("calcId", "uint"), ("calcMode", _CALC_MODES), ("fullCalcOnLoad", "bool"), ("refMode", _REF_MODES),
        ("iterate", "bool"), ("iterateCount", "uint"), ("iterateDelta", "number"), ("fullPrecision", "bool"),
        ("calcCompleted", "bool"), ("calcOnSave", "bool"), ("concurrentCalc", "bool"),
        ("concurrentManualCount", "uint"), ("forceFullCalc", "bool")])
    calc = _attrs(wb.calculation, CalcProperties._ORDER)
    return ('%s<workbook xmlns="%s" xmlns:r="%s"><workbookPr/><bookViews><workbookView activeTab="%d"/></bookViews>'
            '<sheets>%s</sheets>%s<calcPr%s/></workbook>' % (
                _XML_HEAD, _NS_MAIN, _NS_R, wb._active, sheets, _defined_names_xml(wb), calc))


# Excel's Office theme as Excel 2013 to 2022 write it: its colours and its fonts (Calibri Light for
# headings, Calibri for body text). Theme colours and theme fonts resolve against it. The format scheme,
# which only shapes use, is the plainest the schema allows.
_THEME_COLORS = (("dk1", '<a:sysClr val="windowText" lastClr="000000"/>'),
                 ("lt1", '<a:sysClr val="window" lastClr="FFFFFF"/>'), ("dk2", "44546A"), ("lt2", "E7E6E6"),
                 ("accent1", "4472C4"), ("accent2", "ED7D31"), ("accent3", "A5A5A5"), ("accent4", "FFC000"),
                 ("accent5", "5B9BD5"), ("accent6", "70AD47"), ("hlink", "0563C1"), ("folHlink", "954F72"))
_THEME_FILL = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
_THEME_XML = (
    _XML_HEAD + '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Office Theme">'
    '<a:themeElements><a:clrScheme name="Office">'
    + "".join("<a:%s>%s</a:%s>" % (k, v if v.startswith("<") else '<a:srgbClr val="%s"/>' % v, k)
              for k, v in _THEME_COLORS) +
    '</a:clrScheme><a:fontScheme name="Office">'
    '<a:majorFont><a:latin typeface="Calibri Light" panose="020F0302020204030204"/><a:ea typeface=""/>'
    '<a:cs typeface=""/></a:majorFont>'
    '<a:minorFont><a:latin typeface="Calibri" panose="020F0502020204030204"/><a:ea typeface=""/>'
    '<a:cs typeface=""/></a:minorFont></a:fontScheme>'
    '<a:fmtScheme name="Office"><a:fillStyleLst>' + _THEME_FILL * 3 + '</a:fillStyleLst><a:lnStyleLst>'
    + "".join('<a:ln w="%d" cap="flat" cmpd="sng" algn="ctr">%s<a:prstDash val="solid"/><a:miter lim="800000"/>'
              '</a:ln>' % (w, _THEME_FILL) for w in (6350, 12700, 19050)) +
    '</a:lnStyleLst><a:effectStyleLst>' + "<a:effectStyle><a:effectLst/></a:effectStyle>" * 3 +
    '</a:effectStyleLst><a:bgFillStyleLst>' + _THEME_FILL * 3 + '</a:bgFillStyleLst></a:fmtScheme>'
    '</a:themeElements><a:objectDefaults/><a:extraClrSchemeLst/></a:theme>')
_REL_THEME = _NS_R + "/theme"
_CT_THEME = "application/vnd.openxmlformats-officedocument.theme+xml"


def _themed(obj):
    """Whether a style value uses a theme colour or a theme font."""
    if obj is None:
        return False
    if isinstance(obj, Color):
        return obj.theme is not None
    if isinstance(obj, Font):
        return obj.scheme is not None or _themed(obj.color)
    if isinstance(obj, PatternFill):
        return _themed(obj.fgColor) or _themed(obj.bgColor)
    if isinstance(obj, Side):
        return _themed(obj.color)
    if isinstance(obj, Border):
        return any(_themed(getattr(obj, e)) for e in Border._EDGES)
    if isinstance(obj, DifferentialStyle):
        return any(_themed(x) for x in (obj.font, obj.fill, obj.border))
    return False


def _write_workbook(wb):
    if not wb._sheets:
        raise ValueError("a workbook needs at least one sheet")
    if wb.active.sheet_state != "visible":
        raise ValueError("the active sheet %r is hidden; make a visible sheet active" % wb.active.title)
    styles, sst = _StyleTable(wb), _SharedStrings()
    for ws in wb._sheets:                     # every rule's format first, so an explicit dxfId can name any
        for cf in ws.conditional_formatting:
            for rule in cf.rules:
                if rule.dxf is not None:
                    styles.dxf_id(rule.dxf)
    parts = {}
    n = len(wb._sheets)
    sheets = {ws.title.lower() for ws in wb._sheets}
    for i, ws in enumerate(wb._sheets):
        xml, rels = _sheet_xml(ws, styles, sst, i == wb._active, sheets)
        parts["xl/worksheets/sheet%d.xml" % (i + 1)] = xml
        if rels:
            parts["xl/worksheets/_rels/sheet%d.xml.rels" % (i + 1)] = _rels_xml(rels)
    book_rels = [("rId%d" % (i + 1), _REL_SHEET, "worksheets/sheet%d.xml" % (i + 1), False) for i in range(n)]
    book_rels.append(("rId%d" % (n + 1), _REL_STYLES, "styles.xml", False))
    if sst.items:
        book_rels.append(("rId%d" % (n + 2), _REL_SST, "sharedStrings.xml", False))
        parts["xl/sharedStrings.xml"] = sst.xml()
    # A theme part only when something uses the theme, so a workbook of RGB colours is unchanged.
    themed = any(_themed(x) for x in styles.fonts + styles.fills + styles.borders + styles.dxfs) or any(
        _themed(ws.sheet_properties.tabColor) for ws in wb._sheets)
    if themed:
        book_rels.append(("rId%d" % (len(book_rels) + 1), _REL_THEME, "theme/theme1.xml", False))
        parts["xl/theme/theme1.xml"] = _THEME_XML
    parts["xl/styles.xml"] = styles.xml()
    parts["xl/workbook.xml"] = _workbook_xml(wb)
    parts["xl/_rels/workbook.xml.rels"] = _rels_xml(book_rels)
    parts["_rels/.rels"] = _rels_xml([("rId1", _REL_DOC, "xl/workbook.xml", False),
                                      ("rId2", _REL_CORE, "docProps/core.xml", False),
                                      ("rId3", _REL_APP, "docProps/app.xml", False)])
    parts["docProps/core.xml"] = _core_xml(wb.properties)
    parts["docProps/app.xml"] = _app_xml(wb)
    overrides = [("/xl/workbook.xml", _CT_BOOK), ("/xl/styles.xml", _CT_STYLES)]
    overrides += [("/xl/worksheets/sheet%d.xml" % (i + 1), _CT_SHEET) for i in range(n)]
    if sst.items:
        overrides.append(("/xl/sharedStrings.xml", _CT_SST))
    if themed:
        overrides.append(("/xl/theme/theme1.xml", _CT_THEME))
    overrides += [("/docProps/core.xml", _CT_CORE), ("/docProps/app.xml", _CT_APP)]
    parts["[Content_Types].xml"] = ('%s<Types xmlns="%s"><Default Extension="rels" ContentType="%s"/>'
                                    '<Default Extension="xml" ContentType="application/xml"/>%s</Types>' % (
                                        _XML_HEAD, _NS_CT, _CT_RELS, "".join(
                                            '<Override PartName="%s" ContentType="%s"/>' % o for o in overrides)))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ["[Content_Types].xml"] + sorted(p for p in parts if p != "[Content_Types].xml"):
            info = zipfile.ZipInfo(name, date_time=_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0
            z.writestr(info, parts[name].encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    return buf.getvalue()


# ---------------------------------------------------------------- openpyxl import paths

_ALIASES = {
    "openpyxl": dict(Workbook=Workbook, __version__="investmentideas.xlsx"),
    "openpyxl.cell": dict(Cell=Cell),
    "openpyxl.cell.cell": dict(Cell=Cell),
    "openpyxl.styles": dict(Font=Font, PatternFill=PatternFill, Border=Border, Side=Side, Alignment=Alignment,
                            Color=Color, NamedStyle=NamedStyle),
    "openpyxl.styles.alignment": dict(Alignment=Alignment),
    "openpyxl.styles.borders": dict(Border=Border, Side=Side),
    "openpyxl.styles.colors": dict(Color=Color),
    "openpyxl.styles.differential": dict(DifferentialStyle=DifferentialStyle),
    "openpyxl.styles.fills": dict(PatternFill=PatternFill),
    "openpyxl.styles.fonts": dict(Font=Font),
    "openpyxl.styles.named_styles": dict(NamedStyle=NamedStyle),
    "openpyxl.formatting": dict(Rule=Rule),
    "openpyxl.formatting.rule": dict(Rule=Rule, CellIsRule=CellIsRule, FormulaRule=FormulaRule),
    "openpyxl.utils": dict(get_column_letter=get_column_letter, column_index_from_string=column_index_from_string,
                           coordinate_to_tuple=coordinate_to_tuple, range_boundaries=range_boundaries,
                           quote_sheetname=quote_sheetname),
    "openpyxl.utils.cell": dict(get_column_letter=get_column_letter, column_index_from_string=column_index_from_string,
                                coordinate_to_tuple=coordinate_to_tuple, range_boundaries=range_boundaries,
                                quote_sheetname=quote_sheetname),
    "openpyxl.workbook": dict(Workbook=Workbook),
    "openpyxl.workbook.defined_name": dict(DefinedName=DefinedName, DefinedNameDict=DefinedNameDict),
    "openpyxl.worksheet": dict(),
    "openpyxl.worksheet.worksheet": dict(Worksheet=Worksheet),
    "openpyxl.worksheet.datavalidation": dict(DataValidation=DataValidation),
    "openpyxl.worksheet.hyperlink": dict(Hyperlink=Hyperlink),
    "openpyxl.worksheet.page": dict(PageMargins=PageMargins, PrintPageSetup=PrintPageSetup, PrintOptions=PrintOptions),
    "openpyxl.worksheet.pagebreak": dict(Break=Break, RowBreak=RowBreak, ColBreak=ColBreak, PageBreak=PageBreak),
    "openpyxl.worksheet.properties": dict(PageSetupProperties=PageSetupProperties,
                                          WorksheetProperties=WorksheetProperties, Outline=Outline),
    "openpyxl.worksheet.views": dict(SheetView=SheetView, Pane=Pane, Selection=Selection),
    "openpyxl.worksheet.header_footer": dict(HeaderFooter=HeaderFooter),
}


def install_as_openpyxl():
    """Make 'import openpyxl...' load this module's classes for the rest of the process.

    It replaces any real openpyxl already imported, so call it only in a process that
    should write with this module. Reading (load_workbook) is not provided."""
    made = {}
    for name in sorted(_ALIASES, key=lambda n: n.count(".")):
        mod = types.ModuleType(name, "investmentideas.xlsx under the openpyxl name %s" % name)
        mod.__dict__.update(_ALIASES[name])
        mod.__path__ = []
        made[name] = mod
        parent, _, child = name.rpartition(".")
        if parent:
            setattr(made[parent], child, mod)
    sys.modules.update(made)
    return made["openpyxl"]

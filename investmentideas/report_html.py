"""The research report's reading copy: a small Markdown dialect to one self-contained HTML page, and a PDF printer.

The dialect is the Markdown the report is written in:

- headings: "# Title", "## 3. A numbered section", "## Appendix A. Timeline", "### Sub-head";
- paragraphs, **bold**, *italics*, [links](https://...), bullets and numbered lists, pipe tables;
- a block quote for the answer box, introduced by a short bold paragraph such as **The answer**;
- exhibits, each four blocks in this order:

      **Exhibit {key}. A takeaway title**
      *A plain subtitle*
      [[chart:key]]   or [[table:key]], [[exhibit]] (the {key} itself), or a pipe table
      Source: who published the figures, and the model sheet.

  Keys are lower-case letters, digits and underscores. Exhibits are numbered in one series in
  the order they appear; a reference to a key ("Exhibit {key}", "Exhibits {a} and {b}",
  "Exhibits {a} to {c}") becomes the same number. Bodies already numbered ("Exhibit 7.") are kept;
- placeholders on a line of their own: [[tiles]] (the key-figure row), [[contents]] (else the
  contents list goes before the first exhibit or section),
  [[financial-appendix]]; and [[excel]] inline, for the link to the Excel model. Any other
  placeholder inside a line of text, or [[excel]] with no workbook given, is reported.

render_report() takes the body, a dict of exhibits keyed as in the placeholders (SVG from
report_charts, HTML, or a table as {'head', 'rows'}), the key figures, the Excel file name,
the financial appendix tables and an optional source list, and returns the page. Text from
the body is escaped before any tag is added; links are made only for http and https
addresses; the Excel model is linked by its file name, relative to the page, never by a local
path; and the page carries a content security policy that allows no script and no outside
requests other than the linked Google Fonts, so it stays complete when opened offline
(the system serif stands in for Spectral). No reading copy scrolls sideways at any width: the
screen readers' copy of each chart's data sits in a box that clips it, and long words wrap. Tables built from data (exhibit tables given as
{'head', 'rows'}, appendix tables) show their cells as literal text: only a cell wrapped whole
in ** is set in bold. Pipe tables written in the body are Markdown.

A body that breaks the dialect is reported (Report.problems; strict=True raises ReportError):
an exhibit without a source or a body, an exhibit title or key in the wrong form, a chart or
table placeholder outside an exhibit, an unknown placeholder, a reference to an unknown key,
a "{key}" outside an exhibit reference, a table row with more or fewer cells than its head,
unbalanced **, sections out of order, and one chart shown in two exhibits. What a chart had to
change from its spec (an axis widened to show all the data) is in Report.warnings.

Printing: headless Chrome or Chromium, when one is found, prints the page with numbered pages,
a contents list with page numbers, ligatures off (so the PDF's text searches and copies as
typed) and type no smaller than 7 pt. Charts and short tables are never split, and no heading
(a section, appendix or sub-heading) ends a page. That is left to rules Chrome honours as it
prints, never to a page break forced from a predicted layout (a forced break leaves a near-blank
page when Chrome breaks a page a line differently): a heading has break-after:avoid, and a heading
with the short block it introduces is kept on one page as a group of at most KEEP_MAX of a page.
Only a heading the printed PDF shows alone at a page's foot is given a forced break, and that
break is dropped again if the next print shows it left the page before it near blank.
In a real run print_pdf(fonts=True) sets the PDF in Spectral, fetched from the two Google Fonts
hosts and no other; otherwise, or when the fonts cannot load, the PDF is set in the fallback
serif and the print note says so.
Chrome is launched one at a time on a machine (a lock file) and once more if it crashes on its
way out, so prints do not fail when many run at once. A table taller
than half a page may start where it falls and break between rows, with its header row
repeated on each page; it is kept whole on one page where moving it would leave less than a
fifth of a page empty. Before printing, a layout pass measures every block at the printed
width in Chrome and paginates the report. Where an exhibit would not fit at the foot of a
page and would leave a large gap, the exhibit floats in the printed copy: the paragraph or two
after it (never a heading or the next exhibit) fill the space, the exhibit opens the next page
and the text continues below it, as a typeset book places its figures. Failing that, the
charts on the page may be drawn up to a quarter smaller (never so small that their text
prints under 7 pt), or its tables set tighter, so that it fits. A float is kept only if the
whole report then has fewer pages or less empty space. The reading copy is not changed; the
printed copy has the same blocks in the same order. In the PDF the link to the Excel model is
relative to the PDF's folder.

On a phone each chart is drawn a second time on a narrower canvas, so its text stays as large
as on a desktop, and small multiples stack one to a row. A chart that cannot be drawn that narrow
with every label clear of every other label, mark and line (report_charts refuses it) shows its
data table on a phone instead.

A PDF printed from a browser's own print dialog, not print_pdf, carries the Excel link as the
file's full local path: browsers resolve the relative link before they print.

bold_share() measures bold as a share of body words, per section, for the check that holds
it near a tenth.
"""
from __future__ import annotations

import html as _html
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
import zlib

from . import report_charts

SERIF = 'Spectral,"Iowan Old Style",Charter,"Bitstream Charter",Georgia,serif'
SANS = '"SF Pro Display",-apple-system,system-ui,BlinkMacSystemFont,Inter,"Segoe UI",Roboto,Helvetica,Arial,sans-serif'
FONTS_URL = 'https://fonts.googleapis.com/css2?family=Spectral:ital,wght@0,400;0,600;1,400&display=swap'
CSP = ("default-src 'none'; style-src 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
       "img-src data:; base-uri 'none'; form-action 'none'")
LONG_TABLE_ROWS = 15       # tables with more rows may continue on the next page, row by row, without the layout pass
MEDIUM_TABLE_ROWS = 8      # tables of 8 to LONG_TABLE_ROWS rows may flow when moving them whole leaves a page over NEAR_BLANK empty
MIN_PRINT_PT = 7.0         # the smallest type the printed copy may carry
PRINT_COLUMN_PT = 162 / 25.4 * 72
MINI_GAP_PT = 10.0         # gap between small-multiple panels in print
CHART_CAP_MM, TALL_CAP_MM = 58.0, 84.0
PHONE_MIN_PX = 9.0         # the smallest chart text on a phone, in CSS pixels, when a chart cannot be redrawn narrower
EXHIBIT_HEAD_PX = 56.0     # an exhibit's label, title and subtitle above its chart in print, at the least (px)

# Control characters (tab and line ends aside) and the bidirectional controls, which would reverse the figures after a name
# ("Revenue 12.5%" printing as "Revenue%5.21"): removed from the body and from every piece of text the page escapes.
_CONTROL = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200e\u200f\u202a-\u202e\u2066-\u2069]')
_HEADING = re.compile(r'^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$')
_SEPARATOR = re.compile(r'^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$')
_ITEM = re.compile(r'^(\s*)([-*+]|\d{1,9}[.)])[ \t]+(.*)$')
_PLACEHOLDER = re.compile(r'^\[\[([a-z][a-z0-9_-]*(?::[a-z0-9_-]+)?)\]\]$')
_PLACEHOLDER_LIKE = re.compile(r'^\[\[[^\[\]]*\]\]$')
_EXHIBIT = re.compile(r'^\*\*Exhibit (\{[a-z0-9_]+\}|\d+)\.\s+(.+?)\*\*$')
_EXHIBIT_LIKE = re.compile(r'^\*\*Exhibits?\s+(\{[^}\n]*\}|\d+)\s*([.:;,\-–—]?)\s*(.*?)\*\*$')
_SUBTITLE = re.compile(r'^\*(?!\*)(.+?)(?<!\*)\*$', re.S)
_SOURCE = re.compile(r'^Sources?:\s*\S')
_KEYREF = re.compile(r'\{([a-z0-9_]+)\}')
_KEY = r'\{[a-z0-9_]+\}'
_JOIN = r'(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s+(?:to|through)\s+|\s*[-–]\s*)'
_REFGROUP = re.compile(r'\bExhibits?\s+%s(?:%s%s)*' % (_KEY, _JOIN, _KEY))
_REFGROUP_LOOSE = re.compile(r'\bExhibits?\s+\{[^}\n]*\}(?:%s\{[^}\n]*\})*' % _JOIN)
_BOLD = re.compile(r'\*\*(?=\S)(.+?)(?<=\S)\*\*')
_LINK = re.compile(r'\[((?:[^\[\]\n]|\[[^\[\]\n]*\]){1,500})\]\(\s*<?((?:[^()\s<>]|\([^()\s<>]*\)){1,4000})>?'
                   r'(?:\s+(?:"[^"\n]*"|\'[^\'\n]*\'|\([^()\n]*\)))?\s*\)')
_HOLD_OPEN, _HOLD_CLOSE = '', ''
_IMAGE = re.compile(r'!' + _LINK.pattern)
_UNSAFE_HTML = re.compile(r'<\s*(script|iframe|object|embed|link|meta|base|form|style)\b|\son[a-z]+\s*=|javascript:|vbscript:', re.I)
_CLASS_TOKEN = re.compile(r'^[a-z][a-z0-9-]{0,40}$')


class ReportError(ValueError):
    """The body breaks the dialect: an exhibit without a source, a missing chart, a broken number series."""


class Report(str):
    """The page as a string, with what was rendered attached: exhibits, sections, problems, warnings."""

    def __new__(cls, markup, **attrs):
        obj = str.__new__(cls, markup)
        obj.__dict__.update(attrs)
        return obj


# ---------------------------------------------------------------- inline text
def _esc(text):
    """Escaped text on one line (a newline would break the page's one-block-per-line layout; in HTML it reads as a space),
    without control or bidirectional control characters."""
    return _html.escape(_CONTROL.sub('', re.sub(r'\r\n?|\n', ' ', str(text))), quote=True)


def _safe_href(url):
    """The URL when it is an http or https address with a host; None for anything else (mailto, fragments, other schemes)."""
    url = url.strip()
    if re.search(r'[\s<>"\x00-\x1f\x7f]', url):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme.lower() in ('http', 'https') and parts.netloc:
        return url
    return None


def _excel_link(excel):
    """(file name shown, href) for the Excel model: the workbook's file name, relative to the page, or an https address.

    A local path (absolute, or a file: URL) is cut to its file name, so the page and the PDF never carry the folders above it.
    """
    if not excel:
        return None, None
    name = excel if isinstance(excel, str) else excel.get('name')
    href = excel if isinstance(excel, str) else excel.get('href', name)
    name, href = str(name or href or ''), str(href or name or '')

    def local(p):
        if p.lower().startswith('file:'):
            p = urlsplit(p).path
        return re.split(r'[\\/]', p)[-1]
    if _safe_href(href):
        return local(name) if re.search(r'[\\/]', name) else name, href
    scheme = urlsplit(href).scheme if ':' in href else ''
    if scheme and len(scheme) > 1 and scheme.lower() != 'file':
        raise ReportError('the Excel link must be the workbook\'s file name or an http(s) address, not %r' % href)
    href = local(href)
    if not href or href in ('.', '..'):
        raise ReportError('the Excel link needs a file name')
    shown = local(name) or href
    # A file name is a relative URL: '#', '?' and '%' in it are percent-encoded, so the link names this file and no other.
    return shown, re.sub(r'[#?%]', lambda m: '%%%02X' % ord(m.group(0)), href)


class _Inline:
    """Escape, then links, bold and italics; finished fragments are held aside as placeholders."""

    def __init__(self, excel_html=''):
        self.held = []
        self.excel_html = excel_html

    def hold(self, fragment):
        self.held.append(fragment)
        return _HOLD_OPEN + '%d' % (len(self.held) - 1) + _HOLD_CLOSE

    def __call__(self, text):
        text = str(text).replace(_HOLD_OPEN, '').replace(_HOLD_CLOSE, '')
        text = text.replace('[[excel]]', self.hold(self.excel_html) if self.excel_html else '[[excel]]')

        def link(m):
            label, href = m.group(1), _safe_href(m.group(2))
            if not href:
                return self.hold(_esc(m.group(0)))
            return self.hold('<a href="%s">%s</a>' % (_esc(href), self.plain(label)))
        text = _IMAGE.sub(lambda m: self.hold(self.plain(m.group(1))), text)   # the report carries no images: the alt text stands
        text = _LINK.sub(link, text)
        return self.restore(self.plain(text))

    def plain(self, text):
        out = _esc(text)
        out = _BOLD.sub(r'<strong>\1</strong>', out)
        out = re.sub(r'(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])', r'<em>\1</em>', out)
        return out

    def literal(self, text):
        """A data cell: escaped text, bold only when the whole cell is wrapped in **."""
        text = str(text)
        m = re.match(r'^\*\*(?=\S)(.+?)(?<=\S)\*\*$', text.strip())
        if m and '**' not in m.group(1):
            return '<strong>%s</strong>' % _esc(m.group(1))
        return _esc(text)

    def restore(self, text):
        pat = re.compile(_HOLD_OPEN + r'(\d+)' + _HOLD_CLOSE)
        for _ in range(4):
            new = pat.sub(lambda m: self.held[int(m.group(1))], text)
            if new == text:
                break
            text = new
        return text


def _unbalanced(text):
    """True when a run of text has an odd number of ** markers outside link targets."""
    t = _LINK.sub(lambda m: m.group(1), str(text))
    return t.count('**') % 2 == 1


# ---------------------------------------------------------------- blocks
def _cells(line):
    line = line.strip()
    if line.startswith('|'):
        line = line[1:]
    if line.endswith('|') and not line.endswith('\\|'):
        line = line[:-1]
    cells, cur, esc = [], '', False
    for ch in line:
        if esc:
            cur += ch if ch == '|' else '\\' + ch
            esc = False
        elif ch == '\\':
            esc = True
        elif ch == '|':
            cells.append(cur.strip())
            cur = ''
        else:
            cur += ch
    cells.append(cur.strip())
    return cells


def _align(line):
    out = []
    for c in _cells(line):
        out.append('c' if c.startswith(':') and c.endswith(':') else ('r' if c.endswith(':') else ''))
    return out


def parse(markdown):
    """Blocks of the dialect: ('h', level, text), ('p', text), ('quote', blocks), ('table', head, align, rows),
    ('list', ordered, start, items) where items are (text, sub-blocks), ('ph', name).

    Table rows keep the cells written; a row with more or fewer cells than the head is reported when the page is rendered."""
    lines = _CONTROL.sub('', markdown.replace('\r\n', '\n').replace('\r', '\n')).split('\n')
    return _parse_lines(lines)


def _parse_lines(lines):
    out, para, i = [], [], 0

    def flush():
        if para:
            out.append(('p', ' '.join(s.strip() for s in para)))
            para.clear()
    while i < len(lines):
        line, s = lines[i], lines[i].strip()
        if not s:
            flush()
            i += 1
            continue
        m = _HEADING.match(s)
        if m:
            flush()
            out.append(('h', len(m.group(1)), m.group(2)))
            i += 1
            continue
        m = _PLACEHOLDER.match(s)
        if m and not para:
            out.append(('ph', m.group(1)))
            i += 1
            continue
        if s.startswith('|') and i + 1 < len(lines) and _SEPARATOR.match(lines[i + 1]) and '-' in lines[i + 1]:
            flush()
            head, align = _cells(s), _align(lines[i + 1])
            align = (align + [''] * len(head))[:len(head)]
            rows, i = [], i + 2
            while i < len(lines) and lines[i].strip().startswith('|'):
                rows.append(_cells(lines[i]))
                i += 1
            out.append(('table', head, align, rows))
            continue
        if s.startswith('>'):
            flush()
            quoted = []
            while i < len(lines) and lines[i].strip().startswith('>'):
                quoted.append(re.sub(r'^\s*>\s?', '', lines[i]))
                i += 1
            out.append(('quote', _parse_lines(quoted)))
            continue
        m = _ITEM.match(line)
        if m and not para:
            flush()
            i = _parse_list(lines, i, out)
            continue
        para.append(line)
        i += 1
    flush()
    return out


def _parse_list(lines, i, out):
    first = _ITEM.match(lines[i])
    base = len(first.group(1).expandtabs(4))
    ordered = first.group(2)[0].isdigit()
    start = int(re.match(r'\d+', first.group(2)).group(0)) if ordered else 1
    delim = first.group(2)[-1] if ordered else None
    # An item of the other kind, or a numbered item with the other delimiter ("5)" after "1."), starts a new list.
    other = lambda mm: mm.group(2)[0].isdigit() != ordered or (ordered and mm.group(2)[-1] != delim)
    items = []
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            nxt = lines[i + 1] if i + 1 < len(lines) else ''
            m2 = _ITEM.match(nxt)
            same_kind = m2 and (not other(m2) or len(m2.group(1).expandtabs(4)) > base)
            if m2 and same_kind and len(m2.group(1).expandtabs(4)) >= base:
                i += 1
                continue
            break
        m = _ITEM.match(line)
        indent = len(m.group(1).expandtabs(4)) if m else len(line) - len(line.lstrip())
        if m and indent == base and other(m):
            break                      # a bulleted list after a numbered one (or the reverse), or "1)" after "1.", is a new list
        if m and indent == base:
            items.append([m.group(3).strip(), []])
            i += 1
            continue
        if m and indent > base and items:
            sub = []
            i = _parse_list(lines, i, sub)
            items[-1][1].extend(sub)
            continue
        if not m and indent > base and items:
            items[-1][0] += ' ' + line.strip()
            i += 1
            continue
        break
    out.append(('list', ordered, start, [(t, sub) for t, sub in items]))
    return i


def number_exhibits(markdown, problems=None):
    """Number keyed exhibits in one series and resolve every exhibit reference; returns (text, {key: number}).

    A key is resolved in an exhibit title ("**Exhibit {key}.") and in a reference ("Exhibit {key}",
    "Exhibits {a} and {b}", "Exhibits {a}, {b} and {c}", "Exhibits {a} to {c}"); a "{key}" anywhere
    else is left as written (render_body reports it). Unknown keys, keys used for two exhibits,
    keys not in lower case, and a body that mixes numbered and keyed exhibits raise ReportError.

    With ``problems`` (a list) nothing raises: each of those faults is appended to it and the body is numbered as far
    as it can be (a reference to an unknown key is left as written, "Exhibit {key}"). The report stage renders this
    way, so a draft that names an exhibit it never placed is a finding for the writer, never a stopped run.
    """
    def fault(message):
        if problems is None:
            raise ReportError(message)
        problems.append(message)
    bad = sorted(set(k for g in _REFGROUP_LOOSE.findall(markdown) for k in re.findall(r'\{[^}\n]*\}', g) if not re.match(r'^\{[a-z0-9_]+\}$', k)))
    if bad:
        fault('exhibit keys must be lower-case letters, digits and underscores: %s' % ', '.join(bad))
    keys = re.findall(r'^\*\*Exhibit \{([a-z0-9_]+)\}\.', markdown, re.M)
    dup = sorted(set(k for k in keys if keys.count(k) > 1))
    if dup:
        fault('exhibit keys used twice: %s' % ', '.join(dup))
    numbered = [int(n) for n in re.findall(r'^\*\*Exhibit (\d+)\.', markdown, re.M)]
    if keys and numbered:
        fault('the body mixes numbered exhibits with keyed ones; use one form')
    mapping = {}
    for n, k in enumerate(keys, 1):
        mapping.setdefault(k, n)
    unknown = sorted(set(k for g in _REFGROUP.findall(markdown) for k in _KEYREF.findall(g) if k not in mapping))
    if unknown:
        fault('references to unknown exhibit keys: %s' % ', '.join(unknown))
    text = _REFGROUP.sub(lambda m: _KEYREF.sub(lambda k: str(mapping[k.group(1)]) if k.group(1) in mapping else k.group(0), m.group(0)),
                         markdown)
    return text, mapping


def group_exhibits(blocks, problems):
    """Fold each exhibit's title, subtitle, body and source blocks into one ('exhibit', ...) block."""
    out, i = [], 0
    while i < len(blocks):
        b = blocks[i]
        m = _EXHIBIT.match(b[1]) if b[0] == 'p' else None
        if not m:
            if b[0] == 'p':
                like = _EXHIBIT_LIKE.match(b[1])
                if like and (not re.match(r'^(\{[a-z0-9_]+\}|\d+)$', like.group(1)) or like.group(2) not in ('.', '')
                             or (like.group(2) == '.' and not like.group(3).strip())):
                    problems.append('"%s" looks like an exhibit title but is not in the form **Exhibit {key}. Title** '
                                    '(a lower-case key, a full stop, then the title)' % b[1][:80])
            out.append(b)
            i += 1
            continue
        num, title = m.group(1), m.group(2)
        j, sub, body, src = i + 1, None, None, None
        if j < len(blocks) and blocks[j][0] == 'p' and _SUBTITLE.match(blocks[j][1]) and not _EXHIBIT.match(blocks[j][1]):
            sub = _SUBTITLE.match(blocks[j][1]).group(1)
            j += 1
        if j < len(blocks) and (blocks[j][0] == 'table' or (blocks[j][0] == 'ph' and re.match(r'^(chart|table):|^exhibit$', blocks[j][1]))):
            body = blocks[j]
            j += 1
        if j < len(blocks) and blocks[j][0] == 'p' and _SOURCE.match(blocks[j][1]):
            src = blocks[j][1]
            j += 1
        if body is None:
            problems.append('Exhibit %s ("%s") has no chart, table or placeholder' % (num, title))
        if src is None:
            problems.append('Exhibit %s ("%s") has no Source: line' % (num, title))
        out.append(('exhibit', num, title, sub, body, src))
        i = j
    return out


# ---------------------------------------------------------------- tables
def table_html(head, rows, spec=None, inline=None):
    """A white table with hairline rules.

    Cells are literal text: only a cell wrapped whole in ** ("**Total**") is set in bold, so text
    taken from a filing can never become a link or markup. spec: markdown (True reads every
    cell as Markdown: links, bold, italics; for tables written in the body), align (list of
    '', 'r', 'c'; default: first column left, the rest right), bold_rows (row indices set in
    bold), cls (extra classes on the wrapper: lower-case words). A row with more cells than the
    head widens the table (the extra cells are kept, under empty heads); a shorter row is padded.
    """
    spec = dict(spec or {})
    inline = inline or _Inline()
    cell = inline if spec.get('markdown') else inline.literal
    rows = [list(r) for r in rows]
    n = max([len(head)] + [len(r) for r in rows])
    head = list(head) + [''] * (n - len(head))
    align = list(spec.get('align') or ([''] + ['r'] * (n - 1)))
    for a in align:
        if a not in ('', 'r', 'c', 'l'):
            raise ReportError('table alignment must be "", "l", "r" or "c", not %r' % (a,))
    align = [('' if a == 'l' else a) for a in align]
    align = (align + ['r'] * n)[:n]
    bold = set(spec.get('bold_rows') or [])
    extra = ''
    if spec.get('cls'):
        toks = str(spec['cls']).split()
        if not all(_CLASS_TOKEN.match(t) for t in toks):
            raise ReportError('table classes must be lower-case words: %r' % spec['cls'])
        extra = ' ' + ' '.join(toks)
    out = ['<div class="table%s"><table><thead><tr>' % extra]
    out += ['<th%s>%s</th>' % ((' class="%s"' % a) if a else '', cell(str(c))) for c, a in zip(head, align)]
    out.append('</tr></thead><tbody>')
    for k, r in enumerate(rows):
        cells = []
        for c, a in zip(r + [''] * (n - len(r)), align):
            text = '' if c is None else str(c)
            h = cell(text)
            if k in bold and text and not h.startswith('<strong>'):
                h = '<strong>%s</strong>' % h
            cells.append('<td%s>%s</td>' % ((' class="%s"' % a) if a else '', h))
        out.append('<tr>' + ''.join(cells) + '</tr>')
    out.append('</tbody></table></div>')
    return ''.join(out)


def _md_table(head, align, rows, inline):
    """A pipe table from the body, aligned as its separator row says (|---:| right, |:---:| centre); its cells are Markdown."""
    return table_html(head, rows, {'align': list(align), 'markdown': True}, inline)


def _ragged(head, rows, where, problems):
    for k, r in enumerate(rows, 1):
        if len(r) != len(head):
            problems.append('%s: row %d has %d cells under %d column heads ("%s")' % (where, k, len(r), len(head), ' | '.join(str(c) for c in r)[:60]))


# ---------------------------------------------------------------- rendering
def _slug(text, used):
    base = re.sub(r'[^a-z0-9]+', '-', re.sub(r'<[^>]+>', '', text).lower()).strip('-')[:60] or 'section'
    if re.match(r'^exhibit-\d+$', base):
        base += '-section'                 # "exhibit-N" is the id of exhibit N
    slug, n = base, 2
    while slug in used:
        slug, n = '%s-%d' % (base, n), n + 1
    used.add(slug)
    return slug


def _plain(md_text):
    return _LINK.sub(lambda m: m.group(1), md_text).replace('**', '').replace('*', '')


def tiles_html(tiles):
    """Key-figure tiles: [(value, label, note)] or [{'value', 'label', 'note'}]."""
    cells = []
    for t in tiles or []:
        if isinstance(t, dict):
            t = (t.get('value', ''), t.get('label', ''), t.get('note', ''))
        cells.append('<div class="tile"><div class="tv">%s</div><div class="tl">%s</div><div class="ts">%s</div></div>' % tuple(_esc(x) for x in (list(t) + ['', '', ''])[:3]))
    # Up to six tiles share one row (v0.10: the key figures on page 1); more wrap to a second.
    n = min(len(cells), 6)
    return ('<div class="tiles%s" style="--tiles:%d">%s</div>' % (' many' if n >= 5 else '', n, ''.join(cells))) if cells else ''


def _print_fit(chart):
    """How a full-width chart must print for its smallest text to be at least MIN_PRINT_PT: (CSS for the figure, the least
    svg height in px the layout pass may shrink it to, the smallest text in pt as it prints at the column's width)."""
    w, h, m = float(chart.width or 640), float(chart.height or 1), float(chart.__dict__.get('min_font') or 11)
    s_min = MIN_PRINT_PT / m                # pt for each canvas unit
    s_w = PRINT_COLUMN_PT / w
    tall = h / w >= 0.5
    cap = (TALL_CAP_MM if tall else CHART_CAP_MM) / 25.4 * 72
    style = ''
    if min(s_w, cap / h) < s_min <= s_w:
        style = '--pmin:%.1fmm' % (h * s_min / 72 * 25.4 + 0.2)
    return style, h * min(s_min, s_w) * 96 / 72, m * s_w


_HTML_TAGS = frozenset('div span p br strong em b i u small sup sub a table thead tbody tfoot tr th td caption colgroup col ul ol li '
                       'svg g path rect line polyline polygon circle ellipse text tspan title desc defs clippath lineargradient '
                       'radialgradient stop marker'.split())
_HTML_VOID = frozenset(('br', 'col'))
_HTML_ATTRS = frozenset('class id title role lang dir colspan rowspan scope headers align valign width height style xmlns viewbox '
                        'preserveaspectratio x y x1 y1 x2 y2 cx cy r rx ry d points dx dy transform fill stroke stroke-width '
                        'stroke-dasharray stroke-linecap stroke-linejoin stroke-opacity fill-opacity opacity fill-rule clip-rule '
                        'clip-path text-anchor dominant-baseline font-size font-weight font-family font-style letter-spacing offset '
                        'stop-color stop-opacity gradientunits gradienttransform markerwidth markerheight refx refy orient '
                        'markerunits vector-effect shape-rendering focusable href xlink:href'.split())
_STYLE_BAD = re.compile(r'url\s*\((?!\s*["\']?#)|expression|@import|behavior|binding|javascript|vbscript|\\', re.I)


def _clean_html(markup, label='an exhibit'):
    """An HTML exhibit rebuilt from what the standard parser reads in it, so the page carries only markup this module
    checked: tags and attributes from an allowlist (tables, text, plain SVG), http(s) links, url() only to a #fragment,
    no comments or declarations. Raises ReportError on anything else."""
    from html.parser import HTMLParser
    out = []

    def bad(what):
        raise ReportError('%s: an HTML exhibit may not carry %s' % (label, what))

    def attrs(tag, items):
        kept = []
        for name, value in items:
            name, value = name.lower(), '' if value is None else value
            if not (name in _HTML_ATTRS or re.match(r'^(aria|data)-[a-z0-9-]{1,40}$', name)):
                bad('the attribute %r' % name)
            if name in ('href', 'xlink:href'):
                if tag == 'a' and name == 'href':
                    if not _safe_href(value):
                        bad('a link to %r (only http and https)' % value[:60])
                elif not re.match(r'^#[A-Za-z][\w.-]*$', value):
                    bad('a reference to %r (only #fragments)' % value[:60])
            if (name in ('style', 'fill', 'stroke', 'clip-path') and _STYLE_BAD.search(value)) or re.search(r'(?:java|vb)script\s*:', value, re.I):
                bad('%r in the attribute %s' % (value[:60], name))
            if name == 'style' and re.search(r'position\s*:\s*(?:fixed|sticky|absolute)', value, re.I):
                bad('a fixed, sticky or absolute position (%r), which can cover the page' % value[:60])
            kept.append(' %s="%s"' % (name, _html.escape(value, quote=True)))
        return ''.join(kept)

    class Clean(HTMLParser):
        def handle_starttag(self, tag, items):
            if tag not in _HTML_TAGS:
                bad('the tag <%s>' % tag)
            out.append('<%s%s>' % (tag, attrs(tag, items)))

        def handle_startendtag(self, tag, items):
            if tag not in _HTML_TAGS:
                bad('the tag <%s>' % tag)
            out.append('<%s%s%s>' % (tag, attrs(tag, items), '' if tag in _HTML_VOID else '/'))

        def handle_endtag(self, tag):
            if tag not in _HTML_TAGS:
                bad('the tag </%s>' % tag)
            if tag not in _HTML_VOID:
                out.append('</%s>' % tag)

        def handle_data(self, data):
            out.append(_esc(data))

        def handle_comment(self, data):
            pass

        def handle_decl(self, decl):
            bad('a declaration')

        def unknown_decl(self, data):
            bad('a declaration')

        def handle_pi(self, data):
            bad('a processing instruction')
    parser = Clean(convert_charrefs=True)
    parser.feed(markup)
    parser.close()
    return ''.join(out)


def _exhibit_inner(value, inline, ctx=None):
    """HTML for an exhibit's body, its class ('chart' or 'tbl'), whether it is tall, the row count and figure attributes."""
    ctx = ctx if ctx is not None else {'ids': {}, 'warnings': [], 'problems': [], 'label': 'an exhibit'}
    attrs = {}
    if isinstance(value, report_charts.Chart):
        for note in value.__dict__.get('notes') or []:
            ctx['warnings'].append('%s: %s' % (ctx['label'], note))
        if value.kind == 'svg':
            def unique(chart):
                svg, uid = str(chart), chart.__dict__.get('uid') or ''
                n = ctx['ids'].get(uid, 0)
                ctx['ids'][uid] = n + 1
                if n and uid:
                    svg = svg.replace(uid + '-', '%s-%d-' % (uid, n + 1))
                    uid = '%s-%d' % (uid, n + 1)
                return svg, uid
            svg, uid = unique(value)
            tall = value.height / max(value.width, 1.0) >= 0.5
            style, minh, pt = _print_fit(value)
            if pt < MIN_PRINT_PT - 0.05:
                ctx['problems'].append('%s: the chart is %s units wide, so its smallest text would print at %.1f pt (under %g pt); draw it narrower'
                                       % (ctx['label'], report_charts._n(float(value.width)), pt, MIN_PRINT_PT))
            if minh + EXHIBIT_HEAD_PX > _page_size()[1]:
                ctx['problems'].append('%s: the chart is %s units tall, so with its text at %g pt or more it prints %.0f mm tall, more than a page '
                                       'holds with its title; charts are never split across pages, so split it in two or show its table'
                                       % (ctx['label'], report_charts._n(float(value.height)), MIN_PRINT_PT, minh / PX_PER_MM))
            phone, refused = None, False
            if value.__dict__.get('_redraw') and value.width > report_charts.PHONE_WIDTH + 1:
                try:
                    phone = value.redraw(width=report_charts.PHONE_WIDTH)
                except report_charts.ChartError:
                    phone, refused = None, True
            if phone is not None:
                body = svg.replace('<svg ', '<svg class="dk" ', 1) + unique(phone)[0].replace('<svg ', '<svg class="ph" ', 1)
            elif refused:
                # The chart cannot be drawn at phone width with every label clear: a phone shows its table instead.
                body = svg.replace('<svg ', '<svg class="dk" ', 1) + '<div class="ph-tbl table" aria-hidden="true">%s</div>' % report_charts.data_table_html(
                    value.__dict__.get('title', ''), value.__dict__.get('columns', []), value.__dict__.get('rows', []), cls='')
            else:
                body = svg
                w, m = float(value.width), float(value.__dict__.get('min_font') or 11)
                attrs['phw'] = '%dpx' % int(round(w * PHONE_MIN_PX / m))
            if style:
                attrs['style'] = style
            attrs['minh'] = '%.1f' % minh
            body = re.sub(r'\r\n?|\n', ' ', body + value.data_table(table_id=uid + '-data'))   # one block per line, for the layout pass
            return body, 'chart', tall, 0, attrs
        if value.__dict__.get('chart') == 'small-multiples':
            markup = str(value)
            cols, pw, m = value.__dict__.get('columns_n', 3), float(value.__dict__.get('panel_width') or 240), float(value.__dict__.get('min_font') or 12)
            pc = cols
            while pc > 1 and m * ((PRINT_COLUMN_PT - (pc - 1) * MINI_GAP_PT) / pc) / pw < MIN_PRINT_PT - 0.05:
                pc -= 1
            if pc != cols:
                markup = markup.replace('style="--mini-cols:%d"' % cols, 'style="--mini-cols:%d;--mini-cols-print:%d"' % (cols, pc), 1)
            return re.sub(r'\r\n?|\n', ' ', markup + value.data_table()), 'chart', True, 0, attrs
        return re.sub(r'\r\n?|\n', ' ', str(value)), 'tbl', False, len(value.rows), attrs
    if isinstance(value, dict) and 'rows' in value:
        spec = dict(value)
        return table_html(value.get('head', []), value['rows'], spec, inline), 'tbl', False, len(value['rows']), attrs
    if isinstance(value, (list, tuple)) and value and isinstance(value[0], (list, tuple)):
        return table_html(value[0], value[1:], None, inline), 'tbl', False, len(value) - 1, attrs
    s = str(value).replace('\n', ' ')
    if _UNSAFE_HTML.search(s):
        raise ReportError('%s: an HTML exhibit may not carry scripts, event handlers, frames, styles or javascript: links' % ctx['label'])
    s = _clean_html(s, ctx['label'])
    used = ctx.get('used')
    for hid in re.findall(r'\sid="([^"]*)"', s):
        if used is not None and (hid in used or re.match(r'^exhibit-\d+$', hid)):
            ctx['problems'].append('%s: the id "%s" in an HTML exhibit is already the id of a heading or an exhibit on the page' % (ctx['label'], hid[:40]))
        elif used is not None:
            used.add(hid)
    if s.lstrip().startswith('<svg'):
        return s, 'chart', False, 0, attrs
    return s, 'tbl', False, s.count('<tr') - 1, attrs


def _bold_marker_off(cell):
    """An appendix row's first cell without the ** that marks the row bold ("**Revenue**" or "**Revenue"); any other
    asterisk ("Adjusted EBITDA*") is part of the text."""
    if not isinstance(cell, str) or not cell.startswith('**'):
        return cell
    inner = cell[2:]
    return inner[:-2] if inner.endswith('**') and len(inner) > 2 else inner


def appendix_html(appendix, inline=None, heading_id=None):
    """The financial appendix: {'title', 'intro', 'tables': [{'title', 'head', 'rows', 'source', 'bold_rows', 'cls', 'align'}], 'note'}.

    cls is 'wide' (the default: small type for many columns) or 'narrow' (a two- or three-column table).
    Cells are literal text (a first cell starting with ** marks a bold row). heading_id: the id of its heading (render_body
    gives one no other element of the page has).
    """
    inline = inline or _Inline()
    if not appendix:
        return ''
    title = appendix.get('title', 'Financial appendix')
    out = ['<h2 id="%s" class="plain">%s</h2>' % (_esc(heading_id or _slug(title, set())), _esc(title))]  # one block per line, for the layout pass
    if appendix.get('intro'):
        out.append('<p>%s</p>' % inline(appendix['intro']))
    for t in appendix.get('tables', []):
        rows = t.get('rows', [])
        toks = (t.get('cls') or 'wide').split()
        if not all(_CLASS_TOKEN.match(c) for c in toks):
            raise ReportError('appendix table classes must be lower-case words: %r' % t.get('cls'))
        cls = ['exhibit', 'tbl', 'appx'] + toks
        if len(rows) > LONG_TABLE_ROWS and 'long' not in cls:
            cls.append('long')
        bold = set(t.get('bold_rows') or [i for i, r in enumerate(rows) if r and isinstance(r[0], str) and r[0].startswith('**')])
        body = table_html(t.get('head', []), [[_bold_marker_off(c) if i == 0 else c for i, c in enumerate(r)] for r in rows],
                          {'bold_rows': bold, 'align': t.get('align')}, inline)
        out.append('<figure class="%s"><p class="ex-title">%s</p>%s%s</figure>' % (
            ' '.join(cls), _esc(t.get('title', '')), body, ('<p class="ex-src">%s</p>' % inline(t['source'])) if t.get('source') else ''))
    if appendix.get('note'):
        out.append('<p class="ex-src">%s</p>' % inline(appendix['note']))
    return '\n'.join(out)


def _quote_url(url):
    """A URL with spaces and other characters a link cannot carry percent-encoded (an address someone typed with a space)."""
    from urllib.parse import quote
    return quote(str(url).strip(), safe=":/?#[]@!$&'()*+,;=%~-._")


def _sources_blocks(sources, inline):
    """The Sources list as HTML blocks (one a line), from [{'group', 'items': [{'text', 'url', 'note'}]}] or a flat list of items
    or Markdown strings. Titles and notes are inline text only (a newline is a space, ** and * still mark bold and italics), so
    nothing in them can add a heading, an exhibit or a list; a URL that is not http(s) prints as text, without a link."""
    groups = sources if sources and isinstance(sources[0], dict) and 'items' in sources[0] else [{'group': '', 'items': sources}]
    out = []
    one_line = lambda t: ' '.join(str(t).split())
    for g in groups:
        if g.get('group'):
            out.append('<p><strong>%s</strong></p>' % inline.plain(one_line(g['group'])))
        items = []
        for it in g.get('items') or []:
            if isinstance(it, str):
                items.append(inline(one_line(it)))
                continue
            text, note = inline.plain(one_line(it.get('text', ''))), (', ' + inline.plain(one_line(it['note']))) if it.get('note') else ''
            href = _safe_href(_quote_url(it['url'])) if it.get('url') else None
            if href:
                items.append('<a href="%s">%s</a>%s' % (_esc(href), text, note))
            else:
                items.append('%s%s%s' % (text, (' (%s)' % _esc(it['url'])) if it.get('url') else '', note))
        if items:
            out.append('<ul>%s</ul>' % ''.join('<li>%s</li>' % t for t in items))
    return out


def _sources_md(sources):
    """A Sources section from [{'group', 'items': [{'text', 'url'}]}] or a flat list of items or Markdown strings."""
    if isinstance(sources, str):
        return sources
    lines = ['## Sources', '']
    groups = sources if sources and isinstance(sources[0], dict) and 'items' in sources[0] else [{'group': '', 'items': sources}]
    for g in groups:
        if g.get('group'):
            lines += ['**%s**' % g['group'], '']
        for it in g['items']:
            if isinstance(it, str):
                lines.append('- ' + it)
            elif it.get('url'):
                lines.append('- [%s](%s)%s' % (it['text'], it['url'], (', ' + it['note']) if it.get('note') else ''))
            else:
                lines.append('- %s%s' % (it['text'], (', ' + it['note']) if it.get('note') else ''))
        lines.append('')
    return '\n'.join(lines)


def _figure_attrs(attrs):
    out = ''
    style = attrs.get('style', '')
    if attrs.get('phw'):
        style = (style + ';' if style else '') + '--phw:%s' % attrs['phw']
    if style:
        out += ' style="%s"' % _esc(style)
    if attrs.get('minh'):
        out += ' data-minh="%s"' % _esc(attrs['minh'])
    return out


def render_body(markdown, exhibits=None, *, tiles=None, excel=None, appendix=None, contents=True, strict=True, sources=None):
    """The report as an HTML fragment, with the exhibits it rendered, any problems found and any warnings.
    sources: the list render_report takes, drawn where the body has [[sources-list]]."""
    exhibits = dict(exhibits or {})
    problems, warnings = [], []
    text, mapping = number_exhibits(markdown, None if strict else problems)
    blocks = group_exhibits(parse(text), problems)
    excel_name, excel_href = _excel_link(excel)
    excel_html = ('<a href="%s">%s</a>' % (_esc(excel_href), _esc(excel_name))) if excel else ''
    inline = _Inline(excel_html)
    used = set()
    out, rendered, sections = [], [], []
    seen_h1, meta_done, numbers = False, False, []
    ctx = {'ids': {}, 'warnings': warnings, 'problems': problems, 'label': '', 'used': used}
    shown = {}
    leftover = re.compile(r'\{(%s)\}' % '|'.join(re.escape(k) for k in mapping)) if mapping else None

    def check(t, where):
        if _unbalanced(t):
            problems.append('unbalanced ** in %s: "%s"' % (where, t[:70]))
        if not _PLACEHOLDER_LIKE.match(t.strip()):
            for name in re.findall(r'\[\[([^\[\]\n]{0,60})\]\]', t):
                if name != 'excel':
                    problems.append('[[%s]] in %s prints as typed: a placeholder other than [[excel]] stands on a line of its own' % (name, where))
                elif not excel:
                    problems.append('[[excel]] in %s, but no Excel model was given' % where)
        if leftover and leftover.search(t):
            problems.append('"{%s}" in %s is not an exhibit reference (write "Exhibit {%s}")' % (leftover.search(t).group(1), where, leftover.search(t).group(1)))

    def check_blocks(bs, where):
        for b in bs:
            if b[0] == 'p':
                check(b[1], where)
            elif b[0] == 'list':
                for t, sub in b[3]:
                    check(t, where)
                    check_blocks(sub, where)
            elif b[0] == 'quote':
                check_blocks(b[1], where)
            elif b[0] == 'table':
                _ragged(b[1], b[3], 'a table in %s' % where, problems)
    # The contents list goes where [[contents]] stands, else before the first exhibit or numbered section.
    toc_done = not contents or any(b[0] == 'ph' and b[1] == 'contents' for b in blocks)
    key_by_num = {v: k for k, v in mapping.items()}
    sec_numbers, after_numbered_plain = [], []
    for idx, b in enumerate(blocks):
        kind = b[0]
        nxt = blocks[idx + 1] if idx + 1 < len(blocks) else None
        if kind == 'h':
            level, raw = b[1], b[2]
            check(raw, 'a heading')
            if level == 2 and not toc_done:
                out.append('[[contents]]')
                toc_done = True
            sid = _slug(_plain(raw), used)
            if level == 2:
                m = re.match(r'^(\d+)\.\s+(.*)$', raw)
                a = re.match(r'^(Appendix [A-Z])\.\s+(.*)$', raw)
                if m:
                    out.append('<h2 id="%s"><span class="num">%s</span>%s</h2>' % (sid, m.group(1), inline(m.group(2))))
                    sections.append((sid, m.group(1), _plain(m.group(2))))
                    sec_numbers.append(int(m.group(1)))
                    if after_numbered_plain:
                        problems.append('the section "%s" has no number but stands between numbered sections' % after_numbered_plain[0])
                        after_numbered_plain.clear()
                elif a:
                    out.append('<h2 id="%s" class="app"><span class="applab">%s</span>%s</h2>' % (sid, a.group(1), inline(a.group(2))))
                    sections.append((sid, a.group(1), _plain(a.group(2))))
                else:
                    out.append('<h2 id="%s" class="plain">%s</h2>' % (sid, inline(raw)))
                    sections.append((sid, '', _plain(raw)))
                    if sec_numbers:
                        after_numbered_plain.append(_plain(raw))
            else:
                out.append('<h%d id="%s">%s</h%d>' % (level, sid, inline(raw), level))
            seen_h1 = seen_h1 or level == 1
            continue
        if kind == 'p':
            t = b[1]
            check(t, 'a paragraph')
            if _PLACEHOLDER_LIKE.match(t.strip()):
                problems.append('unknown placeholder %s (placeholders are lower case: [[chart:key]], [[tiles]], ...)' % t.strip())
            if seen_h1 and not meta_done and _SUBTITLE.match(t):
                out.append('<p class="meta">%s</p>' % inline(_SUBTITLE.match(t).group(1)))
                meta_done = True
                continue
            meta_done = True
            lab = re.match(r'^\*\*([^*]{1,60})\*\*$', t)
            if lab and nxt and nxt[0] == 'quote' and len(lab.group(1).split()) <= 6:
                out.append('<p class="label">%s</p>' % inline(lab.group(1)))
                continue
            out.append('<p>%s</p>' % inline(t))
            continue
        if kind == 'quote':
            check_blocks(b[1], 'the answer box')
            out.append('<blockquote>%s</blockquote>' % _blocks_simple(b[1], inline))
            continue
        if kind == 'list':
            check_blocks([b], 'a list')
            out.append(_list_html(b, inline))
            continue
        if kind == 'table':
            _ragged(b[1], b[3], 'a table outside an exhibit', problems)
            out.append(_md_table(b[1], b[2], b[3], inline))
            continue
        if kind == 'ph':
            name = b[1]
            if name == 'tiles':
                out.append(tiles_html(tiles) if tiles else '')
                if not tiles:
                    problems.append('[[tiles]] is in the body but no key figures were given')
            elif name == 'contents':
                out.append('[[contents]]')
                toc_done = True
            elif name == 'sources-list' and sources:
                out.extend(_sources_blocks(sources, inline))
            elif name == 'financial-appendix':
                if appendix:
                    title = appendix.get('title', 'Financial appendix')
                    aid = _slug(title, used)
                    out.append(appendix_html(appendix, inline, heading_id=aid))
                    sections.append((aid, '', title))
                else:
                    out.append('')
                if not appendix:
                    problems.append('[[financial-appendix]] is in the body but no appendix was given')
            elif name in exhibits or name.split(':', 1)[-1] in exhibits:
                problems.append('[[%s]] stands outside an exhibit: give it an "**Exhibit {key}. Title**" line above and a "Source:" line below' % name)
                ctx['label'] = '[[%s]]' % name
                inner, cls, tall, nrows, attrs = _exhibit_inner(exhibits.get(name, exhibits.get(name.split(':', 1)[-1])), inline, ctx)
                out.append('<div class="loose %s"%s>%s</div>' % (cls, _figure_attrs(attrs), inner))
            else:
                problems.append('unknown placeholder [[%s]]' % name)
            continue
        if kind == 'exhibit':
            if not toc_done:
                out.append('[[contents]]')
                toc_done = True
            _, num, title, sub, body, src = b
            for t, where in ((title, 'an exhibit title'), (sub or '', 'an exhibit subtitle'), (src or '', 'a source line')):
                check(t, where)
            n = int(num) if num.isdigit() else None
            numbers.append(n)
            key = None
            ctx['label'] = 'Exhibit %s' % num
            attrs = {}
            if body is None:
                inner, cls, tall, nrows = '<p class="missing">Exhibit missing</p>', 'tbl', False, 0
            elif body[0] == 'table':
                _ragged(body[1], body[3], 'Exhibit %s' % num, problems)
                inner, cls, tall, nrows = _md_table(body[1], body[2], body[3], inline), 'tbl', False, len(body[3])
            else:
                key = body[1].split(':', 1)[1] if ':' in body[1] else (key_by_num.get(n) or (num.strip('{}') if not num.isdigit() else None))
                value = exhibits.get(body[1], exhibits.get(key)) if ':' in body[1] else exhibits.get(key)
                if value is not None:
                    if isinstance(value, report_charts.Chart) and id(value) in shown:
                        problems.append('Exhibit %s shows the same chart as Exhibit %s' % (num, shown[id(value)]))
                    shown.setdefault(id(value), num)
                    inner, cls, tall, nrows, attrs = _exhibit_inner(value, inline, ctx)
                else:
                    problems.append('Exhibit %s ("%s"): nothing was given for [[%s]]' % (num, title, body[1]))
                    inner, cls, tall, nrows = '<p class="missing">Missing: %s</p>' % _esc(body[1]), 'tbl', False, 0
            classes = ['exhibit', cls] + (['tall'] if tall else []) + (['long'] if nrows > LONG_TABLE_ROWS else []) + (['wide-chart'] if attrs.get('phw') else [])
            eid = 'exhibit-%s' % num
            out.append('<figure class="%s" id="%s"%s><p class="ex-num">Exhibit %s</p><p class="ex-title">%s</p>%s%s%s</figure>' % (
                ' '.join(classes), eid, _figure_attrs(attrs), num, inline(title), ('<p class="ex-sub">%s</p>' % inline(sub)) if sub else '', inner,
                ('<p class="ex-src">%s</p>' % inline(src)) if src else ''))
            rendered.append({'number': n, 'key': key, 'title': _plain(title), 'subtitle': _plain(sub) if sub else None,
                             'source': _plain(src) if src else None, 'kind': cls, 'id': eid})
            continue
    if numbers and all(n is not None for n in numbers) and numbers != list(range(1, len(numbers) + 1)):
        problems.append('exhibit numbers are not one series 1 to %d in order: %s' % (len(numbers), numbers))
    if sec_numbers and sec_numbers != list(range(1, len(sec_numbers) + 1)):
        problems.append('sections are not numbered 1 to %d in order: %s' % (len(sec_numbers), sec_numbers))
    html_out = '\n'.join(out)
    toc = _toc_html(sections) if contents and len(sections) >= 3 else ''
    html_out = html_out.replace('[[contents]]', toc, 1).replace('[[contents]]', '')
    if strict and problems:
        raise ReportError('; '.join(problems))
    return html_out, {'exhibits': rendered, 'sections': sections, 'problems': problems, 'mapping': mapping, 'warnings': warnings}


def _toc_html(sections):
    items = []
    for sid, num, text in sections:
        if not num.isdigit():
            num, text = '', ('%s: %s' % (num, text)) if num else text   # "Appendix A: Timeline", "Sources"
        items.append('<li><a href="#%s"><span class="tn">%s</span>%s</a></li>' % (sid, _esc(num), _esc(text)))
    return '<nav class="toc" aria-label="Contents"><p class="label">Contents</p><ol>%s</ol></nav>' % ''.join(items)


def _blocks_simple(blocks, inline):
    out = []
    for b in blocks:
        if b[0] == 'p':
            out.append('<p>%s</p>' % inline(b[1]))
        elif b[0] == 'list':
            out.append(_list_html(b, inline))
        elif b[0] == 'table':
            out.append(_md_table(b[1], b[2], b[3], inline))
        elif b[0] == 'quote':
            out.append('<blockquote>%s</blockquote>' % _blocks_simple(b[1], inline))
        elif b[0] == 'h':
            out.append('<p><strong>%s</strong></p>' % inline(b[2]))
    return ''.join(out)


def _list_html(b, inline):
    _, ordered, start, items = b
    tag = 'ol' if ordered else 'ul'
    attr = (' start="%d"' % start) if ordered and start != 1 else ''
    lis = []
    for text, sub in items:
        lis.append('<li>%s%s</li>' % (inline(text), _blocks_simple(sub, inline) if sub else ''))
    return '<%s%s>%s</%s>' % (tag, attr, ''.join(lis), tag)


CSS = """
:root{--ink:#363737;--muted:#6b6c6c;--rule:#e6e6e6;--head:#6b6c6c;--tint:#f5f7fa;--blue:#2a78d6}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:#fff;color:var(--ink);font:18.4px/1.6 SERIF}
main{max-width:700px;margin:0 auto;padding:44px 20px 80px}
h1,h2,h3,.label,.meta,.mast,.exhibit,.tiles,.toc,footer,.loose{font-family:SANS}
.mast{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;font-size:11.5px;line-height:1.5;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--muted);padding-bottom:10px;border-bottom:1px solid var(--rule);margin-bottom:22px}
.mast a{color:inherit;text-decoration-color:#b9baba;text-underline-offset:2px}
h1{font-size:32px;line-height:1.16;font-weight:700;letter-spacing:-.01em;margin:6px 0 14px;color:#1d1e1e}
h2{font-size:21px;line-height:1.3;font-weight:700;letter-spacing:-.005em;margin:40px 0 12px;padding:26px 0 0 1.9em;border-top:1px solid var(--rule);position:relative;color:#1d1e1e}
h2 .num{position:absolute;left:0;font-weight:400;color:var(--muted)}
h2.app,h2.plain{padding-left:0}
h2 .applab{display:block;font-size:11.5px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--muted);margin-bottom:2px}
h3{font-size:16.5px;line-height:1.35;font-weight:700;margin:26px 0 8px;color:#1d1e1e}
.label{font-size:11.5px;line-height:1.55;font-weight:600;letter-spacing:.04em;text-transform:uppercase;margin:0 0 8px}
.meta{font-size:14px;line-height:1.5;color:var(--muted);margin:0 0 8px}
.meta a{color:inherit}
p{margin:0 0 16px}
ul,ol{margin:0 0 18px;padding-left:22px}
li{margin:0 0 9px}
strong{font-weight:600;color:#1d1e1e}
a{color:inherit;text-decoration-color:#b9baba;text-underline-offset:2px}
blockquote{margin:0 0 18px;padding:12px 16px;background:var(--tint);border-left:3px solid var(--blue)}
blockquote p{margin:0 0 6px}blockquote p:last-child{margin:0}
.tiles{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:18px 0 26px}
.tile{border:1px solid var(--rule);border-radius:6px;padding:10px 12px}
.tv{font-size:24px;font-weight:700;line-height:1.2;color:#1d1e1e}
.tl{font-size:12.5px;font-weight:600;margin-top:2px}
.ts{font-size:11px;color:var(--muted);line-height:1.35}
.toc{margin:28px 0 8px;padding:16px 0 4px;border-top:1px solid var(--rule)}
.toc ol{list-style:none;padding:0;margin:0;columns:2;column-gap:28px;font-size:13px;line-height:1.4}
.toc li{margin:0 0 6px;break-inside:avoid;padding-left:1.9em;position:relative}
.toc a{text-decoration:none}
.toc .tn{position:absolute;left:0;color:var(--muted)}
.toc .pg{display:none}
.exhibit{margin:28px 0 30px;padding:0}
.ex-num{font-size:10.5px;font-weight:600;letter-spacing:.05em;text-transform:uppercase;color:var(--muted);margin:0 0 2px}
.ex-title{font-size:16px;line-height:1.3;font-weight:600;margin:0 0 2px;color:#111}
.ex-sub{font-size:12.5px;line-height:1.4;color:var(--head);margin:0 0 8px}
.table{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:13.5px;line-height:1.35;font-variant-numeric:tabular-nums}
th{font-weight:400;color:var(--head);font-size:12px;text-align:left;vertical-align:bottom;padding:6px 8px 7px;border-bottom:1px solid #d6d6d6}
td{padding:8px 8px;border-bottom:1px solid var(--rule);vertical-align:top}
th.r,td.r{text-align:right}th.c,td.c{text-align:center}
th:first-child,td:first-child{padding-left:0}
th:last-child,td:last-child{padding-right:0}
.heat td{padding-right:8px}.heat td:last-child{padding-right:8px}
.heat tbody th{font-weight:400;color:var(--ink);font-size:13.5px;border-bottom:1px solid var(--rule);vertical-align:top;padding:8px 8px 8px 0}
.ex-src{font-size:11px;line-height:1.45;color:var(--muted);margin:9px 0 0}
.ex-src a{color:inherit}
.wide table{font-size:12px}.wide td,.wide th{padding-left:5px;padding-right:5px}.wide td{padding-top:7px;padding-bottom:7px}.wide th{font-size:11px}
.wide td:first-child,.wide th:first-child{padding-left:0}.wide td:last-child,.wide th:last-child{padding-right:0}
.narrow table{max-width:520px}
.chart svg{display:block;margin-top:6px}
.chart svg.ph{display:none}
.chart .ph-tbl{display:none}
.mini{display:grid;grid-template-columns:repeat(var(--mini-cols,3),1fr);gap:14px 16px;margin:8px 0 4px}
.mini figure{margin:0}
.mini .mt{font:600 12.5px/1.3 SANS;color:#111;margin:0 0 4px;min-height:2.6em}
.missing{color:#b00;border:1px dashed #b00;padding:8px}
.sr-only{position:absolute!important;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);clip-path:inset(50%);white-space:nowrap;border:0}
h1,h2,h3,p,li,blockquote,figcaption,.ex-title,.ex-sub,.ex-src,.label,.meta,.mast,.tile,.toc,footer{overflow-wrap:anywhere}
footer{margin-top:44px;padding-top:16px;border-top:1px solid var(--rule);color:var(--muted);font-size:12.5px;line-height:1.5;clear:both}
@media (max-width:600px){body{font-size:17px}h1{font-size:26px}table{font-size:12.5px}.tiles{grid-template-columns:repeat(2,1fr)}.mini{grid-template-columns:repeat(2,1fr)}.toc ol{columns:1}}
@media (max-width:520px){.chart>svg.dk{display:none}.chart>svg.ph{display:block}.chart>.ph-tbl{display:block;margin-top:6px}.wide-chart{overflow-x:auto}.wide-chart>svg{min-width:var(--phw,0)}main{padding-left:16px;padding-right:16px}
table,.wide table{font-size:11.5px}th,.wide th{font-size:11px;hyphens:auto;-webkit-hyphens:auto}td,th,.wide td,.wide th{padding-left:3px;padding-right:3px}}
@media (max-width:480px){.mini{grid-template-columns:1fr}.mini .mt{min-height:0}}
@media print{
@page{size:letter;margin:14mm 16mm 16mm;@bottom-center{content:counter(page);font-family:-apple-system,Helvetica,Arial,sans-serif;font-size:8pt;color:#6b6c6c}}
body{font-size:10.4pt;line-height:1.48;font-variant-ligatures:none;font-feature-settings:"liga" 0,"clig" 0,"dlig" 0}
/* Use metric-compatible faces for the section headings and their contents entries. */
h2,.toc{font-family:Arial,"Liberation Sans",Helvetica,sans-serif}
main{max-width:162mm;margin:0 auto;padding:0}
.mast{font-size:7.4pt;margin-bottom:12pt;padding-bottom:6pt}
h1{font-size:20pt;letter-spacing:normal}
h2{font-size:13pt;letter-spacing:normal;margin-top:20pt;padding-top:13pt;break-after:avoid;break-inside:avoid}
h3{font-size:10.8pt;margin:13pt 0 5pt;break-after:avoid;break-inside:avoid}
p{margin-bottom:8pt;orphans:3;widows:3}
li{margin-bottom:4.5pt;break-inside:avoid}
blockquote{padding:7pt 10pt;margin-bottom:10pt;break-inside:avoid;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.tiles{gap:6pt;margin:10pt 0 14pt;break-inside:avoid}.tile{padding:6pt 8pt}.tv{font-size:15pt}.tl{font-size:8.2pt}.ts{font-size:7.2pt}
.toc{margin:12pt 0 4pt;padding-top:9pt;break-inside:avoid}.toc ol{font-size:8.4pt;columns:1}.toc li{margin-bottom:1.5pt;padding-right:3em}
.toc .pg{display:inline;position:absolute;right:0;color:#6b6c6c;font-variant-numeric:tabular-nums}
.exhibit{break-inside:avoid;margin:11pt 0 12pt}
.exhibit.long{break-inside:auto}
.long tr{break-inside:avoid}
thead{display:table-header-group;break-after:avoid}
.ex-num{font-size:7pt;break-after:avoid}.ex-title{font-size:10.4pt;break-after:avoid}.ex-sub{font-size:8.2pt;break-after:avoid}
.ex-src{break-before:avoid;font-size:7.2pt}
table{font-size:8.4pt}th{font-size:7.6pt}td{padding:4.5pt 5pt}
.heat tbody th{font-size:8.4pt;padding:4.5pt 5pt 4.5pt 0}
.heat td{-webkit-print-color-adjust:exact;print-color-adjust:exact}
td:first-child,th:first-child{padding-left:0}td:last-child,th:last-child{padding-right:0}
.wide table{font-size:7.4pt}.wide th{font-size:7pt}.wide td{padding:4pt 4pt}.wide th{padding-left:4pt;padding-right:4pt}
.wide td:first-child,.wide th:first-child{padding-left:0}.wide td:last-child,.wide th:last-child{padding-right:0}
.appx td{padding-top:2.6pt;padding-bottom:2.6pt}.appx th{padding-top:3pt;padding-bottom:3pt}
.meta{font-size:8.8pt}
.chart svg{max-height:max(58mm,var(--pmin,0mm))}.chart.tall svg{max-height:max(84mm,var(--pmin,0mm))}
.chart svg.ph,.chart .ph-tbl{display:none!important}.chart svg.dk{display:block!important}
.mini{gap:8pt 10pt;grid-template-columns:repeat(var(--mini-cols-print,var(--mini-cols,3)),1fr)}.mini .mt{font-size:7.6pt;font-variant-ligatures:none;font-feature-settings:inherit}.mini svg{max-height:none}
.sr-only{display:none}
a{text-decoration:none}
footer{font-size:8pt}
}
"""


# The report's first two pages (v0.10): the key figures in one row; the contents list opens page 2 (after the debate,
# when the debate opens page 2), in two columns so that the debate and the summary financials fit beside it.
REPORT_CSS = (
    '.tiles{grid-template-columns:repeat(var(--tiles,3),minmax(0,1fr))}'
    '@media (max-width:600px){.tiles{grid-template-columns:repeat(2,1fr)}}'
    '@media print{.tiles{grid-template-columns:repeat(var(--tiles,3),minmax(0,1fr))}.tiles.many{gap:4pt;margin:6pt 0 8pt}'
    '.tiles.many .tile{padding:4pt 5pt}.tiles.many .tv{font-size:10.5pt;white-space:nowrap}.tiles.many .tl{font-size:7.2pt}'
    '.tiles.many .ts{font-size:7pt;line-height:1.2}nav.toc{break-before:page}'
    '.toc{margin:8pt 0 2pt;padding-top:7pt}.toc ol{columns:2;column-gap:14pt;font-size:7.8pt;line-height:1.25}'
    '.toc li{padding-right:2.2em;margin-bottom:1pt}}')


def page_css():
    return CSS.replace('SERIF', SERIF).replace('SANS', SANS) + REPORT_CSS


def render_report(markdown, exhibits=None, *, tiles=None, excel=None, appendix=None, sources=None, title=None,
                  kicker=None, footer=None, contents=True, strict=True, lang='en'):
    """The reading copy as one HTML page (a Report string with .exhibits, .sections, .problems and .warnings attached).

    markdown: the body in the dialect described at the top of this module.
    exhibits: {key: Chart | HTML string | {'head', 'rows', 'bold_rows', 'align', 'markdown'} | [[head], rows...]}.
              A key may carry its kind ('table:multiples') when a chart and a table share a name;
              [[table:multiples]] looks for 'table:multiples' first, then 'multiples'.
    tiles:    [(value, label, note)] for the key-figure row at [[tiles]].
    excel:    the workbook's file name (or {'name', 'href'}), linked in the header and at [[excel]],
              relative to the page (a local path is cut to its file name).
    appendix: {'title', 'intro', 'tables': [...], 'note'} for [[financial-appendix]].
    sources:  appended as a Sources section when the body has none.
    strict:   raise ReportError on any problem found in the body (see the module notes).
    """
    md = markdown
    listed = None
    if sources and not re.search(r'^## Sources\s*$', md, re.M):
        if isinstance(sources, str):
            md = md.rstrip() + '\n\n' + _sources_md(sources) + '\n'
        else:
            md = md.rstrip() + '\n\n## Sources\n\n[[sources-list]]\n'
            listed = sources
    body, info = render_body(md, exhibits, tiles=tiles, excel=excel, appendix=appendix, contents=contents, strict=strict, sources=listed)
    if title is None:
        m = re.search(r'^# (.+)$', markdown, re.M)
        title = _plain(m.group(1)).strip() if m else 'Research report'
    mast = ''
    if kicker or excel:
        name, href = _excel_link(excel)
        mast = '<header class="mast"><span>%s</span>%s</header>' % (_esc(kicker or ''), ('<span>Excel model: <a href="%s">%s</a></span>' % (_esc(href), _esc(name))) if excel else '')
    foot = '<footer>%s</footer>' % _Inline()(footer) if footer else ''
    page = ('<!doctype html>\n<html lang="%s"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">\n'
            '<meta http-equiv="Content-Security-Policy" content="%s">\n<title>%s</title>\n'
            '<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
            '<link href="%s" rel="stylesheet">\n<style>%s</style></head><body><main>\n%s\n%s\n%s\n</main></body></html>\n') % (
        _esc(lang), _esc(CSP), _esc(title), _esc(FONTS_URL), page_css(), mast, body, foot)
    return Report(page, **info)


def write_report(path, markdown, exhibits=None, **kw):
    """Render and write the page; returns the Report."""
    rep = render_report(markdown, exhibits, **kw)
    Path(path).write_text(str(rep), encoding='utf-8')
    return rep


# ---------------------------------------------------------------- bold accounting
def bold_share(markdown):
    """Bold words as a share of body words, per section.

    Body words are the words of paragraphs, list items and the answer box. Headings, exhibits
    (titles, subtitles, tables, sources), placeholders, the meta line under the title, the short
    bold labels over the answer box ("**The answer**"), the financial appendix and the Sources
    section are left out. Bold is counted as the page renders it. Sections are the level-two
    headings; text before the first is "Opening".
    Returns {'sections': [{'section', 'words', 'bold_words', 'share'}], 'words', 'bold_words', 'share'}.
    """
    text, _ = number_exhibits(markdown, [])
    blocks = group_exhibits(parse(text), [])
    secs, cur = [], {'section': 'Opening', 'words': 0, 'bold_words': 0}

    def count(t):
        t = _LINK.sub(lambda m: m.group(1), t).replace('[[excel]]', 'model')
        bold = sum(len(m.split()) for m in _BOLD.findall(t))
        words = len(t.replace('**', ' ').replace('*', ' ').split())
        return words, bold

    def walk(bs):
        for b in bs:
            if b[0] == 'p':
                w, k = count(b[1])
                cur['words'] += w
                cur['bold_words'] += k
            elif b[0] == 'quote':
                walk(b[1])
            elif b[0] == 'list':
                for t, sub in b[3]:
                    w, k = count(t)
                    cur['words'] += w
                    cur['bold_words'] += k
                    walk(sub)
    skip, seen_h1, meta_done = False, False, False
    for idx, b in enumerate(blocks):
        if b[0] == 'h':
            seen_h1 = seen_h1 or b[1] == 1
            if b[1] == 2:
                secs.append(cur)
                name = _plain(b[2])
                cur = {'section': name, 'words': 0, 'bold_words': 0}
                skip = bool(re.match(r'^(Sources|Financial appendix|Appendix\b)', name))
            continue
        if b[0] == 'p':
            if seen_h1 and not meta_done and _SUBTITLE.match(b[1]):
                meta_done = True
                continue                                 # the meta line under the title
            meta_done = True
            nxt = blocks[idx + 1] if idx + 1 < len(blocks) else None
            lab = re.match(r'^\*\*([^*]{1,60})\*\*$', b[1])
            if lab and nxt and nxt[0] == 'quote' and len(lab.group(1).split()) <= 6:
                continue                                 # a label over the answer box
        if skip:
            continue
        walk([b])
    secs.append(cur)
    secs = [s for s in secs if s['words'] or s['section'] == 'Opening']
    for s in secs:
        s['share'] = round(s['bold_words'] / float(s['words']), 4) if s['words'] else 0.0
    words, bold = sum(s['words'] for s in secs), sum(s['bold_words'] for s in secs)
    return {'sections': secs, 'words': words, 'bold_words': bold, 'share': round(bold / float(words), 4) if words else 0.0}


def bold_problems(markdown_or_result, low=0.05, high=0.18, min_words=120):
    """Sections whose bold share falls outside [low, high] (sections under min_words are not judged)."""
    r = bold_share(markdown_or_result) if isinstance(markdown_or_result, str) else markdown_or_result
    out = []
    for s in r['sections']:
        if s['words'] >= min_words and not (low <= s['share'] <= high):
            out.append('%s: bold is %.0f%% of %d words' % (s['section'], 100 * s['share'], s['words']))
    return out


# ---------------------------------------------------------------- PDF
CHROME_CANDIDATES = ('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
                     '/Applications/Chromium.app/Contents/MacOS/Chromium',
                     'google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser')


def find_chrome(candidates=CHROME_CANDIDATES):
    """The first Chrome or Chromium found: an absolute path that exists, or a name on PATH."""
    for c in candidates:
        if os.path.isabs(c):
            if os.path.isfile(c) and os.access(c, os.X_OK):
                return c
        else:
            found = shutil.which(c)
            if found:
                return found
    return None


class PrintResult(dict):
    """{'ok': bool, 'pdf': path or None, 'note': what happened, 'layout': the layout plan or None, 'printed': what the PDF
    shows (see print_pdf) or None, 'fonts': {'house', 'requested', 'embedded' (the PDF's font list), 'house_embedded',
    'loaded' (the house faces the layout pass saw load)}}; keys read as attributes too."""

    def __getattr__(self, name):
        if name in ('ok', 'pdf', 'note', 'layout', 'printed', 'fonts'):
            return self.get(name, False if name == 'ok' else None)
        raise AttributeError(name)


# ---------------------------------------------------------------- reading the printed PDF back
_PDF_OBJ = re.compile(rb'(\d+)\s+(\d+)\s+obj\b')
_PDF_TOKEN = re.compile(rb'\s*(?:(<<)|(>>)|(\[)|(\])|<([0-9A-Fa-f\s]*)>|\(((?:\\.|[^\\()])*)\)|(/[^\s/\[\]()<>{}%]*)'
                        rb'|([-+]?(?:\d+\.\d*|\.\d+|\d+))|([A-Za-z\'"*][A-Za-z0-9\'"*]*)|(%[^\n]*))', re.S)
_PDF_ESC = {b'n': b'\n', b'r': b'\r', b't': b'\t', b'b': b'\b', b'f': b'\f', b'(': b'(', b')': b')', b'\\': b'\\'}


def _pdf_mul(m1, m2):
    a, b, c, d, e, f = m1
    A, B, C, D, E, F = m2
    return (a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F)


def _pdf_unescape(s):
    out, i = bytearray(), 0
    while i < len(s):
        ch = s[i:i + 1]
        if ch == b'\\' and i + 1 < len(s):
            n = s[i + 1:i + 2]
            if n in _PDF_ESC:
                out += _PDF_ESC[n]
                i += 2
                continue
            m = re.match(rb'[0-7]{1,3}', s[i + 1:i + 4])
            if m:
                out.append(int(m.group(0), 8) & 255)
                i += 1 + len(m.group(0))
                continue
            i += 1
            continue
        out += ch
        i += 1
    return bytes(out)


class _PrintedPDF:
    """Just enough of a PDF reader, standard library only, for the PDFs Chrome prints: the pages in order, the named
    destinations (where each linked heading printed), and each page's lines of text with their size and height."""

    def __init__(self, path):
        with open(path, 'rb') as fh:
            self.data = fh.read()
        self.objs = {}
        for m in _PDF_OBJ.finditer(self.data):
            self.objs.setdefault(int(m.group(1)), m.end())
        self._cmaps = {}

    def raw(self, num):
        start = self.objs[num]
        body = self.data[start:self.data.find(b'endobj', start)]
        k = body.find(b'stream')
        return body if k < 0 else body[:k]

    def stream(self, num):
        start, head = self.objs[num], self.raw(num)
        p = self.data.find(b'stream', start + len(head) - 1) + len(b'stream')
        if self.data[p:p + 2] == b'\r\n':
            p += 2
        elif self.data[p:p + 1] in (b'\n', b'\r'):
            p += 1
        m = re.search(rb'/Length\s+(\d+)(\s+0\s+R)?', head)
        if m and m.group(2):
            length = int(re.search(rb'(\d+)', self.raw(int(m.group(1)))).group(1))
        elif m:
            length = int(m.group(1))
        else:
            length = self.data.find(b'endstream', p) - p
        data = self.data[p:p + length]
        return zlib.decompress(data) if b'/FlateDecode' in head else data

    def _ref(self, text, key):
        m = re.search(rb'/' + key + rb'\s+(\d+)\s+0\s+R', text)
        return int(m.group(1)) if m else None

    def font_names(self):
        """The fonts the PDF carries, by name, without the subset tag ("Spectral-Regular", "IowanOldStyle-Bold"); a Type 3
        font is named by its font descriptor."""
        names = set()
        for raw in re.findall(rb'/(?:BaseFont|FontName)\s*/([^\s/\[\]<>()]+)', self.data):
            raw = re.sub(rb'#([0-9A-Fa-f]{2})', lambda m: bytes([int(m.group(1), 16)]), raw)
            names.add(re.sub(r'^[A-Z]{6}\+', '', raw.decode('latin-1')))
        return sorted(names)

    def _root(self):
        tail = self.data[self.data.rfind(b'trailer'):] if b'trailer' in self.data else b''
        return self._ref(tail, b'Root') or int(re.search(rb'/Root\s+(\d+)\s+0\s+R', self.data).group(1))

    def pages(self):
        out = []

        def walk(num, depth=0):
            body = self.raw(num)
            if re.search(rb'/Type\s*/Pages\b', body) and depth < 32:
                for k in re.findall(rb'(\d+)\s+0\s+R', re.search(rb'/Kids\s*\[([^\]]*)\]', body).group(1)):
                    walk(int(k), depth + 1)
            else:
                out.append(num)
        walk(self._ref(self.raw(self._root()), b'Pages'))
        return out

    def dests(self):
        """{name: (page number from 1, y of the destination in pt from the foot of the page)}."""
        root = self.raw(self._root())
        ref = self._ref(root, b'Dests')
        body = self.raw(ref) if ref is not None else root
        index = {num: k for k, num in enumerate(self.pages(), 1)}
        out = {}
        for name, page, y in re.findall(rb'/([^\s/\[\]()<>{}%]+)\s*\[\s*(\d+)\s+0\s+R\s*/XYZ\s+[-\d.]+\s+([-\d.]+)', body):
            nm = re.sub(rb'#([0-9A-Fa-f]{2})', lambda m: bytes([int(m.group(1), 16)]), name).decode('utf-8', 'replace')
            if int(page) in index:
                out[nm] = (index[int(page)], float(y))
        return out

    def _fonts(self, page):
        body = self.raw(page)
        res = re.search(rb'/Resources\s+(\d+)\s+0\s+R', body)
        if res:
            body = self.raw(int(res.group(1)))
        m = re.search(rb'/Font\s*<<(.*?)>>', body, re.S)
        if not m:
            ref = self._ref(body, b'Font')
            m = re.search(rb'<<(.*?)>>', self.raw(ref), re.S) if ref else None
        return {k.decode('latin-1'): int(v) for k, v in re.findall(rb'/([^\s/]+)\s+(\d+)\s+0\s+R', m.group(1))} if m else {}

    def _cmap(self, font):
        if font in self._cmaps:
            return self._cmaps[font]
        ref = self._ref(self.raw(font), b'ToUnicode')
        width, table = 1, {}
        if ref is not None:
            cm = self.stream(ref)
            sp = re.search(rb'begincodespacerange\s*<([0-9A-Fa-f]+)>', cm)
            if sp:
                width = len(sp.group(1)) // 2
            for block in re.findall(rb'beginbfchar(.*?)endbfchar', cm, re.S):
                for a, b in re.findall(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>', block):
                    table[int(a, 16)] = bytes.fromhex(b.decode()).decode('utf-16-be', 'replace')
            for block in re.findall(rb'beginbfrange(.*?)endbfrange', cm, re.S):
                for a, b, rest in re.findall(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]*>|\[[^\]]*\])', block):
                    lo, hi = int(a, 16), int(b, 16)
                    if rest.startswith(b'['):
                        for k, h in enumerate(re.findall(rb'<([0-9A-Fa-f]*)>', rest)):
                            table[lo + k] = bytes.fromhex(h.decode()).decode('utf-16-be', 'replace')
                    else:
                        base = bytes.fromhex(rest[1:-1].decode())
                        for k in range(min(hi - lo, 65535) + 1):
                            table[lo + k] = (int.from_bytes(base, 'big') + k).to_bytes(len(base), 'big').decode('utf-16-be', 'replace')
        self._cmaps[font] = (width, table)
        return self._cmaps[font]

    def _decode(self, font, raw):
        width, table = self._cmap(font) if font is not None else (1, {})
        return ''.join(table.get(int.from_bytes(raw[i:i + width], 'big'), '?') for i in range(0, len(raw) - width + 1, width))

    def runs(self, page):
        """[(text, y of the baseline in pt from the foot of the page, size in pt as printed, x)]."""
        fonts, body = self._fonts(page), self.raw(page)
        cont = re.search(rb'/Contents\s*(\[[^\]]*\]|\d+\s+0\s+R)', body)
        if not cont:
            return []
        data = b'\n'.join(self.stream(int(n)) for n in re.findall(rb'(\d+)\s+0\s+R', cont.group(1)))
        ident = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        ctm, stack, tm, tlm = ident, [], ident, ident
        font, size, leading, ops, out, depth, arr = None, 0.0, 0.0, [], [], 0, None

        def show(raw_bytes):
            m = _pdf_mul(tm, ctm)
            out.append((self._decode(fonts.get(font), raw_bytes), m[5], size * abs(m[0] * m[3] - m[1] * m[2]) ** 0.5, m[4]))
        for t in _PDF_TOKEN.finditer(data):
            dopen, dclose, aopen, aclose, hexs, lit, name, num, op, comment = t.groups()
            if comment is not None:
                continue
            if dopen or dclose:
                depth += 1 if dopen else -1
                continue
            if depth:
                continue
            if aopen:
                arr = []
                continue
            if aclose:
                ops.append(arr if arr is not None else [])
                arr = None
                continue
            if op is None:
                if hexs is not None:
                    h = re.sub(rb'\s', b'', hexs)
                    val = bytes.fromhex((h + (b'0' if len(h) % 2 else b'')).decode())
                elif lit is not None:
                    val = _pdf_unescape(lit)
                elif name is not None:
                    val = name[1:].decode('latin-1')
                else:
                    val = float(num)
                (arr if arr is not None else ops).append(val)
                continue
            o = op.decode('latin-1')
            nums = [v for v in ops if isinstance(v, float)]
            if o == 'q':
                stack.append(ctm)
            elif o == 'Q':
                ctm = stack.pop() if stack else ident
            elif o == 'cm' and len(nums) >= 6:
                ctm = _pdf_mul(tuple(nums[-6:]), ctm)
            elif o == 'BT':
                tm = tlm = ident
            elif o == 'Tf' and len(ops) >= 2:
                font, size = ops[-2], ops[-1] if isinstance(ops[-1], float) else size
            elif o == 'TL' and nums:
                leading = nums[-1]
            elif o == 'Tm' and len(nums) >= 6:
                tm = tlm = tuple(nums[-6:])
            elif o in ('Td', 'TD') and len(nums) >= 2:
                if o == 'TD':
                    leading = -nums[-1]
                tm = tlm = _pdf_mul((1.0, 0.0, 0.0, 1.0, nums[-2], nums[-1]), tlm)
            elif o == 'T*':
                tm = tlm = _pdf_mul((1.0, 0.0, 0.0, 1.0, 0.0, -leading), tlm)
            elif o == 'Tj' and ops and isinstance(ops[-1], bytes):
                show(ops[-1])
            elif o == 'TJ' and ops and isinstance(ops[-1], list):
                show(b''.join(x for x in ops[-1] if isinstance(x, bytes)))
            elif o in ("'", '"') and ops and isinstance(ops[-1], bytes):
                tm = tlm = _pdf_mul((1.0, 0.0, 0.0, 1.0, 0.0, -leading), tlm)
                show(ops[-1])
            ops = []
        return out

    def lines(self, page):
        """[{'text', 'y', 'size' (largest)}], top to bottom: the runs that share a baseline, joined."""
        out = []
        for text, y, size, x in sorted(self.runs(page), key=lambda r: (-round(r[1] * 2) / 2.0, r[3])):
            if out and abs(out[-1]['y'] - y) <= 1.0:
                ln = out[-1]
                if x > ln['end'] + 0.6 * size and not ln['text'].endswith(' ') and not text.startswith(' '):
                    ln['text'] += ' '
                ln['text'] += text
                ln['size'] = max(ln['size'], size)
                ln['end'] = x + len(text) * size * 0.45
            else:
                out.append({'text': text, 'y': y, 'size': size, 'end': x + len(text) * size * 0.45})
        for ln in out:
            ln['text'] = re.sub(r'\s+', ' ', ln['text']).strip()
        return [ln for ln in out if ln['text']]


SECTION_PT = 12.5         # printed type at least this large opens a section (h2 prints at 13 pt, the title at 20 pt)


def read_print(pdf_path, page=None):
    """What the printed PDF shows: {'pages', 'sections' ({heading id: page} for each heading the contents list links to),
    'exhibits' ({number: page its label prints on}), 'gaps' (share of each page's text area left empty below its last line
    of type), 'opens_section' (per page: its first line is a section heading, or the contents list's label, which the
    print style sets at the top of a page), 'empty' ([(page, share)] for pages more
    than MAX_EMPTY empty other than the last and a section's last), 'emptiest' ((page, share) or None, the same pages)}.
    `page`, the printed HTML, names the contents list's headings. None when the PDF cannot be read."""
    try:
        pdf = _PrintedPDF(pdf_path)
        pages = pdf.pages()
        dests = pdf.dests()
        lines = [pdf.lines(p) for p in pages]
    except Exception:                      # a PDF this reader does not follow: the caller leaves the page numbers out
        return None
    bottom, top = PAGE['bottom_mm'] / 25.4 * 72, PAGE['top_mm'] / 25.4 * 72
    content = PAGE['height_mm'] / 25.4 * 72 - top - bottom
    gaps, opens, exhibits, opens_exhibit, first_lines = [], [], {}, {}, {}
    has_toc = bool(page and re.search(r'<nav\b[^>]*class="toc"', page))
    for k, lns in enumerate(lines, 1):
        body = [ln for ln in lns if ln['y'] > bottom - 2]          # the page number prints in the bottom margin
        low = min((ln['y'] - 0.25 * ln['size'] for ln in body), default=bottom + content)
        gaps.append(round(min(max((low - bottom) / content, 0.0), 1.0), 3))
        is_app = len(body) > 1 and bool(re.match(r'^appendix [a-z]$', body[0]['text'], re.I)) and body[1]['size'] >= SECTION_PT
        opens.append(bool(body) and (body[0]['size'] >= SECTION_PT or is_app or (has_toc and body[0]['text'].upper() == 'CONTENTS')))
        if body:
            first_lines[k] = body[0]['text']
            m0 = re.match(r'^exhibit (\d+)$', body[0]['text'], re.I)
            if m0 and body[0]['size'] < 8.5:
                opens_exhibit[k] = int(m0.group(1))
        for ln in body:
            m = re.match(r'^exhibit (\d+)$', ln['text'], re.I)
            if m and ln['size'] < 8.5:
                exhibits.setdefault(int(m.group(1)), k)
    ids = re.findall(r'<a href="#([^"]+)"', re.search(r'<nav\b[^>]*class="toc".*?</nav>', page, re.S).group(0)) \
        if page and re.search(r'<nav\b[^>]*class="toc"', page) else list(dests)
    sections, stranded = {}, []
    for sid in ids:
        if sid in dests:
            pg, y = dests[sid]
            sections[sid] = pg + 1 if y < bottom + 4 and pg < len(pages) else pg    # a heading whose box begins in the foot margin prints overleaf
            if sections[sid] == pg and _stranded(lines[pg - 1], y, bottom):
                stranded.append(sid)
    empty = [(k, g) for k, g in enumerate(gaps[:-1], 1) if g > MAX_EMPTY and not opens[k]]
    mid = [(k, g) for k, g in enumerate(gaps[:-1], 1) if not opens[k]]
    return {'pages': len(pages), 'sections': sections, 'contents': ids, 'exhibits': exhibits, 'opens_exhibit': opens_exhibit,
            'first_lines': first_lines, 'gaps': gaps, 'opens_section': opens,
            'empty': empty, 'emptiest': max(mid, key=lambda t: t[1]) if mid else None, 'stranded': stranded}


def _stranded(lines, top, bottom):
    """True when a section heading whose box begins at `top` (PDF points from the foot) is the last thing on its page: no line
    of smaller type prints below its own lines, above the foot margin."""
    below = sorted((ln for ln in lines if bottom - 2 < ln['y'] < top), key=lambda ln: -ln['y'])
    own = [ln for ln in below if ln['size'] >= SECTION_PT]
    if not own:
        return False
    last = own[0]['y']
    for ln in own[1:]:                       # a heading wrapped over lines: its lines are consecutive at its size
        if last - ln['y'] < 2.2 * ln['size']:
            last = ln['y']
    return not any(ln['y'] < last - 1 for ln in below if ln['size'] < SECTION_PT)


# ---------------------------------------------------------------- print layout: measure, paginate, fill gaps
PAGE = {'width_mm': 215.9, 'height_mm': 279.4, 'top_mm': 14.0, 'bottom_mm': 16.0, 'side_mm': 16.0, 'column_mm': 162.0}   # @page and main in the print CSS
PX_PER_MM = 96 / 25.4
GAP_THRESHOLD = 0.08      # a gap of 8% of a page or more at the foot of a page is worth filling
MAX_SHRINK = 0.25         # a chart may be drawn up to a quarter smaller to make room (never under its 7 pt floor)
MOVABLE = ('p', 'list')
COMPACT_PX = 4.0          # a compact table's rows lose 1.5pt of padding above and below (4 px a row)
COMPACT_APPX_PX = 2.9     # an appendix table's rows, already tight, lose 1.1pt above and below
FLOW_MIN_ROWS = 3         # a table that flows starts on a page only if this many of its rows fit there
FLOW_GAP = 0.20           # a table taller than half a page flows from where it falls when moving it whole would leave this much empty
MAX_EMPTY = 0.20          # no page but a section's last should be more empty than this
KEEP_MAX = 0.30           # a heading kept with what follows it moves as a group of at most this share of a page
KEEP_LINES = 5            # a paragraph of this many lines or fewer cannot break (three lines on each side), so it may join a group
LEAD_IN_LINES = 3         # a paragraph this short after a heading introduces the block after it, which joins the group too
NEAR_BLANK = 1 / 3.0      # a page more empty than this mid-section is near blank: a forced break that leaves one is dropped
NEAR_MISS = 0.08          # an exhibit opening the page after a near-blank gap that missed by at most this share is tightened

MEASURE_JS = r"""(function(){function run(){var m=document.querySelector('main'),out=[],k=m.children;
for(var i=0;i<k.length;i++){var e=k[i],r=e.getBoundingClientRect(),cs=getComputedStyle(e),t=e.tagName.toLowerCase();
var it={i:i,tag:t,cls:String(e.className||''),id:e.id||'',h:r.height,mt:parseFloat(cs.marginTop)||0,mb:parseFloat(cs.marginBottom)||0,lh:parseFloat(cs.lineHeight)||0};
if(/^(page|left|right|recto|verso|always)$/.test(cs.breakBefore)){it.pb=1;}
if(t=='ul'||t=='ol'){it.items=[].map.call(e.children,function(li){var q=li.getBoundingClientRect();return [q.top-r.top,q.height];});}
if(t=='figure'){var s=e.querySelector(':scope > svg');if(s){it.svg=s.getBoundingClientRect().height;}
var th=e.querySelector('table:not(.sr-only):not(.sr-data) thead');if(th){it.thead=th.getBoundingClientRect().height;}
var mh=e.getAttribute('data-minh');if(mh){it.minh=parseFloat(mh);}
it.rows=[].map.call(e.querySelectorAll('table:not(.sr-only):not(.sr-data) tbody tr'),function(tr){var q=tr.getBoundingClientRect();return [q.top-r.top,q.height];});}
out.push(it);}
var f=[];if(document.fonts){document.fonts.forEach(function(x){if(x.status=='loaded'){f.push([x.family.replace(/["']/g,''),String(x.weight),x.style]);}});}
var p=document.createElement('pre');p.id='__measure';p.textContent=JSON.stringify(out);document.body.appendChild(p);
var q=document.createElement('pre');q.id='__fonts';q.textContent=JSON.stringify(f);document.body.appendChild(q);}
function go(){var fs=document.fonts;if(!fs||!fs.load){run();return;}
Promise.all(FACES.map(function(s){return fs.load(s).catch(function(){return [];});})).then(function(){return fs.ready;}).then(run,run);}
if(document.readyState=='complete'){go();}else{window.addEventListener('load',go);}})();"""
HOUSE_SERIF = SERIF.split(',')[0]                      # Spectral: the house face for text, linked from Google Fonts
FONT_HOSTS = ('fonts.googleapis.com', 'fonts.gstatic.com')
# The faces the page uses (text, bold, italic). The measuring script asks for each and waits for document.fonts.ready.
WEB_FONT_FACES = ('16px %s' % HOUSE_SERIF, '600 16px %s' % HOUSE_SERIF, 'italic 16px %s' % HOUSE_SERIF)
MEASURE_JS = MEASURE_JS.replace('FACES', json.dumps(list(WEB_FONT_FACES)))


def _page_size():
    w = min(PAGE['width_mm'] - 2 * PAGE['side_mm'], PAGE['column_mm']) * PX_PER_MM
    h = (PAGE['height_mm'] - PAGE['top_mm'] - PAGE['bottom_mm']) * PX_PER_MM
    return w, h


def _split_main(page):
    """(head, [one top-level block per line], tail) of a page written by render_report."""
    a = page.index('<main>\n') + len('<main>\n')
    b = page.rindex('\n</main>')
    return page[:a], [ln for ln in page[a:b].split('\n') if ln.strip()], page[b:]


def _kind(block):
    tag, cls = block['tag'], block.get('cls', '')
    if tag in ('h1', 'h2', 'h3', 'h4'):
        return 'h'
    if tag == 'p' and 'label' not in cls:
        return 'p'
    if tag in ('ul', 'ol'):
        return 'list'
    if tag == 'figure':
        return 'fig'
    return 'avoid'


def _compact_px(b):
    return COMPACT_APPX_PX if 'appx' in b.get('cls', '').split() else COMPACT_PX


def _is_table(b):
    return _kind(b) == 'fig' and bool(b.get('rows')) and not b.get('svg')


def _first_piece(b):
    """Height of the least of a block that may start a page: three lines, one list item, a flowing table's head and first rows, or the whole block."""
    k = _kind(b)
    if k == 'p' and b.get('lh'):
        return min(b['h'], 3 * b['lh'])
    if k == 'list' and b.get('items'):
        it = b['items'][0]
        return it[0] + it[1]
    return b['h']


def _lines(b):
    return max(int(round(b['h'] / b['lh'])), 1) if b.get('lh') else 0


def _whole(b):
    """True when a block cannot break across pages in print: an exhibit or a box, a one-item list, or a paragraph too short
    to leave three lines on each side of a break."""
    k = _kind(b)
    if k == 'p':
        return 0 < _lines(b) <= KEEP_LINES
    if k == 'list':
        return len(b.get('items') or []) <= 1
    return k in ('fig', 'avoid')


def _keep_groups(blocks, page_h, order=None, floats=(), clears=(), flow=()):
    """The groups the printed copy keeps on one page: each heading, or run of headings, with the block after it when
    that block cannot break (an exhibit, a box, a short paragraph), and with the block after that as well when the
    first is a lead-in of LEAD_IN_LINES lines or fewer. A group is at most KEEP_MAX of a page tall, so moving one whole
    to the next page never leaves more than that empty. A heading whose next block is longer, or may break (a long
    paragraph, a list, a table that flows), is not grouped: its break-after:avoid keeps it with that block's first lines
    or rows. Floated exhibits, the blocks that clear them and tables that flow are never grouped.
    Returns [[block, ...]] in print order."""
    order = list(range(len(blocks))) if order is None else list(order)
    skip = set(floats) | set(clears) | set(flow)
    limit = KEEP_MAX * page_h

    def tall(members):
        h, mb = 0.0, None
        for j in members:
            h += (0.0 if mb is None else max(mb, blocks[j]['mt'])) + blocks[j]['h']
            mb = blocks[j]['mb']
        return h
    out, pos = [], 0
    while pos < len(order):
        if _kind(blocks[order[pos]]) != 'h':
            pos += 1
            continue
        q = pos
        while q < len(order) and _kind(blocks[order[q]]) == 'h':
            q += 1
        run = order[pos:q]
        pos = q
        if q >= len(order) or any(j in skip for j in run):
            continue
        nxt = order[q]
        if nxt in skip or not _whole(blocks[nxt]) or tall(run + [nxt]) > limit:
            continue
        group = run + [nxt]
        if _kind(blocks[nxt]) == 'p' and _lines(blocks[nxt]) <= LEAD_IN_LINES and q + 1 < len(order):
            after = order[q + 1]
            if after not in skip and _kind(blocks[after]) != 'h' and _whole(blocks[after]) and tall(group + [after]) <= limit:
                group.append(after)
        out.append(group)
    return out


def _lead_into_flow(blocks, groups, order=None, flow=()):
    """The groups that end in a lead-in paragraph followed by a table that flows: the group is kept with the table's first
    rows (break-after:avoid), so a heading and its one-line introduction never end a page above the table they introduce.
    The table's first piece is short (its title, header and FLOW_MIN_ROWS rows), so this cannot leave a large gap."""
    order = list(range(len(blocks))) if order is None else list(order)
    out = set()
    for g in groups:
        last = g[-1]
        pos = order.index(last) if last in order else -1
        if _kind(blocks[last]) == 'p' and _lines(blocks[last]) <= LEAD_IN_LINES and 0 <= pos < len(order) - 1 and order[pos + 1] in set(flow) \
                and _is_table(blocks[order[pos + 1]]):
            out.add(g[0])
    return out


def simulate(blocks, page_h, shrink=None, floats=(), clears=(), order=None, compact=(), flow=(), keeps=(), keep_next=()):
    """Paginate blocks (measured at print width) as Chrome's print does.

    Paragraphs break between lines (three lines at least on each side), lists between items,
    headings stay with the start of what follows, exhibits and other blocks move whole to the
    next page unless taller than a page. A table in `flow` starts where it falls when its head
    and its first FLOW_MIN_ROWS rows fit there (else on the next page) and breaks between rows,
    its header repeated on each page and its source line kept with its last row. Margins
    between blocks collapse and a page starts with none. A block measured with a fixed break before it ('pb': the page's
    own style, as nav.toc{break-before:page}) opens a page. An exhibit in `floats` that does not
    fit waits: the paragraphs after it fill the page, it opens the next page, and the rest of
    the text follows it; a block in `clears` (or any block that is not a paragraph or list) goes
    below a waiting exhibit. `order` is the print order of the blocks (default: as written);
    tables in `compact` have tighter rows.
    No heading ends a page: when the block after a heading (or after a run of headings) moves to
    the next page by any rule, the headings move with it; a group in `keeps` (see _keep_groups)
    moves whole. This is what the print style asks of Chrome (break-after:avoid on headings, a
    group's break-inside:avoid); the printed copy forces no page break from this prediction.
    Returns {'pages', 'gaps' (space left at the foot of each page), 'pushed' ([(block, gap)]
    for each exhibit that did not fit where it stood), 'page_of', 'flow_breaks' (flowing tables
    that had to start on a new page), 'flow_pages' ({table: (first page, last page)}),
    'head_breaks' (headings that open a page because what follows them did not fit below them)}.
    """
    shrink = shrink or {}
    flow = set(flow)
    rest_of, then = {}, {}                # a grouped heading -> the members of its group from it on; -> the block kept after it
    for g in keeps:
        for k, j in enumerate(g):
            if _kind(blocks[j]) == 'h':
                rest_of[j] = list(g[k:])
                if g[0] in keep_next:
                    o = list(range(len(blocks))) if order is None else list(order)
                    if o.index(g[-1]) + 1 < len(o):
                        then[j] = o[o.index(g[-1]) + 1]
    st = {'pages': 1, 'y': 0.0, 'mb': 0.0, 'top': True}
    gaps, pushed, page_of, flow_breaks, flow_pages, y_of = [], [], {}, [], {}, {}
    pending = []
    heads, head_breaks = [], []           # headings placed since the last other block: (block, height, page state before it)

    def rows_of(i):
        rows = blocks[i].get('rows') or []
        if i in compact:
            c = _compact_px(blocks[i])
            return [(t - c * k, h - c) for k, (t, h) in enumerate(rows)]
        return [(t, h) for t, h in rows]

    def height(i):
        b = blocks[i]
        return b['h'] - (b['svg'] - shrink[i] if i in shrink else 0.0) - (_compact_px(b) * len(b.get('rows') or []) if i in compact else 0.0)

    def new_page():
        gaps.append(max(page_h - st['y'], 0.0))
        st.update(pages=st['pages'] + 1, y=0.0, mb=0.0, top=True)
        if pending:                       # the waiting exhibit opens the new page; a float keeps its top margin there
            f = pending.pop()
            page_of[f] = st['pages']
            st.update(y=blocks[f]['mt'] + height(f) + blocks[f]['mb'], mb=0.0, top=False)
            y_of[f] = st['y']

    def break_before():
        """A new page for the block about to be placed; headings just above it on this page go with it."""
        if heads and not heads[0][2]['top'] and not pending and all(page_of.get(j) == st['pages'] for j, _, _ in heads):
            carried = list(heads)
            st.update(carried[0][2])             # the page as it stood before the first of them
            new_page()
            heads.clear()
            head_breaks.append(carried[0][0])
            for j, hh, _ in carried:
                put(j, hh)
                heads.append((j, hh, {'top': True}))   # they open this page now: never carried again
            return
        new_page()

    def put(i, h):
        b = blocks[i]
        st['y'] += (0.0 if st['top'] else max(st['mb'], b['mt'])) + h
        page_of[i] = st['pages']
        while st['y'] > page_h + 0.5:     # a block taller than a page runs on
            st['y'] -= page_h
            gaps.append(0.0)
            st['pages'] += 1
        st.update(mb=b['mb'], top=False)
        y_of[i] = st['y']

    def put_flow(i):
        b, rows, h = blocks[i], rows_of(i), height(i)
        head = rows[0][0]
        tail = h - (rows[-1][0] + rows[-1][1])
        thead = b.get('thead') or 0.0
        gap = 0.0 if st['top'] else max(st['mb'], b['mt'])
        first = rows[:FLOW_MIN_ROWS]
        need = head + sum(r[1] for r in first) + (tail if len(rows) <= FLOW_MIN_ROWS else 0.0)
        if not st['top'] and st['y'] + gap + need > page_h + 0.5:
            pushed.append((i, page_h - st['y']))
            n_breaks = len(head_breaks)
            break_before()
            if len(head_breaks) == n_breaks:
                flow_breaks.append(i)            # else the break goes before the headings that came with it
            gap = 0.0 if st['top'] else max(st['mb'], b['mt'])
        start = st['pages']
        page_of[i] = start
        y = st['y'] + gap + head
        for k, (t, rh) in enumerate(rows):
            if k == len(rows) - FLOW_MIN_ROWS and k >= FLOW_MIN_ROWS and y > thead + 0.5:
                rest = sum(r[1] for r in rows[k:]) + tail
                if y + rest > page_h + 0.5 and thead + rest <= page_h + 0.5:
                    gaps.append(max(page_h - y, 0.0))
                    st['pages'] += 1
                    y = thead
            want = rh + (tail if k == len(rows) - 1 else 0.0)
            if k > 0 and y + want > page_h + 0.5:          # break before row k; the header repeats on the next page
                gaps.append(max(page_h - y, 0.0))
                st['pages'] += 1
                y = thead
            y += rh
        y += tail
        while y > page_h + 0.5:
            y -= page_h
            gaps.append(0.0)
            st['pages'] += 1
        st.update(y=y, mb=b['mb'], top=False)
        flow_pages[i] = (start, st['pages'])
        y_of[i] = y

    order = list(range(len(blocks))) if order is None else order
    for pos, i in enumerate(order):
        b = blocks[i]
        k, h = _kind(b), height(i)
        if b.get('pb'):                          # a break the page's own style fixes (the contents list opens page 2)
            if pending:
                new_page()
            if not st['top']:
                new_page()
            heads.clear()
        if k != 'h' and heads and any(page_of.get(j) != st['pages'] for j, _, _ in heads):
            heads.clear()
        if pending and (i in clears or k not in MOVABLE):
            new_page()
            heads.clear()
        if i in flow and _is_table(b):
            put_flow(i)
            heads.clear()
            continue
        gap = 0.0 if st['top'] else max(st['mb'], b['mt'])
        room = page_h - st['y'] - gap
        if k == 'h':
            nxt = blocks[order[pos + 1]] if pos + 1 < len(order) else None
            if nxt is not None and order[pos + 1] in flow and _is_table(nxt):
                nrows = rows_of(order[pos + 1])
                first = nrows[0][0] + sum(r[1] for r in nrows[:FLOW_MIN_ROWS])
            else:
                first = _first_piece(nxt) if nxt else 0.0
            need = h + (max(b['mb'], nxt['mt']) + first if nxt else 0.0)
            if i in rest_of:                     # a group moves whole
                g = rest_of[i]
                need = sum(height(j) for j in g) + sum(max(blocks[a]['mb'], blocks[c]['mt']) for a, c in zip(g, g[1:]))
                if i in then:                    # with the head and first rows of the table it introduces
                    t = then[i]
                    trows = rows_of(t)
                    need += max(blocks[g[-1]]['mb'], blocks[t]['mt']) + (trows[0][0] + sum(r[1] for r in trows[:FLOW_MIN_ROWS]) if trows else height(t))
            if not st['top'] and need > room:
                n_breaks = len(head_breaks)
                break_before()                   # a run of headings moves together
                if len(head_breaks) == n_breaks:
                    head_breaks.append(i)        # the print copy opens a page with it, so Chrome cannot leave it at the foot
            before = dict(st)
            put(i, h)
            heads.append((i, h, before))
            continue
        if st['top'] or h <= room:
            put(i, h)
            heads.clear()
            continue
        if k == 'p' and b.get('lh'):
            n = max(int(round(h / b['lh'])), 1)
            fit = int(room // b['lh'])
            # Chrome keeps three lines at the foot (orphans) and moves lines down to leave three on the next page
            # (widows) only as far as the orphans allow: a 4-line paragraph splits 3/1, a 5-line one 3/2, a 7-line one 4/3.
            take = max(3, min(fit, n - 3))
            if fit >= 3 and n >= 4 and take < n:
                page_of[i] = st['pages']
                st['y'] += gap + take * b['lh']
                new_page()
                st['y'] += (n - take) * b['lh']
                st.update(mb=b['mb'], top=False)
                heads.clear()
                continue
        elif k == 'list' and b.get('items'):
            done = [j for j, (t, hh) in enumerate(b['items']) if t + hh <= room]
            if done and done[-1] + 1 < len(b['items']):
                page_of[i] = st['pages']
                st['y'] = page_h
                new_page()
                st['y'] += h - b['items'][done[-1] + 1][0]
                st.update(mb=b['mb'], top=False)
                heads.clear()
                continue
        if k == 'fig':
            pushed.append((i, page_h - st['y']))
            if i in floats and not pending:
                pending.append(i)
                continue
        break_before()                           # with the headings above it, when there are any on this page
        put(i, h)
        heads.clear()
    if pending:
        new_page()
    gaps.append(max(page_h - st['y'], 0.0))
    return {'pages': st['pages'], 'gaps': gaps, 'pushed': pushed, 'page_of': page_of, 'flow_breaks': flow_breaks, 'flow_pages': flow_pages,
            'y_of': y_of, 'head_breaks': head_breaks}


def empty_pages(sim, blocks, page_h, order=None, limit=MAX_EMPTY):
    """Pages more than `limit` empty at the foot, other than the last page and a section's last page
    (a page followed by one that opens with a level-two heading, or with a block whose style breaks the page before it,
    as the contents list does): [(page, share empty)]."""
    order = list(range(len(blocks))) if order is None else order
    first_on = {}
    for i in order:
        p = sim['page_of'].get(i)
        if p is not None and p not in first_on:
            first_on[p] = i
    out = []
    for p, g in enumerate(sim['gaps'][:-1], 1):
        if g / page_h <= limit:
            continue
        nxt = first_on.get(p + 1)
        if nxt is not None and (blocks[nxt]['tag'] == 'h2' or blocks[nxt].get('pb')):
            continue
        out.append((p, round(g / page_h, 3)))
    return out


def _score(sim, page_h, upto=None, blocks=None, order=None):
    """Pages; then, given the blocks, the pages more than MAX_EMPTY empty that are not a section's last; then the sum of
    squared gaps (as shares of a page) on every page but the last, or on pages up to `upto`."""
    body = sim['gaps'][:-1] if upto is None else sim['gaps'][:-1][:upto]   # the last page is never counted as empty
    over = 0 if blocks is None else len([p for p, _ in empty_pages(sim, blocks, page_h, order) if upto is None or p <= upto])
    return (sim['pages'], over, round(sum((g / page_h) ** 2 for g in body), 9))


def plan_layout(blocks, page_h=None, threshold=GAP_THRESHOLD, max_shrink=MAX_SHRINK, max_moves=3, swap_threshold=0.15, trace=None):
    """Decide how the printed copy fills the gaps that exhibits would leave at the foot of pages.

    Tables taller than a page, and appendix tables taller than half a page, flow from where
    they fall (see simulate). For each exhibit that would move to the next page and leave at
    least `threshold` of a page empty, these remedies are tried, alone and in pairs, and the
    one that leaves fewest pages more than a fifth empty (a section's last page aside), then
    least empty space, is kept (the simpler one on a tie):

    - flow: a table taller than half a page starts where it falls and breaks between rows,
      when moving it whole would leave more than FLOW_GAP of the page empty;
    - float: up to `max_moves` paragraphs or lists after the exhibit (never a heading, never
      another exhibit) fill the space, and the block after them clears the float, so the
      exhibits keep their order and text never runs further ahead;
    - smaller: the tables on that page, and the exhibit if it is a table, are set with tighter
      rows, and the charts there, and the exhibit if it is a chart, are drawn smaller (each by
      at most `max_shrink`, and never below the height at which its text prints at 7 pt), as
      far as it takes for the exhibit to fit;
    - ahead: where the gap is at least `swap_threshold` of a page, the exhibit is printed ahead
      of the one short paragraph or list before it (a quarter of a page at most).

    A remedy is judged on the pages up to the one after the gap and must not add a page; the
    pages after it are handled in turn. A list passed as `trace` collects each exhibit's options
    and their scores. Returns {'order', 'floats', 'clears', 'shrink' ({block: svg height}),
    'compact', 'flow', 'flow_breaks' and 'head_breaks' (predictions only: no break is forced from
    them), 'keeps' (heading groups kept on one page, see _keep_groups), 'keep_next' (groups kept with
    the first rows of the table after them), 'forced' (empty: print_pdf adds a heading the PDF shows
    stranded), 'page_of', 'moves', 'shrunk', 'swaps', 'flowed', 'before', 'after', 'empty' (pages
    over MAX_EMPTY empty that are not a section's last)}.
    """
    page_h = page_h or _page_size()[1]
    n_blocks = len(blocks)
    flow0 = set(i for i, b in enumerate(blocks) if _is_table(b) and (b['h'] > page_h + 0.5 or ('appx' in b.get('cls', '') and b['h'] > page_h / 2.0)))
    state = {'order': list(range(n_blocks)), 'floats': set(), 'clears': set(), 'shrink': {}, 'compact': set(), 'flow': flow0}
    handled, moves, shrunk, swaps, flowed = set(), [], [], [], []

    def keeps_of(st):
        return _keep_groups(blocks, page_h, st['order'], st['floats'], st['clears'], st['flow'])

    def run_sim(st):
        keeps = keeps_of(st)
        return simulate(blocks, page_h, st['shrink'], st['floats'], st['clears'], st['order'], st['compact'], st['flow'], keeps,
                        _lead_into_flow(blocks, keeps, st['order'], st['flow']))
    long0 = set(i for i, b in enumerate(blocks) if _is_table(b) and 'long' in b.get('cls', '').split())
    keeps0 = _keep_groups(blocks, page_h, flow=long0)
    before = simulate(blocks, page_h, flow=long0, keeps=keeps0, keep_next=_lead_into_flow(blocks, keeps0, flow=long0))
    sim = run_sim(state)
    for _ in range(2 * n_blocks + 10):
        # An exhibit is looked at again only if earlier changes have moved its gap.
        ev = next(((i, g) for i, g in sim['pushed'] if g >= threshold * page_h and (i, round(g)) not in handled), None)
        if ev is None:
            break
        i, g = ev
        handled.add((i, round(g)))
        order = state['order']
        pos = order.index(i)
        prev = order[pos - 1] if pos else None
        upto = sim['page_of'].get(prev, 1) + 1
        base = _score(sim, page_h, upto, blocks, order)

        def floated(st, n):
            run = []
            for q in st['order'][pos + 1:pos + 1 + max_moves]:
                if _kind(blocks[q]) not in MOVABLE:
                    break
                run.append(q)
            if len(run) < n:
                return None
            after = st['order'].index(run[n - 1]) + 1
            return dict(st, floats=st['floats'] | {i}, clears=st['clears'] | ({st['order'][after]} if after < n_blocks else set()))

        def floor(q):
            b = blocks[q]
            return max(b['svg'] * (1 - max_shrink), min(b.get('minh') or 0.0, b['svg']))

        def smaller(st, sm):
            """Charts on the page drawn smaller, or the table set tighter, so that exhibit i fits where it now falls."""
            gi = next((gg for q, gg in sm['pushed'] if q == i), None)
            if gi is None:
                return None
            o = st['order']
            pi = o.index(i)
            pv = o[pi - 1] if pi else None
            page = sm['page_of'].get(pv, 1)
            out = dict(st)
            on_page = [q for q in o[:pi] if sm['page_of'].get(q) == page] + [i]
            tables = [q for q in on_page if blocks[q].get('rows') and not blocks[q].get('svg') and q not in st['compact']
                      and q not in st['flow']]
            charts = [q for q in on_page if blocks[q].get('svg')]
            gap_before = max(blocks[pv]['mb'], blocks[i]['mt']) if pv is not None else 0.0
            over = blocks[i]['h'] + gap_before - gi + 2 - (blocks[i]['svg'] - st['shrink'][i] if i in st['shrink'] else 0.0) \
                - (_compact_px(blocks[i]) * len(blocks[i].get('rows') or []) if i in st['compact'] else 0.0)
            if _is_table(blocks[i]) and MEDIUM_TABLE_ROWS <= len(blocks[i]['rows']) <= LONG_TABLE_ROWS:
                # Keep a little room for print fragmentation before choosing a compact, unsplit table.
                over += 8.0
            saved = 0.0
            for q in tables:
                if saved >= over:
                    break
                out['compact'] = out['compact'] | {q}
                saved += _compact_px(blocks[q]) * len(blocks[q]['rows'])
            over -= saved
            allowed = {q: max(st['shrink'].get(q, blocks[q]['svg']) - floor(q), 0.0) for q in charts}
            room = sum(allowed.values())
            if over > 0 and charts and over <= room:
                trial = dict(st['shrink'])
                for q in charts:
                    if allowed[q] > 0:
                        trial[q] = st['shrink'].get(q, blocks[q]['svg']) - over * allowed[q] / room
                out['shrink'] = trial
            elif over > 0:
                return None
            return out if (out['compact'] != st['compact'] or out['shrink'] != st['shrink']) else None

        def ahead(st):
            # Only past one short paragraph or list (a quarter of a page at most), so the exhibit stays beside its text.
            if prev is None or _kind(blocks[prev]) not in MOVABLE or g < swap_threshold * page_h or prev in st['floats'] \
                    or blocks[prev]['h'] > 0.25 * page_h:
                return None
            o = st['order']
            return dict(st, order=o[:pos - 1] + [i, prev] + o[pos + 1:])

        def flowing(st):
            # A long table (more than LONG_TABLE_ROWS rows) taller than half a page may break between rows when moving it
            # whole leaves FLOW_GAP empty; a table of MEDIUM_TABLE_ROWS to LONG_TABLE_ROWS rows flows only when moving it
            # whole leaves more than NEAR_BLANK empty and no whole-table remedy avoids that.
            if not _is_table(blocks[i]) or i in st['flow'] or blocks[i]['h'] <= page_h / 2.0 or g <= FLOW_GAP * page_h \
                    or len(blocks[i].get('rows') or []) <= LONG_TABLE_ROWS:
                return None
            return dict(st, flow=st['flow'] | {i})

        def medium_flowing(st):
            nrows = len(blocks[i].get('rows') or [])
            if not _is_table(blocks[i]) or i in st['flow'] or not (MEDIUM_TABLE_ROWS <= nrows <= LONG_TABLE_ROWS) \
                    or g <= NEAR_BLANK * page_h:
                return None
            return dict(st, flow=st['flow'] | {i})

        def near_count(sm, ord_):
            return len([p for p, _ in empty_pages(sm, blocks, page_h, ord_, NEAR_BLANK) if p <= upto])

        cands = [((0, 0), 'flow', flowing(state))]
        for n in range(1, max_moves + 1):
            cands.append(((0, n), 'float', floated(state, n)))
        cands.append(((1, 0), 'smaller', smaller(state, sim)))
        ah = ahead(state)
        cands.append(((2, 0), 'ahead', ah))
        if ah:
            cands.append(((3, 0), 'ahead+smaller', smaller(ah, run_sim(ah))))
        for n in range(1, max_moves + 1):
            fl = floated(state, n)
            if fl:
                cands.append(((3, n), 'float+smaller', smaller(fl, run_sim(fl))))
        scored = []
        base_near = near_count(sim, order)
        for rank, name, st in cands:
            if st is None:
                continue
            s2 = run_sim(st)
            sc = _score(s2, page_h, upto, blocks, st['order'])
            if s2['pages'] <= sim['pages'] and (sc < base or near_count(s2, st['order']) < base_near):
                scored.append((sc, rank, name, st, s2))
        mf = medium_flowing(state)
        if mf is not None and not any(near_count(s2, st['order']) == 0 for _, _, _, st, s2 in scored):
            cands.append(((4, 0), 'flow', mf))
            s2 = run_sim(mf)
            sc = _score(s2, page_h, upto, blocks, mf['order'])
            if s2['pages'] <= sim['pages'] and (sc < base or near_count(s2, mf['order']) < base_near):
                scored.append((sc, (4, 0), 'flow', mf, s2))
        if trace is not None:
            trace.append({'exhibit': blocks[i].get('id') or i, 'gap_px': round(g, 1), 'base': base,
                          'options': [(name, _score(run_sim(st), page_h, upto, blocks, st['order']) if st else None) for _, name, st in cands]})
        if not scored:
            continue
        # Among the remedies that help, pages over NEAR_BLANK empty rank first; near-equal results go to the simpler remedy.
        _, rank, name, new, sim = min(scored, key=lambda t: (t[0][0], near_count(t[4], t[3]['order']), t[0][1], round(t[0][2], 2), t[1], t[0][2]))
        label = blocks[i].get('id') or i
        if new['flow'] != state['flow']:
            flowed.append({'exhibit': label, 'gap_px': round(g, 1)})
        if new['floats'] != state['floats']:
            moves.append({'exhibit': label, 'blocks_ahead': rank[1], 'gap_px': round(g, 1)})
        if new['shrink'] != state['shrink'] or new['compact'] != state['compact']:
            shrunk.append({'exhibit': label, 'gap_px': round(g, 1)})
        if new['order'] != state['order']:
            swaps.append({'exhibit': label, 'gap_px': round(g, 1)})
        state = new
    return {'order': state['order'], 'floats': sorted(state['floats']), 'clears': sorted(state['clears']), 'shrink': state['shrink'],
            'compact': sorted(state['compact']), 'flow': sorted(state['flow']), 'flow_breaks': sorted(sim['flow_breaks']),
            'head_breaks': sorted(sim['head_breaks']), 'keeps': keeps_of(state),
            'keep_next': sorted(_lead_into_flow(blocks, keeps_of(state), state['order'], state['flow'])), 'forced': [],
            'page_of': {int(k): v for k, v in sim['page_of'].items()}, 'y_of': {int(k): round(v, 1) for k, v in sim['y_of'].items()}, 'moves': moves, 'shrunk': shrunk, 'swaps': swaps, 'flowed': flowed,
            'before': {'pages': before['pages'], 'gaps': [round(x, 1) for x in before['gaps']]},
            'after': {'pages': sim['pages'], 'gaps': [round(x, 1) for x in sim['gaps']]},
            'empty': empty_pages(sim, blocks, page_h, state['order'])}


CHROME_LOCK = os.path.join(tempfile.gettempdir(), 'investmentideas-chrome.lock')
CHROME_LOCK_WAIT = 1800    # seconds to wait for another process's Chrome before starting anyway


def _run_chrome(cmd, timeout):
    """Run headless Chrome: one launch at a time on this machine (a lock file, so that many test suites or prints at once do not
    starve each other), and once more when Chrome crashes on its way out ("Teardown watchdog expired", or a signal) without
    writing what it was asked for. The timeout counts from the launch, not from the wait for the lock."""
    try:
        import fcntl
    except ImportError:                        # not on a POSIX system: no lock
        fcntl = None
    handle = None
    if fcntl is not None:
        try:
            handle = open(CHROME_LOCK, 'a')
            waited = 0.0
            while True:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if waited >= CHROME_LOCK_WAIT:
                        break
                    time.sleep(0.5)
                    waited += 0.5
        except OSError:
            handle = None
    try:
        for attempt in (1, 2):
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            if attempt == 1 and _chrome_crashed(proc) and not _chrome_wrote(cmd, proc):
                # a fresh profile folder: the crashed one may still hold its lock
                cmd = [a + '-retry' if a.startswith('--user-data-dir=') else a for a in cmd]
                continue
            return proc
        return proc
    finally:
        if handle is not None:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            finally:
                handle.close()


def _chrome_crashed(proc):
    """True when Chrome died rather than failed: a signal, or its teardown watchdog."""
    return proc.returncode < 0 or 'watchdog' in (proc.stderr or '').lower()


def _chrome_wrote(cmd, proc):
    """True when Chrome produced what the command asked for: the PDF (--print-to-pdf) or the DOM (--dump-dom)."""
    for a in cmd:
        if a.startswith('--print-to-pdf='):
            out = Path(a.split('=', 1)[1])
            return out.exists() and out.stat().st_size >= 100
    return bool((proc.stdout or '').strip())


def _chrome_cmd(exe, profile, offline, budget_ms, fonts=False):
    """The headless Chrome command. offline=True blocks every host name (no request leaves the machine); with fonts=True
    the two Google Fonts hosts are let through, and no other: the page's content security policy, which allows no
    request but to those two, holds as well."""
    cmd = [exe, '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
           '--virtual-time-budget=%d' % budget_ms, '--user-data-dir=%s' % profile]
    if offline:
        cmd.append('--host-resolver-rules=MAP * ~NOTFOUND' + ''.join(', EXCLUDE %s' % h for h in (FONT_HOSTS if fonts else ())))
    if platform.system() == 'Linux' and hasattr(os, 'geteuid') and os.geteuid() == 0:
        cmd.append('--no-sandbox')   # Chrome refuses to run as root with its sandbox on
    elif os.environ.get('INVESTMENTIDEAS_CHROME_OUTER_SANDBOX') == '1':
        # The caller already runs this process tree inside an operating-system sandbox, and macOS sandboxes cannot
        # nest, so Chrome's own sandbox cannot start (it exits -5). The outer sandbox confines Chrome instead. Set only
        # by a wrapper that applies that outer sandbox.
        cmd.append('--no-sandbox')
    return cmd


def _measure_page(page):
    """(the measuring copy of the page, its blocks): print styles applied at the column's width, the page's content
    security policy kept and widened only for the measuring script, which carries a one-time nonce."""
    width, _ = _page_size()
    head, lines, tail = _split_main(page)
    css_fix = '<style>main{width:%.2fpx!important;max-width:none!important;margin:0!important;padding:0!important}body{margin:0!important}</style>' % width
    nonce = os.urandom(12).hex()
    script_src = "; script-src 'nonce-%s'" % nonce
    probe = (head + '\n'.join(lines) + tail)
    csp = re.compile(r'(<meta http-equiv="Content-Security-Policy" content=")([^"]*)(")')
    if csp.search(probe):
        probe = csp.sub(lambda m: m.group(1) + re.sub(r'(?:;\s*)?script-src[^;]*', '', m.group(2)) + _esc(script_src) + m.group(3), probe, count=1)
    else:
        probe = probe.replace('<head>', '<head><meta http-equiv="Content-Security-Policy" content="%s">' % _esc(CSP + script_src), 1)
    probe = probe.replace('@media print{', '@media all{').replace('</head>', css_fix + '</head>', 1)
    probe = probe.replace('</body>', '<script nonce="%s">%s</script></body>' % (nonce, MEASURE_JS), 1)
    return probe, lines


def measure_blocks(page, chrome, *, offline=True, fonts=False, timeout=180, budget_ms=9000, profile=None, faces=None):
    """Each top-level block's height at the printed width, measured by Chrome with the print styles applied.

    The page is rendered from report_html's own output, in a temporary copy that keeps its content
    security policy: the policy is widened only to run the measuring script, named by a one-time
    nonce, so no script in the page itself can run. Chrome runs offline by default; fonts=True lets it
    fetch the linked Google Fonts and nothing else. The script asks for each face the page uses and
    waits for document.fonts.ready, so the blocks are measured in the face that prints. `profile` is the
    Chrome profile folder (a print that follows can share its cache); a list given as `faces` receives
    the web font faces that loaded, as [family, weight, style]."""
    probe, lines = _measure_page(page)
    with tempfile.TemporaryDirectory(prefix='report-measure-') as tmp:
        path = Path(tmp) / 'measure.html'
        path.write_text(probe, encoding='utf-8')
        cmd = _chrome_cmd(chrome, str(profile or Path(tmp) / 'profile'), offline, budget_ms, fonts) + [
            '--window-size=1200,2000', '--dump-dom', path.as_uri()]
        try:
            proc = _run_chrome(cmd, timeout)
        except (subprocess.TimeoutExpired, OSError):
            return None
    m = re.search(r'<pre id="__measure">(.*?)</pre>', proc.stdout or '', re.S)
    if not m:
        return None
    f = re.search(r'<pre id="__fonts">(.*?)</pre>', proc.stdout or '', re.S)
    if faces is not None and f:
        faces.extend(json.loads(_html.unescape(f.group(1))))
    blocks = json.loads(_html.unescape(m.group(1)))
    return blocks if len(blocks) == len(lines) else None


def _number_contents(page, pages):
    """The page with each contents entry's page number written in (pages: {heading id: page}); entries not in `pages`
    get none. The numbers sit in an absolutely placed span, so writing them cannot move anything on the page."""
    m = re.search(r'<nav\b[^>]*class="toc"[^>]*>.*?</nav>', page, re.S)
    if not m or not pages:
        return page
    nav = re.sub(r'<a href="#([^"]+)">(.*?)</a>', lambda a: '<a href="#%s">%s%s</a>' % (
        a.group(1), a.group(2), ('<span class="pg">%d</span>' % pages[a.group(1)]) if a.group(1) in pages else ''), m.group(0))
    return page[:m.start()] + nav + page[m.end():]


def planned_pages(page, plan):
    """{heading id: page} as the layout plan predicts them, for the headings the contents list links to. A prediction
    only: print_pdf writes the pages it reads back from the printed PDF."""
    _, lines, _ = _split_main(page)
    page_of = plan.get('page_of') or {}
    out = {}
    for n, ln in enumerate(lines):
        m = re.match(r'^<h2 id="([^"]+)"', ln)
        if m and n in page_of:
            out[m.group(1)] = page_of[n]
    return out


def print_copy(page, plan, pages=None):
    """The page with the planned print rules: floated exhibits, the blocks that clear them, smaller charts, tables that flow
    (or that are kept whole), and, when `pages` ({heading id: page}) is given, the page of each section in the contents list.

    Each block gets a data-pb index so the rules can name it; the rules apply in print only. The
    blocks keep their order except where the plan prints an exhibit ahead of the paragraph before it.
    Each group in plan['keeps'] (a heading with the short block it introduces) is wrapped in a
    <div class="pb-keep">, which Chrome keeps on one page; a table that flows keeps its first
    FLOW_MIN_ROWS rows together. No page break is forced from the plan's prediction: only the blocks in
    plan['forced'] (a heading the printed PDF showed alone at a page's foot) open a page.
    Without `pages` the contents list has no page numbers: print_pdf reads them from the printed PDF.
    """
    head, lines, tail = _split_main(page)
    tagged = [re.sub(r'^<([a-z0-9]+)', lambda m: '<%s data-pb="%d"' % (m.group(1), n), ln, count=1) for n, ln in enumerate(lines)]
    if pages:
        tagged = [_number_contents(ln, pages) if ln.startswith('<nav data-pb') and 'class="toc"' in ln else ln for ln in tagged]
    order = list(plan.get('order', range(len(lines))))
    starts = {}
    for g in plan.get('keeps') or []:
        at = order.index(g[0]) if g and g[0] in order else -1
        if at >= 0 and order[at:at + len(g)] == list(g):
            starts[g[0]] = list(g)
    nexts = set(plan.get('keep_next') or [])
    out, pos = [], 0
    while pos < len(order):
        i = order[pos]
        if i in starts:
            out.append('<div class="pb-keep%s">' % (' pb-next' if i in nexts else '') + ''.join(tagged[j] for j in starts[i]) + '</div>')
            pos += len(starts[i])
        else:
            out.append(tagged[i])
            pos += 1
    rules = ['[data-pb="%d"]{float:left;width:100%%}' % i for i in plan['floats']]
    rules += ['[data-pb="%d"]{clear:both}' % i for i in plan['clears']]
    rules += ['[data-pb="%d"]>svg{max-height:%.1fpx!important}' % (i, px) for i, px in sorted(plan['shrink'].items())]
    rules += ['[data-pb="%d"].exhibit{margin:8pt 0}[data-pb="%d"].chart>svg{margin-top:2px}'
              '[data-pb="%d"].exhibit>.ex-src{margin-top:3px}' % (i, i, i) for i in plan.get('tight_frames', ())]
    rules += ['[data-pb="%d"] td,[data-pb="%d"] tbody th{padding-top:%s!important;padding-bottom:%s!important}' % (
        i, i, *(('1.5pt', '1.5pt') if re.match(r'^<figure class="[^"]*\bappx\b', lines[i])
                else (('2.5pt', '2.5pt') if 'class="table wide"' in lines[i] or re.search(r'\bwide\b', lines[i].split('>', 1)[0]) else ('3pt', '3pt'))))
        for i in plan.get('compact', [])]
    flow = set(plan.get('flow', []))
    # !important: the print style's .exhibit.long{break-inside:auto} is more specific than an attribute selector
    rules += ['[data-pb="%d"]{break-inside:auto!important}[data-pb="%d"] tr{break-inside:avoid}'
              '[data-pb="%d"] tbody>tr:nth-child(-n+%d){break-after:avoid}'
              '[data-pb="%d"] tbody>tr:nth-last-child(-n+%d):not(:last-child){break-after:avoid}' % (
                  i, i, i, FLOW_MIN_ROWS - 1, i, FLOW_MIN_ROWS) for i in sorted(flow)]
    rules += ['[data-pb="%d"]{break-before:page}' % i for i in sorted(plan.get('forced') or [])]
    if starts:
        rules.append('.pb-keep{break-inside:avoid}.pb-next{break-after:avoid}')
    rules += ['[data-pb="%d"]{break-inside:avoid!important}' % n for n, ln in enumerate(lines)
              if n not in flow and re.match(r'^<figure class="[^"]*\blong\b', ln)]
    if rules:
        head = head.replace('</head>', '<style>@media print{%s}</style></head>' % ''.join(rules), 1)
    return head + '\n'.join(out) + tail


def _relative_pdf_links(pdf_path, base_dir):
    """Rewrite each file: link in the PDF as a path relative to the folder the page was printed from (the file name of
    the Excel model, for one), in place and at the same byte length, so no local folder name stays in the PDF."""
    data = Path(pdf_path).read_bytes()
    bases = []
    for p in (Path(base_dir).absolute(), Path(base_dir).resolve()):
        u = p.as_uri().rstrip('/') + '/'
        for v in (u, u.replace('file:///private/', 'file:///', 1)):
            b = v.encode('ascii', 'replace')
            if b not in bases:
                bases.append(b)
    bases.sort(key=len, reverse=True)
    count = [0]

    def fix(m):
        uri = m.group(2)
        rel = None
        for b in bases:
            if uri.startswith(b):
                rel = uri[len(b):]
                break
        if rel is None:
            rel = re.split(rb'/', uri.split(b'#')[0])[-1]
        rel = rel or b'#'
        new = m.group(1) + b'(' + rel + b')'
        count[0] += 1
        return new + b' ' * (len(m.group(0)) - len(new))
    out = re.sub(rb'(/URI\s*)\((file:(?:[^()\\]|\\.)*)\)', fix, data)
    if out != data:
        Path(pdf_path).write_bytes(out)
    return count[0]


MAX_PRINTS = 4            # Chrome prints a report at most this many times to settle its layout and contents page numbers


def _print_score(read):
    """A printed copy's measured result, better when smaller: pages more than NEAR_BLANK empty mid-section, section
    headings left at the foot of a page, pages, pages over MAX_EMPTY empty mid-section, then the sum of squared gaps on
    every page but the last."""
    return (len([g for _, g in read['empty'] if g > NEAR_BLANK]), len(read.get('stranded') or []), read['pages'], len(read['empty']),
            round(sum(g * g for g in read['gaps'][:-1]), 4))


def _blank_before(page, forced, read):
    """The forced breaks (block indices of headings) that left the page before them more than NEAR_BLANK empty, as printed."""
    _, lines, _ = _split_main(page)
    out = set()
    for i in forced:
        m = re.match(r'^<h[1-6] id="([^"]+)"', lines[i]) if 0 <= i < len(lines) else None
        p = read['sections'].get(m.group(1)) if m else None
        if p and p >= 2 and read['gaps'][p - 2] > NEAR_BLANK:
            out.add(i)
    return out


def _heading_blocks(page, ids):
    """The block index of each section heading named in ids, in the page written by render_report."""
    _, lines, _ = _split_main(page)
    out = set()
    for n, ln in enumerate(lines):
        m = re.match(r'^<h[1-6] id="([^"]+)"', ln)
        if m and m.group(1) in ids:
            out.add(n)
    return out


def _correction(blocks, plan, page, read):
    """Where the printed PDF departs from the plan: {block: px} for the first exhibit or heading (in print order) that
    printed a page later than planned, the room the plan left after it on its planned page plus one pixel, so that the
    plan, told it does not fit there, finds a remedy for the gap it leaves. None when no exhibit or heading moved."""
    _, lines, _ = _split_main(page)
    actual = {}
    for n, ln in enumerate(lines):
        m = re.match(r'^<h2 id="([^"]+)"', ln)
        if m and m.group(1) in read['sections']:
            actual[n] = read['sections'][m.group(1)]
        m = re.match(r'^<figure class="[^"]*" id="exhibit-(\d+)"', ln)
        if m and int(m.group(1)) in read['exhibits']:
            actual[n] = read['exhibits'][int(m.group(1))]
    page_h = _page_size()[1]
    for i in plan['order']:
        if i in actual and i in plan['page_of'] and actual[i] != plan['page_of'][i]:
            if actual[i] > plan['page_of'][i] and i in plan.get('y_of', {}):
                return {i: max(page_h - plan['y_of'][i], 0.0) + 1.0}
            return None
    return None


def _padded(blocks, pads, order):
    """The blocks with extra space above those in `pads`, beyond any margin collapsing with the block before."""
    out = [dict(b) for b in blocks]
    for i, px in pads.items():
        pos = order.index(i)
        prev_mb = blocks[order[pos - 1]]['mb'] if pos else 0.0
        out[i]['mt'] = max(blocks[i]['mt'], prev_mb) + px
    return out


def _tighten_near_blanks(blocks, plan, page, read, tried, max_miss=NEAR_MISS, max_shrink=MAX_SHRINK):
    """When the printed PDF has a page more than NEAR_BLANK empty mid-section and an exhibit opens the next page:
    if that exhibit missed the gap by at most `max_miss` of a page, compact table rows or shrink charts. When a chart
    would still miss, try tighter spacing around the exhibits involved. If a table of at least MEDIUM_TABLE_ROWS rows
    cannot fit whole but its header and first FLOW_MIN_ROWS rows fit, let it flow. None when nothing changes."""
    near = [(p, g) for p, g in (read.get('empty') or []) if g > NEAR_BLANK]
    if not near:
        return None
    _, lines, _ = _split_main(page)
    by_num, appx_titles = {}, []
    for n, ln in enumerate(lines):
        m = re.match(r'^<figure class="[^"]*" id="exhibit-(\d+)"', ln)
        if m:
            by_num[int(m.group(1))] = n
        elif re.match(r'^<figure class="[^"]*\bappx\b', ln):
            mt = re.search(r'<p class="ex-title">(.*?)</p>', ln)
            if mt:
                appx_titles.append((_html.unescape(re.sub(r'<[^>]+>', '', mt.group(1))).strip(), n))
    page_h = _page_size()[1]
    new_shrink = dict(plan.get('shrink') or {})
    new_compact = set(plan.get('compact') or [])
    tight_frames = set(plan.get('tight_frames') or [])
    new_flow = set(plan.get('flow') or [])
    shrunk_list = list(plan.get('shrunk') or [])
    flowed_list = list(plan.get('flowed') or [])
    changed = False

    def floor(q):
        b = blocks[q]
        return max(b['svg'] * (1 - max_shrink), min(b.get('minh') or 0.0, b['svg']))

    def cur_height(q):
        b = blocks[q]
        return b['h'] - (b['svg'] - new_shrink[q] if q in new_shrink else 0.0) \
            - (_compact_px(b) * len(b.get('rows') or []) if q in new_compact else 0.0)

    opens_ex = read.get('opens_exhibit') or {}
    first_lns = read.get('first_lines') or {}
    ex_pages = read.get('exhibits') or {}
    for p, g in near:
        i = None
        if (p + 1) in opens_ex:
            i = by_num.get(opens_ex[p + 1])
        elif (p + 1) in first_lns:
            fl = first_lns[p + 1]
            i = next((idx for title, idx in appx_titles if title and fl.startswith(title[:28])), None)
        if i is None or _kind(blocks[i]) != 'fig':
            continue
        gap_px = g * page_h
        on_prev = [by_num[num] for num, pg in sorted(ex_pages.items()) if pg == p and num in by_num and by_num[num] != i]
        cur_hi = cur_height(i)
        raw_miss = max(cur_hi + blocks[i]['mt'] - gap_px, 0.0)
        if cur_hi - gap_px <= max_miss * page_h and (p, i, 'tighten') not in tried:
            need = raw_miss + 14.0
            saved = 0.0
            cand_compact = set(new_compact)
            cand_shrink = dict(new_shrink)
            for q in [i] + on_prev:
                if saved >= need:
                    break
                if _is_table(blocks[q]) and q not in cand_compact and q not in new_flow:
                    cand_compact.add(q)
                    saved += _compact_px(blocks[q]) * len(blocks[q]['rows'])
            rem = need - saved
            if rem > 0 and blocks[i].get('svg'):
                allow_i = max(cand_shrink.get(i, blocks[i]['svg']) - floor(i), 0.0)
                take = min(rem, allow_i)
                if take > 0:
                    cand_shrink[i] = cand_shrink.get(i, blocks[i]['svg']) - take
                    saved += take
                    rem -= take
            if rem > 0:
                charts = [q for q in on_prev if blocks[q].get('svg')]
                allowed = {q: max(cand_shrink.get(q, blocks[q]['svg']) - floor(q), 0.0) for q in charts}
                room = sum(allowed.values())
                if room > 0:
                    scale = min(1.0, rem / room)
                    for q in charts:
                        if allowed[q] > 0:
                            cand_shrink[q] = cand_shrink.get(q, blocks[q]['svg']) - scale * allowed[q]
                            saved += scale * allowed[q]
            frames = set()
            if blocks[i].get('svg') and saved < need:
                # The chart may already be close to its 7 pt floor. Try reducing the
                # whitespace around the affected charts and judge the retry by its PDF.
                frames = ({i} | set(on_prev)) - tight_frames
            if frames or (saved > 0.5 and (saved >= raw_miss + 2.0 or (raw_miss == 0.0 and saved >= 6.0))):
                new_compact, new_shrink = cand_compact, cand_shrink
                tight_frames.update(frames)
                tried.add((p, i, 'tighten'))
                shrunk_list.append({'exhibit': blocks[i].get('id') or i, 'gap_px': round(gap_px, 1)})
                changed = True
                continue
        nrows = len(blocks[i].get('rows') or [])
        if _is_table(blocks[i]) and i not in new_flow and nrows >= MEDIUM_TABLE_ROWS and (p, i, 'flow') not in tried:
            rows = blocks[i]['rows']
            first_piece = rows[0][0] + sum(r[1] for r in rows[:FLOW_MIN_ROWS]) + blocks[i]['mt']
            if first_piece <= gap_px:
                new_flow.add(i)
                tried.add((p, i, 'flow'))
                flowed_list.append({'exhibit': blocks[i].get('id') or i, 'gap_px': round(gap_px, 1)})
                changed = True
    if not changed:
        return None
    keeps = _keep_groups(blocks, page_h, plan['order'], set(plan.get('floats') or ()), set(plan.get('clears') or ()), new_flow)
    keep_next = sorted(_lead_into_flow(blocks, keeps, plan['order'], new_flow))
    sim = simulate(blocks, page_h, new_shrink, set(plan.get('floats') or ()), set(plan.get('clears') or ()), plan['order'],
                   new_compact, new_flow, keeps, keep_next)
    return dict(plan, shrink=new_shrink, compact=sorted(new_compact), tight_frames=sorted(tight_frames),
                flow=sorted(new_flow), keeps=keeps, keep_next=keep_next,
                shrunk=shrunk_list, flowed=flowed_list, page_of={int(k): v for k, v in sim['page_of'].items()},
                y_of={int(k): round(v, 1) for k, v in sim['y_of'].items()},
                after={'pages': sim['pages'], 'gaps': [round(x, 1) for x in sim['gaps']]})


def print_pdf(html_path, pdf_path=None, *, chrome=None, offline=True, fonts=False, layout=True, timeout=180, budget_ms=9000):
    """Print the page to PDF with headless Chrome. Returns a PrintResult; never raises when Chrome is absent.

    layout=True runs the layout pass first (measure, paginate, fill gaps; see the module
    notes) on pages written by render_report, and prints the rearranged copy, written in a
    temporary folder; the HTML file itself is not changed and nothing is written beside it.
    offline=True blocks every network request, and the page then prints in its fallback serif in
    place of Spectral. fonts=True (what a real run asks for) lets Chrome reach the two Google Fonts
    hosts and no other, so the PDF is set in Spectral: the layout pass asks for each face and waits
    for document.fonts.ready before it measures, the print shares its cache, and the PDF's own font
    list is read to confirm that Spectral is embedded. If it is not (the fonts could not be fetched),
    the print stands in the fallback serif and the note says so. Tests and offline runs pass neither
    and stay offline. offline=False lifts every block. Links to local files (the Excel model) are
    written into the PDF relative to its folder.

    The printed PDF is read back. The contents list's page numbers are the pages its headings
    printed on: Chrome prints, the pages are read, the numbers are written and the report is
    printed again until the numbers it carries are the pages it prints (at most MAX_PRINTS
    prints; the numbers sit where they cannot move anything). If the PDF shows a page more than
    a fifth empty mid-section and an exhibit or heading printed later than planned, the layout
    pass plans again from that break. If multi-paragraph floats still leave mid-section gaps,
    try a layout that floats at most one paragraph or list per exhibit. The better measured
    print is kept. Where the pages cannot be read or do not settle, the contents list omits
    page numbers. result.printed holds what the kept PDF shows (see read_print) and 'prints'.
    """
    html_path = Path(html_path).resolve()
    pdf_path = Path(pdf_path) if pdf_path else html_path.with_suffix('.pdf')
    exe = chrome or find_chrome()
    if not exe:
        return PrintResult(ok=False, pdf=None, note='PDF skipped: no Chrome or Chromium found (looked for %s). The HTML is complete; print it from a browser '
                                                    '(a browser\'s own print writes the link to the Excel model as the full local path of the file, folders '
                                                    'and all; print_pdf writes it relative to the PDF).' % ', '.join(CHROME_CANDIDATES))
    page = html_path.read_text(encoding='utf-8')
    plan, blocks, first_plan = None, None, None
    faces = []
    with tempfile.TemporaryDirectory(prefix='report-print-') as tmp:
        source = Path(tmp) / html_path.name
        profile = Path(tmp) / 'profile'            # measuring and printing share it, and so the fonts' cache
        structured = '<main>\n' in page and '\n</main>' in page
        if layout and structured:
            blocks = measure_blocks(page, exe, offline=offline, fonts=fonts, timeout=timeout, budget_ms=budget_ms, profile=profile,
                                    faces=faces)
            if blocks:
                plan = first_plan = plan_layout(blocks)

        def render(pl, pages):
            if pl is not None:
                return print_copy(page, pl, pages)
            return _number_contents(page, pages) if pages else page

        def chrome_print(html, k):
            source.write_text(html, encoding='utf-8')
            out = Path(tmp) / ('print-%d.pdf' % k)
            cmd = _chrome_cmd(exe, str(profile), offline, budget_ms, fonts) + ['--no-pdf-header-footer', '--print-to-pdf=%s' % out, source.as_uri()]
            try:
                proc = _run_chrome(cmd, timeout)
            except subprocess.TimeoutExpired:
                return None, 'PDF skipped: Chrome did not finish within %d seconds' % timeout
            except OSError as exc:
                return None, 'PDF skipped: Chrome could not start (%s)' % exc.__class__.__name__
            # A crash on Chrome's way out after the PDF is written leaves a good PDF: it is kept.
            if (proc.returncode != 0 and not (_chrome_crashed(proc) and out.exists())) or not out.exists() or out.stat().st_size < 100:
                tail = ' '.join((proc.stderr or '').strip().splitlines()[-2:])[:300]
                return None, 'PDF skipped: Chrome exited with %s. %s' % (proc.returncode, tail)
            with open(out, 'rb') as fh:
                if fh.read(5) != b'%PDF-':
                    return None, 'PDF skipped: Chrome wrote something that is not a PDF'
            return out, None

        def score_attempt(attempt):
            read = attempt['read']
            return (read is None, _print_score(read) if read is not None else (), not attempt['settled'], attempt['k'])

        has_toc = bool(re.search(r'<nav\b[^>]*class="toc"', page))
        attempts, replanned, refused, tried_tighten = [], None, set(), set()
        tried_shorter_floats = False
        cur_plan, cur_pages = plan, (planned_pages(page, plan) if plan is not None else None) or None
        final = None
        for k in range(MAX_PRINTS + 1):
            html = render(cur_plan, cur_pages)
            out, err = chrome_print(html, k)
            if err:
                usable = [a for a in attempts if a['settled'] or not a['pages']]
                if not usable:
                    return PrintResult(ok=False, pdf=None, note=err)
                final = min(usable, key=score_attempt)
                break
            read = read_print(out, html)
            want = None
            if read is not None and has_toc and read['contents'] and all(sid in read['sections'] for sid in read['contents']):
                want = {sid: read['sections'][sid] for sid in read['contents']}
            settled = (cur_pages or None) == want if has_toc else True
            if read is None:
                settled = not cur_pages                   # unreadable: only a copy without numbers can stand
            att = {'k': k, 'pdf': out, 'plan': cur_plan, 'pages': cur_pages, 'read': read, 'settled': settled, 'want': want}
            attempts.append(att)
            if k == MAX_PRINTS:                           # the copy without page numbers, when they did not settle
                final = att
                break
            left = MAX_PRINTS - (k + 1)
            if cur_plan is not None and read is not None and cur_plan.get('forced') and left >= 1:
                blank = _blank_before(page, cur_plan['forced'], read)
                if blank:                                 # a forced break left a near-blank page: it is dropped, for good
                    refused |= blank
                    cur_plan = dict(cur_plan, forced=[i for i in cur_plan['forced'] if i not in blank])
                    cur_pages = want or cur_pages
                    continue
            if cur_plan is not None and read is not None and read.get('stranded') and left >= 1:
                fix = _heading_blocks(page, read['stranded']) - set(cur_plan.get('forced') or []) - refused
                if fix:                                   # the PDF shows a heading alone at a page's foot: it opens the next page
                    cur_plan = dict(cur_plan, forced=sorted(set(cur_plan.get('forced') or []) | fix))
                    cur_pages = want or cur_pages
                    continue
            if k == 0 and cur_plan is not None and read is not None and read['empty'] and left >= 2:
                pads = _correction(blocks, cur_plan, page, read)
                if pads:
                    new = plan_layout(_padded(blocks, pads, cur_plan['order']))
                    if any(new[x] != cur_plan[x] for x in ('order', 'floats', 'clears', 'shrink', 'compact', 'flow', 'keeps')):
                        replanned = {'page': read['empty'][0][0], 'share': read['empty'][0][1], 'block': next(iter(pads)),
                                     'px': round(next(iter(pads.values())), 1)}
                        cur_plan, cur_pages = new, planned_pages(page, new) or None
                        continue
            if cur_plan is not None and blocks is not None and read is not None and left >= (2 if has_toc else 1):
                tight = _tighten_near_blanks(blocks, cur_plan, page, read, tried_tighten)
                if tight is not None:
                    cur_plan = tight
                    cur_pages = want or cur_pages
                    continue
                if (read['empty'] and not tried_shorter_floats
                        and any(move['blocks_ahead'] > 1 for move in cur_plan['moves'])):
                    # Several paragraphs can fill the current page yet leave too little usable text for the next.
                    # Keep this alternative only if the resulting PDF scores better within the same print limit.
                    tried_shorter_floats = True
                    shorter = plan_layout(blocks, max_moves=1)
                    shorter['forced'] = list(cur_plan['forced'])
                    cur_plan = shorter
                    cur_pages = planned_pages(page, cur_plan) or None
                    continue
            best = min(attempts, key=score_attempt)
            if best['settled']:
                final = best
                break
            cur_plan = best['plan']
            cur_pages = best['want'] if left >= 1 else None   # the last resort prints no numbers
        if final is None:
            final = attempts[-1]
        shutil.copyfile(str(final['pdf']), str(pdf_path))
        _relative_pdf_links(pdf_path, tmp)
    plan, read = final['plan'], final['read']
    try:
        embedded = _PrintedPDF(pdf_path).font_names()
    except Exception:                      # a PDF this reader does not follow: the font list is unknown
        embedded = None
    house = bool(embedded) and any(n.split('-')[0] == HOUSE_SERIF for n in embedded)
    font_info = {'house': HOUSE_SERIF, 'requested': bool(fonts or not offline), 'embedded': embedded, 'house_embedded': house,
                 'loaded': [f for f in faces if f and f[0] == HOUSE_SERIF]}
    families = ', '.join(sorted(set(n.split('-')[0] for n in embedded or []))) or 'unknown'
    note = 'Printed with %s' % os.path.basename(exe)
    if read is not None:
        note += ', %d pages' % read['pages']
    if house:
        note += '; type: %s, from Google Fonts, embedded' % HOUSE_SERIF
    elif font_info['requested']:
        note += ('; type: %s could not be loaded from Google Fonts, so the PDF is set in the fallback serif (fonts in the PDF: %s)'
                 % (HOUSE_SERIF, families))
    else:
        note += '; type: printed offline, so the PDF is set in the fallback serif in place of %s (fonts in the PDF: %s)' % (HOUSE_SERIF, families)
    if plan:
        note += ('; layout pass: %d table(s) flow from where they fall, %d exhibit(s) floated so text fills the gap, charts or tables set '
                 'smaller for %d, %d exhibit(s) printed ahead of the paragraph before them (planned %d pages, %d without the pass)') % (
            len(plan['flow']), len(plan['moves']), len(plan['shrunk']), len(plan['swaps']), plan['after']['pages'], plan['before']['pages'])
        if replanned:
            note += ('; the first print left page %d %.0f%% empty mid-section, so the pass planned again from where Chrome broke the page (%s)'
                     % (replanned['page'], 100 * replanned['share'], 'kept' if plan is not first_plan else 'not kept: the first print measured better'))
    elif layout and structured:
        note += '; layout pass skipped (the page could not be measured), printed in reading order'
    elif layout:
        note += '; layout pass skipped (the page was not written by render_report), printed in reading order'
    if read is not None:
        if read['emptiest']:
            note += '; measured on the PDF, the emptiest page mid-section is page %d (%.0f%% empty)' % (read['emptiest'][0], 100 * read['emptiest'][1])
        if read['empty']:
            note += '; pages more than a fifth empty mid-section: %s' % ', '.join('%d (%.0f%%)' % (p, 100 * g) for p, g in read['empty'])
    if has_toc:
        if final['pages']:
            note += '; contents page numbers read from the PDF (%d print%s)' % (len(attempts), '' if len(attempts) == 1 else 's')
        else:
            note += '; contents page numbers left out: %s' % ('the PDF could not be read back' if read is None else 'the printed pages did not settle')
    if err:
        note += '; kept an earlier PDF after a print retry failed'
    runs = [{'score': _print_score(a['read']) if a['read'] else None, 'replanned': a['plan'] is not first_plan, 'settled': a['settled']} for a in attempts]
    printed = dict(read or {}, prints=len(attempts), numbered=bool(final['pages']), attempts=runs, kept=attempts.index(final))
    if read is None:
        printed = {'prints': len(attempts), 'numbered': False, 'attempts': runs, 'kept': attempts.index(final)}
    if plan:
        plan = dict(plan, planned_empty=plan['empty'], empty=list(read['empty']) if read is not None else plan['empty'], replanned=replanned,
                    refused=sorted(refused))
        if refused:
            note += '; %d forced page break(s) dropped because they left the page before them near blank' % len(refused)
    return PrintResult(ok=True, pdf=str(pdf_path), note=note, layout=plan, printed=printed, fonts=font_info)


__all__ = ['render_report', 'render_body', 'write_report', 'parse', 'number_exhibits', 'group_exhibits', 'table_html',
           'tiles_html', 'appendix_html', 'bold_share', 'bold_problems', 'find_chrome', 'print_pdf', 'PrintResult',
           'Report', 'ReportError', 'CSS', 'page_css', 'plan_layout', 'simulate', 'measure_blocks', 'print_copy', 'empty_pages',
           'read_print', 'planned_pages']

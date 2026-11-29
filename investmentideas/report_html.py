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

  Exhibits are numbered in one series in the order they appear; "Exhibit {key}" anywhere
  else in the text becomes the same number. Bodies already numbered ("Exhibit 7.") are kept;
- placeholders on a line of their own: [[tiles]] (the key-figure row), [[contents]] (else the
  contents list goes before the first exhibit or section),
  [[financial-appendix]]; and [[excel]] inline, for the link to the Excel model.

render_report() takes the body, a dict of exhibits keyed as in the placeholders (SVG from
report_charts, HTML, or a table as {'head', 'rows'}), the key figures, the Excel file name,
the financial appendix tables and an optional source list, and returns the page. Text from
the body is escaped before any tag is added, links are made only for http, https and mailto
addresses, and the page carries a content security policy that allows no script and no
outside requests other than the linked Google Fonts, so it stays complete when opened offline
(the system serif stands in for Spectral).

Printing: headless Chrome or Chromium, when one is found, prints the page with numbered pages.
Exhibits are never split (a table taller than a whole page is the only exception, and it
breaks between rows with its header repeated). Before printing, a layout pass measures every
block at the printed width in Chrome and paginates the report. Where an exhibit would not fit
at the foot of a page and would leave a large gap, the exhibit floats in the printed copy: the
paragraph or two after it (never a heading or the next exhibit) fill the space, the exhibit
opens the next page and the text continues below it, as a typeset book places its figures.
Failing that, the charts on the page may be drawn up to a quarter smaller, or its tables set
tighter, so that it fits. A
float is kept only if the whole report then has fewer pages or less empty space. The reading
copy is not changed; the printed copy has the same blocks in the same order.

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
from urllib.parse import urlsplit

from . import report_charts

SERIF = 'Spectral,"Iowan Old Style",Charter,"Bitstream Charter",Georgia,serif'
SANS = '"SF Pro Display",-apple-system,system-ui,BlinkMacSystemFont,Inter,"Segoe UI",Roboto,Helvetica,Arial,sans-serif'
FONTS_URL = 'https://fonts.googleapis.com/css2?family=Spectral:ital,wght@0,400;0,600;1,400&display=swap'
CSP = ("default-src 'none'; style-src 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
       "img-src data:; base-uri 'none'; form-action 'none'")
LONG_TABLE_ROWS = 15       # tables with more rows may continue on the next page, row by row

_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
_HEADING = re.compile(r'^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$')
_SEPARATOR = re.compile(r'^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$')
_ITEM = re.compile(r'^(\s*)([-*+]|\d{1,9}[.)])[ \t]+(.*)$')
_PLACEHOLDER = re.compile(r'^\[\[([a-z][a-z0-9_-]*(?::[a-z0-9_-]+)?)\]\]$')
_EXHIBIT = re.compile(r'^\*\*Exhibit (\{[a-z0-9_]+\}|\d+)\.\s+(.+?)\*\*$')
_SUBTITLE = re.compile(r'^\*(?!\*)(.+?)(?<!\*)\*$', re.S)
_SOURCE = re.compile(r'^Sources?:\s')
_KEYREF = re.compile(r'\{([a-z0-9_]+)\}')


class ReportError(ValueError):
    """The body breaks the dialect: an exhibit without a source, a missing chart, a broken number series."""


class Report(str):
    """The page as a string, with what was rendered attached: exhibits, sections, problems."""

    def __new__(cls, markup, **attrs):
        obj = str.__new__(cls, markup)
        obj.__dict__.update(attrs)
        return obj


# ---------------------------------------------------------------- inline text
def _esc(text):
    return _html.escape(str(text), quote=True)


def _safe_href(url):
    url = url.strip()
    if url.startswith('#') and re.match(r'^#[A-Za-z0-9_-]{1,80}$', url):
        return url
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme.lower() in ('http', 'https') and parts.netloc:
        return url
    if parts.scheme.lower() == 'mailto' and '@' in url:
        return url
    return None


class _Inline:
    """Escape, then links, bold and italics; finished fragments are held aside as placeholders."""

    def __init__(self, excel_html=''):
        self.held = []
        self.excel_html = excel_html

    def hold(self, fragment):
        self.held.append(fragment)
        return '%d' % (len(self.held) - 1)

    def __call__(self, text):
        text = text.replace('', '').replace('', '')
        text = text.replace('[[excel]]', self.hold(self.excel_html) if self.excel_html else '[[excel]]')

        def link(m):
            label, href = m.group(1), _safe_href(m.group(2))
            if not href:
                return self.hold(_esc(m.group(0)))
            return self.hold('<a href="%s">%s</a>' % (_esc(href), self.plain(label)))
        text = re.sub(r'\[([^\[\]\n]{1,500})\]\((\S{1,4000}?)\)', link, text)
        return self.restore(self.plain(text))

    def plain(self, text):
        out = _esc(text)
        out = re.sub(r'\*\*(?=\S)(.+?)(?<=\S)\*\*', r'<strong>\1</strong>', out)
        out = re.sub(r'(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])', r'<em>\1</em>', out)
        return out

    def restore(self, text):
        for _ in range(4):
            new = re.sub('(\\d+)', lambda m: self.held[int(m.group(1))], text)
            if new == text:
                break
            text = new
        return text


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
    ('list', ordered, start, items) where items are (text, sub-blocks), ('ph', name)."""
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
                rows.append((_cells(lines[i]) + [''] * len(head))[:len(head)])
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
    items = []
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            nxt = lines[i + 1] if i + 1 < len(lines) else ''
            m2 = _ITEM.match(nxt)
            same_kind = m2 and (m2.group(2)[0].isdigit() == ordered or len(m2.group(1).expandtabs(4)) > base)
            if m2 and same_kind and len(m2.group(1).expandtabs(4)) >= base:
                i += 1
                continue
            break
        m = _ITEM.match(line)
        indent = len(m.group(1).expandtabs(4)) if m else len(line) - len(line.lstrip())
        if m and indent == base and m.group(2)[0].isdigit() != ordered:
            break                      # a bulleted list after a numbered one (or the reverse) is a new list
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


def number_exhibits(markdown):
    """Number keyed exhibits in one series and resolve every "{key}" reference; returns (text, {key: number}).

    Unknown keys and keys used for two exhibits raise ReportError.
    """
    keys = re.findall(r'^\*\*Exhibit \{([a-z0-9_]+)\}\.', markdown, re.M)
    dup = sorted(set(k for k in keys if keys.count(k) > 1))
    if dup:
        raise ReportError('exhibit keys used twice: %s' % ', '.join(dup))
    numbered = [int(n) for n in re.findall(r'^\*\*Exhibit (\d+)\.', markdown, re.M)]
    if keys and numbered:
        raise ReportError('the body mixes numbered exhibits with keyed ones; use one form')
    mapping = {k: n for n, k in enumerate(keys, 1)}
    text = _KEYREF.sub(lambda m: str(mapping[m.group(1)]) if m.group(1) in mapping else m.group(0), markdown)
    unknown = sorted(set(re.findall(r'Exhibits? \{([a-z0-9_]+)\}', text)))
    if unknown:
        raise ReportError('references to unknown exhibit keys: %s' % ', '.join(unknown))
    return text, mapping


def group_exhibits(blocks, problems):
    """Fold each exhibit's title, subtitle, body and source blocks into one ('exhibit', ...) block."""
    out, i = [], 0
    while i < len(blocks):
        b = blocks[i]
        m = _EXHIBIT.match(b[1]) if b[0] == 'p' else None
        if not m:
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
    """A white table with hairline rules. Cells are Markdown text ("**x**" bolds a cell).

    spec: align (list of '', 'r', 'c'; default: first column left, the rest right),
          bold_rows (row indices set in bold), cls (extra classes on the wrapper).
    """
    spec = dict(spec or {})
    inline = inline or _Inline()
    n = len(head)
    align = spec.get('align') or ([''] + ['r'] * (n - 1))
    bold = set(spec.get('bold_rows') or [])
    out = ['<div class="table%s"><table><thead><tr>' % ((' ' + spec['cls']) if spec.get('cls') else '')]
    out += ['<th%s>%s</th>' % ((' class="%s"' % a) if a else '', inline(str(c))) for c, a in zip(head, align)]
    out.append('</tr></thead><tbody>')
    for k, r in enumerate(rows):
        cells = []
        for c, a in zip(list(r) + [''] * (n - len(r)), align):
            text = '' if c is None else str(c)
            h = inline(text)
            if k in bold and text and not h.startswith('<strong>'):
                h = '<strong>%s</strong>' % h
            cells.append('<td%s>%s</td>' % ((' class="%s"' % a) if a else '', h))
        out.append('<tr>' + ''.join(cells) + '</tr>')
    out.append('</tbody></table></div>')
    return ''.join(out)


def _md_table(head, align, rows, inline):
    """A pipe table from the body, aligned as its separator row says (|---:| right, |:---:| centre)."""
    return table_html(head, rows, {'align': list(align)}, inline)


# ---------------------------------------------------------------- rendering
def _slug(text, used):
    base = re.sub(r'[^a-z0-9]+', '-', re.sub(r'<[^>]+>', '', text).lower()).strip('-')[:60] or 'section'
    slug, n = base, 2
    while slug in used:
        slug, n = '%s-%d' % (base, n), n + 1
    used.add(slug)
    return slug


def _plain(md_text):
    return re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', md_text).replace('**', '').replace('*', '')


def tiles_html(tiles):
    """Key-figure tiles: [(value, label, note)] or [{'value', 'label', 'note'}]."""
    cells = []
    for t in tiles or []:
        if isinstance(t, dict):
            t = (t.get('value', ''), t.get('label', ''), t.get('note', ''))
        cells.append('<div class="tile"><div class="tv">%s</div><div class="tl">%s</div><div class="ts">%s</div></div>' % tuple(_esc(x) for x in (list(t) + ['', '', ''])[:3]))
    return '<div class="tiles">%s</div>' % ''.join(cells) if cells else ''


def _exhibit_inner(value, inline):
    """HTML for an exhibit's body, its class ('chart' or 'tbl'), whether it is tall, and row count."""
    if isinstance(value, report_charts.Chart):
        if value.kind == 'svg':
            tall = value.height / max(value.width, 1.0) >= 0.5
            return str(value) + value.data_table(table_id=value.uid + '-data'), 'chart', tall, 0
        if value.__dict__.get('chart') == 'small-multiples':
            return str(value) + value.data_table(), 'chart', True, 0
        return str(value), 'tbl', False, len(value.rows)
    if isinstance(value, dict) and 'rows' in value:
        return table_html(value.get('head', []), value['rows'], value, inline), 'tbl', False, len(value['rows'])
    if isinstance(value, (list, tuple)) and value and isinstance(value[0], (list, tuple)):
        return table_html(value[0], value[1:], None, inline), 'tbl', False, len(value) - 1
    s = str(value)
    if s.lstrip().startswith('<svg'):
        return s, 'chart', False, 0
    return s, 'tbl', False, s.count('<tr') - 1


def appendix_html(appendix, inline=None):
    """The financial appendix: {'title', 'intro', 'tables': [{'title', 'head', 'rows', 'source', 'bold_rows', 'cls'}], 'note'}.

    cls is 'wide' (the default: small type for many columns) or 'narrow' (a two- or three-column table).
    """
    inline = inline or _Inline()
    if not appendix:
        return ''
    title = appendix.get('title', 'Financial appendix')
    out = ['<h2 id="%s" class="plain">%s</h2>' % (_slug(title, set()), _esc(title))]  # one block per line, for the layout pass
    if appendix.get('intro'):
        out.append('<p>%s</p>' % inline(appendix['intro']))
    for t in appendix.get('tables', []):
        rows = t.get('rows', [])
        cls = ['exhibit', 'tbl', 'appx'] + (t.get('cls') or 'wide').split()
        if len(rows) > LONG_TABLE_ROWS and 'long' not in cls:
            cls.append('long')
        bold = set(t.get('bold_rows') or [i for i, r in enumerate(rows) if r and isinstance(r[0], str) and r[0].startswith('**')])
        body = table_html(t.get('head', []), [[c.strip('*') if isinstance(c, str) and i == 0 else c for i, c in enumerate(r)] for r in rows],
                          {'bold_rows': bold, 'align': t.get('align')}, inline)
        out.append('<figure class="%s"><p class="ex-title">%s</p>%s%s</figure>' % (
            ' '.join(cls), _esc(t.get('title', '')), body, ('<p class="ex-src">%s</p>' % inline(t['source'])) if t.get('source') else ''))
    if appendix.get('note'):
        out.append('<p class="ex-src">%s</p>' % inline(appendix['note']))
    return '\n'.join(out)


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


def render_body(markdown, exhibits=None, *, tiles=None, excel=None, appendix=None, contents=True, strict=True):
    """The report as an HTML fragment, with the exhibits it rendered and any problems found."""
    exhibits = dict(exhibits or {})
    problems = []
    text, mapping = number_exhibits(markdown)
    blocks = group_exhibits(parse(text), problems)
    excel_name = excel if isinstance(excel, str) else (excel or {}).get('name') if excel else None
    excel_href = (excel if isinstance(excel, str) else (excel or {}).get('href', excel_name)) if excel else None
    excel_html = ('<a href="%s">%s</a>' % (_esc(excel_href), _esc(excel_name))) if excel else ''
    inline = _Inline(excel_html)
    used = set()
    out, rendered, sections = [], [], []
    seen_h1, meta_done, numbers = False, False, []
    # The contents list goes where [[contents]] stands, else before the first exhibit or numbered section.
    toc_done = not contents or any(b[0] == 'ph' and b[1] == 'contents' for b in blocks)
    key_by_num = {v: k for k, v in mapping.items()}
    for idx, b in enumerate(blocks):
        kind = b[0]
        nxt = blocks[idx + 1] if idx + 1 < len(blocks) else None
        if kind == 'h':
            level, raw = b[1], b[2]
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
                elif a:
                    out.append('<h2 id="%s" class="app"><span class="applab">%s</span>%s</h2>' % (sid, a.group(1), inline(a.group(2))))
                    sections.append((sid, a.group(1), _plain(a.group(2))))
                else:
                    out.append('<h2 id="%s" class="plain">%s</h2>' % (sid, inline(raw)))
                    sections.append((sid, '', _plain(raw)))
            else:
                out.append('<h%d id="%s">%s</h%d>' % (level, sid, inline(raw), level))
            seen_h1 = seen_h1 or level == 1
            continue
        if kind == 'p':
            t = b[1]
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
            out.append('<blockquote>%s</blockquote>' % _blocks_simple(b[1], inline))
            continue
        if kind == 'list':
            out.append(_list_html(b, inline))
            continue
        if kind == 'table':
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
            elif name == 'financial-appendix':
                out.append(appendix_html(appendix, inline) if appendix else '')
                if appendix:
                    title = appendix.get('title', 'Financial appendix')
                    sections.append((_slug(title, set()), '', title))
                if not appendix:
                    problems.append('[[financial-appendix]] is in the body but no appendix was given')
            elif name in exhibits or name.split(':', 1)[-1] in exhibits:
                inner, cls, tall, nrows = _exhibit_inner(exhibits.get(name, exhibits.get(name.split(':', 1)[-1])), inline)
                out.append('<div class="loose %s">%s</div>' % (cls, inner))
            else:
                problems.append('unknown placeholder [[%s]]' % name)
            continue
        if kind == 'exhibit':
            if not toc_done:
                out.append('[[contents]]')
                toc_done = True
            _, num, title, sub, body, src = b
            n = int(num) if num.isdigit() else None
            numbers.append(n)
            key = None
            if body is None:
                inner, cls, tall, nrows = '<p class="missing">Exhibit missing</p>', 'tbl', False, 0
            elif body[0] == 'table':
                inner, cls, tall, nrows = _md_table(body[1], body[2], body[3], inline), 'tbl', False, len(body[3])
            else:
                key = body[1].split(':', 1)[1] if ':' in body[1] else (key_by_num.get(n) or (num.strip('{}') if not num.isdigit() else None))
                value = exhibits.get(body[1], exhibits.get(key)) if ':' in body[1] else exhibits.get(key)
                if value is not None:
                    inner, cls, tall, nrows = _exhibit_inner(value, inline)
                else:
                    problems.append('Exhibit %s ("%s"): nothing was given for [[%s]]' % (num, title, body[1]))
                    inner, cls, tall, nrows = '<p class="missing">Missing: %s</p>' % _esc(body[1]), 'tbl', False, 0
            classes = ['exhibit', cls] + (['tall'] if tall else []) + (['long'] if nrows > LONG_TABLE_ROWS else [])
            eid = 'exhibit-%s' % num
            out.append('<figure class="%s" id="%s"><p class="ex-num">Exhibit %s</p><p class="ex-title">%s</p>%s%s%s</figure>' % (
                ' '.join(classes), eid, num, inline(title), ('<p class="ex-sub">%s</p>' % inline(sub)) if sub else '', inner,
                ('<p class="ex-src">%s</p>' % inline(src)) if src else ''))
            rendered.append({'number': n, 'key': key, 'title': _plain(title), 'subtitle': _plain(sub) if sub else None,
                             'source': _plain(src) if src else None, 'kind': cls, 'id': eid})
            continue
    if numbers and all(n is not None for n in numbers) and numbers != list(range(1, len(numbers) + 1)):
        problems.append('exhibit numbers are not one series 1 to %d in order: %s' % (len(numbers), numbers))
    html_out = '\n'.join(out)
    toc = _toc_html(sections) if contents and len(sections) >= 3 else ''
    html_out = html_out.replace('[[contents]]', toc, 1).replace('[[contents]]', '')
    if strict and problems:
        raise ReportError('; '.join(problems))
    return html_out, {'exhibits': rendered, 'sections': sections, 'problems': problems, 'mapping': mapping}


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
:root{--ink:#363737;--muted:#868787;--rule:#e6e6e6;--head:#6b6c6c;--tint:#f5f7fa;--blue:#2a78d6}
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
.wide table{font-size:12px}.wide td{padding:7px 6px}.wide th{font-size:11px}
.narrow table{max-width:520px}
.chart svg{display:block;margin-top:6px}
.mini{display:grid;grid-template-columns:repeat(var(--mini-cols,3),1fr);gap:14px 16px;margin:8px 0 4px}
.mini figure{margin:0}
.mini .mt{font:600 12.5px/1.3 SANS;color:#111;margin:0 0 4px;min-height:2.6em}
.missing{color:#b00;border:1px dashed #b00;padding:8px}
.sr-only{position:absolute!important;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
footer{margin-top:44px;padding-top:16px;border-top:1px solid var(--rule);color:var(--muted);font-size:12.5px;line-height:1.5;clear:both}
@media (max-width:600px){body{font-size:17px}h1{font-size:26px}table{font-size:12.5px}.tiles{grid-template-columns:repeat(2,1fr)}.mini{grid-template-columns:repeat(2,1fr)}.toc ol{columns:1}}
@media print{
@page{size:letter;margin:14mm 16mm 16mm;@bottom-center{content:counter(page);font-family:-apple-system,Helvetica,Arial,sans-serif;font-size:8pt;color:#868787}}
body{font-size:10.4pt;line-height:1.48}
main{max-width:162mm;margin:0 auto;padding:0}
.mast{font-size:7.4pt;margin-bottom:12pt;padding-bottom:6pt}
h1{font-size:20pt}
h2{font-size:13pt;margin-top:20pt;padding-top:13pt;break-after:avoid}
h3{font-size:10.8pt;margin:13pt 0 5pt;break-after:avoid}
p{margin-bottom:8pt;orphans:3;widows:3}
li{margin-bottom:4.5pt;break-inside:avoid}
blockquote{padding:7pt 10pt;margin-bottom:10pt;break-inside:avoid;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.tiles{gap:6pt;margin:10pt 0 14pt;break-inside:avoid}.tile{padding:6pt 8pt}.tv{font-size:15pt}.tl{font-size:8.2pt}.ts{font-size:7.2pt}
.toc{margin:12pt 0 4pt;padding-top:9pt;break-inside:avoid}.toc ol{font-size:8.4pt;columns:1}.toc li{margin-bottom:1.5pt;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.exhibit{break-inside:avoid;margin:11pt 0 12pt}
.long tr{break-inside:avoid}
thead{display:table-header-group;break-after:avoid}
.ex-num{font-size:7pt;break-after:avoid}.ex-title{font-size:10.4pt;break-after:avoid}.ex-sub{font-size:8.2pt;break-after:avoid}
.ex-src{break-before:avoid;font-size:7.2pt}
table{font-size:8.4pt}th{font-size:7.6pt}td{padding:4.5pt 5pt}
.heat tbody th{font-size:8.4pt;padding:4.5pt 5pt 4.5pt 0}
.heat td{-webkit-print-color-adjust:exact;print-color-adjust:exact}
.wide table{font-size:7.4pt}.wide th{font-size:6.8pt}.wide td{padding:4pt 4pt}
.appx td{padding-top:2.6pt;padding-bottom:2.6pt}.appx th{padding-top:3pt;padding-bottom:3pt}
.meta{font-size:8.8pt}
.chart svg{max-height:58mm}.chart.tall svg{max-height:84mm}
.mini{gap:8pt 10pt}.mini .mt{font-size:7.6pt}.mini svg{max-height:none}
.sr-only{display:none}
a{text-decoration:none}
footer{font-size:8pt}
}
"""


def page_css():
    return CSS.replace('SERIF', SERIF).replace('SANS', SANS)


def render_report(markdown, exhibits=None, *, tiles=None, excel=None, appendix=None, sources=None, title=None,
                  kicker=None, footer=None, contents=True, strict=True, lang='en'):
    """The reading copy as one HTML page (a Report string with .exhibits, .sections and .problems attached).

    markdown: the body in the dialect described at the top of this module.
    exhibits: {key: Chart | HTML string | {'head', 'rows', 'bold_rows', 'align'} | [[head], rows...]}.
              A key may carry its kind ('table:multiples') when a chart and a table share a name;
              [[table:multiples]] looks for 'table:multiples' first, then 'multiples'.
    tiles:    [(value, label, note)] for the key-figure row at [[tiles]].
    excel:    the workbook's file name (or {'name', 'href'}), linked in the header and at [[excel]].
    appendix: {'title', 'intro', 'tables': [...], 'note'} for [[financial-appendix]].
    sources:  appended as a Sources section when the body has none.
    strict:   raise ReportError on a broken exhibit, a missing chart or a broken number series.
    """
    md = markdown
    if sources and not re.search(r'^## Sources\s*$', md, re.M):
        md = md.rstrip() + '\n\n' + _sources_md(sources) + '\n'
    body, info = render_body(md, exhibits, tiles=tiles, excel=excel, appendix=appendix, contents=contents, strict=strict)
    if title is None:
        m = re.search(r'^# (.+)$', markdown, re.M)
        title = _plain(m.group(1)).strip() if m else 'Research report'
    mast = ''
    if kicker or excel:
        name = excel if isinstance(excel, str) else (excel or {}).get('name')
        href = excel if isinstance(excel, str) else (excel or {}).get('href', name)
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
    (titles, subtitles, tables, sources), placeholders, the financial appendix and the Sources
    section are left out. Sections are the level-two headings; text before the first is "Opening".
    Returns {'sections': [{'section', 'words', 'bold_words', 'share'}], 'words', 'bold_words', 'share'}.
    """
    try:
        text, _ = number_exhibits(markdown)
    except ReportError:
        text = markdown
    blocks = group_exhibits(parse(text), [])
    secs, cur = [], {'section': 'Opening', 'words': 0, 'bold_words': 0}

    def count(t):
        t = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', t).replace('[[excel]]', 'model')
        bold = sum(len(m.split()) for m in re.findall(r'\*\*(.+?)\*\*', t))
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
    skip = False
    for b in blocks:
        if b[0] == 'h' and b[1] == 2:
            secs.append(cur)
            name = _plain(b[2])
            cur = {'section': name, 'words': 0, 'bold_words': 0}
            skip = bool(re.match(r'^(Sources|Financial appendix|Appendix\b)', name))
            continue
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
    """{'ok': bool, 'pdf': path or None, 'note': what happened, 'layout': the layout plan or None}; keys read as attributes too."""

    def __getattr__(self, name):
        if name in ('ok', 'pdf', 'note', 'layout'):
            return self.get(name, False if name == 'ok' else None)
        raise AttributeError(name)



# ---------------------------------------------------------------- print layout: measure, paginate, fill gaps
PAGE = {'width_mm': 215.9, 'height_mm': 279.4, 'top_mm': 14.0, 'bottom_mm': 16.0, 'side_mm': 16.0, 'column_mm': 162.0}   # @page and main in the print CSS
PX_PER_MM = 96 / 25.4
GAP_THRESHOLD = 0.08      # a gap of 8% of a page or more at the foot of a page is worth filling
MAX_SHRINK = 0.25         # a chart may be drawn up to a quarter smaller to make room
MOVABLE = ('p', 'list')
COMPACT_PX = 4.0          # a compact table's rows lose 1.5pt of padding above and below (4 px a row)

MEASURE_JS = r"""(function(){var m=document.querySelector('main'),out=[],k=m.children;
for(var i=0;i<k.length;i++){var e=k[i],r=e.getBoundingClientRect(),cs=getComputedStyle(e),t=e.tagName.toLowerCase();
var it={i:i,tag:t,cls:String(e.className||''),id:e.id||'',h:r.height,mt:parseFloat(cs.marginTop)||0,mb:parseFloat(cs.marginBottom)||0,lh:parseFloat(cs.lineHeight)||0};
if(t=='ul'||t=='ol'){it.items=[].map.call(e.children,function(li){var q=li.getBoundingClientRect();return [q.top-r.top,q.height];});}
if(t=='figure'){var s=e.querySelector(':scope > svg');if(s){it.svg=s.getBoundingClientRect().height;}
it.rows=[].map.call(e.querySelectorAll('tbody tr'),function(tr){var q=tr.getBoundingClientRect();return [q.top-r.top,q.height];});}
out.push(it);}
var p=document.createElement('pre');p.id='__measure';p.textContent=JSON.stringify(out);document.body.appendChild(p);})();"""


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


def _first_piece(b):
    """Height of the least of a block that may start a page: three lines, one list item or the whole block."""
    k = _kind(b)
    if k == 'p' and b.get('lh'):
        return min(b['h'], 3 * b['lh'])
    if k == 'list' and b.get('items'):
        it = b['items'][0]
        return it[0] + it[1]
    return b['h']


def simulate(blocks, page_h, shrink=None, floats=(), clears=(), order=None, compact=()):
    """Paginate blocks (measured at print width) as Chrome's print does.

    Paragraphs break between lines (three lines at least on each side), lists between items,
    headings stay with the start of what follows, exhibits and other blocks move whole to the
    next page unless taller than a page. Margins between blocks collapse and a page starts
    with none. An exhibit in `floats` that does not fit waits: the paragraphs after it fill
    the page, it opens the next page, and the rest of the text follows it; a block in `clears`
    (or any block that is not a paragraph or list) goes below a waiting exhibit. `order` is
    the print order of the blocks (default: as written); tables in `compact` have tighter rows.
    Returns {'pages', 'gaps' (space left at the foot of each page), 'pushed' ([(block, gap)]
    for each exhibit that did not fit where it stood), 'page_of'}.
    """
    shrink = shrink or {}
    st = {'pages': 1, 'y': 0.0, 'mb': 0.0, 'top': True}
    gaps, pushed, page_of = [], [], {}
    pending = []

    def height(i):
        b = blocks[i]
        return b['h'] - (b['svg'] - shrink[i] if i in shrink else 0.0) - (COMPACT_PX * len(b.get('rows') or []) if i in compact else 0.0)

    def new_page():
        gaps.append(max(page_h - st['y'], 0.0))
        st.update(pages=st['pages'] + 1, y=0.0, mb=0.0, top=True)
        if pending:                       # the waiting exhibit opens the new page
            f = pending.pop()
            page_of[f] = st['pages']
            st.update(y=height(f) + blocks[f]['mb'], mb=0.0, top=False)

    def put(i, h):
        b = blocks[i]
        st['y'] += (0.0 if st['top'] else max(st['mb'], b['mt'])) + h
        page_of[i] = st['pages']
        while st['y'] > page_h + 0.5:     # a block taller than a page runs on
            st['y'] -= page_h
            gaps.append(0.0)
            st['pages'] += 1
        st.update(mb=b['mb'], top=False)

    order = list(range(len(blocks))) if order is None else order
    for pos, i in enumerate(order):
        b = blocks[i]
        k, h = _kind(b), height(i)
        if pending and (i in clears or k not in MOVABLE):
            new_page()
        gap = 0.0 if st['top'] else max(st['mb'], b['mt'])
        room = page_h - st['y'] - gap
        if k == 'h':
            nxt = blocks[order[pos + 1]] if pos + 1 < len(order) else None
            need = h + (max(b['mb'], nxt['mt']) + _first_piece(nxt) if nxt else 0.0)
            if not st['top'] and need > room:
                new_page()
            put(i, h)
            continue
        if st['top'] or h <= room:
            put(i, h)
            continue
        if k == 'p' and b.get('lh'):
            n = max(int(round(h / b['lh'])), 1)
            fit = int(room // b['lh'])
            if fit >= 3 and n - fit >= 3:
                page_of[i] = st['pages']
                st['y'] = page_h
                new_page()
                st['y'] += (n - fit) * b['lh']
                st.update(mb=b['mb'], top=False)
                continue
        elif k == 'list' and b.get('items'):
            done = [j for j, (t, hh) in enumerate(b['items']) if t + hh <= room]
            if done and done[-1] + 1 < len(b['items']):
                page_of[i] = st['pages']
                st['y'] = page_h
                new_page()
                st['y'] += h - b['items'][done[-1] + 1][0]
                st.update(mb=b['mb'], top=False)
                continue
        if k == 'fig':
            pushed.append((i, page_h - st['y']))
            if i in floats and not pending:
                pending.append(i)
                continue
        new_page()
        put(i, h)
    if pending:
        new_page()
    gaps.append(max(page_h - st['y'], 0.0))
    return {'pages': st['pages'], 'gaps': gaps, 'pushed': pushed, 'page_of': page_of}


def _score(sim, page_h, upto=None):
    """Pages, then the sum of squared gaps (as shares of a page) on every page but the last, or on pages up to `upto`."""
    body = sim['gaps'][:-1] if upto is None else sim['gaps'][:-1][:upto]   # the last page is never counted as empty
    return (sim['pages'], round(sum((g / page_h) ** 2 for g in body), 9))


def plan_layout(blocks, page_h=None, threshold=GAP_THRESHOLD, max_shrink=MAX_SHRINK, max_moves=3, swap_threshold=0.15, trace=None):
    """Decide how the printed copy fills the gaps that exhibits would leave at the foot of pages.

    For each exhibit that would move to the next page and leave at least `threshold` of a page
    empty, these remedies are tried, alone and in pairs, and the one that leaves least empty
    space is kept (the simpler one on a tie):

    - float: up to `max_moves` paragraphs or lists after the exhibit (never a heading, never
      another exhibit) fill the space, and the block after them clears the float, so the
      exhibits keep their order and text never runs further ahead;
    - smaller: the tables on that page, and the exhibit if it is a table, are set with tighter
      rows, and the charts there, and the exhibit if it is a chart, are drawn smaller (each by
      at most `max_shrink`), as far as it takes for the exhibit to fit;
    - ahead: where the gap is at least `swap_threshold` of a page, the exhibit is printed ahead
      of the one short paragraph or list before it (a quarter of a page at most).

    A remedy is judged on the pages up to the one after the gap and must not add a page; the
    pages after it are handled in turn. A list passed as `trace` collects each exhibit's options
    and their scores. Returns {'order', 'floats', 'clears', 'shrink' ({block:
    svg height}), 'compact', 'moves', 'shrunk', 'swaps', 'before', 'after'}.
    """
    page_h = page_h or _page_size()[1]
    n_blocks = len(blocks)
    state = {'order': list(range(n_blocks)), 'floats': set(), 'clears': set(), 'shrink': {}, 'compact': set()}
    handled, moves, shrunk, swaps = set(), [], [], []

    def run_sim(st):
        return simulate(blocks, page_h, st['shrink'], st['floats'], st['clears'], st['order'], st['compact'])
    before = sim = run_sim(state)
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
        base = _score(sim, page_h, upto)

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
                      and 'appx' not in blocks[q].get('cls', '')]          # appendix rows are tight already
            charts = [q for q in on_page if blocks[q].get('svg')]
            gap_before = max(blocks[pv]['mb'], blocks[i]['mt']) if pv is not None else 0.0
            over = blocks[i]['h'] + gap_before - gi + 2 - (blocks[i]['svg'] - st['shrink'][i] if i in st['shrink'] else 0.0) \
                - (COMPACT_PX * len(blocks[i].get('rows') or []) if i in st['compact'] else 0.0)
            saved = 0.0
            for q in tables:
                if saved >= over:
                    break
                out['compact'] = out['compact'] | {q}
                saved += COMPACT_PX * len(blocks[q]['rows'])
            over -= saved
            room = sum(max_shrink * blocks[q]['svg'] - (blocks[q]['svg'] - st['shrink'].get(q, blocks[q]['svg'])) for q in charts)
            if over > 0 and charts and over <= room:
                trial = dict(st['shrink'])
                total = sum(blocks[q]['svg'] for q in charts)
                for q in charts:
                    trial[q] = st['shrink'].get(q, blocks[q]['svg']) - over * blocks[q]['svg'] / total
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
        cands = []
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
        if trace is not None:
            trace.append({'exhibit': blocks[i].get('id') or i, 'gap_px': round(g, 1), 'base': base,
                          'options': [(name, _score(run_sim(st), page_h, upto) if st else None) for _, name, st in cands]})
        for rank, name, st in cands:
            if st is None:
                continue
            s2 = run_sim(st)
            if s2['pages'] <= sim['pages'] and _score(s2, page_h, upto) < base:
                scored.append((_score(s2, page_h, upto), rank, name, st, s2))
        if not scored:
            continue
        # Among the remedies that help, near-equal results (within a hundredth) go to the simpler remedy.
        _, rank, name, new, sim = min(scored, key=lambda t: (t[0][0], round(t[0][1], 2), t[1], t[0][1]))
        label = blocks[i].get('id') or i
        if new['floats'] != state['floats']:
            moves.append({'exhibit': label, 'blocks_ahead': rank[1], 'gap_px': round(g, 1)})
        if new['shrink'] != state['shrink'] or new['compact'] != state['compact']:
            shrunk.append({'exhibit': label, 'gap_px': round(g, 1)})
        if new['order'] != state['order']:
            swaps.append({'exhibit': label, 'gap_px': round(g, 1)})
        state = new
    return {'order': state['order'], 'floats': sorted(state['floats']), 'clears': sorted(state['clears']), 'shrink': state['shrink'],
            'compact': sorted(state['compact']), 'moves': moves, 'shrunk': shrunk, 'swaps': swaps,
            'before': {'pages': before['pages'], 'gaps': [round(x, 1) for x in before['gaps']]},
            'after': {'pages': sim['pages'], 'gaps': [round(x, 1) for x in sim['gaps']]}}


def _chrome_cmd(exe, profile, offline, budget_ms):
    cmd = [exe, '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
           '--virtual-time-budget=%d' % budget_ms, '--user-data-dir=%s' % profile]
    if offline:
        cmd.append('--host-resolver-rules=MAP * ~NOTFOUND')
    if platform.system() == 'Linux' and hasattr(os, 'geteuid') and os.geteuid() == 0:
        cmd.append('--no-sandbox')   # Chrome refuses to run as root with its sandbox on
    return cmd


def measure_blocks(page, chrome, *, offline=True, timeout=180, budget_ms=9000):
    """Each top-level block's height at the printed width, measured by Chrome with the print styles applied."""
    width, _ = _page_size()
    head, lines, tail = _split_main(page)
    css_fix = '<style>main{width:%.2fpx!important;max-width:none!important;margin:0!important;padding:0!important}body{margin:0!important}</style>' % width
    probe = (head + '\n'.join(lines) + tail)
    probe = re.sub(r'<meta http-equiv="Content-Security-Policy"[^>]*>', '', probe, count=1)
    probe = probe.replace('@media print{', '@media all{').replace('</head>', css_fix + '</head>', 1)
    probe = probe.replace('</body>', '<script>%s</script></body>' % MEASURE_JS, 1)
    with tempfile.TemporaryDirectory(prefix='report-measure-') as tmp:
        path = Path(tmp) / 'measure.html'
        path.write_text(probe, encoding='utf-8')
        cmd = _chrome_cmd(chrome, str(Path(tmp) / 'profile'), offline, budget_ms) + ['--window-size=1200,2000', '--dump-dom', path.as_uri()]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except (subprocess.TimeoutExpired, OSError):
            return None
    m = re.search(r'<pre id="__measure">(.*?)</pre>', proc.stdout or '', re.S)
    if not m:
        return None
    blocks = json.loads(_html.unescape(m.group(1)))
    return blocks if len(blocks) == len(lines) else None


def print_copy(page, plan):
    """The page with the planned print rules: floated exhibits, the blocks that clear them, smaller charts.

    Each block gets a data-pb index so the rules can name it; the rules apply in print only. The
    blocks keep their order except where the plan prints an exhibit ahead of the paragraph before it.
    """
    head, lines, tail = _split_main(page)
    tagged = [re.sub(r'^<([a-z0-9]+)', lambda m: '<%s data-pb="%d"' % (m.group(1), n), ln, count=1) for n, ln in enumerate(lines)]
    out = [tagged[i] for i in plan.get('order', range(len(lines)))]
    rules = ['[data-pb="%d"]{float:left;width:100%%}' % i for i in plan['floats']]
    rules += ['[data-pb="%d"]{clear:both}' % i for i in plan['clears']]
    rules += ['[data-pb="%d"]>svg{max-height:%.1fpx!important}' % (i, px) for i, px in sorted(plan['shrink'].items())]
    rules += ['[data-pb="%d"] td,[data-pb="%d"] tbody th{padding-top:3pt!important;padding-bottom:3pt!important}' % (i, i) for i in plan.get('compact', [])]
    if rules:
        head = head.replace('</head>', '<style>@media print{%s}</style></head>' % ''.join(rules), 1)
    return head + '\n'.join(out) + tail


def print_pdf(html_path, pdf_path=None, *, chrome=None, offline=True, layout=True, timeout=180, budget_ms=9000):
    """Print the page to PDF with headless Chrome. Returns a PrintResult; never raises when Chrome is absent.

    layout=True runs the layout pass first (measure, paginate, fill gaps; see the module
    notes) on pages written by render_report, and prints the rearranged copy; the HTML file
    itself is not changed. offline=True blocks every network request (the page then uses its
    system fonts in place of the linked Google Fonts); offline=False lets Chrome fetch them.
    """
    html_path = Path(html_path).resolve()
    pdf_path = Path(pdf_path) if pdf_path else html_path.with_suffix('.pdf')
    exe = chrome or find_chrome()
    if not exe:
        return PrintResult(ok=False, pdf=None, note='PDF skipped: no Chrome or Chromium found (looked for %s). The HTML is complete; print it from a browser.' % ', '.join(CHROME_CANDIDATES))
    page = html_path.read_text(encoding='utf-8')
    plan, source = None, html_path
    with tempfile.TemporaryDirectory(prefix='report-print-') as tmp:
        if layout and '<main>\n' in page:
            blocks = measure_blocks(page, exe, offline=offline, timeout=timeout, budget_ms=budget_ms)
            if blocks:
                plan = plan_layout(blocks)
                source = html_path.with_name('.%s.print.html' % html_path.stem)
                source.write_text(print_copy(page, plan), encoding='utf-8')
        cmd = _chrome_cmd(exe, str(Path(tmp) / 'profile'), offline, budget_ms) + ['--no-pdf-header-footer', '--print-to-pdf=%s' % pdf_path.resolve(), source.as_uri()]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return PrintResult(ok=False, pdf=None, note='PDF skipped: Chrome did not finish within %d seconds' % timeout)
        except OSError as exc:
            return PrintResult(ok=False, pdf=None, note='PDF skipped: Chrome could not start (%s)' % exc.__class__.__name__)
        finally:
            if source != html_path and source.exists():
                source.unlink()
    if proc.returncode != 0 or not pdf_path.exists() or pdf_path.stat().st_size < 100:
        tail = ' '.join((proc.stderr or '').strip().splitlines()[-2:])[:300]
        return PrintResult(ok=False, pdf=None, note='PDF skipped: Chrome exited with %s. %s' % (proc.returncode, tail))
    with open(pdf_path, 'rb') as fh:
        if fh.read(5) != b'%PDF-':
            return PrintResult(ok=False, pdf=None, note='PDF skipped: Chrome wrote something that is not a PDF')
    note = 'Printed with %s' % os.path.basename(exe)
    if plan:
        note += ('; layout pass: %d exhibit(s) floated so text fills the gap, charts drawn smaller for %d, %d exhibit(s) printed '
                 'ahead of the paragraph before them (planned %d pages, %d without the pass)') % (
            len(plan['moves']), len(plan['shrunk']), len(plan['swaps']), plan['after']['pages'], plan['before']['pages'])
        note = note.replace('charts drawn smaller for', 'charts or tables set smaller for')
    elif layout:
        note += '; layout pass skipped (the page could not be measured), printed in reading order'
    return PrintResult(ok=True, pdf=str(pdf_path), note=note, layout=plan)


__all__ = ['render_report', 'render_body', 'write_report', 'parse', 'number_exhibits', 'group_exhibits', 'table_html',
           'tiles_html', 'appendix_html', 'bold_share', 'bold_problems', 'find_chrome', 'print_pdf', 'PrintResult',
           'Report', 'ReportError', 'CSS', 'page_css', 'plan_layout', 'simulate', 'measure_blocks', 'print_copy']

"""The structure a filing's HTML gives and its cleaned text loses.

``research.html_to_text`` keeps a filing's words and line breaks and drops its markup. The markup carries what a
reader of the page sees at once and a reader of the text must guess:

* the table of contents' hyperlinks and the anchors they jump to (``<a href="#i7a">`` to ``<div id="i7a">``): where
  the filing itself says each item begins;
* which lines are cells of a table, and what kind of table: a data table (figures in its cells), a contents table
  (rows that link into the document or end in page numbers), a grid of short labels, or a one-row layout table
  that only places a heading beside its label. A data-table or contents cell is never a section heading (a 20-F's
  column header "Other" / "items4" is footnote 4 of a reconciliation table, not Item 4);
* page breaks (``page-break-before`` and ``-after``, ``<hr>``);
* heading style: bold and font size, so a heading can be told from a table header or a sentence in capitals.

``parse(document)`` returns the cleaned text, exactly as ``research.html_to_text`` makes it (markers are threaded
through the same normalization and removed, so every offset is an offset of that text), and a ``FilingStructure``
whose offsets are character offsets into it. ``register`` and ``structure_of`` keep the structure of a cleaned text
for the locators that are given only the text; a text with no structure (plain text, a test excerpt) is read by its
headings alone.
"""
from __future__ import annotations

import bisect
from collections import OrderedDict
import re

from .research import INVISIBLE_CHARACTERS, _PlainText

_OPEN, _CLOSE = '', ''
_MARK = re.compile(_OPEN + r'(\d+)' + _CLOSE)
_INVISIBLE = str.maketrans('', '', INVISIBLE_CHARACTERS)
_SPACES = re.compile(r'[ \t\r\f\v]+')
_HREF = re.compile(r'''(?i)href\s*=\s*["']#([^"'\s>]{1,200})["']''')
_VOID = frozenset({'br', 'hr', 'img', 'input', 'meta', 'link', 'area', 'base', 'col', 'wbr', 'param', 'source'})
_BOLD_TAGS = frozenset({'b', 'strong', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'})
_WEIGHT = re.compile(r'font-weight\s*:\s*(bold(?:er)?|[6-9]00)')
_SIZE = re.compile(r'font-size\s*:\s*([\d.]+)\s*(pt|px)')
_BREAK_BEFORE = re.compile(r'(?:page-break-before|break-before)\s*:\s*(?:always|page)')
_BREAK_AFTER = re.compile(r'(?:page-break-after|break-after)\s*:\s*(?:always|page)')
# A figure in a cell: a number, an amount, a percentage, a dash for nil ("—").
_FIGURE_CELL = re.compile(r'^[\s$(€£¥]*(?:\d[\d,.]*|—|–|-)\s*%?\)?\s*$')
# A page reference in a contents row: "45", "F-12", "15 - 29", "23-30, 36-41" (a comma before a space: "1,234" is a figure).
_PAGE_CELL = re.compile(r'^(?:page\s+)?(?:[A-Z]{1,2}-)?\d{1,3}(?:(?:\s*(?:[-–—]|to|and)\s*|,\s+)(?:[A-Z]{1,2}-)?\d{1,3})*$', re.I)
_BACK_LINK = re.compile(r'(?i)^(?:table\s+of\s+contents|back\s+to\s+(?:the\s+)?(?:top|contents|table\s+of\s+contents|index)|'
                        r'return\s+to\s+.{0,30}|contents|index|top|toc)$')


class _Marked(_PlainText):
    """``research._PlainText`` with markers for anchors, contents links, tables, page breaks and heading style."""

    def __init__(self, wanted):
        super().__init__()
        self.wanted = wanted
        self.events = []
        self.tables, self.table_stack = [], []
        self.links, self.link = [], None
        self.styles = []          # (tag, bold, size, break_after)
        self.last_style = None

    def mark(self, payload):
        self.events.append(payload)
        self.parts.append(f'{_OPEN}{len(self.events) - 1}{_CLOSE}')
        return len(self.events) - 1

    # -- style ---------------------------------------------------------------
    def _style(self):
        bold = any(entry[1] for entry in self.styles)
        size = next((entry[2] for entry in reversed(self.styles) if entry[2]), None)
        return bold, size

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if self.hidden:
            return
        attrs = {key: value or '' for key, value in attrs}
        style = attrs.get('style', '').lower().replace(' ', '')
        if _BREAK_BEFORE.search(style):
            self.mark(('break',))
        for name in (attrs.get('id'), attrs.get('name') if tag == 'a' else None):
            if name and name in self.wanted:
                self.mark(('anchor', name))
        if tag == 'a' and attrs.get('href', '').startswith('#') and self.link is None:
            self.link = {'href': attrs['href'][1:], 'text': [], 'event': None,
                         'table': self.table_stack[-1]['id'] if self.table_stack else None,
                         'row': len(self.table_stack[-1]['rows']) - 1 if self.table_stack else None}
            self.link['event'] = self.mark(('link', len(self.links)))
        if tag == 'table':
            table = {'id': len(self.tables), 'rows': [], 'start': self.mark(('table', len(self.tables))), 'end': None}
            self.tables.append(table)
            self.table_stack.append(table)
        elif tag == 'tr' and self.table_stack:
            self.table_stack[-1]['rows'].append([])
            self.table_stack[-1].setdefault('row_events', []).append(self.mark(('row', self.table_stack[-1]['id'])))
        elif tag in ('td', 'th') and self.table_stack:
            rows = self.table_stack[-1]['rows']
            if not rows:
                rows.append([])
            rows[-1].append([])
        if tag == 'hr':
            self.mark(('break',))
        if tag in _VOID:
            return
        size = None
        match = _SIZE.search(style)
        if match:
            value = float(match.group(1))
            size = round(value * 0.75 if match.group(2) == 'px' else value, 1)
        bold = tag in _BOLD_TAGS or bool(_WEIGHT.search(style))
        self.styles.append((tag, bold, size, bool(_BREAK_AFTER.search(style))))
        if len(self.styles) > 400:  # unclosed tags in an old filing: keep the stack bounded
            del self.styles[:100]

    def handle_endtag(self, tag):
        was_hidden = bool(self.hidden)
        super().handle_endtag(tag)
        if was_hidden:
            return
        if tag == 'a' and self.link is not None:
            self.link['end_event'] = self.mark(('link_end', len(self.links)))
            self.links.append(self.link)
            self.link = None
        if tag == 'table' and self.table_stack:
            table = self.table_stack.pop()
            table['end'] = self.mark(('table_end', table['id']))
        for position in range(len(self.styles) - 1, max(-1, len(self.styles) - 12), -1):
            if self.styles[position][0] == tag:
                breaks = any(entry[3] for entry in self.styles[position:])
                del self.styles[position:]
                if breaks:
                    self.mark(('break',))
                break

    def handle_data(self, data):
        if self.hidden:
            return
        if data.strip():
            style = self._style()
            if style != self.last_style:
                self.mark(('style', style[0], style[1]))
                self.last_style = style
            if self.link is not None:
                self.link['text'].append(data)
            if self.table_stack:
                rows = self.table_stack[-1]['rows']
                if rows and rows[-1]:
                    rows[-1][-1].append(data)
        super().handle_data(data)


def _flatten(raw):
    """(cleaned text, {event index: offset}) from the marked text, normalized exactly as ``research.html_to_text``."""
    out, positions, pending, offset = [], {}, [], 0
    for raw_line in raw.split('\n'):
        pieces = _MARK.split(raw_line)
        texts, marks = pieces[0::2], pieces[1::2]
        line = _SPACES.sub(' ', ''.join(texts)).strip()
        if not line:
            pending.extend(int(mark) for mark in marks)
            continue
        for event in pending:
            positions[event] = offset
        pending = []
        column, begun, spaced = 0, False, False
        for number, mark in enumerate(marks):
            piece = _SPACES.sub(' ', texts[number])
            if not begun:
                piece = piece.lstrip()
            if spaced and piece.startswith(' '):
                piece = piece[1:]
            if piece:
                begun, spaced = True, piece.endswith(' ')
            column += len(piece)
            positions[int(mark)] = offset + min(column, len(line))
        out.append(line)
        offset += len(line) + 1
    for event in pending:
        positions[event] = max(0, offset - 1)
    return '\n'.join(out), positions


def _cell_text(cell):
    return ' '.join(''.join(cell).split())


def _table_kind(table):
    """'data', 'contents', 'grid' or 'layout' (see the module docstring)."""
    rows = [[_cell_text(cell) for cell in row] for row in table['rows']]
    rows = [[cell for cell in row if cell] for row in rows]
    rows = [row for row in rows if row]
    if not rows:
        return 'layout'
    cells = [cell for row in rows for cell in row]
    words = [len(cell.split()) for cell in cells]
    if len(rows) == 1 or (len(rows) <= 3 and max(words) >= 40):
        return 'layout'  # a heading beside its label, a bullet beside its text, a page set in one cell
    if sum(1 for count in words if count >= 40) >= max(2, len(cells) // 3):
        return 'layout'  # prose set in cells
    linked = sum(1 for row in table.get('linked_rows', ()) if row)
    paged = [int(re.match(r'(?:page\s+)?(?:[A-Z]{1,2}-)?(\d{1,3})', row[-1], re.I).group(1)) for row in rows
             if len(row) >= 2 and _PAGE_CELL.match(row[-1]) and re.search(r'[A-Za-z]{3}', ' '.join(row[:-1]))]
    figures = sum(1 for cell in cells if _FIGURE_CELL.match(cell))
    rising = sum(1 for low, high in zip(paged, paged[1:]) if high >= low)
    if linked >= 3 or (len(paged) >= 3 and rising >= 0.75 * (len(paged) - 1) and figures <= len(paged) + len(rows)):
        return 'contents'
    if linked >= 3:
        return 'contents'
    if figures >= 2 and figures >= 0.15 * len(cells):
        return 'data'
    multi = sum(1 for row in rows if len(row) >= 2)
    if len(rows) >= 3 and multi >= 0.5 * len(rows) and sum(words) / len(words) <= 8:
        return 'grid'
    return 'layout'


class FilingStructure:
    """Anchors, contents links, table kinds, page breaks and heading style of one cleaned text (offsets into it)."""

    def __init__(self, text, anchors, links, tables, breaks, styles):
        self.text = text
        self.anchors = anchors              # id -> offset
        self.links = links                  # [{href, text, row, offset, table, target}]
        self.tables = tables                # [(start, end, kind, id)] sorted by start
        self.breaks = breaks                # sorted offsets of page breaks
        self._style_points = styles         # sorted [(offset, bold, size)]
        self._style_starts = [point[0] for point in styles]
        self._table_starts = [table[0] for table in tables]
        self.rows = {}                      # table id -> [[cell text]] (non-empty cells of non-empty rows)
        self.captions = []                  # [(start, end)] of data tables' one-cell title rows

    # -- tables --------------------------------------------------------------
    def table_at(self, offset):
        """(kind, table id) of the innermost table holding ``offset``, or None."""
        position = bisect.bisect_right(self._table_starts, offset) - 1
        best = None
        # Tables nest: walk back over the tables that start before the offset and keep the innermost that holds it.
        for index in range(position, max(-1, position - 40), -1):
            start, end, kind, number = self.tables[index]
            if start <= offset < end and (best is None or start > best[0]):
                best = (start, kind, number)
        return (best[1], best[2]) if best else None

    def cell_kind(self, offset):
        """'data', 'contents', 'grid' or 'layout' for a line inside a table, else None."""
        found = self.table_at(offset)
        return found[0] if found else None

    def never_heading(self, offset):
        """True when the line at ``offset`` is a cell of a data table, a contents table or a grid of labels (a data
        table's caption row aside)."""
        if self.cell_kind(offset) not in ('data', 'contents', 'grid'):
            return False
        position = bisect.bisect_right(self.captions, (offset, float('inf'))) - 1
        return not (position >= 0 and self.captions[position][0] <= offset < self.captions[position][1])

    # -- style ---------------------------------------------------------------
    def style(self, start, end):
        """(bold share of the line's letters, the font size most of them have) of ``text[start:end]``."""
        if not self._style_points:
            return 0.0, None
        position = max(0, bisect.bisect_right(self._style_starts, start) - 1)
        bold_letters = letters = 0
        sizes = {}
        index = position
        while index < len(self._style_points) and (index == position or self._style_points[index][0] < end):
            low = max(start, self._style_points[index][0])
            high = min(end, self._style_points[index + 1][0] if index + 1 < len(self._style_points) else end)
            if high > low:
                count = sum(1 for char in self.text[low:high] if char.isalpha())
                letters += count
                if self._style_points[index][1]:
                    bold_letters += count
                size = self._style_points[index][2]
                sizes[size] = sizes.get(size, 0) + count
            index += 1
        size = max(sizes, key=sizes.get) if sizes else None
        return (bold_letters / letters if letters else 0.0), size

    def body_size(self):
        """The font size most of the document's letters are set in (None when the filing states none)."""
        if not hasattr(self, '_body_size'):
            sizes = {}
            for index, (offset, _, size) in enumerate(self._style_points):
                high = self._style_points[index + 1][0] if index + 1 < len(self._style_points) else len(self.text)
                sizes[size] = sizes.get(size, 0) + (high - offset)
            self._body_size = max(sizes, key=sizes.get) if sizes else None
        return self._body_size

    def heading_style(self, start, end):
        """True when the line is set apart as a heading: bold, or larger than the body text."""
        bold, size = self.style(start, end)
        body = self.body_size()
        return bold >= 0.8 or bool(size and body and size >= body + 1)

    # -- contents --------------------------------------------------------------
    def contents_links(self):
        """The filing's contents: links that jump forward to an anchor of the document, in groups of four or more
        distinct targets (a table of contents, a CD&A's own list), each [{offset, target, text, row, table}]."""
        if hasattr(self, '_contents'):
            return self._contents
        forward = [link for link in self.links if link['target'] is not None and link['target'] > link['offset'] + 200 and
                   not _BACK_LINK.match(link['text'] or '')]
        groups, current = [], []
        for link in forward:
            if current and (link['table'] != current[-1]['table'] or link['offset'] - current[-1]['offset'] > 4000):
                groups.append(current)
                current = []
            current.append(link)
        if current:
            groups.append(current)
        self._contents = [group for group in groups if len({link['target'] for link in group}) >= 4]
        return self._contents

    def page_breaks(self):
        return self.breaks


def parse(document):
    """(cleaned text, FilingStructure) of an HTML filing; the text equals ``research.html_to_text(document)``."""
    if not isinstance(document, str):
        raise ValueError('Document must be decoded text')
    parser = _Marked(set(_HREF.findall(document)))
    parser.feed(document)
    if parser.link is not None:
        parser.links.append(parser.link)
    raw = ''.join(parser.parts).replace('\xa0', ' ').translate(_INVISIBLE)
    text, positions = _flatten(raw)
    anchors, breaks, styles, tables, table_rows, captions = {}, set(), [], [], {}, []
    for index, event in enumerate(parser.events):
        offset = positions.get(index)
        if offset is None:
            continue
        kind = event[0]
        if kind == 'anchor':
            anchors.setdefault(event[1], offset)
        elif kind == 'break':
            breaks.add(offset)
        elif kind == 'style':
            styles.append((offset, event[1], event[2]))
    for table in parser.tables:
        table['linked_rows'] = [False] * len(table['rows'])
    links = []
    for link in parser.links:
        offset = positions.get(link['event'])
        if offset is None:
            continue
        row_text = ''
        if link['table'] is not None:
            table = parser.tables[link['table']]
            if link['row'] is not None and 0 <= link['row'] < len(table['rows']):
                row_text = ' '.join(_cell_text(cell) for cell in table['rows'][link['row']] if _cell_text(cell))
                table['linked_rows'][link['row']] = True
        links.append({'href': link['href'], 'text': ' '.join(''.join(link['text']).split()), 'row': row_text,
                      'offset': offset, 'table': link['table'], 'target': None})
    for link in links:
        link['target'] = anchors.get(link['href'])
    for table in parser.tables:
        start = positions.get(table['start'])
        end = positions.get(table['end']) if table['end'] is not None else len(text)
        if start is None or end is None or end <= start:
            continue
        kind = _table_kind(table)
        tables.append((start, end, kind, table['id']))
        # A data table's title set as its own first row of one cell is the table's caption, a heading (a small filer's
        # "Summary Compensation Table" over its columns), not a cell of the table.
        events = table.get('row_events') or []
        # Rows of empty or zero-width cells above it (a spacer row a table sets above its banner) are not the first row.
        first_row = 0
        while first_row < min(3, len(table['rows']) - 1) and \
                not any(_cell_text(cell).strip('\u200b\u00a0 ') for cell in table['rows'][first_row]):
            first_row += 1
        first = [_cell_text(cell) for cell in table['rows'][first_row] if _cell_text(cell).strip('\u200b\u00a0 ')] \
            if table['rows'] else []
        if kind in ('data', 'grid') and len(first) == 1 and len(events) >= first_row + 2 and len(first[0].split()) <= 14 and \
                re.search(r'[A-Za-z]{3}', first[0]) and not _FIGURE_CELL.match(first[0]):
            low, high = positions.get(events[first_row]), positions.get(events[first_row + 1])
            if low is not None and high is not None and high > low:
                captions.append((low, high))
        rows = [[_cell_text(cell) for cell in row] for row in table['rows']]
        table_rows[table['id']] = [row for row in ([cell for cell in row if cell] for row in rows) if row]
    tables.sort()
    styles.sort(key=lambda point: point[0])
    found = FilingStructure(text, anchors, links, tables, sorted(breaks), styles)
    found.rows = table_rows
    found.captions = sorted(captions)
    return text, found


# ---------------------------------------------------------------------------
# The structure of a cleaned text, for locators that are given only the text

_REGISTRY = OrderedDict()
_REGISTRY_SIZE = 48


def register(text, structure):
    """Keep ``structure`` as the structure of the cleaned ``text`` (the most recent 48 texts)."""
    if structure is None:
        return
    _REGISTRY[text] = structure
    _REGISTRY.move_to_end(text)
    while len(_REGISTRY) > _REGISTRY_SIZE:
        _REGISTRY.popitem(last=False)


def structure_of(text):
    """The structure registered for ``text``, or None (plain text, an excerpt, a test)."""
    try:
        return _REGISTRY.get(text)
    except TypeError:
        return None

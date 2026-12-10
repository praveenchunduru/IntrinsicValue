"""A small reader for the PDFs headless Chrome prints, standard library only: the pages in order, every run of text with
its size and position as printed (through the content stream's transformation matrices), the text layer (through each
font's ToUnicode map) and the link targets. Enough to check a printed report; not a general PDF parser.
"""
import math
import re
import zlib

_OBJ = re.compile(rb'(\d+)\s+(\d+)\s+obj\b')
_TOKEN = re.compile(rb'\s*(?:(<<)|(>>)|(\[)|(\])|<([0-9A-Fa-f\s]*)>|\(((?:\\.|[^\\()])*)\)|(/[^\s/\[\]()<>{}%]*)'
                    rb'|([-+]?(?:\d+\.\d*|\.\d+|\d+))|([A-Za-z\'"*][A-Za-z0-9\'"*]*)|(%[^\n]*))', re.S)


def _mul(m1, m2):
    a, b, c, d, e, f = m1
    A, B, C, D, E, F = m2
    return (a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F)


def _unescape(s):
    out, i = bytearray(), 0
    while i < len(s):
        ch = s[i:i + 1]
        if ch == b'\\' and i + 1 < len(s):
            n = s[i + 1:i + 2]
            mp = {b'n': b'\n', b'r': b'\r', b't': b'\t', b'b': b'\b', b'f': b'\f', b'(': b'(', b')': b')', b'\\': b'\\'}
            if n in mp:
                out += mp[n]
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


class PDF:
    def __init__(self, path):
        with open(path, 'rb') as fh:
            self.data = fh.read()
        self.objs = {}
        for m in _OBJ.finditer(self.data):
            self.objs.setdefault(int(m.group(1)), m.end())
        self._cmaps = {}

    # objects
    def raw(self, num):
        start = self.objs[num]
        end = self.data.find(b'endobj', start)
        body = self.data[start:end]
        k = body.find(b'stream')
        return body if k < 0 else body[:k]

    def stream(self, num):
        start = self.objs[num]
        head = self.raw(num)
        k = self.data.find(b'stream', start + len(head) - 1)
        p = k + len(b'stream')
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
        if b'/FlateDecode' in head:
            data = zlib.decompress(data)
        return data

    def _ref(self, text, key):
        m = re.search(rb'/' + key + rb'\s+(\d+)\s+0\s+R', text)
        return int(m.group(1)) if m else None

    def pages(self):
        """Page object numbers in reading order."""
        root = self._ref(self.data[self.data.rfind(b'trailer'):], b'Root') if b'trailer' in self.data else None
        if root is None:
            m = re.search(rb'/Root\s+(\d+)\s+0\s+R', self.data)
            root = int(m.group(1))
        out = []

        def walk(num):
            body = self.raw(num)
            if re.search(rb'/Type\s*/Pages\b', body):
                kids = re.search(rb'/Kids\s*\[([^\]]*)\]', body).group(1)
                for k in re.findall(rb'(\d+)\s+0\s+R', kids):
                    walk(int(k))
            else:
                out.append(num)
        walk(self._ref(self.raw(root), b'Pages'))
        return out

    def page_height(self, page):
        m = re.search(rb'/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]', self.raw(page))
        return float(m.group(4)) - float(m.group(2)) if m else 792.0

    def page_width(self, page):
        m = re.search(rb'/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]', self.raw(page))
        return float(m.group(3)) - float(m.group(1)) if m else 612.0

    def fonts(self, page):
        body = self.raw(page)
        res = re.search(rb'/Resources\s+(\d+)\s+0\s+R', body)
        if res:
            body = self.raw(int(res.group(1)))
        m = re.search(rb'/Font\s*<<(.*?)>>', body, re.S)
        if not m:
            ref = self._ref(body, b'Font')
            m = re.search(rb'<<(.*?)>>', self.raw(ref), re.S) if ref else None
        return {k.decode(): int(v) for k, v in re.findall(rb'/([^\s/]+)\s+(\d+)\s+0\s+R', m.group(1))} if m else {}

    def cmap(self, font):
        """(code length in bytes, {code: text}) from the font's ToUnicode map."""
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
                        for k in range(hi - lo + 1):
                            v = int.from_bytes(base, 'big') + k
                            table[lo + k] = v.to_bytes(len(base), 'big').decode('utf-16-be', 'replace')
        self._cmaps[font] = (width, table)
        return self._cmaps[font]

    def decode(self, font, raw):
        width, table = self.cmap(font) if font is not None else (1, {})
        out = []
        for i in range(0, len(raw) - width + 1, width):
            code = int.from_bytes(raw[i:i + width], 'big')
            out.append(table.get(code, chr(code) if width == 1 and 32 <= code < 127 else '�'))
        return ''.join(out)

    def runs(self, page):
        """Text runs on a page: [{'text', 'x', 'y' (baseline, from the bottom), 'size' (as printed, in pt)}]."""
        fonts = self.fonts(page)
        body = self.raw(page)
        cont = re.search(rb'/Contents\s*(\[[^\]]*\]|\d+\s+0\s+R)', body).group(1)
        data = b'\n'.join(self.stream(int(n)) for n in re.findall(rb'(\d+)\s+0\s+R', cont))
        ident = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        ctm, stack, tm, tlm = ident, [], ident, ident
        font, size, leading = None, 0.0, 0.0
        ops, out, depth, arr = [], [], 0, None

        def show(raw_bytes):
            m = _mul(tm, ctm)
            out.append({'text': self.decode(fonts.get(font), raw_bytes), 'x': m[4], 'y': m[5],
                        'size': size * math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))})
        for t in _TOKEN.finditer(data):
            dopen, dclose, aopen, aclose, hexs, lit, name, num, op, comment = t.groups()
            if comment is not None:
                continue
            if dopen:
                depth += 1
                continue
            if dclose:
                depth -= 1
                continue
            if depth:
                continue
            if aopen:
                arr = []
                continue
            if aclose:
                ops.append(arr)
                arr = None
                continue
            val = None
            if hexs is not None:
                val = bytes.fromhex(re.sub(rb'\s', b'', hexs).decode() + ('0' if len(re.sub(rb'\s', b'', hexs)) % 2 else ''))
            elif lit is not None:
                val = _unescape(lit)
            elif name is not None:
                val = name[1:].decode('latin-1')
            elif num is not None:
                val = float(num)
            if op is None:
                if arr is not None:
                    arr.append(val)
                else:
                    ops.append(val)
                continue
            o = op.decode()
            if o == 'q':
                stack.append(ctm)
            elif o == 'Q':
                ctm = stack.pop() if stack else ident
            elif o == 'cm' and len(ops) >= 6:
                ctm = _mul(tuple(ops[-6:]), ctm)
            elif o == 'BT':
                tm = tlm = ident
            elif o == 'Tf' and len(ops) >= 2:
                font, size = ops[-2], ops[-1]
            elif o == 'TL' and ops:
                leading = ops[-1]
            elif o == 'Tm' and len(ops) >= 6:
                tm = tlm = tuple(ops[-6:])
            elif o in ('Td', 'TD') and len(ops) >= 2:
                if o == 'TD':
                    leading = -ops[-1]
                tlm = _mul((1.0, 0.0, 0.0, 1.0, ops[-2], ops[-1]), tlm)
                tm = tlm
            elif o == 'T*':
                tlm = _mul((1.0, 0.0, 0.0, 1.0, 0.0, -leading), tlm)
                tm = tlm
            elif o == 'Tj' and ops and isinstance(ops[-1], bytes):
                show(ops[-1])
            elif o == 'TJ' and ops and isinstance(ops[-1], list):
                show(b''.join(x for x in ops[-1] if isinstance(x, bytes)))
            elif o in ("'", '"') and ops and isinstance(ops[-1], bytes):
                tlm = _mul((1.0, 0.0, 0.0, 1.0, 0.0, -leading), tlm)
                tm = tlm
                show(ops[-1])
            ops = []
        return out

    def lines(self, page):
        """Text lines of a page, top to bottom: [{'text', 'y', 'size' (largest), 'min' (smallest)}]."""
        return self.join(self.runs(page))

    def column_lines(self, page, low, high, split):
        """The lines of a band of the page set in two columns (baselines from `low` to `high`, PDF points from the foot),
        read column by column: [left column's lines, right column's lines], each top to bottom. A run starting left of
        `split` is in the left column."""
        band = [r for r in self.runs(page) if low <= r['y'] <= high]
        return [self.join([r for r in band if r['x'] < split]), self.join([r for r in band if r['x'] >= split])]

    @staticmethod
    def join(runs):
        """Runs joined into lines, top to bottom, each line's runs left to right."""
        runs = sorted(runs, key=lambda r: (-round(r['y'] * 2) / 2.0, r['x']))
        lines = []
        for r in runs:
            if lines and abs(lines[-1]['y'] - r['y']) <= 1.0:
                ln = lines[-1]
                prev = ln['runs'][-1]
                est = prev['x'] + len(prev['text']) * prev['size'] * 0.45
                if r['x'] > est + prev['size'] * 0.6 and not prev['text'].endswith(' ') and not r['text'].startswith(' '):
                    ln['text'] += ' '
                ln['text'] += r['text']
                ln['runs'].append(r)
                ln['size'] = max(ln['size'], r['size'])
                ln['min'] = min(ln['min'], r['size'])
            else:
                lines.append({'text': r['text'], 'y': r['y'], 'size': r['size'], 'min': r['size'], 'runs': [r]})
        for ln in lines:
            ln['text'] = re.sub(r'\s+', ' ', ln['text']).strip()
        return [ln for ln in lines if ln['text']]

    def uris(self):
        return [_unescape(u).decode('latin-1') for u in re.findall(rb'/URI\s*\(((?:[^()\\]|\\.)*)\)', self.data)]

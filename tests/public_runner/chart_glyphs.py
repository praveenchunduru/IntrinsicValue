"""Real glyph widths for chart text, measured once in Chrome, so the geometry tests do not measure text with the estimate
they are meant to check.

fixtures/report_chart_glyphs.json holds, for each character the charts print (ASCII and the typographic characters the
estimate knows), its advance width, its ink ascent and descent, and how far its ink reaches left and right of its origin,
in thousandths of the font size, at each size and weight the
charts use, measured by Chrome's canvas in the charts' own font stack (report_charts.SANS) on macOS, the face the owner
reads them in. text_box() sums them: a label's box from these widths is the ink box Chrome draws, to within kerning, which
only narrows text. A character not in the table counts a full em.

Regenerate (on a Mac with Chrome): python chart_glyphs.py
"""
import bisect
import json
import platform
import re
import sys
import tempfile
from pathlib import Path

TABLE = Path(__file__).resolve().parent / 'fixtures' / 'report_chart_glyphs.json'
SIZES = (10, 10.5, 11, 11.5, 12, 13)
WEIGHTS = ('400', '600', '700')
EXTRA = '’‘“”–—−•×…éèàüöñçâêôûäëïÉ£€¥°±·'


def _chars():
    from investmentideas import report_charts as rc
    return ''.join(chr(c) for c in range(32, 127)) + ''.join(sorted(set(rc._SPECIAL) | set(EXTRA)))


_cache = {}


def table():
    if 't' not in _cache:
        _cache['t'] = json.loads(TABLE.read_text(encoding='utf-8'))
    return _cache['t']


def _at(size, weight, ch, what):
    """A character's metric (in canvas units at `size`), interpolated between the measured sizes."""
    t = table()
    wn = int(weight) if weight else 400
    w = '700' if wn >= 650 else ('600' if wn >= 550 else '400')
    sizes = t['sizes']
    k = bisect.bisect_left(sizes, size)
    if k < len(sizes) and abs(sizes[k] - size) < 1e-9:
        lo = hi = sizes[k]
    else:
        lo, hi = sizes[max(k - 1, 0)], sizes[min(k, len(sizes) - 1)]

    def one(s):
        v = t['metrics']['%g/%s' % (s, w)].get(ch)
        return (1000.0, 800.0, 250.0, 0.0, 1000.0)[what] if v is None else v[what]
    a, b = one(lo), one(hi)
    per = a if hi == lo else a + (b - a) * (size - lo) / float(hi - lo)
    return per / 1000.0 * size


def text_box(x, y, text, size=12, anchor='start', weight=None):
    """The ink box (x0, y0, x1, y1) of one line of chart text with its baseline at y, from the measured glyphs: the text
    advances by the sum of its characters' advances (the anchor places that run); its ink starts where the first visible
    character's ink starts and ends where the last one's ends; vertically it runs from the tallest ascent to the deepest
    descent of its characters."""
    s = str(text)
    w = sum(_at(size, weight, ch, 0) for ch in s)
    x0 = x if anchor == 'start' else (x - w / 2.0 if anchor == 'middle' else x - w)
    vis = [k for k, ch in enumerate(s) if not ch.isspace()]
    if not vis:
        return (x0, y, x0 + w, y)
    a, b = vis[0], vis[-1]
    left = x0 + sum(_at(size, weight, ch, 0) for ch in s[:a]) - _at(size, weight, s[a], 3)
    right = x0 + sum(_at(size, weight, ch, 0) for ch in s[:b]) + _at(size, weight, s[b], 4)
    asc = max(_at(size, weight, s[k], 1) for k in vis)
    desc = max(_at(size, weight, s[k], 2) for k in vis)
    return (left, y - asc, right, y + desc)


_JS = r"""<script>(function(){var cv=document.createElement('canvas').getContext('2d');var fam=FAMILY;var out={};
SIZES.forEach(function(s){WEIGHTS.forEach(function(w){var m={};cv.font=w+' '+s+'px '+fam;
var r=function(v){return Math.round(v/s*1e5)/1e2;};
CHARS.split('').forEach(function(c){var t=cv.measureText(c);m[c]=[r(t.width),r(t.actualBoundingBoxAscent),r(t.actualBoundingBoxDescent),
r(t.actualBoundingBoxLeft),r(t.actualBoundingBoxRight)];});out[s+'/'+w]=m;});});
var p=document.createElement('pre');p.id='__o';p.textContent=JSON.stringify(out);document.body.appendChild(p);})();</script>"""


def measure(chrome):
    """The table, measured by Chrome's canvas in the charts' font stack."""
    import html as _h
    from investmentideas import report_charts as rc
    from investmentideas import report_html as rh
    chars = _chars()
    js = _JS.replace('FAMILY', json.dumps(rc.SANS)).replace('SIZES', json.dumps(list(SIZES))).replace('WEIGHTS', json.dumps(list(WEIGHTS)))
    js = js.replace('CHARS', json.dumps(chars))
    page = '<!doctype html><html><head><meta charset="utf-8"></head><body>%s</body></html>' % js
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / 'g.html'
        p.write_text(page, encoding='utf-8')
        proc = rh._run_chrome(rh._chrome_cmd(chrome, str(Path(tmp) / 'profile'), True, 3000) + ['--dump-dom', p.as_uri()], 120)
    m = re.search(r'<pre id="__o">(.*?)</pre>', proc.stdout or '', re.S)
    metrics = json.loads(_h.unescape(m.group(1)))
    metrics = {'%g/%s' % (float(k.split('/')[0]), k.split('/')[1]): v for k, v in metrics.items()}
    ver = rh._run_chrome([chrome, '--version'], 30).stdout.strip()
    return {'about': 'Advance width, ink ascent, ink descent, ink left and ink right of each character, in thousandths of the font size, measured by '
                     "Chrome's canvas in report_charts.SANS. Regenerate with tests/public_runner/chart_glyphs.py.",
            'chrome': ver, 'platform': '%s %s' % (platform.system(), platform.mac_ver()[0] or platform.release()), 'font_stack': rc.SANS,
            'sizes': list(SIZES), 'weights': list(WEIGHTS), 'metrics': metrics}


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from investmentideas import report_html as rh
    exe = rh.find_chrome()
    if not exe:
        sys.exit('no Chrome found')
    t = measure(exe)
    TABLE.write_text(json.dumps(t, ensure_ascii=False, sort_keys=True) + '\n', encoding='utf-8')
    print('wrote', TABLE, len(t['metrics']), 'size/weight pairs,', len(next(iter(t['metrics'].values()))), 'characters')

"""Offline manuscript preflight and position-aware checks for the optional printer."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import unicodedata
from xml.etree import ElementTree


def preflight(folder):
    from investmentideas.initiation_charts import render
    from investmentideas.quality import parse_json
    folder = Path(folder)
    digests = {}

    def read(name):
        file = folder / name
        if file.is_symlink() or not file.is_file():
            raise ValueError(f'Missing or linked print input: {name}')
        data = file.read_bytes()
        digests[name] = sha256(data).hexdigest()
        return data

    def record(name):
        return parse_json(read(name).decode('utf-8'))

    ticker = record('standard.json')['ticker']
    expected = render(read('memo.md').decode('utf-8'), record('input-map.json'),
                      record('valuation.json'), record('analyst.json')['sections'])
    if read('memo.html') != expected.encode('utf-8'):
        raise ValueError('memo.html differs from the canonical rendering of memo.md and its chart inputs')
    return dict(ticker=ticker, files=digests)


def compact(s):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC',s))


def variants(text):
    # Chrome sometimes emits an absolutely positioned source badge last.
    yield compact(text)
    ref = re.fullmatch(r'(\[S\d+\])\s*(.+)',text,re.S)
    if ref:
        yield compact(ref[2]+ref[1])


def ordered(parts, extracted):
    """Consume each Markdown fragment once, in the order it is printed."""
    pieces = list(parts)
    pieces[0] = pieces[0].replace(' | ',' ')
    # Print layout places the review status before the title.
    pieces[0], pieces[1] = pieces[1], pieces[0]
    printed = compact(extracted)
    cursor = 0
    for i, text in enumerate(pieces,1):
        positions = [(printed.find(part,cursor),len(part)) for part in variants(text)]
        matches = [pos+size for pos,size in positions if pos!=-1]
        if not matches:
            raise ValueError(f'PDF fragment {i} is missing or out of order')
        cursor = min(matches)


def positions(slots, bbox):
    """Check words in the same page and rectangle as each rendered cell or paragraph."""
    pages = ElementTree.fromstring(bbox).findall('.//{*}page')
    if len(pages) != len(slots):
        raise ValueError('PDF and print layout page counts differ')
    count = 0
    for number, (page, expected) in enumerate(zip(pages,slots),1):
        words = []
        for node in page.iterfind('.//{*}word'):
            x = (float(node.get('xMin')) + float(node.get('xMax'))) / 2
            y = (float(node.get('yMin')) + float(node.get('yMax'))) / 2
            words.append((x,y,node.text or ''))
        for slot in expected:
            left,top,right,bottom = slot['box']
            actual = ''.join(word for x,y,word in words if left<=x<right and top<=y<bottom)
            if compact(actual) not in variants(slot['text']):
                raise ValueError(f"PDF text mismatch on page {number} at {slot['label']}")
            count += 1
    if not count:
        raise ValueError('No printable body regions were checked')
    return count


if __name__ == '__main__':
    # Run the repository renderer even when an older wheel is installed.
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    print(json.dumps(preflight(sys.argv[1])))

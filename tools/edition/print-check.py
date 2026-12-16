"""Fix line-wrapped bookmark titles in Chrome output, then verify the saved PDF."""
from pathlib import Path
import json
import sys
import subprocess
import unicodedata
import re
from markdown_it import MarkdownIt
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, TextStringObject

if not __debug__:
    raise RuntimeError('Verification requires Python assertions')
work = Path(sys.argv[1])
output = Path(sys.argv[2])
layout = json.loads((work / 'layout.json').read_text())
reader = PdfReader(work / 'book.pdf')
# Only touch bookmark titles. Keep the original tagged document tree, destinations
# and encoded page streams intact by saving an incremental revision.
writer = PdfWriter(reader, incremental=True)

def outlines(parent):
    while parent:
        item = parent.get_object()
        yield item
        yield from outlines(item.get('/First'))
        parent = item.get('/Next')

items = list(outlines(writer.root_object['/Outlines']['/First']))
assert len(items) == len(layout['headings']), (len(items),len(layout['headings']))
for node, (_, title) in zip(items,layout['headings']):
    node[NameObject('/Title')] = TextStringObject(title)
writer.add_metadata({'/Title':layout['headings'][0][1], '/Author':'IntrinsicValue'})
writer.write(output)
saved = PdfReader(output)
assert len(saved.pages)==layout['pages']

def flatten(seq):
    for item in seq:
        if isinstance(item,list):
            yield from flatten(item)
        else:
            yield item

bookmarks = [[str(saved.get_destination_page_number(b)+1),b.title] for b in flatten(saved.outline)]
assert bookmarks == layout['headings'], [(a,b) for a,b in zip(bookmarks,layout['headings']) if a!=b]
urls, anchors, annotations = set(), set(), []
for page in saved.pages:
    for ref in page.get('/Annots',[]):
        item = ref.get_object()
        annotations.append(item)
        if '/Dest' in item:
            anchors.add(str(item['/Dest']).lstrip('/'))
        elif '/A' in item:
            urls.add(item['/A']['/URI'])
        assert all(0 <= float(x) <= lim for x,lim in zip(item['/Rect'],[612,792]*2)), item
assert not (missing:=set(layout['external'])-urls), missing
assert len(annotations)>=layout['links'],(len(annotations),layout['links'])
dests = {str(k).lstrip('/'):saved.get_destination_page_number(v)+1 for k,v in saved.named_destinations.items()}
for name,number in layout['destinations']:
    assert dests.get(name)==number and name in anchors, (name,number,dests.get(name))
txt = subprocess.check_output(['pdftotext','-layout',output,'-']).decode()
pages = txt.split('\f')
if not pages[-1].strip():
    pages.pop()
assert len(pages)==len(saved.pages)
for i,s in enumerate(pages):
    assert len(s.strip())>200 and '\ufffd' not in s, i+1
    assert 'Contents' in s and 'Studies' in s and 'Sources' in s, i+1
print(f'Checked {len(bookmarks)} bookmarks, {len(annotations)} links, {len(anchors)} internal destinations and {len(urls)} source URLs in {len(pages)} pages.')

def compact(s):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC',s))
markdown = Path(sys.argv[3])/'memo.md'
tokens = MarkdownIt().enable('table').parse(markdown.read_text())
parts = [''.join(t.content for t in item.children) for item in tokens if item.type=='inline']
print_text = compact(subprocess.check_output(['pdftotext','-raw',output,'-']).decode())
# The title separator becomes a line break. Poppler reads the small reference
# labels on the left of the index after their descriptions in raw mode.
parts[0]=parts[0].replace(' | ',' ')
missing = [s for s in parts if compact(s) not in print_text and compact(re.sub(r'^(\[S\d+\]) (.+)',r'\2\1',s)) not in print_text]
assert not missing, missing[:4]
print(f'All {len(parts):,} source headings, paragraphs, list entries and table cells are present in extracted text.')

"""Compare two independent panels against the same rubric. Outputs private offline HTML."""
import argparse
from collections import Counter
from html import escape
import json
import re
from pathlib import Path

from . import report_eval

LABEL = dict(met='Pass', partial='Partial', fail='Fail', na='N/A', disputed='Split')
PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Research review · Edition comparison</title>
<style>
*{box-sizing:border-box}body{background:#f7f7f4;color:#163240;font:16px/1.52 system-ui,sans-serif;margin:0}
main{max-width:1120px;padding:2rem 4%;margin:auto}header{border-top:5px solid #00665d}
h1,h2,h3{font-family:Georgia,serif;line-height:1.17}h1{font-size:clamp(1.9rem,5vw,3.3rem);margin:.6rem 0}
h2{font-size:1.5rem;margin:1.7em 0 .5em}h3{font-size:1.18rem;margin:0 0 .4em}
small,.meta{font-size:.82rem;color:#445e68}strong{color:#13394a}
b{font-weight:650;color:#00665d}.cards,.pair{display:grid;grid-template-columns:1fr 1fr;gap:1rem}
.cards section,details{border:1px solid #cedad9;background:white;padding:1rem}
.cards section{border-top:3px solid #315365}.cards section:last-child{border-top-color:#007767}
.cards strong{font:2rem Georgia,serif;display:block}details{margin:0 0 .45em}
summary{cursor:pointer}summary span{display:inline-block;margin-right:.55rem;font-size:.82rem}
code{overflow-wrap:anywhere;color:#476572}blockquote{font:1rem/1.4 Georgia,serif;padding-left:.7rem;
border-left:2px solid #add1cc;margin:.6rem 0;color:#40575d;overflow-wrap:anywhere}
button,select,input{font:inherit;color:inherit;border:1px solid #94a5a8;padding:.46rem;background:white;
max-width:100%}button{cursor:pointer}nav{display:flex;flex-wrap:wrap;gap:.5rem;
background:#f7f7f4;padding:.65rem 0;position:sticky;top:0;border-bottom:1px solid #bcccca}
article{padding-top:.65rem}p{margin:.5rem 0 1rem}.pill{border-radius:.25rem;padding:.17rem .55rem;
background:#edf1f3;color:#2a4653;font-size:.84rem;font-weight:bold}
.met{color:#00594b;background:#e0f4ed}.fail{color:#912f11;background:#fdece2}
.partial,.disputed{color:#744303;background:#fff3d6}.mark{font-weight:650;color:#973d17}
aside{border-left:3px solid #ac5025;padding:.3rem .8rem;margin:.9rem 0;background:#ffefe3}
@media(max-width:710px){.pair,.cards{grid-template-columns:1fr}nav{position:static}main{padding:1rem}}
@media print{nav,button{display:none}.cards,details{break-inside:avoid}body{font-size:10pt}}
</style><main>"""
END = """<script>
const byId = id => document.getElementById(id);
const rows = Array.from(document.querySelectorAll('details'));
function filter(){
  let n = 0;
  const group = byId('group').value, word = byId('word').value.trim().toLowerCase();
  const state = byId('state').value;
  for (const row of rows) {
    row.hidden = (group && row.dataset.domain !== group) ||
      (state && !row.dataset.flags.split(' ').includes(state)) ||
      !row.textContent.toLowerCase().includes(word);
    if(!row.hidden) n++;
  }
  byId('found').textContent = n+' of '+rows.length+' criteria';
  for (const section of document.querySelectorAll('article'))
    section.hidden = !section.querySelector('details:not([hidden])');
}
for (const id of ['group','word','state']) byId(id).addEventListener('input',filter);
for (const id of ['open','close']) byId(id).onclick = () => {
  for(const row of rows) if(!row.hidden) row.open = id === 'open';
};
filter();
</script></main></html>"""


def _validate(report):
    rows = report['criteria']
    names = [report_eval.reviewer_id(name) for name in report['reviewers']]
    if (not re.fullmatch(r'[0-9a-f]{64}', report['snapshot']) or '' in names
            or len(set(names)) != len(names) or len(report['decisions']) != len(names)
            or not isinstance(report['holds'],list)):
        raise ValueError('Invalid snapshot, reviewers or hold record')
    eligible = 'eligible for editorial review'
    if not set(report['decisions']) <= {'hold',eligible}:
        raise ValueError('Invalid reviewer decisions')
    ready = (not report['holds'] and all(d == eligible for d in report['decisions']) and
             all(r['outcome']=='met' or (r['outcome']=='na' and not r['critical']) for r in rows))
    if report['decision'] != (eligible if ready else 'hold'):
        raise ValueError('Decision inconsistent with panel or open issues')
    if len(report['reviewers']) < 2 or len(rows) != len(report_eval.criteria()):
        raise ValueError('Expected two or more complete independent reviews')
    for row, criterion in zip(rows, report_eval.criteria()):
        fields = {k: criterion[k] for k in ('id', 'domain', 'critical', 'question')}
        if any(row[k] != v for k,v in fields.items()) or row['standard'] != criterion['pass']:
            raise ValueError('Cannot compare different rubrics')
        grades = [r['grade'] for r in row['judgments']]
        if any(not report_eval.reviewer_id(r.get('section')) for r in row['judgments']):
            raise ValueError('Regenerate the panel with section-specific evidence')
        if (len(grades) != len(report['reviewers']) or not set(grades) <= {'met','partial','fail','na'}
                or row['outcome'] != (grades[0] if len(set(grades)) == 1 else 'disputed')):
            raise ValueError('Panel results and judgments differ')
    if dict(Counter(r['outcome'] for r in rows)) != report['counts']:
        raise ValueError('Panel totals differ from the individual results')


def _summary(label, report):
    counts = report['counts']
    individual = []
    for i, name in enumerate(report['reviewers']):
        score = sum(r['judgments'][i]['grade'] == 'met' for r in report['criteria'])
        individual.append(escape(name)+' · '+str(score))
    other = ' · '.join(f'{counts.get(k,0)} {LABEL[k].lower()}' for k in ('partial','fail','disputed','na'))
    return (f'<section><b>{label}</b><strong>{counts.get("met",0)} / {len(report["criteria"])}</strong>'
            f'{other}<p>{"<br>".join(individual)}</p>'
            f'<small>Decision · {escape(report["decision"])}</small></section>')


def _pill(grade):
    return f'<span class="pill {grade}">{LABEL[grade]}</span>'


def _judgments(row, report, title):
    parts = [f'<section><h3>{title}</h3>']
    for reviewer, result in zip(report['reviewers'],row['judgments']):
        parts.append(f'{_pill(result["grade"])} <small>{escape(reviewer)} · {escape(result["section"])}</small>'
                     f'<blockquote>{escape(result["anchor"])}</blockquote><p>{escape(result["note"])}</p>')
    return ''.join(parts)+'</section>'


def render(before, after, title):
    """Display already validated receipts. No file access or remote resources in the result."""
    for report in (before, after):
        _validate(report)
    pairs = list(zip(before['criteria'], after['criteria']))
    gained = sum(a['outcome'] != 'met' and b['outcome'] == 'met' for a,b in pairs)
    lost = sum(a['outcome'] == 'met' and b['outcome'] != 'met' for a,b in pairs)
    groups = list(dict.fromkeys(b['domain'] for _,b in pairs))
    pieces = [PAGE, '<header><p class="meta">INTRINSICVALUE &nbsp; / &nbsp; INDEPENDENT REVIEW</p>',
              f'<h1>{escape(title)}</h1><p>Each pass requires agreement from every reader. '
              'A split records any disagreement. Partial and inapplicable judgments earn no points. '
              'This view compares saved grades. Check passages against the frozen manuscripts.</p></header>',
              '<div class="cards">', _summary('Earlier edition',before), _summary('Revised edition',after), '</div>',
              f'<p><b>{gained} new unanimous passes</b> · {lost} previous passes reopened. '
              'Differences may reflect the readers as well as the work. '
              'Expand any question for the evidence, reasoning and standard.</p>']
    for issue in after.get('holds',[]):
        pieces.append(f'<aside><strong>{escape(issue["area"])} · {escape(issue["id"])}</strong> '
                      f'{escape(issue["reason"])}</aside>')
    pieces += ['<nav><select aria-label="Outcome" id="state"><option value="">All outcomes</option>',
               *[f'<option value="{k}">{v}</option>' for k,v in (
                   ('open','Open questions'),('critical','Open critical questions'),('disputed','Split judgments'),
                   ('new','New passes'),('lost','Reopened'),('met','Pass'),('partial','Partial'),
                   ('fail','Fail'),('na','N/A'))],
               '</select><select aria-label="Domain" id="group"><option value="">All domains</option>',
               *[f'<option>{escape(s)}</option>' for s in groups], '</select>',
               '<input id="word" type="search" aria-label="Search" placeholder="Find a claim or ID">'
               '<button id="open">Expand</button><button id="close">Collapse</button></nav>',
               '<p class="meta" id="found" aria-live="polite"></p>']
    for group in groups:
        items = [(a,b) for a,b in pairs if b['domain']==group]
        score = sum(b['outcome']=='met' for a,b in items)
        pieces.append(f'<article><h2>{escape(group)} &nbsp; <small>{score} / {len(items)}</small></h2>')
        for a,b in items:
            outcome, prev = b['outcome'], a['outcome']
            flags = [outcome]
            if outcome not in ('met','na') or (b['critical'] and outcome!='met'):
                flags.append('open')
                if b['critical']:
                    flags.append('critical')
            if outcome != prev and 'met' in (prev,outcome):
                flags.append('new' if outcome=='met' else 'lost')
            badge = '<span class="mark">Critical</span>' if b['critical'] else ''
            pieces.append(f'<details data-domain="{escape(group)}" data-flags="{" ".join(flags)}">'
                          f'<summary><span>{escape(b["id"])}</span>{badge}{_pill(prev)} → {_pill(outcome)} '
                          f'{escape(b["question"])}</summary><p><b>Pass standard</b> {escape(b["standard"])}</p>'
                          '<div class="pair">'+_judgments(a,before,'Earlier')+_judgments(b,after,'Revised')+
                          '</div></details>')
        pieces.append('</article>')
    for label, report in (('Earlier',before),('Revised',after)):
        pieces.append(f'<p class="meta">{label} snapshot · <code>{escape(report["snapshot"])}</code></p>')
    return '\n'.join(pieces+[END])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('before', type=Path)
    p.add_argument('after', type=Path)
    p.add_argument('--title', default='Research review')
    args = p.parse_args()
    print(render(*(json.loads(path.read_text(encoding='utf-8')) for path in (args.before,args.after)), args.title))


if __name__ == '__main__':
    main()

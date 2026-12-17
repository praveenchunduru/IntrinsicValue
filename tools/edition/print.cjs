// Optional offline final typesetting, after compiling an initiation.
const fs = require('node:fs'), path = require('node:path'), {execFileSync} = require('node:child_process')
const {createHash} = require('node:crypto')
const root = __dirname
if(process.argv.length!==4)throw Error('Use node print.cjs EDITION OUTPUT.pdf')
const folder=path.resolve(process.argv[2]), edition=path.basename(folder), out=path.resolve(process.argv[3])
const python=process.env.PYTHON_READER || 'python3'
const {ticker,files}=JSON.parse(execFileSync(python,['-I','-B',path.join(root,'print_audit.py'),folder],{encoding:'utf8'}))
function checked(name){
  const file=path.join(folder,name)
  if(!fs.lstatSync(file).isFile())throw Error('Print input must be a local file')
  const data=fs.readFileSync(file)
  if(createHash('sha256').update(data).digest('hex')!==files[name])throw Error('Print input changed: '+name)
  return data.toString('utf8')
}
const verify=()=>Object.keys(files).forEach(checked)
const {chromium} = require('playwright')
if(!/^[A-Z0-9.-]{1,24}$/.test(ticker)||!out.endsWith('.pdf')||fs.existsSync(out))throw Error('Check issuer or use a new PDF path')
process.umask(0o077)
const css=fs.readFileSync(path.join(root,'print.css'),'utf8')
const temp=fs.mkdtempSync(path.join(require('node:os').tmpdir(),'edition-'))
fs.mkdirSync(path.dirname(out),{mode:0o700,recursive:true})
async function typeset({caseLabels,ticker}) {

  const main = document.querySelector('main')
  const mk = (tag,cls,txt) => {
    const n=document.createElement(tag)
    if(cls)n.className=cls
    if(txt)n.textContent=txt
    return n
  }
  const assert = (a,s) => {if(!a)throw Error(s)}
  const pad=n=>String(n).padStart(2,'0')
  const text=n=>n.textContent.trim()
  const norm=s=>s.normalize('NFKC').replace(/\s+/g,'')
  const metric=n=>n.getBoundingClientRect()
  const header=n=>n.matches('h2,h3,h4,h5,h6,p.label')
  const originalFooter=main.querySelector('footer')
  const disclaimer=originalFooter?.textContent.match(/Valuation research[^.]*\./)?.[0]||''
  originalFooter?.remove()
  const originalLinks=[...main.querySelectorAll('a')].map(n=>n.getAttribute('href'))
  const comparison=main.querySelector('table.iv-cases')
  if(comparison&&caseLabels.length===2&&!comparison.tHead){
    const row=comparison.createTHead().insertRow()
    const left=mk('th',null,caseLabels[0]),right=mk('th','r',caseLabels[1])
    right.colSpan=2
    row.append(left,right)
  }
  const sources=new Map()
  for(const n of main.querySelectorAll('p')) {
    const ref=n.firstElementChild
    if(ref?.matches('.cite') && text(n).startsWith(text(ref)) && /^\[S\d+\]$/.test(text(ref))) {
      n.classList.add('source')
      n.id='ref-'+text(ref).slice(1,-1)
      sources.set(text(ref), n)
    }
  }
  for(const caption of main.querySelectorAll('figure small')){
    if(!caption.childElementCount)caption.replaceChildren(...text(caption).split(/(\[S\d+\])/g).map(t=>sources.has(t)?mk('span','cite',t):t))
  }
  for(const n of main.querySelectorAll('.cite')) {
    const src=sources.get(text(n))
    if(!src||n.closest('.source,a')) continue
    const a=mk('a','cite',text(n))
    a.setAttribute('href',src.querySelector('a')?.getAttribute('href')||'#'+src.id)
    n.replaceWith(a)
  }
  // Make individual list items movable without losing list markers.
  for(const n of [...main.children])if(n.matches('ul,ol')) {
    let i=1
    for(const li of [...n.children]){
      const single=mk(n.localName,'item')
      if(n.localName==='ol')single.start=i++
      if(/^\//.test(text(li)))single.classList.add('input')
      single.append(li)
      n.before(single)
    }
    n.remove()
  }
  const nodes=[...main.children]
  for(const n of nodes){
    if(n.matches('p')&&n.firstElementChild?.matches('strong')&&text(n)===text(n.firstElementChild)) n.classList.add('label')
    if(n.matches('.table')) {
      const cols = n.querySelector('tr')?.children.length
      if(cols>=6)n.classList.add('wide')
      if(cols>=9)n.classList.add('tight')
    }
  }
  const split=nodes.findIndex(n=>n.matches('h2'))
  const opening=nodes.slice(0,split), blocks=nodes.slice(split)
  const snapshot=blocks.map(n=>norm(text(n))).join('')
  let chapter=0, study=0, section='Investment case', title='', number=''
  const chapters=[], evidence=[], studies=[]
  for(const n of blocks) {
    if(n.matches('h2')) {
      if(['Evidence','Supporting studies'].includes(text(n))){
        section=text(n)
        n.classList.add('part')
        title=section
        number=''
      } else {
        n.classList.add('chapter')
        n.dataset.n=number=pad(++chapter)
        title=text(n)
        chapters.push(n)
      }
    }
    if(n.matches('h3')) {
      title=text(n)
      if(section==='Supporting studies') {
        n.classList.add('study')
        n.dataset.n=number=pad(++study)
        studies.push(n)
      } else evidence.push(n)
    }
    if(n.matches('h5,h6')) n.setAttribute('aria-level',n.matches('h5')?'4':'5')
    n.dataset.section=section
    n.dataset.title=title
    n.dataset.number=number
  }
  const sheets=[]
  const page=(cls='',label='')=>{
    const sh=mk('section','sheet '+cls), area=mk('div','body')
    const head=mk('header'),left=mk('b'),right=mk('span',null,label)
    left.append(mk('em',null,ticker),document.createTextNode('Investment research'))
    head.append(left,right)
    sh.append(head,area)
    document.body.append(sh)
    sheets.push(sh)
    sh.id='p'+sheets.length
    if(metric(right).width > 490 || right.scrollWidth>right.clientWidth+1) {
      let t=label
      while(right.scrollWidth>right.clientWidth+1&&t.length>16){
        t=t.replace(/\s+\S+$/,'')
        right.textContent=t.replace(/[.,]+$/,'')+'…'
      }
    }
    return area
  }
  const cover=page('cover')
  const [heading,status,metadata,key]=opening
  const originalTitle=text(heading)
  const parts=originalTitle.split(' | ')
  if(parts.length===2)heading.replaceChildren(mk('span',null,parts[0]),document.createTextNode(parts[1]))
  const brand=mk('div','brand')
  const review=mk('span')
  review.append(...status.childNodes)
  brand.append(mk('b',null,'IntrinsicValue'),review)
  metadata.className='metadata'
  key.className='key'
  // A linked decision puts the owner return directly after the thesis.
  // Keep its supporting tables in the decision pages, in manuscript order.
  const owner=opening.findIndex(n=>/^Owner return\./.test(text(n)))
  const midpoint=owner>=4 ? owner+1 : opening.findIndex(n=>/^Capital at risk/.test(text(n)))+1 || opening.findIndex(n=>/^Business\./.test(text(n)))
  assert(midpoint>4,'Missing investment summary')
  cover.append(brand,heading,metadata,key)
  const lead=opening.slice(4,midpoint)
  lead.forEach(n=>n.className='intro')
  lead.at(-1).classList.add('risk')
  cover.append(...lead)
  const summary=page('summary','Investment case')
  const sTitle=mk('h2',null,'The investment decision')
  summary.append(sTitle)
  for(const n of opening.slice(midpoint)){
    if(n.matches('p'))n.className=summary.querySelector('figure')?'after':'verdict'
    summary.append(n)
  }
  // Split long decisions at block boundaries before numbering the contents.
  // Keep every table and figure whole. A block too tall still fails preflight.
  await document.fonts.ready
  const limit=680*4/3
  const decisions=[summary]
  if(metric(summary).height>limit){
    const chunks=[...summary.children].slice(1)
    const fingerprint=chunks.map(n=>norm(text(n))).join('')
    const target=Math.min(limit,metric(summary).height/Math.ceil(metric(summary).height/limit)+60)
    chunks.forEach(n=>n.remove())
    let area=summary
    for(const n of chunks){
      area.append(n)
      if(metric(area).height>target && area.childElementCount>2){
        const continuation=page('summary','Investment case')
        continuation.append(mk('h2',null,'The investment decision, continued'),n)
        decisions.push(continuation)
        area=continuation
      }
    }
    assert(decisions.flatMap(n=>[...n.children].slice(1)).map(n=>norm(text(n))).join('')===fingerprint,
           'Decision text or order changed')
  }

  const toc1=page('toc','Contents')
  const contents=Array.from({length:Math.max(1,Math.ceil(studies.length/27))},()=>page('toc','Contents'))
  const toc2=contents.at(-1)
  const measuring=mk('section','sheet')
  const box=mk('div','body')
  measuring.append(box)
  document.body.append(measuring)
  box.append(...blocks)
  main.remove()
  if(metric(cover).height>690*4/3)cover.parentNode.classList.add('dense')
  for (const n of box.querySelectorAll('.table')){
    if(n.scrollWidth>n.clientWidth+1)n.classList.add('tight')
    if(n.scrollWidth>n.clientWidth+1) n.querySelector('table').style.fontSize='8.15pt'
    if(n.scrollWidth>n.clientWidth+1) n.querySelector('table').style.overflowWrap='anywhere'
  }
  // Choose all page boundaries together. A paragraph, list item, figure or table is atomic.
  const sizes=blocks.map(n=>({h:metric(n).height,g:parseFloat(getComputedStyle(n).marginTop)}))
  const len=blocks.length, best=new Array(len+1).fill(Infinity),next=[]
  best[len]=0
  for(let i=len-1;i>=0;i--){
    let used=0,lastHead=0
    for(let j=i;j<len;j++){
      const n=blocks[j],following=blocks[j+1]
      if(j>i&&n.matches('.part'))break
      used+=sizes[j].h+(j===i?0:sizes[j].g)
      if(used>limit-.75)break
      if(header(n)){
        lastHead=used
        continue
      }
      if(lastHead>0 && used-lastHead<65 && following && !header(following))continue
      const partEnd=!following||following.matches('.part')
      const nextHeading=following&&header(following)
      const nextChapter=following?.matches('h2,h3')
      if(following?.matches('figure'))continue
      const empty=(limit-used)/limit
      const penalty=(
        48 + 355*Math.pow(empty,2)*(partEnd ? .52 : 1) +
        (used<limit*.47?115:0) +
        (nextChapter?-9:nextHeading?-3:0) +
        (following?.matches('.table')?8:0) +
        (n.matches('figure')?12:0) +
        (following?.matches('p.source')&&n.matches('p.source')?0:following?.matches('p.source')?22:0)
      )
      const score=best[j+1]+penalty
      if(score < best[i]) {best[i]=score;next[i]=j+1}
    }
  }
  assert(Number.isFinite(best[0]),'Could not paginate. Largest blocks '+JSON.stringify(sizes.map((v,i)=>[Math.round(v.h),text(blocks[i]).slice(0,50)]).sort((a,b)=>b[0]-a[0]).slice(0,5)))
  const range=[]
  for(let i=0;i<len;i=next[i]) {
    const n=blocks[i]
    const d=n.dataset
    const label=n.matches('h2,h3') ? d.section : d.title
    const area=page('chapter-body',label)
    const chunk=blocks.slice(i,next[i])
    area.append(...chunk)
    range.push([sheets.length,Math.round(metric(area).height*3/4),text(n).slice(0,56),text(chunk.at(-1)).slice(0,35)])
  }
  measuring.remove()
  assert([...document.querySelectorAll('.chapter-body .body')].map(n=>norm(text(n))).join('')===snapshot,'Content mismatch')
  const row=(dest,title,number='')=>{
    const a=mk('a','row')
    a.setAttribute('href','#'+dest.id)
    const num=dest.closest('.sheet').id.substring(1)
    if(number)a.append(mk('em',null,number))
    a.append(mk('span',null,title||text(dest)),mk('b',null,pad(num)))
    return a
  }
  toc1.append(mk('h2',null,'Contents'),mk('div','group','Investment case'),row(sheets[0],'Investment summary',''),row(sheets[1],text(sTitle),''))
  for(const n of decisions.slice(1))toc1.append(row(n.parentNode,text(n.firstElementChild)))
  for(const n of chapters)toc1.append(row(n,'',n.dataset.n))
  toc1.append(mk('div','group','Evidence'))
  for(const n of evidence)toc1.append(row(n))
  for(const [i,toc] of contents.entries()){
    toc.append(mk('h2',null,i?'Supporting studies, continued':'Supporting studies'))
    const perPage=Math.ceil(studies.length/contents.length)
    for(const n of studies.slice(i*perPage,(i+1)*perPage))toc.append(row(n,'',n.dataset.n))
  }
  if(sources.size)toc2.append(mk('div','group','Sources'),row(document.querySelector('#underlying-research')||[...sources.values()][0],'Source index'),mk('p','desc','Select a citation or a linked passage to open the source. Select Contents in the footer to return to the chapter list.'))
  for(const n of [toc1,...contents])if(metric(n).height>limit)n.parentNode.classList.add('compact')
  sheets.forEach((sh,i)=>{
    const ft=mk('footer'), nav=mk('div')
    ft.append(mk('span',null,disclaimer))
    for(const [p,t] of [[toc1,'Contents'],[contents[0],'Studies']]){
      const a=mk('a',null,t)
      a.setAttribute('href','#'+p.parentNode.id)
      nav.append(a)
    }
    if(sources.size){
      const ref=mk('a',null,'Sources')
      ref.setAttribute('href','#'+(document.querySelector('#underlying-research')||[...sources.values()][0]).id)
      nav.append(ref)
    }
    nav.append(mk('b',null,pad(i+1)),mk('i',null,'  /  '+sheets.length))
    ft.append(nav)
    sh.append(ft)
  })
  const errors=[]
  const links=[...document.querySelectorAll('a')].map(a=>a.getAttribute('href'))
  for(const s of originalLinks)if(!links.includes(s))errors.push('Missing link '+s)
  for(const href of new Set(links))if(href.startsWith('#')&&!document.getElementById(href.slice(1)))errors.push('Unresolved '+href)
  for(const sh of sheets){
    const body=sh.querySelector('.body')
    if(metric(sh.querySelector('footer')).top-metric(body).bottom<9)errors.push('Bottom '+sh.id+': '+metric(body).height*.75)
    for(const item of sh.querySelectorAll('.body>*,table,th,td')){
      if(item.scrollWidth>item.clientWidth+2||metric(item).right>metric(body).right+2)errors.push('Width '+sh.id+' '+item.localName+' '+text(item).slice(0,45))
    }
  }
  const destinations=[...new Set(links.filter(s=>s.startsWith('#')))].map(s=>[s.slice(1),Number(document.getElementById(s.slice(1))?.closest('.sheet').id.slice(1))])
  // Poppler gives word bounds in PDF points. Pin cells even when their
  // original text is repeated elsewhere in the same row or document.
  const slots=sheets.map(sh=>{
    const page=metric(sh), result=[]
    const save=(n,label)=>{
      const rect=metric(n)
      const box=[rect.left-page.left,rect.top-page.top,rect.right-page.left,rect.bottom-page.top].map(x=>x*.75)
      result.push({label,box,text:text(n)})
    }
    sh.querySelectorAll('.body > p,.body > .item > li,.body > h1,.body > blockquote').forEach((n,i)=>save(n,'block '+(i+1)))
    sh.querySelectorAll('.body table').forEach((table,i)=>{
      for(const row of table.rows)for(const cell of row.cells){
        save(cell,'table '+(i+1)+', row '+(row.rowIndex+1)+', cell '+(cell.cellIndex+1))
      }
    })
    return result
  })
  return {slots,errors,pages:sheets.length,range,destinations,front:sheets.slice(0,2+decisions.length+contents.length).map(n=>Math.round(metric(n.querySelector('.body')).height*.75)),sources:sources.size,links:links.length,external: [...new Set(links.filter(s=>/^https?:/.test(s)))],figures:document.querySelectorAll('figure').length,tables:document.querySelectorAll('.table').length,headings:[...document.querySelectorAll('h1,h2,h3,h4,h5,h6')].map(n=>[n.closest('.sheet').id.slice(1),n===heading?originalTitle:text(n)])}
}
;(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME,headless:true})
 try {
   const page=await browser.newPage({viewport:{width:816,height:1056}})
   await page.route('**/*',r=>r.abort())
   await page.emulateMedia({media:'print'})
   const original=checked('memo.html')
   const html=original.replace(/<style>[\s\S]*?<\/style>/,'<style>'+css+'</style>')
   if(/<(?:script|iframe|embed|object)\b|\son\w+\s*=/i.test(html))throw Error('Use a static generated manuscript')
   await page.setContent(html)
   const sourceMarkdown=checked('memo.md')
   const caseLabels=sourceMarkdown.split('\n').find(line=>line.startsWith('| Dispute |'))?.split('|').map(s=>s.trim()).filter(Boolean)||[]
   const result=await page.evaluate(typeset,{caseLabels,ticker})
   fs.writeFileSync(path.join(temp,'layout.json'),JSON.stringify({edition,...result},null,2))
   const {slots,range,external,headings,destinations,...summary}=result
   console.log({edition,...summary,urls:external.length,headings:headings.length})
   const draft=path.join(temp,'book.pdf')
   await page.pdf({path:draft,printBackground:true,preferCSSPageSize:true,tagged:true,outline:true})
   if(result.errors.length)throw Error(result.errors.join('\n'))
   const report=execFileSync('pdfinfo',[draft],{encoding:'utf8'})
   if(!new RegExp('Pages:\\s+'+result.pages+'\\b').test(report))throw Error(report)
   const staged=path.join(temp,'checked.pdf')
   verify()
   execFileSync(python,['-B',path.join(root,'print-check.py'),temp,staged,folder],{stdio:'inherit'})
   verify()
   fs.copyFileSync(staged,out,fs.constants.COPYFILE_EXCL)
   console.log(out)
 } finally {await browser.close();fs.rmSync(temp,{recursive:true,force:true})}
})().catch(e=>{console.error(e);process.exitCode=1})

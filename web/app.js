'use strict';
const $=id=>document.getElementById(id), esc=s=>String(s??'').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
const packed=JSON.parse(document.getElementById('payload').textContent);
async function unpack(str){
 const bytes=Uint8Array.from(atob(str),c=>c.charCodeAt(0));
 return new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).json()
}
const number=x=>x.toLocaleString('en-US'), code=b=>b.BillNumber.replace(/(\d+)/,' $1');
const date=b=>b.last_updated?new Date(b.last_updated).toLocaleDateString('en-US',{month:'short',day:'numeric',year:'numeric',timeZone:'America/New_York'}):'';
const icon=id=>'<svg class="icon" aria-hidden="true"><use href="#'+id+'"/></svg>';
const link=(url,text)=>url?'<a class="source" target="_blank" rel="noopener noreferrer" href="'+esc(url)+'">'+esc(text)+icon('open')+'</a>':'';
const label=text=>'<div class="label">'+esc(text)+'</div>';
const badge=b=>{
 const out=[];
 if(!b.has_text)out.push('<span class="tag">Metadata only</span>');
 if(b.act)out.push('<span class="tag act">'+esc(b.act)+'</span>');
 if(b.ai_review)out.push('<span class="tag warn">AI review needed</span>');
 return out.length?'<span class="badges">'+out.join('')+'</span>':''
};
const title=b=>b.subject||b.title||code(b);
const fiscal=b=>b.notes.some(n=>n.label.includes('Fiscal'));
const name=s=>s.toLowerCase().replace(/\b\w/g,c=>c.toUpperCase());
let agencies={},all,rows,active,saved=new Set(),key,limit,seq=0;
const rank=b=>$('agency').value?(b.scores[$('agency').value]||0):Math.max(0,...Object.values(b.scores));
// A quote can start or end inside an underline run. Keep markup in Bill text.
const quoteText = value => esc(value.replace(/<\/?ins>/g,''));
function heading(b){
 if(!b.briefs.length||!($('agency').value==='PDE'||$('signal').value.startsWith('PIMS')))return title(b);
 return reviewTitle(b)
}
function reviewTitle(b){
 if(!b.briefs.length)return '';
 if(b.briefs.includes('Recurring literacy report'))return 'Cyber charter attendance and literacy reporting';
 if(b.briefs.includes('Cyber charter reporting removed'))return 'District and cyber charter reporting changes';
 return b.briefs[0]
}
function updateSaved(){
 $('savedCount').textContent=number(saved.size);
 $('saved').setAttribute('aria-pressed',$('filter').value==='saved');
}
function topResults(){
 const results=$('results');
 results.scrollTop=0;
 // On phones the page scrolls while the search bar stays in view.
 if(results.getBoundingClientRect().top<0)results.scrollIntoView({block:'start'})
}
function closeFilters(){
 $('extra').hidden=true;
 $('toggle').setAttribute('aria-expanded','false');
 topResults()
}
$('about').onclick=()=>$('guide').showModal();
$('closeGuide').onclick=()=>$('guide').close();
$('toggle').onclick=()=>{
 if(!$('extra').hidden)return closeFilters();
 topResults();
 $('extra').hidden=false;
 $('toggle').setAttribute('aria-expanded','true');
 $('agency').focus()
};
$('done').onclick=()=>{closeFilters();$('toggle').focus()};
$('extra').onkeydown=e=>{if(e.key==='Escape')$('done').onclick()};

function render(){
 const agency=$('agency').value,signal=$('signal').value;
 updateSaved();
 const extraN=['agency','signal','filter','topic','kind'].filter(id=>$(id).value).length;
 $('filterLabel').textContent='Filters'+(extraN?' ('+extraN+')':'');
 $('browse').setAttribute('aria-pressed',!signal&&!agency&&!['saved','has_ai'].includes($('filter').value));
 $('brief').setAttribute('aria-pressed',signal==='PDE briefs');
 $('pims').setAttribute('aria-pressed',signal==='PIMS mentioned');
 $('aiView').setAttribute('aria-pressed',!signal&&!agency&&$('filter').value==='has_ai');
 const query=$('q').value.trim().toLowerCase().replace(/\b([hs][br])\s+(?=\d)/g,'$1').replace(/\b([hs][br])0+(\d+)/g,'$1$2');
 const filter=$('filter').value,kind=$('kind').value,topic=$('topic').value,sort=$('sort').value;
 rows=all.filter(b=>(!agency||b.scores[agency])&&(!signal||b.signals.includes(signal))&&b.BillNumber.startsWith(kind)&&(!topic||b.topics.includes(topic)||topic==='AI topic · '+b.ai?.topic.label||topic==='AI reporting · '+b.ai?.reporting.label)&&
  (!filter||(filter==='saved'?saved.has(b.BillNumber):filter==='fiscal'?fiscal(b):filter==='actuarial'?b.notes.some(n=>n.label.includes('Actuarial')):b[filter]))&&
  (!query||(/^[hs][br]\d+$/.test(query)?b.BillNumber.toLowerCase()===query:b.search.includes(query))));
 rows.sort((a,b)=>sort==='num'?a.BillNumber.localeCompare(b.BillNumber,'en',{numeric:true}):
  (sort==='score'&&(rank(b)-rank(a)||b.briefs.length-a.briefs.length))||(sort==='text'&&Number(b.has_text)-Number(a.has_text))||b.last_updated.localeCompare(a.last_updated));
 $('count').textContent=number(rows.length)+(rows.length===1?' result':' results');
 $('export').disabled=!rows.length;
 if($('extra').hidden)topResults();
 limit=50;
 active=rows[0];
 list();
 show(active)
}
function resultItem(b,i){
 const agency=$('agency').value;
 const context=agency?agency+' '+rank(b)+'/100':name(b.prime);
 const pims=b.signals.includes('PIMS mentioned')&&!$('signal').value.startsWith('PIMS');
 const meta=[context,pims?'PIMS':'',$('sort').value==='score'?'':date(b)].filter(Boolean);
 const mark=saved.has(b.BillNumber)?icon('bookmark')+'<span class="usa-sr-only">Saved</span>':'';
 return '<button type="button" class="item" data-index="'+i+'" aria-current="'+(active===b)+'">'+
  '<span class="clamp">'+esc(heading(b))+'</span>'+
  '<span class="item-meta"><strong>'+code(b)+mark+'</strong>'+meta.map(t=>'<span>'+esc(t)+'</span>').join('')+'</span></button>'
}
function list(){
 $('list').innerHTML=rows.slice(0,limit).map(resultItem).join('')+
 (limit<rows.length?'<button type="button" id="more">Show more results</button>':rows.length?'':'<div class="empty">No measures match your filters.<br><button type="button" class="clear" id="clear-empty">Show all legislation</button></div>')
}
function cite(f){
 const ref=[f.section?'§ '+f.section:'','Extract line '+f.line,f.change].filter(Boolean).join(' · ');
 return '<div class="cite '+(f.change==='Deletion'?'remove':'')+'"><div class="small">'+esc(ref)+'</div>'+esc(f.excerpt)+
 (f.flags?'<div class="tags">'+[...f.flags,...f.domains].map(t=>'<span class="tag">'+esc(t)+'</span>').join('')+'</div>':'')+'</div>'
}
function impactPanel(b,d){
 const impact=d.impact,signal=$('signal').value;
 const filterMap={'PIMS mentioned':'PIMS','PIMS change':'PIMS','PIMS deletion':'PIMS','Reporting changes':'Reporting'};
 const selected=filterMap[signal]||signal;
 const sorted=Object.entries(impact.scores).sort((a,b)=>b[1].score-a[1].score);
 const scores=sorted.map(([k,v])=>'<div class="line"><b>'+esc(agencies[k])+' · '+v.score+'/100</b><br>'+esc(v.source)+' · '+esc(v.term)+(v.line?' · Extract line '+v.line:'')+(v.excerpt?'<p class="fine">'+esc(v.excerpt)+'</p>':'')+'</div>').join('');
 const briefs=impact.cards.map(c=>'<div class="reading"><h3>'+esc(c.title)+'</h3><div class="summaryrow"><span>'+icon('user')+esc(c.actor)+'</span><span>'+icon('calendar')+esc(c.timing)+'</span></div><p>'+esc(c.reading)+'</p><p class="next"><strong>Suggested review</strong>'+esc(c.question)+'</p><details><summary>View supporting text ('+c.evidence.length+')</summary>'+c.evidence.map(cite).join('')+'</details></div>').join('');
 let html='<div class="spread"><span class="small">'+(b.briefs.length?b.briefs.length+(b.briefs.length===1?' review issue':' review issues'):esc(impact.coverage))+'</span><div class="links">'+link(b.url,'Official record')+link(b.pdf,'Bill PDF')+'</div></div>';
 if(!b.act&&briefs)html+='<p class="fine">These provisions are proposals in this print. No act is recorded in this snapshot.</p>';
 if(briefs)html+=briefs+'<p class="fine">Review questions are analyst suggestions. '+link('https://www.pa.gov/agencies/education/data-and-reporting/pennsylvania-information-management-system-pims/manuals-and-calendar','PIMS manuals and calendar')+'</p>';
 if(impact.coverage!=='Native text')html+='<div class="notice">Only metadata was scored. Full text is required to identify reporting and timing provisions.</div>';
 html+='<details class="scorelist" '+(!briefs?'open':'')+'><summary>Agency scores and reasons ('+sorted.length+')</summary><p class="fine">Priority uses the strongest evidence for each department. A score is neither a probability nor a compliance finding. Metadata tops out at 60. A changed passage naming PIMS scores 100 for PDE.</p>'+(scores||'No department matched the current profiles.')+'</details>';
 if(impact.findings.length){
  const options=['All passages','PIMS','Reporting','Timing','Funding','School entities','Deletions','Reporting changes','PIMS change','PIMS deletion'];
  const mode=options.includes(signal)?signal:options.includes(selected)?selected:b.signals.includes('PIMS mentioned')?'PIMS':b.signals.includes('Reporting changes')?'Reporting changes':'All passages';
  html+='<h3>Flagged passages</h3><div class="fine">Check who acts, what changes and when. Timing includes effective dates. A funding mention alone does not establish a cost. Line numbers refer to the extracted text.</div><select id="within" aria-label="Passage type">'+options.map(k=>'<option '+(k===mode?'selected':'')+'>'+k+'</option>').join('')+'</select><div id="matches"></div>';
 }
 return html
}
function passages(impact){
 const dropdown=$('within');
 if(!dropdown||!impact.findings.length)return;
 const update=()=>{
  const val=dropdown.value||'All passages';
  const matches=impact.findings.filter(f=>{
   if(val==='All passages')return true;
   if(val==='Deletions')return f.change==='Deletion';
   if(val==='PIMS deletion')return f.change==='Deletion'&&f.flags.includes('PIMS');
   if(val==='Reporting changes'||val==='PIMS change')return f.change==='Added or revised'&&f.flags.includes(val.split(' ')[0]);
   return f.flags.includes(val)
  });
  $('matches').innerHTML='<small>'+matches.length+(matches.length===1?' matching passage</small>':' matching passages</small>')+matches.map(cite).join('')
 };
 dropdown.onchange=update;update()
}
async function show(b,moveFocus=false){
 const request=++seq;
 if(!b){$('detail').innerHTML='<div class="empty">Search by bill number or clear a filter to see more measures.</div>';return}
 let d;
 try{d=await unpack(packed[b.BillNumber])}catch{
  if(request===seq){$('detail').innerHTML='<button type="button" class="back" id="back">← Results</button><div class="notice">Could not read this measure. '+link(b.url,'Open official record')+'</div>';$('back').onclick=back}
  return
 }
 if(request!==seq)return;
 const tabs=['Overview','Bill text','History ('+d.actions.length+')','Notes ('+b.notes.length+')'];
 tabs.push('Impact');if(d.analysis)tabs.push('AI analysis');
 $('detail').innerHTML='<button type="button" class="plain back" id="back">← Results</button><div class="hero"><div class="spread"><div class="flex"><span class="id">'+code(b)+'</span>'+badge(b)+'</div><button type="button" id="save"></button></div>'+
 '<h2 id="measureTitle" tabindex="-1">'+esc(heading(b))+'</h2><div class="small">'+'Prime sponsor '+esc(name(b.prime)||'unavailable')+' · PN '+(b.pn??'—')+(date(b)?' · Updated '+date(b):'')+'</div></div>'+
 '<nav class="tabs" aria-label="Measure sections">'+[4,0,1,2,3,5].filter(i=>tabs[i]).map(i=>'<button type="button" aria-controls="body" data-tab="'+i+'">'+tabs[i]+'</button>').join('')+'</nav><div id="body"></div>';
 $('detail').scrollTop=0;
 const savedLabel=()=>{updateSaved();$('save').innerHTML=icon('bookmark')+(saved.has(b.BillNumber)?'Saved':'Save');$('save').setAttribute('aria-pressed',saved.has(b.BillNumber))};
 savedLabel();
 $('save').onclick=()=>{
  if(saved.has(b.BillNumber))saved.delete(b.BillNumber);else saved.add(b.BillNumber);
  $('announce').textContent=code(b)+(saved.has(b.BillNumber)?' saved':' removed from saved measures');
  try{localStorage.setItem(key,JSON.stringify([...saved]))}catch{$('announce').textContent+=' for this visit only'}
  savedLabel();if($('filter').value==='saved'){render();back()}else list()
 };
 $('back').onclick=back;
 const doc=d.document, links='<div class="flex links">'+link(b.url,'Official record')+link(b.pdf,'Bill PDF')+link(b.memo,'Sponsor memo')+'</div>';
 function tab(i){
  document.querySelectorAll('[data-tab]').forEach(el=>el.setAttribute('aria-pressed',+el.dataset.tab===i));
  let html=b.reverted?'<div class="notice">Restored PN '+b.pn+' after PN '+b.highest+'. The higher number is an earlier version.</div>':'';
  if(i===0){
   html+=(b.subject||heading(b)!==b.title?label('Official short title')+'<p>'+esc(b.title)+'</p>':'')+
    label('Latest action')+'<p>'+esc(b.last||'No action listed')+'</p>'+links+
    (b.subject?'<p class="small">Sponsor memo subject · '+esc(b.subject)+'</p>':'')+
    (b.topics.length?label('Topic matches')+b.topics.map(x=>'<span class="tag">'+esc(x)+'</span> ').join(''):'')+
    '<details><summary>Sponsors ('+d.sponsors.length+')</summary>'+d.sponsors.map(s=>'<div class="line">'+esc([s.name,s.party,'District '+s.district].join(' · '))+(s.sequence==='01'?' · Prime':'')+'</div>').join('')+'</details>';
  }else if(i===1){
   html+=links+(doc?'<p class="small">'+(doc.format==='PDF'?'PDF fallback. Line numbers and markup may be inaccurate.':'<ins>Addition</ins> · <del>Struck text</del> · [Proposed deletion]')+'</p><pre>'+esc(doc.text).replace(/~~([\s\S]*?)~~/g,'<del>$1</del>').replace(/&\#60;ins&\#62;/g,'<ins>').replace(/&\#60;\/ins&\#62;/g,'</ins>')+'</pre>':'<p>This snapshot links to the official text. No local extraction is included for this measure.</p>');
  }else if(i===2){
   html+=[...d.actions].reverse().map(a=>'<div class="line"><small>'+esc([a.chamber==='H'?'House':a.chamber==='S'?'Senate':'',a.printersNumber?'PN '+Number(a.printersNumber):'',a.date].filter(Boolean).join(' · '))+'</small><br>'+esc(a.fullAction||a.verb)+'</div>').join('');
  }else if(i===3){
   html+=b.notes.map(n=>{
    const local=doc?.notes.find(x=>x.url===n.url);
    return '<div class="line">'+link(n.url,n.label+' · PN '+n.pn)+(n.pn!==b.pn?'<div class="notice">Different print from the current bill. Check the scope before using this estimate.</div>':'')+(local?'<details><summary>Read extracted text</summary><pre>'+esc(local.text)+'</pre></details>':'')+'</div>'
   }).join('')||'<p>No fiscal or actuarial note listed. The fiscal impact is unknown.</p>';
  }else if(i===4){html+=impactPanel(b,d)}else{
   const a=d.analysis;
   if(a.decisions){
    html+='<div class="ai-section"><div class="ai-meta"><span class="small">Classification · '+esc(a.decision_model)+'</span><span class="small">Model confidence</span></div><div class="ai-grid">';
    for(const [key,title] of [['topic','Primary topic'],['reporting','PDE reporting']]){
     const item=a.decisions[key];
     if(!item)continue;
     const pct=Math.max(0,Math.min(100,100*item.confidence));
     const alt=item.probabilities?Object.entries(item.probabilities).filter(([k,v])=>k!==item.choice&&v>=.15).slice(0,2).map(([k,v])=>k.replace(/_/g,' ')+' ('+(100*v).toFixed(0)+'%)').join(', '):'';
     html+='<div class="ai-card'+(item.review?' review':'')+'"><div class="kicker">'+esc(title)+'</div><div class="decision">'+esc(item.label)+'</div><div class="conf-row"><span class="tag">'+pct.toFixed(1)+'% confidence</span>'+(item.review?'<span class="tag warn">Review needed</span>':'')+'</div><div class="ai-bar" aria-hidden="true"><span style="width:'+pct.toFixed(1)+'%"></span></div>'+(alt?'<div class="small" style="margin-top:.45rem">Also considered: '+esc(alt)+'</div>':'')+'</div>';
    }
    html+='</div></div>';
   }
   if(a.summary){
    html+='<div class="ai-section"><div class="ai-meta"><span class="small">AI draft · '+esc(a.model)+' · Verify each claim against official text.</span></div><div class="ai-summary">'+esc(a.summary)+'</div>';
    if(a.relevance){
     html+='<div class="facts"><div>'+label('Responsible party')+esc(a.responsible_party)+'</div><div>'+label('Stakeholders')+esc(a.stakeholders)+'</div><div>'+label('Effective date')+esc(a.effective_date)+'</div><div>'+label('Start / sunset year')+(a.start_year??'—')+' / '+(a.end_year??'—')+'</div></div>';
     html+=label('Education reporting')+'<p>'+esc(a.reporting_impact)+'</p>';
     html+=label('Agency relevance ('+a.relevance.length+')')+(a.relevance.map(r=>'<div class="agency-card"><div class="agency-head"><span class="tag '+(r.rating>=4?'high':'ai')+'">'+esc(r.code)+' · '+r.rating+'/5</span><strong>'+esc(agencies[r.code]||r.code)+'</strong></div><div>'+esc(r.reason)+'</div><blockquote>'+quoteText(r.excerpt)+'</blockquote></div>').join('')||'<p class="small">None identified</p>');
     html+='<div class="fiscal-box">'+(a.funding===0?'':label('Estimated dollar impact')+'<div class="fiscal-amt">'+(a.funding==null?'Unknown':a.funding.toLocaleString('en-US',{style:'currency',currency:'USD'}))+'</div>')+label('Fiscal impact')+'<p style="margin-bottom:0">'+esc(a.fiscal_impact)+'</p></div>';
    }else{
     html+=label('Agencies')+'<p>'+esc(a.agencies.join(', '))+'</p><div class="fiscal-box">'+label('Fiscal impact')+'<p style="margin-bottom:0">'+esc(a.fiscal_impact)+'</p></div>';
    }
    html+=label('Bill excerpt')+'<blockquote>'+quoteText(a.excerpt)+'</blockquote></div>';
   }
   html+=links
  }
  $('body').innerHTML=html;
  if(i===4)passages(d.impact)
 }
 document.querySelectorAll('[data-tab]').forEach(el=>el.onclick=()=>tab(+el.dataset.tab));tab($('agency').value||$('signal').value?4:0);
 if(moveFocus){$('detail').focus({preventScroll:true});$('announce').textContent=code(b)+' selected. '+heading(b)}
}
function back(){
 document.body.classList.remove('viewing');
 const target=$('list').querySelector('[aria-current=true]')||$('q');
 target.focus()
}
$('list').onclick=e=>{
 if(e.target.id==='clear-empty'){$('reset').onclick();return}
 if(e.target.id==='more'){const first=limit;limit+=50;list();$('list').querySelector('[data-index="'+first+'"]')?.focus();return}
 const el=e.target.closest('[data-index]');if(!el)return;
 active=rows[+el.dataset.index];$('list').querySelector('[aria-current=true]')?.setAttribute('aria-current',false);el.setAttribute('aria-current',true);
 document.body.classList.add('viewing');
 show(active,true);
 if(matchMedia('(max-width:48rem)').matches)window.scrollTo(0,0)
};
$('export').onclick=()=>{
 const data=[['Bill','PN','Prime sponsor','Title','Memo subject','Act','Last updated UTC','Last action','Topics','Official record','PDF','Notes','Coverage','Impact signals','Data areas to review','Briefs','AI topic','Topic confidence','AI reporting','Reporting confidence','AI review needed','AI agency ratings',...Object.keys(agencies)],
 ...rows.map(b=>[b.BillNumber,b.pn,b.prime,b.title,b.subject,b.act,b.last_updated,b.last,b.topics.join(' | '),b.url,b.pdf,b.notes.map(n=>n.url).join(' | '),b.coverage,b.signals.join(' | '),b.areas.join(' | '),b.briefs.join(' | '),b.ai?.topic.label??'',b.ai?.topic.confidence??'',b.ai?.reporting.label??'',b.ai?.reporting.confidence??'',b.ai_review??'',b.ai_agencies?.join(' | ')??'',...Object.keys(agencies).map(k=>b.scores[k]||0)])];
 const quote=v=>'"'+String(v??'').replace(/^\s*[=+@-]/,"'$&").replace(/"/g,'""')+'"';
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['\ufeff'+data.map(r=>r.map(quote).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}));a.download=key+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
};
unpack('__PACKED_INDEX__').then(data=>{
 agencies=data.agencies;
 Object.entries(agencies).forEach(([k,v])=>$('agency').add(new Option(v+' ('+k+')',k)));
 all=data.bills;
 ['PDE briefs','PIMS mentioned','PIMS change','PIMS deletion','Reporting changes','Timing','Funding','School entities','Deletions'].forEach(t=>$('signal').add(new Option(t,t)));
 $('allN').textContent=number(all.length);
 $('briefN').textContent=all.filter(b=>b.briefs.length).length;
 $('pimsN').textContent=all.filter(b=>b.signals.includes('PIMS mentioned')).length;
 const aiCount=all.filter(b=>b.has_ai).length;
 $('aiN').textContent=number(aiCount);
 $('aiView').hidden=!aiCount;
 $('brief').disabled=!all.some(b=>b.briefs.length);
 $('pims').disabled=!all.some(b=>b.signals.includes('PIMS mentioned'));
 key='legi-pa-'+data.session;const [year,s]=data.session.split('_');
 try{saved=new Set(JSON.parse(localStorage.getItem(key)||'[]').filter(id=>Object.hasOwn(packed,id)))}catch{}
 $('session').textContent=year+'–'+(+year+1)+' · '+(+s?'Special session '+s:'Regular session');
 $('total').textContent=data.exported?'Updated '+data.exported.replace(/(\d{4}) .*/, '$1').replace(/^([A-Za-z]{3})[a-z]+ /,'$1 '):'';
 $('coverage').textContent=number(all.filter(b=>b.coverage==='Native text').length)+' full texts screened out of '+number(all.length)+' measures. Verify findings against official records.';
 $('scope').textContent=number(all.length)+' measures · '+all.filter(b=>b.act).length+' acts · '+number(all.filter(fiscal).length)+' with fiscal notes · '+all.filter(b=>b.coverage==='Native text').length+' full texts screened · '+(data.exported||'');
 all.forEach(b=>b.search=[b.BillNumber,b.title,b.subject,b.prime,b.act,...b.committees,reviewTitle(b),...b.briefs,...b.areas,...b.signals,...Object.keys(b.scores)].join(' ').toLowerCase());
 [...new Set(all.flatMap(b=>b.topics))].sort().forEach(t=>$('topic').add(new Option(t,t)));
 if(all.some(b=>b.has_ai))$('filter').add(new Option('AI analysis available','has_ai'));
 if(all.some(b=>b.ai_review))$('filter').add(new Option('AI classification needs review','ai_review'));
 if(all.some(b=>b.ai_topic_review))$('filter').add(new Option('AI topic needs review','ai_topic_review'));
 if(all.some(b=>b.ai_reporting_review))$('filter').add(new Option('AI reporting needs review','ai_reporting_review'));
 for(const key of ['topic','reporting']){
  const options=new Set(all.filter(b=>b.ai).map(b=>'AI '+key+' · '+b.ai[key].label));
  [...options].sort().forEach(t=>$('topic').add(new Option(t,t)))
 }
 ['kind','topic','filter','sort','signal','agency'].forEach(id=>$(id).onchange=render);
 $('q').oninput=render;
 $('q').onkeydown=e=>{
  if(e.key==='Enter'&&rows.length){
   e.preventDefault();
   $('list').querySelector('[data-index="0"]')?.click()
  }
 };
 const preset=(agency,signal,filter='')=>{closeFilters();document.body?.classList.remove('viewing');for(const id of ['q','kind','filter','topic'])$(id).value='';$('filter').value=filter;$('agency').value=agency;$('signal').value=signal;$('sort').value=agency?'score':'text';render()};
 $('browse').onclick=()=>preset('','');
 $('reset').onclick=()=>{$('browse').onclick();$('q').focus()};
 $('saved').onclick=()=>preset('','',$('filter').value==='saved'?'':'saved');
 $('pims').onclick=()=>preset('PDE','PIMS mentioned');
 $('brief').onclick=()=>preset('PDE','PDE briefs');
 $('aiView').onclick=()=>preset('','','has_ai');
 $('agency').onchange=()=>{
  if(['PDE briefs','PIMS mentioned','PIMS deletion','PIMS change'].includes($('signal').value)&&$('agency').value!=='PDE')$('signal').value='';
  $('sort').value=$('agency').value?'score':'text'; render()};
 $('signal').onchange=()=>{
  if($('signal').value==='PDE briefs')$('agency').value='PDE';
  render()
 };
 if(all.some(b=>b.briefs.length))$('brief').onclick();else $('browse').onclick()
}).catch(e=>{$('total').textContent='Could not open this snapshot. Open the generated HTML in a current browser.'});

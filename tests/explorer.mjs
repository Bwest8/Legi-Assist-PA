// Node 22+ functional tests on a generated session. No browser or dependencies.
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {runInNewContext} from 'node:vm';
const html=readFileSync(process.argv[2],'utf8');
const payload=html.match(/id="payload">([^<]*)<\/script>/)[1];
const js=html.split('<script>')[1].split('</script>')[0];
const nodes={}, local=new Map();
function node(id) {
  return nodes[id]??={value:id==='sort'?'text':'',textContent:id==='payload'?payload:'',
      innerHTML:'',attrs:{},setAttribute(k,v){this.attrs[k]=String(v)},add(){},
      getBoundingClientRect(){return {top:0}},focus(){this.focused=true},showModal(){this.open=true},click(){},querySelector(){return null}};
}
const document={getElementById:node,querySelectorAll:()=>[],createElement:()=>node('exportLink')};
const localStorage={getItem:key=>local.get(key),setItem:(key,val)=>local.set(key,val)};
const ctx={document,localStorage,Option:class{},atob,Blob,Response,Uint8Array,DecompressionStream,URL,setTimeout:()=>0,console};
await runInNewContext(js,ctx);
const test=src=>runInNewContext(src,ctx);
assert.equal(test("quoteText('School</ins> <ins>report <script>')"),'School report &#60;script&#62;');
const count=test('all.length');
assert.equal(node('allN').textContent,count.toLocaleString('en-US'));
node('about').onclick();
assert.equal(node('guide').open,true);
assert.equal(node('extra').hidden,true);
node('toggle').onclick();
assert.equal(node('agency').focused,true);
assert.equal(node('toggle').attrs['aria-expanded'],'true');
node('extra').onkeydown({key:'Escape'});
assert.equal(node('toggle').focused,true);
assert.equal(node('extra').hidden,true);
assert.equal(node('toggle').attrs['aria-expanded'],'false');
assert.ok(!html.includes('__PACKED_')&&!html.includes('__CREDITS__'));
assert.ok(html.includes('USWDS 3.14.0')&&html.includes('data:font/woff2;base64,'));
for(const id of ['q','kind','topic','filter','signal','agency','sort']){
  assert.ok(html.includes('for="'+id+'"'),'Missing label for '+id);
}
if(test('all.some(b=>b.briefs.length)')){
  await test('show(active)');
  assert.equal(node('filterLabel').textContent,'Filters (2)');
  assert.ok(test('rows.every(b=>b.briefs.length)'));
  assert.match(node('body').innerHTML,/View supporting text/);
  node('pims').onclick();
  assert.ok(test('rows.every(b=>b.signals.includes("PIMS mentioned"))'));
  if(test('rows.some(b=>b.BillNumber==="SB1387")')){
    node('q').value='SB 1387';node('q').oninput();await test('show(active)');
    assert.match(node('body').innerHTML,/Cyber charter reporting removed/);
    node('within').value='PIMS deletion';node('within').onchange();
    assert.match(node('matches').innerHTML,/2 matching passages/);
    node('within').value='PIMS change';node('within').onchange();
    assert.match(node('matches').innerHTML,/1 matching passage/);
    assert.doesNotMatch(node('matches').innerHTML,/monthly through PIMS/);
  }
  node('reset').onclick();
}
node('agency').value='PDE';node('agency').onchange();
assert.ok(test('rows.every(b=>b.scores.PDE>0)'));
assert.equal(node('filterLabel').textContent,'Filters (1)');
node('toggle').onclick();
node('done').onclick();
assert.equal(node('extra').hidden,true);
assert.equal(node('agency').value,'PDE');
node('reset').onclick();
assert.equal(node('filterLabel').textContent,'Filters');
assert.equal(node('q').focused,true);
assert.ok(count>0);
await test('show(active)');
assert.ok(node('body').innerHTML.includes('Official record'));
node('q').value=test('code(active)');
node('q').oninput();
assert.equal(test('rows.length'),1);
await test('show(active)');node('save').onclick();
assert.ok(test('saved.has(active.BillNumber)'));
node('saved').onclick();
assert.equal(test('rows.length'),1);
assert.equal(node('savedCount').textContent,'1');
assert.equal(node('saved').attrs['aria-pressed'],'true');
node('export').onclick();
assert.match(node('exportLink').download,/\.csv$/);
assert.match(await (await fetch(node('exportLink').href)).text(),/Prime sponsor/);
node('reset').onclick();
assert.equal(test('rows.length'),count);
node('q').value='nonexistent-0000-example';node('q').oninput();
assert.equal(node('export').disabled,true);
assert.match(node('list').innerHTML,/Show all legislation/);
node('reset').onclick();
assert.equal(node('export').disabled,false);
node('filter').value='act';
node('filter').onchange();
assert.ok(test('rows.every(b=>b.act)'));
if(test('rows.length')){
  await test('show(active)');
  assert.doesNotMatch(node('list').innerHTML,/class="tag/);
  assert.match(node('detail').innerHTML,/class="tag act"/);
}
node('reset').onclick();
if(count===5290 && test('all.some(b=>b.BillNumber==="SB1014"&&b.has_text)')){
  assert.equal(test("all.filter(b=>b.reverted).length"),3);
  node('topic').value='Education';node('topic').onchange();
  assert.ok(test("rows.some(b=>b.BillNumber==='HB17')"));
  node('q').value='SB 1014';node('q').oninput();
  assert.equal(test('rows.length'),1);
  const tabs=[0,1,2,3,4,5].map(tab=>({dataset:{tab},setAttribute(){}}));
  document.querySelectorAll=()=>tabs;
  await test('show(active)');
  tabs[1].onclick();assert.match(node('body').innerHTML,/<pre>[\s\S]*<del>/);assert.match(node('body').innerHTML,/<pre>[\s\S]*<ins>/);
  tabs[3].onclick();assert.match(node('body').innerHTML,/House Fiscal Note/);
  if(test('active.has_ai')){
    tabs[5].onclick();
    assert.match(node('body').innerHTML,/Fiscal impact/);
    assert.doesNotMatch(node('body').innerHTML,/Estimated dollar impact[^$]*\$0\.00/);
  }
}
console.log(count,'records passed explorer logic checks');
if(process.argv[3]==='fixture'){
  node('reset').onclick();
  node('topic').value='AI topic · Education and schools';node('topic').onchange();
  assert.equal(test('rows.length'),1);
  node('filter').value='ai_reporting_review';node('filter').onchange();
  assert.equal(test('rows.length'),1);
  node('filter').value='ai_topic_review';node('filter').onchange();
  assert.equal(test('rows.length'),0);
  node('filter').value='';node('filter').onchange();
  const tabs=[{dataset:{tab:5},setAttribute(){}}];
  document.querySelectorAll=()=>tabs;
  await test('show(active)');
  tabs[0].onclick();
  assert.match(node('body').innerHTML,/Review needed/);
  assert.match(node('body').innerHTML,/Also considered: budget \(22%\)/);
  assert.match(node('body').innerHTML,/PDE · 4\/5/);
  assert.doesNotMatch(node('body').innerHTML,/<script>/);
  node('export').onclick();
  assert.match(await (await fetch(node('exportLink').href)).text(),/Education and schools/);
}

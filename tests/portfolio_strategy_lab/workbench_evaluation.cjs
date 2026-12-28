// The finished works and the person's word on each: those that wait beside the one that is read, a press that records a word and reads
// the next, and those that have one, with how far it went. The page's own scripts run over three small works; layout, colour and the
// field's caret are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,decode}=require('./workbench_route_context.cjs');
const {words}=require('./workbench_day.cjs');
const {missing,countIn}=require('./page_lists.cjs');

const DONE='2026-12-24T18:34:00+00:00',work=(id,title,more={})=>({id,source:'goal',kind:'research',title,asked:`Does ${title} pay?`,conclusion:`${title} does not pay.`,state:'finished',word:'failed',tries:5,passed:0,lead:null,opened_at:'2026-12-24T18:25:00+00:00',moved_at:DONE,finished_at:DONE,...more});
const CALM=work('w-calm','Calm'),FACTORS=work('w-factors','Factors',{kind:'factor',tries:53}),FAST=work('w-fast','Fast');
const held=(word,more={})=>({id:'word-'+word,word,said:null,said_at:'2026-12-26T10:00:00+00:00',stage:'untold',redone_by:null,...more});
const WHOLE={process:null,tries:0,passed:0,tries_list:[],rests_on:[],taught:[],found:[],next:[],not_done:[],lists:[],later:[]};

const answered=asked=>({status:'JUDGED',id:asked.record_id,judged:held(asked.record_word,{said:asked.record_said??null})});
/* The Host over these works: what it was asked, and the words it was given; `refuses`: another window gave one meanwhile. */
function reader({whole={},hash='#page=evaluation',lang='en',waiting=[FACTORS,CALM,FAST],judged=[],fail=false,refuses=null,example=null}={}) {
  const reads=[],posts=[],lists={waiting:[...waiting],judged:[...judged]};
  const c=makeContext({hash,lang,example,body:async url=>{reads.push(url);if(fail&&url.includes('/words'))throw Error('fixture.unreadable: Not read.');
    if(url==='/api/workbench/words')return {status:'WORDS',counts:{waiting:lists.waiting.length,judged:lists.judged.length},waiting:[...lists.waiting],judged:[...lists.judged]};
    if(url.startsWith('/api/experience-research'))return {tries:[]};
    if(url.startsWith('/api/workbench/process'))return {works:{'w-calm':{steps:16,lost:2}}};
    const id=new URLSearchParams(url.split('?')[1]||'').get('id');
    return id?{status:'RECORD_SHOWN',...[...waiting,...judged].find(x=>x.id===id),...WHOLE,...whole}:{};}}),p=c.probe,told=[];
  p.Data.post=async(_path,asked)=>{posts.push(JSON.parse(JSON.stringify(asked)));const x=[...lists.waiting,...lists.judged].find(row=>row.id===asked.record_id),one=refuses?refuses.body:answered(asked);
    lists.waiting=lists.waiting.filter(row=>row!==x);lists.judged=[{...x,judged:one.judged},...lists.judged.filter(row=>row!==x)];if(refuses)throw refuses;return one;};
  if(example)p.Data.example=example;
  p.readRoute();vm.runInContext(`I18N.set('${lang==='zh'?'zh-CN':'en'}')`,c);c.told=told;vm.runInContext('notify=(message)=>{told.push(message);}',c);
  let now=1e6;c.Date=class extends Date{static now(){return now;}};
  const page=()=>String(p.LiveViews.page()),open=async()=>{for(let i=0;i<4;i++){page();await settle();}return page();};
  return {c,p,reads,posts,told,open,at:()=>Object.fromEntries(q(c)),later:ms=>{now+=ms;},type:(id,value)=>vm.runInContext('LiveEvaluation',c).type({dataset:{work:id},value}),press:async(action,on)=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);return open();}};
}
const rows=markup=>markup.split('class="reader-row"').slice(1).map(row=>row.split('</button>')[0].replace(/^[^>]*>/,'')).map(row=>[...row.matchAll(/<b [^>]*>([^]*?)<\/b>|class="reader-word">([^<]*)|class="reader-figure num">([^<]*)/g)].map(found=>decode(words(found.slice(1).join('')))));
const read=markup=>decode(words(markup.split('<h2>')[1].split('</h2>')[0])),form=markup=>markup.split('class="review-word">')[1].split('<section')[0];
const typed=markup=>decode(form(markup).split('<textarea')[1].split('</textarea>')[0].replace(/^[^>]*>/,'')),on=markup=>markupNodes(form(markup)).filter(n=>n.attrs['data-action']==='evaluation-word'&&n.attrs['aria-pressed']==='true').map(n=>n.attrs['data-value'].split(':')[1]);
const ways=markup=>markupNodes(markup).filter(n=>n.attrs.href).map(n=>new URLSearchParams(n.attrs.href.slice(1))).map(at=>`${at.get('page')} ${at.get('card')}`);
const counts=markup=>[...markup.matchAll(/data-action="evaluation-side"[^>]*>([^]*?)<\/button>/g)].map(([,face])=>words(face));

run('workbench_evaluation',async()=>{
  await check('the works that wait stand in a list, the first is read beside it, and its own page is one press away',async()=>{
    const markup=await reader().open();
    assert.deepEqual(counts(markup),['To review 3','Reviewed 0']);
    assert.deepEqual(rows(markup),[['Factors','Factor test','0 of 53 passed'],['Calm','Research','0 of 5 passed'],['Fast','Research','0 of 5 passed']]);
    assert.equal(read(markup),'Factors');assert.match(words(markup),/Does Factors pay\?.*Conclusion Factors does not pay\./);
    assert.ok(ways(markup).includes('requests w-factors'));
    assert.deepEqual(on(markup),[]);assert.deepEqual(missing('evaluation',countIn(markupNodes(markup))),[]);
  });
  await check('the work the address names is read beside the list, and its steps once its figures are read',async()=>{
    const r=reader({hash:'#page=evaluation&card=w-calm',whole:{tries_list:[{trial:'t-1'}]}}),asked=part=>r.reads.some(url=>url.includes(part));
    r.p.LiveViews.page();assert.ok(asked('/words')&&asked('/record?id=w-calm'),'both at the first draw');
    for(let i=0;i<6&&!asked('/experience-research');i++){await settle();r.p.LiveViews.page();}
    assert.ok(asked('/experience-research')&&!asked('/process'),'no steps while the figures are on their way');
    assert.match(words(await r.open()),/Steps 16 Wasted steps 2/);
  });
  await check('a press records the word with the sentence as it was typed, and the next work is read; the second press of a double click is no word on it',async()=>{
    const r=reader();await r.open();r.type('w-factors','  Leave out the small ones ');
    assert.equal(typed(await r.open()),'  Leave out the small ones ','what is typed stays while the page is drawn again');
    const next=await r.press('evaluation-word','w-factors:dropped');
    assert.deepEqual(r.posts,[{operation:'RECORD_JUDGE',record_id:'w-factors',record_word:'dropped',record_said:'Leave out the small ones'}]);
    assert.deepEqual([read(next),typed(next),r.at().card],['Calm','','w-calm']);assert.deepEqual(counts(next),['To review 2','Reviewed 1']);assert.equal(r.told.length,1);
    await r.press('evaluation-word','w-calm:dropped');assert.equal(r.posts.length,1);
    r.later(600);await r.press('evaluation-word','w-calm:adopted');assert.deepEqual(r.posts[1],{operation:'RECORD_JUDGE',record_id:'w-calm',record_word:'adopted'});
  });
  await check('a word given in another window is not lost: the work is read with it, and what was typed here stays',async()=>{
    const stands=held('adopted',{said:'Good enough.'}),refusal=Object.assign(Error('record.word_moved'),{body:{failure_code:'record.word_moved',detail:'Another word stands.',judged:stands}});
    const r=reader({refuses:refusal});await r.open();r.type('w-factors','Too dear.');
    const markup=await r.press('evaluation-word','w-factors:dropped');
    assert.deepEqual([read(markup),typed(markup),on(markup)],['Factors','Too dear.',['adopted']]);assert.match(words(form(markup)),/Another word stands\./);assert.deepEqual(r.told,[]);
  });
  await check('a work that has a word shows how far it went, and a later word names the one it replaces',async()=>{
    const told={...CALM,judged:held('redo',{said:'With today\u2019s list.',stage:'settled',redone_by:'w-new'})},r=reader({waiting:[],judged:[told]});
    assert.match(words(await r.open()),/Nothing waits for your review/);
    const markup=await r.press('evaluation-side','judged');
    assert.deepEqual(rows(markup),[['Calm','To redo']]);assert.match(words(form(markup)),/^To redo Settled/);assert.deepEqual([typed(markup),on(markup)],['With today\u2019s list.',['redo']]);
    assert.deepEqual(ways(form(markup)),['requests w-new']);assert.ok(ways(await reader({hash:'#page=requests&card=w-calm',waiting:[],judged:[told]}).open()).includes('evaluation w-calm'),'the word stands on the work\u2019s own page too');
    await r.press('evaluation-word','w-calm:redo');assert.equal(r.posts.length,0,'the word that stands is not given twice');
    const after=await r.press('evaluation-word','w-calm:dropped');assert.equal(r.posts[0].record_replaces,'word-redo');assert.deepEqual([read(after),on(after)],['Calm',['dropped']]);
  });
  await check('in the example the presses rest and say why',async()=>{
    const markup=await reader({example:{},judged:[]}).open(),presses=markupNodes(form(markup)).filter(n=>n.attrs['data-action']==='evaluation-word');
    assert.equal(presses.length,3);assert.ok(presses.every(n=>n.attrs['aria-disabled']==='true'&&n.attrs['data-tip']));assert.match(form(markup),/<textarea[^>]* readonly/);
  });
  await check('with nothing finished, and with a read that failed, the page says so',async()=>{
    assert.match(words(await reader({waiting:[]}).open()),/No research has finished yet/);
    assert.match(words(await reader({fail:true}).open()),/The finished work could not be read.*Try again/);
  });
});

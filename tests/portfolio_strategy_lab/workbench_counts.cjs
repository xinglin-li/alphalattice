// The two pages of figures: how the calls of each tool went, beside the shelf, and how the works went, beside the record. The page's
// own scripts run over one answer of each; the figures themselves are the Host's own cases, layout and colour the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,decode}=require('./workbench_route_context.cjs');
const {words}=require('./workbench_day.cjs');
const {missing,countIn}=require('./page_lists.cjs');

const AT='2026-12-26T12:00:00+00:00',refusals=(more={})=>({rule:0,fields:0,fault:0,unnamed:0,...more});
const counted=(asked,more={})=>({asked,answered:asked,refused:0,unanswered:0,unfinished:0,refusals:refusals(),retried:0,middle:null,ninetieth:null,last_at:AT,...more});
const REVIEW=counted(55,{answered:44,refused:11,refusals:refusals({rule:6,fields:5}),retried:9,middle:5.1,ninetieth:15.6});
const TOOLS={status:'TOOL_COUNTS',first:'2026-11-30',last:'2026-12-27',counted:counted(61,{answered:48,refused:13,unfinished:2,refusals:refusals({rule:6,fields:5,unnamed:2}),retried:9,middle:3.2,ninetieth:40}),
  tools:[{id:'filing_review',name:'Filing review',glyph:'filing',counted:REVIEW},{id:'others',counted:counted(6,{answered:4,refused:2,refusals:refusals({unnamed:2})})}],unused:['Pair test','SQL query']};
const reason=(operation,more={})=>({operation,kind:'rule',says:'An open review road holds this update. Run `alphalattice evidence run` with its `task_id`. The `task_id` is on the open one.',times:4,retried:4,work:'w-calm',step:'5b338bd08a7c59d8',at:AT,...more});
const TOOL={status:'TOOL_COUNTS',first:'2026-12-25',last:'2026-12-27',id:'filing_review',name:'Filing review',glyph:'filing',counted:REVIEW,versions:[],
  days:[['2026-12-25',5,0],['2026-12-26',39,11],['2026-12-27',0,0]].map(([date,answered,refused])=>({date,counts:{answered,refused,unanswered:0}})),
  reasons:[reason('EVIDENCE_PREPARE'),reason(null,{kind:'unnamed',says:null,times:1,retried:0,work:null})]};
const kinds=(more={})=>({research:0,backtest:0,factor:0,day:0,...more});
const WORKS={status:'WORK_COUNTS',first:'2026-12-25',last:'2026-12-26',finished:6,days:[{date:'2026-12-25',counts:kinds({day:1})},{date:'2026-12-26',counts:kinds({day:4,research:1})}],
  took:[{kind:'research',works:1,middle:null},{kind:'day',works:5,middle:1800}],stopped:[{state:'stopped',code:'task_control.stage_raised',says:'The product failed.',works:['w-stuck','w-older']},{state:'dropped',code:null,says:null,works:['w-dropped']}],
  usage:{read:false,models:[]},refused:{works:[{id:'w-day',kind:'day',title:'Trend \u00b7 2026-12-24',at:AT,asked:72,refused:10},{id:'w-calm',kind:'research',title:'Calm',at:AT,asked:4,refused:0}],middle:null,alone:{asked:24,refused:3}},
  tries:[{key:'t-2',name:'Calmer',state:'in_use',work:'w-calm',tries:2}]};

function reader({hash='#page=tool-counts',lang='en',tools=TOOLS,tool=TOOL,works=WORKS,fail=false}={}) {
  const reads=[],c=makeContext({hash,lang,body:async url=>{reads.push(url);if(fail)throw Error('fixture.unreadable: Not read.');
    return url.startsWith('/api/workbench/tool-counts')?(url.includes('tool=')?tool:tools):url.startsWith('/api/workbench/work-counts')?works:{};}}),p=c.probe;
  p.readRoute();vm.runInContext(`I18N.set('${lang==='zh'?'zh-CN':'en'}')`,c);
  const page=()=>String(p.LiveViews.page()),open=async()=>{for(let i=0;i<4;i++){page();await settle();}return page();};
  return {p,reads,open,at:()=>Object.fromEntries(q(c)),press:(action,value)=>(p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(value)};
}
const part=(markup,key)=>markup.split(`data-part="${key}"`)[1]?.split('data-part="')[0]??'';
const rows=(markup,id)=>markup.split(`data-table="${id}"`)[1].split('<tbody>')[1].split('</tbody>')[0].split('<tr').slice(1).map(row=>words(row.replace(/^[^>]*>/,'')));
const ways=markup=>markupNodes(markup).filter(n=>n.attrs.href).map(n=>Object.fromEntries(new URLSearchParams(n.attrs.href.slice(1))));

run('workbench_counts',async()=>{
  await check('each count stands by itself, the tools by how much they are used, and the rest in one line',async()=>{
    const r=reader(),markup=await r.open();
    assert.match(words(markup),/Calls 61 2 unfinished Refused by a rule 6 Wrong fields 5 Not stated 2 Passed on retry 9 Median time 3(\.2)? s Of 48 passed, 90% within 40 s/);
    assert.deepEqual(rows(markup,'tool-counts').map(row=>row.split(' ').slice(0,4).join(' ')),['Filing review 55 44','Other commands 6 4']);
    assert.match(words(markup),/Not used in this period: Pair test, SQL query/);
    assert.ok(ways(markup).some(to=>to.page==='tool-counts'&&to.card==='filing_review'&&to.span==='28'),'a tool opens over the same days');
    assert.match(r.reads.find(url=>url.includes('tool-counts')),/span=28&tz=/);assert.deepEqual(missing('tool-counts',countIn(markupNodes(markup))),[]);
  });
  await check('an opened tool says why it refused, and a reason opens the work at the step it was met on',async()=>{
    const r=reader({hash:'#page=tool-counts&card=filing_review&span=7'}),markup=await r.open(),why=part(markup,'reasons');
    assert.match(words(markup.split('</h1>')[0]),/Filing review$/);assert.equal(r.reads.filter(url=>url.includes('counts')).length,1,'one read answers the page');
    assert.match(words(part(markup,'days')),/Most on 12-26: 50/);assert.match(words(why),/11 refused 2 reasons/);
    const [held,unworded]=rows(why,'tool-reasons');assert.match(held,/^An open review road holds this update\. The task_id is on the open one\. .*Refused by a rule 4 4/);assert.match(unworded,/^This step did not finish, and no reason is recorded Other commands Not stated 1/);
    assert.doesNotMatch(words(why),/alphalattice|evidence run|bundle prepare|`/,'no command stands on a page');
    assert.deepEqual(ways(why).map(({page,card,part:at,step})=>[page,card,at,step]),[['requests','w-calm','steps','5b338bd08a7c59d8']],'one of no known work opens nothing');
    assert.equal(part(markup,'versions'),'','one version is no comparison');
  });
  await check('two versions stand beside one another, and a call between them under neither',async()=>{
    const versions=[{version:'0.3.4',counted:counted(9)},{version:null,counted:counted(1)},{version:'0.3.3',counted:counted(45)}];
    const markup=await reader({hash:'#page=tool-counts&card=filing_review',tool:{...TOOL,versions}}).open();
    assert.deepEqual(rows(part(markup,'versions'),'tool-versions').map(row=>row.replace(/\u2013/g,'').trim()),['0.3.4 9 9','Between two versions 1 1','0.3.3 45 45']);
  });
  await check('the works are told by day, by how long they took and by why they stopped, each a press from its page',async()=>{
    const r=reader({hash:'#page=work-counts'}),markup=await r.open();
    assert.match(words(part(markup,'agent')),/6 finished/);assert.deepEqual(rows(part(markup,'took'),'lasted'),['Daily update 5 30 min']);assert.match(words(part(markup,'took')),/No median for a kind with fewer than five finished works/);
    assert.deepEqual(rows(part(markup,'stopped'),'stopped'),['The product failed. 2','Given up by the agent or by you 1']);assert.equal(ways(part(markup,'stopped'))[0].card,'w-stuck');
    const few=part(markup,'refused');assert.deepEqual(rows(few,'refused-works').map(row=>row.replace(/\u2013/g,'').trim()),['Trend \u00b7 2026-12-24 Daily update 10','Calm Research'],'a few works by their names');assert.equal(ways(few)[0].card,'w-day');assert.match(words(few),/10 refused.*24.*3/);assert.doesNotMatch(few,/data-action="counts-work"/);
    assert.deepEqual(rows(part(markup,'tries'),'tries'),['Calmer 2']);
    assert.match(words(part(markup,'usage')),/Usage reading is off/);assert.deepEqual(missing('work-counts',countIn(markupNodes(markup))),[]);
  });
  await check('from five works and twenty calls on each work is a bar with their median, and opens',async()=>{
    const works=Array.from({length:5},(_,n)=>({id:'w-'+n,kind:'day',at:AT,asked:9,refused:n})),r=reader({hash:'#page=work-counts',works:{...WORKS,refused:{works,middle:2,alone:{asked:0,refused:0}}}}),many=part(await r.open(),'refused');
    assert.match(words(many),/Median 2/);assert.match(many,/data-action="counts-work"/);assert.doesNotMatch(many,/data-table="refused-works"/);
    r.press('counts-work','w-3');assert.deepEqual([r.at().page,r.at().card],['requests','w-3']);
  });
  await check('of too few calls or works no chart stands, and a tool nobody called has no figure',async()=>{
    const few=await reader({hash:'#page=tool-counts&card=filing_review',tool:{...TOOL,days:[]}}).open();assert.equal(part(few,'days'),'');assert.match(words(few),/Calls 55/);
    const none=await reader({hash:'#page=tool-counts&card=filing_review',tool:{...TOOL,counted:counted(0,{last_at:null}),days:[],reasons:[]}}).open();assert.match(words(none),/No calls in this period/);assert.equal(countIn(markupNodes(none))?.reasons??0,0);
    const done=part(await reader({hash:'#page=work-counts',works:{...WORKS,finished:2,days:[]}}).open(),'agent');assert.match(words(done),/2 finished/);assert.doesNotMatch(done,/chart/);
  });
  await check('another period is read anew, and the opened tool stays open',async()=>{
    const r=reader({hash:'#page=tool-counts&card=filing_review'});await r.open();r.press('counts-span','all');await r.open();
    assert.deepEqual([r.at().page,r.at().card,r.at().span],['tool-counts','filing_review','all']);assert.ok(r.reads.some(url=>/span=all/.test(url)&&/tool=filing_review/.test(url)));
  });
  await check('with nothing called, and with a read that failed, the page says so; no page makes one rate of the counts',async()=>{
    const none={...TOOLS,counted:counted(0,{last_at:null}),tools:[]};assert.match(words(await reader({tools:none}).open()),/No calls in this period/);
    assert.match(words(await reader({fail:true}).open()),/The figures could not be read.*Try again/);
    for(const hash of ['#page=tool-counts','#page=tool-counts&card=filing_review','#page=work-counts'])assert.doesNotMatch(words(await reader({hash,lang:'zh'}).open()),/\u6210\u529f\u7387/);
  });
});

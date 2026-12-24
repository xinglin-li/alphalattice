// Record: what each day and each try says in its one line, where it leads, and when the list is read again. The page's
// own scripts run over a few small requests; layout and touch are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass,decode} = require('./workbench_route_context.cjs');

const request=(id,day,extra={})=>({goal_id:id,kind:'DAILY',title:'Session work: research-update plan',session_work:'RESEARCH_UPDATE_PLAN',asked_for:null,state:'COMPLETE',outcome:'ACHIEVED',started:'2026-12-22T17:00:00',ended:'2026-12-22T17:20:00',
  tasks:[],
  result:{day,book:'saved-book',update:'book-'+day,bought:23,sold:20,net:null,unreadable:null},...extra});
const NEW=request('new','2026-12-21'),FIRST=request('first','2026-12-14',{kind:'FIRST_USE',started:'2026-12-22T14:20:00',ended:'2026-12-22T15:20:00'});
/* One reader at one address: its answers and the reads it made. */
function reader({hash='#page=requests',rows=[NEW,FIRST],answer=null,tasks=[],stopped=[]}={}) {
  const list=answer||(()=>({status:'HISTORY',requests:rows,before:null}));
  const c=makeContext({hash,body:endpoint=>{const [path,query]=endpoint.split('?'),asked=new URLSearchParams(query);
    if(path==='/api/workbench/history')return list(asked);
    throw Error('the page reads its list alone: '+endpoint);}}),p=c.probe;
  p.Data.tasks=()=>tasks;p.Data.actionableTasks=()=>stopped;
  p.readRoute();
  const page=()=>String(p.LiveViews.page()),nodes=()=>markupNodes(page()),visible=async()=>{page();await settle();return page();};
  return {c,p,page,nodes,open:visible,reads:()=>c.records.requests.filter(r=>r.startsWith('/api/workbench/history')).map(r=>new URLSearchParams(r.split('?')[1])),
    press:async(action,value='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(value);await settle();return visible();},
    act:action=>nodes().filter(n=>n.attrs['data-action']===action),to:n=>new URLSearchParams(n.attrs.href.split('#')[1])};
}
const text=markup=>decode(String(markup).replace(/<[^>]+>/g,' ')).replace(/\s+/g,' ').trim();
const said=(r,cls)=>[...r.page().matchAll(new RegExp(`<(a|button|div)[^>]*class="[^"]*\\b${cls}\\b[^"]*"[\\s\\S]*?</\\1>`,'g'))].map(([m])=>text(m));

run('workbench_history',async()=>{
  const lines=r=>said(r,'page-row');
  await check('a day is one line: its date, what it bought and sold, what it came to',async()=>{
    const day=(id,date,result)=>request(id,date,{result:{...NEW.result,day:date,update:'book-'+date,...result}});
    const rows=[NEW,day('up','2026-12-18',{bought:3,sold:0,net:0.01204}),day('down','2026-12-17',{bought:0,sold:2,net:-0.003}),day('flat','2026-12-16',{bought:0,sold:0,net:0}),day('start','2026-12-15',{bought:null,sold:null})],r=reader({rows});await r.open();
    assert.deepEqual(lines(r),['Dec 21 Bought 23, sold 20','Dec 18 Bought 3 +1.20%','Dec 17 Sold 2 −0.30%','Dec 16 No change 0.00%','Dec 15 Holdings'],'a day not settled yet says no result');
    assert.deepEqual(['gain','loss'].map(tone=>r.nodes().filter(n=>hasClass(n,tone)).length),[1,1],'colour is of money made or lost alone');
    assert.match(text(r.page()),/^Dec 21/,'nothing stands over the list');assert.ok(!r.nodes().some(n=>n.attrs['data-action']));
    const to=r.to(r.nodes().find(n=>hasClass(n,'page-row')));assert.deepEqual(['page','book','performance','date','forward_update'].map(k=>to.get(k)),['overview','saved-book','forward','2026-12-21','book-2026-12-21'],'a line opens the very day');
  });
  await check('the page opens within its count in both languages, on days with every line full',async()=>{
    const count=markup=>(text(markup.slice(markup.indexOf('class="page-column'))).match(/[\u3400-\u9fff]|[A-Za-z0-9+\u2212-][\w.,%’'-]*/g)||[]).length;
    for(const [lang,most] of [['en',45],['zh',80]]){
      const r=reader({rows:[...Array(12)].map((_,i)=>request('d'+i,`2026-12-${28-i}`,{result:{...NEW.result,day:`2026-12-${28-i}`,net:0.0123}}))});if(lang==='zh')vm.runInContext("I18N.set('zh-CN');",r.c);
      await r.open();const n=count(r.page());assert.ok(n>30&&n<=most,`${lang}: ${n}`);}
  });
  await check('a day asked for twice is one line, the newest of them, and a day of another book its own',async()=>{
    const other=request('other','2026-12-21',{result:{...NEW.result,book:'other',bought:1,sold:1}}),again=request('again','2026-12-14',{result:{...FIRST.result,bought:5,sold:5}}),r=reader({rows:[NEW,again,other,FIRST]});await r.open();
    assert.deepEqual(lines(r),['Dec 21 Bought 23, sold 20','Dec 21 Bought 1, sold 1','Dec 14 Bought 5, sold 5']);
  });
  await check('a try is a line by its own name, and what cannot be read says so in its place',async()=>{
    const bare={day:'2026-12-18',bought:null,sold:null,net:null,book:null,unreadable:null},none={kind:'OTHER',session_work:null,result:null};
    const rows=[request('try',null,{...none,title:'Compare two factors',ended:'2026-12-21T09:00:00Z'}),request('torn','2026-12-17',{result:{...bare,day:'2026-12-17',unreadable:'store.torn'}}),request('left',null,{...none,title:'Left early',state:'ABANDONED',outcome:null,ended:'2026-12-16T09:00:00Z'}),request('open',null,{...none,state:'OPEN',outcome:null,ended:null,started:'2026-12-15T09:00:00Z'}),{goal_id:'01a29fc5-lost',unreadable:'goal.head_invalid'}],r=reader({rows});await r.open();
    assert.deepEqual(lines(r),['Dec 21 Compare two factors','Dec 17 Cannot be read','Dec 16 Left early','Dec 15 Not finished','Cannot be read']);
    assert.deepEqual(r.nodes().filter(n=>n.tag==='a'&&hasClass(n,'page-row')).map(n=>[r.to(n).get('page'),r.to(n).get('goal')]),[['goal-results','try'],['goal-results','torn']],'one opens what it came to, and one that gave nothing opens nothing');
  });
  await check('the list is read once, in any language, and again for a Task that moved or on Try again',async()=>{
    const tasks=[],r=reader({tasks});await r.open();await r.open();assert.equal(r.reads().length,1);assert.deepEqual([...r.reads()[0]],[]);
    tasks.push({task_id:'t',lifecycle:'RUNNING',task_kind:'research_experiment'});await r.open();assert.equal(r.reads().length,2);tasks[0]={...tasks[0],lifecycle:'SUCCEEDED'};r.p.LiveHistory.observe();await settle();assert.equal(r.reads().length,3,'and with no visit between');
    vm.runInContext("I18N.set('zh-CN');",r.c);assert.match(text(await r.open()),/12 ?月 ?21 ?日/);assert.match(text(r.page()),/买 23 卖 20/);assert.equal(r.reads().length,3,'the page writes its own words');
    let works=false;const broken=reader({answer:()=>{if(!works)throw Error('store closed');return {status:'HISTORY',requests:[NEW],before:null};}});assert.match(text(await broken.open()),/The record could not be read.*Try again/);works=true;assert.match(text(await broken.press('history-again')),/Bought 23/);
    assert.match(text(await reader({rows:[]}).open()),/Nothing yet/);
  });
  await check('six lines stand first; the rest, then the page before it, are one press away and stay when the list is read again',async()=>{
    const days=[...Array(8)].map((_,i)=>request('d'+i,`2026-12-${21-i}`)),tasks=[],r=reader({tasks,answer:asked=>asked.get('before')?{status:'HISTORY',requests:[FIRST],before:null}:{status:'HISTORY',requests:days.slice(0,7),before:'d6'}});await r.open();
    assert.equal(lines(r).length,6);await r.press('history-earlier');assert.deepEqual([lines(r).length,r.reads().length],[7,1],'what was read already is shown first');
    await r.press('history-earlier');assert.equal(r.reads().at(-1).get('before'),'d6');assert.equal(lines(r).length,8);assert.equal(r.act('history-earlier').length,0);
    tasks.push({task_id:'t',lifecycle:'SUCCEEDED',task_kind:'research_experiment'});await r.open();assert.equal(lines(r).length,8);assert.equal(r.act('history-earlier').length,0);
  });
  await check('the saved records keep their address',async()=>{const r=reader({hash:'#page=history'});assert.match(text(r.page()),/Browse saved research/);assert.ok(!r.nodes().some(n=>hasClass(n,'page-row')));assert.equal(r.reads().length,0);});
});

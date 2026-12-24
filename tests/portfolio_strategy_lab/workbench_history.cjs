// History: what each request says of itself, where each control leads, and when the list is read again. The page's
// own scripts run over a few small requests; layout and touch are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass,decode} = require('./workbench_route_context.cjs');

const request=(id,day,extra={})=>({goal_id:id,kind:'DAILY',title:'Session work: research-update plan',session_work:'RESEARCH_UPDATE_PLAN',asked_for:null,state:'COMPLETE',outcome:'ACHIEVED',started:'2026-12-22T17:00:00',ended:'2026-12-22T17:20:00',
  tasks:[],
  result:{day,book:'saved-book',update:'book-'+day,held:125,verdict:{words:'Passed, with limits',tone:'good'},waits:null,unreadable:null},...extra});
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
  await check('each request says its day, its result, how long it took and when it was done',async()=>{
    const r=reader();await r.open();
    assert.deepEqual(said(r,'asked-row'),['Mon, Dec 21 Daily update 125 holdings Passed, with limits 20 min 17:20','Mon, Dec 14 First use 125 holdings Passed, with limits 60 min 15:20']);
    assert.match(text(r.page()),/Completed Tue, Dec 22 2 /,'one day of work is said once, over the list');
    const to=r.to(r.nodes().find(n=>hasClass(n,'asked-row')));assert.deepEqual(['page','book','performance','date','forward_update'].map(k=>to.get(k)),['portfolio','saved-book','forward','2026-12-21','book-2026-12-21'],'a row opens the very positions the request gave');
  });
  await check('requests done on several days each carry their own date',async()=>{
    const old=request('old','2026-12-10',{started:'2026-12-11T17:00:00',ended:'2026-12-18T17:00:00'}),r=reader({rows:[NEW,{...FIRST,ended:'2026-12-21T15:20:00',started:'2026-12-21T15:00:00'},old]});await r.open();
    assert.match(text(r.page()),/Completed 3 /);assert.match(said(r,'asked-row')[1],/Dec 21 15:20$/);assert.match(said(r,'asked-row')[2],/ 168 h 0 min Dec 18 17:00$/);
  });
  await check('what a day lacks is said in its place',async()=>{
    const bare={day:'2026-12-18',held:null,verdict:null,waits:null,book:null,unreadable:null};
    const rows=[request('waits','2026-12-21',{result:{...NEW.result,verdict:null,waits:'COMMITTEE_OPEN'}}),request('none','2026-12-18',{result:bare}),request('torn','2026-12-17',{result:{...bare,day:'2026-12-17',unreadable:'cro_review.publication_tampered'}}),request('other',null,{kind:'OTHER',session_work:null,title:'Compare two factors',result:null}),request('left',null,{kind:'OTHER',session_work:null,title:'Left early',state:'ABANDONED',outcome:null,result:null}),request('book','2026-12-16',{result:{...NEW.result,day:'2026-12-16',book:null,unreadable:'portfolio.checkpoint_invalid'}}),{goal_id:'01a29fc5-lost',unreadable:'goal.head_invalid'}],r=reader({rows});await r.open();
    const line=words=>said(r,'asked-row').find(l=>words.test(l))||'';
    assert.match(line(/Dec 21/),/committee/i);assert.match(line(/Dec 18/),/No review recorded/);assert.match(line(/Dec 17/),/This day’s record cannot be read/);assert.match(line(/Dec 16/),/125 holdings Passed, with limits This day’s record cannot be read/);
    assert.match(line(/Compare two factors/),/Compare two factors (?!No result)/);assert.match(line(/Left early/),/No result Abandoned/);assert.match(line(/lost|01a29fc5/),/This request’s record cannot be read/);
    const links=r.nodes().filter(n=>n.tag==='a'&&hasClass(n,'asked-row')).map(n=>[r.to(n).get('page'),r.to(n).get('goal')]);
    assert.deepEqual(links,[['portfolio',null],['goal-results','none'],['goal-results','torn'],['goal-results','other'],['goal-results','book']],'positions open where they are held, any other result among its goal’s, and what gave none opens nothing');
  });
  await check('what runs or stopped stands above the list with its one action',async()=>{
    const open=request('now',null,{state:'OPEN',outcome:null,ended:null,result:null,asked_for:'2026-12-22',tasks:['run','halt'],started:new Date(Date.now()-300000).toISOString()});
    const run={task_id:'run',task_kind:'alternative_evidence.document_intelligence',lifecycle:'RUNNING',cancel_available:true},halt={task_id:'halt',task_kind:'research_experiment',lifecycle:'RECOVERY_REQUIRED',latest_failure_code:''};
    const r=reader({rows:[open,NEW],tasks:[run],stopped:[halt]});await r.open();
    assert.match(text(r.page()),/Now .*Stopped.*Resume.*In progress: .*Stop /);assert.equal(r.act('task-cancel')[0].attrs['data-value'],'run');assert.equal(r.act('task-recovery')[0].attrs['data-value'],'halt');
    assert.deepEqual(r.act('task').map(n=>n.attrs['data-value']),['halt','run'],'each row opens the Task it is of');assert.ok(said(r,'asked-row').slice(0,2).every(l=>/^Tue, Dec 22 .* 5 min$/.test(l)),'and says how long its request has taken in all');
    assert.equal(said(r,'asked-row').length,3,'an open request is listed once');
    await r.press('history-only');assert.equal(said(r,'asked-row').length,1);await r.press('history-only');assert.equal(said(r,'asked-row').length,3);
    const stray=reader({rows:[NEW],tasks:[run]});await stray.open();assert.deepEqual(stray.act('task').map(n=>n.attrs['data-value']),['run']);
    const idle=reader({rows:[open]});await idle.open();assert.match(said(idle,'asked-row')[0],/No result Not finished$/,'one that waits for nobody is listed as it stands');
  });
  await check('the menu leads to the pages behind the list',async()=>{
    const at=reader();await at.open();const values=[...at.page().matchAll(/data-action="history-go" data-value="([^"]*)"/g)].map(([,v])=>decode(v)),found=[];
    for(const v of values){const to=reader();await to.open();to.p.PRODUCT_ACTIONS['history-go'](v);found.push(q(to.c).get('page'));}assert.deepEqual(found,['team-sessions','tasks','goals','history']);
  });
  await check('the list is read once, and again for a language, a Task that moved, or on Try again',async()=>{
    const tasks=[],r=reader({tasks});await r.open();await r.open();assert.equal(r.reads().length,1);assert.deepEqual([...r.reads()[0]],[['language','en']]);
    tasks.push({task_id:'t',lifecycle:'RUNNING',task_kind:'research_experiment'});await r.open();assert.equal(r.reads().length,2);tasks[0]={...tasks[0],lifecycle:'SUCCEEDED'};r.p.LiveHistory.observe();await settle();assert.equal(r.reads().length,3,'and with no visit between');
    vm.runInContext("I18N.set('zh-CN');",r.c);assert.match(text(await r.open()),/12 ?月 ?22 ?日/);assert.deepEqual([r.reads().length,r.reads().at(-1).get('language')],[4,'zh']);
    let works=false;const broken=reader({answer:()=>{if(!works)throw Error('store closed');return {status:'HISTORY',requests:[NEW],before:null};}});assert.match(text(await broken.open()),/The requests could not be read.*Try again/);works=true;assert.match(text(await broken.press('history-again')),/125 holdings/);
    assert.match(text(await reader({rows:[]}).open()),/Nothing asked yet/);
  });
  await check('earlier requests follow the list, and stay when it is read again',async()=>{
    const tasks=[],r=reader({tasks,answer:asked=>asked.get('before')?{status:'HISTORY',requests:[FIRST],before:null}:{status:'HISTORY',requests:[NEW],before:'new'}});await r.open();
    assert.equal(r.act('history-earlier').length,1);await r.press('history-earlier');assert.equal(r.reads().at(-1).get('before'),'new');assert.equal(said(r,'asked-row').length,2);assert.equal(r.act('history-earlier').length,0);
    tasks.push({task_id:'t',lifecycle:'SUCCEEDED',task_kind:'research_experiment'});await r.open();assert.equal(said(r,'asked-row').length,2);assert.equal(r.act('history-earlier').length,0);
  });
  await check('the saved records keep their address',async()=>{const r=reader({hash:'#page=history'});assert.match(text(r.page()),/Browse saved research/);assert.ok(!r.nodes().some(n=>hasClass(n,'asked-page')));assert.equal(r.reads().length,0);});
});

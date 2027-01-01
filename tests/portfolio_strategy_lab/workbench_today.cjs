// A day of the running strategy on the pages that draw it: the overview, its holdings and its rebalance. What each must hold,
// each state it may be in, and what a press opens. The pages' own scripts run over one small day; layout, motion and touch
// are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,ancestors,hasClass} = require('./workbench_route_context.cjs');
const {RUNS_AS,IN_LINE,BELOW,watched,BOOK,RAN,DAYS,RECORD,COMPANY,COMPANIES,REVIEW,DONE,work,recorded,HOLDINGS,WATCHED,line,words,rowsOf,figuresOf} = require('./workbench_day.cjs');
const {missing,countIn} = require('./page_lists.cjs');

const STRATEGY={key:BOOK,runs_as:RUNS_AS,name:'Trend Rebound',state:'in_use',standing:'in use',forward:true,against:'S&P 500',judged:{kind:'none',from:'2024-04-02',to:'2026-12-22'},said:'',built:[],basis:['Backtest','after costs'],opened:[{key:'excess',name:'Excess',value:'+7.5%',amount:0.075,meaning:''}],spans:[{name:'All',line:line(['2024-04-02',0,0],['2026-12-22',0.7,0.4])}]};
const BACKTEST={id:'entry-1',name:'Trend Rebound Book',summary:'',raw:{kind:'INSTALLED_RESULT',status:'SUCCEEDED',entry_id:'entry-1',recorded_at:'2026-12-20T12:00:00Z'}};
/* A day with no positions, as the Host says why. */
const STOPPED={status:'NO_BOOK',date:'2026-12-22',days:['2026-12-23','2026-12-21'],said:'The update for Dec 22 was interrupted',why:'A price waits.',ask:'',work:'work-1'},CLOSED={...STOPPED,date:'2026-12-20',days:['2026-12-23','2026-12-21'],said:'No trading on Dec 20',why:'',work:null};
const FIXTURE_WHY='fixture: refused';
const OFF={status:'DISABLED',next_due_at:null},NOW=Date.parse('2026-12-23T12:00:00Z'),AGE='8 hours ago';

const answer=value=>{if(value instanceof Error)throw value;return value;};
const read=strategies=>{if(strategies instanceof Error)throw strategies;return {status:'STRATEGIES',names:['Strategy','S&P 500'],strategies};};
/* One page of a day: what the Host answers for it, for the schedule and for the strategies, and what waits on the person. */
function reader({hash='#page=overview',day=RAN,state={},decisions=[],schedule=OFF,strategies=[STRATEGY],backtests=[BACKTEST],record=RECORD,done=DONE,days=DAYS,researches=[],tasks=[],work=[IN_LINE],inspectorDom=false,first=null}={}) {
  const c=makeContext({hash,historyRows:backtests,inspectorDom,body:async url=>first&&first[url.split('?')[0]]?first[url.split('?')[0]]:url.startsWith('/api/research-update/automation')?schedule:url.startsWith('/api/workbench/strategies?')?read(strategies):url.startsWith('/api/strategy/watch')?watched(url,answer(work)):recorded(url)?answer(recorded(url,record,days,done)):url==='/api/workbench/researches'?{researches:answer(researches)}:url.startsWith('/api/experience-research')?{tries:[],to_test:[]}:{}}),p=c.probe;
  p.Data.today=()=>({value:day,error:null,loading:false,...state});p.Data.todayAsked=()=>q(c).get('date')||'';p.Data.decisions=()=>decisions;p.Data.tasks=()=>tasks;c.Date=class extends Date{constructor(...at){super(...(at.length?at:[NOW]));}static now(){return NOW;}};p.Data.navigationIntent=()=>({generation:1});p.Data.performanceMode=()=>'forward';c.queueMicrotask=queueMicrotask;c.patchMain=()=>{};if(first)p.Data.preparation=()=>first['/api/workspace/preparation'];p.readRoute();
  const page=()=>String(p.LiveViews.page()),part=(markup,name)=>words(String(markup).split(`data-part="${name}"`)[1]?.split('</section>')[0].split('</li>')[0].replace(/^[^>]*>/,'')||'');
  const card=(markup,name)=>words(String(markup).split(`data-part="${name}"`)[1]?.split('</section>')[0].replace(/^[^>]*>/,'')||'');
  return {c,p,page,part,card,word:(key,slots)=>words(vm.runInContext('t',c)('workbench.page.'+key,slots)),head:(markup,name)=>words((String(markup).match(new RegExp(`<template class="page-${name}">([^]*?)</template>`))||[])[1]||''),
    open:async()=>{for(let i=0;i<3;i++){page();await settle();}return page();},press:async(action,on='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);await settle();page();await settle();return page();}};
}
const partOf=(markup,name)=>String(markup).split(`data-part="${name}"`)[1]?.split('</section>')[0]||'';
/* The agent's card in words, without its picture. */
const agentOf=markup=>words(partOf(markup,'agent').replace(/^[^>]*>/,'').replace(/<figure[^]*?<\/figure>/g,' ')).replace(/^Agent Open log ?/,'');
const HELD='#page=portfolio',REBALANCE='#page=portfolio&list=changes';

run('workbench_today',async()=>{
  await check('an Evidence link keeps the exact publication through Today, Book Risk and Holdings',async()=>{
    const selector={...RAN.selector,update_publication_hash:'intermediate-hash'};
    const r=reader({hash:'#'+new URLSearchParams({page:'evidence',review_selector:JSON.stringify(selector)})});
    const address=page=>new URLSearchParams(vm.runInContext(`Window.entryUrlOf('${page}')`,r.c).slice(1));
    const today=address('overview'),holdings=address('portfolio');
    for(const page of ['overview','risk-analysis','portfolio']){
      const link=address(page);
      assert.equal(link.get('forward_update'),selector.update_task_id);
      assert.equal(link.get('update_publication_hash'),selector.update_publication_hash);
    }
    r.c.location.hash='#'+today;r.p.readRoute();
    assert.equal(address('risk-analysis').get('update_publication_hash'),selector.update_publication_hash);
    await r.press('today-day','2026-12-22');
    assert.equal(q(r.c).get('update_publication_hash'),null);
    const held=reader({hash:'#'+holdings,day:{...RAN,selector,file:true}});
    const asked=[], read=held.p.Data.read;
    held.p.Data.read=async url=>{asked.push(url);return read(url);};
    await held.open();
    const cards=asked.filter(url=>url.startsWith('/api/workbench/companies?')).map(url=>new URLSearchParams(url.split('?')[1]));
    assert.ok(cards.length && cards.every(query=>query.get('update')===selector.update_task_id && query.get('update_publication_hash')===selector.update_publication_hash));
    await held.press('holdings-day','ran:2026-12-22');
    assert.deepEqual([q(held.c).get('date'),q(held.c).get('forward_update'),q(held.c).get('update_publication_hash')],['2026-12-22',null,null]);
  });
  await check('the overview leads with the strategy\'s line beside the index: the last day\'s return, and how the line was judged over which days',async()=>{
    const r=reader(),markup=await r.open(),lead=r.card(markup,'strategy');
    assert.ok(words(markup).startsWith('Trend Rebound All Since launch Open strategy +0.8% on 12-22 \u00b7 S&P 500 \u22120.6%'),words(markup));
    assert.ok(lead.endsWith('Trend Rebound +70.0% S&P 500 +40.0% 2024-04 2026-12 Trend Rebound +70.0% S&P 500 +40.0% Not assessed 2024-04-02 to 2026-12-22 Backtest \u00b7 after costs'),lead);
    assert.ok(/class="plot-line is-ours /.test(markup)&&/class="plot-line is-index /.test(markup),'two lines over the same days');
    assert.equal(r.head(markup,'actions'),'Open report');assert.ok(r.head(markup,'state').includes('2026-12-23'),'the day stands beside it');
  });
  await check('a day of another strategy than the one in use is led by its own name and line, and a file\'s day opens its holdings by its own ID',async()=>{
    const newer={...STRATEGY,key:'try-9',name:'Calm names',against:'Equal-weight benchmark',file:true},older={...STRATEGY,state:'stopping',standing:'stopping',forward:false},strategies=[newer,older];
    const markup=await reader({strategies}).open();assert.ok(words(markup).startsWith('Trend Rebound '),words(markup).slice(0,80));
    const of=(page,html)=>markupNodes(html).filter(n=>n.tag==='a').map(n=>new URLSearchParams((n.attrs.href||'').slice(1))).filter(to=>to.get('page')===page),r=reader({hash:'#page=overview&strategy=try-9',strategies,day:{...RAN,book_task_id:'try-9',strategy:'Calm names',file:true}}),own=await r.open();
    assert.ok(words(own).startsWith('Calm names '),words(own).slice(0,80));assert.deepEqual([...new Set(of('portfolio',own).map(to=>[to.get('strategy'),to.get('book')].join()))],['try-9,']);
    const held=reader({hash:HELD+'&strategy=try-9',strategies,day:{...RAN,book_task_id:'try-9',strategy:'Calm names',file:true}});let opened=0;held.p.Data.openPortfolio=()=>{opened++;};assert.ok(words(await held.open()).includes('Calm names'));assert.equal(opened,0,'there is no whole book to read after it');
  });
  await check('two strategies at work stand first, a row each: its day, its changes, its review, and under its name why the next day has not run; one alone has no such list',async()=>{
    const own={strategy_package_id:'trend',strategy:'Trend Rebound',book_task_id:BOOK,file:false,since:'2026-12-01',date:'2026-12-23',refused_day:null,unread:null,compared:true,counts:RAN.counts,verdict:RAN.verdict,late:[],review:'DELIVERED'},calm={...own,strategy_package_id:'calm',strategy:'Calm names',book_task_id:'try-9',file:true,since:'2026-12-22',date:null,compared:false,counts:{},verdict:null,review:null},open={...calm,date:'2026-12-22',review:'REVIEW_UNFINISHED',review_begun:true,refused_day:{outcome:{failure_code:'x',detail:FIXTURE_WHY}}};
    const list=async(at_work,more={})=>{const r=reader({day:{...RAN,at_work},...more}),markup=await r.open();return {r,markup,said:r.card(markup,'at_work')};},moved=String(['opened','increased','reduced','exited'].reduce((sum,kind)=>sum+RAN.counts[kind],0));
    const {r,markup,said}=await list([own,calm]);assert.ok(markup.indexOf('data-part="at_work"')<markup.indexOf('data-part="strategy"'),'before the one told whole');
    for(const part of ['Trend Rebound','2026-12-23',moved,'Passed, with reservations','Calm names',r.word('overview_no_day',{day:'12-22'})])assert.ok(said.includes(part),part+' | '+said);
    assert.ok(words(markup).includes(r.word('overview_apart')),'each keeps its own account');
    const other=await list([own,open]);assert.ok(other.said.includes(FIXTURE_WHY)&&other.said.includes(other.r.word('today_review_unfinished')),other.said);
    const to=markupNodes(partOf(other.markup,'at_work')).filter(n=>n.tag==='a').map(n=>new URLSearchParams(n.attrs.href.slice(1)));assert.deepEqual(to.map(one=>[one.get('page'),one.get('date'),one.get('strategy')||one.get('book')]),[['portfolio','2026-12-23',BOOK],['portfolio','2026-12-22','try-9']]);
    const lost=await list([own,{...open,unread:'research_history.entry_unreadable'}]);assert.ok(lost.said.includes(words(vm.runInContext('explainCode',lost.r.c)('research_history.entry_unreadable'))),lost.said);
    const none=reader({day:{status:'NO_BOOK',date:null,at_work:[{...calm,strategy:'First'},calm]}});assert.ok(none.card(await none.open(),'at_work').includes('Calm names'),'both wait for a first day');
    assert.ok(!(await reader().open()).includes('data-part="at_work"'));
  });
  await check('a day on a list of the file\'s own names it beside the strategy, on the holdings and the rebalance, and says that the risk is measured on the workspace\'s',async()=>{
    const list={line:'largest: 100',said:'That day the list came to 100 companies, 99 of them held here.'},on=async(hash,day)=>String(await reader({hash,day}).open());
    for(const hash of [HELD,REBALANCE]){const own=await on(hash,{...RAN,list});assert.ok(words(own).includes('Trend Rebound largest: 100'),words(own).slice(0,200));assert.ok(own.includes(list.said));assert.ok(!(await on(hash,RAN)).includes('largest: 100'));}
    assert.match(await on(HELD,{...RAN,list}),/measured on the workspace&#39;s own list, not on largest: 100|measured on the workspace's own list, not on largest: 100/);assert.doesNotMatch(await on(HELD,RAN),/workspace(&#39;|')s own list/);
  });
  await check('a new workspace is one line and what to say to the agent; while its first prices come it is the agent\'s line and what has come so far, and none of the record',async()=>{
    const TASK='00000000-0000-0000-0000-000000000001',stages=['freeze_sources','prepare_data','prepare_features','publish_inputs','verify_inputs'],none={status:'NO_BOOK',date:null},unprepared={status:'INITIALIZATION_REQUIRED',task_id:null,inputs:[],profile:'us-current-index-research',sources:['yfinance'],limits:[]};
    const fresh=reader({day:none,strategies:[],backtests:[],record:{entries:[],next:null},done:{status:'DONE',days:[]},decisions:[{kind:'WORKSPACE_PREPARATION',waits_on:'PERSON'}],first:{'/api/workspace/preparation':unprepared}});
    assert.equal(words((await fresh.open()).replace(/<template[^]*?<\/template>/g,'')),'No data Tell your agent Positions for the next trading day, reviewed Copy');assert.equal(fresh.p.LiveViews.needs(),0,'nothing waits for a yes');
    const row={task_id:TASK,task_kind:'workspace_preparation',lifecycle:'RUNNING',current_stage:'prepare_data',verified_stage_count:1,total_stage_count:5,running_seconds:250,goal_summary:''};
    const runs=reader({day:none,strategies:[],backtests:[],record:{entries:[],next:null},done:{status:'DONE',days:[]},tasks:[row],first:{'/api/workspace/preparation':{...unprepared,status:'RUNNING',task_id:TASK,progress:{phase:'prepare_data',candidates:518,raw_ready:236}},
      '/api/tasks/recovery':{...row,liveness:{status:'OBSERVED'},stages:stages.map(stage_id=>({stage_id,lifecycle:'PENDING',evidence:[]})),artifact_refs:[],actions:[],status:row,observed_at:'2026-12-23T12:00:00Z'},
      '/api/workspace/preparation/preview':{status:'PREVIEW',market:{loaded:236,candidates:518,breadth:null,listings:[]}}}});
    assert.equal(words((await runs.open()).replace(/<template[^]*?<\/template>/g,'')),'Agent Open log Running First data download step 2 of 5 \u00b7 downloading prices and company data 4 min Downloaded 236 of 518 companies');
  });
  await check('under it the agent\'s work as an owner reads it: how much is done today beside a day of two weeks, then what runs, what waits for a yes and what is worth a look',async()=>{
    const [today,,start]=RECORD.entries,entries=[work('open','2026-12-23T09:00:00Z',{state:'running',finished_at:null}),today,work('left','2026-12-22T21:00:00Z',{state:'dropped'}),work('file','2026-12-22T20:00:00Z',{source:'file',kind:'backtest'}),start,work('old','2026-12-16T02:00:00Z')];
    const running={task_id:'t-1',task_kind:'portfolio_public_watermark_advancement',lifecycle:'RUNNING',current_stage:'prepare_scores',verified_stage_count:3,total_stage_count:7,running_seconds:250,goal_summary:''},queued={...running,task_id:'t-2',lifecycle:'QUEUED',running_seconds:null};
    const question={kind:'PERSON_QUESTION',decision_id:'q-1',question_code:'network.workspace_access',detail:'May it use the network?',detail_zh:'',waits_on:'PERSON',next_requests:{approve:{},decline:{}}};
    const r=reader({record:{...RECORD,entries},tasks:[queued,running],decisions:[question,{kind:'UPGRADE'}]}),card=partOf(await r.open(),'agent');
    assert.equal(agentOf(await r.open()),'2 completed today 0.8 a day over 14 days, each test counted Running Daily update step 4 of 7 \u00b7 scoring stocks 4 min Pending your decision May it use the network? Yes No 1 to decide 1 worth attention Daily update 1 on watch '+AGE,'one that waits its turn does not run');
    assert.deepEqual(markupNodes(card).filter(n=>n.attrs['data-action']==='question-answer').map(n=>n.attrs['data-value']),['q-1:approve','q-1:decline'],'its choices are pressed where it stands');
    assert.equal(agentOf(await reader().open()),'2 completed today 0.8 a day over 14 days, each test counted 1 worth attention Daily update 1 on watch '+AGE,'with nothing running and nothing asked it says neither');
  });
  await check('an update that stopped stands before all else, with what it waits for and the way to it, until one has run since',async()=>{
    const day=(id,more)=>work(id,'2026-12-23T10:00:00Z',{kind:'day',state:'stopped',strategy:'Trend Rebound',session:'2026-12-24',finished_at:null,reason_code:'data.truth_review_required',why:'A few prices to confirm.',...more});
    const price=token=>({kind:'DATA_ISSUE',waits_on:'PERSON',case_token:token}),card=async(entries,decisions=[price('c-1'),price('c-2')])=>partOf(await reader({record:{...RECORD,entries:[...entries,...RECORD.entries]},decisions}).open(),'agent');
    const said=markup=>agentOf('data-part="agent"'+markup).replace(/^(?:Agent (.*) Open log )?2 completed today 0\.8 a day over 14 days, each test counted ?/,(_,waits)=>waits?waits+' | ':'').split(' 1 worth attention')[0],wayOf=markup=>new URLSearchParams(markupNodes(markup).find(n=>hasClass(n,'page-row')).attrs.href.slice(1));
    const doubt=await card([day('halt')]);assert.deepEqual([said(doubt),wayOf(doubt).get('page')],['Trend Rebound Update interrupted: 2 prices to confirm 12-24','data'],'the prices are said once');
    const cut=await card([day('halt',{reason_code:'task.host_stopped',why:'It was cut off on the way.'})]);
    assert.deepEqual([said(cut),wayOf(cut).get('page'),wayOf(cut).get('card')],['1 to decide | Trend Rebound Update interrupted: It was cut off on the way. 12-24','requests','halt'],'what stopped it is no price, so the prices still wait');
    for(const since of [{state:'running'},{state:'finished',strategy:null},{state:'dropped'}])assert.ok(!said(await card([day('since',since),day('halt')])).includes('interrupted'),since.state);
    assert.equal(said(await card([day('since',{state:'finished',strategy:'Reversal'}),day('halt')])).split(' Update')[0],'Trend Rebound','another strategy\'s day is not its own');
  });
  await check('what it did stands as a bar a day, a piece a kind from its foot up, with the day they come to on average; a press on one goes to its works',async()=>{
    const r=reader(),asked=[],own=r.p.Data.read;r.p.Data.read=async url=>{asked.push(url);return own(url);};const card=partOf(await r.open(),'agent'),nodes=markupNodes(card),bars=nodes.filter(n=>hasClass(n,'plot-bar')),pieces=bars.map(bar=>nodes.filter(n=>hasClass(n,'plot-piece')&&ancestors(n).includes(bar)).length);
    assert.deepEqual([bars.length,pieces],[14,[0,1,0,1,0,1,0,1,0,1,0,1,1,2]]);assert.deepEqual([bars[13].attrs['data-action'],bars[13].attrs['data-value']],['record-day','2026-12-23']);
    const drawn=words(card.split('<figure')[1].split('</figure>')[0]);assert.ok(drawn.includes('mean 0.8'),drawn);assert.ok(drawn.endsWith('Daily update Backtest Model'),'a kind of which none was done is not named: '+drawn);
    assert.equal(new URLSearchParams(asked.find(url=>/record\?done=/.test(url)).split('?')[1]).get('tz'),Intl.DateTimeFormat().resolvedOptions().timeZone,'the days are the reader\'s own');
    await r.p.PRODUCT_ACTIONS['record-day']('2026-12-22');assert.deepEqual([q(r.c).get('page'),q(r.c).get('day')],['requests','2026-12-22']);
  });
  await check('one day alone is one bar without an average, two weeks without work say so, and where it was not read the rest stands',async()=>{
    const drawn=async done=>{const markup=await reader({done}).open();return [agentOf(markup),markupNodes(partOf(markup,'agent')).filter(n=>hasClass(n,'plot-bar')).length];};
    const [first,bars]=await drawn({status:'DONE',days:DONE.days.slice(-1)});assert.ok(first.startsWith('2 completed today')&&!first.includes('mean'),first);assert.equal(bars,1);
    assert.deepEqual(await drawn({status:'DONE',days:DONE.days.map(day=>({...day,counts:{}}))}),['Nothing completed in 14 days 1 worth attention Daily update 1 on watch '+AGE,0]);
    const [said]=await drawn(Error('fixture.unreadable: Not read.'));assert.match(said,/Try again .*1 worth attention/);
  });
  await check('what is worth a look is the last day\'s review where it names a risk in what is held, never an older one; with none there is no such part',async()=>{
    const [today,before]=RECORD.entries,calm=Object.fromEntries(Object.entries(DAYS).map(([key,one])=>[key,{...one,watched:key==='update-22'?1:0}])),said=async more=>agentOf(await reader({days:calm,record:{...RECORD,...more}}).open());
    assert.equal(await said({entries:[today,before]}),'2 completed today 0.8 a day over 14 days, each test counted');assert.equal(await said({entries:[{...before,finished_at:'2026-12-01T03:00:00Z'}]}),'2 completed today 0.8 a day over 14 days, each test counted');
    const wayOf=async record=>new URLSearchParams(markupNodes(partOf(await reader({record}).open(),'agent')).find(n=>hasClass(n,'page-row')).attrs.href.slice(1)),own=await wayOf(RECORD),past=await wayOf({...RECORD,entries:[before]});
    assert.deepEqual([own.get('page'),own.get('review_publication')],['report','review-23'],'the day in view opens its report');
    assert.deepEqual([past.get('page'),past.get('date'),past.get('forward_update'),past.get('open')],['overview','2026-12-22','update-22','report'],'another day is read first, and opens on its own');
  });
  await check('the word of the companies to watch counts them alone: what else is worth a look has its own',async()=>{
    for(const [lang,watch] of [['en','watch'],['zh-CN','\u5173\u6ce8']]) { const r=reader();vm.runInContext(`I18N.set('${lang}');`,r.c);const said=words(await r.open());
      assert.ok(said.includes(r.word('overview_risks',{n:1}))&&said.includes(r.word('overview_worth',{n:1})),said.slice(0,300));assert.ok(r.word('overview_risks',{n:1}).includes(watch)&&!r.word('overview_worth',{n:1}).includes(watch),lang); }
  });
  await check('a strategy below its history is worth a look before anything else, and opens on its own page; one in line, or not read, says nothing',async()=>{
    const r=reader({work:[BELOW]}),markup=await r.open(),card=partOf(markup,'agent').replace(/^[^]*?<\/figure>/,'');
    assert.equal(words(card),'2 worth attention Trend Rebound Warning threshold first crossed on 2026-12-18 in settled results Daily update 1 on watch '+AGE);
    const to=new URLSearchParams(markupNodes(card).find(n=>n.tag==='a').attrs.href.slice(1));assert.deepEqual([to.get('page'),to.get('strategy')],['strategies',BOOK]);
    for(const work of [[IN_LINE],Error('fixture.unreadable: Not read.')]){const other=words(partOf(await reader({work}).open(),'agent'));assert.ok(other.includes('1 worth attention')&&!other.includes('history'),other);}
  });
  await check('a research with a try that passes is worth a look before a risk in what is held, the most passes first, where its last try was in these days',async()=>{
    const research=(goal_id,title,passed_today,asked_at)=>({goal_id,title,question:'',began_at:asked_at,asked_at,tried:13,passed:passed_today,passed_today,lesson:null,to_test:0,best:null,tries:[]});
    const researches=[research('g-1','Momentum',2,'2026-12-22T16:21:00Z'),research('g-2','Reversal',0,'2026-12-22T10:00:00Z'),research('g-3','Size',5,'2026-12-01T10:00:00Z'),research('g-4','Quality',3,'2026-12-21T10:00:00Z')],card=partOf(await reader({researches}).open(),'agent');
    assert.equal(words(card.replace(/^[^]*?<\/figure>/,'')),'3 worth attention Quality 3 of 13 tests passed 2 days ago Momentum 2 of 13 tests passed 19 hours ago');
    const to=new URLSearchParams(markupNodes(card).find(n=>hasClass(n,'page-row')).attrs.href.slice(1));assert.deepEqual([to.get('page'),to.get('goal')],['portfolio-studies','g-4']);
    const unread=words(partOf(await reader({researches:Error('fixture.unreadable: Not read.')}).open(),'agent'));assert.ok(unread.includes('1 worth attention'),'researches not read leave the rest standing');
  });
  await check('each day in the list says how many it held and what its review came to, once the record has been read; the day does not wait for it',async()=>{
    for(const hash of ['#page=overview',HELD,REBALANCE]) {
      const r=reader({hash,days:{...DAYS,'update-22':{...DAYS['update-22'],verdict:null,waits:'REVIEW_UNFINISHED'}}}),days=markup=>[...markup.matchAll(/class="menu-row picker-option"[^>]*>([^]*?)<\/button>/g)].map(([,row])=>words(row));
      assert.deepEqual(days(r.page()),['Wed, Dec 23, 2026','Tue, Dec 22, 2026','Mon, Dec 21, 2026'],hash);
      assert.deepEqual(days(await r.open()),['Wed, Dec 23, 2026 5 stocks \u00b7 Passed, with reservations','Tue, Dec 22, 2026 4 stocks \u00b7 Review incomplete','Mon, Dec 21, 2026 4 stocks \u00b7 Passed, with reservations'],hash);
    }
  });
  await check('until the record is read the agent\'s card holds its place; not read, it says so; with no work at all there is no card',async()=>{
    const r=reader(),first=partOf(r.page(),'agent');assert.ok(/aria-busy="true"/.test(first),'its place is held');
    const failed=reader({record:Error('fixture.unreadable: Not read.')}),text=failed.card(await failed.open(),'agent');assert.ok(text.includes(failed.word('record_not_read'))&&text.includes('Try again'),text);
    assert.equal(partOf(await reader({record:{...RECORD,total:0,entries:[]},done:{status:'DONE',days:[]}}).open(),'agent'),'');
  });
  await check('the answer stands first and without a frame, and under it one row of cards, the rebalance, its review and the agent\'s work, each with the way to its page; what is held stands on its own page',async()=>{
    const r=reader(),markup=await r.open();
    assert.ok(r.card(markup,'changes').startsWith('Rebalance Open rebalance 5 New 2 \u00b7 Increased 1 \u00b7 Reduced 1 \u00b7 Exited 1 After 0.0% Before 0.5% Oracle ORCL \u22120.52% Carnival CCL +0.51% ')&&!partOf(markup,'changes').includes('pair-scale'),r.card(markup,'changes'));
    assert.ok(r.card(markup,'review').startsWith('Review Open risks Passed, with reservations 1 on watch Analog Devices ADI 1.45% 10-K 11-24 The 10-K says a tax case could materially affect earnings'),r.card(markup,'review'));
    const against=reader({day:{...RAN,reviewed_as:{...RAN.reviewed_as,companies:RAN.reviewed_as.companies.map(one=>({...one,against:1}))}}}),chip=await against.open();
    const row=partOf(chip,'review');assert.ok(row.indexOf('page-source')>row.indexOf('page-share')&&row.indexOf('page-chip')>row.indexOf('</small>'),'the filing stands with the company, and how many are against it alone ends the row');
    const to=['strategy','changes','review','agent'].map(name=>new URLSearchParams(markupNodes(markup).find(n=>n.tag==='a'&&ancestors(n).some(a=>a.attrs['data-part']===name)).attrs.href.slice(1)));
    const cards=markupNodes(markup).filter(n=>hasClass(n,'page-card'));assert.deepEqual(cards.map(n=>[n.attrs['data-part'],hasClass(n,'is-answer'),hasClass(n.parent,'is-row')]),[['strategy',true,false],['changes',false,true],['review',false,true],['agent',false,true]]);
    assert.deepEqual(to.map(x=>x.get('page')),['strategies','portfolio','evidence','requests']);assert.equal(to[1].get('list'),'changes');
  });
  await check('each page of the day holds its whole list, and one that loses a part says which',async()=>{
    const pages={overview:'#page=overview',holdings:HELD,rebalance:REBALANCE};
    for(const [name,hash] of Object.entries(pages))assert.deepEqual(missing(name,countIn(markupNodes(await reader({hash}).open()))),[],name);
    const bare=(await reader().open()).replace('is-answer','').replace('page-daily','');
    assert.deepEqual(missing('overview',countIn(markupNodes(bare))),['when the next update runs','its one answer, without a frame']);
  });
  await check('each number of the day stands once, and the day itself only in its switcher',async()=>{
    const markup=await reader().open(),said=words(markup.replace(partOf(markup,'agent'),''));
    for(const one of ['+0.8%','\u22120.6%','Passed, with reservations','New 2'])assert.equal(` ${said} `.split(` ${one} `).length-1,1,one+' in '+said);
    assert.ok(!said.includes('2026-12-23')&&!said.includes('12-23'),said);
  });
  await check('where no strategy runs the holdings and the rebalance say so and what to say to the agent; a day it did not run is named',async()=>{
    for(const hash of [HELD,REBALANCE]) {
      const saved=reader({hash,day:{status:'NO_BOOK',date:null}}),said=words(await saved.open());
      assert.ok(said.includes(saved.word('holdings_none'))&&said.includes(saved.word('holdings_none_ask',{name:STRATEGY.name})),said);
      const bare=reader({hash,day:{status:'NO_BOOK',date:null},strategies:[]});assert.ok(words(await bare.open()).includes(bare.word('strategies_none_ask')));
    }
    const off=reader({hash:HELD+'&date=2026-12-20',day:CLOSED});assert.ok(!words(await off.open()).includes(off.word('holdings_none')));
  });
  await check('a day with no positions says what the Host says of it on every page of the day: why its update stopped and the way to that work, or what to say so that one runs',async()=>{
    for(const hash of ['#page=overview',HELD,REBALANCE]) {
      const drawn=async day=>{const r=reader({hash:hash+'&date='+day.date,day}),markup=await r.open(),part=hash.includes('overview')?partOf(markup,'day'):markup.split('class="section-empty page-empty"')[1];return [words(part.replace(/^[^>]*>/,'')),markupNodes(part).filter(n=>n.tag==='a').map(n=>new URLSearchParams(n.attrs.href.slice(1))),r,markup];};
      const [stopped,[work,latest],r]=await drawn(STOPPED);assert.ok(stopped.startsWith('The update for Dec 22 was interrupted')&&stopped.includes('A price waits'),stopped);
      assert.deepEqual([work.get('page'),work.get('card'),work.get('date')],['requests','work-1',null]);assert.deepEqual([latest.get('page'),latest.get('date')],[hash.includes('overview')?'overview':'portfolio',null],'and the way to the latest');
      const [closed,ways]=await drawn(CLOSED);assert.deepEqual([closed,ways.length],['No trading on Dec 20 '+r.word('today_latest'),1]);
      const [waits]=await drawn({...CLOSED,said:'Dec 24 not updated yet',ask:'Update Trend Rebound to the latest trading day'});assert.match(waits,/Tell your agent .* trading day Copy/);
      const arrows=markupNodes((await drawn(STOPPED))[3]).filter(n=>n.attrs['data-action']==='today-day').map(n=>n.attrs['data-value']);assert.deepEqual(arrows,['2026-12-21','2026-12-23'],'the days beside it are a press away');
    }
  });
  await check('a day not read, and one with no positions, takes neither the strategy nor the research from the first page',async()=>{
    const two=[STRATEGY,{...STRATEGY,key:'task-2',name:'Low volatility',forward:false}],researches=[{goal_id:'g-1',title:'Momentum',question:'',began_at:'2026-12-22T10:00:00Z',asked_at:'2026-12-22T10:00:00Z',tried:2,passed:1,passed_today:1,lesson:null,to_test:0,best:null,tries:[]}];
    for(const [state,said] of [[{day:STOPPED},'The update for Dec 22 was interrupted'],[{day:null,state:{error:Error('fixture.unreadable: Not read.')}},"Positions unavailable Try again"]]) {
      const r=reader({...state,strategies:two,researches}),markup=await r.open();assert.ok(words(markup).startsWith(said),words(markup).slice(0,200));
      const line=r.card(markup,'strategy');assert.ok(line.startsWith('Trend Rebound ')&&line.includes('+70.0%')&&!line.includes('Not settled'),line);
      assert.equal(rowsOf(markup,'strategies').length,2,said);assert.match(r.card(markup,'agent'),/1 of 2 tests/);assert.notEqual(r.card(markup,'tries'),'',said);
      for(const part of ['changes','review'])assert.equal(r.card(markup,part),'',part);
    }
  });
  /* A company opened over a page of the day, its own read and the day's review answered as given. */
  const opened=(answers={},{hash='#page=overview&card=watch:ADI',day=RAN}={})=>{
    const asked=[],r=reader({hash,day,inspectorDom:true,first:{'/api/workbench/company':COMPANY,'/api/workbench/review':REVIEW,...answers}}),read=r.p.Data.read;r.p.Data.read=async url=>{asked.push(url);return read(url);};
    r.p.Window.redrawInspector=(head,body)=>{r.c.inspector.innerHTML=[head.title,head.lead,head.facts,head.tools,head.under,body].map(String).join('');};
    const at=()=>String(r.c.inspector.innerHTML),heads=()=>[...at().matchAll(/<header class="card-head">([^]*?)<\/header>/g)].map(([,head])=>words(head)),part=name=>words(at().split(`class="panel-section page-card" aria-label="${name}"`)[1]?.split('</header>')[1]?.split('</section>')[0]||'');
    return {...r,asked,at,heads,part,strip:()=>words(at().split('class="panel-measures">')[1]?.split('</dl>')[0]||''),about:()=>words(at().split('class="panel-about">')[1]?.split('</aside>')[0]||''),show:async()=>{for(let i=0;i<4;i++){r.page();await settle();}return at();}};
  };
  await check('a company opens on what it weighs and came to, its price beside the index, why it is held, each time it was held, its industry, its filings and its review; what it is stands beside them',async()=>{
    const r=opened(),markup=await r.show(),[url]=r.asked.filter(one=>one.startsWith('/api/workbench/company')),query=new URLSearchParams(url.split('?')[1]);
    assert.deepEqual([query.get('company'),query.get('date'),query.get('book'),query.get('language')],['ADI','2026-12-23',BOOK,'en']);
    assert.deepEqual([query.get('update'),query.get('update_publication_hash')],[RAN.selector.update_task_id,RAN.selector.update_publication_hash]);
    assert.equal(r.strip(),'Weight 1.45% \u22120.50% Share of risk 2.1% Past year +22.7% S&P 14.7% Held for 3 days Since entry \u22122.4% from Dec 21');
    assert.deepEqual(r.heads(),['Price','Reason held When chosen Now','Each time it was held 2','Risk','Industry peers','Filings 3','Review 2']);
    const nodes=markupNodes(markup),ends=nodes.filter(n=>n.tag==='small'&&hasClass(n,'plot-ended')).length;assert.equal(ends,2);assert.ok(r.part('Price').includes('ADI +1.5%')&&r.part('Price').includes('S&P 500 +1.0%'),'both from the same close to the last: '+r.part('Price'));assert.ok(r.part('Price').startsWith('+0.5% Excess over S&P 500'),r.part('Price'));
    assert.equal(r.part('Reason held'),'momentum fell from No. 28 to No. 74, out of the top 70, so 1 of its 3 parts lets it go momentum 28 \u2192 74 reversal 9 \u2192 past 517 1 35 in 70 out 517 1 517');
    assert.deepEqual(nodes.filter(n=>hasClass(n,'page-road')).map(n=>[/--move-now:([\d.]+)%/.exec(n.attrs.style)[1],hasClass(n,'is-ground')]).map(([now,ground])=>[Math.round(now),ground]),[[35,true],[100,true]],'a place past the last stands at the end of the line');
    assert.ok(r.part('Each time it was held').startsWith('+0.8% each on average; 1 of 2 rose \u00b7 Held for real from Dec 21'),r.part('Each time it was held'));
    assert.deepEqual(nodes.filter(n=>hasClass(n,'plot-bar')).map(n=>/is-(gain|loss)/.exec(n.attrs.class)[1]),['gain','loss'],'the oldest first');
    assert.ok(r.part('Each time it was held').endsWith('Entered Exited Sessions Largest weight Return Rank in and out 2026-12-21 Still held 3 1.95% \u22122.4% No. 28 by momentum 2026-09-01 2026-09-10 7 0.50% +4.0% No. 3 by reversal \u2192 Past No. 100 by momentum'),r.part('Each time it was held'));
    assert.equal(r.part('Industry peers'),'Period Analog Devices Technology S&P 500 Past month +3.2% +1.1% \u22120.9% Past year +22.7% \u2013 +14.7%');
    assert.equal(r.part('Filings'),'Filing Date Key point 10-K 2026-11-24 A tax case could affect earnings 8-K 2026-12-02 Net sales rose 12% 8-K 2026-12-09 Read, no findings.');
    assert.ok(markupNodes(markup).some(n=>hasClass(n,'table-open')&&/page=evidence/.test(n.attrs.href)&&/card=ADI/.test(n.attrs.href)),'a filing is read on the review\'s own page');
    assert.equal(r.part('Review'),'Role View Key point Reviewer objects The tax case is not priced Risk analyst has reservations \u2013','each reviewer\'s own stance, the objections first, and none of the answers under one');
    assert.equal(r.about(),'Company and position Ticker ADI Industry Technology Entered on 2026-12-21 Annual volatility 31% Rank by weight 2 / 5');
  });
  await check('its price is drawn on every day it has one, from a day the index has one too, and alone where the index has none',async()=>{
    const drawn=async more=>{const r=opened({'/api/workbench/company':{...COMPANY,...more}});await r.show();return [r.part('Price'),/class="plot-line is-ours[^"]*" d="([^"]*)"/.exec(r.at())[1].split('L').length];};
    const [waits,four]=await drawn({close:[100,102,104,103,null]});assert.ok(waits.includes('ADI +3.0%')&&waits.includes('S&P 500 +1.0%'),waits);assert.equal(four,4);
    const [gap,three]=await drawn({close:[null,102,104,103,null],index:{name:'S&P 500',close:[500,505,null,510,505]}});assert.ok(gap.includes('ADI +1.0%')&&gap.includes('S&P 500 0.0%'),gap);assert.equal(three,3,'a day the index\'s exchange was closed on is still a day of its own');
    const {index,...lone}=COMPANY,[alone,five]=await drawn({...lone,index:undefined});assert.ok(alone.startsWith('+1.5% Return')&&alone.includes('ADI +1.5%')&&!alone.includes('S&P'),alone);assert.equal(five,5);
  });
  await check('a company let go says why it went, and a time whose prices are not in has its row and no bar',async()=>{
    const rows=[{...COMPANY.rounds.rows[0],to:'2026-12-23',out:'No. 74 by momentum'},{...COMPANY.rounds.rows[1],came:null,said:''}],gone={...RAN,holdings:RAN.holdings.map(row=>row.ticker==='ADI'?{...row,move:'exited'}:row)};
    const r=opened({'/api/workbench/company':{...COMPANY,rounds:{...COMPANY.rounds,rows}}},{day:gone});await r.show();assert.ok(r.heads().some(one=>one.startsWith('Reason for exit')),r.heads().join());
    assert.equal(markupNodes(r.at()).filter(n=>hasClass(n,'plot-bar')).length,1);assert.ok(r.part('Each time it was held').includes('2026-12-21 2026-12-23 3'));
  });
  await check('the same company opens the same from the overview, the holdings, the rebalance and a risk; it is read once',async()=>{
    const all=[];
    for(const hash of ['#page=overview&card=biggest:ADI','#page=overview&card=watch:ADI',HELD+'&card=held:ADI',REBALANCE+'&card=moved:ADI']) { const r=opened({},{hash});all.push(words(await r.show()).replace(/^.*?Analog Devices/,''));assert.equal(r.asked.filter(one=>one.startsWith('/api/workbench/company')).length,1,hash); }
    assert.equal(new Set(all).size,1);
  });
  await check('a risk of which no more is known than a reviewer\'s own line stands with the reviewers alone',async()=>{
    const bare={title:'Too large for its rank',why:'',next:'',quote:null},r=opened({},{day:{...RAN,reviewed_as:{...RAN.reviewed_as,companies:[{...WATCHED,line:bare.title,risks:[bare]}]}}});await r.show();assert.ok(!r.heads().includes('Risk')&&r.heads().includes('Review 2'),r.heads().join());
  });
  await check('what the day knows stands before the company is read; what its records do not hold is left out, and one not read says so with the rest in its place',async()=>{
    const r=opened();r.page();await settle();assert.equal(r.strip(),'Weight 1.45% \u22120.50%');assert.equal(markupNodes(r.at().split('class="panel-measures">')[1].split('</dl>')[0]).filter(n=>hasClass(n,'ph')).length,8,'its figures have their places');assert.ok(r.about().startsWith('Company and position Ticker ADI Industry Technology'));assert.ok(markupNodes(r.at()).some(n=>hasClass(n,'card-held')),'its parts are grey until they come');
    const {places,peers,rounds,said,...bare}=COMPANY,less=opened({'/api/workbench/company':bare,'/api/workbench/review':{...REVIEW,filings:{},turns:{}}});await less.show();assert.deepEqual(less.heads(),['Price','Risk']);
    const alone=opened({'/api/workbench/company':{...COMPANY,peers:{...COMPANY.peers,rows:COMPANY.peers.rows.map(row=>({...row,values:[row.values[0],row.values[1],'']}))}}});await alone.show();assert.equal(alone.part('Industry peers'),'Period Analog Devices Technology Past month +3.2% +1.1% Past year +22.7% \u2013','one it cannot be put beside has no column');
    const now=opened({'/api/workbench/company':{...COMPANY,unheld:true,places:{...COMPANY.places,rows:COMPANY.places.rows.map(({was,...one})=>one)}}});await now.show();assert.ok(now.heads().includes('Reason not held'),'without the marks of a choice: '+now.heads());assert.ok(now.part('Reason not held').includes('momentum 74 reversal past 517 1 35 in'),now.part('Reason not held'));
    const none=opened({'/api/workbench/company':{status:'NO_COMPANY',said:'Not on the list'}});await none.show();assert.match(words(none.at()),/Not on the list/);assert.ok(!none.heads().includes('Price'));
    const unread=opened(),rest=unread.p.Data.read;unread.p.Data.read=async url=>{if(url.startsWith('/api/workbench/company'))throw Error('fixture.unreadable: Not read.');return rest(url);};await unread.show();
    assert.ok(markupNodes(unread.at()).some(n=>n.attrs['data-action']==='researches-again'));assert.deepEqual(unread.heads(),['Risk','Filings 3','Review 2']);
  });
  await check('its price is seen over three months, a year or all that is held, and the next company keeps the choice; a long list of times is cut until it is asked for',async()=>{
    const days=Array.from({length:300},(_,i)=>new Date(Date.UTC(2026,0,1+i)).toISOString().slice(0,10)),rows=Array.from({length:12},(_,i)=>({...COMPANY.rounds.rows[1],from:days[299-i]}));
    const r=opened({'/api/workbench/company':{...COMPANY,days,close:days.map((_,i)=>100+i%7),index:{name:'S&P 500',close:days.map(()=>500)},rounds:{...COMPANY.rounds,rows}}});await r.show();
    const spans=()=>markupNodes(r.at()).filter(n=>n.attrs['data-action']==='company-span').map(n=>[n.attrs['data-value'],n.attrs['aria-pressed']]),first=()=>/class="page-axis[^>]*>[^]*?>([\d-]+)</.exec(r.at())[1],shown=()=>(r.at().match(/<tr data-key="2026/g)||[]).length;
    assert.deepEqual(spans(),[['quarter','false'],['year','true'],['years','false']]);const year=first();r.p.PRODUCT_ACTIONS['company-span']('quarter');await r.show();assert.ok(first()>year);assert.deepEqual(spans()[0],['quarter','true']);
    assert.equal(shown(),8);const [all]=markupNodes(r.at()).filter(n=>n.attrs['data-action']==='company-every');assert.ok(all);r.p.PRODUCT_ACTIONS['company-every']('');await r.show();assert.equal(shown(),12);
  });
  await check('a company a data fault kept out of the day is said in the title\'s line, on the holdings and on the rebalance',async()=>{
    const left=[{words:'Left out of the choice: Keurig.',tickers:['KDP']},{words:'Still held: Baker.',tickers:['BKR']}];
    const beside=rows=>({'/api/workspace/preparation':null,'/api/workbench/companies':{...COMPANIES,left_out:rows}});
    for(const hash of [HELD,REBALANCE]) {
      const r=reader({hash,first:beside(left)});assert.ok(!r.page().includes('day-left'),'the day does not wait for it');const told=await r.open(),part=markupNodes(told).find(n=>hasClass(n,'day-left'));
      assert.equal(part?.attrs['data-tip'],'Left out of the choice: Keurig. Still held: Baker.',hash);assert.ok(words(told).includes('2 not evaluated')&&ancestors(part).some(n=>hasClass(n,'page-title')),'how many, in the title\'s own line, and why under the pointer');
      assert.ok(!(await reader({hash,first:beside([])}).open()).includes('day-left'),'and nothing where every company was judged');
    }
  });
  await check('the first page does not wait for the workspace: it stands in its own form at once, and its day is drawn as soon as that has come',async()=>{
    const early=(options)=>{const r=reader(options);Object.defineProperty(r.p.Data,'workspaceStatus',{value:'loading',configurable:true});return r;};
    const form=early({day:null,state:{loading:true}}).page();assert.equal(markupNodes(form).filter(n=>hasClass(n,'card-held')).length,4);
    const r=early(),markup=await r.open();assert.ok(r.card(markup,'strategy').startsWith('Trend Rebound Open strategy +0.8%'),words(markup));for(const part of ['changes','review'])assert.notEqual(r.card(markup,part),'',part);
    assert.deepEqual(r.c.records.requests.filter(url=>/strategies/.test(url)),[],'the strategies are still asked for after it');
  });
  await check('the holdings and the rebalance stand in their own form while their day is read, the table in the height of its rows',()=>{
    for(const [hash,parts,figures] of [[HELD,['sectors','risk'],4],[REBALANCE,['sectors'],5]]) {
      const markup=reader({hash,day:null,state:{loading:true}}).page(),nodes=markupNodes(markup),of=name=>nodes.filter(n=>hasClass(n,name)).length;
      assert.deepEqual([nodes.filter(n=>n.attrs['data-part']).map(n=>n.attrs['data-part']),of('page-stat'),of('card-held'),of('is-waiting')],[parts,figures,parts.length,8],hash);
    }
  });
  await check('a list keeps its own order when its rows come: the holdings by weight, the rebalance by how far each went',async()=>{
    for(const [hash,table,first] of [[HELD,'held','Texas Instruments TXN'],[REBALANCE,'moved','Oracle ORCL']]) {
      const r=reader({hash,day:null,state:{loading:true}});r.page();r.p.Data.today=()=>({value:RAN,error:null,loading:false});assert.equal(rowsOf(await r.open(),table)[0][0],first,hash);
    }
  });
  await check('while the first day is read the page stands in its own form, each card named over its grey bars, and asks for nothing else',async()=>{
    const r=reader({day:null,state:{loading:true}}),markup=r.page(),parts=[...markup.matchAll(/data-part="([^"]*)"/g)].map(([,part])=>part);
    assert.deepEqual(parts,['strategy','changes','review','agent']);assert.ok(words(markup).includes(r.word('today_reading')),'and says so to a screen reader');
    for(const part of parts)assert.ok(/class="ph"/.test(partOf(markup,part))||/work-held/.test(partOf(markup,part)),part);
    await settle();assert.deepEqual(r.c.records.requests.filter(url=>/strategies|record|researches/.test(url)),[]);
    const empty=reader({day:null,state:{loading:true}});empty.p.Data.preparation=()=>({inputs:[]});assert.ok(!/class="ph"|data-part/.test(empty.page()),'a workspace with no research input yet has no day to wait for');
  });
  await check('while another day is read its arrows go on from the day asked for, and back to the one still on screen',async()=>{
    const r=reader({hash:'#page=overview&date=2026-12-22',state:{loading:true}}),arrows=()=>markupNodes(r.page()).filter(n=>n.attrs['data-action']==='today-day').map(n=>n.attrs['data-value']);
    assert.deepEqual(arrows(),['2026-12-21','2026-12-23']);await r.press('today-day','2026-12-23');assert.equal(q(r.c).get('date'),'2026-12-23');
  });
  await check('at most five changes by how far each went and at most three companies to watch; one opens in the panel, and its arrows go through its own list',async()=>{
    const many=Array.from({length:7},(_,i)=>({...RAN.holdings[3],ticker:'N'+i,name:'New '+i,held:0.1*(i+1),points:0.1*(i+1),now:'0.'+(i+1)+'0%'})),watch=Array.from({length:6},(_,i)=>({...WATCHED,ticker:'WAT'+i,tickers:['WAT'+i],name:'Watched '+i}));
    const r=reader({inspectorDom:true,day:{...RAN,holdings:[...RAN.holdings,...many],reviewed_as:{...RAN.reviewed_as,companies:[WATCHED,...watch]}}}),markup=await r.open();
    const keys=(markup,table)=>markupNodes(markup).filter(n=>n.attrs['data-action']==='card'&&n.attrs['data-value'].startsWith(table+':')).map(n=>n.attrs['data-value'].slice(table.length+1));
    assert.deepEqual(keys(markup,'biggest'),['N6','N5','ORCL','CCL','TXN']);assert.deepEqual(keys(markup,'watch'),['ADI','WAT0','WAT1']);
    assert.equal(partOf(markup,'changes').split('page-road').length-1,5,'a line from the weight before to the weight now');
    r.c.setRoute('#page=overview&card=watch:ADI');r.page();await settle();const said=words(r.c.inspector.innerHTML);
    assert.ok(said.startsWith('Technology Analog Devices ADI Watch Weight 1.45% \u22120.50'),said);
    for(const part of ['It is one of the largest holdings.','Should the IRS ultimately prevail','10-K \u00b7 2026-11-24','Read the next filing.'])assert.ok(said.includes(part),part+' in '+said);
    assert.ok(said.endsWith('Selected on 2026-12-22 Entered on 2026-12-23 Rank by weight 2 / 12'),'the day itself knows them, before any other read: '+said);
    const down=async()=>{r.p.Panel.step('1');r.page();await settle();return q(r.c).get('card');};
    assert.equal(await down(),'watch:WAT0');r.c.setRoute('#page=overview&card=biggest:TXN');r.page();await settle();assert.equal(await down(),'biggest:TXN','the last of a list has none below it');
  });
  await check('a company held in two share classes stands once with both codes and opens from either, each class with what the reviewers said of it',async()=>{
    const both=['ADI','TXN'],said=[{member:'CRO',position:'OBJECT',line:'Too large',on:both},{member:'PM',position:'OBJECT',line:'Too dear',on:['TXN']}],day={...RAN,reviewed_as:{...RAN.reviewed_as,companies:[{...WATCHED,tickers:both,said,against:2}]}};
    assert.ok(words(await reader({day}).open()).includes('Analog Devices ADI, TXN'));
    const turn=(member,words)=>({...REVIEW.turns.ADI[0],member,words}),review={...REVIEW,holdings:both.map(ticker=>({...REVIEW.holdings[0],ticker,entity:'ADI'})),turns:{ADI:[turn('CRO','Too large')],TXN:[turn('CRO','Too large'),turn('PM','Too dear')]}};
    for(const [key,said] of [['watch:ADI','Reviewer objects Too large'],['held:TXN','Reviewer objects Too large Portfolio manager objects Too dear']]) { const r=opened({'/api/workbench/review':review},{hash:'#page=overview&card='+key,day});await r.show();assert.equal(r.part('Review'),'Role View Key point '+said);assert.ok(r.part('Risk').startsWith('The 10-K says a tax case could materially affect earnings'),r.part('Risk')); }
  });
  await check('until the strategies are read the line\'s place is held; not read, it says so; from two on they stand in one table',async()=>{
    const r=reader(),first=r.page();assert.ok(first.includes('card-held')&&r.card(first,'strategy').startsWith('Trend Rebound Open strategy +0.8%'),r.card(first,'strategy'));
    await settle();r.page();await settle();assert.ok(!r.page().includes('card-held'));assert.deepEqual(rowsOf(r.page(),'strategies'),[],'one alone has no table');
    const failed=reader({strategies:Error('fixture.unreadable: Not read.')}),text=failed.card(await failed.open(),'strategy');assert.ok(text.includes('+0.8%')&&text.includes(failed.word('strategies_not_read'))&&text.includes('Try again'),text);
    const two=await reader({strategies:[STRATEGY,{...STRATEGY,key:'task-2',name:'Low volatility',forward:false,standing:'saved',judged:{kind:'passed',tries:12,from:'2024-04-02',to:'2026-12-22'}}]}).open();
    assert.deepEqual(rowsOf(two,'strategies').map(cells=>cells.slice(0,2)),[['Trend Rebound in use','Not assessed 2024-04 to 2026-12'],['Low volatility saved','Passed 12 tests 2024-04 to 2026-12']]);
  });
  const TESTED='Backtest +70.0%, S&P 500 +40.0% over the same days'; // what is known while no day of its own has a result
  await check('a first day has no rebalance, a review not done says so, and a day with no positions keeps the strategy\'s line',async()=>{
    const r=reader({day:{...RAN,compared:null,counts:{held:5},top:{now:'6.4%',count:10},result:null,waits:'First result after the Dec 24 close',verdict:null,review:'REVIEW_UNFINISHED',reviewed:null,reviewed_as:null}}),markup=await r.open();
    assert.ok(r.card(markup,'strategy').startsWith('Trend Rebound Open strategy '+TESTED+' First result after the Dec 24 close'),r.card(markup,'strategy'));assert.ok(r.card(markup,'strategy').endsWith('Not assessed 2024-04-02 to 2026-12-22 Backtest \u00b7 after costs'),'and never without how it was judged');
    const unread=reader({strategies:Error('fixture.unreadable: Not read.'),day:{...RAN,result:null,waits:'First result after the Dec 24 close'}});assert.ok(unread.card(await unread.open(),'strategy').includes('Not settled First result'),'with no line to lead with');
    assert.equal(r.card(markup,'changes'),'');assert.equal(r.card(markup,'review'),'Review Open risks Review incomplete');
    const none=reader({day:{status:'NO_BOOK',date:null}}),line=none.card(await none.open(),'strategy');assert.ok(line.startsWith('Trend Rebound Open strategy '+TESTED),line);
  });
  await check('a first result whose close has passed is brought by an update: the page says so, with the way to it while none runs by itself',async()=>{
    const owed={...RAN,result:null,waits:'Prices through Dec 22; the first result follows an update',owed:true},line=async(schedule,day=owed)=>{const r=reader({schedule,day});return [r,r.card(await r.open(),'strategy')];};
    for(const [schedule,way] of [[OFF,true],[{status:'SETTINGS_REAPPROVAL_REQUIRED',changed:[{rows:['manifest']}],next_due_at:null},true],[{status:'ENABLED_SERVICE_LIFETIME',next_due_at:null},false]]) {
      const [r,said]=await line(schedule);assert.ok(said.startsWith('Trend Rebound Open strategy '+TESTED+' '+owed.waits+(way?' '+r.word('overview_daily_start'):'')),said);assert.equal(said.includes(r.word('overview_daily_start')),way,said);
    }
    const [r,said]=await line(OFF,{...owed,waits:'First result after the Dec 24 close',owed:false});assert.ok(!said.includes(r.word('overview_daily_start')),said);
  });
  await check('beside the day it says when the next update runs by itself, one press from its switch',async()=>{
    const at=new Date(2026,11,28,18,30).toISOString(),line=async schedule=>{const r=reader({schedule});return [r,await r.open()];};
    for(const [schedule,says] of [[OFF,'Daily update off'],[{status:'ENABLED_SERVICE_LIFETIME',next_due_at:at},'Daily update on \u00b7 next 12-28 18:30'],[{status:'AUTOMATION_CHECK_FAILED',next_due_at:null},'Daily update on \u00b7 last check failed'],[{status:'SETTINGS_REAPPROVAL_REQUIRED',changed:[{rows:['manifest']}],next_due_at:null},'Daily update stopped']]) {
      const [r,markup]=await line(schedule);assert.ok(r.head(markup,'state').startsWith(says+' '),says+' before '+r.head(markup,'state'));
      assert.equal(/class="warn"/.test(markup.split('page-daily')[1].split('</a>')[0]),/failed|stopped/.test(says),'amber for what failed or needs the person');
      const to=new URLSearchParams(markup.match(/<a[^>]*class="page-daily"[^>]*>/)[0].match(/href="#([^"]*)"/)[1].replace(/&amp;/g,'&'));assert.deepEqual([to.get('page'),to.get('row')],['settings','researchUpdate']);
    }
  });
  await check('what waits on the person is asked before the day is read and where there is no day, and opens in the panel',async()=>{
    const question={kind:'PERSON_QUESTION',decision_id:'q-1',question_code:'network.workspace_access',detail:'May it use the network?',detail_zh:'',waits_on:'PERSON',next_requests:{approve:{},decline:{}}},holds=markup=>words(partOf(markup,'agent')).includes(question.detail);
    const early=reader({decisions:[question],state:{value:null,loading:true}});assert.ok(holds(early.page()));await settle();assert.ok(!early.c.records.requests.some(url=>url.startsWith('/api/workbench/record')),'the record waits for the day');
    for(const day of [{status:'NO_BOOK',date:null},CLOSED])assert.ok(holds(await reader({decisions:[question],day}).open()),JSON.stringify(day));
    const r=reader({inspectorDom:true,decisions:[{kind:'UPGRADE'}]});await r.open();
    r.c.setRoute('#page=overview&card=needs');r.page();await settle();assert.ok(markupNodes(r.c.inspector.innerHTML).some(n=>n.tag==='a'&&/page=upgrade/.test(n.attrs.href)),'it names what waits, and the way to it');
    assert.ok(!words(await reader().open()).includes('waits for you'),'nothing waits, so nothing says so');
  });
  await check('the holdings say how far each industry stands from its part of the whole list, and the ten largest stand beside the day before',async()=>{
    const r=reader({hash:HELD}),markup=await r.open(),part=partOf(markup,'sectors');assert.ok(words(markup).startsWith('5 stocks Trend Rebound 1 more than the previous day Review Passed, with reservations '),words(markup));
    assert.equal(r.card(markup,'sectors'),'Industry deviation Universe Holdings 76.4% Overweight \u00b7 Technology most, Financials least Technology +44.4% Energy +17.7% Financials \u221214.3% Industry unknown +14.3% 0% 20% 40% 60% 80%','the furthest over first and the furthest under last, those with none on record after them');
    assert.deepEqual([...part.matchAll(/class="page-road( one)?"/g)].map(([,one])=>Boolean(one)),[true,false,true,false],'the two its sentence names have the colour');
    assert.deepEqual([...part.matchAll(/data-tip="([^"]*)"/g)].map(([,tip])=>tip).slice(0,2),[r.word('holdings_apart_note'),'Universe 17.7% \u00b7 Holdings 62.1%'],'what is compared, and each row its two shares');
    assert.deepEqual(markupNodes(part).filter(n=>n.attrs['data-action']==='today-sector').map(n=>n.attrs['data-value']),['Technology','Energy'],'one with no holding has none to show');
    const own=reader({hash:HELD,day:{...RAN,apart:null}}),even=partOf(await own.open(),'sectors');assert.ok(!even.includes('card-led')&&(even.match(/class="page-road one"/g)||[]).length===4,'a book with its list\'s own mix has no such sentence, and one colour');
    assert.deepEqual(figuresOf(markup),[['Top 10 weight','6.4%','previous day 5.9%'],['Largest weight','2.50%','TXN'],['Forecast daily volatility','1.39%','22.1% annualized'],['Market and style risk','95%','the rest is stock-specific']],'the book in figures');assert.equal(partOf(markup,'top'),'','the ten themselves are the first ten of the table');
    const drift=reader({hash:HELD,day:{...RAN,holdings:RAN.holdings.map(row=>row.ticker==='VLO'?{...row,held:1.38,now:'1.38%',points:-0.02}:row)}}),drawn=[...String(await drift.open()).matchAll(/<span class="(gain|loss|)">([+\u2212]\d\.\d\d%)<\/span>/g)].map(([,tone,value])=>[value,tone]);
    assert.deepEqual(drawn,[['+0.50%','gain'],['\u22120.50%','loss'],['\u22120.02%',''],['+0.51%','gain'],['+0.50%','gain']],'one that only its price moved was not traded, and has no colour');
    const early=reader({hash:HELD,day:{...RAN,compared:null,moved:null,counts:{held:5},top:{now:'6.4%',count:10}}}),first=await early.open();
    assert.ok(words(first).startsWith('5 stocks Trend Rebound Review Passed'),words(first));assert.deepEqual(figuresOf(first)[0],['Top 10 weight','6.4%'],'a first day has nothing to compare');
    assert.equal(rowsOf(first,'held')[0].length,5,'so no change either');
  });
  await check('how much of a day\'s risk each company brings stands beside its weight, the five that bring the most named; its place is held until that is read, and a day whose model could not be worked out says why',async()=>{
    const RISKS={TXN:4.8,ADI:2.1,VLO:0.4,CCL:0.2,DIS:0.3},more=[['AMD',0.4,0.1],['PCG',0.3,null]].map(([ticker,now,risk])=>({...COMPANIES.rows[0],id:ticker,ticker,name:ticker,now,risk})),companies=rows=>({'/api/workspace/preparation':null,'/api/workbench/companies':{...COMPANIES,rows}});
    const r=reader({hash:HELD,first:companies([...COMPANIES.rows.map(row=>({...row,risk:RISKS[row.ticker]??null})),...more])}),{Data,app}=r.p;const early=r.page();assert.ok(/aria-busy="true"/.test(partOf(early,'risk')),'its place is held');assert.deepEqual(figuresOf(early).slice(2),[['Forecast daily volatility',''],['Market and style risk','']],'and so are the book\'s two');
    const read=await r.open(),dots=markupNodes(partOf(read,'risk')).filter(n=>hasClass(n,'plot-spot'));
    assert.ok(r.card(read,'risk').startsWith('Risk sources 7.8% of the risk from 5 companies with 6.4% of the weight '),r.card(read,'risk'));
    assert.deepEqual(dots.map(n=>[n.attrs['data-value'],hasClass(n,'is-lead')]),[['held:TXN',true],['held:ADI',true],['held:VLO',true],['held:DIS',true],['held:CCL',true],['held:AMD',false]],'one the day\'s model does not cover, and one let go, have no place');
    assert.equal(dots[0].attrs['aria-label'],'Texas Instruments Weight 2.50% Share of risk 4.8%');assert.equal(markupNodes(partOf(read,'risk')).filter(n=>hasClass(n,'plot-level')).length,1,'beside the line on which the two are the same');
    assert.deepEqual(figuresOf(read).slice(2),[['Forecast daily volatility','1.39%','22.1% annualized'],['Market and style risk','95%','the rest is stock-specific']],'with the same read, and none of the whole book');assert.ok(!Data.raw());
    const bare=async risk=>{const at=reader({hash:HELD,first:{...companies(COMPANIES.rows.map(row=>({...row,risk:null}))),'/api/workbench/companies':{...COMPANIES,risk,rows:COMPANIES.rows.map(row=>({...row,risk:null}))}}});return at.open();},none=await bare({why:'risk_research.date_risk_unavailable'});
    assert.ok(words(partOf(none,'risk')).length>'Risk sources '.length&&figuresOf(none).length===2,'one that could not be worked out says why in its place');
    const kept=await bare(null);assert.equal(partOf(kept,'risk'),'');assert.deepEqual(figuresOf(kept).map(([name])=>name),['Top 10 weight','Largest weight']);
  });
  await check('a row\'s small card says what its table has no column for: why the company is held or went, its part of the risk and its last days of price, grey until they are read',async()=>{
    const r=reader({hash:HELD}),card=(at,id,key)=>String(at.p.DataTable.peek(id,key));r.page();const early=card(r,'held','held:TXN');
    assert.ok(words(early).startsWith('Technology Texas Instruments TXN Increased Weight 2.00 \u2192 2.50% +0.50% Share of risk'),words(early));assert.equal((early.match(/class="ph/g)||[]).length,3);assert.ok(!/<(button|a)\b/.test(early),'nothing in it is pressed');
    await r.open();assert.equal(words(card(r,'held','held:TXN')),'Technology Texas Instruments TXN Increased No. 12 by momentum, into the top 35 Weight 2.00 \u2192 2.50% +0.50% Share of risk 1.2% 5 days +3.0%');
    assert.ok(words(card(r,'held','held:VLO')).startsWith('Energy Valero Energy VLO No. 12'),words(card(r,'held','held:VLO')));
    const moved=reader({hash:REBALANCE});await moved.open();const gone=words(card(moved,'moved','moved:ORCL'));assert.ok(gone==='Technology Oracle ORCL Exited It has no reversal score Weight 0.52 \u2192 \u2013 \u22120.52% 5 days +3.0%',gone);
    const kept={...COMPANIES,rows:COMPANIES.rows.map(row=>({...row,close:[],changes:[[5,0.03],[20,-0.012]]}))},shown=reader({hash:HELD,first:{'/api/workbench/companies':kept}});await shown.open();
    assert.ok(words(card(shown,'held','held:TXN')).endsWith('5 days +3.0% \u00b7 20 days \u22121.2%'),words(card(shown,'held','held:TXN')));
  });
  await check('every holding stands in one table by weight, with its industry, its rank by the scores that hold it, its change and what the review came to; one state at a press',async()=>{
    const r=reader({hash:HELD}),markup=await r.open(),names=markup=>rowsOf(markup,'held').map(cells=>cells[0]);
    assert.deepEqual(rowsOf(markup,'held'),[['Texas Instruments TXN','Technology','momentum 3 \u00b7 reversal 4','2.50%','+0.50%','Minor'],['Analog Devices ADI','Technology','reversal 12','1.45%','\u22120.50%','Watch'],['Valero Energy VLO','Energy','reversal 15','1.40%','0.00%','No new filing'],['Carnival CCL','Consumer cyclical','reversal 29','0.51%','+0.51%','Not covered'],['Walt Disney DIS','Communication','momentum 12','0.50%','+0.50%','No new filing']]);
    assert.deepEqual(markupNodes(markup).filter(n=>n.attrs['data-action']==='today-level').map(n=>n.attrs['data-value']),['','watch','minor','quiet','missed']);
    assert.deepEqual([...markup.matchAll(/data-action="today-level"[^>]*>([^]*?)<\/button>/g)].map(m=>words(m[1])),['All','Watch 1','Minor 1','No new filing 2','Not covered 1'],'how many the review read of them');
    assert.deepEqual(names(await r.press('today-level','quiet')),['Valero Energy VLO','Walt Disney DIS']);assert.equal(names(await r.press('today-level','')).length,5);
    assert.deepEqual(names(await r.press('today-sector','Energy')),['Valero Energy VLO'],'an industry pressed is looked for');assert.equal(names(await r.press('today-sector','Energy')).length,5,'and let go at a second press');
  });
  await check('a review not done says so, and gives no state to a holding',async()=>{
    const markup=await reader({hash:HELD,day:{...RAN,verdict:null,review:'REVIEW_UNFINISHED',reviewed:null,reviewed_as:null,holdings:HOLDINGS.map(row=>({...row,level:''}))}}).open();
    assert.ok(words(markup).startsWith('5 stocks Trend Rebound 1 more than the previous day Review Review incomplete '),words(markup));assert.equal(rowsOf(markup,'held')[0].length,5);
    const late=await reader({hash:HELD,day:{...RAN,late:[{what:'open_passed',words:'Entry time passed'}]}}).open();assert.ok(!words(late).includes('Entry time passed'),'a day whose entry has passed asks nothing of its reader');
  });
  await check('the rebalance says how much the day turned over and what each kind of change moved, with the rule beside it',async()=>{
    const markup=await reader({hash:REBALANCE}).open();assert.ok(words(markup).startsWith('5 changed Trend Rebound 12-22 \u2192 12-23 '),words(markup));
    assert.deepEqual(figuresOf(markup),[['Turnover','1.3%','1/3 a day'],['New','2','+1.0% \u00b7 Entered the top 35'],['Increased','1','+0.5% \u00b7 Entered the top 35'],['Reduced','1','\u22120.5% \u00b7 Left the top 70'],['Exited','1','\u22120.5% \u00b7 Left the top 70']]);
  });
  await check('its picture is what each industry held before and holds now, the furthest gone first, and how much went from one to another',async()=>{
    const r=reader({hash:REBALANCE}),markup=await r.open(),names=markup=>rowsOf(markup,'moved').map(cells=>cells[0]);
    assert.equal(r.card(markup,'sectors'),'Industry changes Before After 15.9% of the weight moved across industries Industry unknown +15.9% Technology \u221214.1% Energy \u22121.8% 0% 20% 40% 60% 80%');
    assert.deepEqual(names(await r.press('today-sector','Technology')),['Oracle ORCL','Texas Instruments TXN','Analog Devices ADI'],'one pressed shows its own companies');
    const none=reader({hash:REBALANCE,day:{...RAN,sectors:[]}});assert.equal(partOf(await none.open(),'sectors'),'','no industry on record, no picture');
  });
  await check('it lists why each company changed and how far, the largest first, one kind at a press',async()=>{
    const r=reader({hash:REBALANCE}),markup=await r.open(),names=markup=>rowsOf(markup,'moved').map(cells=>cells[0]);
    assert.deepEqual(rowsOf(markup,'moved').map(cells=>cells.filter((_,i)=>i!==4)),[['Oracle ORCL','Exited','No reversal score','Technology','0.52 \u2192 \u2013','\u22120.52%'],['Carnival CCL','New','No. 29 by reversal','Consumer cyclical','\u2013 \u2192 0.51%','+0.51%'],['Texas Instruments TXN','Increased','No. 4 by reversal','Technology','2.00 \u2192 2.50%','+0.50%'],['Analog Devices ADI','Reduced','No. 74 by momentum','Technology','1.95 \u2192 1.45%','\u22120.50%'],['Walt Disney DIS','New','No. 12 by momentum','Communication','\u2013 \u2192 0.50%','+0.50%']]);
    assert.deepEqual(markupNodes(markup).filter(n=>n.attrs['data-action']==='today-kind').map(n=>n.attrs['data-value']),['','opened','increased','reduced','exited']);
    assert.equal(markupNodes(markup).filter(n=>hasClass(n,'table-under')&&hasClass(n,'is-narrow')).length,5,'and a narrow page has the reason under the name');
    assert.deepEqual(names(await r.press('today-kind','opened')),['Carnival CCL','Walt Disney DIS']);assert.equal(names(await r.press('today-kind','')).length,5);
  });
  await check('a company of the example stands at month ends, and the page says so',async()=>{
    const days=['2026-10-30','2026-11-30','2026-12-23'],grown={...COMPANY,grain:'month',days,close:[100,104,107.5],index:{...COMPANY.index,close:[100,101,102.5]}},shown=words(await opened({'/api/workbench/company':grown}).show());
    assert.ok(shown.includes('Month-end values')&&shown.includes('+7.5%'),shown.slice(0,600));
  });
  await check('a company\'s line runs to its own last day where the index\'s exchange was closed, and what it is ahead by says over which days',async()=>{
    const away={...COMPANY,index:{...COMPANY.index,close:[500,505,null,500,null]}},page=opened({'/api/workbench/company':away}),markup=await page.show(),shown=words(markup);
    assert.ok(shown.includes('+3.0% '+reader().word('company_ahead_over',{index:'S&P 500',first:'2026-12-17',last:'2026-12-22',name:'ADI',own:'+3.0%',its:'0.0%'})),shown.slice(0,900));assert.ok(shown.includes('ADI +1.5%')&&shown.includes('S&P 500 0.0%'),shown.slice(0,900));
    const further=opened({'/api/workbench/company':{...COMPANY,close:[100,102,104,103,null],index:{name:'S&P 500',days:['2026-12-17','2026-12-18','2026-12-20','2026-12-22','2026-12-23','2026-12-24'],close:[500,505,515,500,510,520]}}}),drawn=(at,kind)=>new RegExp(`class="plot-line is-${kind}[^"]*" d="([^"]*)"`).exec(at)[1].split('L').length,both=words(await further.show());
    assert.deepEqual([drawn(further.at(),'ours'),drawn(further.at(),'index')],[4,6],'each on every day of its own exchange');assert.ok(both.includes('S&P 500 +4.0%')&&both.includes(reader().word('company_ahead_over',{index:'S&P 500',first:'2026-12-17',last:'2026-12-22',name:'ADI',own:'+3.0%',its:'0.0%'})),both.slice(0,900));
    assert.ok(words(await opened({'/api/workbench/company':COMPANY}).show()).includes(reader().word('company_ahead',{index:'S&P 500'})+' '),'the same last day needs no dates');
  });
  await check('a company the entry before could not buy has a row of its own kind with the reason, is held on neither day, and opens',async()=>{
    const off={ticker:'KDP',name:'Keurig Dr Pepper',planned:'0.50%',since:'2026-12-22',reason:'Unpriced since 12-22',sector:'Consumer Defensive'};
    const day={...RAN,put_off:[off],counts:{...RAN.counts,before:5,net:0,put_off:1}},r=reader({hash:REBALANCE,day}),markup=await r.open();
    assert.ok(words(markup).startsWith('5 changed '),'it is no change of the day');assert.deepEqual(rowsOf(markup,'moved').at(-1),['Keurig Dr Pepper KDP','On hold','Unpriced since 12-22','Consumer staples','\u2013','0.50 \u2192 \u2013','\u2013']);
    assert.equal(rowsOf(await r.press('today-kind','put_off'),'moved').length,1);
    const first=reader({day});assert.ok(/On hold 1\b/.test(first.card(await first.open(),'changes')),'the first page counts it beside the changes');
    const held=reader({hash:HELD,day});assert.ok(!rowsOf(await held.open(),'held').some(cells=>cells[0].includes('KDP')));
    const one=opened({},{hash:REBALANCE+'&card=moved:KDP',day}),said=words(await one.show());assert.ok(said.includes('Keurig Dr Pepper')&&said.includes('Planned to open at 0.50% on 12-22; not filled'),said.slice(0,300));
  });
  await check('a day that met its owner\'s limits says each before the trades it changed; a day that met none has no such part',async()=>{
    const limits=[{limit:'largest_name',value:'10%',words:'It changed CCL from 12% to 10%.'}],r=reader({hash:REBALANCE,day:{...RAN,limits}}),markup=await r.open(),said=r.card(markup,'limits');
    assert.ok(said.startsWith('Your limits One company, at most It changed CCL from 12% to 10%. 10%'),said);
    assert.ok(markup.indexOf('data-part="limits"')<markup.indexOf('Carnival'),'before the trades');
    const own={...RAN,limits,limits_moved:'Your limits were changed after this day was planned.',limits_entered:{title:'Your limits, at the open on Dec 23',limits:[{...limits[0],words:'It changed HAS from 11% to 10%.'}]}},q=reader({hash:REBALANCE,day:own}),both=await q.open();
    assert.ok(q.card(both,'limits').endsWith('Your limits were changed after this day was planned.'),'the settings moved since: '+q.card(both,'limits'));
    assert.ok(q.card(both,'limits-entered').startsWith('Your limits, at the open on Dec 23 One company, at most It changed HAS from 11% to 10%. 10%'),'the entry\'s own facts beside the estimate: '+q.card(both,'limits-entered'));
    for(const none of [{},{limits:[],limits_moved:'',limits_entered:null}])assert.ok(!(await reader({hash:REBALANCE,day:{...RAN,...none}}).open()).includes('data-part="limits'));
    const still={...RAN,limits,holdings:RAN.holdings.map(x=>({...x,move:'kept'})),counts:{held:RAN.counts.held}};assert.ok((await reader({hash:REBALANCE,day:still}).open()).includes('data-part="limits"'),'a day whose every trade was held back still says so');
  });
  await check('a book no score chooses gives no reasons; a day that changed nothing and a first day each say so in a line',async()=>{
    const other=await reader({hash:REBALANCE,day:{...RAN,rule:null,holdings:HOLDINGS.map(row=>({...row,reason:'',ranks:''}))}}).open();
    assert.equal(rowsOf(other,'moved')[0].length,6,'no column of reasons');assert.deepEqual(figuresOf(other).slice(0,2),[['Turnover','1.3%'],['New','2','+1.0%']]);
    const kept=HOLDINGS.filter(row=>row.move==='kept'),still={...RAN,holdings:kept,counts:{before:1,held:1,net:0,opened:0,increased:0,reduced:0,exited:0},moved:{turnover:'0.0%',opened:'',increased:'',reduced:'',exited:''}};
    assert.equal(words(await reader({hash:REBALANCE,day:still}).open()),'No change Trend Rebound 12-22 \u2192 12-23');
    const r=reader({hash:REBALANCE,day:{...RAN,compared:null,moved:null,counts:{held:5}}});assert.equal(words(await r.open()),r.word('today_first_day')+' Trend Rebound '+r.word('strategies_holdings'));
  });
  await check('a day beside this one is one press away',async()=>{
    const later=await reader({hash:HELD,day:{...RAN,newer:{date:'2026-12-24',review:'REVIEW_UNFINISHED'}}}).open();assert.deepEqual(markupNodes(later).filter(n=>n.attrs['data-action']==='today-day'&&n.attrs['data-value']==='2026-12-24').length,1);
    for(const [begun,key,mine] of [[false,'newer_pending','review_pending'],[true,'newer','review_unfinished'],[undefined,'newer','review_unfinished']]) { const waits={review:'REVIEW_UNFINISHED',review_begun:begun},r=reader({hash:HELD,day:{...RAN,newer:{date:'2026-12-24',...waits}}}),said=words(await r.open());assert.ok(said.includes(r.word('today_'+key,{date:'Dec 24'})),key+': '+said.slice(0,200));
      const of=reader({hash:HELD,day:{...RAN,newer:{date:'2026-12-24',...waits,strategy:'Calmest eight'}}});assert.ok(words(await of.open()).includes(of.word('today_'+key+'_of',{date:'Dec 24',strategy:'Calmest eight'})),'another strategy\'s day is told by its name: '+key);
      const own=reader({day:{...RAN,verdict:null,reviewed:null,reviewed_as:null,...waits}});assert.ok(own.card(await own.open(),'review').includes(own.word('today_'+mine)),'and its own page says the same: '+mine); }
    for(const [of,older] of [[{running:false},true],[{running:true,days:['2099-01-01',RAN.date]},true],[{running:true,days:[RAN.date]},false]]){const early=reader({hash:HELD,day:{...RAN,latest:false,earlier_update:null,...of}});assert.equal(words(await early.open()).includes(early.word('today_older')),older,JSON.stringify(of));}
  });
  await check('a day not read says so in one sentence with the way to read it again, and shows no code of the program',async()=>{
    for(const hash of ['#page=overview',HELD,REBALANCE]){const failed=words(await reader({hash,day:null,state:{error:Error('fixture.unreadable: Not read.')}}).open());assert.ok(failed.includes("Positions unavailable Try again")&&!failed.includes('fixture'),failed);}
    const date = '2026-12-21', ended = '2026-12-19T16:30:00Z';
    const command = id => 'alphalattice history list --entry ' + id;
    const damage = [
      {dates:[date], id:'task:older', review:false, ended_at:ended, command:command('task:older')},
      {dates:[], id:'review:unbound', review:true, ended_at:null, command:command('review:unbound')},
    ];
    for (const language of ['en', 'zh-CN']) {
      const latest = reader({day:{...RAN, damage}});
      vm.runInContext('I18N.set(' + JSON.stringify(language) + ')', latest.c);
      const first = await latest.open(), header = latest.head(first, 'state');
      assert.ok(header.includes(latest.word('today_update_unread')), 'the damaged update stands at its date');
      assert.ok(!header.includes('review:unbound'), 'a review without a date stays outside the date selector');
      assert.ok(words(first).includes(latest.word('today_review_unread') + ' review:unbound'));
      assert.ok(words(first).includes(command('review:unbound')));
      const error = Object.assign(Error('kept refusal'), {body:{damage,date,days:RAN.days}});
      const picked = reader({hash:'#page=overview&date='+date, day:null, state:{error}});
      vm.runInContext('I18N.set(' + JSON.stringify(language) + ')', picked.c);
      const named = words(await picked.open());
      assert.ok(named.includes(picked.word('today_not_read')));
      assert.ok(named.includes(command('task:older')) && named.includes(picked.word('today_damage_restore')));
    }
  });
});

// A day of the running strategy on the pages that draw it: the overview, its holdings and its rebalance. What each must hold,
// each state it may be in, and what a press opens. The pages' own scripts run over one small day; layout, motion and touch
// are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,ancestors,hasClass} = require('./workbench_route_context.cjs');
const {BOOK,RAN,DAYS,RECORD,work,recorded,HOLDINGS,WATCHED,line,words,rowsOf,figuresOf} = require('./workbench_day.cjs');
const {missing,countIn} = require('./page_lists.cjs');

const STRATEGY={key:BOOK,name:'Trend Rebound',state:'in_use',standing:'in use',forward:true,judged:{kind:'none',from:'2024-04-02',to:'2026-12-22'},said:'',built:[],basis:['Backtest','after costs'],opened:[{key:'excess',name:'Excess',value:'+7.5%',amount:0.075,meaning:''}],spans:[{name:'All',line:line(['2024-04-02',0,0],['2026-12-22',0.7,0.4])}]};
const BACKTEST={id:'entry-1',name:'Trend Rebound Book',summary:'',raw:{kind:'INSTALLED_RESULT',status:'SUCCEEDED',entry_id:'entry-1',recorded_at:'2026-12-20T12:00:00Z'}};
const OFF={status:'DISABLED',next_due_at:null},NOW=Date.parse('2026-12-23T12:00:00Z');

const answer=value=>{if(value instanceof Error)throw value;return value;};
const read=strategies=>{if(strategies instanceof Error)throw strategies;return {status:'STRATEGIES',names:['Strategy','S&P 500'],strategies};};
/* One page of a day: what the Host answers for it, for the schedule and for the strategies, and what waits on the person. */
function reader({hash='#page=overview',day=RAN,state={},decisions=[],schedule=OFF,strategies=[STRATEGY],backtests=[BACKTEST],record=RECORD,days=DAYS,researches=[],tasks=[],inspectorDom=false}={}) {
  const c=makeContext({hash,historyRows:backtests,inspectorDom,body:async url=>url.startsWith('/api/research-update/automation')?schedule:url.startsWith('/api/workbench/strategies?')?read(strategies):recorded(url)?answer(recorded(url,record,days)):url==='/api/workbench/researches'?{researches:answer(researches)}:url.startsWith('/api/experience-research')?{tries:[],to_test:[]}:{}}),p=c.probe;
  p.Data.today=()=>({value:day,error:null,loading:false,...state});p.Data.todayAsked=()=>q(c).get('date')||'';p.Data.decisions=()=>decisions;p.Data.tasks=()=>tasks;c.Date=class extends Date{constructor(...at){super(...(at.length?at:[NOW]));}static now(){return NOW;}};p.Data.navigationIntent=()=>({generation:1});p.Data.performanceMode=()=>'forward';c.queueMicrotask=queueMicrotask;c.patchMain=()=>{};p.readRoute();
  const page=()=>String(p.LiveViews.page()),part=(markup,name)=>words(String(markup).split(`data-part="${name}"`)[1]?.split('</section>')[0].split('</li>')[0].replace(/^[^>]*>/,'')||'');
  const card=(markup,name)=>words(String(markup).split(`data-part="${name}"`)[1]?.split('</section>')[0].replace(/^[^>]*>/,'')||'');
  return {c,p,page,part,card,word:(key,slots)=>words(vm.runInContext('t',c)('workbench.page.'+key,slots)),head:(markup,name)=>words((String(markup).match(new RegExp(`<template class="page-${name}">([^]*?)</template>`))||[])[1]||''),
    open:async()=>{for(let i=0;i<3;i++){page();await settle();}return page();},press:async(action,on='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);await settle();page();await settle();return page();}};
}
const partOf=(markup,name)=>String(markup).split(`data-part="${name}"`)[1]?.split('</section>')[0]||'';
const HELD='#page=portfolio',REBALANCE='#page=portfolio&list=changes';

run('workbench_today',async()=>{
  await check('the overview leads with the strategy\'s line beside the index: the last day\'s return, and how the line was judged over which days',async()=>{
    const r=reader(),markup=await r.open(),lead=r.card(markup,'strategy');
    assert.ok(words(markup).startsWith('Trend Rebound All Since it began Open strategy +0.8% on 12-22 \u00b7 S&P 500 \u22120.6%'),words(markup));
    assert.ok(lead.endsWith('Trend Rebound +70.0% S&P 500 +40.0% Excess +30.0% Not judged 2024-04-02 to 2026-12-22 Backtest \u00b7 after costs'),lead);
    assert.ok(/<b class="num gain">\+0\.8%/.test(markup),'green is for a rise');
    assert.ok(/class="plot-line is-ours"/.test(markup)&&/class="plot-line is-index"/.test(markup),'two lines over the same days');
    assert.equal(r.head(markup,'actions'),'Open report');assert.ok(r.head(markup,'state').includes('2026-12-23'),'the day stands beside it');
  });
  await check('under it the agent\'s work as an owner reads it: what runs, what waits for a yes, then how much was done in seven days and what of it is worth a look',async()=>{
    const [today,,start]=RECORD.entries,entries=[work('open','2026-12-23T09:00:00Z',{state:'running',finished_at:null}),today,work('left','2026-12-22T21:00:00Z',{state:'dropped'}),work('file','2026-12-22T20:00:00Z',{source:'file',kind:'backtest'}),start,work('old','2026-12-16T02:00:00Z')];
    const running={task_id:'t-1',task_kind:'portfolio_public_watermark_advancement',lifecycle:'RUNNING',current_stage:'prepare_scores',verified_stage_count:3,total_stage_count:7,running_seconds:250,goal_summary:''},queued={...running,task_id:'t-2',lifecycle:'QUEUED',running_seconds:null};
    const question={kind:'PERSON_QUESTION',decision_id:'q-1',question_code:'network.workspace_access',detail:'May it use the network?',detail_zh:'',waits_on:'PERSON',next_requests:{approve:{},decline:{}}};
    const r=reader({record:{...RECORD,entries},tasks:[queued,running],decisions:[question,{kind:'UPGRADE'}]}),card=partOf(await r.open(),'agent');
    assert.equal(words(card.replace(/^[^>]*>/,'')),'Agent Open research log Running now Daily update step 4 of 7 \u00b7 scoring the stocks 4 min Yours to decide May it use the network? Yes No 1 decision waits for you 1 worth a look 3 done in the last 7 days Daily update 1 to watch 12-23','one that waits its turn does not run; a file tried for no goal is work done, one dropped is not, and older work is not of these days');
    assert.deepEqual(markupNodes(card).filter(n=>n.attrs['data-action']==='question-answer').map(n=>n.attrs['data-value']),['q-1:approve','q-1:decline'],'its choices are pressed where it stands');
    const quiet=words(partOf(await reader().open(),'agent').replace(/^[^>]*>/,''));assert.equal(quiet,'Agent Open research log 1 worth a look 3 done in the last 7 days Daily update 1 to watch 12-23','with nothing running and nothing asked it says neither');
  });
  await check('what is worth a look is the last day\'s review where it names a risk in what is held, never an older one; with none it says so plainly',async()=>{
    const [today,before]=RECORD.entries,calm=Object.fromEntries(Object.entries(DAYS).map(([key,one])=>[key,{...one,watched:key==='update-22'?1:0}])),said=async more=>words(partOf(await reader({days:calm,record:{...RECORD,...more}}).open(),'agent').replace(/^[^>]*>/,'')).replace('Agent Open research log ','');
    assert.equal(await said({entries:[today,before]}),'None worth a look 2 done in the last 7 days');
    assert.equal(await said({entries:[{...before,finished_at:'2026-12-01T03:00:00Z'}]}),'Nothing finished in the last 7 days');
    assert.equal(await said({entries:[today,before],next:'older'}),'None worth a look 2+ done in the last 7 days','a longer record is at least that many');
    const wayOf=async record=>new URLSearchParams(markupNodes(partOf(await reader({record}).open(),'agent')).find(n=>hasClass(n,'page-row')).attrs.href.slice(1)),own=await wayOf(RECORD),past=await wayOf({...RECORD,entries:[before]});
    assert.deepEqual([own.get('page'),own.get('review_publication')],['report','review-23'],'the day in view opens its report');
    assert.deepEqual([past.get('page'),past.get('date'),past.get('forward_update'),past.get('open')],['overview','2026-12-22','update-22','report'],'another day is read first, and opens on its own');
  });
  await check('a research with a try that passes is worth a look before a risk in what is held, the most passes first, where its last try was in these days',async()=>{
    const research=(goal_id,title,passed_today,asked_at)=>({goal_id,title,question:'',began_at:asked_at,asked_at,tried:13,passed:passed_today,passed_today,lesson:null,to_test:0,best:null,tries:[]});
    const researches=[research('g-1','Momentum',2,'2026-12-22T16:21:00Z'),research('g-2','Reversal',0,'2026-12-22T10:00:00Z'),research('g-3','Size',5,'2026-12-01T10:00:00Z'),research('g-4','Quality',3,'2026-12-21T10:00:00Z')],card=partOf(await reader({researches}).open(),'agent');
    assert.equal(words(card.replace(/^[^>]*>/,'')),'Agent Open research log 3 worth a look 3 done in the last 7 days Quality 3 of 13 tries pass 12-21 Momentum 2 of 13 tries pass 12-22 Daily update 1 to watch 12-23');
    const to=new URLSearchParams(markupNodes(card).find(n=>hasClass(n,'page-row')).attrs.href.slice(1));assert.deepEqual([to.get('page'),to.get('goal')],['portfolio-studies','g-4']);
    const unread=words(partOf(await reader({researches:Error('fixture.unreadable: Not read.')}).open(),'agent'));assert.ok(unread.includes('1 worth a look'),'researches not read leave the rest standing');
  });
  await check('each day in the list says how many it held and what its review came to, once the record has been read; the day does not wait for it',async()=>{
    for(const hash of ['#page=overview',HELD,REBALANCE]) {
      const r=reader({hash,days:{...DAYS,'update-22':{...DAYS['update-22'],verdict:null,waits:'REVIEW_UNFINISHED'}}}),days=markup=>[...markup.matchAll(/class="menu-row picker-option"[^>]*>([^]*?)<\/button>/g)].map(([,row])=>words(row));
      assert.deepEqual(days(r.page()),['Wed, Dec 23, 2026','Tue, Dec 22, 2026','Mon, Dec 21, 2026'],hash);
      assert.deepEqual(days(await r.open()),['Wed, Dec 23, 2026 5 stocks \u00b7 Passed, with limits','Tue, Dec 22, 2026 4 stocks \u00b7 Review not finished','Mon, Dec 21, 2026 4 stocks \u00b7 Passed, with limits'],hash);
    }
  });
  await check('until the record is read the agent\'s card holds its place; not read, it says so; with no work at all there is no card',async()=>{
    const r=reader(),first=partOf(r.page(),'agent');assert.ok(/aria-busy="true"/.test(first),'its place is held');
    const failed=reader({record:Error('fixture.unreadable: Not read.')}),text=failed.card(await failed.open(),'agent');assert.ok(text.includes(failed.word('record_not_read'))&&text.includes('Try again'),text);
    assert.equal(partOf(await reader({record:{...RECORD,total:0,entries:[]}}).open(),'agent'),'');
  });
  await check('under it a card each for the rebalance, its review, the holdings by industry and the ten largest, each with the way to its page',async()=>{
    const r=reader(),markup=await r.open();
    assert.ok(r.card(markup,'changes').startsWith('Rebalance Open rebalance 5 New 2 \u00b7 Added 1 \u00b7 Cut 1 \u00b7 Exited 1 Oracle ORCL 0.52 \u2192 \u2013 Carnival CCL'),r.card(markup,'changes'));
    assert.ok(r.card(markup,'review').startsWith('Review Open risks Passed, with limits 1 to watch Analog Devices ADI 1.45% 10-K \u00b7 11-24 The 10-K says a tax case could materially affect earnings'),r.card(markup,'review'));
    assert.equal(r.card(markup,'holdings'),'Holdings Open holdings 5 4 the day before Technology 62.1% Energy 22.0% No industry on file 15.9%');
    assert.equal(r.card(markup,'top'),'Top ten 6.4% 5.9% the day before Texas Instruments TXN 2.50% Analog Devices ADI 1.45% Valero Energy VLO 1.40% Carnival CCL 0.51% Walt Disney DIS 0.50%');
    const to=['strategy','changes','review','holdings'].map(name=>new URLSearchParams(markupNodes(markup).find(n=>n.tag==='a'&&ancestors(n).some(a=>a.attrs['data-part']===name)).attrs.href.slice(1)));
    assert.deepEqual(to.map(x=>x.get('page')),['strategies','portfolio','evidence','portfolio']);assert.deepEqual([to[1].get('list'),to[3].get('list')],['changes',null]);
  });
  await check('each page of the day holds its whole list, and one that loses a part says which',async()=>{
    const pages={overview:'#page=overview',holdings:HELD,rebalance:REBALANCE};
    for(const [name,hash] of Object.entries(pages))assert.deepEqual(missing(name,countIn(markupNodes(await reader({hash}).open()))),[],name);
    const bare=(await reader().open()).replace('data-part="top"','').replace('page-daily','');
    assert.deepEqual(missing('overview',countIn(markupNodes(bare))),['when the next update runs','the ten largest']);
  });
  await check('each number of the day stands once, and the day itself only in its switcher',async()=>{
    const markup=await reader().open(),said=words(markup.replace(partOf(markup,'agent'),''));
    for(const one of ['+0.8%','\u22120.6%','6.4%','5.9%','62.1%','Passed, with limits','New 2'])assert.equal(` ${said} `.split(` ${one} `).length-1,1,one+' in '+said);
    assert.ok(!said.includes('2026-12-23')&&!said.includes('12-23'),said);
  });
  await check('where no strategy runs the holdings and the rebalance say so and what to say to the agent; a day it did not run is named',async()=>{
    for(const hash of [HELD,REBALANCE]) {
      const saved=reader({hash,day:{status:'NO_BOOK',date:null}}),said=words(await saved.open());
      assert.ok(said.includes(saved.word('holdings_none'))&&said.includes(saved.word('holdings_none_ask',{name:STRATEGY.name})),said);
      const bare=reader({hash,day:{status:'NO_BOOK',date:null},strategies:[]});assert.ok(words(await bare.open()).includes(bare.word('strategies_none_ask')));
    }
    const off=reader({hash:HELD+'&date=2026-12-20',day:{status:'NO_BOOK',date:'2026-12-20'}}),markup=await off.open();
    assert.ok(words(markup).includes(off.word('today_no_book',{date:'Dec 20'}))&&!words(markup).includes(off.word('holdings_none')),words(markup));
    assert.ok(markupNodes(markup).some(n=>n.tag==='a'&&/page=portfolio/.test(n.attrs.href)&&!/date=/.test(n.attrs.href)),'and the way to the latest');
  });
  await check('while another day is read its arrows go on from the day asked for, and back to the one still on screen',async()=>{
    const r=reader({hash:'#page=overview&date=2026-12-22',state:{loading:true}}),arrows=()=>markupNodes(r.page()).filter(n=>n.attrs['data-action']==='today-day').map(n=>n.attrs['data-value']);
    assert.deepEqual(arrows(),['2026-12-21','2026-12-23']);await r.press('today-day','2026-12-23');assert.equal(q(r.c).get('date'),'2026-12-23');
  });
  await check('at most five changes by how far each went and at most four companies to watch; one opens in the panel, and its arrows go through its own list',async()=>{
    const many=Array.from({length:7},(_,i)=>({...RAN.holdings[3],ticker:'N'+i,name:'New '+i,held:0.1*(i+1),points:0.1*(i+1),now:'0.'+(i+1)+'0%'})),watch=Array.from({length:6},(_,i)=>({...WATCHED,ticker:'WAT'+i,tickers:['WAT'+i],name:'Watched '+i}));
    const r=reader({inspectorDom:true,day:{...RAN,holdings:[...RAN.holdings,...many],reviewed_as:{...RAN.reviewed_as,companies:[WATCHED,...watch]}}}),markup=await r.open();
    const keys=(markup,table)=>markupNodes(markup).filter(n=>n.attrs['data-action']==='card'&&n.attrs['data-value'].startsWith(table+':')).map(n=>n.attrs['data-value'].slice(table.length+1));
    assert.deepEqual(keys(markup,'biggest'),['N6','N5','ORCL','CCL','TXN']);assert.deepEqual(keys(markup,'watch'),['ADI','WAT0','WAT1','WAT2']);
    assert.equal(markup.split('page-road').length-1,5,'a line from the weight before to the weight now');
    r.c.setRoute('#page=overview&card=watch:ADI');r.page();await settle();const said=words(r.c.inspector.innerHTML);
    assert.ok(said.startsWith('Analog Devices ADI To watch Weight 1.95 \u2192 1.45% Change \u22120.50 Rank by weight'),said);
    for(const part of ['It is one of the largest holdings.','Should the IRS ultimately prevail','10-K \u00b7 2026-11-24','Read the next filing.'])assert.ok(said.includes(part),part+' in '+said);
    assert.ok(said.endsWith('Picked on 2026-12-22 Held from 2026-12-23'),'the day itself knows both, before any other read: '+said);
    const down=async()=>{r.p.Panel.step('1');r.page();await settle();return q(r.c).get('card');};
    assert.equal(await down(),'watch:WAT0');r.c.setRoute('#page=overview&card=biggest:TXN');r.page();await settle();assert.equal(await down(),'biggest:TXN','the last of a list has none below it');
    r.c.setRoute('#page=overview&card=top:TXN');r.page();await settle();assert.equal(await down(),'top:ADI');
  });
  await check('a company held in two share classes stands once with both codes, opens from either, and says who objects to which',async()=>{
    const both=['ADI','TXN'],said=[{member:'CRO',position:'OBJECT',line:'Too large',on:both},{member:'PM',position:'OBJECT',line:'Too dear',on:['TXN']}],day={...RAN,reviewed_as:{...RAN.reviewed_as,companies:[{...WATCHED,tickers:both,said,against:2}]}},r=reader({inspectorDom:true,day});
    assert.ok(words(await r.open()).includes('Analog Devices ADI, TXN'));
    for(const key of ['watch:ADI','held:TXN']){r.c.setRoute('#page=overview&card='+key);r.page();await settle();assert.deepEqual([...String(r.c.inspector.innerHTML).matchAll(/<small>([^<]*)<\/small> (Too \w+)/g)].map(m=>m.slice(1)),[[both.join(', '),'Too large'],['TXN','Too dear']],words(r.c.inspector.innerHTML));}
  });
  await check('until the strategies are read the line\'s place is held; not read, it says so; from two on they stand in one table',async()=>{
    const r=reader(),first=r.page();assert.ok(first.includes('plot-held')&&r.card(first,'strategy').startsWith('Trend Rebound Open strategy +0.8%'),r.card(first,'strategy'));
    await settle();r.page();await settle();assert.ok(!r.page().includes('plot-held'));assert.deepEqual(rowsOf(r.page(),'strategies'),[],'one alone has no table');
    const failed=reader({strategies:Error('fixture.unreadable: Not read.')}),text=failed.card(await failed.open(),'strategy');assert.ok(text.includes('+0.8%')&&text.includes(failed.word('strategies_not_read'))&&text.includes('Try again'),text);
    const two=await reader({strategies:[STRATEGY,{...STRATEGY,key:'task-2',name:'Low volatility',forward:false,standing:'saved',judged:{kind:'passed',tries:12,from:'2024-04-02',to:'2026-12-22'}}]}).open();
    assert.deepEqual(rowsOf(two,'strategies').map(cells=>cells.slice(0,2)),[['Trend Rebound in use','Not judged 2024-04 to 2026-12'],['Low volatility saved','Passed 12 tries 2024-04 to 2026-12']]);
  });
  await check('a first day has no rebalance, a review not done says so, and a day with no positions keeps the strategy\'s line',async()=>{
    const r=reader({day:{...RAN,compared:null,counts:{held:5},top:{now:'6.4%',count:10},result:null,waits:'First result after the Dec 24 close',verdict:null,review:'REVIEW_UNFINISHED',reviewed:null,reviewed_as:null}}),markup=await r.open();
    assert.ok(r.card(markup,'strategy').startsWith('Trend Rebound Open strategy Not settled First result after the Dec 24 close'),r.card(markup,'strategy'));
    assert.equal(r.card(markup,'changes'),'');assert.equal(r.card(markup,'review'),'Review Open risks Review not finished');
    assert.ok(r.card(markup,'holdings').startsWith('Holdings Open holdings 5 Technology 62.1%'));
    const none=reader({day:{status:'NO_BOOK',date:null}}),line=none.card(await none.open(),'strategy');assert.ok(line.startsWith('Trend Rebound Open strategy')&&line.includes('+70.0%')&&!line.includes('Not settled'),line);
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
    for(const day of [{status:'NO_BOOK',date:null},{status:'NO_BOOK',date:'2026-12-20'}])assert.ok(holds(await reader({decisions:[question],day}).open()),JSON.stringify(day));
    const r=reader({inspectorDom:true,decisions:[{kind:'UPGRADE'}]});await r.open();
    r.c.setRoute('#page=overview&card=needs');r.page();await settle();assert.ok(markupNodes(r.c.inspector.innerHTML).some(n=>n.tag==='a'&&/page=upgrade/.test(n.attrs.href)),'it names what waits, and the way to it');
    assert.ok(!words(await reader().open()).includes('waits for you'),'nothing waits, so nothing says so');
  });
  await check('the holdings say where the money is: each industry beside its part of the whole list, and the ten largest beside the day before',async()=>{
    const r=reader({hash:HELD}),markup=await r.open();assert.ok(words(markup).startsWith('5 stocks Trend Rebound 1 more than the day before Review Passed, with limits '),words(markup));
    assert.equal(r.card(markup,'sectors'),'Industries 84.1% Top 3 industries \u00b7 100.0% the day before Technology 62.1% 17.7% Energy 22.0% 4.3% No industry on file 15.9% Holdings '+r.word('holdings_listed'));
    assert.equal(r.card(markup,'top'),'Top ten 6.4% 5.9% the day before Texas Instruments TXN 2.50% 2.00% Analog Devices ADI 1.45% 1.95% Valero Energy VLO 1.40% 1.40% Carnival CCL 0.51% New Walt Disney DIS 0.50% New 12-23 12-22');
    const own=reader({hash:HELD,day:{...RAN,compared:null,moved:null,counts:{held:5},top:{now:'6.4%',count:10},leading:{count:3,now:'84.1%',before:''}}}),first=await own.open();
    assert.ok(words(first).startsWith('5 stocks Trend Rebound Review Passed'),words(first));assert.ok(own.card(first,'sectors').startsWith('Industries 84.1% Top 3 industries Technology'));assert.ok(own.card(first,'top').endsWith('Walt Disney DIS 0.50%'),'a first day has nothing to compare');
    assert.equal(rowsOf(first,'held')[0].length,5,'so no change either');
  });
  await check('which companies a day\'s risk comes from stands beside the ten largest once the book has been read; its place is held until then, and a book without one has no card',async()=>{
    const risk={risk_status:'EVALUATED',risk_as_of:'2026-12-22',volatility_per_session:0.0139,systematic_share:0.95,top_contributors:[{name:'TXN',weight:0.025,share:0.048},{name:'ADI',weight:0.0142,share:0.021}]},r=reader({hash:HELD}),{Data,app}=r.p;
    assert.ok(/aria-busy="true"/.test(partOf(await r.open(),'risk')),'its place is held');
    const come=date_risk=>{app.book=BOOK;Object.defineProperty(Data,'ready',{value:true,configurable:true});Data.subject=()=>({task_id:BOOK});Data.raw=()=>({forward_holdings:{entry_session:RAN.date,holdings:[],date_risk}});return r.page();};
    assert.equal(r.card(come(risk),'risk'),'Where the risk comes from 1.39% Likely move in a day \u00b7 95% from market and style Texas Instruments TXN 4.8% 2.5% Analog Devices ADI 2.1% 1.4% Share of risk Share of weight');
    assert.equal(partOf(come(null),'risk'),'');
  });
  await check('every holding stands in one table by weight, with its industry, its rank by the scores that hold it, its change and what the review came to; one state at a press',async()=>{
    const r=reader({hash:HELD}),markup=await r.open(),names=markup=>rowsOf(markup,'held').map(cells=>cells[0]);
    assert.deepEqual(rowsOf(markup,'held'),[['Texas Instruments TXN','Technology','momentum 3 \u00b7 reversal 4','2.50%','+0.50','Minor'],['Analog Devices ADI','Technology','reversal 12','1.45%','\u22120.50','To watch'],['Valero Energy VLO','Energy','reversal 15','1.40%','0.00','No new filing'],['Carnival CCL','Consumer cyclical','reversal 29','0.51%','+0.51','Not covered'],['Walt Disney DIS','Communication','momentum 12','0.50%','+0.50','No new filing']]);
    assert.deepEqual(markupNodes(markup).filter(n=>n.attrs['data-action']==='today-level').map(n=>n.attrs['data-value']),['','watch','minor','quiet','missed']);
    assert.deepEqual([...markup.matchAll(/data-action="today-level"[^>]*>([^]*?)<\/button>/g)].map(m=>words(m[1])),['All','To watch 1','Minor 1','No new filing 2','Not covered 1'],'how many the review read of them');
    assert.deepEqual(names(await r.press('today-level','quiet')),['Valero Energy VLO','Walt Disney DIS']);assert.equal(names(await r.press('today-level','')).length,5);
    assert.deepEqual(names(await r.press('today-sector','Energy')),['Valero Energy VLO'],'an industry pressed is looked for');assert.equal(names(await r.press('today-sector','Energy')).length,5,'and let go at a second press');
  });
  await check('a review not done says so, and gives no state to a holding',async()=>{
    const markup=await reader({hash:HELD,day:{...RAN,verdict:null,review:'REVIEW_UNFINISHED',reviewed:null,reviewed_as:null,holdings:HOLDINGS.map(row=>({...row,level:''}))}}).open();
    assert.ok(words(markup).startsWith('5 stocks Trend Rebound 1 more than the day before Review Review not finished '),words(markup));assert.equal(rowsOf(markup,'held')[0].length,5);
    const late=await reader({hash:HELD,day:{...RAN,late:[{what:'open_passed',words:'Entry time passed'}]}}).open();assert.ok(!words(late).includes('Entry time passed'),'a day whose entry has passed asks nothing of its reader');
  });
  await check('the rebalance says how much the day turned over and what each kind of change moved, with the rule beside it',async()=>{
    const markup=await reader({hash:REBALANCE}).open();assert.ok(words(markup).startsWith('5 changed Trend Rebound 12-22 \u2192 12-23 '),words(markup));
    assert.deepEqual(figuresOf(markup),[['Turnover','1.3%','1/3 a day'],['New','2','+1.0% \u00b7 Into the top 35'],['Added','1','+0.5% \u00b7 Into the top 35'],['Cut','1','\u22120.5% \u00b7 Out of the top 70'],['Exited','1','\u22120.5% \u00b7 Out of the top 70']]);
  });
  await check('its picture is what each industry held before and holds now, the furthest gone first, and how much went from one to another',async()=>{
    const r=reader({hash:REBALANCE}),markup=await r.open(),names=markup=>rowsOf(markup,'moved').map(cells=>cells[0]);
    assert.equal(r.card(markup,'sectors'),'Industries, before and after 15.9% of the weight changed industry No industry on file 0.0 \u2192 15.9% +15.9 Technology 76.2 \u2192 62.1% \u221214.1 Energy 23.8 \u2192 22.0% \u22121.8 Before After');
    assert.deepEqual(names(await r.press('today-sector','Technology')),['Oracle ORCL','Texas Instruments TXN','Analog Devices ADI'],'one pressed shows its own companies');
    const none=reader({hash:REBALANCE,day:{...RAN,sectors:[]}});assert.equal(partOf(await none.open(),'sectors'),'','no industry on record, no picture');
  });
  await check('it lists why each company changed and how far, the largest first, one kind at a press',async()=>{
    const r=reader({hash:REBALANCE}),markup=await r.open(),names=markup=>rowsOf(markup,'moved').map(cells=>cells[0]);
    assert.deepEqual(rowsOf(markup,'moved').map(cells=>cells.filter((_,i)=>i!==3)),[['Oracle ORCL','No reversal score','Technology','0.52 \u2192 \u2013','\u22120.52'],['Carnival CCL','No. 29 by reversal','Consumer cyclical','\u2013 \u2192 0.51%','+0.51'],['Texas Instruments TXN','No. 4 by reversal','Technology','2.00 \u2192 2.50%','+0.50'],['Analog Devices ADI','No. 74 by momentum','Technology','1.95 \u2192 1.45%','\u22120.50'],['Walt Disney DIS','No. 12 by momentum','Communication','\u2013 \u2192 0.50%','+0.50']]);
    assert.deepEqual(markupNodes(markup).filter(n=>n.attrs['data-action']==='today-kind').map(n=>n.attrs['data-value']),['','opened','increased','reduced','exited']);
    assert.deepEqual(names(await r.press('today-kind','opened')),['Carnival CCL','Walt Disney DIS']);assert.equal(names(await r.press('today-kind','')).length,5);
  });
  await check('a book no score chooses gives no reasons; a day that changed nothing and a first day each say so in a line',async()=>{
    const other=await reader({hash:REBALANCE,day:{...RAN,rule:null,holdings:HOLDINGS.map(row=>({...row,reason:'',ranks:''}))}}).open();
    assert.equal(rowsOf(other,'moved')[0].length,5,'no column of reasons');assert.deepEqual(figuresOf(other).slice(0,2),[['Turnover','1.3%'],['New','2','+1.0%']]);
    const kept=HOLDINGS.filter(row=>row.move==='kept'),still={...RAN,holdings:kept,counts:{before:1,held:1,net:0,opened:0,increased:0,reduced:0,exited:0},moved:{turnover:'0.0%',opened:'',increased:'',reduced:'',exited:''}};
    assert.equal(words(await reader({hash:REBALANCE,day:still}).open()),'Nothing changed Trend Rebound 12-22 \u2192 12-23');
    const r=reader({hash:REBALANCE,day:{...RAN,compared:null,moved:null,counts:{held:5}}});assert.equal(words(await r.open()),r.word('today_first_day')+' Trend Rebound '+r.word('strategies_holdings'));
  });
  await check('a day beside this one is one press away',async()=>{
    const later=await reader({hash:HELD,day:{...RAN,newer:{date:'2026-12-24',review:'REVIEW_UNFINISHED'}}}).open();assert.deepEqual(markupNodes(later).filter(n=>n.attrs['data-action']==='today-day'&&n.attrs['data-value']==='2026-12-24').length,1);
    const early=reader({hash:HELD,day:{...RAN,latest:false}});assert.ok(words(await early.open()).includes(early.word('today_older')));
  });
  await check('no positions that day, a day not read and one being read each say so',async()=>{
    const none=reader({day:{status:'NO_BOOK',date:'2026-12-12'}});assert.ok(words(await none.open()).startsWith(none.word('today_no_book',{date:'Dec 12'})+' '+none.word('today_latest')));
    const waiting=reader({day:null,state:{loading:true}});assert.equal(words(waiting.page()),waiting.word('today_reading'));
    const failed=words(await reader({day:null,state:{error:Error('fixture.unreadable: Not read.')}}).open());assert.ok(failed.includes("The day's positions were not read")&&failed.includes('Try again'),failed);
  });
});

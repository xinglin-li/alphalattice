// The portfolio's group (Holdings, Performance, Compare), the reads it opens and the replay's chart window.
const assert = require('node:assert/strict');
const library = require('./workbench_library.cjs');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const appDir = process.argv[2];
const portfolioSource=fs.readFileSync(path.join(appDir,'pages-portfolio.js'),'utf8');

// The portfolio's group through its production sources: the Host's day value, the book's own dated read, the
// address and the one switcher. A labelled transport answers; nothing below reads a private function.
const {makeContext,connect,settle,clone,markupNodes}=require('./workbench_route_context.cjs'),{RAN}=require('./workbench_day.cjs');
const BOOK='00000000-0000-0000-0000-000000000001',OTHER='00000000-0000-0000-0000-000000000002',FILE='00000000-0000-0000-0000-000000000003',H=c=>c.repeat(64);
const DAYS={'2026-12-21':{update:null,asked:''},'2026-12-18':{update:'update-18',asked:'2026-12-18'}};
const NEWER='2026-12-22'; // a day only another strategy's book ran
const SESSIONS=['2026-12-14','2026-12-15'];
const SECTORS={TXN:'Technology',MPC:'Energy',ACN:'Technology',KEY:'Financial Services'};
const held=(ticker,name,before,now,extra={})=>({ticker,name,before,now,was:parseFloat(before)||0,held:parseFloat(now)||0,points:Number(((parseFloat(now)||0)-(parseFloat(before)||0)).toFixed(4)),move:'kept',sector:SECTORS[ticker]||'',level:'quiet',reason:'',ranks:'',top:false,marked:false,why:'',line:'',...extra});
const WHY='An investigation was opened in Washington.';
const VALUES={
 '2026-12-21':{verdict:{words:'Passed review',tone:'good'},late:[{what:'open_passed',words:'Entry time has passed'},{what:'expired',words:'Review evidence expired'}],read_to:'Filings read up to 2026-12-21 08:00, New York time',notices:['Reviewed on 2026-12-22, after the holding day: 1 of 3 findings uses a later filing.'],picked:'2026-12-18',review:'DELIVERED',reviewed:{at:'2026-12-21T16:12:31Z',publication:H('p')},
  holdings:[held('TXN','Texas Instruments','1.98%','2.47%',{move:'increased',ranks:'momentum 3'}),held('MPC','Marathon Petroleum','2.44%','2.43%'),held('ACN','Accenture','0.41%','0.92%',{move:'increased',level:'watch'}),held('KEY','KeyCorp','0.51%','0.00%',{move:'exited',level:''})],
  counts:{held:3,before:4,net:-1,increased:2,exited:1},reviewed_as:{...RAN.reviewed_as,companies:[{ticker:'ACN',tickers:['ACN'],name:'Accenture',share:'0.92%',form:'10-Q',filed:'2026-12-17',against:0,said:[],line:'An investigation was opened.',risks:[{title:'An investigation was opened.',why:WHY,next:'Read the next filing.',quote:null}]}],groups:[{kind:'watch',count:1,share:'0.92%'},{kind:'quiet',count:2,share:'4.90%'}]}},
 '2026-12-18':{verdict:null,late:[],notices:[],review:'REVIEW_UNFINISHED',reviewed:null,holdings:[held('MPC','Marathon Petroleum','2.45%','2.44%'),held('KEY','KeyCorp','0.50%','0.51%')],counts:{held:2,before:2,net:0},reviewed_as:null},
};
// The report's one fixed sentence, as its projection writes it.
const projected=fs.readFileSync(path.resolve(__dirname,'../../src/alphalattice/interface/local_application/workbench_projection.py'),'utf8').match(/"notice":\s*\(\s*"(Published historical research[^"\n]*)"\s*"([^"\n]*)"\s*\)/);
const NOTICE=projected[1]+projected[2];
// The risk of the days it ran, as the read of the day's companies gives it: one day's model could not be worked out.
const RISKS={'2026-12-21':{day:'1.39%',year:'22.1%',market:'95%',as_of:'2026-12-18'},'2026-12-18':{why:'risk_research.installed_risk_surface_absent'}};
const outcome=(entry,end,value)=>({formation_session:'2026-12-01',entry_session:entry,holding_end_session:end,net_simple_return:value});
function transport(state) {
 return url=>{
  const u=new URL(url,'http://localhost'),q=u.searchParams;
  if(u.pathname==='/api/workbench/today'){
   if(state.noBook)return {status:'NO_BOOK',date:null};
   if(q.get('book')===FILE){if(state.refused)throw new Error('portfolio_application.not_read');return {status:'NO_BOOK',date:null};}
   const update=q.get('update'),named=q.get('date')||update&&'2026-12-'+update.slice(-2),other=update?update.startsWith('other-'):state.second&&q.get('book')!==BOOK,ran=other?[NEWER,'2026-12-21']:Object.keys(DAYS),date=named||(state.waiting?'2026-12-18':ran[0]);
   if(!ran.includes(date))return {status:'NO_BOOK',date,days:ran,said:'No positions for '+date};
   return {...clone(RAN),newer:null,status:'TODAY',date,book_task_id:other?OTHER:BOOK,days:ran,earlier_update:other?null:DAYS[date].update,latest:!state.waiting&&date===NEWER,selector:{update_task_id:(other?'other-':'update-')+date.slice(-2),update_publication_hash:H('u'),position_basis:'CONDITIONAL_ESTIMATE'},compared:{session:'12-18',words:'the close of 12-18'},...clone(other?{...VALUES['2026-12-18'],holdings:[held('OTHR','Another strategy\'s','0.00%','9.99%',{move:'opened'})]}:VALUES[date])};
  }
  if(u.pathname==='/api/controls')return {activation:{status:'ACTIVE',book_task_id:BOOK,next_requests:{}}};
  const nothing={strategies:{status:'STRATEGIES',names:['Strategy','S&P 500'],strategies:[]},record:{status:'RECORD',total:0,counts:{},next:null,entries:[]},researches:{researches:[]}}[u.pathname.split('/').at(-1)];
  if(u.pathname==='/api/workbench/companies')return {status:'COMPANIES',date:q.get('date'),days:[],moves:[],risk:RISKS[q.get('date')],rows:VALUES[q.get('date')].holdings.map(one=>({id:one.ticker,ticker:one.ticker,name:one.name,sector:one.sector,close:[],before:one.was,now:one.held,risk:q.get('date')==='2026-12-21'?one.held:null,ranks:[],said:''}))};
  if(u.pathname!=='/api/workbench/portfolio')return nothing||{};
  const task=q.get('task_id'),day=q.get('update_task_id')==='update-18'?'2026-12-18':'2026-12-21',session=q.get('portfolio_session')||SESSIONS[1];
  const row=(ticker,sector,before,now,move)=>({ticker,name:state.labels?.[ticker]??null,listing_id:'L-'+ticker,sector,mapped:null,target:null,executed:null,preceding_weight:before,current_weight:now,weight_change:now-before,disposition:null,move});
  const body={schema:'verified-portfolio-display',subject:{task_id:task,session,source_kind:'INSTALLED_RESULT',strategy_package_id:'PACKAGE',title:'PACKAGE',result_hash:H('c'),input_id:'input',input_hash:H('i'),input_date:'2026-12-17',support:{start:SESSIONS[0],end:SESSIONS[1]},cost_per_side:'5'},
   ...(state.companies?{presentation:{companies:state.companies}}:{}),notice:NOTICE,series:SESSIONS.map((date,i)=>({date,daily:i,value:100+i,benchmark:100,benchmarkDaily:0})),sessions:SESSIONS,metrics:{annual:21.27,vol:22.7,drawdown:25.7,sharpe:0.96,sortino:1.38},metricAbsences:{},universe:{},limitations:[],declaration:{top_k:1},source:{},bookPolicy:{},positionClock:{},
   holdings_basis:{basis:'HISTORICAL_REPLAY',preceding_formation_session:session===SESSIONS[1]?SESSIONS[0]:'2026-12-11',formation_session:session,counts:{held:3,before:4,net:-1,opened:0,increased:1,reduced:1,exited:1}},sectors:{weights:[{sector:'Technology',weight:0.0152}]},position:{session,holdingCount:3,netReturn:2.175,turnover:15.3229,costFraction:0.0153},
   holdings:[row('MU','Technology',0.0097,0.0152,'increased'),row('EQIX','Real Estate',0.0144,0.0149,'kept'),{...row('MU','Energy',0.02,0.0101,'reduced'),listing_id:'L-MU-2'},row('COF','Financial Services',0.0051,0,'exited')],
   review_standing:{status:'NOT_REVIEWED'},rolling_performance:{formation_range:{start:SESSIONS[0],end:'2026-12-16'},outcomes_observed_through:'2026-12-18',observation_count:3,metrics:{cumulative_return:0.796},head_hash:H('h'),open_positions:[{status:'ENTRY_SETTLED_OUTCOME_PENDING',entry_session:'2026-12-18',holding_end_session:'2026-12-21'},{status:'PROPOSAL_NOT_YET_SETTLED',entry_session:'2026-12-21',holding_end_session:'2026-12-22'}]}};
  if(q.get('performance')==='latest'){
   body.forward_holdings={available:true,basis:'CONDITIONAL_ESTIMATE',formation_session:'2026-12-17',entry_session:day,holding_end_session:'2026-12-22',holding_count:VALUES[day].counts.held,counts:VALUES[day].counts,sectors:{weights:[{sector:'Technology',weight:0.0341},{sector:'Energy',weight:0.0243}]},
    holdings:VALUES[day].holdings.slice(0,q.get('update_task_id')==='update-21-first'?2:9).map(one=>row(one.ticker,SECTORS[one.ticker],one.was/100,one.held/100,one.move))};
   body.forward_performance={status:'RECORDED_REALIZED_FORWARD_WINDOW',available:true,cost_bps_per_side:'5',selected_window_metrics:state.outcomes.length?{cumulative_return:0.0178}:{},selected_window_metric_provenance:{selected_start:'2026-12-17',selected_end:'2026-12-18',observation_count:state.outcomes.length,claim:'POST_OBSERVED_QA_NOT_TIMELY_ADVICE'},series:state.outcomes};
  }
  return body;
 };
}
async function groupPages(lang) {
 const state={outcomes:[outcome('2026-12-17','2026-12-18',0.0178)],noBook:false,gate:null,second:false,waiting:false};
 const answer=transport(state),history=[[NEWER,'c'],['2026-12-21','a'],['2026-12-18','b']].map(([positions_session,id])=>({entry_id:'update:'+id,task_id:'update-'+positions_session.slice(-2),kind:'CONTINUOUS_UPDATE',status:'SUCCEEDED',final_delivery:true,positions_session,recorded_at:positions_session+'T16:00:00Z',strategy_package_id:'PACKAGE'}));
 const saved=[BOOK,OTHER].map((task_id,i)=>({entry_id:'result:'+H(String(i+1)),task_id,kind:'INSTALLED_RESULT',status:'SUCCEEDED',recorded_at:'2026-12-16T12:00:00Z',strategy_package_id:'PACKAGE-'+i,book:{result_hash:H(String(i+1))}}));
 const c=makeContext({hash:'#page=portfolio',realData:true,rawHistory:[...history,...saved],body:async url=>{const value=answer(url);if(state.gate&&state.gate.test(url))await state.gate.promise;return value;}});
 c.AbortController=AbortController;c.queueMicrotask=fn=>{void Promise.resolve().then(fn);};vm.runInContext("I18N.set('"+lang+"');globalThis.words=t;globalThis.group=LiveHoldings;globalThis.day=LiveToday;globalThis.codes=codeWords;",c);
 const {Data:D}=c.probe,word=(key,args)=>c.words(key,args),q=()=>new URLSearchParams(c.location.hash.slice(1));
 const calm=async()=>{for(let i=0;i<14;i++)await settle();};
 const text=markup=>String(markup).replace(/<template[^>]*>|<\/template>/g,' ').replace(/<[^>]*>/g,' ').replace(/\s+/g,' ').replaceAll(' %','%').trim();
 const draw=async()=>{const markup=String(c.probe.LiveViews.page());await calm();return markup;};
 const page=async()=>{await draw();await draw();return draw();};
 const go=async address=>{c.setRoute(address);return page();};
 // Each row of one of the day's tables by its company: every holding, or with `moved` what the day changed.
 const rows=(markup,table='held')=>[...(markup.split(`data-table="${table}"`)[1]?.split('</section>')[0]||'').matchAll(/<tr data-key="[^":]*:([^"]*)"[^>]*>([\s\S]*?)<\/tr>/g)].map(([,key,row])=>[key,text(row)]);
 const press=async(name,value='')=>{const run=c.probe.ACTIONS[name]||c.probe.PRODUCT_ACTIONS[name];assert.equal(typeof run,'function',name+' has a handler');await run(value);await calm();return page();};
 // A press on the arrow to the day before or after, as the page draws it.
 const arrow=(markup,side)=>markupNodes(markup).find(n=>n.attrs['data-action']==='holdings-day'&&n.attrs['aria-label']===word('workbench.board.'+side));
 const turn=async side=>{const one=arrow(await draw(),side);assert.ok(one?.attrs['data-value'],side);return press('holdings-day',one.attrs['data-value']);};
 const choices=markup=>markupNodes(markup).filter(n=>/picker-option/.test(n.attrs.class)&&/\d{4}-\d\d-\d\d$/.test(n.attrs['data-value'])).map(n=>n.attrs['data-value']);
 return {c,D,state,word,q,go,page,press,arrow,turn,text,rows,choices};
}
async function holdingsAnswerTheDay(lang) {
 const {c,D,state,word,q,go,page,press,arrow,turn,text,rows}=await groupPages(lang);await connect(c);
 // The day's companies are what the page shows: the whole book, which is slow to read, is asked for once they have come.
 const read=()=>c.records.requests.filter(r=>r.startsWith('/api/workbench/portfolio')).length;let come;state.gate={test:url=>url.includes('/companies?'),promise:new Promise(done=>{come=done;})};
 await go('#page=portfolio');assert.equal(read(),0);state.gate=null;come();
 // The group with no book named opens the running strategy's, on its latest day.
 let markup=await go('#page=portfolio');assert.equal(read(),1);
 assert.deepEqual([q().get('book'),q().get('performance'),q().get('date')],[BOOK,'forward',null]);
 const listed=rows(markup),energy=word('workbench.sector.energy');
 assert.deepEqual(listed.map(([key])=>key),['TXN','MPC','ACN'],'by weight, every holding in one list');
 assert.ok(listed[0][1].startsWith('Texas Instruments TXN '+word('workbench.sector.technology')+' momentum 3 2.47% +0.49'),listed[0][1]);
 assert.ok(listed[1][1].startsWith('Marathon Petroleum MPC '+energy+' \u2013 2.43% \u22120.01'),listed[1][1]);
 assert.ok(listed[2][1].endsWith(word('workbench.page.review_level_watch')),'what the review came to on it: '+listed[2][1]);
 // One state in the bar; what else has passed is in the facts panel, beside the day's dates.
 const said=text(markup),facts=()=>c.group.facts().map(one=>text(one.title)+' '+text(one.body)).join(' ');
 assert.ok(said.includes('Passed review')&&!said.includes('Entry time has passed')&&!said.includes('Review evidence expired'));
 for(const fact of ['Entry time has passed','Review evidence expired','Filings read up to 2026-12-21 08:00, New York time','after the holding day: 1 of 3 findings uses a later filing','2026-12-22','2026-12-17'])assert.ok(facts().includes(fact),fact);
 // What the day is exposed to: the likely move and how much of it is shared.
 for(const value of ['1.39% '+word('workbench.page.holdings_risk_year',{value:'22.1%'}),'95% '+word('workbench.page.holdings_risk_rest')])assert.ok(said.includes(value),value+' in '+said.slice(0,900));
 // What the day changed stands on its own list: what left the book is there, each with its weight before and now.
 const changes=await go('#page=portfolio&list=changes');
 assert.deepEqual(rows(changes,'moved').map(([key])=>key),['ACN','KEY','TXN'],'the furthest gone first, either way');assert.deepEqual(rows(changes),[]);
 assert.ok(rows(changes,'moved')[1][1].includes('0.51 \u2192 \u2013'),rows(changes,'moved')[1][1]);
 // A holding opens the day's words on it over what the book's own read records.
 let opened;const open=c.probe.Window.openInspector;c.probe.Window.openInspector=value=>{opened=value;};await go('#page=portfolio&card=held:ACN');
 assert.ok(text(opened.title).includes('Accenture')&&text(opened.body).includes(WHY)&&text(opened.body).endsWith('2026-12-18 '+word('workbench.page.holdings_entered')+' 2026-12-21 '+word('workbench.page.today_rank')+' 3 / 3')&&opened.by[1]==='held:ACN',text(opened.body));c.probe.Window.openInspector=open;markup=await go('#page=portfolio');
 // Another day: the one shown stays whole and says it is being read until that day answers; then all of it moves.
 let release;state.gate={test:url=>url.includes('/today?date=2026-12-18'),promise:new Promise(done=>{release=done;})};
 markup=await turn('before');
 assert.ok(/class="page-column" aria-busy="true"/.test(markup)&&rows(markup).length===3&&text(markup).includes('Passed review'),'never one day\'s shares under another\'s name');
 assert.deepEqual(['before','after'].map(side=>arrow(markup,side).attrs['data-value']),[SESSIONS[1],'ran:2026-12-21'],'a further press goes on from the day asked for');
 release();state.gate=null;for(let i=0;i<6;i++)markup=await page();
 assert.deepEqual([q().get('date'),q().get('forward_update'),D.portfolioUpdate()],['2026-12-18','update-18','update-18']);
 assert.deepEqual(rows(markup).map(([key,words])=>key+words.match(/[\d.]+%/g).join()),['MPC2.44%','KEY0.51%']);
 assert.ok(text(markup).includes(word('workbench.page.today_review_unfinished')),'a day not reviewed yet says so');
 assert.ok(text(markup).includes(c.codes('risk_research.installed_risk_surface_absent'))&&!text(markup).includes('1.39%'),'a day with no risk read says why and draws no figure');
 // A link that names the newest day's own update reads that day once and stays at it.
 vm.runInContext("replaceHash({date:'2026-12-21'})",c);const before=read();void D.openPortfolio(BOOK,null,'portfolio',null,null,'forward',null,'update-21');
 for(let i=0;i<8;i++)markup=await page();assert.deepEqual([read()-before,q().get('forward_update'),rows(markup).length],[1,'update-21',3]);
 // One that names an update a later one took the place of keeps it, with no word of the later one's review, until another day is chosen.
 const once=read();void D.openPortfolio(BOOK,null,'portfolio',null,null,'forward',null,'update-21-first');for(let i=0;i<8;i++)markup=await page();
 const kept=()=>[q().get('date'),q().get('forward_update'),D.portfolioUpdate(),rows(markup).length,text(markup).includes('Passed review')];
 assert.deepEqual([read()-once,...kept()],[1,'2026-12-21','update-21-first','update-21-first',2,false]);await D.reload();markup=await page();assert.deepEqual(kept(),['2026-12-21','update-21-first','update-21-first',2,false]);
 markup=await turn('before');for(let i=0;i<4;i++)markup=await page();assert.deepEqual([q().get('date'),q().get('forward_update')],['2026-12-18','update-18']);
 markup=await turn('after');for(let i=0;i<4;i++)markup=await page();assert.deepEqual([q().get('date'),rows(markup).length,text(markup).includes('Passed review')],['2026-12-21',3,true],'the day chosen is the day as it stands');
 vm.runInContext("replaceHash({date:'2026-12-18'})",c);void D.openPortfolio(BOOK,null,'portfolio',null,null,'forward',null,'update-18');for(let i=0;i<8;i++)markup=await page();
 // Before the days it ran stand its replay's: each figure and each move as that session's read gives them.
 markup=await turn('before');const replayed=rows(markup);
 assert.deepEqual([q().get('session'),q().get('performance'),q().get('date'),q().get('forward_update')],[SESSIONS[1],null,null,null]);
 assert.deepEqual(replayed.map(([key])=>key),['L-MU','L-EQIX','L-MU-2'],'two listings under one ticker stay two holdings');
 assert.ok(replayed[0][1].endsWith('1.52% +0.55')&&replayed[1][1].endsWith('1.49% +0.05'),replayed[1][1]);
 assert.ok(text(markup).includes(word('workbench.page.holdings_stocks',{n:'3'})+' ')&&text(markup).includes(word('workbench.page.holdings_fewer',{n:'1'})),'how many, and how many fewer than the day before');
 assert.ok(replayed[2][1].includes(energy)&&text(markup).includes(word('workbench.page.holdings_replayed')));
 for(const value of ['+2.18%','15.32%','0.02%'])assert.ok(text(markup).includes(value),value);
 assert.ok(!text(markup).includes('1.39%'),'a replayed day borrows no risk of the days it ran');
 // A company stands by the name the Host gives in the reader's language: one Today does not hold, one whose book keeps an old label. The book's label shows only where the Host gives none; the row keeps its ticker.
 const [micron,equinix]=lang==='en'?['Micron','Equinix']:['美光科技','易昆尼克斯'];
 state.companies={'L-MU':micron,'L-EQIX':equinix};state.labels={EQIX:'An old label',MU:'Another Micron'};await D.reload();const local=new Map(rows(await page()));
 for(const [key,name] of [['L-MU',micron+' MU '],['L-EQIX',equinix+' EQIX '],['L-MU-2','Another Micron MU ']])assert.ok(local.get(key).startsWith(name),local.get(key));
 const other=lang==='en'?'zh-CN':'en';const books=read();c.refreshToast=()=>{};vm.runInContext("setLocale('"+other+"')",c);await page();
 assert.ok(read()>books,'another language reads the book again, for its names');
 vm.runInContext("setLocale('"+(lang==='en'?'en':'zh-CN')+"')",c);state.companies=state.labels=null;await D.reload();await page();
 markup=await turn('after');assert.equal(q().get('date'),'2026-12-18');
 markup=await turn('after');assert.deepEqual([q().get('date'),rows(markup).length],['2026-12-21',3]);
 assert.equal(arrow(markup,'after').attrs['data-value'],'','nothing after the latest');
}
// A page asked for a day shows that day's own figures under its date, or says that it has none: never another day's.
async function aDayStandsUnderItsOwnDate(lang) {
 const {c,D,word,go,page,text,rows,choices}=await groupPages(lang);await connect(c);const NONE='2026-12-16',REPLAYED=SESSIONS[0];
 const open=async address=>{await go(address);return page();},headOf=markup=>/id="(?:holdingsSession|todayDate)"[^]*?class="num">(\d{4}-\d\d-\d\d)</.exec(markup)?.[1];
 const REBALANCE='#page=portfolio&list=changes',ranOn=day=>'&book='+BOOK+'&performance=forward&date='+day,held=markup=>[...rows(markup),...rows(markup,'moved')].length;
 // The day in the head is the day the figures are of, as their own read says it.
 for(const day of Object.keys(DAYS)){
  let markup=await open('#page=portfolio'+ranOn(day));assert.deepEqual([headOf(markup),D.today().value.date,held(markup)>0],[day,day,true]);
  markup=await open(REBALANCE+ranOn(day));assert.equal(headOf(markup),day);
  if(rows(markup,'moved').length)assert.ok(text(markup).includes('\u2192 '+day.slice(5)),'the rebalance names the day it led to: '+text(markup).slice(0,300));
  assert.deepEqual(choices(markup),Object.keys(DAYS).map(one=>'ran:'+one),'what a day changed is told of the days it ran alone');
 }
 // A day it did not run is said on every page a day is asked of, however the address asks.
 for(const at of ['#page=overview','#page=portfolio',REBALANCE,'#page=evidence'])for(const asks of ['&date='+NONE,ranOn(NONE)]){
  const markup=await open(at+asks);assert.deepEqual([headOf(markup),held(markup)],[NONE,0],at+asks);
  assert.ok(text(markup).includes('No positions for '+NONE)&&!text(markup).includes('Passed review'),at+asks+': '+text(markup).slice(0,300));
 }
 // A day of the backtest has its holdings, and no rebalance.
 const session=async address=>{await go(address+'&book='+BOOK+'&session='+REPLAYED);await D.openPortfolio(BOOK,REPLAYED,'portfolio');return page();};
 let markup=await session('#page=portfolio');
 assert.deepEqual([headOf(markup),D.raw().holdings_basis.formation_session,rows(markup).length],[REPLAYED,REPLAYED,3]);assert.ok(!text(markup).includes(word('workbench.page.today_whole')),'and no report of another day');
 markup=await session(REBALANCE);
 assert.deepEqual([headOf(markup),held(markup)],[REPLAYED,0]);assert.ok(text(markup).includes(word('workbench.page.holdings_changes_none',{date:c.day.dayOnly(REPLAYED)})),text(markup).slice(0,300));
}
// Two strategies run, on dates that overlap: the book in view offers and opens its own days alone.
async function aBookKeepsItsOwnDays(lang) {
 const {c,D,state,word,q,go,page,turn,rows,choices}=await groupPages(lang);state.second=true;await connect(c);
 let markup=await go('#page=portfolio&performance=forward&book='+BOOK);markup=await page(); // the day answered is the other book's, then its own
 assert.deepEqual(choices(markup),['ran:2026-12-21','ran:2026-12-18',...[...SESSIONS].reverse()],'never a day only the other book ran');
 const own=[['TXN','2.47%'],['MPC','2.43%'],['ACN','0.92%']],now=markup=>rows(markup).slice(0,3).map(([key,words])=>[key,words.match(/[\d.]+%/g)[0]]);
 assert.deepEqual([D.today().value.book_task_id,D.today().value.date,now(markup)],[BOOK,'2026-12-21',own],'its latest day, though another strategy ran a later one');
 markup=await turn('before');
 assert.deepEqual([q().get('book'),q().get('date'),D.portfolioUpdate(),rows(markup).map(([key])=>key)],[BOOK,'2026-12-18','update-18',['MPC','KEY']]);
 // A day both ran is the open book's, by a link as by the switcher.
 markup=await go('#page=portfolio&performance=forward&date=2026-12-21&book='+BOOK);assert.deepEqual(now(markup),own);
 markup=await turn('before');markup=await turn('after');assert.deepEqual([q().get('date'),now(markup)],['2026-12-21',own]);
 // An update named without its book is that update's own day, though the other strategy ran on the same date.
 for(const [update,book] of [['update-21',BOOK],['other-21',OTHER]]){await go('#page=portfolio&performance=forward&forward_update='+update);assert.deepEqual([D.today().value.selector.update_task_id,D.today().value.date,q().get('book'),D.portfolioUpdate()],[update,'2026-12-21',book,update]);}
 // Today keeps the day its address names, of the book it names, until that is the one it would open by itself.
 await go('#page=overview&performance=forward&book='+BOOK+'&date=2026-12-21');assert.deepEqual([D.today().value.book_task_id,q().get('book'),q().get('date')],[BOOK,BOOK,'2026-12-21']);
 const asked=()=>c.records.requests.filter(url=>url.startsWith('/api/workbench/today')).length,before=asked();
 await go('#page=overview&performance=forward&forward_update=other-22');assert.deepEqual([D.today().value.date,[...q().keys()],asked()-before],[NEWER,['page'],1],'the latest one leaves the address, and is read once');
 // Its latest day still waits for its review: the group opens on the one before, and the switcher reaches it by name.
 state.second=false;state.waiting=true;markup=await go('#page=portfolio');
 assert.deepEqual([D.today().value.date,rows(markup).length],['2026-12-18',2]);
 markup=await turn('after');assert.deepEqual([q().get('date'),D.today().value.date,rows(markup).length],['2026-12-21','2026-12-21',3],word('workbench.page.today_review_unfinished'));
}
// A strategy file just put to work has no day yet: the day of the strategy left behind stands only while its own is read.
async function aFileShowsNoOtherStrategysDay(lang) {
 for(const refused of [false,true]){
  const {c,D,state,word,go,page,text,rows}=await groupPages(lang);state.refused=refused;await connect(c);
  assert.equal(rows(await go('#page=portfolio')).length,3);
  let release;state.gate={test:url=>url.includes('/today?book='+FILE),promise:new Promise(done=>{release=done;})};
  let markup=await go('#page=portfolio&strategy='+FILE);
  if(!refused)assert.ok(rows(markup).length===3&&/class="page-column" aria-busy="true"/.test(markup),'whole and marked as being read');
  release();state.gate=null;for(let i=0;i<4;i++)markup=await page();
  assert.deepEqual([rows(markup).length,text(markup).includes('Texas Instruments'),markup.includes('aria-busy="true"')],[0,false,false]);
  assert.equal(text(markup).includes(word('workbench.page.today_no_day')),!refused,text(markup).slice(0,300));
  if(refused)assert.ok(D.today().error&&!text(markup).includes(word('workbench.page.holdings_none')),'a read that failed is no absence');
 }
}
async function performanceSaysHowItDid(lang) {
 const {c,D,state,word,q,go,page,press,turn,text}=await groupPages(lang);await connect(c);await go('#page=portfolio');
 // A page of the same group keeps the book in view and its day.
 vm.runInContext('globalThis.route=routeUrl;',c);
 await turn('before');const carried=new URLSearchParams(c.route('performance').slice(1));
 assert.deepEqual([carried.get('book'),carried.get('date'),carried.get('performance'),carried.get('forward_update')],[BOOK,'2026-12-18','forward','update-18']);
 let markup=await go('#page=performance&book='+BOOK+'&performance=forward');await D.openPortfolio(BOOK,null,'performance',null,null,'forward');markup=await page();
 assert.equal(D.raw().notice,NOTICE);assert.equal(D.notice(),word(NOTICE));assert.equal(D.notice()===NOTICE,lang==='en','the report\'s fixed sentence reads in the page\'s language, its record as written');
 const said=()=>text(markup),none=word('workbench.page.holdings_none_realized');
 assert.ok(said().includes('+1.78% 1 '+word('workbench.page.holdings_days',{n:1}))&&said().includes(word('workbench.page.holdings_pending'))&&said().includes(word('workbench.page.holdings_proposed')),said().slice(0,600));
 assert.ok(!markup.includes('data-chart-id="realized"'),'one day is a figure, never a chart');
 // Under five days the past replay stands open under its own name, with the sealed report's own metrics.
 const fold=action=>{const tag=[...markup.matchAll(/<button[^>]*>/g)].map(m=>m[0]).find(one=>one.includes('data-action="'+action+'"')&&one.includes('perf-fold'));assert.ok(tag,action);return /aria-expanded="(\w+)"/.exec(tag)[1];};
 assert.equal(fold('portfolio-performance'),'true');assert.ok(said().includes('21.27%')&&!said().includes('79.6%'),'the continued path is never the replay\'s figure');
 assert.ok(!text(c.group.facts().map(one=>String(one.body)).join(' ')).includes('79.6%'),'nor a fact of its day: a strategy\'s measures stand on its page, beside whether it passed');
 assert.equal(fold('portfolio-tab'),'false');markup=await press('portfolio-tab','diagnostics');assert.equal(fold('portfolio-tab'),'true');
 for(const heading of ['Research diagnostics','Linked Risk reports'])assert.ok(said().includes(word(heading)),heading);
 // Four days have no chart yet: each stays in the list, whatever still waits beside them.
 state.outcomes=[1,2,3,4].map(i=>outcome('2026-12-0'+i,'2026-12-0'+(i+1),0.001*i));await D.reload();markup=await page();
 for(const value of ['+0.10%','+0.20%','+0.30%','+0.40%',word('workbench.page.holdings_pending'),word('workbench.page.holdings_proposed')])assert.ok(said().includes(value),value+' in '+said().slice(0,700));
 // From five days on their chart takes that place; a reader's own choice of the replay holds.
 state.outcomes=[1,2,3,4,5].map(i=>outcome('2026-12-0'+i,'2026-12-0'+(i+1),0.001*i));await D.reload();markup=await page();
 assert.ok(markup.includes('data-chart-id="realized"')&&!markup.includes('id="performanceChart"'));assert.equal(fold('portfolio-performance'),'false');
 markup=await press('portfolio-performance','historical');assert.ok(markup.includes('id="performanceChart"'));assert.equal(fold('portfolio-performance'),'true');
 markup=await press('portfolio-performance','forward');assert.equal(fold('portfolio-performance'),'false');
 let table;c.openDialog=(...parts)=>{table=parts.map(String).join(' ');};await press('chart-data','forward');assert.ok(table.includes('0.5')&&text(table).includes('2026-12-06'));
 // No day realized yet says so and draws nothing; a replayed day is the replay's alone.
 state.outcomes=[];await D.reload();markup=await page();assert.ok(said().includes(none)&&!markup.includes('perf-total')&&!markup.includes('data-chart-id="realized"'));
 await D.openPortfolio(BOOK,SESSIONS[0],'performance');markup=await page();assert.ok(!said().includes(none)&&markup.includes('id="performanceChart"'));
}
async function compareAddsASecondBook(lang) {
 const {c,D,q,go,text}=await groupPages(lang);await connect(c);
 const markup=await go('#page=compare');
 assert.deepEqual([q().get('book'),D.subject().task_id],[BOOK,BOOK],'the book in view is the first');
 const choices=[...markup.matchAll(/href="([^"]*compare=[^"]*)"/g)].map(m=>new URLSearchParams(m[1].replaceAll('&amp;','&').slice(1)));
 assert.deepEqual(choices.map(one=>[one.get('page'),one.get('book'),one.get('compare')]),[['compare',BOOK,OTHER]],'with none chosen the choice stands open');
 assert.ok(!markup.includes('data-action="compare-export"'));
 // Nothing runs forward and no book is named: the first of the two is chosen from the saved ones.
 const bare=await groupPages(lang);bare.state.noBook=true;await connect(bare.c);
 const one=text(await bare.go('#page=compare'));assert.ok(one.includes(H('1').slice(0,8))&&one.includes(H('2').slice(0,8)),one.slice(0,300));
}

// Exercise the production open/read path: only a same-book, changed-session Historical request
// may use scope=holdings, and the retained rolling/forward facts require exact saved-result identity.
async function transportAssertions() {
  const requests=[];
  const overlays={rolling_performance:{head_hash:'head-a'},forward_holdings:{status:'forward-a'}};
  const body=(session,resultHash,extra={})=>({subject:{task_id:'book',session,result_hash:resultHash},...extra});
  const queue=[body('2024-08-12','result-a',overlays),body('2024-08-19','result-a'),body('2024-08-26','result-b'),body('2024-08-26','result-b',{rolling_performance:{head_hash:'head-b'}}),body('2024-08-26','result-b',{forward_performance:{available:false}}),body('2024-08-26','result-b',{rolling_performance:{head_hash:'head-historical'}}),body('2024-08-26','result-b'),body('2024-09-02','result-b',{rolling_performance:{head_hash:'head-c'}}),{subject:{task_id:'other-book',session:'2024-10-01',result_hash:'result-b'},rolling_performance:{head_hash:'wrong-task'}},body('2024-10-01','result-b',{rolling_performance:{head_hash:'head-d'}})];
  const transport={
    app:{page:'portfolio',book:null,session:null,compareOther:null},
    document:{body:{dataset:{page:''}},visibilityState:'visible'},
    window:{},
    AbortController,
    fetch:async url=>{requests.push(String(url));const value=queue.shift();return {ok:true,status:200,text:async()=>JSON.stringify(value),headers:{get:()=> 'application/json'}};},
    replaceHash:()=>{},hashParams:()=>new URLSearchParams(),refresh:()=>{},render:()=>{},
    notify:()=>{},Window:{inspectorMode:()=>'',closeInspector:()=>{}},
    Inspect:{reopenFromAddress:()=>{},resetWindow:()=>{},selectObservation:()=>{},},
    LiveResearch:{ready:()=>{}},
    Portfolio:{refreshSessionSurface:()=>{},refreshPerformanceSurface:()=>{}},
    URLSearchParams,console,lanePlace:()=>({x:0,y:0}),
  };
  library.context(transport);
  vm.runInContext(fs.readFileSync(path.join(appDir,'data.js'),'utf8'),transport,{filename:'data.js'});
  await vm.runInContext(`Data.openPortfolio('book','2024-08-12')`,transport);
  assert.equal(new URL(requests[0],'http://local').searchParams.has('scope'),false,'first open is a full owner read');
  await vm.runInContext(`Data.openPortfolio('book','2024-08-19')`,transport);
  assert.equal(new URL(requests[1],'http://local').searchParams.get('scope'),'holdings','same-book changed-session Historical read is scoped');
  assert.equal(vm.runInContext('Data.rollingPerformance().head_hash',transport),'head-a','rolling facts are retained only for the exact same result');
  assert.equal(vm.runInContext('Data.forwardPerformance()',transport),null,'no unrelated forward performance is fabricated from the holdings response');
  await vm.runInContext(`Data.openPortfolio('book','2024-08-26')`,transport);
  assert.equal(new URL(requests[2],'http://local').searchParams.get('scope'),'holdings','a later changed-session Historical read begins scoped');
  assert.equal(new URL(requests[3],'http://local').searchParams.has('scope'),false,'a changed result identity forces a full read');
  assert.equal(vm.runInContext('Data.rollingPerformance().head_hash',transport),'head-b','the full response replaces stale rolling facts after identity changes');
  await vm.runInContext(`Data.openPortfolio('book','2024-08-26','portfolio',null,null,'forward')`,transport);
  assert.equal(new URL(requests[4],'http://local').searchParams.has('scope'),false,'switching to Forward always performs a full read');
  assert.equal(new URL(requests[4],'http://local').searchParams.get('performance'),'latest');
  await vm.runInContext(`Data.openPortfolio('book','2024-08-26','portfolio',null,null,'historical')`,transport);
  assert.equal(new URL(requests[5],'http://local').searchParams.has('scope'),false,'switching back to Historical performs a full read');
  await vm.runInContext(`Data.openPortfolio('book','2024-09-02')`,transport);
  assert.equal(new URL(requests[6],'http://local').searchParams.get('scope'),'holdings','the next Historical session starts scoped');
  assert.equal(new URL(requests[7],'http://local').searchParams.has('scope'),false,'a scoped response for the wrong requested session forces a full read even when task and result hashes match');
  assert.equal(vm.runInContext('Data.subject().session',transport),'2024-09-02','the full fallback supplies the requested session');
  assert.equal(vm.runInContext('Data.rollingPerformance().head_hash',transport),'head-c','the wrong-session response cannot retain or replace the previous overlay');
  await vm.runInContext(`Data.openPortfolio('book','2024-10-01')`,transport);
  assert.equal(new URL(requests[8],'http://local').searchParams.get('scope'),'holdings','the next changed session begins with the scoped read');
  assert.equal(new URL(requests[9],'http://local').searchParams.has('scope'),false,'a scoped response for the wrong task forces a full read despite matching result hash and requested session');
  assert.equal(vm.runInContext('Data.subject().task_id',transport),'book','the full fallback supplies the requested book');
  assert.equal(vm.runInContext('Data.subject().session',transport),'2024-10-01','the full fallback supplies the requested session');
  assert.equal(vm.runInContext('Data.rollingPerformance().head_hash',transport),'head-d','the wrong-task response cannot contribute an overlay');
  console.log('portfolio scoped-read identity assertions passed');
}

// Different Portfolio views of the same task and date have separate open identities and
// wire URLs. A later Forward open may supersede a pending Historical read, but it must not
// join that read or let its answer overwrite the active Forward result.
async function overlappingPerformanceReads() {
  const requests=[], gates=new Map();
  const body=(session,resultHash,extra={})=>({subject:{task_id:'book',session,result_hash:resultHash},...extra});
  const transport={
    app:{page:'portfolio',book:null,session:null,compareOther:null},
    document:{body:{dataset:{page:''}},visibilityState:'visible'},window:{},AbortController,
    fetch:async (url) => {
      const key=String(url);requests.push(key);
      const gate=gates.get(key);
      if(gate)return {ok:true,status:200,text:async()=>JSON.stringify(await gate.promise),headers:{get:()=> 'application/json'}};
      return {ok:true,status:200,text:async()=>JSON.stringify(body('2024-08-12','result-a',{rolling_performance:{head_hash:'head-a'}})),headers:{get:()=> 'application/json'}};
    },
    replaceHash:()=>{},hashParams:()=>new URLSearchParams(),refresh:()=>{},render:()=>{},notify:()=>{},
    Window:{inspectorMode:()=>'',closeInspector:()=>{}},Inspect:{reopenFromAddress:()=>{},resetWindow:()=>{},selectObservation:()=>{}},
    LiveResearch:{ready:()=>{}},Portfolio:{refreshSessionSurface:()=>{},refreshPerformanceSurface:()=>{}},
    URLSearchParams,console,lanePlace:()=>({x:0,y:0}),
  };
  library.context(transport);
  vm.runInContext(fs.readFileSync(path.join(appDir,'data.js'),'utf8'),transport,{filename:'data.js'});
  await vm.runInContext(`Data.openPortfolio('book','2024-08-12')`,transport);
  let releaseHistorical,releaseForward;
  const historicalURL='/api/workbench/portfolio?'+new URLSearchParams({task_id:'book',portfolio_session:'2024-08-19',scope:'holdings'});
  const forwardURL='/api/workbench/portfolio?'+new URLSearchParams({task_id:'book',portfolio_session:'2024-08-19',performance:'latest'});
  gates.set(historicalURL,{promise:new Promise(resolve=>{releaseHistorical=resolve;})});
  gates.set(forwardURL,{promise:new Promise(resolve=>{releaseForward=resolve;})});
  const historical=vm.runInContext(`Data.openPortfolio('book','2024-08-19')`,transport);
  const forward=vm.runInContext(`Data.openPortfolio('book','2024-08-19','portfolio',null,null,'forward')`,transport);
  await Promise.resolve();await Promise.resolve();
  assert.ok(requests.includes(historicalURL),'the Historical read uses its scoped owner URL');
  assert.ok(requests.includes(forwardURL),'the overlapping Forward read uses its distinct full owner URL');
  assert.equal(requests.length,3,'the Forward view does not deduplicate onto the in-flight Historical open');
  releaseHistorical(body('2024-08-19','result-a',{rolling_performance:{head_hash:'late-historical'}}));
  releaseForward(body('2024-08-19','result-a',{rolling_performance:{head_hash:'head-a'},forward_holdings:{status:'forward-current'},forward_performance:{available:true}}));
  await Promise.all([historical,forward]);
  assert.equal(vm.runInContext('Data.performanceMode()',transport),'forward','the later requested view remains active');
  assert.equal(vm.runInContext('Data.subject().session',transport),'2024-08-19');
  assert.equal(vm.runInContext('Data.raw().forward_holdings.status',transport),'forward-current');
  assert.equal(vm.runInContext('Data.rollingPerformance().head_hash',transport),'head-a','the superseded Historical answer cannot overwrite the prior source');
}
// the public chart binding installs the real resize/RAF path. The DOM and event
// ports retain the painted Historical chart while the current reader requests Forward;
// neither the private navigator function nor its data/window inputs are monkeypatched.
function navigatorFixture(source=portfolioSource) {
  const drawnRows=[
    {date:'2024-08-05',value:100,benchmark:100,daily:0,benchmarkDaily:0},
    {date:'2024-08-12',value:101,benchmark:100,daily:1,benchmarkDaily:0},
    {date:'2024-08-19',value:102,benchmark:100,daily:1,benchmarkDaily:0},
  ];
  let currentRows=drawnRows, navMounted=true, plotMounted=true, ticket=0;
  const frames=new Map(), timers=new Map(), resizeListeners=[];
  const node=(dataset={})=>({dataset,style:{},attributes:{},textContent:'',listeners:new Map(),
    classList:{add(){},remove(){}},
    addEventListener(kind,listener){this.listeners.set(kind,listener);},
    setAttribute(key,value){this.attributes[key]=String(value);},
    getBoundingClientRect(){return {left:16,right:916,width:900};},
  });
  const rail=node(), win=node(), startShade=node(), endShade=node(), start=node(), end=node(), readings=node();
  const handles=[node({handle:'start'}),node({handle:'end'})];
  const children=new Map([
    ['[data-rail]',rail],['[data-window]',win],['[data-shade-start]',startShade],
    ['[data-shade-end]',endShade],['[data-window-start]',start],['[data-window-end]',end],['[data-readings]',readings],
  ]);
  const nav=node();
  nav.querySelector=selector=>children.get(selector);
  nav.querySelectorAll=selector=>selector==='[data-handle]'?handles:[];
  const plot=node({chartId:'portfolio',chart:'indexed',width:'1000',left:'36',right:'36',top:'20',bottom:'40',height:'320',min:'90',max:'110'});
  plot.getBoundingClientRect=()=>({left:64,right:864,width:800});
  const tip=node(), cross=node(), marker=node(), wrap=node();
  wrap.querySelector=selector=>({'[data-tooltip]':tip,'[data-cross]':cross,'[data-marker]':marker}[selector]);
  plot.closest=selector=>selector==='[data-chart-wrap]'?wrap:selector==='svg'?{querySelector:()=>cross}:null;
  const range=node({value:'all'}), charts=new Map([['portfolio',{
    rows:drawnRows,window:[1,2],kind:'indexed',lines:[{key:'value',daily:'daily',cls:'series',label:'Study'}],
  }]]);
  const html=(parts,...values)=>parts.reduce((out,part,i)=>out+part+(values[i]??''),'');
  const view={app:{page:'performance',chart:'indexed'},PAGES:{},ACTIONS:{},ON_CHANGE:{},html,t:word=>word,fmt:String,num:String,signed:String,dateRange:(a,b)=>a+b,
    Data:{series:()=>currentRows},CHART_ROWS:charts,fitCharts:()=>0,
    chartX:vm.runInNewContext(`(${fs.readFileSync(path.join(appDir,'components.js'),'utf8').match(/^const chartX = (.*);$/m)[1]})`), // the chart's own geometry
    Inspect:{observation:1,window:n=>[0,Math.max(0,n-1)],
      syncObservation(){},readingsMarkup:(rows,a,b)=>rows.slice(a,b+1).map(row=>row.date).join('|'),
      presetActive:(_key,rows,a,b)=>a===0&&b===rows.length-1,
    },
    $:selector=>selector==='[data-navigator]'?navMounted?nav:null
      :selector==='#performanceChart [data-chart]'||selector==='#performanceChart'?plotMounted?plot:null:null,
    $$:selector=>selector==='[data-chart]'?plotMounted?[plot]:[]
      :selector==='.performance-surface [data-action="chart-range"]'?[range]:[],
    addEventListener:(kind,listener)=>{if(kind==='resize')resizeListeners.push(listener);},
    requestAnimationFrame:callback=>{const id=++ticket;frames.set(id,callback);return id;},
    cancelAnimationFrame:id=>frames.delete(id),
    setTimeout:callback=>{const id=++ticket;timers.set(id,callback);return id;},
    clearTimeout:id=>timers.delete(id),
  };
  library.context(view);
  vm.runInContext(source,view,{filename:'pages-portfolio.js'});
  vm.runInContext('Portfolio.bindCharts()',view);
  const snapshot=()=>JSON.parse(JSON.stringify({start:start.textContent,end:end.textContent,
    handles:handles.map(handle=>handle.attributes),window:win.style,rail:rail.style,
    startShade:startShade.style,endShade:endShade.style,readings:readings.innerHTML,range:range.attributes}));
  return {charts,drawnRows,snapshot,setCurrent:rows=>{currentRows=rows;},
    mount:(withNav,withPlot=withNav)=>{navMounted=withNav;plotMounted=withPlot;},
    queueResize:()=>resizeListeners.forEach(listener=>listener({type:'resize'})),
    flushFrames:()=>{const pending=[...frames.values()];frames.clear();for(const callback of pending)callback();},
  };
}
const navigatorReader=navigatorFixture(), paintedNavigator=navigatorReader.snapshot();
assert.equal(paintedNavigator.start,'2024-08-12');
assert.equal(paintedNavigator.end,'2024-08-19');
assert.equal(paintedNavigator.window.left,'50.000%');
assert.equal(paintedNavigator.window.width,'50.000%');
assert.equal(paintedNavigator.readings,'2024-08-12|2024-08-19');
for(const currentRows of [[],[{date:'2026-10-05',value:200},{date:'2026-10-06',value:201}]]) {
  navigatorReader.setCurrent(currentRows);
  navigatorReader.queueResize();
  assert.doesNotThrow(()=>navigatorReader.flushFrames(),'a pending reader cannot break the mounted chart resize');
  assert.deepEqual(navigatorReader.snapshot(),paintedNavigator,'dates, window, readings and range all keep the painted chart snapshot');
}
const acceptedRows=[{date:'2026-10-01',value:100},{date:'2026-10-02',value:101}];
navigatorReader.charts.set('portfolio',{rows:acceptedRows,window:[0,1]});
navigatorReader.queueResize();navigatorReader.flushFrames();
assert.equal(navigatorReader.snapshot().start,'2026-10-01','the accepted mounted chart supplies the new first date');
assert.equal(navigatorReader.snapshot().end,'2026-10-02');
assert.equal(navigatorReader.snapshot().window.width,'100.000%');
assert.equal(navigatorReader.snapshot().readings,'2026-10-01|2026-10-02');
navigatorReader.charts.set('portfolio',{rows:[acceptedRows[0]],window:[0,0]});
navigatorReader.queueResize();navigatorReader.flushFrames();
assert.equal(navigatorReader.snapshot().start,navigatorReader.snapshot().end,'a single drawn observation is a valid zero-span window');
assert.equal(navigatorReader.snapshot().window.width,'0.000%');
const lastValidNavigator=navigatorReader.snapshot();
for(const invalid of [undefined,{rows:[],window:[0,0]},
  {rows:acceptedRows,window:[-1,1]},{rows:acceptedRows,window:[0,2]},
  {rows:acceptedRows,window:[1,0]},{rows:acceptedRows,window:[0.5,1]},
  {rows:acceptedRows},{rows:[{},acceptedRows[1]],window:[0,1]},
  {rows:[acceptedRows[0],{}],window:[0,1]}]) {
  if(invalid)navigatorReader.charts.set('portfolio',invalid);else navigatorReader.charts.delete('portfolio');
  navigatorReader.queueResize();
  assert.doesNotThrow(()=>navigatorReader.flushFrames(),'an absent or invalid drawn window has no readable navigator dates');
  assert.deepEqual(navigatorReader.snapshot(),lastValidNavigator,'an invalid snapshot cannot partly rewrite the navigator');
}
navigatorReader.charts.set('portfolio',{rows:acceptedRows,window:[0,1]});
navigatorReader.queueResize();navigatorReader.mount(false);
assert.doesNotThrow(()=>navigatorReader.flushFrames(),'a queued resize cannot operate on an unmounted navigator');
assert.deepEqual(navigatorReader.snapshot(),lastValidNavigator);
navigatorReader.mount(true,false);navigatorReader.queueResize();
assert.doesNotThrow(()=>navigatorReader.flushFrames(),'a navigator without its mounted plot cannot borrow a stale chart registration');
assert.deepEqual(navigatorReader.snapshot(),lastValidNavigator);

async function coverageAssertions() {
 const cv={mapping:'100.000%',reviewed_ending_weight:'44.000%',reviewed_absolute_change:'0.000%',selected_issuers:'100.000%'};
 let projection={explanation:'',review_attribution:[],available_actions:[],required_actions:[],issuer_rows:[],issue_cards:[],citations:[],claim_limits:[],reasons:[],rule_ids:[],gaps:[],eligible_versions:[],scope_coverage:{attainable_below_minimum:false,book_positions:2,unmapped_positions:0,minimum_required_weight:'60.000%',whole_book_reviewed_weight:'44.000%'},coverage:{...cv,nothing_filed_ending_weight:'56.000%',unreached_ending_weight:'0.000%',accounted_ending_weight:'100.000%',nothing_filed_window_days:30},task_id:null,task_lifecycle:null,book:{result_hash:H('r'),formation_session:SESSIONS[1],held_count:2},evidence_as_of:'2026-10-02T16:00:00Z',evidence_expires_at:'2026-10-03T16:00:00Z',review_publication_hash:H('p'),review_state:'COMPLETE',disposition:'NO_MATERIAL_OBJECTION',policy_version:'v1',state:'REVIEW_PUBLISHED'};
 const c=makeContext({hash:'#page=evidence&desk=1',realData:true,body:url=>url.startsWith('/api/evidence-cro?')?projection:{}}),review=c.probe.LiveReview;
 c.AbortController=AbortController;await connect(c);await review.open({result_hash:H('r')});
 const render=()=>String(review.page()),text=markup=>markup.replace(/<[^>]*>/g,''),classes=node=>node.attrs.class?.split(' ')||[];
 const word=key=>{c.fixtureKey=key;return vm.runInContext('t(fixtureKey)',c);};
 const under=(node,cls)=>{for(let p=node.parent;p;p=p.parent)if(classes(p).includes(cls))return true;return false;};
 let markup=render(),words=text(markup);
 assert.ok(words.includes(word('at or above the floor')));
 for(const value of [/44(?:\.000)?%/,/56(?:\.000)?%/,/0(?:\.000)?%/,/100(?:\.000)?%/])assert.match(words,value);
 assert.equal(markupNodes(markup).filter(node=>node.tag==='i'&&under(node,'meter-bar')&&under(node,'coverage-meter')).length,1);
 projection={...projection,coverage:cv};await review.refresh();markup=render();words=text(markup);
 assert.ok(words.includes(word('Whole-book coverage accounting was not recorded; the floor comparison is unavailable.')));
 assert.match(words,/44(?:\.000)?%/);assert.match(words,/floor comparison is unavailable/);
 assert.equal(markupNodes(markup).filter(node=>classes(node).includes('coverage-meter')).length,0);
}
(async()=>{
 const finish=library.guard('portfolio layout');
 for(const lang of ['en','zh']){await holdingsAnswerTheDay(lang);await aDayStandsUnderItsOwnDate(lang);await aBookKeepsItsOwnDays(lang);await aFileShowsNoOtherStrategysDay(lang);await performanceSaysHowItDid(lang);await compareAddsASecondBook(lang);}
 await transportAssertions();await overlappingPerformanceReads();await coverageAssertions();finish();
})().catch(error=>{console.error(error);process.exitCode=1;});

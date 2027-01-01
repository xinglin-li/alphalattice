// The library: every work a row of one form whatever its kind, those under way first, what the days on screen came to read after the
// list, the search and the filters asked of the Host, and a work opened on a page of its own. The page's own scripts run over a
// few small works; layout, colour and the clipboard are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass} = require('./workbench_route_context.cjs');
const {words,rowsOf,figuresOf} = require('./workbench_day.cjs');
const {missing,countIn} = require('./page_lists.cjs');

const NOW='2026-12-27T12:00:00.000Z',OLD='2026-12-01T15:00:00+00:00';
const DAY={day:'2026-12-23',book:'book',counts:{held:5,before:4,net:1,opened:2,increased:1,reduced:1,exited:1},net:null,verdict:{word:'review_passed',slots:{},tone:'good'},watched:0,waits:null,unreadable:null};
const idOf=n=>'01a2a9e2-6d83-7e72-8295-'+String(n).padStart(12,'0');
const work=(n,kind,title,more)=>({id:idOf(n),source:'goal',kind,title,asked:`What of ${title}?`,conclusion:`${title} came to something.`,conclusion_in_report:false,outcome:'ACHIEVED',lesson:null,state:'finished',reason:null,reason_code:null,why:null,word:'none',tries:0,passed:0,
  opened_at:OLD,moved_at:NOW,finished_at:NOW,lead:null,strategy:null,session:null,update:null,session_work:null,first_use:false,...more});
const GOING=work(9,'research','Rebound',{state:'running',conclusion:null,outcome:null,finished_at:null});
const FILE=work(8,'backtest','Small volume',{source:'file',conclusion:'better',outcome:null,word:'passed',tries:1,passed:1});
const CUT=work(7,'day','BALANCED_G2_G6_EQUAL_CAPITAL \u00b7 2026-12-24',{source:'day',asked:null,conclusion:null,outcome:null,state:'stopped',why:'The network is off.',reason:'Tell the person',reason_code:'net.off',finished_at:null,strategy:'Trend Rebound',session:'2026-12-24'});
const MANY=work(6,'research','Momentum',{word:'passed',tries:13,passed:2,lead:0.0828}),LEFT=work(5,'factor','Reversal',{state:'dropped',conclusion:null,outcome:null,why:'Too few days.'}),STALE=work(4,'research','Never closed',{state:'open',conclusion:null,outcome:null,finished_at:null,moved_at:OLD});
const HELD=work(3,'day','BALANCED_G2_G6_EQUAL_CAPITAL \u00b7 2026-12-23',{source:'day',asked:null,conclusion:null,outcome:null,strategy:'Trend Rebound',session:'2026-12-23',update:'update-3'}),FIRST=work(1,'day','BALANCED_G2_G6_EQUAL_CAPITAL \u00b7 2026-12-22',{first_use:true,asked:'Take the first use.',strategy:'Trend Rebound',session:'2026-12-22',update:'update-1'});
const BROKE=work(2,'backtest','Read ahead',{source:'file',conclusion:null,outcome:null,state:'stopped',why:'The strategy file has an error.',tries:1});
const ALL=[FILE,CUT,GOING,MANY,LEFT,STALE,HELD,BROKE,FIRST],COUNTS={research:3,backtest:2,factor:1,day:3};
const listing=(entries,more)=>({status:'RECORD',total:entries.length,counts:COUNTS,next:null,entries,...more});
const trial=(key,t,yearly,more)=>({trial:key,label:'momentum',name:key,state:'completed',word_today:t>2.8?'better':'cannot be told from luck',t,mark_today:2.8,from:'2017-12-22',to:'2025-12-18',lead:{yearly,error:yearly/t},deepest_fall:-0.3,todays_members:true,...more});
const DID_NOT_RUN={word:'did not run',word_today:'did not run',t:undefined,mark_today:undefined,lead:undefined,deepest_fall:undefined,failed:{code:'task_control.strategy_failed',what:"line 15: KeyError: 2017",change:'x'}};
const whole=(row,more)=>({...row,status:'RECORD_ENTRY',rests_on:[],not_done:[],found:[],taught:[],next:[],to_test:[],stopped:null,by:null,lists:[],span:null,best:null,process:null,sets:[],tries_list:[],next_requests:{},...more});
/* A try opened, as its own read answers it. */
const BOOKS=({yearly=0.25,last=[0,4.4]}={})=>({days:['2017-12-22','2025-12-18'],came_to:{strategy:last,list:[0,2.1]},ahead:last[1]-2.1,strategy:{yearly_return:yearly,sharpe:1.19,deepest_fall:-0.3},list:{yearly_return:0.16,sharpe:0.86,deepest_fall:-0.36},years:[{year:2025,sessions:250,strategy:0.3,list:0.1}],months:[{month:'2025-12',strategy:0.01,list:0}],basis_points_a_side:5,last_book:{session:'2025-12-18',cash:0,names:[{listing_id:'a',ticker:'AAA',weight:1}]},says:null,said_before:null});

/* How the works stand, and the steps of the goals asked for: what goes on took four, the one left open has too few to show. */
const STOOD={status:'STATES',states:{dropped:1,finished:4,open:1,reading:0,running:1,stopped:2,unreadable:0}};
const walked=asked=>({status:'PROCESS_COUNTS',works:Object.fromEntries(asked.getAll('of').map(id=>[id,id===idOf(6)?{steps:41,lost:2,lost_seconds:54,paused_seconds:36000}:{steps:id===idOf(4)?null:4,lost:0,lost_seconds:0}]))});
/* A Host with these works: what it was asked, and each answer by the start of its path. */
function reader(answers={},hash='#page=requests') {
  const reads=[],own={'/api/workbench/record':listing(ALL),'/api/workbench/history?day=':{status:'DAYS',days:{'update-3':DAY,'update-1':{...DAY,day:'2026-12-22'}}},'/api/experience-research':{tries:[trial(idOf(8),4.6,0.089)]},'/api/workbench/try?':BOOKS(),...answers};
  own['/api/workbench/record?states=']??=STOOD;own['/api/workbench/process?of=']??=walked;
  const c=makeContext({hash,body:async url=>{reads.push(decodeURIComponent(url));const path=Object.keys(own).filter(one=>decodeURIComponent(url).startsWith(one)).sort((a,b)=>b.length-a.length)[0],answer=own[path];if(answer instanceof Error)throw answer;return typeof answer==='function'?answer(new URLSearchParams(url.split('?')[1])):answer||{};}}),p=c.probe;
  c.Date = class RecordDate extends Date {
    constructor(...parts) { super(...(parts.length ? parts : [new.target.now()])); }
    static now() { return Date.parse(NOW); }
  };
  c.setTimeout=fn=>{fn();return 1;};c.clearTimeout=()=>{};
  p.Data.tasks=()=>tasks;p.readRoute();
  const tasks=[],page=()=>String(p.LiveViews.page()),open=async()=>{for(let i=0;i<6;i++){page();await settle();}return page();};
  return {c,p,own,reads,tasks,page,open,in:name=>vm.runInContext(name,c),say:(key,slots)=>vm.runInContext('t',c)('workbench.page.'+key,slots),press:async(action,on)=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);return open();}};
}
const one=n=>'/api/workbench/record?id='+idOf(n),opened=(n,row,answers={},part='')=>reader({[one(n)]:row,...answers},'#page=requests&card='+idOf(n)+(part&&'&part='+part));
const under=markup=>words(markup.split('class="table-body">')[1].split('</section>')[0]);
const rows=markup=>rowsOf(markup,'record'),shown=markup=>[...markup.matchAll(/<tr data-key="([^"]*)"/g)].map(([,id])=>Number(id.slice(-4)));
/* A work's page: the names of its parts in their order, what stands in one of them, its tabs, and what it is at the right. */
const answered=markup=>words((markup.split('class="is-answer">')[1]||'').split('</div>')[0]);
const parts=markup=>[...markup.matchAll(/<section class="panel-section is-own" aria-label="([^"]*)"/g)].map(([,name])=>name),part=(markup,name)=>words(markup.split(`class="panel-section is-own" aria-label="${name}"`)[1].split('class="part-holds">')[1].split('</section>')[0]);
const tabs=markup=>[...markup.matchAll(/role="tab"[^>]*data-action="record-side" data-value="[^:"]*:([^"]*)"[^>]*>([^]*?)<\/button>/g)].map(([,side,face])=>[side,words(face)]),about=markup=>words(markup.split('class="panel-about">')[1].split('</aside>')[0]),titled=markup=>words(markup.split('<h1')[1].replace(/^[^>]*>/,'').split('</header>')[0]);
const ways=markup=>markupNodes(markup).filter(n=>n.tag==='a'&&n.attrs.href);

run('workbench_record',async()=>{
  await check('every work is a row, those under way first: its name after the mark of its kind, in grey the question somebody asked, a day by its day with its strategy, what it came to after the mark of how it ended, its steps and how many were lost, and when it was done and how long it took',async()=>{
    const markup=await reader().open();
    assert.deepEqual(rows(markup).map(row=>row.slice(0,3)),[
      ['Rebound What of Rebound?','Under way','4'],
      ['Small volume','Passed Annual excess +8.9%, 2017\u20132025','\u2013'],
      ['12-24 Daily update Trend Rebound','Stopped The network is off.','\u2013'],
      ['Momentum What of Momentum?','Passed 13 tests, 2 passed, best annual excess +8.3%','41 Wasted steps 2'],
      ['Reversal What of Reversal?','Dropped Too few days.','4'],
      ['Never closed What of Never closed?','Open','\u2013'],
      ['12-23 Daily update Trend Rebound','Passed 2 new, 1 exited, 5 held \u00b7 None on watch','\u2013'],
      ['Read ahead','Run failed The strategy file has an error.','\u2013'],
      ['12-22 Daily update Trend Rebound','Passed 2 new, 1 exited, 5 held \u00b7 None on watch','4'],
    ],'a word of the program or of a refusal stands on no row, nor the idea of a file nobody asked for');
    const asked=[work(9,'factor','Factor test, 21 days',{session_work:true}),work(8,'research','Is it so?',{asked:'Is it so?'})];assert.deepEqual(rows(await reader({'/api/workbench/record':listing(asked)}).open()).map(row=>row[0]),['Factor test, 21 days','Is it so?'],'nor what a session asked by itself, and a question that is the name stands once');
    assert.match(markup,/data-said="part">Annual excess \+8\.9%<\/span><span data-said="part">, 2017\u20132025</,'a figure and the years it is of are two parts');
    assert.deepEqual(rows(markup).map(row=>row.length),Array(9).fill(4));assert.equal(rows(markup)[0][3],'\u2013','what goes on was done at no time');assert.match(rows(markup)[3][3],/^just now \d/,'when, and how long it took');
    const paused=[...markup.matchAll(/data-tip="(Paused[^"]*)" tabindex="0">([^<]*)</g)].map(([,tip,took])=>[tip,took]),worked=Math.round((Date.parse(NOW)-Date.parse(OLD)-36e6)/6e4);
    assert.deepEqual(paused,[['Paused for 10 h 00, not counted',`${Math.floor(worked/60)} h ${String(worked%60).padStart(2,'0')}`]],'the time it was worked on, its pause under the pointer');
    assert.deepEqual(markupNodes(markup).filter(n=>hasClass(n,'is-tile')&&n.attrs['aria-label']).map(n=>n.attrs['aria-label']).slice(0,5),['Research','Backtest','Daily update','Research','Factor test']);
    assert.deepEqual(missing('requests',countIn(markupNodes(markup))),[]);
    const kinds=[...markup.matchAll(/data-action="record-kind" data-value="([^"]*)"[^>]*>([^]*?)<\/button>/g)].map(([,kind,face])=>[kind,words(face).split(' ').at(-1)]);assert.deepEqual(kinds,[['','9'],['research','3'],['backtest','2'],['factor','1'],['day','3']]);
  });
  await check('a finding is said in the record\'s own figures, and only what has none of its own in the words its report closed with',async()=>{
    const all=[work(20,'research','A',{tries:5,lead:-0.065}),work(19,'research','B',{tries:1,passed:1,word:'passed',lead:0.02}),work(18,'research','C',{tries:3,word:'short'}),work(15,'research','F',{tries:4,word:'untold',lead:0.145}),work(17,'factor','D'),work(16,'research','E',{state:'running',tries:2,conclusion:null,finished_at:null})];
    assert.deepEqual(rows(await reader({'/api/workbench/record':listing(all)}).open()).map(row=>row[1]),['Under way 2 tests, none passed','Not assessed 5 tests, none passed, best annual excess \u22126.5%','Passed 1 test, 1 passed, annual excess +2.0%','Insufficient sample 3 tests','Undetermined 4 tests, best annual excess +14.5%','Answered D came to something.']);
  });
  await check('one quiet line beside the filters says how the works ended, how many tests they made, and what was lost where every goal is on screen',async()=>{
    const quiet=markup=>/<p class="table-said">([^]*?)<\/p>/.exec(markup)?.[1]||'',tried={'/api/workbench/researches':{researches:[{goal_id:idOf(6),tried:13,passed_today:2,strategy_tests:9,strategy_tests_passed_today:1},{goal_id:null,tried:2,passed_today:1,strategy_tests:2,strategy_tests_passed_today:1}]}},r=reader(tried),markup=await r.open();
    assert.equal(quiet(markup),'Finished 4 \u00b7 Under way 1 \u00b7 Open 1 \u00b7 Stopped 2 \u00b7 Dropped 1 \u00b7 11 tests, 2 passed \u00b7 Wasted steps 2 (54 s)');assert.ok(!markup.includes('page-strip'),'no tiles stand over the rows');
    assert.ok(quiet(await r.press('record-kind','day')).endsWith('11 tests, 2 passed'),'a part of the works says nothing of what they all lost');
    assert.equal(quiet(await reader({...tried,'/api/workbench/record?states=':{status:'refused'}}).open()),'','without the record there is no line');
  });
  await check('no two rows bear one name: where they would, each says in grey when it was begun',async()=>{
    const twice=[work(30,'factor','Factor test, 21 days'),work(29,'factor','Factor test, 21 days',{opened_at:'2026-12-02T15:00:00+00:00'}),work(28,'day','x',{strategy:'Trend Rebound',session:'2026-12-23'}),work(27,'day','x',{strategy:'Trend Rebound',session:'2026-12-23',opened_at:'2026-12-03T15:00:00+00:00'}),work(26,'day','x',{strategy:'Momentum',session:'2026-12-23'})];
    const names=rows(await reader({'/api/workbench/record':listing(twice)}).open()).map(row=>row[0]);assert.equal(new Set(names).size,5,names.join(' | '));
    assert.match(names[0],/^Factor test, 21 days 2026-12-01 /);assert.match(names[3],/^12-23 Daily update Trend Rebound \u00b7 2026-12-03 /);assert.equal(names[4],'12-23 Daily update Momentum');
  });
  await check('where its room ends an answer lets its last part go, and somebody\'s own words end after a whole sentence, else after a whole word',async()=>{
    const line='Next 21 trading days: 0 of 53 factors passed; Momentum (1 year): failed, t \u22120.47.',all=[work(20,'factor','A',{conclusion:[line,'Next trading day: 0 of 53 factors passed; Momentum (1 year): failed, t 2.29.'].join(' ')}),work(19,'research','B',{conclusion:Array(60).fill('winners').join(' ')}),work(18,'factor','C',{conclusion:line,word:'failed'})];
    const r=reader({'/api/workbench/record':listing(all)}),[a,b,c]=rows(await r.open()).map(row=>row[1]);assert.deepEqual([a,b,c],['Answered '+all[0].conclusion,'Answered '+all[1].conclusion,'Failed '+line],'the list draws them whole, and a factor test begins with its verdict');
    const until=(text,parts,free,fits)=>{const tries=r.in('DataTable').shorter(text,parts,free);let said,ok;for(;;){const {value,done}=tries.next(ok);if(done)return [...said];said=value;ok=fits(...value);}};
    assert.deepEqual(until('8 tests',2,false,()=>true),[2,'8 tests']);assert.deepEqual(until('8 tests',3,false,n=>n<3),[2,'8 tests']);assert.deepEqual(until('8 tests',2,false,()=>false),[1,'8 tests'],'a figure is never cut');
    const room=most=>(n,text)=>text.length<=most;assert.deepEqual(until(all[0].conclusion,1,true,room(130)),[1,line],'a whole sentence needs no points');
    for(const most of [40,77,130]){const [,text]=until(all[1].conclusion,1,true,room(most));assert.match(text,/^(winners )+\u2026$/);assert.ok(text.length<=most&&text.length+'winners '.length>most,'as many words as fit '+most);}
    vm.runInContext("I18N.set('zh-CN');",r.c);assert.deepEqual(until('\u516b\u4e2a\u7248\u672c\u5747\u672a\u901a\u8fc7\uff0c\u4e0d\u80fd\u8ba4\u5b9a\u66f4\u597d\u3002',1,true,room(10)),[1,'\u516b\u4e2a\u7248\u672c\u5747\u672a\u901a\u8fc7\u2026'],'no comma is left before the cut');
  });
  await check('at the head stand the person\'s directions in their own words with the day, the newest first and five before the rest; with none there is no such part, and one kept or taken back is shown at once',async()=>{
    const said=(n,words)=>({id:idOf(n),said:words,said_at:`2026-12-${n}T15:00:00+00:00`,goal_id:null,taken_back_at:null}),held={status:'DIRECTIONS',directions:[said(25,'Look at <b>small</b> companies.'),said(24,'\u5c11\u78b0\u6ce2\u52a8\u5927\u7684')],taken_back:[said(20,'Only technology.')]},r=reader({'/api/tools/directions':held}),markup=await r.open(),name='Research directions';
    assert.equal(part(markup,name),'Look at &lt;b&gt;small&lt;/b&gt; companies. \u00b7 Dec 25 \u5c11\u78b0\u6ce2\u52a8\u5927\u7684 \u00b7 Dec 24');assert.ok(markup.indexOf(name)<markup.indexOf('table-controls'));
    assert.ok(!markup.includes('Only technology.'));assert.deepEqual(parts(await reader().open()),[]);
    assert.equal(part(await reader({'/api/tools/directions':held,'/api/workbench/record':listing([])}).open(),name).split(' ')[0],'Look','also before any work is done');
    held.directions=Array.from({length:8},(_,i)=>said(25-i,`Wish ${i}.`));r.in('LiveActivity').retained=()=>[{items:[{ordinal:7,payload:{operation:'DIRECTION_KEEP'}}]}];
    const later=await r.open();assert.ok(part(later,name).startsWith('Wish 0.'));assert.equal(later.split('<details')[0].match(/Wish \d/g).length,5);
  });
  await check('the steps of the goals on screen are asked for ten at a time, and a list without a goal has no column for them',async()=>{
    const goals=Array.from({length:14},(_,i)=>work(60-i,'research','R'+i)),r=reader({'/api/workbench/record':listing(goals)});await r.open();
    assert.deepEqual(r.reads.filter(url=>url.startsWith('/api/workbench/process?')).map(url=>new URLSearchParams(url.split('?')[1]).getAll('of').length),[10,4]);
    assert.deepEqual(rows(await reader({'/api/workbench/record':listing([FILE,CUT])}).open()).map(row=>row.length),[3,3]);
  });
  await check('what a day came to is read after the list, for the days on screen alone and each once, ten at a time',async()=>{
    const days=Array.from({length:24},(_,i)=>work(100-i,'day','D',{source:'day',strategy:'Trend Rebound',session:'2026-12-23',update:'u'+Math.min(i,22)})),said=[];let come;const held=new Promise(done=>{come=done;});
    const r=reader({'/api/workbench/record':listing(days),'/api/workbench/history?day=':async asked=>{const all=asked.getAll('day');said.push(all.length);await held;return {days:Object.fromEntries(all.map(one=>[one,DAY]))};}});
    const first=await r.open();assert.equal(rows(first).length,24);assert.ok(rows(first).every(row=>row[1]===''),'the list stands before any day is read');assert.deepEqual(said,[10]);
    come();const markup=await r.open();assert.deepEqual(said,[10,10,3]);assert.ok(rows(markup).every(row=>row[1]==='Passed 2 new, 1 exited, 5 held \u00b7 None on watch'));
  });
  await check('a day says what it changed, what it came to once settled, and how its review came out',async()=>{
    const c=(more)=>({...DAY,counts:{held:5,before:5,net:0,opened:0,increased:0,reduced:0,exited:0,...more}}),told={a:{...DAY,net:0.012,watched:2},b:{...c({increased:3,reduced:2}),waits:'COMMITTEE_OPEN',verdict:null},c:{...c({}),verdict:null},d:{...DAY,counts:{...DAY.counts,before:null},net:-0.003,verdict:{word:'review_failed',slots:{},tone:'bad'}},e:{...DAY,counts:null,verdict:null,unreadable:'store.torn'}};
    const r=reader({'/api/workbench/record':listing(Object.keys(told).map((key,i)=>work(20-i,'day','D',{source:'day',update:key}))),'/api/workbench/history?day=':{days:told}});
    const list=await r.open();assert.deepEqual([...list.matchAll(/<span data-said="part">(.*?)<\/span>/g)].slice(0,5).map(([,one])=>words(one)),['2 new',', 1 exited',', 5 held','\u00b7 Return +1.20%','\u00b7 2 on watch'],'each count is a part, which can leave by itself');
    assert.deepEqual(rows(list).map(row=>row[1]),['Passed 2 new, 1 exited, 5 held \u00b7 Return +1.20% \u00b7 2 on watch','Open 3 increased, 2 reduced, 5 held \u00b7 Review incomplete','Undetermined No change, 5 held \u00b7 Not reviewed','Failed 5 initial holdings \u00b7 Return \u22120.30% \u00b7 None on watch','Cannot be read']);
  });
  await check('the Host looks for a kind, a state and words, once a word is written, and says when nothing is found',async()=>{
    const r=reader({'/api/workbench/record?kind=day':listing([CUT,HELD]),'/api/workbench/record?kind=day&words=net':listing([]),'/api/workbench/record?state=open':listing([STALE])});await r.open();
    assert.deepEqual(shown(await r.press('record-state','open')),[4]);await r.press('record-state','');assert.deepEqual(shown(await r.press('record-kind','day')),[7,3]);
    r.p.DataTable.look('record',' net ');const none=await r.open();assert.ok(r.reads.includes('/api/workbench/record?kind=day&words=net'),r.reads.join());
    assert.deepEqual(shown(none),[]);assert.equal(under(none),r.say('table_not_found'));assert.ok(none.includes('data-table-look="record"'),'the field stays');
    r.own['/api/workbench/record?kind=factor&words=net']=Error('fixture.unreadable: Not read.');const lost=await r.press('record-kind','factor');
    assert.deepEqual(shown(lost),[],'never the rows of what was asked before');assert.match(under(lost),/^Research log unavailable.*Try again$/);
  });
  await check('the works of one day, from a bar of the first page, are asked for by the reader\'s own days, counted as that day\'s, and let go with a press',async()=>{
    const r=reader({'/api/workbench/record?day=2026-12-23':listing([HELD],{counts:{research:0,backtest:0,factor:0,day:1}})},'#page=requests&day=2026-12-23'),markup=await r.open(),zone=Intl.DateTimeFormat().resolvedOptions().timeZone;
    const asked=r.reads.filter(url=>url.startsWith('/api/workbench/record?')&&!url.endsWith('?states=1'));assert.ok(asked.length&&asked.every(url=>new URLSearchParams(url.split('?')[1]).get('tz')===zone),asked.join());
    assert.deepEqual(shown(markup),[3]);const free=/data-action="record-day" data-value=""[^>]*>([^]*?)<\/button>/.exec(markup);assert.equal(words(free[1]),'Dec 23');
    const all=await r.press('record-day','');assert.equal(shown(all).length,9);assert.equal(q(r.c).get('day'),null);assert.ok(!all.includes('data-action="record-day"'));
    r.c.setRoute('#page=overview');r.p.PRODUCT_ACTIONS['record-day']('2026-12-22');assert.deepEqual([q(r.c).get('page'),q(r.c).get('day')],['requests','2026-12-22']);
    assert.equal(shown(await reader({},'#page=requests&day=yesterday').open()).length,9,'what is no day is not asked for');
  });
  await check('a page turned to is asked for by the cursor before it, and holds its rows alone',async()=>{
    const entry=n=>work(n,'research','R'+n),first=listing(Array.from({length:50},(_,i)=>entry(120-i)),{total:70,next:'71:71'}),second=listing(Array.from({length:20},(_,i)=>entry(70-i)),{total:70});
    const r=reader({'/api/workbench/record':first,'/api/workbench/record?cursor=71:71':second});assert.equal(shown(await r.open()).length,50);
    assert.ok(!r.reads.some(url=>url.includes('cursor')));r.p.DataTable.turn('record:1');const markup=await r.open();
    assert.deepEqual([shown(markup)[0],shown(markup).length],[70,20]);assert.ok(words(markup).includes('20 of 70 entries')&&words(markup).includes('Page 2 of 2'));
  });
  await check('a finished day opens its own report while any other work opens a page of its own, and a row says no id',async()=>{
    const markup=await reader().open(),open=markupNodes(markup).filter(n=>hasClass(n,'table-open')).map(n=>new URLSearchParams(n.attrs.href.slice(1)));assert.ok(!words(markup).includes(idOf(8).slice(-8)));
    assert.deepEqual(open.map(way=>way.get('forward_update')||way.get('card')),[9,8,7,6,5,4].map(idOf).concat('update-3',idOf(2),'update-1'));
  });
  await check('a research on its page: what came of it in one sentence, its best try in figures, why each try was left, what comes next, and at the right what it is with its id whole',async()=>{
    const files=['one','two','three'].map(key=>({trial:key,name:key,word:'none',value:'v',left:{one:'Its t of 1.10 is under the bar of 2.80.',two:null,three:'Run failed: KeyError'}[key]}));
    const body={tries_list:files,best:'two',found:['Volume helps.'],not_done:['Not on later days.'],next:['Wait three months.'],to_test:[{idea:'Weigh by volatility',stated_at:NOW}],by:{host:'codex',model:null},lists:['x'],span:{from:'2017-12-22',to:'2025-12-18'},rests_on:[{kind:'try',name:'one',trial:'one',value:'v'},{kind:'filing',name:'Apple',value:'10-K 2026-10-30',address:'https://www.sec.gov/a'}]};
    const r=opened(6,whole(MANY,body),{['/api/experience-research?goal_id='+idOf(6)]:{goal_id:idOf(6),files_tried_in_all:15,to_test:[],tries:[trial('one',1.1,0.05),trial('two',2.95,0.083),trial('three',null,null,DID_NOT_RUN),trial('other',9,0.9)]},'/api/workbench/try?trial=two':BOOKS()}),markup=await r.open();
    assert.match(titled(markup),/^Momentum Passed /,'how it ended, how long it took and when');assert.doesNotMatch(titled(markup), /00000006/);assert.deepEqual(figuresOf(markup).map(row=>row.slice(0,2)),[['Annual excess','+8.3%'],['t value','2.95'],['Sharpe','1.19'],['Max drawdown','\u221230.0%']]);
    assert.deepEqual(parts(markup),['Best test','Conclusion','Tested','Findings','Next','Limits','Evidence']);assert.equal(answered(markup),'13 tests, 2 passed, best annual excess +8.3% '+MANY.asked,'and what was asked in grey under it');assert.ok(!markup.includes('panel-fold'),'on a page nothing folds');
    assert.equal(part(markup,'Conclusion'),MANY.conclusion,'the question stands once');assert.equal(words(markup.split('class="part-said">')[1].split('</header>')[0]),'two Passed');assert.ok(part(markup,'Best test').includes(' +230.0% '+r.say('strategies_ahead')+' \u00b7 2017\u20132025 '),part(markup,'Best test'));
    assert.deepEqual(rowsOf(markup,'record-left').map(row=>row.slice(0,3)),[['one','Failed',files[0].left],['two','Passed',r.say('record_is_best')],['three','Run failed',r.say('tries_failed_line')]],'in the order they were made; what an agent reads of a file that stopped is not said');
    assert.ok(!words(markup).includes('KeyError')&&!words(markup).includes('other'));assert.ok(part(markup,'Next').includes('Wait three months.')&&part(markup,'Next').endsWith('Weigh by volatility'));
    assert.ok(about(markup).includes('ID Copy the reference')&&about(markup).includes('Run by Codex Tests 13 Passed 2'),about(markup));assert.ok(markupNodes(markup).some(n=>n.attrs['data-action']==='copy-text'&&n.attrs['data-value']===idOf(6)));assert.ok(ways(markup).some(n=>n.attrs.href==='https://www.sec.gov/a'));
    assert.ok(words(markup).includes('Not recorded: Lessons'),'what nobody wrote is named on one line');
  });
  await check('what missed says by how much, as its two figures on the page stand apart, below nothing too, and a near miss is never none',async()=>{
    for(const [best,said] of [[1.9,'best t value 0.90 below the threshold'],[-1.36,'best t value 4.16 below the threshold'],[2.799,'best t value &lt;0.01 below the threshold']]) {
      const list=['one','two'].map(key=>({trial:key,name:key,word:'none',left:null})),files={['/api/experience-research?goal_id='+idOf(6)]:{goal_id:idOf(6),files_tried_in_all:2,to_test:[],tries:[trial('one',best-1,0.05),trial('two',best,0.083)]}};
      const markup=await opened(6,whole({...MANY,tries:2,passed:0,word:'failed'},{tries_list:list,best:'two'}),files).open();assert.ok(answered(markup).startsWith('2 tests, none passed, '+said+' '),answered(markup));
      assert.ok(!/Annual excess<[^]{0,80}?is-(up|down)/.test(markup),'and what did not pass has no colour of a gain');
    }
  });
  await check('a work says of each direction it was handed that it followed it, or not and why',async()=>{
    const row=whole(MANY,{directions:[{id:'a',said:'Look at small companies.',followed:false,why:'The list holds none.'},{id:'b',said:'\u5c11\u78b0\u6ce2\u52a8\u5927\u7684',followed:true,why:null}]}),markup=await opened(6,row).open();
    assert.equal(part(markup,'Research directions'),'Look at small companies. \u00b7 Not followed: The list holds none. \u5c11\u78b0\u6ce2\u52a8\u5927\u7684 \u00b7 Followed');
    assert.ok(!parts(await opened(6,whole(MANY)).open()).includes('Research directions'));
  });
  await check('a tab stands only where it has something in it, with how many: the steps that were kept and the tries of a work with several, which lead to their own page',async()=>{
    const list=['one','two'].map(key=>({trial:key,name:key,word:'none',left:null})),files={['/api/experience-research?goal_id='+idOf(6)]:{goal_id:idOf(6),files_tried_in_all:15,to_test:[],tries:[trial('one',1.1,0.05),trial('two',2.95,0.083)]}},row=whole(MANY,{tries:2,passed:1,tries_list:list,best:'two'});
    assert.deepEqual(tabs(await opened(6,row,files).open()),[['','Report'],['tries','Tests 2']],'without steps there is no tab for them');assert.deepEqual(tabs(await opened(5,whole(LEFT)).open()),[]);
    const steps=opened(6,{...row,process:41},files,'steps');vm.runInContext('LiveSteps.page=x=>html`<p>steps of ${x.id}</p>`',steps.c);const walked=await steps.open();
    assert.deepEqual(tabs(walked),[['','Report'],['steps','Steps 41'],['tries','Tests 2']]);assert.ok(walked.includes('<p>steps of '+idOf(6)+'</p>')&&!walked.includes('panel-section'));
    const tried=await opened(6,row,files,'tries').open(),spots=markupNodes(tried).filter(n=>hasClass(n,'plot-spot')&&n.tag==='button').map(n=>n.attrs['data-value']);
    assert.deepEqual(parts(tried),['t value of each test, in order','Result of each test']);assert.ok(!tried.includes('panel-about'),'what it is stands beside its report alone');assert.deepEqual(new Set(spots),new Set(['one','two'].map(key=>idOf(6)+':'+key)));assert.deepEqual(rowsOf(tried,'record-tries').map(cells=>cells.slice(0,3)),[['two','Passed','+8.3%'],['one','Failed','+5.0%']],'the strongest first');
    assert.ok(ways(tried).some(n=>{const at=new URLSearchParams(n.attrs.href.slice(1));return at.get('page')==='portfolio-studies'&&at.get('goal')===idOf(6);}));
  });
  await check('a file tried for no goal is its try\'s own page, never in the words its agent was given; one that did not run says why and what to say',async()=>{
    const markup=await opened(8,whole(FILE,{tries_list:[{trial:idOf(8),name:'x',word:'passed',left:null}]})).open();assert.deepEqual(parts(markup),['Metrics','Return','By year','Put it to work','Final holdings']);assert.deepEqual(figuresOf(markup)[0].slice(0,2),['Annual excess','+8.9%']);
    assert.ok(!words(markup).includes('better')&&about(markup).includes('Trading rules')&&about(markup).includes('ID Copy the reference'),about(markup));assert.equal(markupNodes(markup).filter(n=>n.attrs['data-action']==='copy-text'&&n.attrs['data-value']===idOf(8)).length,1,'one control copies the exact id');
    const r=opened(2,whole(BROKE,{tries_list:[{trial:idOf(2),name:'x',word:'none',left:null}]}),{'/api/experience-research':{tries:[trial(idOf(2),null,null,{...DID_NOT_RUN,idea:'Hold fewer'})],to_test:[]}}),broke=await r.open();
    assert.deepEqual(parts(broke),['Why it did not run','Rationale','Next step']);assert.equal(part(broke,'Why it did not run'),r.say('tries_failed_line'));assert.ok(!words(broke).includes('KeyError'));
  });
  await check('a model tried for no goal says how it ranked what followed, and waits for no book',async()=>{
    const {lead,t,mark_today,deepest_fall,...own}=trial(idOf(8),1.2,0.01,{kind:'model',measure:{metric:'ic_mean',value:0.0123,t:1.2,mark_today:2.8}});
    const answers={'/api/experience-research':{tries:[own],to_test:[]}},listed=await reader(answers).open(),r=opened(8,whole(FILE,{tries_list:[{trial:idOf(8),name:'x',word:'failed',left:null}]}),answers),markup=await r.open();
    assert.match(words(listed),/Passed [^.]*\b0\.012\b[^.]*\b2017\u20132025\b/);assert.deepEqual(figuresOf(markup).map(([name,value])=>[name,value]),[['IC','0.012'],['t value','1.20']]);assert.ok(!markup.includes('aria-busy'));
    assert.ok(!markup.includes('card-held'),'what stands beside its word comes when it comes');
  });
  await check('a factor test stands on its factors by strength, each leading to its own',async()=>{
    const factor=(name,t)=>({factor:name,t,state:'failed',alike:[],ic:0.01,spread:0.001,better:'high',asked:true}),test={study:'t1',tested:53,needed:3.71,passed:0,horizon:1,from:'2019-12-23',to:'2024-12-18',factors:[factor('mom_252_21',2.1),factor('rev_5',0.4)]};
    const markup=await opened(5,whole({...LEFT,state:'finished'},{rests_on:[{kind:'study',name:'53 factors',value:null,method:'factor.screening-development',task_id:'t1'}]}),{'/api/workbench/factors?study=t1':{studies:[{study:'t1',horizon:1}],test}}).open();
    const spots=markupNodes(markup).filter(n=>hasClass(n,'plot-spot')&&n.tag==='button');assert.deepEqual(new Set(spots.map(n=>n.attrs['data-action']+' '+n.attrs['data-value'])),new Set(['factors-open t1:mom_252_21','factors-open t1:rev_5']));
    assert.equal(figuresOf(markup)[0][1],'53');
  });
  await check('a finished day asked for by its id says what it changed and has the way to its own report',async()=>{
    const markup=await opened(1,whole(FIRST,{conclusion:'PROCEED_WITH_NOTES'})).open();assert.match(titled(markup),/^12-22 Daily update None on watch /);assert.ok(about(markup).includes('Strategy Trend Rebound'),about(markup));assert.match(part(markup,'Conclusion'),/^Take the first use\. 2 new, 1 exited, 5 held /);assert.ok(!words(markup).includes('PROCEED'));
    assert.deepEqual(ways(markup.split('class="part-holds">')[1]).map(n=>new URLSearchParams(n.attrs.href.slice(1)).get('forward_update')).filter(Boolean),['update-1']);
  });
  await check('a stopped day says where and why, what to say to have it gone on with, and the last that came through, whose positions hold',async()=>{
    const r=opened(7,whole(CUT,{stopped:{where:'Working out the positions',step:'x',code:'net.off',why:'The network is off.',go_on:'',request:{}}}),{'/api/workbench/record?kind=day&state=finished':listing([HELD,FIRST])}),markup=await r.open();
    assert.deepEqual(parts(markup),['Reason for stopping','Next step','Last completed update']);assert.equal(part(markup,'Reason for stopping'),r.say('record_halted',{step:'Working out the positions'})+' '+CUT.why);
    const onward=r.say('record_ask_on',{name:'Trend Rebound',day:'Dec 24',id:'00000007'});assert.deepEqual(markupNodes(markup).filter(n=>n.attrs['data-action']==='copy-text').map(n=>n.attrs['data-value']),[onward,idOf(7)],'the continuation and the whole reference each have a copy control');
    assert.equal(part(markup,'Last completed update'),'2026-12-23 \u00b7 2 new, 1 exited, 5 held None on watch');assert.ok(!words(markup).includes(CUT.reason_code)&&!words(markup).includes(CUT.reason));
  });
  await check('one left open claims no end and no fault and says what to say to go on; one dropped says why; what a session set for itself says what it taught',async()=>{
    const r=opened(4,whole(STALE,{stopped:{where:null,step:null,code:null,why:null,go_on:'',request:{}}})),open=await r.open();assert.match(titled(open),/^Never closed Open /);
    assert.deepEqual(parts(open),['Question','Progress','Next step']);assert.ok(part(open,'Next step').includes(r.say('record_ask_on',{name:'Never closed',day:'Dec 1',id:'00000004'})));assert.ok(!words(open).includes('under way'));
    const left=await opened(5,whole(LEFT)).open();assert.deepEqual(parts(left),['Question','Reason abandoned','Next step']);assert.equal(part(left,'Reason abandoned'),'Too few days.');
    const did=work(2,'factor','Factor test',{session_work:true,lesson:'A wait that reaches its cap can be continued.',asked:'Reversal (1 month), next 21 trading days',conclusion:'0 of 53 factors passed; Reversal (1 month): failed, t 0.84.',outcome:null}),own=opened(2,whole(did,{taught:[{line:'A wait that reaches its cap can be continued.',saved_at:NOW}]})),markup=await own.open();
    assert.ok(words(markup).includes('reaches its cap'));assert.ok(titled(markup).startsWith('Factor test Finished '),titled(markup));assert.equal(part(markup,'Conclusion'),did.asked+' '+did.conclusion,'what it was asked and what came, as the Host says them');
    assert.deepEqual(rows(await reader({'/api/workbench/record':listing([did])}).open())[0].slice(0,2),['Factor test','Finished '+did.conclusion]);
    const versions=work(6,'research','Winners go on',{session_work:true,tries:3,passed:0,word:'failed',lead:.012,lesson:'Count the tries.',asked:'Winners go on. They did before.',conclusion:'0 of 3 versions passed; best, twenty: 1.2 points a year ahead, needed 5.0.',outcome:null}),shown=await opened(6,whole(versions,{taught:[{line:'Count the tries.',saved_at:NOW}]})).open();
    assert.equal(answered(shown),'3 tests, none passed '+versions.asked,'the idea it tried is what was asked');assert.equal(part(shown,'Conclusion'),versions.conclusion);assert.ok(!parts(shown).includes('Idea'));assert.ok(words(shown).includes('Count the tries.'));
    assert.ok(!parts(shown).includes('Question'),'no sentence, no question');
    const said=await opened(6,whole(versions,{sentence:'Do the past winners go on?'})).open();
    assert.deepEqual([answered(said),part(said,'Idea')],['3 tests, none passed Do the past winners go on?',versions.asked],'the person asked, and the agent had an idea');assert.ok(titled(said).startsWith('Winners go on '));
  });
  await check('beside a name stands the verdict, of one test or of many',async()=>{
    for(const [tries,passed,word,said,mark] of [[13,2,'passed','Passed','is-passed'],[8,0,'failed','Failed','is-failed'],[3,0,'short','Insufficient sample','is-short'],[1,0,'failed','Failed','is-failed'],[1,0,'untold','Undetermined','is-untold'],[1,1,'passed','Passed','is-passed']]){
      const markup=await opened(6,whole({...MANY,tries,passed,word})).open();assert.ok(titled(markup).startsWith('Momentum '+said+' '),titled(markup));
      assert.ok(markupNodes(markup).some(n=>hasClass(n,'state-mark')&&hasClass(n,mark)),said);
    }
  });
  await check('the list is read once, in the reader\u2019s language, and again when a Task or a goal moves',async()=>{
    const r=reader(),lists=()=>r.reads.filter(url=>url==='/api/workbench/record').length;await r.open();await r.open();assert.equal(lists(),1);
    const days=()=>r.reads.filter(url=>url.includes('?day=')).length;
    r.tasks.push({task_id:'t',lifecycle:'RUNNING',task_kind:'strategy_judge'});await r.open();assert.deepEqual([lists(),days()],[2,1],'a try changes no day');
    r.tasks.push({task_id:'u',lifecycle:'SUCCEEDED',task_kind:'evidence_cro_review'});await r.open();assert.deepEqual([lists(),days()],[3,2]);
    r.p.LiveActivity.retained=()=>[{items:[{ordinal:7,payload:{operation:'GOAL_SUBMIT'}}]}];r.in('LiveRecord').observe();await settle();assert.equal(lists(),4,'and with no visit between');
    vm.runInContext("I18N.set('zh-CN');",r.c);const markup=await r.open();assert.equal(lists(),5,'why a work stopped is said by the Host');assert.deepEqual(rows(markup)[6].slice(0,2),['12-23 \u6bcf\u65e5\u66f4\u65b0 Trend Rebound','\u901a\u8fc7 \u65b0\u589e 2 \u53ea\uff0c\u9000\u51fa 1 \u53ea\uff0c\u5171 5 \u53ea \u00b7 \u65e0\u9700\u5173\u6ce8']);
  });
  await check('an opened work is read again with whatever the activity feed holds of it, a Task or none, and with nothing of another\u2019s',async()=>{
    const r=opened(6,whole(MANY),{},'steps'),reads=()=>r.reads.filter(url=>url===one(6)||url.startsWith('/api/workbench/process?goal_id=')).length,feed=(...groups)=>{r.p.LiveActivity.retained=()=>groups;r.in('LiveRecord').observe();return settle();};
    await r.open();const first=reads();await feed();assert.equal(reads(),first);
    const judged=(ordinal,goal_id)=>({ordinal,payload:{operation:'STRATEGY_JUDGE',phase:'RETURNED',subject:{goal_id}}});
    await feed({items:[judged(7,idOf(5))]});assert.equal(reads(),first,'another work');
    await feed({items:[judged(8,idOf(6))]});const second=reads();assert.ok(second>first,'a kept result, read with no Task');await feed({items:[judged(8,idOf(6))]});assert.equal(reads(),second,'once');
    await feed({task_id:'t',items:[judged(8,idOf(6)),{ordinal:9,task_id:'t',payload:{task_class:'strategy_judge'}}]});assert.ok(reads()>second,'and its Task\u2019s own stages');
  });
  await check('an opened work under way is read again when it has been quiet for as long as the Host waits, once, and a finished one never for that',async()=>{
    for(const [state,again] of [['running',true],['finished',false]]) { const came=work(6,'factor','Reversal',{state,moved_at:NOW,...(state==='running'?{finished_at:null}:{})}),r=opened(6,whole(came),{},'steps'),reads=()=>r.reads.filter(url=>url===one(6)||url.startsWith('/api/workbench/process?goal_id=')).length;
      const at=async minutes=>{vm.runInContext(`Date.now=()=>${Date.parse(NOW)+minutes*6e4};`,r.c);r.in('LiveRecord').observe();await settle();};
      await at(1);await r.open();await at(14);const first=reads();await at(14.9);assert.equal(reads(),first,state);await at(15.1);assert.equal(reads()>first,again,state+' past its quiet deadline');const after=reads();await at(15.2);await at(29);assert.equal(reads(),after,'once'); }
  });
  await check('with nothing done the page says what will stand there and what to say, and one not read is asked again',async()=>{
    const empty=await reader({'/api/workbench/record':listing([])}).open();assert.ok(markupNodes(empty).some(n=>n.attrs['data-action']==='copy-text'));assert.ok(!empty.includes('data-table="record"'));
    const r=reader({'/api/workbench/record':Error('fixture.unreadable: Not read.')});assert.ok(words(await r.open()).includes('Try again'));
    r.own['/api/workbench/record']=listing(ALL);assert.equal(shown(await r.press('researches-again')).length,9);
  });
  await check('the search names a work as its list does, and opens it the same way',async()=>{
    const r=reader();await r.open();const went=[];r.c.navigate=(page,extra)=>went.push([page,extra.card||extra.forward_update]);
    const found=[MANY,HELD,FIRST].map(x=>r.in('LiveRecord').sought(x));found.forEach(x=>x.run());
    assert.deepEqual(found.map(x=>x.words),['Momentum','12-23 Daily update','12-22 Daily update']);assert.deepEqual(found.map(x=>x.sub),[MANY.asked,'Trend Rebound','Trend Rebound']);
    assert.deepEqual(went.map(x=>[...x]),[['requests',idOf(6)],['overview','update-3'],['overview','update-1']],'a finished day opens its own report');
  });
  await check('the saved records keep their address',async()=>{const r=reader({},'#page=history');assert.ok(!r.page().includes('data-table="record"'));assert.equal(q(r.c).get('page'),'history');assert.ok(!r.reads.some(url=>url.startsWith('/api/workbench/record')));});
});

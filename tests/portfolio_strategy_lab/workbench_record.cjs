// The library: every work a row of one form whatever its kind, what is under way above it, what the days on screen came to read
// after the list, the search and the filters asked of the Host, and the one form of a report. The page's own scripts run over a
// few small works; layout, colour and the clipboard are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass} = require('./workbench_route_context.cjs');
const {words,rowsOf} = require('./workbench_day.cjs');
const {missing,countIn} = require('./page_lists.cjs');

const NOW=new Date().toISOString(),OLD='2026-12-01T15:00:00+00:00';
const DAY={day:'2026-12-23',book:'book',counts:{held:5,before:4,net:1,opened:2,increased:1,reduced:1,exited:1},net:null,verdict:{word:'review_passed',slots:{},tone:'good'},watched:0,waits:null,unreadable:null};
const idOf=n=>'01a2a9e2-6d83-7e72-8295-'+String(n).padStart(12,'0');
const work=(n,kind,title,more)=>({id:idOf(n),source:'goal',kind,title,asked:`What of ${title}?`,conclusion:`${title} came to something.`,conclusion_in_report:false,outcome:'ACHIEVED',lesson:null,state:'finished',reason:null,reason_code:null,why:null,word:'none',tries:0,passed:0,
  opened_at:OLD,moved_at:NOW,finished_at:NOW,strategy:null,session:null,update:null,session_work:null,first_use:false,...more});
const GOING=work(9,'research','Rebound',{state:'running',conclusion:null,outcome:null,finished_at:null});
const FILE=work(8,'backtest','Small volume',{source:'file',conclusion:'better',outcome:null,word:'passed',tries:1,passed:1});
const CUT=work(7,'day','BALANCED_G2_G6_EQUAL_CAPITAL \u00b7 2026-12-24',{source:'day',asked:null,conclusion:null,outcome:null,state:'stopped',why:'The network is off.',reason:'Tell the person',reason_code:'net.off',finished_at:null,strategy:'Trend Rebound',session:'2026-12-24'});
const MANY=work(6,'research','Momentum',{word:'passed',tries:13,passed:2}),LEFT=work(5,'factor','Reversal',{state:'dropped',conclusion:null,outcome:null,why:'Too few days.'}),STALE=work(4,'research','Never closed',{state:'running',conclusion:null,outcome:null,finished_at:null,moved_at:OLD});
const HELD=work(3,'day','BALANCED_G2_G6_EQUAL_CAPITAL \u00b7 2026-12-23',{source:'day',asked:null,conclusion:null,outcome:null,strategy:'Trend Rebound',session:'2026-12-23',update:'update-3'}),FIRST=work(1,'research','First use',{first_use:true,asked:'Take the first use.',update:'update-1'});
const BROKE=work(2,'backtest','Read ahead',{source:'file',conclusion:null,outcome:null,state:'stopped',why:'The strategy file has an error.',tries:1});
const ALL=[GOING,FILE,CUT,MANY,LEFT,STALE,HELD,BROKE,FIRST],COUNTS={research:4,backtest:2,factor:1,day:2};
const listing=(entries,more)=>({status:'RECORD',total:entries.length,counts:COUNTS,next:null,entries,...more});
const trial=(key,t,yearly,more)=>({trial:key,label:key,state:'completed',word_today:t>2.8?'better':'cannot be told from luck',t,mark_today:2.8,from:'2017-12-22',to:'2025-12-18',lead:{yearly,error:yearly/t},...more});
const whole=(row,more)=>({...row,status:'RECORD_ENTRY',rests_on:[],not_done:[],found:[],taught:[],next:[],stopped:null,by:null,tries_list:[],next_requests:{},...more});

/* A Host with these works: what it was asked, and each answer by the start of its path. */
function reader(answers={},hash='#page=requests') {
  const reads=[],panel=[],own={'/api/workbench/record':listing(ALL),'/api/workbench/history?day=':{status:'DAYS',days:{'update-3':DAY,'update-1':DAY}},'/api/experience-research':{tries:[trial(idOf(8),4.6,0.089)]},...answers};
  const c=makeContext({hash,body:async url=>{reads.push(decodeURIComponent(url));const path=Object.keys(own).filter(one=>decodeURIComponent(url).startsWith(one)).sort((a,b)=>b.length-a.length)[0],answer=own[path];if(answer instanceof Error)throw answer;return typeof answer==='function'?answer(new URLSearchParams(url.split('?')[1])):answer||{};}}),p=c.probe;
  c.setTimeout=fn=>{fn();return 1;};c.clearTimeout=()=>{};
  p.Data.tasks=()=>tasks;p.Panel.follow=spec=>{panel.push(spec);return '';};p.readRoute();
  const tasks=[],page=()=>String(p.LiveViews.page()),open=async()=>{for(let i=0;i<6;i++){page();await settle();}return page();};
  return {c,p,own,reads,tasks,page,open,in:name=>vm.runInContext(name,c),opened:key=>panel.at(-1).read(key),report:async n=>{await open();for(let i=0;i<4;i++){panel.at(-1).read(idOf(n));await settle();}return panel.at(-1).read(idOf(n));},press:async(action,on)=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);return open();}};
}
const under=markup=>words(markup.split('class="table-body">')[1].split('</section>')[0]);
const rows=markup=>rowsOf(markup,'record'),shown=markup=>[...markup.matchAll(/<tr data-key="([^"]*)"/g)].map(([,id])=>Number(id.slice(-4))),one=n=>'/api/workbench/record?id='+idOf(n);
const parts=body=>[...String(body).matchAll(/<h3>([^]*?)<\/h3>/g)].map(([,name])=>words(name));

run('workbench_record',async()=>{
  await check('every work is a row of one form: its name over its kind and question, what it came to, how it ended',async()=>{
    const markup=await reader().open();
    assert.deepEqual(rows(markup).map(row=>row.slice(0,3)),[
      ['Small volume Backtest \u00b7 What of Small volume?','+8.9% a year over holding the whole list, 2017\u20132025','Passed'],
      ['Trend Rebound Daily update \u00b7 2026-12-24','The network is off.','Stopped'],
      ['Momentum Research \u00b7 What of Momentum?','Momentum came to something.','Passed 2/13'],
      ['Reversal Factor test \u00b7 What of Reversal?','Too few days.','Dropped'],
      ['Never closed Research \u00b7 What of Never closed?','\u2013','Under way'],
      ['Trend Rebound Daily update \u00b7 2026-12-23','2 new, 1 exited, 5 held','None to watch'],
      ['Read ahead Backtest \u00b7 What of Read ahead?','The strategy file has an error.','Failed to run'],
      ['First use Research \u00b7 2026-12-23','2 new, 1 exited, 5 held','None to watch'],
    ],'a word of the program or of a refusal stands on no row');
    assert.deepEqual(missing('requests',countIn(markupNodes(markup))),[]);
  });
  await check('what moved within a day and has not ended stands above the list, and no count holds it twice',async()=>{
    const r=reader(),markup=await r.open(),above=markup.split('data-part="under"')[1].split('</section>')[0];
    assert.ok(words(above.replace(/^[^>]*>/,'')).startsWith('Running now 1 Rebound What of Rebound? since '),words(above));
    const tabs=[...markup.matchAll(/data-action="record-kind" data-value="([^"]*)"[^>]*>([^]*?)<\/button>/g)].map(([,kind,face])=>[kind,words(face).split(' ').at(-1)]);
    assert.deepEqual(tabs,[['','8'],['research','3'],['backtest','2'],['factor','1'],['day','2']]);assert.ok(words(markup).includes('8 of 8 entries'));
    r.own['/api/workbench/record?state=running']=listing([GOING,STALE]);const asked=await r.press('record-state','running');
    assert.deepEqual(shown(asked),[9,4],'asked for by its state, it stands in the list');assert.ok(!asked.includes('data-part="under"'));
  });
  await check('what a day came to is read after the list, for the days on screen alone and each once, ten at a time',async()=>{
    const days=Array.from({length:24},(_,i)=>work(100-i,'day','D',{source:'day',strategy:'Trend Rebound',session:'2026-12-23',update:'u'+Math.min(i,22)})),said=[];let come;const held=new Promise(done=>{come=done;});
    const r=reader({'/api/workbench/record':listing(days),'/api/workbench/history?day=':async asked=>{const all=asked.getAll('day');said.push(all.length);await held;return {days:Object.fromEntries(all.map(one=>[one,DAY]))};}});
    const first=await r.open();assert.equal(rows(first).length,24);assert.ok(rows(first).every(row=>row[1]==='\u2013'),'the list stands before any day is read');assert.deepEqual(said,[10]);
    come();const markup=await r.open();assert.deepEqual(said,[10,10,3]);assert.ok(rows(markup).every(row=>row[1]==='2 new, 1 exited, 5 held'));
  });
  await check('a day says what it changed, what it came to once settled, and how its review came out',async()=>{
    const c=(more)=>({...DAY,counts:{held:5,before:5,net:0,opened:0,increased:0,reduced:0,exited:0,...more}}),told={a:{...DAY,net:0.012,watched:2},b:{...c({increased:3,reduced:2}),waits:'COMMITTEE_OPEN',verdict:null},c:{...c({}),verdict:null},d:{...DAY,counts:{...DAY.counts,before:null},net:-0.003},e:{...DAY,counts:null,verdict:null,unreadable:'store.torn'}};
    const r=reader({'/api/workbench/record':listing(Object.keys(told).map((key,i)=>work(20-i,'day','D',{source:'day',update:key}))),'/api/workbench/history?day=':{days:told}});
    assert.deepEqual(rows(await r.open()).map(row=>row.slice(1,3)),[['2 new, 1 exited, 5 held \u00b7 Return +1.20%','2 to watch'],['3 added to, 2 cut, 5 held','Review not finished'],['No change, 5 held','Not reviewed yet'],['5 holdings to begin with \u00b7 Return \u22120.30%','None to watch'],['\u2013','Cannot be read']]);
  });
  await check('the Host looks for a kind, a state and words, once a word is written, and says when nothing is found',async()=>{
    const r=reader({'/api/workbench/record?kind=day':listing([CUT,HELD]),'/api/workbench/record?kind=day&words=net':listing([])});await r.open();
    assert.deepEqual(shown(await r.press('record-kind','day')),[7,3]);
    r.p.DataTable.look('record',' net ');const none=await r.open();assert.ok(r.reads.includes('/api/workbench/record?kind=day&words=net'),r.reads.join());
    assert.deepEqual(shown(none),[]);assert.equal(under(none),'No match');assert.ok(none.includes('data-table-look="record"'),'the field stays');
    r.own['/api/workbench/record?kind=factor&words=net']=Error('fixture.unreadable: Not read.');const lost=await r.press('record-kind','factor');
    assert.deepEqual(shown(lost),[],'never the rows of what was asked before');assert.match(under(lost),/^The research log could not be read.*Try again$/);
  });
  await check('a page turned to is asked for by the cursor before it, and holds its rows alone',async()=>{
    const entry=n=>work(n,'research','R'+n),first=listing(Array.from({length:50},(_,i)=>entry(120-i)),{total:70,next:'71:71'}),second=listing(Array.from({length:20},(_,i)=>entry(70-i)),{total:70});
    const r=reader({'/api/workbench/record':first,'/api/workbench/record?cursor=71:71':second});assert.equal(shown(await r.open()).length,50);
    assert.ok(!r.reads.some(url=>url.includes('cursor')));r.p.DataTable.turn('record:1');const markup=await r.open();
    assert.deepEqual([shown(markup)[0],shown(markup).length],[70,20]);assert.ok(words(markup).includes('20 of 70 entries')&&words(markup).includes('Page 2 of 2'));
  });
  await check('a finished day opens its own report while any other work opens here, and a row says no id',async()=>{
    const r=reader(),markup=await r.open(),nodes=markupNodes(markup);assert.ok(!words(markup).includes(idOf(8).slice(-8)));
    const ways=nodes.filter(n=>hasClass(n,'table-open')).map(n=>n.tag==='a'?new URLSearchParams(n.attrs.href.slice(1)).get('forward_update'):n.attrs['data-value']);
    assert.deepEqual(ways,[idOf(8),idOf(7),idOf(6),idOf(5),idOf(4),'update-3',idOf(2),'update-1']);
    assert.deepEqual([[4,1],[2,-1],[2,1]].map(([n,by])=>r.p.DataTable.near('record',idOf(n),by)),[idOf(2),idOf(4),''],'the arrows pass over a day');
  });
  await check('a report has its parts in one order, what it rests on opens, and what nobody wrote is named on one line',async()=>{
    const study=(id,name,method)=>({kind:'study',name,value:null,method,task_id:id}),body={rests_on:[study('t1','53 factors','factor.screening-development'),study('t2','Model','alpha.model-development'),study('t3','Model','alpha.model-development'),{kind:'filing',name:'Apple',value:'10-K 2026-10-30',address:'https://www.sec.gov/a'}],
      tries_list:['one','two','three'].map(key=>({trial:key})),found:['Volume helps.'],not_done:['Not on later days.'],next:['Wait three months.'],by:{host:'codex',model:null}};
    const r=reader({[one(6)]:whole(MANY,body),['/api/experience-research?goal_id='+idOf(6)]:{goal_id:idOf(6),tries:[trial('one',1.1,0.05),trial('two',2.95,0.083),trial('three',null,null,{word_today:'did not run',lead:null}),trial('other',9,0.9)]}});
    const {name,state,body:markup}=await r.report(6),text=words(markup);
    assert.equal(name,'Momentum');assert.ok(words(state).startsWith('Passed'));
    assert.deepEqual(parts(markup),['Question','Conclusion','Evidence','Findings','Limits','Next','Details']);assert.ok(text.endsWith('Done with Codex Not recorded: Lessons.'),text);
    assert.deepEqual(rowsOf(String(markup),'record-tries').map(row=>[row[0],row[1]]),[['two','Passed'],['one','Not passed'],['three','Failed to run']],'its own tries, the strongest first');
    assert.ok(text.includes('needs 2.80'),'the mark they had to pass, once');
    const spots=markupNodes(String(markup)).filter(n=>hasClass(n,'plot-spot')).map(n=>n.attrs['data-value']);assert.deepEqual(spots,['one','two','three'].map(key=>idOf(6)+':'+key),'over them their picture, and no try of another work');
    const ways=markupNodes(String(markup)).filter(n=>n.tag==='a').map(n=>n.attrs.href);assert.ok(ways.some(href=>href.includes('page=factor&test=t1')||/page=factor.*test=t1/.test(href)),ways.join());assert.ok(ways.includes('https://www.sec.gov/a'));assert.ok(text.includes('Model \u00d72'));
  });
  await check('a file tried for no goal says its result by its figures, never in the words its agent was given',async()=>{
    const r=reader({[one(8)]:whole(FILE,{tries_list:[{trial:idOf(8)}]}),['/api/workbench/try?trial='+idOf(8)]:{days:['2017-12-22','2025-12-18'],came_to:{strategy:[0,5.4],list:[0,2.1]}}});
    const {body}=await r.report(8),text=words(body);assert.deepEqual(parts(body),['Idea','Conclusion','Evidence','Details']);assert.equal(String(body).split('class="plot-line').length-1,2,'its line beside the list it was judged by');
    assert.ok(text.includes(r.in('t')('workbench.page.record_file_yearly',{excess:'+8.9%',span:'2017\u20132025'})),text);assert.ok(!text.includes(FILE.conclusion));
  });
  await check('a factor test stands on its factors by strength, each leading to its own',async()=>{
    const factor=(name,t)=>({factor:name,t,state:'failed',alike:[],ic:0.01,spread:0.001,better:'high'}),test={study:'t1',tested:53,needed:3.71,passed:0,factors:[factor('mom_252_21',2.1),factor('rev_5',0.4)]};
    const r=reader({[one(5)]:whole({...LEFT,state:'finished'},{rests_on:[{kind:'study',name:'53 factors',value:null,method:'factor.screening-development',task_id:'t1'}]}),'/api/workbench/factors?study=t1':{studies:[],test}}),{body}=await r.report(5);
    const spots=markupNodes(String(body)).filter(n=>hasClass(n,'plot-spot'));assert.deepEqual(spots.map(n=>[n.attrs['data-action'],n.attrs['data-value']]),[['factors-open','t1:mom_252_21'],['factors-open','t1:rev_5']]);
  });
  await check('a finished day asked for by its id says what it changed and has the way to its own report',async()=>{
    const r=reader({[one(1)]:whole(FIRST,{conclusion:'PROCEED_WITH_NOTES'})}),{name,body}=await r.report(1);assert.equal(name,'First use');assert.ok(words(body).includes('2 new, '),words(body));assert.ok(!words(body).includes('PROCEED'));
    assert.deepEqual(markupNodes(String(body)).filter(n=>n.tag==='a').map(n=>new URLSearchParams(n.attrs.href.slice(1)).get('forward_update')),['update-1']);
  });
  await check('a stopped work says where, why and what to say, with the end of its id; what a session set for itself teaches no research',async()=>{
    const r=reader({[one(7)]:whole(CUT,{stopped:{where:'Working out the positions',step:'x',code:'net.off',why:'The network is off.',go_on:'',request:{}}}),[one(2)]:whole(work(2,'research','Session work: x',{session_work:'RESEARCH_UPDATE_RUN',asked:'The work this session began'}),{taught:[{line:'A wait that reaches its cap can be continued.',saved_at:NOW}]})});
    const cut=await r.report(7),own=await r.report(2),text=words(cut.body);
    assert.equal(words(cut.state),'Stopped');assert.deepEqual(parts(cut.body),['Task','Reason for stopping','Details']);
    const where=r.in('t')('workbench.page.record_halted',{step:'Working out the positions'}),onward=r.in('t')('workbench.page.record_ask_on',{name:'Trend Rebound',day:'Dec 24',id:'00000007'});
    const copied=markupNodes(String(cut.body)).filter(n=>n.attrs['data-action']==='copy-text').map(n=>n.attrs['data-value']);assert.deepEqual(copied,[onward,idOf(7)],'and the whole id is there to copy');
    assert.ok(text.includes(where+' '+CUT.why)&&text.includes(onward),text);assert.ok(!text.includes(CUT.reason_code)&&!text.includes(CUT.reason));
    assert.ok(!words(own.body).includes('reaches its cap'));assert.equal(own.name,r.in('codeWords')('RESEARCH_UPDATE_RUN'));
  });
  await check('a work whose own record the Host has not read yet says so, and claims no end',async()=>{
    const r=reader({'/api/workbench/record':listing([work(12,'research','Older',{state:'reading',conclusion:null,outcome:null,finished_at:null})])});
    assert.deepEqual(rows(await r.open())[0].slice(1,3),['\u2013','Still being read']);
  });
  await check('the list is read once, in the reader\u2019s language, and again when a Task or a goal moves',async()=>{
    const r=reader(),lists=()=>r.reads.filter(url=>url==='/api/workbench/record').length;await r.open();await r.open();assert.equal(lists(),1);
    const days=()=>r.reads.filter(url=>url.includes('?day=')).length;
    r.tasks.push({task_id:'t',lifecycle:'RUNNING',task_kind:'strategy_judge'});await r.open();assert.deepEqual([lists(),days()],[2,1],'a try changes no day');
    r.tasks.push({task_id:'u',lifecycle:'SUCCEEDED',task_kind:'evidence_cro_review'});await r.open();assert.deepEqual([lists(),days()],[3,2]);
    r.p.LiveActivity.retained=()=>[{items:[{ordinal:7,payload:{operation:'GOAL_SUBMIT'}}]}];r.in('LiveRecord').observe();await settle();assert.equal(lists(),4,'and with no visit between');
    vm.runInContext("I18N.set('zh-CN');",r.c);const markup=await r.open();assert.equal(lists(),5,'why a work stopped is said by the Host');assert.deepEqual(rows(markup)[5].slice(0,2),['Trend Rebound \u6bcf\u65e5\u66f4\u65b0 \u00b7 2026-12-23','\u65b0\u589e 2 \u53ea\uff0c\u9000\u51fa 1 \u53ea\uff0c\u5171 5 \u53ea']);
  });
  await check('with nothing done the page says what will stand there and what to say, and one not read is asked again',async()=>{
    const empty=await reader({'/api/workbench/record':listing([])}).open();assert.ok(markupNodes(empty).some(n=>n.attrs['data-action']==='copy-text'));assert.ok(!empty.includes('data-table="record"'));
    const r=reader({'/api/workbench/record':Error('fixture.unreadable: Not read.')});assert.ok(words(await r.open()).includes('Try again'));
    r.own['/api/workbench/record']=listing(ALL);assert.equal(shown(await r.press('researches-again')).length,8);
  });
  await check('the saved records keep their address',async()=>{const r=reader({},'#page=history');assert.ok(!r.page().includes('data-table="record"'));assert.equal(q(r.c).get('page'),'history');assert.ok(!r.reads.some(url=>url.startsWith('/api/workbench/record')));});
});

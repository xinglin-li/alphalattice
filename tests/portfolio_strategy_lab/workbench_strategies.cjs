// Strategies: the one that runs with its figures, its picture and what each year, month and day of it came to, and every other
// in one table. Beside any return stand how it was judged and the days it is of. The page's own scripts run over three
// small strategies; layout, motion and touch are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass} = require('./workbench_route_context.cjs');
const {RAN,COMPANY,COMPANIES,recorded,line,words,rowsOf,figuresOf} = require('./workbench_day.cjs');
const {missing,countIn} = require('./page_lists.cjs');

const LINE=line(['2024-04-02',0,0],['2025-06-02',0.2,0.1],['2026-12-22',0.7,0.4]),YEAR=line(['2025-06-02',0,0],['2026-12-22',1.7/1.2-1,1.4/1.1-1]);
const figure=(key,name,value,amount,note='')=>({key,name,value,amount,note,meaning:'What '+name+' means'});
const period=(key,from,to,ours,index,excess,fall)=>({key,from,to,ours,index,excess,fall,amounts:{ours:parseFloat(ours)/100}});
const YEARLY=[figure('annual','Annual','22.3%',0.223,'S&P 500 14.8%'),figure('excess','Excess','+7.5%',0.075),figure('sharpe','Sharpe','0.97',0.97),figure('drawdown','Max drawdown','\u221225%',-0.25),figure('turnover','Daily turnover','9%',0.09,'Annual cost 1.1%')];
const SHORT=[figure('total','Return','+3.1%',0.031),figure('beyond','Excess','+0.4%',0.004),figure('drawdown','Max drawdown','\u22126%',-0.06)];
const strategy=(key,name,more)=>({key,name,state:'saved',standing:'saved',forward:false,opened:YEARLY,judged:{kind:'none',from:'2024-04-02',to:'2026-12-22'},said:`${name} picks the 35 highest by momentum.`,
  built:[{name:'Factors',value:'momentum + reversal'},{name:'Rebalance',value:'1/3 a day',parts:3},{name:'Daily turnover',value:'9%'},{name:'Annual cost',value:'1.1%'}],basis:['Backtest','after costs'],
  monthly:null,rolling:null,periods:{year:[period('2026','2026-01-02','2026-12-22','+14.8%','+4.8%','+10.0%','\u221212.0%'),period('2025','2025-01-02','2025-12-31','+24.3%','+17.7%','+6.6%','\u221225.4%')],month:[period('2026-12','2026-12-01','2026-12-22','\u22123.3%','\u22124.2%','+0.9%','\u22125.9%')]},spans:[{name:'1Y',line:YEAR},{name:'All',line:LINE}],...more});
const RUNS=strategy(RAN.book_task_id,'Trend Rebound',{state:'in_use',standing:'in use',forward:true}),PASSED=strategy('task-2','Low volatility',{judged:{kind:'passed',tries:12,from:'2024-04-02',to:'2026-12-22'}}),BRIEF=strategy('task-3','Study of Dec 9',{periods:{year:[],month:[]},opened:SHORT,judged:{kind:'none',from:'2026-08-03',to:'2026-12-22'},spans:[]});

function reader({hash='#page=strategies',strategies=[RUNS],day=RAN,fail=null,companies=COMPANIES}={}) {
  const reads=[],c=makeContext({hash,body:async url=>{reads.push(url);if(url.startsWith('/api/workbench/strategies?')){if(fail?.())throw Error('fixture.unreadable: Not read.');return {status:'STRATEGIES',names:['Strategy','S&P 500'],strategies};}return url.startsWith('/api/workbench/companies')?companies:url.startsWith('/api/workbench/company?')?COMPANY:recorded(url)||{};}}),p=c.probe;
  p.Data.today=()=>({value:day,error:null,loading:false});c.queueMicrotask=queueMicrotask;c.patchMain=()=>{};p.readRoute();
  const page=()=>String(p.LiveViews.page()),act=async(action,on='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);await settle();};
  return {c,p,page,reads,act,word:(key,slots)=>words(vm.runInContext('t',c)('workbench.page.'+key,slots)),open:async()=>{page();await settle();page();await settle();return page();}, // its days are asked for once it is known which one runs
    press:async(action,on)=>{await act(action,on);page();await settle();return page();}};
}
const said=(figures)=>figures.map(one=>one.name+' '+one.value).join(' ');
const pressed=(markup,action)=>markupNodes(markup).filter(n=>n.attrs['data-action']===action).map(n=>[n.attrs['data-value'],n.attrs['aria-pressed']]);
const ways=markup=>markupNodes(markup).filter(n=>n.tag==='a'&&hasClass(n,'table-open')).map(n=>new URLSearchParams(n.attrs.href.slice(1)));

run('workbench_strategies',async()=>{
  await check('it opens on the strategy that runs: how it was judged and its days beside its name, what it does in words, its figures',async()=>{
    const r=reader({strategies:[PASSED,RUNS]}),markup=await r.open(),text=words(markup);
    assert.ok(text.startsWith('Trend Rebound in use Not assessed 2024-04-02 to 2026-12-22 Backtest \u00b7 after costs'),text);
    assert.ok(text.includes(RUNS.said+' Annual 22.3% S&P 500 14.8% Excess +7.5%'),text);
    assert.deepEqual(figuresOf(markup)[0],['Annual','22.3%','S&P 500 14.8%'],'each figure beside the index\'s own');
    assert.ok(markup.includes('data-tip="What Sharpe means"'),'what a term means is on its hover');
    const about=words(markup.split('class="panel-about">')[1].split('</aside>')[0]);assert.ok(about.includes(said(RUNS.built))&&about.includes(RUNS.key),about);
    assert.deepEqual(figuresOf(markup).map(([name])=>name),['Annual','Excess','Sharpe','Max drawdown'],'what trading takes stands with its rule');
    assert.equal(r.reads.filter(url=>url.includes('strategies')).length,1,'one read for the page');
  });
  await check('its last rebalances stand by what each did, each the way to its day, and what it holds now by weight, each company opening on its own',async()=>{
    const r=reader(),markup=await r.open();
    assert.deepEqual(rowsOf(markup,'recent'),[['2026-12-23','2','1','1','1','1.3%'],['2026-12-18','0','3','0','0','0.9%']]);
    const to=ways(markup.split('data-part="recent"')[1].split('</section>')[0]);assert.deepEqual(to.map(way=>[way.get('page'),way.get('list'),way.get('book'),way.get('performance'),way.get('date'),way.get('session')]),[['portfolio','changes',RUNS.key,'forward','2026-12-23',null]],'a day it did not run opens nothing, since no page tells what it changed');
    assert.deepEqual(markupNodes(markup).filter(n=>n.tag==='tr'&&hasClass(n,'is-still')).map(n=>n.attrs['data-key']),['2026-12-18'],'and does not light up under the pointer');
    const held=rowsOf(markup,'holds');assert.deepEqual(held.map(cells=>[cells[0],cells[1],cells.at(-1)])[0],['Texas Instruments TXN','Technology','2.50%']);assert.ok(!held.some(cells=>cells[0].includes('ORCL')),'one it let go is not held');
    let opened;r.p.Window.openInspector=thing=>{opened=thing;};r.c.setRoute('#page=strategies&card=held:TXN');r.page();await settle();r.page();await settle();assert.match(words(opened.title),/^Texas Instruments TXN/);
  });
  await check('a strategy that does not run has the same on the last day of its backtest; what was not read leaves the rest standing',async()=>{
    const r=reader({hash:'#page=strategies&strategy=task-2',strategies:[RUNS,PASSED],companies:{...COMPANIES,date:'2026-12-18'}}),markup=await r.open(),asked=r.reads.filter(url=>url.startsWith('/api/workbench/companies')).map(url=>new URLSearchParams(url.split('?')[1]));
    assert.deepEqual(asked.map(one=>[one.get('book'),one.get('date')]),[['task-2',null]]);assert.equal(rowsOf(markup,'holds').length,5);
    let opened;r.p.Window.openInspector=thing=>{opened=thing;};r.c.setRoute('#page=strategies&strategy=task-2&card=held:ADI');r.page();await settle();r.page();await settle();assert.match(words(opened.title),/^Analog Devices ADI/);
    assert.ok(/^\S.* Weight [\d.]+ \u2192 [\d.]+% .* 5 days \+3\.0%$/.test(words(r.p.DataTable.peek('holds','held:TXN'))),words(r.p.DataTable.peek('holds','held:TXN')));
    const reads=await reader({companies:new Promise(()=>{})}).open();for(const name of ['recent','holds'])assert.ok(reads.split(`data-part="${name}"`)[1]?.split('</section>')[0].includes('card-held'),name+' keeps its place while it is read');
    const bare=await reader({companies:{status:'NO_BOOK',date:null}}).open();assert.ok(bare.includes('data-part="line"')&&!bare.includes('data-part="holds"')&&!bare.includes('data-part="recent"'));
  });
  await check('it holds its whole list, and says which part is gone',async()=>{
    const markup=await reader().open();
    assert.deepEqual(missing('strategies',countIn(markupNodes(markup))),[]);
    assert.deepEqual(missing('strategies',countIn(markupNodes(markup.replace('page-said','')))),['what it does, in words']);
  });
  await check('its picture draws ours beside the index over the whole backtest, a shorter span or the days it ran',async()=>{
    const r=reader(),markup=await r.open();
    assert.ok(/class="plot-line is-ours /.test(markup)&&/class="plot-line is-index /.test(markup));
    assert.deepEqual(pressed(markup,'strategy-span'),[['1Y','false'],['All','true'],['ran','false']]);
    assert.equal(markupNodes(markup).filter(n=>hasClass(n,'plot-part')).length,2,'how far each stood below its own peak stands under the lines');
    const said=markup=>{const part=markup.split('data-part="line"')[1].split('</section>')[0];return [words(part.split('class="card-led"')[1].split('</p>')[0].replace(/^[^>]*>/,'')),...[...part.matchAll(/<small class="plot-ended[^>]*>([^<]*)</g)].map(([,name])=>words(name)),words(part.split('<figcaption>')[1]?.split('</figcaption>')[0]||'')];};
    assert.deepEqual(said(markup),['+30.0% '+r.word('strategies_ahead'),'Trend Rebound +70.0%','S&P 500 +40.0%','Drawdown 0.0%',''],'over it how far it is ahead, at each line\'s end its name and what its days came to; how it was judged over them stands beside its name');
    assert.deepEqual(said(await r.press('strategy-span','1Y')),['+14.4% '+r.word('strategies_ahead'),'Trend Rebound +41.7%','S&P 500 +27.3%','Drawdown 0.0%','Not assessed 2025-06-02 to 2026-12-22 Backtest \u00b7 after costs'],'a shorter span is judged over its own days');
    assert.deepEqual(said(await r.press('strategy-span','ran')),['+1.0% '+r.word('strategies_ahead'),'Trend Rebound +1.2%','S&P 500 +0.2%','Drawdown 0.0%','Not assessed 2026-12-20 to 2026-12-22'],'the days it ran are no backtest');
  });
  await check('a course is marked with its highest day and the month it went ahead of the index for good; one never behind, behind today or highest today has no such mark',async()=>{
    const marksOf=markup=>{const part=markup.split('data-part="line"')[1].split('</section>')[0];
      return [...new Set([...part.matchAll(/class="plot-called[^>]*>([^<]*)</g)].map(([,name])=>name))].concat(part.match(/class="plot-since"/g)||[]);};
    const of=(...lines)=>reader({strategies:[{...RUNS,spans:lines.map((points,i)=>({name:['All','1Y'][lines.length-1-i],line:line(...points)}))}],day:null}),marks=async(...points)=>marksOf(await of(points).open());
    const since=reader().word('strategies_since_month',{month:'2025-06'});
    const whole=[['2024-04-02',0,0],['2024-09-02',0.05,0.1],['2025-01-02',0.3,0.2],['2025-03-03',0.2,0.25],['2025-06-02',0.9,0.5],['2026-12-22',0.7,0.4]];
    assert.deepEqual(await marks(...whole),[since,'+90.0%','class="plot-since"']);
    const two=of([['2025-12-22',0,0],['2026-01-05',0.01,0.02],['2026-06-01',0.3,0.1],['2026-12-22',0.2,0.1]],whole);assert.equal(marksOf(await two.open()).length,3);
    assert.deepEqual(marksOf(await two.press('strategy-span','1Y')),['+30.0%'],'a part of its course starts both from nothing again, so the month is told of the whole alone');
    assert.deepEqual(await marks(['2024-04-02',0,0],['2025-06-02',0.2,0.1],['2026-12-22',0.7,0.4]),[],'its last day stands named at its end');
    assert.deepEqual(await marks(['2024-04-02',0,0],['2025-06-02',0.5,0.1],['2026-12-22',0.2,0.4]),['+50.0%']);
  });
  await check('two pictures say how steadily it was ahead: every month\'s excess, and the year up to each day; one too young for either has none',async()=>{
    const month=(key,excess)=>({...period(key,key+'-02',key+'-28','+1.0%','+0.5%',(excess<0?'\u2212':'+')+Math.abs(excess)+'%','0.0%'),amounts:{ours:0.01,excess:excess/100}});
    const steady={...RUNS,monthly:{value:'+0.3%',note:'a month on average \u00b7 worst \u22122% in 2026-11'},rolling:{value:'76%',note:'of days ahead \u00b7 worst \u22124.5%',days:['2026-12-21','2026-12-22'],values:[0.08,0.095]},periods:{...RUNS.periods,month:[month('2026-12',1),month('2026-11',-2),month('2026-10',2)]}};
    const r=reader({strategies:[steady]}),markup=await r.open(),card=name=>words(markup.split(`data-part="${name}"`)[1].split('</section>')[0].replace(/^[^>]*>/,''));
    assert.ok(card('months').startsWith('Excess by month +0.3% a month on average \u00b7 worst \u22122% in 2026-11'),card('months'));assert.ok(card('months').endsWith('2026-10 2026-11 2026-12'),'the oldest first');
    assert.deepEqual(markupNodes(markup).filter(n=>hasClass(n,'plot-bar')).map(n=>/is-(gain|loss)/.exec(n.attrs.class)[1]),['gain','loss','gain']);
    assert.ok(card('rolling').startsWith('Rolling one-year excess 76% of days ahead \u00b7 worst \u22124.5%'),card('rolling'));
    assert.deepEqual(markupNodes(markup).filter(n=>hasClass(n,'page-card')).map(n=>n.attrs['data-part']),['line','holds','recent','months','rolling'],'its course and what it holds, what it did last, and then how steadily it was ahead');
    const young=await reader().open();for(const none of ['months','rolling'])assert.ok(!young.includes(`data-part="${none}"`),none);
  });
  await check('the day read on the picture says its date and where each line stands beside it; a span drawn over it says what its days came to, and lets go',async()=>{
    const r=reader(),markup=await r.open(),{Chart}=r.p,id=markupNodes(markup).find(n=>n.attrs['data-plot']).attrs['data-plot'];
    const tip={innerHTML:''},said={innerHTML:''},drawn={},plot={dataset:{plot:id},style:{setProperty:(name,value)=>{drawn[name]=value;}},toggleAttribute:(name,on)=>{plot[name]=on;},querySelector:()=>tip,closest:selector=>selector==='[data-plot]'?plot:{querySelector:()=>said}};
    const key=(name,shiftKey=false)=>assert.ok(Chart.keys({key:name,shiftKey,target:plot}));
    key('ArrowLeft');assert.equal(words(tip.innerHTML),'2025-06-02 Trend Rebound +20.0% S&P 500 +10.0% Excess +10.0% Drawdown 0.0%');
    assert.deepEqual([drawn['--plot-at'],plot.dataset.side],['50.00%','after']);assert.ok(parseFloat(drawn['--plot-0-1'])<parseFloat(drawn['--plot-0-0']),'a dot on each line, the higher line higher');
    key('ArrowRight',true);assert.equal(words(said.innerHTML),'2025-06-02 \u2013 2026-12-22 Trend Rebound +41.7% S&P 500 +27.3% Excess +14.4% Max drawdown 0.0%');assert.deepEqual([drawn['--span-from'],drawn['--span-to'],plot['data-chosen']],['50.00%','100.00%',true]);
    key('ArrowLeft');assert.equal(words(said.innerHTML),'','read on without Shift, it lets the span go');assert.equal(plot['data-chosen'],false);
  });
  await check('a day it ran with an update leads to what it held; one of its backtest leads nowhere',async()=>{
    const r=reader(),told=markup=>{
      const id=markupNodes(markup).find(n=>n.attrs['data-plot']).attrs['data-plot'],tip={innerHTML:''},plot={dataset:{plot:id},style:{setProperty:()=>{}},toggleAttribute:()=>{},querySelector:()=>tip,closest:selector=>selector==='[data-plot]'?plot:{querySelector:()=>({innerHTML:''})}},ways=[];
      for(let i=0;i<4;i++){assert.ok(r.p.Chart.keys({key:'ArrowLeft',shiftKey:false,target:plot}));const way=markupNodes(String(tip.innerHTML)).find(n=>n.tag==='a'),day=/\d{4}-\d\d-\d\d/.exec(words(tip.innerHTML))[0];if(way){const to=new URLSearchParams(way.attrs.href.slice(1));ways.push([day,to.get('page'),to.get('date'),to.get('book'),to.get('list')]);}}
      return ways.filter((one,i)=>ways.findIndex(x=>x[0]===one[0])===i);};
    assert.deepEqual(told(await r.open()),[]);
    const led=told(await r.press('strategy-span','ran'));assert.ok(led.length);for(const [day,page,date,book,list] of led)assert.deepEqual([page,date,book,list],['portfolio',day,RUNS.key,null]);
  });
  await check('one strategy has no list of strategies; from two on each stands with how it was judged, its months and its figures',async()=>{
    assert.deepEqual(rowsOf(await reader().open(),'strategies'),[]);
    assert.deepEqual(rowsOf(await reader({strategies:[RUNS,PASSED,BRIEF]}).open(),'strategies'),[
      ['Trend Rebound in use','Not assessed 2024-04 to 2026-12','22.3%','+7.5%','0.97','\u221225%'],
      ['Low volatility saved','Passed 12 tests 2024-04 to 2026-12','22.3%','+7.5%','0.97','\u221225%'],
      ['Study of Dec 9 saved','Not assessed 2026-08 to 2026-12','\u2013','\u2013','\u2013','\u22126%'],
    ],'less than a year has no yearly figure');
  });
  await check('a press on another makes the page its own; two ticked open beside one another, the first ticked the one read against',async()=>{
    const r=reader({strategies:[RUNS,PASSED,BRIEF]}),markup=await r.open();
    assert.deepEqual(ways(markup).map(to=>to.get('strategy')).filter(Boolean),[RUNS.key,'task-2','task-3']);
    r.c.setRoute('#page=strategies&strategy=task-3');const brief=words(r.page());assert.ok(brief.startsWith('Study of Dec 9 saved Not assessed 2026-08-03 to 2026-12-22'),brief);
    assert.ok(brief.includes('Return +3.1% Excess +0.4%'),'what the days came to stands in the yearly figures\' place');
    r.p.DataTable.tick('strategies','task-3',true);r.p.DataTable.tick('strategies',RUNS.key,true);
    await r.act('strategies-compare',markupNodes(r.page()).find(n=>n.attrs['data-action']==='strategies-compare').attrs['data-value']);
    assert.deepEqual(['page','kind','chosen'].map(key=>q(r.c).get(key)),['alpha-compare','strategies','task-3,'+RUNS.key]);
  });
  await check('under the picture what each year came to beside the index; each month, and each day it ran, are a press away',async()=>{
    const r=reader(),markup=await r.open();assert.deepEqual(pressed(markup,'strategy-by'),[['year','true'],['month','false'],['day','false']]);
    assert.deepEqual(rowsOf(markup,'year'),[['2026 01-02 \u2013 12-22','+14.8%','+4.8%','+10.0%','\u221212.0%'],['2025 01-02 \u2013 12-31','+24.3%','+17.7%','+6.6%','\u221225.4%']]);
    assert.deepEqual(rowsOf(await r.press('strategy-by','month'),'month'),[['2026-12','\u22123.3%','\u22124.2%','+0.9%','\u22125.9%']]);
    const days=await r.press('strategy-by','day'),reviewed='Passed, with reservations';
    assert.deepEqual(rowsOf(days,'day'),[['2026-12-23','Pending','\u2013','\u2013','2','1','1','1',reviewed],['2026-12-22','+0.8%','\u22120.6%','+1.4%','0','0','0','0',reviewed],['2026-12-21','+0.4%','+0.8%','\u22120.4%','\u2013','\u2013','\u2013','\u2013',reviewed],['2026-12-18','+0.2%','0.0%','+0.2%','\u2013','\u2013','\u2013','\u2013','\u2013']],'the newest first; one held before the first update has its return alone');
    const day=ways(days).find(to=>to.get('date')==='2026-12-22');assert.deepEqual(['page','list','forward_update'].map(key=>day.get(key)),['portfolio','changes','update-22'],'a day opens on what it changed');
  });
  await check('one that does not run has no days, and one without a line no years; each leads to what it holds',async()=>{
    const r=reader({strategies:[RUNS,PASSED,BRIEF]});await r.open();const holds=markup=>[...new Set(markupNodes(markup).filter(n=>n.tag==='a'&&hasClass(n,'text-btn')).map(n=>new URLSearchParams(n.attrs.href.slice(1))).filter(to=>to.get('page')==='portfolio').map(to=>to.get('book')||''))];
    assert.deepEqual(holds(r.page()),[''],'the one that runs, on its latest day');
    r.c.setRoute('#page=strategies&strategy=task-2');assert.deepEqual(pressed(r.page(),'strategy-by').map(([value])=>value),['year','month']);assert.deepEqual(holds(r.page()),['task-2'],'any other, on the last day of its backtest');
    r.c.setRoute('#page=strategies&strategy=task-3');assert.deepEqual([pressed(r.page(),'strategy-by'),rowsOf(r.page(),'year')],[[],[]]);
  });
  await check('none yet says what will stand here and what to say to the agent, in words a press copies',async()=>{
    const none=await reader({strategies:[]}).open(),copy=markupNodes(none).find(n=>n.attrs['data-action']==='copy-text').attrs['data-value'];
    assert.equal(words(none),`No strategies Tell your agent ${copy} Copy`);
    assert.ok(!none.split('section-empty')[1].split('</p>')[0].includes('<svg'),'and no picture');
  });
  await check('while they are read the page stands in its own form: its pictures named, and grey where a name or a figure will stand',()=>{
    const markup=reader().page(),nodes=markupNodes(markup),grey=nodes.filter(n=>hasClass(n,'ph')).length;
    assert.deepEqual(nodes.filter(n=>n.attrs['data-part']).map(n=>n.attrs['data-part']),['line','holds','recent','months','rolling']);assert.equal(nodes.filter(n=>hasClass(n,'page-stat')).length,5);assert.equal(grey,2+5*3+5*5,'its name, its sentence, each figure\'s three lines and each picture\'s five');
  });
  await check('one being read and one not read say so, and what was read is not lost',async()=>{
    const waiting=reader();assert.ok(words(waiting.page()).includes('Loading strategies'));await settle();
    let failing=true;const r=reader({fail:()=>failing}),text=words(await r.open());assert.ok(text.includes(vm.runInContext('t',r.c)('workbench.page.strategies_not_read'))&&text.includes('Try again'),text);
    failing=false;assert.ok(words(await r.press('strategies-again')).includes('Trend Rebound'));
  });
});

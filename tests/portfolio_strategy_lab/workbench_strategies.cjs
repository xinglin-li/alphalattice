// Strategies: the one that runs with its figures, how it has gone beside its history, those at work in one table once there are two, its picture and what each year, month and day of it came to, and every other
// in one table. Beside any return stand how it was judged and the days it is of. The page's own scripts run over three
// small strategies; layout, motion and touch are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass} = require('./workbench_route_context.cjs');
const {RUNS_AS,IN_LINE,BELOW,FEW,FIRST,NO_DAY,UNREAD,watched,RAN,COMPANY,COMPANIES,recorded,line,words,rowsOf,figuresOf} = require('./workbench_day.cjs');
const {missing,countIn} = require('./page_lists.cjs');

const LINE=line(['2024-04-02',0,0],['2025-06-02',0.2,0.1],['2026-12-22',0.7,0.4]),YEAR=line(['2025-06-02',0,0],['2026-12-22',1.7/1.2-1,1.4/1.1-1]);
const figure=(key,name,value,amount,note='')=>({key,name,value,amount,note,meaning:'What '+name+' means'});
const period=(key,from,to,ours,index,excess,fall)=>({key,from,to,ours,index,excess,fall,amounts:{ours:parseFloat(ours)/100}});
const YEARLY=[figure('annual','Annual','22.3%',0.223,'S&P 500 14.8%'),figure('excess','Excess','+7.5%',0.075),figure('sharpe','Sharpe','0.97',0.97),figure('drawdown','Max drawdown','\u221225%',-0.25),figure('turnover','Daily turnover','9%',0.09,'Annual cost 1.1%')];
const SHORT=[figure('total','Return','+3.1%',0.031),figure('beyond','Excess','+0.4%',0.004),figure('drawdown','Max drawdown','\u22126%',-0.06)];
const strategy=(key,name,more)=>({key,name,state:'saved',standing:'saved',forward:false,against:'S&P 500',opened:YEARLY,judged:{kind:'none',from:'2024-04-02',to:'2026-12-22'},said:`${name} picks the 35 highest by momentum.`,
  built:[{name:'Factors',value:'momentum + reversal'},{name:'Rebalance',value:'1/3 a day',parts:3},{name:'Daily turnover',value:'9%'},{name:'Annual cost',value:'1.1%'}],read:[],basis:['Backtest','after costs'],
  monthly:null,rolling:null,periods:{year:[period('2026','2026-01-02','2026-12-22','+14.8%','+4.8%','+10.0%','\u221212.0%'),period('2025','2025-01-02','2025-12-31','+24.3%','+17.7%','+6.6%','\u221225.4%')],month:[period('2026-12','2026-12-01','2026-12-22','\u22123.3%','\u22124.2%','+0.9%','\u22125.9%')]},spans:[{name:'1Y',line:YEAR},{name:'All',line:LINE}],...more});
const RUNS=strategy(RAN.book_task_id,'Trend Rebound',{state:'in_use',standing:'in use',forward:true,runs_as:RUNS_AS}),PASSED=strategy('task-2','Low volatility',{judged:{kind:'passed',tries:12,from:'2024-04-02',to:'2026-12-22'}}),BRIEF=strategy('task-3','Study of Dec 9',{periods:{year:[],month:[]},opened:SHORT,judged:{kind:'none',from:'2026-08-03',to:'2026-12-22'},spans:[]});

function reader({hash='#page=strategies',strategies=[RUNS],day=RAN,fail=null,companies=COMPANIES,work=[IN_LINE],forward=null}={}) {
  const now=value=>typeof value==='function'?value():value;
  const reads=[],c=makeContext({hash,body:async url=>{reads.push(url);if(url.startsWith('/api/workbench/strategies?')){if(fail?.())throw Error('fixture.unreadable: Not read.');return {status:'STRATEGIES',names:['Strategy','S&P 500'],strategies:now(strategies)};}if(url.startsWith('/api/strategy/watch')){if(work instanceof Error)throw work;return watched(url,await now(work));}if(forward&&url.startsWith('/api/research-update/automation'))return forward();return url.startsWith('/api/workbench/companies')?companies:url.startsWith('/api/workbench/company?')?COMPANY:recorded(url)||{};}}),p=c.probe;
  p.Data.today=()=>({value:day,error:null,loading:false});c.queueMicrotask=queueMicrotask;c.patchMain=()=>{};p.readRoute();
  const page=()=>String(p.LiveViews.page()),act=async(action,on='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);await settle();};
  return {c,p,page,reads,act,word:(key,slots)=>words(vm.runInContext('t',c)('workbench.page.'+key,slots)),open:async()=>{page();await settle();page();await settle();return page();}, // its days are asked for once it is known which one runs
    press:async(action,on)=>{await act(action,on);page();await settle();return page();}};
}
/* The strategy in view, under those at work. */
const viewed=markup=>markup.slice(markup.indexOf('<header class="page-title"'));
const partOf=(markup,name)=>markup.split(`data-part="${name}"`)[1]?.split('</section>')[0]||'',plotOf=markup=>markupNodes(partOf(markup,'line')).find(n=>n.attrs['data-plot']).attrs['data-plot'];
const said=(figures)=>figures.map(one=>one.name+' '+one.value).join(' ');
const pressed=(markup,action)=>markupNodes(markup).filter(n=>n.attrs['data-action']===action).map(n=>[n.attrs['data-value'],n.attrs['aria-pressed']]);
const ways=markup=>markupNodes(markup).filter(n=>n.tag==='a'&&hasClass(n,'table-open')).map(n=>new URLSearchParams(n.attrs.href.slice(1)));

run('workbench_strategies',async()=>{
  await check('it opens on the strategy that runs: how it was judged and its days beside its name, what it does in words, its figures',async()=>{
    const r=reader({strategies:[PASSED,RUNS]}),markup=await r.open(),text=words(viewed(markup));
    assert.ok(text.startsWith('Trend Rebound in use Not assessed 2024-04-02 to 2026-12-22 Backtest \u00b7 after costs'),text);
    assert.ok(text.includes(RUNS.said+' Annual 22.3% S&P 500 14.8% Excess +7.5%'),text);
    assert.deepEqual(figuresOf(markup)[0],['Annual','22.3%','S&P 500 14.8%'],'each figure beside the index\'s own');
    assert.ok(markup.includes('data-tip="What Sharpe means"'),'what a term means is on its hover');
    const about=words(markup.split('class="panel-about">')[1].split('</aside>')[0]);assert.ok(about.includes(said(RUNS.built))&&about.includes('Copy the reference'),about);assert.ok(pressed(markup,'copy-text').some(([id])=>id===RUNS.key));
    assert.deepEqual(figuresOf(markup).map(([name])=>name),['Annual','Excess','Sharpe','Max drawdown'],'what trading takes stands with its rule');
    assert.equal(r.reads.filter(url=>url.includes('strategies')).length,1,'one read of the strategies');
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
  await check('a strategy file stands beside its own list with its judge\'s word, and two that stand beside different things say so in the table',async()=>{
    const FILE=strategy('try-9','Calm names',{state:'stopped',standing:'stopped',file:true,against:'Equal-weight benchmark',read:[{name:"Members' days with a price",value:'93.8%'},{name:'Prices missing for',value:'ATVI, SPLK'}],judged:{word:'better',from:'2024-04-02',to:'2026-12-22'},at_costs:[[2,0.061],[3,0.048]].map(([times,yearly])=>({times,basis_points_a_side:5*times,lead:{yearly,error:0.019}})),since_written:{written:'2026-12-01',sessions:16,judged:15,needed:504}}),r=reader({hash:'#page=strategies&strategy=try-9',strategies:[RUNS,FILE]}),markup=await r.open(),text=words(viewed(markup)),kept=(all)=>rowsOf(all,'strategies').map(cells=>cells.filter(cell=>['S&P 500',FILE.against].includes(cell)));
    assert.ok(text.startsWith('Calm names stopped '+r.word('judged_passed')),text);
    assert.ok(words(markup.split('data-part="line"')[1].split('</section>')[0]).includes(FILE.against),'its course is beside its list');
    assert.deepEqual(kept(markup),[['S&P 500'],[FILE.against]]);
    const beside=(all)=>words(all.split('class="panel-about">')[1].split('</aside>')[0]);
    for(const fact of [r.word('tries_dearer'),'+6.1%','+4.8%',r.word('tries_since'),'16','504',said(FILE.read)])assert.ok(beside(markup).includes(fact),fact+' beside its verdict: '+beside(markup));
    assert.ok(markup.includes(r.word('tries_since_tip',{day:'2026-12-01'}).replaceAll("'",'&#39;')),'the day its file is known from stands with what the count is of');
    assert.ok(!beside(await reader({strategies:[RUNS]}).open()).includes(r.word('tries_robust')),'an installed strategy has no such verdict');
    const own=markupNodes(markup).filter(n=>n.tag==='a').map(n=>new URLSearchParams((n.attrs.href||'').slice(1))).find(to=>to.get('page')==='portfolio');assert.deepEqual([own.get('strategy'),own.get('book'),own.get('performance')],['try-9',null,null],'what it holds is asked by its own ID: it has no saved book');
    assert.deepEqual(kept(await reader({strategies:[RUNS,PASSED]}).open()),[[],[]],'where all stand beside the same, no column says it');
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
    assert.equal(markupNodes(partOf(markup,'line')).filter(n=>hasClass(n,'plot-part')).length,2,'how far each stood below its own peak stands under the lines');
    const said=markup=>{const part=markup.split('data-part="line"')[1].split('</section>')[0];return [words(part.split('class="card-led"')[1].split('</p>')[0].replace(/^[^>]*>/,'')),...[...part.matchAll(/<small class="plot-ended[^>]*>([^<]*)</g)].map(([,name])=>words(name)),words((part.split('<figcaption>')[1]?.split('</figcaption>')[0]||'').replace(/<span class="plot-names[^]*?<\/span><\/span>/,''))];};
    assert.deepEqual(said(markup),['+30.0% '+r.word('strategies_ahead')+' \u00b7 Trend Rebound +70.0% \u00b7 S&P 500 +40.0%','Trend Rebound','S&P 500','0.0%',''],'over it how far it is ahead and what each came to, at each line\'s end its name; how it was judged over them stands beside its name');
    assert.deepEqual(markupNodes(partOf(markup,'line')).filter(n=>hasClass(n,'plot-name')).length,1);assert.ok(words(partOf(markup,'line').split('class="plot-part"')[2].replace(/^[^>]*>/,'')).startsWith('Drawdown 0%'),'the falls have their own name over their own scale');
    assert.deepEqual(said(await r.press('strategy-span','1Y')),['+14.4% '+r.word('strategies_ahead')+' \u00b7 Trend Rebound +41.7% \u00b7 S&P 500 +27.3%','Trend Rebound','S&P 500','0.0%','Not assessed 2025-06-02 to 2026-12-22 Backtest \u00b7 after costs'],'a shorter span is judged over its own days');
    assert.deepEqual(said(await r.press('strategy-span','ran')),['+1.0% '+r.word('strategies_ahead')+' \u00b7 Trend Rebound +1.2% \u00b7 S&P 500 +0.2%','Trend Rebound','S&P 500','0.0%','Not assessed 2026-12-20 to 2026-12-22'],'the days it ran are no backtest');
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
    const shut=Array.from({length:240},(_,i)=>[new Date(Date.UTC(2025,0,1+3*i)).toISOString().slice(0,10),i===200?0.5:0.44+0.02*(i%2),i%2?0.62:0.3]);assert.deepEqual(await marks(['2024-12-28',0,0],...shut),[],'where every side of its dot has a line the pointer says it');
  });
  await check('two pictures say how steadily it was ahead: every month\'s excess, and the year up to each day; one too young for either has none',async()=>{
    const month=(key,excess)=>({...period(key,key+'-02',key+'-28','+1.0%','+0.5%',(excess<0?'\u2212':'+')+Math.abs(excess)+'%','0.0%'),amounts:{ours:0.01,excess:excess/100}});
    const steady={...RUNS,monthly:{value:'+0.3%',note:'a month on average \u00b7 worst \u22122% in 2026-11'},rolling:{value:'76%',note:'of days ahead \u00b7 worst \u22124.5%',days:['2026-12-21','2026-12-22'],values:[0.08,0.095]},periods:{...RUNS.periods,month:[month('2026-12',1),month('2026-11',-2),month('2026-10',2)]}};
    const r=reader({strategies:[steady]}),markup=await r.open(),card=name=>words(markup.split(`data-part="${name}"`)[1].split('</section>')[0].replace(/^[^>]*>/,''));
    assert.ok(card('months').startsWith('Excess by month +0.3% a month on average \u00b7 worst \u22122% in 2026-11'),card('months'));assert.ok(card('months').endsWith('2026-10 2026-11 2026-12'),'the oldest first');
    assert.deepEqual(markupNodes(markup).filter(n=>hasClass(n,'plot-bar')).map(n=>/is-(gain|loss)/.exec(n.attrs.class)[1]),['gain','loss','gain']);
    assert.ok(card('rolling').startsWith('Rolling one-year excess 76% of days ahead \u00b7 worst \u22124.5%'),card('rolling'));
    assert.deepEqual(markupNodes(markup).filter(n=>hasClass(n,'page-card')).map(n=>n.attrs['data-part']),['since','line','holds','recent','months','rolling','periods'],'how it has gone since, its course, what it holds beside what it did last, how steadily it was ahead, and what each year came to');
    assert.deepEqual([...markup.matchAll(/<div class="page-cards is-(?:led|halves)">|data-part="(since|holds|recent|months|rolling|line)"|class="panel-about"/g)].map(([whole,part])=>part||(whole.includes('about')?'facts':'row')),['row','since','line','facts','row','holds','recent','row','months','rolling'],'what it is stands beside its course and how it has gone since, and what follows takes the whole width, two in a row');
    const young=await reader().open();for(const none of ['months','rolling'])assert.ok(!young.includes(`data-part="${none}"`),none);
  });
  await check('the day read on the picture says its date and where each line stands beside it; a span drawn over it says what its days came to, and lets go',async()=>{
    const r=reader(),markup=await r.open(),{Chart}=r.p,id=plotOf(markup);
    const tip={innerHTML:''},said={innerHTML:''},drawn={},plot={dataset:{plot:id},style:{setProperty:(name,value)=>{drawn[name]=value;}},toggleAttribute:(name,on)=>{plot[name]=on;},querySelector:()=>tip,closest:selector=>selector==='[data-plot]'?plot:{querySelector:()=>said}};
    const key=(name,shiftKey=false)=>assert.ok(Chart.keys({key:name,shiftKey,target:plot}));
    key('ArrowLeft');assert.equal(words(tip.innerHTML),'2025-06-02 Trend Rebound +20.0% S&P 500 +10.0% Excess +10.0% Drawdown 0.0%');
    assert.deepEqual([drawn['--plot-at'],plot.dataset.side],['50.00%','after']);assert.ok(parseFloat(drawn['--plot-0-1'])<parseFloat(drawn['--plot-0-0']),'a dot on each line, the higher line higher');
    key('ArrowRight',true);assert.equal(words(said.innerHTML),'2025-06-02 \u2013 2026-12-22 Trend Rebound +41.7% S&P 500 +27.3% Excess +14.4% Max drawdown 0.0%');assert.deepEqual([drawn['--span-from'],drawn['--span-to'],plot['data-chosen']],['50.00%','100.00%',true]);
    key('ArrowLeft');assert.equal(words(said.innerHTML),'','read on without Shift, it lets the span go');assert.equal(plot['data-chosen'],false);
  });
  await check('a day it ran with an update leads to what it held; one of its backtest leads nowhere',async()=>{
    const r=reader(),told=markup=>{
      const id=plotOf(markup),tip={innerHTML:''},plot={dataset:{plot:id},style:{setProperty:()=>{}},toggleAttribute:()=>{},querySelector:()=>tip,closest:selector=>selector==='[data-plot]'?plot:{querySelector:()=>({innerHTML:''})}},ways=[];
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
    assert.deepEqual(ways(viewed(markup)).map(to=>to.get('strategy')).filter(Boolean),[RUNS.key,'task-2','task-3']);
    r.c.setRoute('#page=strategies&strategy=task-3');const brief=words(viewed(r.page()));assert.ok(brief.startsWith('Study of Dec 9 saved Not assessed 2026-08-03 to 2026-12-22'),brief);
    assert.ok(brief.includes('Return +3.1% Excess +0.4%'),'what the days came to stands in the yearly figures\' place');
    r.p.DataTable.tick('strategies','task-3',true);r.p.DataTable.tick('strategies',RUNS.key,true);
    await r.act('strategies-compare',markupNodes(r.page()).find(n=>n.attrs['data-action']==='strategies-compare').attrs['data-value']);
    assert.deepEqual(['page','kind','chosen'].map(key=>q(r.c).get(key)),['alpha-compare','strategies','task-3,'+RUNS.key]);
  });
  await check('from the line on how it has gone in use, and from its card, one press opens what each day came to; before a day has run there is none',async()=>{
    for(const work of [FEW,IN_LINE]){
      const r=reader({work:[work]}),markup=await r.open(),own=markup.split('data-part="since"')[1].split(work===FEW?'</div>':'</section>')[0];
      assert.ok(own.includes('data-action="strategy-days"'),words(own));
      let shown='';r.c.jumpTo=place=>{shown=place;};const days=await r.press('strategy-days');
      assert.deepEqual(pressed(days,'strategy-by').filter(([,on])=>on==='true'),[['day','true']]);assert.equal(shown,'[data-part="periods"]');assert.ok(rowsOf(days,'day').length>1);
    }
    assert.ok(!(await reader({strategies:[PASSED],work:[]}).open()).includes('strategy-days'));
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
    const none=await reader({strategies:[],work:[]}).open(),copy=markupNodes(none).find(n=>n.attrs['data-action']==='copy-text').attrs['data-value'];
    assert.equal(words(none),`No strategies Tell your agent ${copy} Copy`);
    assert.ok(!none.split('section-empty')[1].split('</p>')[0].includes('<svg'),'and no picture');
  });
  await check('while they are read the page stands in its own form: its pictures named, and grey where a name or a figure will stand',()=>{
    const markup=reader().page(),nodes=markupNodes(markup),grey=nodes.filter(n=>hasClass(n,'ph')).length;
    assert.deepEqual(nodes.filter(n=>n.attrs['data-part']).map(n=>n.attrs['data-part']),['line','holds','recent','months','rolling']);assert.equal(nodes.filter(n=>hasClass(n,'page-stat')).length,5);assert.equal(grey,2+5*3+5*5+8*2,'its name, its sentence, each figure\'s three lines, each picture\'s five and each fact\'s two');
  });
  /* ---- those at work, each beside its own history ---- */
  const LOW=strategy('task-8','Low volatility 50',{state:'in_use',standing:'in use',forward:true,runs_as:'low'}),FILE_RUNS=strategy('try-9','Calm names',{state:'in_use',standing:'in use',forward:true,file:true,against:'Equal-weight benchmark',runs_as:'file.calm'});
  const told=markup=>markup.replace(/<button[^>]*strategy-days[^]*?<\/button>/g,''); // the way to each day apart
  const as=(one,id)=>({...one,strategy_package_id:id}),cardOf=(markup,name)=>words(partOf(told(markup),name).replace(/^[^>]*>/,'').replace(/<figure[^]*?<\/figure>/g,' '));
  const lineOf=markup=>words((told(markup).split('<div class="page-said" data-part="since">')[1]||'').split('</div>')[0]),cards=markup=>markupNodes(markup).filter(n=>hasClass(n,'page-card')).map(n=>n.attrs['data-part']);
  const zh=r=>{vm.runInContext("I18N.set('zh-CN');",r.c);return r;},amber=markup=>markupNodes(markup).filter(n=>hasClass(n,'state-mark')&&hasClass(n,'is-watch')).length;
  await check('two or more at work stand in one list under the course of the one in view, the one below its history before the rest with the one amber mark, each with its days, its last month in its range, its fall and its state',async()=>{
    const four=[as(IN_LINE,'low'),BELOW,as(FEW,'file.calm'),as(UNREAD,'gone')],held={strategies:[RUNS,LOW,FILE_RUNS,PASSED],work:four},markup=await reader(held).open(),table=partOf(markup,'at_work');
    assert.ok(markup.indexOf('data-part="line"')<markup.indexOf('data-part="at_work"')&&markup.indexOf('data-part="at_work"')<markup.indexOf('data-part="holds"'),'so that its course stands as high with five as with one');
    assert.deepEqual(rowsOf(markup,'at_work'),[['Trend Rebound','24','+1.3%','\u22123.0% to +5.0%','\u22121.8%','\u221225.2%','Warning threshold first crossed on 2026-12-18 in settled results'],['Low volatility 50','24','+1.3%','\u22123.0% to +5.0%','\u22121.8%','\u221225.2%','In line with its history'],['Calm names','4','+1.3%','\u2013','\u22121.8%','\u221225.2%','Under 20 days'],['gone','\u2013','\u2013','\u2013','\u2013','\u2013','The history this strategy was put to work on is no longer in the workspace.']]);
    assert.deepEqual([amber(table),/is-(?:loss|failed|bad)|class="loss"/.test(table)],[1,false],'one mark, and no red for a state');
    assert.deepEqual(ways(table).map(to=>to.get('strategy')),[RUNS.key,'task-8','try-9','gone'],'a press opens it, one without a backtest by the name it runs as');
    assert.deepEqual(rowsOf(await zh(reader(held)).open(),'at_work').map(cells=>cells.at(-1)),['已结算结果中，异常指标于 2026-12-18 首次超出界限','\u4e0e\u5386\u53f2\u8868\u73b0\u4e00\u81f4','\u4e0d\u8db3 20 \u5929','\u5de5\u4f5c\u533a\u91cc\u5df2\u7ecf\u6ca1\u6709\u8fd9\u4e2a\u7b56\u7565\u4e0a\u7ebf\u524d\u7684\u5386\u53f2\u3002']);
    assert.equal(rowsOf(markup,'strategies').length,4,'the table of every strategy stays under it');
    const young=await reader({strategies:[RUNS,LOW],work:[NO_DAY,as(NO_DAY,'low')]}).open();assert.deepEqual(rowsOf(young,'at_work'),[['Trend Rebound','0','\u221225.2%','Under 20 days'],['Low volatility 50','0','\u221225.2%','Under 20 days']],'and no column that none of them fills');
  });
  await check('opened, its excess runs in its usual range with the day it fell short marked, and its fall beside the deepest of its history, before the backtest',async()=>{
    const r=reader({work:[BELOW]}),markup=await r.open(),since=partOf(markup,'since');
    assert.deepEqual(r.reads.filter(url=>url.startsWith('/api/strategy/watch')),['/api/strategy/watch','/api/strategy/watch?strategy_package_id='+RUNS_AS],'one answer, with the days of the one opened');
    assert.ok(markup.indexOf('data-part="since"')<markup.indexOf('data-part="line"'));
    assert.ok(cardOf(markup,'since').startsWith('Performance in use \u22123.1% '+r.word('watch_below',{day:'2026-12-18'})));
    assert.ok(words(since).includes(r.word('watch_estimated_start',{day:'2026-12-17'})));
    assert.ok(words(since).includes(r.word('watch_recent_in_range')));
    assert.ok(words(since).includes(r.word('watch_estimate_evidence')));
    const range=markupNodes(since).find(n=>hasClass(n,'plot-usual'));assert.equal(range.attrs.d.split('L').length,8,'the range of each day, there and back');assert.ok(range.attrs.d.match(/ -?[\d.]+/g).map(Number).every(y=>y>=0&&y<=300),'and none of it past the picture: '+range.attrs.d);
    assert.ok(words(since).includes(r.word('watch_from',{day:'12-17'})));assert.match(since,/class="plot-since" style="left:33\.33%"/);
    const key=markupNodes(since).find(n=>hasClass(n,'hint'));assert.ok(words(since).endsWith('Usual range vs. S&P 500 with dividends'),words(since));
    assert.ok(words(markup.split('class="panel-about"')[1].split('</aside>')[0]).includes([r.word('watch_since'),r.word('watch_days'),'24',r.word('watch_month'),'+1.3%',r.word('watch_range_word'),r.word('watch_range',{low:'\u22123.0%',high:'+5.0%'})].join(' ')),'what a list would say of it stands among its facts');assert.equal(key.attrs['data-tip'],"Usual range: of the whole excess since it went into use, where eight in ten stand. Status: whether each day's excess has lately kept below the average of its history.",'the two are told apart where the ground is named');
    const fall=since.split('class="plot-part"')[2];assert.ok(words(fall.replace(/^[^>]*>/,'')).startsWith(r.word('watch_fall_since')+' \u00b7 '+r.word('watch_fall_note')),'its fall in a lower field: '+words(fall));assert.ok(words(fall).includes(r.word('watch_deepest_is',{value:'\u221225.2%'}))&&fall.includes('class="plot-mark"')&&/plot-ended[^>]*>\u22121\.8%</.test(fall));assert.ok(!fall.includes('plot-usual'));
    const tip={innerHTML:''},plot={dataset:{plot:markupNodes(since).find(n=>n.attrs['data-plot']).attrs['data-plot']},style:{setProperty(){}},querySelector:()=>tip,closest:()=>plot};r.p.Chart.keys({key:'ArrowLeft',target:plot});
    assert.equal(words(tip.innerHTML),'2026-12-18 Excess \u22122.0% Usual range \u22121.7% to +2.0% Drawdown \u22122.0%');
    assert.match(partOf(await reader({work:[{...BELOW,below_since:'2026-12-16'}]}).open(),'since'),/class="plot-since" style="left:0\.00%"/,'one that fell short from its first day is marked there');
    const usual=await reader().open();assert.equal(cardOf(usual,'since'),'Performance in use \u22123.1% 24 days in use, in line with its history');assert.ok(usual.includes('plot-usual')&&!partOf(usual,'since').includes('plot-since'),'its line may stand under the range and its state be in line: no day is marked');
    const chinese=zh(reader({work:[BELOW]})), chineseCard=cardOf(await chinese.open(),'since');
    assert.ok(chineseCard.startsWith(chinese.word('watch_since')+' \u22123.1% '+chinese.word('watch_below',{day:'2026-12-18'})));
    assert.ok(chineseCard.includes(chinese.word('watch_recent_in_range')));
  });
  await check('under twenty days it has one line under its name and no card: what its days came to, against what, and from which day its history counts; with none that counts, why the others do not',async()=>{
    const few=await reader({work:[FEW]}).open();assert.equal(lineOf(few),'Performance in use \u00b7 Excess \u22123.1% vs. S&P 500 with dividends \u00b7 Drawdown now \u22121.8% \u00b7 4 days in use; compared with its history from day 20 \u00b7 Deepest historical drawdown \u221225.2%');
    assert.deepEqual([few.includes('data-part="at_work"'),cards(few)[0]],[false,'line'],'its course is the first card, and one alone has no list');
    assert.ok(few.indexOf('class="page-said"')<few.indexOf('data-part="since"')&&few.indexOf('data-part="since"')<few.indexOf('class="page-strip'),'after what it does, and before its figures');
    const r=reader({work:[FIRST]}),first=lineOf(await r.open()).split(' \u00b7 ');assert.deepEqual(first.slice(1),[r.word('watch_excess')+' +0.4% '+r.word('watch_against_sp500_with_dividends'),r.word('watch_fall')+' 0.0%',r.word('watch_few_days',{n:1,needed:20}),r.word('watch_deepest_fall',{value:'\u221225.2%'})]);
    const none=await reader({work:[NO_DAY]}).open();assert.equal(lineOf(none),'Performance in use \u00b7 No day counted yet; compared with its history from day 20 \u00b7 Deepest historical drawdown \u221225.2% \u00b7 Not counted: 2 filled in afterwards \u00b7 1 without a benchmark price \u00b7 3 without a review \u00b7 1 not settled');
    assert.ok(lineOf(await zh(reader({work:[FEW]})).open()).endsWith('\u4e0a\u7ebf 4 \u5929\uff0c\u6ee1 20 \u5929\u540e\u4e0e\u5386\u53f2\u8868\u73b0\u5bf9\u7167 \u00b7 \u5386\u53f2\u6700\u5927\u56de\u64a4 \u221225.2%'));
  });
  await check('one that cannot be read gives its reason in words, and a file stands against its own list',async()=>{
    const markup=await reader({work:[UNREAD]}).open(),under=words(viewed(markup).split('class="page-strip')[0]);assert.ok(under.includes("This strategy's results in use cannot be read The history this strategy was put to work on is no longer in the workspace."),under);
    assert.equal(cards(markup)[0],'line','and its backtest stands');
    const r=reader({strategies:[FILE_RUNS],work:[{...as(IN_LINE,'file.calm'),benchmark:'ITS_LIST_HELD'}]});assert.ok(words(partOf(await r.open(),'since')).includes(r.word('watch_range_word')+' '+r.word('watch_against_its_list_held')));
    assert.ok(r.reads.includes('/api/strategy/watch?strategy_package_id=file.calm'),'asked for by the name it runs as');
  });
  await check('one at work stands by its own answer where no backtest is there or none was read, by its name and with its reason, and the page does not say there are none',async()=>{
    const [id,{title}]=Object.entries(reader().c.LABELS).find(([,label])=>label.kind==='strategy'),said=async more=>{const r=reader({work:[as(UNREAD,id),as(UNREAD,'file.calm')],...more}),markup=await r.open();return [r,markup,rowsOf(markup,'at_work')];},reason='The history this strategy was put to work on is no longer in the workspace.';
    for(const more of [{strategies:[]},{fail:()=>true}]) { const [r,markup,rows]=await said(more);assert.deepEqual(rows.map(row=>[row[0],row.at(-1)]),[[title,reason],['file.calm',reason]],'an installed one by its title, a file by the name it runs as');assert.ok(!words(markup).includes(r.word('strategies_none')),words(markup));assert.deepEqual(ways(markup).map(one=>one.get('strategy')),[id,'file.calm'],'each by its own id'); }
    const [r,both]=await said({strategies:[],work:Error('fixture.unreadable: Not read.')});assert.ok(cardOf(both,'at_work').includes(r.word('watch_not_read'))&&pressed(both,'watch-again').length===1,'nor is it silent where that answer was not read');
    assert.deepEqual([...(await said({fail:()=>true,work:[as(BELOW,id)]}))[0].p.LiveStrategies.below()].map(one=>one.name),[title],'and Overview names one below its history');
  });
  await check('one below its history whose backtest cannot be read opens as itself, never as another, from the first page as from the table',async()=>{
    const lone='file.calm',low=as(BELOW,lone),answers={strategies:[RUNS,PASSED],work:[IN_LINE,low]},row=reader(answers);await row.open();
    const [named]=row.p.LiveStrategies.below();assert.deepEqual([named.name,named.way.page,named.way.extra.strategy],[lone,'strategies',lone]);
    for(const strategies of [answers.strategies,[]]) for(const lang of ['en','zh-CN']) { const r=reader({...answers,strategies,hash:'#page=strategies&strategy='+lone});if(lang!=='en')zh(r);await r.open();const markup=await r.open(),text=words(viewed(markup));
      assert.ok(text.startsWith(lone+' '+r.word('strategies_in_use')+' ')&&text.includes(r.word('strategies_no_backtest')),lang+': '+text.slice(0,200));for(const part of ['line','holds','recent'])assert.ok(!markup.includes(`data-part="${part}"`),'nothing of another strategy: '+part);
      assert.equal(new URLSearchParams(vm.runInContext('shownAddress()',r.c)).get('strategy'),lone,'and the Host is told the one it shows');
      assert.ok(partOf(markup,'since').includes('plot-usual')&&r.reads.includes('/api/strategy/watch?strategy_package_id='+lone),'its own days in use'); }
    const failed=await reader({...answers,work:Error('fixture.unreadable: Not read.'),hash:'#page=strategies&strategy='+lone}).open();assert.ok(pressed(failed,'watch-again').length===1&&!failed.includes('data-part="line"'),'nor another where it is not known whether it runs');
    const early=await reader({strategies:[PASSED],work:new Promise(()=>{}),hash:'#page=strategies&strategy='+lone}).open();assert.ok(early.includes('aria-busy="true"')&&!words(early).includes('Low volatility'),'nor for a moment, while that is asked');
    for(const [strategies,others] of [[[RUNS,PASSED],2],[[PASSED],1],[[],0]]) { const r=reader({...answers,strategies,hash:'#page=strategies&strategy=file.gone'}),markup=viewed(await r.open()),text=words(markup);
      assert.ok(text.startsWith('file.gone ')&&text.includes(r.word('strategies_not_at_work')),'one that runs no more is still the one asked for: '+text.slice(0,160));assert.ok(!markup.includes('data-part="line"'));assert.equal(pressed(markup,'strategy-choose').length,others,'the others are there to choose'); }
  });
  await check('the only one at work is what the page opens on though another alone has a backtest to read; with that one asked for it stands in a list there, and an answer not read is said on either',async()=>{
    const lone='file.calm',held={strategies:[PASSED,BRIEF]},opened=async(work,more={})=>{const r=reader({...held,work,...more});await r.open();return [r,await r.open()];};
    for(const [row,part] of [[as(BELOW,lone),'plot-usual'],[as(FEW,lone),'page-said'],[as(UNREAD,lone),"cannot be read"]]) { const [r,markup]=await opened([row]);
      assert.ok(words(viewed(markup)).startsWith(lone+' ')&&markup.includes(part),part+': '+words(viewed(markup)).slice(0,160));assert.ok(!markup.includes('data-part="line"')&&!markup.includes('data-part="at_work"'),'nothing of another strategy, and no list of one');
      assert.equal(new URLSearchParams(vm.runInContext('shownAddress()',r.c)).get('strategy'),lone);assert.equal(pressed(markup,'strategy-choose').length,2,'the others are there to choose'); }
    const [old,mature]=await opened([as(IN_LINE,lone)]);assert.ok(words(mature.split('class="panel-about"')[1]).includes(old.word('watch_month')+' +1.3%'),'and what a list would say of it');
    const [,asked]=await opened([as(BELOW,lone)],{hash:'#page=strategies&strategy=task-2'});assert.ok(words(viewed(asked)).startsWith('Low volatility'));assert.deepEqual(rowsOf(asked,'at_work').map(row=>[row[0],row.at(-1)]),[[lone,'Warning threshold first crossed on 2026-12-18 in settled results']]);
    const [,known]=await opened([IN_LINE],{strategies:[RUNS,PASSED],hash:'#page=strategies&strategy=task-2'});assert.ok(!known.includes('data-part="at_work"'),'one the page can choose needs no list');
    const lost={work:Error('fixture.unreadable: Not read.')},[r,unread]=await opened(null,lost);assert.ok(cardOf(unread,'at_work').includes(r.word('watch_not_read')));
    const early=reader({...held,work:new Promise(()=>{})}),first=await early.open();assert.ok(first.includes('aria-busy="true"')&&!words(first).includes('Low volatility'),'nor another for a moment, while that is asked');
  });
  await check('one that is stopped leaves the page it stands open on, though no Task says so; while nothing is stopped nothing is asked again',async()=>{
    let runs=[RUNS],work=[BELOW];const forward=()=>({status:'DISABLED',runs_forward:runs.map(one=>({strategy_package_id:one.runs_as,status:'ACTIVE'}))});
    for(const hash of ['#page=strategies','#page=overview']) { runs=[RUNS];work=[BELOW];const saved=()=>runs.length?runs:[{...RUNS,forward:false,runs_as:null,state:'saved',standing:'saved'}],r=reader({hash,strategies:saved,work:()=>work,forward}),asked=()=>r.reads.filter(url=>/strategy\/watch|workbench\/strategies/.test(url)).length,tick=async()=>{await r.p.Settings.observeUpdate();await settle();};
      await r.open();await tick();await r.open();const before=asked();assert.equal([...r.p.LiveStrategies.below()].length,1);await tick();await r.open();assert.equal(asked(),before,hash);
      runs=[];work=[];await tick();const after=await r.open();assert.ok(asked()>before,hash);assert.equal([...r.p.LiveStrategies.below()].length,0,'it is not said to be at work: '+hash);if(hash.endsWith('strategies'))assert.ok(!after.includes('data-part="since"')&&words(viewed(after)).startsWith('Trend Rebound saved'),words(viewed(after)).slice(0,120));
      // stopped, or put to work, after the lists were read and before the schedule first answered: each is read once more, and no more than once
      for(const starts of [false,true]) { runs=starts?[]:[RUNS];work=starts?[]:[BELOW];const early=reader({hash,strategies:saved,work:()=>work,forward}),reads=()=>early.reads.filter(url=>/strategy\/watch|workbench\/strategies/.test(url)).length,pass=async()=>{await early.p.Settings.observeUpdate();await settle();return early.open();};
        await early.open();runs=starts?[RUNS]:[];work=starts?[BELOW]:[];const seen=await pass();assert.equal([...early.p.LiveStrategies.below()].length,starts?1:0,hash+(starts?' started':' stopped'));if(hash.endsWith('strategies'))assert.equal(seen.includes('data-part="since"'),starts);
        const settled=reads();await pass();await pass();assert.equal(reads(),settled,'and then left alone'); } }
  });
  await check('a narrow page has the month\'s usual range under its excess and the deepest of its history under its fall; one without either has no line for it',async()=>{
    const two=(...work)=>reader({strategies:[RUNS,LOW],work}),none=as(UNREAD,'low'),under=markup=>partOf(markup,'at_work').split('<tbody')[1].split(/<td[^>]*>/).slice(1).map((cell,at)=>[at,/<span class="table-under is-narrow is-early">([^]*?)<\/span>/.exec(cell)?.[1]]).filter(([,one])=>one).map(([at,one])=>[at,words(one)]);
    const r=two(BELOW,none);assert.deepEqual(under(await r.open()),[[2,r.word('watch_range_word')+' '+r.word('watch_range',{low:'\u22123.0%',high:'+5.0%'})],[4,r.word('watch_deepest_is',{value:'\u221225.2%'})]]);
    assert.deepEqual([under(await two(FEW,none).open()).length,under(await two(UNREAD,none).open()).length],[1,0]);
  });
  await check('one whose day the schedule could not run says why under its name, in the refusal\'s own words in either language',async()=>{
    const day=(failure_code,detail)=>({observed_at:'2026-12-26T22:30:00+00:00',outcome:{status:'REFUSED',failure_code,detail}}),moved='research_update.binding_changed';
    const said=markup=>lineOf(markup),with_=(row)=>reader({work:[{...IN_LINE,refused_day:row}]});
    const r=with_(day(moved+':score_inputs','')),line=said(await r.open());assert.ok(line.startsWith('Daily update not run: The update was planned on bindings that have changed since'),line);
    const own=said(await zh(with_(day(moved,''))).open());assert.ok(own.startsWith('\u6bcf\u65e5\u66f4\u65b0\u672a\u6267\u884c\uff1a\u8fd9\u6b21\u66f4\u65b0'),own);
    assert.equal(said(await with_(day('a.code_of_its_own','It waits for the earlier day.')).open()),'Daily update not run: It waits for the earlier day.');
    const list=day('research_update.list_not_published:2026-08-10','');list.outcome.cause=moved;const told=said(await with_(list).open());
    assert.ok(told.startsWith('The positions of 2026-08-10 are made.')&&told.includes('bindings that have changed'),told); // its day ran: the list alone waits, and what refused it follows
    assert.equal(said(await reader().open()),'','and nothing where its days run');
    const refused=day('a.code_of_its_own','It waits for the earlier day.');assert.ok(said(await reader({work:[{...FEW,refused_day:refused}]}).open()).endsWith('\u00b7 Deepest historical drawdown \u221225.2% \u00b7 Daily update not run: It waits for the earlier day.'));
    const two=await reader({strategies:[RUNS,LOW],work:[IN_LINE,{...as(IN_LINE,'low'),refused_day:refused}]}).open();assert.equal(words(/<span class="table-under" data-tip="@overflow">([^]*?)<\/span>/.exec(partOf(two,'at_work'))[1]),'Daily update not run: It waits for the earlier day.','and in the list under the one it is of');
  });
  await check('with none at work neither stands, and one that does not run has no such cards',async()=>{
    const none=reader({strategies:[PASSED,BRIEF],work:[]}),markup=await none.open();for(const part of ['at_work','since'])assert.ok(!markup.includes(`data-part="${part}"`),part);
    assert.ok(!none.reads.some(url=>url.includes('strategy_package_id')));
    const other=await reader({hash:'#page=strategies&strategy=task-2',strategies:[RUNS,PASSED]}).open();assert.ok(!other.includes('data-part="at_work"')&&!other.includes('data-part="since"'));
  });
  await check('while it is read its line is grey and those at work stand by name over grey, and one not read says so and is asked for again',async()=>{
    const slow=await reader({strategies:[RUNS,LOW],work:new Promise(()=>{})}).open();assert.ok(rowsOf(slow,'at_work')[0][0]==='Trend Rebound'&&partOf(slow,'at_work').includes('class="ph"')&&/^[^<]*><span class="ph"/.test(partOf(slow,'since')));
    const r=reader({work:Error('fixture.unreadable: Not read.')}),failed=await r.open();assert.ok(lineOf(failed).startsWith(r.word('watch_not_read'))&&pressed(failed,'watch-again').length===1,lineOf(failed));assert.ok(failed.includes('data-part="line"')&&!failed.includes('data-part="at_work"'));
    const both=await reader({strategies:[RUNS,LOW],work:Error('fixture.unreadable: Not read.')}).open();assert.ok(cardOf(both,'at_work').includes(r.word('watch_not_read')));
    const before=r.reads.length;await r.press('watch-again');assert.equal(r.reads.slice(before).filter(url=>url.startsWith('/api/strategy/watch')).length,2);
  });
  await check('one being read and one not read say so, and what was read is not lost',async()=>{
    const waiting=reader();assert.ok(words(waiting.page()).includes('Loading strategies'));await settle();
    let failing=true;const r=reader({fail:()=>failing}),text=words(await r.open());assert.ok(text.includes(vm.runInContext('t',r.c)('workbench.page.strategies_not_read'))&&text.includes('Try again'),text);
    failing=false;assert.ok(words(await r.press('strategies-again')).includes('Trend Rebound'));
  });
});

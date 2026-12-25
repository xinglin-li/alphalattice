// The research pages: a research's tries under the mark that rises with them, one try opened on the tries it came from, the few
// chosen beside one another, a factor study's factors, and the first page's card of the research tried last. The page's own
// scripts run over two small researches and one study; layout, colour and the pointer are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass} = require('./workbench_route_context.cjs');
const {RAN,RECORD,DAYS:CAME,line,words,rowsOf,figuresOf} = require('./workbench_day.cjs');
const {missing,countIn} = require('./page_lists.cjs');

const LUCK='cannot be told from luck',SHORT='the span is too short to tell',SPAN={from:'2017-12-22',to:'2025-12-18',todays_members:true};
const tried=(number,label,more)=>({number,trial:'try-'+number,label,idea:`Because of ${label}`,changed_from:null,asked_at:`2026-12-2${number}T15:00:00Z`,state:'completed',word:LUCK,word_today:LUCK,...more});
const scored=(t,yearly,mark,fall=-0.3)=>({...SPAN,t,mark,mark_today:2.83,lead:{yearly,error:yearly/t},deepest_fall:fall});
const TRIES=[
  tried(1,'Yearly winners',scored(1.08,0.054,1.66,-0.237)),
  tried(2,'Always invested',{...scored(1.66,0.082,1.98),changed_from:'try-1'}),
  tried(3,'Cheap names too',{...scored(2.95,0.083,2.15,-0.379),changed_from:'try-2',word:'better',word_today:'better'}),
  tried(4,'Half a year',{changed_from:'try-1',word:SHORT,word_today:SHORT,from:'2025-06-20',to:'2025-12-18',todays_members:false,lead:{over_the_span:0.021},deepest_fall:-0.05}),
  tried(5,'Broken file',{word:'did not run',word_today:'did not run',from:'2017-12-22',to:'2025-12-18',todays_members:true,failed:{what:'2017-12-22: it returned a number',change:'answer with shares'}}),
];
const research=(goal_id,title,tries,more)=>({goal_id,title,question:`Does ${title} beat its list?`,tried:tries.length,passed:1,passed_today:tries.filter(x=>x.word_today==='better').length,to_test:0,asked_at:tries.at(-1)?.asked_at,best:tries.find(x=>x.mark_today)||null,lesson:null,...more});
const WINNERS=research('winners','Momentum',TRIES,{to_test:1}),CALM=research('calm','Low volatility',TRIES.slice(0,2),{passed:0});
const whole=(row,tries)=>({...row,files_tried_in_all:18,to_test:row.to_test?[{idea:'Weigh by volatility',stated_at:'2026-12-24T15:00:00Z'}]:[],tries});
const DAYS=['2017-12-22','2021-06-30','2025-12-18'],YEARS=(last)=>[{year:2017,sessions:5,strategy:0.01},{year:2025,sessions:246,strategy:last}];
const came=(end,more)=>({came_to:[0,0.5,end],lead:0.05,yearly_return:0.2,deepest_fall:-0.3,years:YEARS(end/10),...more});
const HOLDS=[{factor:'mom_252_21',state:'passed',better:'high',ic:0.034,t:4.4,q:0.01,spread:0.012,spread_t:3.1,hit_rate:0.58,alike:['mom_126_21'],spans:[{from:'2020-01-02',to:'2020-12-31',ic:0.03,spread:0.01},{from:'2021-01-04',to:'2021-12-31',ic:-0.004,spread:-0.002}]}];
const FAILS=[['rev_5',0.9],['my_own_factor',-1.3],['vol_21',null]].map(([factor,t])=>({...HOLDS[0],factor,t,state:t===null?'short':'failed',better:'changes',ic:0.001,alike:[]}));
const STUDY={study:'study-1',goal_id:'which',title:'Which factors work',question:'Which of them still tell next month?',horizon:21,factors:4,ended_at:'2026-12-24T16:00:00Z'},OLDER={...STUDY,study:'study-0',title:null,question:null,factors:1,ended_at:'2026-12-20T16:00:00Z'};
const TEST={study:'study-1',horizon:21,from:'2020-01-02',to:'2021-12-31',todays_members:true,tested:53,passed:1,needed:3.71,factors:[...HOLDS,...FAILS]};
const strategy=(key,name)=>({key,name,state:'saved',standing:'saved',forward:false,opened:[],judged:{kind:'none',from:'2024-04-02',to:'2026-12-22'},said:'',built:[],basis:['Backtest','after costs'],spans:[{name:'All',line:line(['2024-04-02',0,0],['2026-12-22',0.7,0.4])}]});

/* A Host with these answers; `answers` changes one of them by the start of its path. */
function reader(hash,answers={}) {
  const reads=[],own={
    '/api/workbench/researches':{researches:[WINNERS,CALM]},'/api/experience-research?goal_id=winners':whole(WINNERS,TRIES),'/api/experience-research?goal_id=calm':whole(CALM,TRIES.slice(0,2)),
    '/api/workbench/compare?':{status:'COMPARED',days:DAYS,same_span:true,tries:[came(5,{t:2.95}),came(4,{t:1.66,lead:0.082})]},'/api/workbench/factors':{status:'FACTORS',studies:[STUDY,OLDER],running:0,test:TEST,papers_at:'https://papers.test/'},
    '/api/workbench/strategies?':{status:'STRATEGIES',names:['Strategy','S&P 500'],strategies:[strategy('book-1','Trend'),strategy('book-2','Calm')]},'/api/workbench/record':RECORD,'/api/workbench/history?':{status:'DAYS',days:CAME},...answers};
  const c=makeContext({hash,body:async url=>{reads.push(url);const path=Object.keys(own).filter(one=>url.startsWith(one)).sort((a,b)=>b.length-a.length)[0],answer=own[path];if(answer instanceof Error)throw answer;return answer||{};}}),p=c.probe;
  p.readRoute();
  const page=()=>String(p.LiveViews.page()),open=async()=>{for(let i=0;i<4;i++){page();await settle();}return page();};
  return {c,p,page,reads,open,own,in:(name)=>vm.runInContext(name,c),press:async(action,on)=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);await settle();return open();}};
}
const dots=markup=>markupNodes(markup).filter(n=>hasClass(n,'plot-spot'));
const ways=markup=>markupNodes(markup).filter(n=>n.tag==='a'&&n.attrs.href?.startsWith('#')).map(n=>new URLSearchParams(n.attrs.href.slice(1)));

run('workbench_tries',async()=>{
  await check('a research says how many it tried and how many pass, then its best try with what it came to and over which years',async()=>{
    const markup=await reader('#page=portfolio-studies').open(),over='2017\u20132025 \u00b7 survivorship bias';
    const asked=words(markup.split('tries-question">')[1].split('</p>')[0]);
    assert.equal(asked,WINNERS.question+' 2017-12 \u2013 2025-12 \u00b7 survivorship bias','beside the question the days that answered it, those of every try together');
    assert.deepEqual(figuresOf(markup),[['Tries','5','1 ideas not tried yet'],['Passed','1','none measured on later days yet'],['The best try','Cheap names too','t 2.95, needs 2.83'],['Excess a year','+8.3%',over],['Max drawdown','\u221237.9%',over]]);
  });
  await check('every try is a dot at its place, solid where it passes, and the table holds the same tries by their t value',async()=>{
    const r=reader('#page=portfolio-studies'),markup=await r.open(),every=dots(markup);
    assert.deepEqual(every.map(n=>[n.attrs['data-value'],hasClass(n,'is-passed')]),TRIES.map(x=>[x.trial,x.word_today==='better']));
    const [mark]=markup.match(/class="plot-level" d="[^"]*"/),key=markupNodes(markup).find(n=>hasClass(n,'is-key')&&hasClass(n,'is-level'));
    assert.equal(mark.split('L').length,3,'the mark ends at the last try that has one');
    assert.equal(key.attrs['data-tip'],r.in('t')('workbench.page.tries_counted',{mark:'2.83',n:'18'}),'and says how many tries raised it');
    assert.equal(every[2].attrs['aria-label'],'#3 Cheap names too Passed t value 2.95 Needs 2.83');
    assert.deepEqual(rowsOf(markup,'tries').map(row=>row.slice(0,4)),[['Cheap names too #3','Passed','+8.3%','2.95'],['Always invested #2','Not passed','+8.2%','1.66'],['Yearly winners #1','Not passed','+5.4%','1.08'],['Half a year #4','Too few days','+2.1% whole span','\u2013'],['Broken file #5','Failed to run','\u2013','\u2013']],'under a year its excess is the span\'s own, never a year\'s');
  });
  await check('each page of research holds its whole list',async()=>{
    for(const [name,hash] of [['portfolio-studies','#page=portfolio-studies'],['alpha-compare','#page=alpha-compare&kind=tries&goal=winners&chosen=try-3,try-2'],['factor','#page=factor']])
      assert.deepEqual(missing(name,countIn(markupNodes(await reader(hash).open()))),[],name);
  });
  await check('another research is one press away, and one that never passed says so by its count',async()=>{
    const r=reader('#page=portfolio-studies'),markup=await (await r.open(),r.press('research-choose','calm'));
    assert.equal(q(r.c).get('goal'),'calm');assert.deepEqual(figuresOf(markup).slice(0,2),[['Tries','2'],['Passed','0']]);
    assert.ok(!dots(markup).some(n=>hasClass(n,'is-passed')));
  });
  await check('a try opened stands after the tries it came from, with its own idea and both books by year',async()=>{
    const books=(part)=>({yearly_return:part,yearly_volatility:0.2,sharpe:1.19,deepest_fall:-0.3,traded_a_year:1.5,costs_a_year:0.0015,names_held:50,largest_name:0.06,cash:0});
    const r=reader('#page=portfolio-studies',{'/api/workbench/try?':{days:DAYS,came_to:{strategy:[0,1,5],list:[0,0.5,2]},strategy:books(0.253),list:books(0.157),years:[{year:2017,sessions:5,strategy:0.011,list:0.007}],basis_points_a_side:5,says:{parts:21,largest_name:0.06}}});
    await r.open();const one=whole(WINNERS,TRIES),opened=()=>r.in('LiveTries').opened(one,'try-3');opened();await settle();
    const {name,body}=opened(),markup=String(body),steps=markupNodes(markup).filter(n=>hasClass(n,'panel-node'));
    assert.equal(name,'Cheap names too');assert.deepEqual(steps.map(n=>n.attrs['data-value']),['try-1','try-2','try-3']);
    const text=words(markup),from=r.in('t')('workbench.page.tries_changed_from',{name:TRIES[1].label});assert.ok(text.includes(TRIES[2].idea+' '+from),text);
    assert.deepEqual(rowsOf(markup,'try-years'),[['2017 5 days','+1.1%','+0.7%','+0.4%']]);
    assert.deepEqual(rowsOf(markup,'try-measures')[0],['Annual','25.3%','15.7%']);
    assert.equal(r.in('LiveTries').opened(one,'no-such-try'),null);
  });
  await check('two ticked stand beside one another, the first the one the other is measured from, and the best of a row in bold',async()=>{
    const r=reader('#page=portfolio-studies&goal=winners');await r.open();r.p.DataTable.tick('tries','try-3',true);r.p.DataTable.tick('tries','try-2',true);
    await r.press('tries-compare',markupNodes(r.page()).find(n=>n.attrs['data-action']==='tries-compare').attrs['data-value']);
    assert.deepEqual(['page','kind','chosen','goal'].map(key=>q(r.c).get(key)),['alpha-compare','tries','try-3,try-2','winners']);
    const markup=await r.open(),rows=rowsOf(markup,'beside-measures');
    assert.deepEqual(rows.slice(0,3),[['Result','Passed','Not passed'],['Excess a year','+5.0%','+8.2% +3.2'],['t value','2.95','1.66 \u22121.29']]);
    assert.ok(markup.includes('<b>+8.2%</b>')&&markup.includes('<b>2.95</b>'));
    assert.deepEqual(rowsOf(markup,'beside-years'),[['2017 5 days','+1.0%','+1.0% 0.0'],['2025','+50.0%','+40.0% \u221210.0'],['Years ahead','\u2013','0 of 2']]);
    const under=words(markup.split('<figcaption>')[1].split('</figcaption>')[0]);assert.equal(under,'Cheap names too +500.0% Always invested +400.0%');
    const turned=await r.press('beside-base','try-2');assert.equal(q(r.c).get('chosen'),'try-2,try-3');assert.ok(turned.includes('Always invested'));
    assert.ok(r.reads.some(url=>url==='/api/workbench/compare?trial=try-2&trial=try-3'));
  });
  await check('tries of two spans say which days they share, and of none that they share no day',async()=>{
    const at='#page=alpha-compare&kind=tries&goal=winners&chosen=try-3,try-4',apart={status:'COMPARED',same_span:false};
    const some=words(await reader(at,{'/api/workbench/compare?':{...apart,days:DAYS.slice(1),tries:[came(5),came(4)]}}).open()),none=await reader(at,{'/api/workbench/compare?':{...apart,days:[],tries:[]}}).open();
    assert.ok(some.includes('2021-06 \u2013 2025-12'),some);assert.ok(!none.includes('page-picture'));assert.equal(rowsOf(none,'beside-measures').length,1);
  });
  await check('saved strategies stand beside one another on the same page, by their own names',async()=>{
    const r=reader('#page=alpha-compare&kind=strategies&chosen=book-1,book-2',{'/api/workbench/compare?':{status:'COMPARED',days:DAYS,same_span:true,tries:[came(5),came(4)]}}),markup=await r.open();
    assert.ok(r.reads.includes('/api/workbench/compare?strategy=book-1&strategy=book-2'),r.reads.join());
    assert.deepEqual(rowsOf(markup,'beside-measures').map(row=>row[0]),['Result','Excess a year','Annual','Max drawdown'],'nothing the days alone cannot say');
    assert.deepEqual(rowsOf(markup,'beside-measures')[0].slice(1),['Not judged','Not judged']);
  });
  await check('a factor study: what holds stands past the mark under its own name, every family in a row, the strongest first',async()=>{
    const markup=await reader('#page=factor').open(),families=markup.split('class="spread-dots"').length-1;
    assert.deepEqual(figuresOf(markup).map(row=>row.slice(0,2)),[['Factors tested','4'],['Passed','1'],['Highest t value','Momentum (1 year)'],['IC','0.034'],['Spread','+1.2%']]);
    assert.equal(families,3,'momentum, reversal, and the workspace\'s own');
    assert.deepEqual(dots(markup).map(n=>[n.attrs['data-value'],hasClass(n,'is-passed')]),[['mom_252_21',true],['rev_5',false],['my_own_factor',false]],'one without a t value has no place');
    assert.equal(words(markup.split('class="spread-said')[1].split('</small>')[0].replace(/^[^>]*>/,'')),'Momentum (1 year)');
    assert.deepEqual(rowsOf(markup,'factors').map(row=>row[0]),['Momentum (1 year)','Reversal (1 week)','my own factor','Volatility (1 month)']);
    assert.deepEqual(markupNodes(markup.split('data-table="factors"')[1]).filter(n=>hasClass(n,'table-open')).map(n=>n.attrs['data-value']),['mom_252_21','rev_5','my_own_factor','vol_21'],'each opens from its row');
  });
  await check('a factor opened says what it measures, its paper and what is known against it, each a way to the paper',async()=>{
    const r=reader('#page=factor&card=mom_252_21'),read=[];r.p.Panel.follow=(spec)=>read.push(spec);await r.open();
    const {name,body}=read.at(-1).read('mom_252_21'),papers=markupNodes(String(body)).filter(n=>hasClass(n,'factor-paper')).map(n=>n.attrs.href);
    assert.equal(name,'Momentum (1 year)');assert.ok(papers.length>=3&&papers.every(href=>href.startsWith('https://papers.test/10.')),papers.join());
    assert.equal(rowsOf(String(body),'factor-spans').length,2);
    const own=words(read.at(-1).read('my_own_factor').body);assert.ok(own.startsWith('Result')&&!own.includes('undefined'),own);
  });
  await check('another study is asked for by its name, and one of no goal is called by its day',async()=>{
    const r=reader('#page=factor');assert.ok(words(await r.open()).includes('2026-12-20'));
    await r.press('factor-study','study-0');assert.equal(q(r.c).get('test'),'study-0');assert.ok(r.reads.includes('/api/workbench/factors?study=study-0'));
  });
  await check('with nothing tried each page says what to say to the agent, and one not read says so and is asked again',async()=>{
    for(const [hash,path,none] of [['#page=portfolio-studies','/api/workbench/researches',{researches:[]}],['#page=factor','/api/workbench/factors',{status:'FACTORS',studies:[],running:0,test:null}]]) {
      const empty=await reader(hash,{[path]:none}).open();assert.ok(markupNodes(empty).some(n=>n.attrs['data-action']==='copy-text'),hash);assert.ok(!empty.includes('page-strip'));
      const r=reader(hash,{[path]:Error('fixture.unreadable: Not read.')}),failed=await r.open();assert.ok(words(failed).includes('Try again'),hash);
      r.own[path]=reader(hash).own[path];assert.ok((await r.press('researches-again')).includes('page-strip'),hash);
    }
  });
  await check('the first page asks for the research once its strategies have come, and each dot is the way to its try',async()=>{
    const r=reader('#page=overview',{'/api/workbench/researches':{researches:[research('new','An idea',[]),WINNERS]}});r.p.Data.today=()=>({value:RAN,error:null,loading:false});
    r.page();assert.ok(!r.reads.some(url=>url.includes('research')),r.reads.join());
    const markup=await r.open(),card=markup.split('data-part="tries"')[1].split('</section>')[0];
    assert.ok(words(card.replace(/^[^>]*>/,'')).startsWith('Backtests Open backtests Momentum 5 tries, 1 passed'),words(card));
    assert.deepEqual(ways(card).map(way=>[way.get('page'),way.get('goal')]),[['portfolio-studies','winners']],'one with no try yet waits for its first');
    assert.deepEqual(dots(card).map(n=>[n.attrs['data-action'],n.attrs['data-value']]),TRIES.map(x=>['tries-open','winners:'+x.trial]));
    await r.press('tries-open','winners:try-3');assert.deepEqual(['page','goal','card'].map(key=>q(r.c).get(key)),['portfolio-studies','winners','try-3']);
  });
});

// The research pages: a research's tries against the mark each has to pass today, one try opened on the tries it came from, the few
// chosen beside one another, a factor study's factors, and the first page's card of the research tried last. The page's own
// scripts run over two small researches and one study; layout, colour and the pointer are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass} = require('./workbench_route_context.cjs');
const {RAN,RECORD,DAYS:CAME,line,words,rowsOf,figuresOf} = require('./workbench_day.cjs');
const {missing,countIn} = require('./page_lists.cjs');

const LUCK='cannot be told from luck',UNTOLD='cannot be told on this list',SHORT='the span is too short to tell',SPAN={from:'2017-12-22',to:'2025-12-18',todays_members:true};
const tried=(number,label,more)=>({number,trial:'try-'+number,label,idea:`Because of ${label}`,changed_from:null,asked_at:`2026-12-2${number}T15:00:00Z`,state:'completed',word:LUCK,word_today:LUCK,...more});
const scored=(t,yearly,mark,fall=-0.3)=>({...SPAN,t,mark,mark_today:2.83,lead:{yearly,error:yearly/t},deepest_fall:fall});
const TRIES=[
  tried(1,'Yearly winners',scored(1.08,0.054,1.66,-0.237)),
  tried(2,'Always invested',{...scored(1.66,0.082,1.98),changed_from:'try-1'}),
  tried(3,'Cheap names too',{...scored(2.95,0.083,2.15,-0.379),changed_from:'try-2',word:'better',word_today:'better',set_against:{files:2,of:2}}),
  tried(4,'Half a year',{changed_from:'try-1',word:SHORT,word_today:SHORT,from:'2025-06-20',to:'2025-12-18',todays_members:false,lead:{over_the_span:0.021},deepest_fall:-0.05}),
  tried(5,'Broken file',{word:'did not run',word_today:'did not run',from:'2017-12-22',to:'2025-12-18',todays_members:true,failed:{code:'task_control.strategy_answer_invalid',what:'2017-12-22: it returned a number',change:'answer with shares'}}),
];
const research=(goal_id,title,tries,more)=>({goal_id,title,question:`Does ${title} beat its list?`,tried:tries.length,passed:1,passed_today:tries.filter(x=>x.word_today==='better').length,to_test:0,asked_at:tries.at(-1)?.asked_at,best:tries.find(x=>x.mark_today)||null,lesson:null,...more});
const WINNERS=research('winners','Momentum',TRIES,{to_test:1}),CALM=research('calm','Low volatility',TRIES.slice(0,2),{passed:0});
const whole=(row,tries)=>({...row,files_tried_in_all:18,to_test:row.to_test?[{idea:'Weigh by volatility',stated_at:'2026-12-24T15:00:00Z'}]:[],tries});
const WHOLE_WINNERS=whole(WINNERS,TRIES);
/* A try opened, as its own read answers it: both books by day, by year and by month, and what it held at the end. */
const MONTHS=Array.from({length:14},(_,i)=>({month:`2025-${String(i%12+1).padStart(2,'0')}`,strategy:i%3?0.02:-0.01,list:0.005})),HELD=Array.from({length:12},(_,i)=>({listing_id:'l'+i,ticker:'T'+i,name:'Company '+i,sector:'Technology',weight:i<10?0.09:0.04}));
const book=(yearly)=>({yearly_return:yearly,yearly_volatility:0.2,sharpe:1.19,deepest_fall:-0.3,traded_a_year:1.5,costs_a_year:0.0015,names_held:50,largest_name:0.06,cash:0});
const BOOKS={days:['2017-12-22','2021-06-30','2025-12-18'],came_to:{strategy:[0,1,5],list:[0,0.5,2]},ahead:3,strategy:book(0.253),list:book(0.157),years:[{year:2017,sessions:5,strategy:0.011,list:0.007},{year:2024,sessions:252,strategy:0.1,list:0.2},{year:2025,sessions:246,strategy:0.3,list:0.1}],months:MONTHS,basis_points_a_side:5,last_book:{session:'2025-12-18',cash:0.02,names:HELD},says:{parts:21,largest_name:0.06},at_costs:[[2,0.061],[3,0.038]].map(([times,yearly])=>({times,basis_points_a_side:5*times,lead:{yearly,error:0.028}})),since_written:{written:'2026-12-24',sessions:1,judged:0,needed:504}};
const DAYS=['2017-12-22','2021-06-30','2025-12-18'],YEARS=(last)=>[{year:2017,sessions:5,strategy:0.01},{year:2025,sessions:246,strategy:last}];
const came=(end,more)=>({came_to:[0,0.5,end],lead:0.05,yearly_return:0.2,deepest_fall:-0.3,years:YEARS(end/10),...more});
const HOLDS=[{factor:'mom_252_21',asked:true,state:'passed',better:'high',ic:0.034,t:4.4,q:0.01,spread:0.012,spread_t:3.1,hit_rate:0.58,alike:['mom_126_21'],spans:[{from:'2020-01-02',to:'2020-12-31',ic:0.03,spread:0.01},{from:'2021-01-04',to:'2021-12-31',ic:-0.004,spread:-0.002}]}];
const FAILS=[['rev_5',0.9],['my_own_factor',-1.3],['vol_21',null]].map(([factor,t])=>({...HOLDS[0],factor,t,state:t===null?'short':'failed',better:'changes',ic:0.001,alike:[]}));
const BESIDE={...HOLDS[0],factor:'beta_252',asked:false,state:'failed',t:2.1,spread:0.004,alike:[]}; // tested with them and not asked about
const STUDY={study:'study-1',goal_id:'which',title:'Which factors work',question:'Which of them still tell next month?',horizon:21,factors:4,ended_at:'2026-12-24T16:00:00Z'},OLDER={...STUDY,study:'study-0',title:null,question:null,factors:1,ended_at:'2026-12-20T16:00:00Z'};
const TEST={study:'study-1',horizon:21,from:'2020-01-02',to:'2021-12-31',sealed_from:'2022-12-20',todays_members:true,tested:5,passed:1,needed:3.71,factors:[HOLDS[0],BESIDE,...FAILS]};
const SOURCES={published:{en:'Less once published.',zh:'发表后下降。',by:['mclean']},known:{'factor/momentum':[{en:'Falls in a rebound.',zh:'反弹时亏损。',by:['daniel']},{en:'Costs take part of it.',zh:'成本抵消一部分。',by:[]}]},papers_at:'https://papers.test/',papers:{ang:{by:'Ang, Hodrick 2006',doi:'10.1/ang'},jeg:{by:'Jegadeesh, Titman 1993',doi:'10.1/jeg'},daniel:{by:'Daniel, Moskowitz 2016',doi:'10.1/daniel'},mclean:{by:'McLean, Pontiff 2016',doi:'10.1/mclean'}},factors:{mom_252_21:{family:'momentum',paper:'jeg',known:'factor/momentum'},rev_5:{family:'reversal',person:'A Person'},vol_21:{family:'volatility',paper:'ang'},beta_252:{family:'systematic',origin:'common'}}};
const strategy=(key,name)=>({key,name,state:'saved',standing:'saved',forward:false,against:'S&P 500',opened:[],judged:{kind:'none',from:'2024-04-02',to:'2026-12-22'},said:'',built:[],basis:['Backtest','after costs'],spans:[{name:'All',line:line(['2024-04-02',0,0],['2026-12-22',0.7,0.4])}]});

/* A Host with these answers; `answers` changes one of them by the start of its path. */
function reader(hash,answers={}) {
  const reads=[],own={
    '/api/workbench/researches':{researches:[WINNERS,CALM]},'/api/experience-research?goal_id=winners':whole(WINNERS,TRIES),'/api/experience-research?goal_id=calm':whole(CALM,TRIES.slice(0,2)),
    '/api/workbench/compare?':{status:'COMPARED',days:DAYS,same_span:true,tries:[came(5,{t:2.95}),came(4,{t:1.66,lead:0.082})]},'/api/workbench/factors':{status:'FACTORS',studies:[STUDY,OLDER],running:0,test:TEST,sources:SOURCES},
    '/api/workbench/strategies?':{status:'STRATEGIES',names:['Strategy','S&P 500'],strategies:[strategy('book-1','Trend'),strategy('book-2','Calm')]},'/api/workbench/try?':BOOKS,'/api/workbench/models':{status:'MODELS',models:[]},'/api/workbench/record':RECORD,'/api/workbench/history?':{status:'DAYS',days:CAME},...answers};
  const c=makeContext({hash,body:async url=>{reads.push(url);const path=Object.keys(own).filter(one=>url.startsWith(one)).sort((a,b)=>b.length-a.length)[0],answer=own[path];if(answer instanceof Error)throw answer;return answer||{};}}),p=c.probe;
  p.readRoute();
  const page=()=>String(p.LiveViews.page()),open=async()=>{for(let i=0;i<4;i++){page();await settle();}return page();};
  return {c,p,page,reads,open,own,in:(name)=>vm.runInContext(name,c),press:async(action,on)=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);await settle();return open();}};
}
/* What a card says over its picture. */
const led=(markup,part)=>words(markup.split(`data-part="${part}"`)[1].split('class="card-led">')[1].split('</p>')[0]);
const parts=markup=>[...String(markup).matchAll(/<section class="panel-section page-card" aria-label="([^"]*)"/g)].map(([,name])=>name),part=(markup,name)=>words(String(markup).split(`class="panel-section page-card" aria-label="${name}"`)[1].split('class="part-holds">')[1].split('</section>')[0]);
const facts=aside=>Object.fromEntries(aside.map(({title,rows})=>[title,Object.fromEntries(rows.map(([name,value])=>[name,words(value)]))]));
/* A card of the page, and the names that stand at a picture's dots. */
const cardIn=(markup,key)=>markup.split(`data-part="${key}"`)[1].split('</section>')[0],namedIn=markup=>[...new Set([...markup.matchAll(/<small class="plot-called[^>]*>([^<]*)</g)].map(([,name])=>name))];
const dots=markup=>markupNodes(markup).filter(n=>hasClass(n,'plot-spot'));
const ways=markup=>markupNodes(markup).filter(n=>n.tag==='a'&&n.attrs.href?.startsWith('#')).map(n=>new URLSearchParams(n.attrs.href.slice(1)));

run('workbench_tries',async()=>{
  await check('one that passes today and does not run gives the sentence that puts it to work, copied with its whole id; no other does',async()=>{
    const asked=async(card,answer=BOOKS)=>{const r=reader('#page=portfolio-studies&goal=winners&card='+card,{'/api/workbench/try?':answer});const open=()=>r.in('LiveTries').opened(WHOLE_WINNERS,card);await r.open();open();await settle();const body=String(open().body);return {body,use:r.in('t')('workbench.page.tries_use'),said:(id)=>r.in('t')('workbench.page.tries_use_ask',{name:'Cheap names too',id})};};
    const passed=await asked('try-3');assert.ok(parts(passed.body).includes(passed.use)&&words(passed.body).includes(passed.said('try-3')));assert.equal(markupNodes(passed.body).find(n=>n.attrs['data-action']==='copy-text').attrs['data-value'],passed.said('try-3'));
    for(const [card,answer] of [['try-3',{...BOOKS,at_work:true}],['try-2',BOOKS]]){const other=await asked(card,answer);assert.ok(!parts(other.body).includes(other.use),card);}
  });
  await check('one that does not pass opens on what can be done, then on where a claimed return went, from the claim down to what is left here',async()=>{
    const direction={short_by:0.05,causes:[{cause:'cash',points:-0.02}],changes:[{change:'stay_in',answers:'cash',tries:1}],in_words:['Money out of the market cost it 2.0 points a year.','Stay partly invested.']};
    const step=(name,yearly_return,basis_points_a_side=5)=>({step:name,yearly_return,list:0.144,basis_points_a_side,first:SPAN.from,last:SPAN.to,sessions:2011});
    const claim={source:'a post',public:'2025-06-02',yearly:0.21,priced_again:{steps:[step('judged',0.111),step('its_days',0.114),step('its_costs',0.12,0),step('at_the_close',0.105,0)],left_out:[],not_explained:0.105}};
    const shown=async answer=>{const r=reader('#page=portfolio-studies&goal=winners&card=try-2',{'/api/workbench/try?':answer}),open=()=>r.in('LiveTries').opened(WHOLE_WINNERS,'try-2');await r.open();open();await settle();const {body,aside}=open();return {say:(key,slots)=>r.in('t')('workbench.page.tries_'+key,slots),body:String(body),aside};};
    const {say,body,aside}=await shown({...BOOKS,direction,claim,judged_on:'names: SPY'}),here=parts(body);
    assert.deepEqual(here.slice(0,2),[say('go_on'),say('claimed')]);
    assert.ok([...direction.in_words,say('short_by',{part:'5.0%'})].every(said=>words(body).includes(said)));
    const asked=markupNodes(body).find(n=>n.attrs['data-action']==='copy-text').attrs['data-value'];assert.ok(asked.includes('try-2'),asked);
    const table=words(body),at=['claim_not_explained','claim_at_the_close','claim_its_costs','claim_its_days'].map(key=>table.indexOf(say(key,{bps:'5'})));
    assert.ok(at.every((place,i)=>place>=0&&(!i||place>at[i-1])),String(at));assert.ok(['\u221210.5%','+1.5%','\u22120.6%','\u22120.3%','11.1%',say('claim_no_verdict')].every(said=>table.includes(said)),table);
    const other=await shown({...BOOKS,claim:{...claim,priced_again:{steps:[step('judged',0.111),{...step('shared_days',0.114),first:'2019-01-02',last:'2025-06-27'},step('its_costs',0.12,0)],left_out:[{step:'at_the_close',why:'unpriced',rows:2}],not_compared:[{first:'2025-06-30',last:'2026-03-31'}]}}}),told=words(other.body);
    assert.ok(['2025-06-30','2026-03-31',other.say('claim_shared_days',{first:'2019-01-02',last:'2025-06-27'}),'2 of its holdings have no close'].every(said=>told.includes(said)),told);assert.ok(!told.includes(say('claim_not_explained'))&&!told.includes('\u22120.3%'),'no part of the gap is laid to days that were not judged');
    const about=Object.values(facts(aside)[say('about')]).join(' ');assert.ok(about.includes('a post')&&about.includes('SPY'),about);
    const kept=await shown({...BOOKS,direction:{...direction,changes:[{change:'stop',answers:'none',tries:0}]}});assert.ok(!kept.body.includes('copy-text'));assert.ok(!parts(kept.body).includes(say('claimed')));
    assert.ok(!parts((await shown({...BOOKS,direction:{short_by:0,causes:[],changes:[],in_words:[]}})).body).includes(say('go_on')));
  });
  await check('a lead that earlier files had shown is no pass: it is counted apart with why, and opens on what is its own and whose the rest was',async()=>{
    const said='cannot be told from the files before it',one={...WHOLE_WINNERS,passed_today:0,tries:WHOLE_WINNERS.tries.map(x=>x.trial==='try-3'?{...x,word:said,word_today:said}:x)};
    const before={yearly:0.004,error:0.012,judged:9,against:8,shown_by:[{trial:'try-2',name:'Cheap names',yearly:0.05,better:true},{trial:'elsewhere',name:'Of another research',yearly:0.02,better:false}]};
    const shown=async answer=>{const r=reader('#page=portfolio-studies&goal=winners&card=try-3',{'/api/workbench/try?':answer,'/api/experience-research?goal_id=winners':one}),markup=await r.open(),say=(key,slots)=>r.in('t')('workbench.page.'+key,slots);const open=()=>r.in('LiveTries').opened(one,'try-3');open();await settle();return {r,markup,say,opened:open()};};
    const {r,markup,say,opened}=await shown({...BOOKS,before_it:before}),why=say('tries_shown_already')+' '+r.in('t')('report.strategy.repeats');
    assert.ok([...markup.matchAll(/data-action="tries-show" data-value="([^"]*)"/g)].some(([,kind])=>kind==='repeats'));assert.ok(markup.includes(say('judged_repeats')));
    assert.ok(words(String(opened.body)).startsWith(why));assert.ok(!parts(String(opened.body)).includes(say('tries_use')));
    const rows=facts(opened.aside)[say('tries_earlier')];assert.ok(rows[say('tries_own')].includes('+0.4%')&&rows[say('tries_own')].includes(say('tries_own_of',{n:'8'})),JSON.stringify(rows));
    const by=rows[say('tries_shown_by')];assert.ok(['Cheap names','+5.0%',say('tries_shown_better'),'Of another research','+2.0%'].every(part=>by.includes(part)),by);
    const linked=String(opened.aside.find(({title})=>title===say('tries_earlier')).rows[1][1]);assert.ok(linked.includes('data-value="try-2"')&&!linked.includes('data-value="elsewhere"'));
    assert.equal(facts((await shown(BOOKS)).opened.aside)[say('tries_earlier')][say('tries_own')],say('tries_not_asked'));
    const onDays=facts((await shown({...BOOKS,before_it:{...before,days:1318,left_out:0}})).opened.aside)[say('tries_earlier')][say('tries_own')];assert.ok(onDays.includes(say('tries_own_days',{days:'1,318'}))&&!rows[say('tries_own')].includes(say('tries_own_days',{days:'1,318'})),onDays);
    assert.equal((await shown({...BOOKS,before_it:{...before,against:0,shown_by:[]}})).opened.aside.find(({title})=>title===say('tries_earlier')).rows.length,0);
    const apart=(n)=>r.in('t')('report.strategy.prior_left_out',{count:n}),leftOut=async(kept)=>facts((await shown({...BOOKS,before_it:{...before,days:1318,...kept}})).opened.aside)[say('tries_earlier')][say('tries_own')];
    assert.ok(!onDays.includes(apart('0')));assert.ok((await leftOut({left_out:2})).includes(apart('2')));
    assert.equal(await leftOut({left_out:1,against:0,shown_by:[]}),apart('1'));assert.ok(apart('1').startsWith('One earlier file'));
    // the ones that were not compared are named, three at the most, and a passed try says what it is better than
    const files=['Short one','Other'].map((name,i)=>({trial:'left-'+i,name})),named=await leftOut({left_out:4,left_out_files:files});
    assert.ok(named.includes(r.in('t')('report.strategy.prior_left_out_named',{count:'4',names:'Short one, Other, '+r.in('t')('report.strategy.prior_more',{count:'2'})})),named);
    // a word is read with what it stands over, beside the best one, on its dot and in the opened try alike
    const over=async(word,kept)=>{const row={...one,tries:one.tries.map(x=>x.trial==='try-3'?{...x,set_against:undefined,word,word_today:word,...kept}:x)},read=reader('#page=portfolio-studies&goal=winners&card=try-3',{'/api/workbench/try?':{...BOOKS,before_it:before},'/api/experience-research?goal_id=winners':row}),page=await read.open();read.in('LiveTries').opened(row,'try-3');await settle();return {body:words(String(read.in('LiveTries').opened(row,'try-3').body)),best:led(page,'t'),dot:dots(page).find(n=>n.attrs['data-value']==='try-3').attrs['aria-label']};};
    const [some,none,untested]=[['prior_over',{count:'8'}],['prior_over_list'],['prior_untested']].map(([key,slots])=>r.in('t')('report.strategy.'+key,slots)),of=(files,all)=>over('better',{set_against:{files,of:all}});
    for(const [stood,sentence,compared] of [[await of(8,9),some,say('tries_over_of',{n:'8',of:'9'})],[await of(9,9),r.in('t')('report.strategy.prior_over',{count:'9'}),say('tries_over_of',{n:'9',of:'9'})],[await of(0,40),none,say('tries_over_list')],[await of(0,0),none,say('tries_over_list')],[await over('better',{}),untested,say('tries_not_asked')]]){assert.ok(stood.body.includes(sentence)&&stood.best.endsWith(sentence),stood.best);assert.ok(stood.dot.endsWith(say('tries_over')+' '+compared),stood.dot);}
    {const stood=await over(said,{set_against:{files:8,of:9}});assert.ok(![some,none,untested].some(one=>stood.body.includes(one)||stood.best.includes(one)),stood.best);assert.ok(!stood.dot.includes(say('tries_over')));}
  });
  await check('on a list of today\'s members a lead past the mark is no pass: it is counted apart, says why, and is offered for no use',async()=>{
    const tries=TRIES.map(x=>x.trial==='try-3'?{...x,word:UNTOLD,word_today:UNTOLD}:x),row=research('winners','Momentum',tries,{passed:0}),one=whole(row,tries);
    const answers={'/api/workbench/researches':{researches:[row,CALM]},'/api/experience-research?goal_id=winners':one},r=reader('#page=portfolio-studies&goal=winners',answers),markup=await r.open(),say=(key,slots)=>r.in('t')(key,slots),why=say('report.strategy.untold');
    assert.deepEqual(figuresOf(markup)[0],['Passed','0/5','1 undetermined']);
    const kinds=[...markup.matchAll(/data-action="tries-show" data-value="([^"]*)"/g)].map(([,kind])=>kind);assert.deepEqual(kinds.slice(0,4),['all','passed','failed','untold']);
    assert.ok(markupNodes(markup).some(n=>hasClass(n,'kind')&&n.attrs['data-tip']===why),'its word says why under the pointer');
    r.in('LiveTries').opened(one,'try-3');await settle();const body=words(r.in('LiveTries').opened(one,'try-3').body);
    assert.ok(body.startsWith(why+' '+say('report.strategy.untold_way')),body);assert.ok(!parts(String(r.in('LiveTries').opened(one,'try-3').body)).includes(say('workbench.page.tries_use')));
    const model=tried(6,'Quiet names',{...SPAN,kind:'model',word:UNTOLD,word_today:UNTOLD,lately:0.011,measure:{metric:'ic_mean',value:0.034,horizon_sessions:21,t:2.9,mark:1.7,mark_today:2.8}}),own=words(r.in('LiveTries').opened(whole(row,[...tries,model]),'try-6').body);
    assert.ok(own.startsWith(why)&&!own.includes('Nasdaq-100'),'no list can tell it of a model');
  });
  await check('a research says how many of its tries pass, then its best with what it came to and over which years, each once',async()=>{
    const markup=await reader('#page=portfolio-studies').open(),[asked]=[...markup.matchAll(/class="page-asked[^>]*>([^]*?)<\/p>/g)].map(([,said])=>words(said));
    assert.equal(asked,WINNERS.question);
    assert.deepEqual(figuresOf(markup),[['Passed','1/5','none validated out of sample'],['Best test','Cheap names too','Based on Always invested'],['Annual excess','+8.3%','2017\u20132025 \u00b7 survivorship bias'],['Max drawdown','\u221237.9%']]);
    assert.ok(words(markup).includes('Weigh by volatility'),'and what nobody has tried yet');
  });
  await check('a try with a t value is a dot at its place, one that says nothing has none, and the table holds them all by their t value',async()=>{
    const r=reader('#page=portfolio-studies'),markup=await r.open(),every=dots(markup);
    const dot=key=>every.find(n=>n.attrs['data-value']===key);assert.deepEqual(new Set(every.map(n=>n.attrs['data-value'])),new Set(['try-1','try-2','try-3']));
    assert.deepEqual(['try-1','try-2','try-3'].map(key=>['is-lead','is-short'].filter(cls=>hasClass(dot(key),cls))),[['is-short'],['is-short'],['is-lead']],'the one past the bar is full and blue, and one short of it a ring');assert.equal(led(markup,'t'),'Best test: t 2.95 '+r.in('t')('workbench.page.tries_stands',{word:'Passed',mark:'2.83',n:'18'})+' '+r.in('t')('report.strategy.prior_over',{count:'2'}));
    const [,mark]=/class="plot-level" d="M([^"]*)"/.exec(markup),level=mark.split('L').map(at=>at.split(' '));assert.deepEqual([[level[0][0],level.at(-1)[0]],new Set(level.map(([,top])=>top)).size],[['0.0','1000.0'],1],'the mark lies level from side to side: each is held to what one has to pass today');
    assert.deepEqual([...markup.matchAll(/<small class="plot-ended[^>]*>([^<]*)</g)].map(([,name])=>name),['Threshold 2.83'],'and says what one has to pass today');assert.deepEqual(namedIn(markup),['Cheap names too 2.95'],'the best alone has its name');
    assert.deepEqual([[...markup.matchAll(/class="plot-way" d="([^"]*)"/g)].map(([,way])=>way.split('L').length),words(markup).includes(r.in('t')('workbench.page.tries_road'))],[[3],true],'three in a chain are joined, and the line has its name');
    assert.equal(dot('try-3').attrs['aria-label'],'Cheap names too Result Passed t value 2.95 Threshold 2.83 Compared with 2 of 2 earlier versions');
    assert.deepEqual(rowsOf(markup,'tries').map(row=>row.slice(0,4)),[['Cheap names too','Passed','+8.3%','2.95'],['Always invested','Failed','+8.2%','1.66'],['Yearly winners','Failed','+5.4%','1.08'],['Half a year','Insufficient sample','+2.1% full period','\u2013'],['Broken file','Run failed','\u2013','\u2013']],'under a year its excess is the span\'s own, never a year\'s');
  });
  await check('a line leads to the best one through a chain of three or more, and none joins two; past forty the points have no name; one version has its course and says how it stands',async()=>{
    const of=async(tries)=>{const row={...WINNERS,tried:tries.length},r=reader('#page=portfolio-studies',{'/api/workbench/researches':{researches:[row]},'/api/experience-research?goal_id=winners':whole(row,tries)});await r.open();return {r,card:cardIn(await r.open(),tries.length>1?'t':'line')};};
    const some=(n,from=()=>'try-1')=>Array.from({length:n},(_,i)=>tried(i+1,'Rule '+(i+1),{...scored(i===1?2.5:1+i/100,0.05,1.7),...(i?{changed_from:from(i)}:{})}));
    const pair=(await of(some(2))).card,eight=(await of(some(8))).card,crowd=(await of(some(41))).card,forty=(await of(some(40))).card;
    assert.deepEqual([pair,eight,crowd].map(card=>[dots(card).length,card.includes('plot-way'),markupNodes(card).some(n=>hasClass(n,'plot-key')&&!hasClass(n,'is-ended'))]),[[2,false,false],[8,false,false],[41,false,false]]);
    assert.deepEqual([pair,eight,forty,crowd].map(namedIn),[['Rule 2 2.50'],['Rule 2 2.50'],['Rule 2 2.50'],[]]);
    assert.deepEqual(['try-1','try-2'].map(key=>dots(eight).find(n=>n.attrs['data-value']===key)).map(n=>[hasClass(n,'is-short'),/--dot-ink:([^;]*)/.exec(n.attrs.style)?.[1]]),[[true,undefined],[true,'var(--line-ink)']],'where none came past the bar the best is a ring in our blue');
    assert.deepEqual(markupNodes(await (await of(some(2))).r.open()).filter(n=>hasClass(n,'table-dot')).map(n=>hasClass(n,'is-short')),[true,true],'and so it is in the table');
    const past=(await of(some(3).map((x,i)=>i?{...x,t:3-i/10,word_today:i>1?UNTOLD:'better'}:x))).card,looks=n=>['is-lead','is-short'].filter(cls=>hasClass(n,cls));assert.deepEqual(dots(past).map(looks),[['is-short'],['is-lead'],[]],'one past the bar that nobody can tell is full like those that passed, and grey');
    const untold=await of(some(2).map((x,i)=>i?{...x,t:3.4,word_today:UNTOLD}:x)),ink=n=>/--dot-ink:([^;]*)/.exec(n.attrs.style)?.[1];assert.deepEqual([dots(untold.card)[1],markupNodes(untold.r.page()).find(n=>hasClass(n,'table-dot'))].map((n,i)=>[hasClass(n,'is-short'),ink(i?markupNodes(untold.r.page()).find(n=>hasClass(n,'table-mark')):n)]),[[false,'var(--rest-ink)'],[false,'var(--rest-ink)']],'and so is the best, whose name it has all the same');assert.deepEqual(namedIn(untold.card),['Rule 2 3.40']);
    const broken=(await of([...some(1),{...TRIES[4],number:2,trial:'try-2'}])).card;assert.deepEqual([dots(broken).map(n=>/left:([\d.]+)%/.exec(n.attrs.style)[1]),broken.includes('plot-level')],[['25.00'],true],'of two versions the one that ran stands at its place beside the other');
    const {r,card}=await of(some(1));assert.ok(words(card).includes('t 1.00 '+r.in('t')('workbench.page.tries_stands',{word:'Failed',mark:'2.83',n:'18'})),words(card));assert.ok(!card.includes('plot-level'),'and no picture of one dot');assert.ok(!words(card).includes('Best test'),'there is no best of one');
  });
  await check('where each version has a mark of its own it is held to that one: the best is one that passed though another came higher, else the one nearest its mark, and the line goes through them all',async()=>{
    const own=(...rows)=>rows.map(([t,mark_today,word_today=LUCK],i)=>tried(i+1,'Rule '+(i+1),{...scored(t,0.05,1.7),mark_today,word_today,set_against:{files:i,of:i}}));
    const of=async(tries,owed=[])=>{const row=research('winners','Momentum',tries),detail={...whole(row,tries),search:{owed}},r=reader('#page=portfolio-studies',{'/api/workbench/researches':{researches:[row]},'/api/experience-research?goal_id=winners':detail}),markup=await r.open();return {markup,card:cardIn(markup,'t'),said:(word,mark)=>r.in('t')('workbench.page.tries_stands',{word,mark,n:'18'})};};
    const {markup,card,said}=await of(own([2.6,2.9],[2.5,2.3,'better']));assert.ok(led(markup,'t').startsWith('Best test: t 2.50 '+said('Passed','2.30')));assert.deepEqual(figuresOf(markup).slice(0,2).map(([,value])=>value),['1/2','Rule 2']);
    const top=n=>Number(/top:([\d.]+)%/.exec(n.attrs.style)[1])*3,bars=/class="plot-level" d="M([^"]*)"/.exec(card)[1].split('L').map(at=>Number(at.split(' ')[1])),[failed,passed]=dots(card);assert.ok(top(failed)>bars[1]&&top(passed)<bars[2],`${top(failed)} ${top(passed)} ${bars}`);
    assert.deepEqual([...card.matchAll(/<small class="plot-ended[^>]*>([^<]*)</g)].map(([,name])=>name),['Threshold'],'one figure would be wrong for the others');assert.deepEqual(namedIn(card),['Rule 2 2.50']);
    const none=await of(own([2.6,2.9],[2.5,2.55]));assert.equal(led(none.markup,'t'),'Best test: t 2.50 '+none.said('Failed','2.55'));
    const waiting=await of(own([2.6,2.9],[2.5,2.3,'better']),['next.py','then.py']);
    assert.match(words(waiting.markup),/Versions still to judge are next\.py, then\.py\./);
    assert.doesNotMatch(words(waiting.markup),/Best test/);
    assert.equal(rowsOf(waiting.markup,'tries').length,2);
    assert.equal(dots(waiting.card).length,2);
    assert.match(waiting.card,/class="plot-level"/);
  });
  await check('a model tried in the same research has its own t value and IC, and neither an excess nor books',async()=>{
    const own=tried(6,'Quiet names',{...SPAN,kind:'model',word:'better',word_today:'better',lately:0.011,measure:{metric:'ic_mean',value:0.034,horizon_sessions:21,t:3.05,mark:2.6,mark_today:2.83}}),r=reader('#page=portfolio-studies',{'/api/experience-research?goal_id=winners':whole(WINNERS,[...TRIES,own]),'/api/workbench/try?':{status:'TRY',since_written:{written:'2024-01-02',sessions:750,judged:612,needed:504,ranking:{mean:0.0214,error:0.0091}}}}),read=[];r.p.Panel.follow=(spec)=>read.push(spec);const markup=await r.open();assert.ok(!r.reads.some(url=>url.startsWith('/api/workbench/try?')),'its line needs none of it');read.at(-1).read('try-6');await settle();const panel=read.at(-1).read('try-6'),asked=()=>r.reads.filter(url=>url.startsWith('/api/workbench/try?')).length;assert.equal(asked(),1);const clock=r.in('Date'),later=clock.now()+16*6e4;clock.now=()=>later;read.at(-1).read('try-6');assert.equal(asked(),2,'a session may have closed since, though nothing ran');
    assert.deepEqual(rowsOf(markup,'tries')[0].slice(0,5),['Quiet names','Passed','\u2013','3.05','\u2013']);
    assert.equal(panel.measures.map(([name,value])=>`${name} ${words(String(value))}`).join(', '),'IC 0.034, t value 3.05');assert.deepEqual(parts(panel.body),['Rationale']);assert.match(facts(panel.aside)['Verdict']['Current'],/Passed.*2\.83/);assert.deepEqual(facts(panel.aside).Robustness,{'Out of sample':'750 sessions IC 0.021 \u00b1 0.009 over 612 tested'});
    assert.ok(figuresOf(markup).some(([name,value])=>name==='IC'&&value==='0.034'),'the best of them by its own measure');
  });
  await check('only a try with two books can be ticked to stand beside another: no model\'s, no study\'s and none that failed',async()=>{
    const model=tried(6,'Quiet names',{...SPAN,kind:'model',word:'better',word_today:'better',lately:0.011,measure:{metric:'ic_mean',value:0.034,horizon_sessions:21,t:3.05,mark:2.6,mark_today:2.83}}),study=tried(7,'Which factors',{method:'factor.screening-development',task:'study-1'});
    const markup=await reader('#page=portfolio-studies',{'/api/experience-research?goal_id=winners':whole(WINNERS,[...TRIES,model,study])}).open(),boxes=markupNodes(markup).filter(n=>n.attrs['data-table-tick']==='tries').map(n=>n.attrs.value);
    assert.equal(rowsOf(markup,'tries').length,7);assert.deepEqual(boxes.sort(),['try-1','try-2','try-3','try-4']);
  });
  await check('each page of research holds its whole list',async()=>{
    for(const [name,hash] of [['portfolio-studies','#page=portfolio-studies'],['alpha-compare','#page=alpha-compare&kind=tries&goal=winners&chosen=try-3,try-2'],['factor','#page=factor']])
      assert.deepEqual(missing(name,countIn(markupNodes(await reader(hash).open()))),[],name);
  });
  await check('another research is one press away, and one that never passed says so by its count',async()=>{
    const r=reader('#page=portfolio-studies'),markup=await (await r.open(),r.press('research-choose','calm'));
    assert.equal(q(r.c).get('goal'),'calm');assert.deepEqual(figuresOf(markup).slice(0,2),[['Passed','0/2'],['Best test','Always invested','Based on Yearly winners']]);
    assert.equal(led(markup,'t'),'Best test: t 1.66 '+r.in('t')('workbench.page.tries_stands',{word:'Failed',mark:'2.83',n:'18'}));
  });
  await check('the page opens on the newest research with a try that can be judged, and each kind of try is one press away',async()=>{
    const r=reader('#page=portfolio-studies',{'/api/workbench/researches':{researches:[research('new','An idea',[TRIES[3]]),WINNERS,CALM]}}),markup=await r.open();assert.ok(markup.includes('<h2>Momentum</h2>'));
    const kinds=[...markup.matchAll(/data-action="tries-show" data-value="([^"]*)"[^>]*>([^]*?)<\/button>/g)].map(([,kind,face])=>[kind,words(face).split(' ').at(-1)]);assert.deepEqual(kinds,[['all','5'],['passed','1'],['failed','2'],['short','1'],['stopped','1']]);
    assert.deepEqual(rowsOf(await r.press('tries-show','stopped'),'tries').map(row=>row[0]),['Broken file']);
    assert.deepEqual(rowsOf(await r.press('research-choose','calm'),'tries').map(row=>row[0]),['Always invested','Yearly winners'],'a kind another research has none of shows them all');
  });
  await check('a try opened answers at the head of each part: its course, its years, what was changed and what that did, its months and what it held; at the right what it is',async()=>{
    const r=reader('#page=portfolio-studies&card=try-3');const opened=()=>r.in('LiveTries').opened(whole(WINNERS,TRIES),'try-3');await r.open();opened();await settle();const {name,kind,measures,body,aside}=opened();
    assert.equal(name,'Cheap names too');assert.equal(words(kind),'Passed');assert.deepEqual([...measures].map(([key,value,,note])=>[key,words(value),words(note||'')]),[['Annual excess','+8.3%','2017\u20132025'],['t value','2.95','Threshold 2.83'],['Sharpe','1.19','Benchmark 1.19'],['Max drawdown','\u221237.9%','Benchmark \u221230.0%'],['Annual turnover','1.5 times','Cost 0.15%']]);
    assert.deepEqual(parts(body),['Return','By year','Put it to work','Changes','Monthly excess','Final holdings']);
    assert.ok(part(body,'Return').startsWith('+300.0% '),'the two as they are printed at the ends of their lines');assert.ok(part(body,'By year').startsWith('Beat the equal-weight benchmark in 1 of 2 years Best +20.0% in 2025, worst \u221210.0% in 2024'),'a year of five days counts for none: '+part(body,'By year'));
    assert.deepEqual(rowsOf(body,'try-years').map(row=>row[0]),['2017 5 days','2024','2025']);
    assert.ok(part(body,'Changes').startsWith(TRIES[2].idea+' Based on Always invested'));assert.deepEqual(rowsOf(body,'try-changed').slice(0,2),[['Annual excess','+8.2%','+8.3%','\u2013'],['t value','1.66','2.95','\u2013']]);
    assert.ok(part(body,'Monthly excess').startsWith('Beat the equal-weight benchmark in 9 of 14 months'),part(body,'Monthly excess'));assert.ok(part(body,'Final holdings').startsWith('Top 10 hold 90.0% 2025-12-18 \u00b7 Cash 2.0%'),part(body,'Final holdings'));assert.equal(rowsOf(body,'try-held').length,10);
    await r.press('try-whole','try-3');assert.equal(rowsOf(opened().body,'try-held').length,12);
    const said=facts(aside);assert.deepEqual(Object.keys(said),['About this test','Trading rules','Verdict','Against earlier files','Robustness']);assert.deepEqual(said.Robustness,{'Cost sensitivity':'2\u00d7 cost +6.1% \u00b1 2.8% \u00b7 3\u00d7 cost +3.8% \u00b1 2.8%','Out of sample':'1 session Assessed from 504 sessions'});assert.deepEqual(said['Verdict'],{'At evaluation':'Passed Threshold 2.15','Current':'Passed Threshold 2.83 \u00b7 18 tests run'});assert.equal(said['About this test'].ID,'Copy the reference');
    const [, reference] = aside[0].rows.find(([key]) => key === 'ID');
    assert.ok(markupNodes(reference).some(n=>n.attrs['data-action']==='copy-text'&&n.attrs['data-value']===TRIES[2].trial));
    assert.equal(r.in('LiveTries').opened(whole(WINNERS,TRIES),'no-such-try'),null);
    assert.ok(!rowsOf(body,'try-changed').some(row=>row[0]==='Average cash'));
    for (const [cash, expected] of [[0.1, false], [0.5, true]]) {
      const filled={...BOOKS,strategy:{...BOOKS.strategy,cash}};
      const cashPage=reader('#page=portfolio-studies&card=try-3',{'/api/workbench/try?trial=try-3':filled});
      const view=()=>cashPage.in('LiveTries').opened(whole(WINNERS,TRIES),'try-3');
      await cashPage.open();view();await settle();
      for (const lang of ['en','zh-CN']) {
        cashPage.in('I18N').set(lang);
        const label=cashPage.in('t')('workbench.page.tries_cash'), shown=view();
        const trading=shown.aside.find(({title})=>title===cashPage.in('t')('workbench.page.tries_trades'));
        const measure=trading.rows.find(([name])=>name===label);
        assert.equal(shown.measures.length,5);
        const row=rowsOf(shown.body,'try-changed').find(([name])=>name===label);
        assert.equal(measure?.[1],expected?'50.0%':undefined);
        assert.equal(row?.[2],expected?'50.0%':undefined);
      }
    }
  });
  await check('one that did not run says why in a sentence, what to say to the agent and the strongest of the same research; its error is the agent\'s to read',async()=>{
    const r=reader('#page=portfolio-studies');await r.open();const {measures,body}=r.in('LiveTries').opened(whole(WINNERS,TRIES),'try-5');
    assert.deepEqual([measures.length,parts(body)],[0,['Why it did not run','Rationale','Next step','Best tests']]);assert.equal(part(body,'Why it did not run'),r.in('t')('workbench.page.tries_failed_answer'));
    assert.deepEqual(rowsOf(body,'try-others').map(row=>row[0]),['Cheap names too','Always invested','Yearly winners']);assert.ok(!words(body).includes('returned a number'));
  });
  await check('a try whose result this workspace does not hold keeps its line with no figure, and opens to nothing',async()=>{
    const {word,word_today,...line}=tried(6,'Assessment since',{changed_from:'try-3',state:'unreadable',why:'The result of this try is not in this workspace.'}),tries=[...TRIES,line];
    const r=reader('#page=portfolio-studies&goal=winners',{'/api/experience-research?goal_id=winners':whole(WINNERS,tries)}),markup=await r.open(),links=markupNodes(markup.split('data-table="tries"')[1]).filter(n=>hasClass(n,'table-open')).map(n=>n.attrs['data-value']);
    assert.deepEqual(rowsOf(markup,'tries').find(row=>row[0].startsWith('Assessment since')).slice(1,5),['Not in this workspace','\u2013','\u2013','\u2013']);assert.equal(rowsOf(markup,'tries').length,tries.length);
    assert.deepEqual(new Set(links),new Set(['try-1','try-2','try-3','try-4','try-5']));assert.equal(r.in('LiveTries').opened(whole(WINNERS,tries),'try-6'),null);assert.ok(!r.reads.some(url=>url.startsWith('/api/workbench/try?')),'nothing is asked for');
  });
  await check('those ticked keep one colour each in the table and in the picture, and the rest of the picture steps back',async()=>{
    const r=reader('#page=portfolio-studies&goal=winners');await r.open();r.p.DataTable.tick('tries','try-3',true);r.p.DataTable.tick('tries','try-1',true);const markup=await r.open(),spot=key=>dots(markup).find(n=>n.attrs['data-value']===key&&n.tag==='button');
    const inks=r.in('LiveTries').INKS;assert.deepEqual(['try-3','try-1'].map(key=>/--dot-ink:([^;]*)/.exec(spot(key).attrs.style)?.[1]),[...inks.slice(0,2)]);assert.deepEqual(['try-1','try-2','try-3'].map(key=>hasClass(spot(key),'is-faded')),[false,true,false]);
  });
  await check('two ticked stand beside one another, the first the one the other is measured from, and the best of a row in bold',async()=>{
    const r=reader('#page=portfolio-studies&goal=winners');await r.open();r.p.DataTable.tick('tries','try-3',true);r.p.DataTable.tick('tries','try-2',true);
    await r.press('tries-compare',markupNodes(r.page()).find(n=>n.attrs['data-action']==='tries-compare').attrs['data-value']);
    assert.deepEqual(['page','kind','chosen','goal'].map(key=>q(r.c).get(key)),['alpha-compare','tries','try-3,try-2','winners']);
    const markup=await r.open(),rows=rowsOf(markup,'beside-measures');
    assert.deepEqual(rows.slice(0,3),[['Result','Passed','Failed'],['Annual excess','+5.0%','+8.2% +3.2'],['t value','2.95','1.66 \u22121.29']]);
    assert.ok(markup.includes('<b>+8.2%</b>')&&markup.includes('<b>2.95</b>'));
    assert.deepEqual(rowsOf(markup,'beside-years'),[['2017 5 days','+1.0%','+1.0% 0.0'],['2025','+50.0%','+40.0% \u221210.0'],['Years ahead','\u2013','0 of 2']]);
    assert.deepEqual([...markup.matchAll(/<small class="plot-ended[^>]*>(.*?)<\/small>/g)].map(([,name])=>words(name)),['Cheap names too +500.0%','Always invested +400.0%'],'each line is named where it ends');
    const turned=await r.press('beside-base','try-2');assert.equal(q(r.c).get('chosen'),'try-2,try-3');assert.ok(turned.includes('Always invested'));
    assert.ok(r.reads.some(url=>url==='/api/workbench/compare?trial=try-2&trial=try-3'));
  });
  await check('tries of two spans say which days they share, and of none that they share no day',async()=>{
    const at='#page=alpha-compare&kind=tries&goal=winners&chosen=try-3,try-4',apart={status:'COMPARED',same_span:false};
    const some=words(await reader(at,{'/api/workbench/compare?':{...apart,days:DAYS.slice(1),tries:[came(5),came(4)]}}).open()),none=await reader(at,{'/api/workbench/compare?':{...apart,days:[],tries:[]}}).open();
    assert.ok(some.includes('2021-06 \u2013 2025-12'),some);assert.ok(!none.includes('page-picture'));assert.equal(rowsOf(none,'beside-measures').length,1);
  });
  await check('a comparison leaves out by name a test whose result cannot be read, whether its list or the Host says so, and the others stand',async()=>{
    const gone={...TRIES[0],trial:'try-9',label:'Gone',state:'damaged',word:undefined,word_today:undefined,deepest_fall:undefined},at='#page=alpha-compare&kind=tries&goal=winners&chosen=try-3,try-9,try-2',lost=[{trial:'try-1',failure_code:'content_store.tampered',detail:'x'}];
    const r=reader(at,{'/api/experience-research?goal_id=winners':whole(WINNERS,[...TRIES,gone])}),markup=await r.open();
    assert.ok(r.reads.includes('/api/workbench/compare?trial=try-3&trial=try-2'),r.reads.join());assert.ok(words(markup).includes('Left out, result unavailable: Gone'),words(markup));r.p.navigate('portfolio-studies',{goal:'winners',chosen:'',kind:''});assert.ok(rowsOf(await r.open(),'tries').some(row=>row[0]==='Gone'&&row[1]==='Unavailable'),'and its own list never says it is in another workspace');assert.equal(rowsOf(markup,'beside-measures')[0].length,3);
    const late=await reader(at.replace('try-9','try-1'),{'/api/workbench/compare?':{status:'COMPARED',days:DAYS,same_span:true,tries:[came(5),came(4)],lost}}).open();assert.ok(words(late).includes('Left out, result unavailable: '),words(late));assert.equal(rowsOf(late,'beside-measures')[0].length,3);
  });
  await check('saved strategies stand beside one another on the same page, by their own names',async()=>{
    const r=reader('#page=alpha-compare&kind=strategies&chosen=book-1,book-2',{'/api/workbench/compare?':{status:'COMPARED',days:DAYS,same_span:true,tries:[came(5),came(4)]}}),markup=await r.open();
    assert.ok(r.reads.includes('/api/workbench/compare?strategy=book-1&strategy=book-2'),r.reads.join());
    assert.deepEqual(rowsOf(markup,'beside-measures').map(row=>row[0]),['Result','Annual excess','Annual return','Max drawdown'],'nothing the days alone cannot say');
    assert.deepEqual(rowsOf(markup,'beside-measures')[0].slice(1),['Not assessed','Not assessed']);
  });
  await check('a factor study: each factor stands by its t value and how much it separates, and what passes stands past the line under its own name',async()=>{
    const markup=await reader('#page=factor').open(),spots=dots(markup),far=key=>parseFloat(/left:([^%]*)/.exec(spots.find(n=>n.attrs['data-value']===key).attrs.style)[1]),line=parseFloat(/class="plot-since" style="left:([^%]*)/.exec(markup)[1]);
    assert.deepEqual(figuresOf(markup).map(row=>row.slice(0,2)),[['Factors tested','5'],['Highest t among those specified','Momentum (1 year)'],['IC','0.034'],['Spread','+1.20%']]);
    assert.deepEqual(new Set(spots.map(n=>[n.attrs['data-value'],...['is-lead','is-shown','is-faded'].map(cls=>hasClass(n,cls))].join())),new Set(['mom_252_21,true,false,false','rev_5,false,true,false','my_own_factor,false,true,false','beta_252,false,false,true']),'one without a t value has no place, and one not asked about is faint');
    const r=reader('#page=factor'),say=(key,slots)=>r.in('t')('workbench.page.factor_'+key,slots);assert.equal(led(markup,'t'),'1 passed '+say('stands',{mark:'3.71',most:'4.40'}));
    assert.ok(markupNodes(markup).some(n=>hasClass(n,'hint')&&n.attrs['data-tip']===say('sealed_between',{to:'2021-12',from:'2022-12'})),'why it ends previously today is on the span');
    assert.ok(far('mom_252_21')>line&&far('rev_5')<line,'the line to pass stands between them');assert.ok(words(markup).includes('Momentum (1 year) 4.40'),words(markup));
    assert.deepEqual(rowsOf(markup,'factors').map(row=>row.slice(0,2)),[['Momentum (1 year)','Momentum'],['Reversal (1 week)','Reversal'],['my own factor','Custom'],['Volatility (1 month)','Volatility']]);
    assert.deepEqual(markupNodes(markup.split('data-table="factors"')[1]).filter(n=>hasClass(n,'table-open')).map(n=>n.attrs['data-value']),['mom_252_21','rev_5','my_own_factor','vol_21'],'each opens from its row');
    await r.open();const all=await r.press('factors-show','all');assert.equal(rowsOf(all,'factors').length,5);assert.ok(!dots(all).some(n=>hasClass(n,'is-faded')));
  });
  await check('a factor that would pass on today\'s members is undetermined in the head, in its row and where it is opened',async()=>{
    const test={...TEST,passed:0,factors:[{...HOLDS[0],state:'untold'},BESIDE,...FAILS]},r=reader('#page=factor',{'/api/workbench/factors':{status:'FACTORS',studies:[STUDY,OLDER],running:0,test,sources:SOURCES}}),read=[];r.p.Panel.follow=(spec)=>read.push(spec);const markup=await r.open();
    assert.ok(led(markup,'t').startsWith('1 undetermined '),led(markup,'t'));assert.ok([...markup.matchAll(/data-action="factors-show" data-value="([^"]*)"/g)].some(([,kind])=>kind==='untold'));
    assert.ok(words(read.at(-1).read('mom_252_21').body).startsWith(r.in('t')('report.strategy.untold')));
  });
  await check('a factor opened answers at the head of each part: its years, which companies it puts first and last and which of them are held, its likes and the models that take it',async()=>{
    const row=(ticker,value)=>({ticker,name:'The '+ticker,value}),ends={status:'FACTOR',session:'2026-12-22',companies:469,highest:[row('TXN',0.0004),row('AAA',0.0003)],lowest:[row('ZZZ',-0.0002),row('ORCL',-0.0001)]},models={status:'MODELS',models:[{name:'Momentum model',leans:[{factor:'beta_252',share:0.5},{factor:'mom_252_21',share:0.068}]},{name:'Without',leans:[]}]};
    const r=reader('#page=factor&card=mom_252_21',{'/api/workbench/factor?':ends,'/api/workbench/models':models,'/api/workbench/factors':{status:'FACTORS',studies:[STUDY,OLDER],running:0,test:{...TEST,factors:[{...HOLDS[0],alike:['beta_252']},BESIDE,...FAILS]},sources:SOURCES}}),read=[];r.p.Data.today=()=>({value:RAN,error:null,loading:false});r.p.Panel.follow=(spec)=>read.push(spec);await r.open();read.at(-1).read('mom_252_21');await settle();
    const {name,kind,measures,body,aside}=read.at(-1).read('mom_252_21'),papers=markupNodes(String(aside[0].rows.map(([,value])=>value).join(''))+String(body)).filter(n=>hasClass(n,'factor-paper')).map(n=>n.attrs.href);
    assert.equal(name,'Momentum (1 year)');assert.equal(words(kind),'Momentum');assert.equal(measures.length,5);assert.deepEqual(papers,['jeg','daniel','mclean'].map(key=>'https://papers.test/10.1/'+key),'its paper, the one on where it fails, the one on what is published');assert.ok(['Falls in a rebound.','Costs take part of it.','Less once published.'].every(said=>part(body,'Known limits').includes(said)),'its limits are what the entry says');
    assert.deepEqual(parts(body),['By year','Known limits','Top and bottom today','Highly correlated factors','Used in']);
    assert.deepEqual(rowsOf(body,'factor-spans').map(row=>row.map(cell=>cell.replace(/^.* (?=[+\u2212\d])/,''))).map(row=>row.slice(1)),[['0.030','+1.00%'],['\u22120.004','\u22120.20%']]);
    assert.ok(part(body,'Top and bottom today').startsWith('The portfolio holds 1 of the top 2 and 0 of the bottom 2 2026-12-22, 469 stocks'),part(body,'Top and bottom today'));assert.deepEqual(rowsOf(body,'factor-first').map(cells=>cells.map(cell=>cell.replace(' Held',''))),[['The TXN TXN','4.000'],['The AAA AAA','3.000']],'very small ones are counted in the power of ten the head names');assert.ok(words(body).includes('\u00d7 10\u207b\u2074'));
    assert.deepEqual(rowsOf(body,'factor-alike').map(cells=>cells[0]),['Market beta (1 year)']);assert.deepEqual(rowsOf(body,'factor-used').map(cells=>cells.slice(0,2)),[['Momentum model','2 / 2']]);
    const from=(key)=>facts(read.at(-1).read(key).aside).Definition;assert.equal(from('rev_5').Source,'A Person');assert.equal(from('beta_252').Source,'A common measure, from no one paper');assert.deepEqual(Object.keys(from('my_own_factor')),[],'its author states its formula, which is not read here');
    const own=read.at(-1).read('my_own_factor');assert.equal(words(own.kind),'Custom');assert.ok(!words(own.body).includes('undefined')&&!words(own.body).includes('Used in'));
  });
  await check('a study whose results cannot be read says why and leaves the others to choose from; a record that cannot be read is named under the rest',async()=>{
    const lost=[{task_id:'99999999-8888-7777-6666-5555e14eb5a9',failure_code:'research_experiment.task_binding_mismatch',detail:'x'}],answer={status:'FACTORS',studies:[STUDY,OLDER],running:0,sources:SOURCES},unread={task_id:'study-1',failure_code:'factor_research.verified_readback_unavailable',detail:''};
    const beside=words(await reader('#page=factor',{'/api/workbench/factors':{...answer,test:TEST,unread:null,lost}}).open());assert.ok(beside.includes('Records unavailable (1): e14eb5a9')&&beside.includes('Factors tested'),beside);
    const r=reader('#page=factor',{'/api/workbench/factors':{...answer,test:null,unread,lost:[]}}),said=await r.open();assert.ok(words(said).includes(r.in('t')('workbench.page.factor_results_not_read'))&&words(said).includes('Which factors work'),words(said));assert.ok(!said.includes('page-strip')&&!said.includes('data-table="factors"'));
    await r.press('factor-study','study-0');assert.ok(r.reads.includes('/api/workbench/factors?study=study-0'));
    const alone=words(await reader('#page=factor',{'/api/workbench/factors':{...answer,studies:[OLDER],test:null,unread:lost[0],lost}}).open());assert.ok(alone.includes('2026-12-20')&&!alone.includes('Records unavailable'),alone);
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
    assert.ok(words(card.replace(/^[^>]*>/,'')).startsWith('Backtests Open backtests Momentum 5 tests, 1 passed'),words(card));
    assert.deepEqual(ways(card).map(way=>[way.get('page'),way.get('goal')]),[['portfolio-studies','winners']],'one with no try yet waits for its first');
    assert.deepEqual(dots(card).map(n=>[n.attrs['data-action'],n.attrs['data-value']]),['try-1','try-2','try-3'].map(key=>['tries-open','winners:'+key]));
    assert.ok(!card.includes('plot-way'),'did any pass: the dots and the mark, and no way between them');
    assert.ok(!words(card).includes('Always invested'),'the best alone has its name');
    const alone=research('single','One rule',[TRIES[0]]),only=reader('#page=overview',{'/api/workbench/researches':{researches:[alone]},'/api/experience-research?goal_id=single':whole(alone,[TRIES[0]])});only.p.Data.today=()=>({value:RAN,error:null,loading:false});const said=cardIn(await only.open(),'tries');
    assert.ok(words(said).endsWith('t 1.08 '+r.in('t')('workbench.page.tries_stands',{word:'Failed',mark:'2.83',n:'18'}))&&!dots(said).length,'one try alone is its sentence: '+words(said));
    await r.press('tries-open','winners:try-3');assert.deepEqual(['page','goal','card'].map(key=>q(r.c).get(key)),['portfolio-studies','winners','try-3']);
  });
});

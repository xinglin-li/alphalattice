/* The risk page over an answer of its tool (`/api/tools/book-risk`): what it draws of each part, and what it leaves out. */
const {assert,check,run,vm,hasClass,localizedContext,makeContext,markupNodes,settle} = require('./workbench_route_context.cjs');
const {RAN,recorded,words,figuresOf} = require('./workbench_day.cjs');
const DAYS=['2026-12-17','2026-12-18','2026-12-21'],fall=(kind,from,to,book,index,without=[])=>({kind,from,to,book,index,without_a_price:without,path:{sessions:[from,to],book:[0,book],index:[0,index]}});
const ANSWER={status:'BOOK_RISK',risk_as_of:'2026-12-22',positions_for:'2026-12-23',volatility_annualized:0.203,volatility_per_session:0.0128,loss_one_day_in_twenty:0.021,shared_share:0.95,companies:3,as_many_as:2.2,covered_weight:0.9,
  sectors:[{sector:'Technology',weight:0.5,share:0.7},{sector:'Energy',weight:0.4,share:0.3}],
  holdings:[{name:'ADI',sector:'Technology',weight:0.3,share:0.45},{name:'VLO',sector:'Energy',weight:0.4,share:0.3},{name:'TXN',sector:'Technology',weight:0.2,share:0.25}],
  beside_index:{beta:0.79,index_volatility_annualized:0.142},closest:{ADI:{TXN:0.81}},uncovered:[{name:'NEW',weight:0.1}],
  groups:[{names:['ADI','TXN','VLO'],sectors:{Technology:0.5,Energy:0.02},weight:0.52,share:0.72,moves_alike:0.57},{names:['VLO','XOM'],sectors:{Energy:0.4},weight:0.4,share:0.3,moves_alike:0.6}],
  past_falls:[fall('INDEX_FELL','2020-02-19','2020-03-23',-0.378,-0.321,[{name:'NEW',weight:0.1}]),fall('WORST_MONTH_OF_THE_YEAR','2026-11-13','2026-12-15',-0.078,-0.078)],
  model_record:{spans:[60,250].map(n=>({sessions:n,expected_volatility_annualized:0.182,came_volatility_annualized:0.21,days_beyond_the_loss:n===60?7:16,days_beyond_expected:n/20})),days:{sessions:DAYS,came:[0.01,-0.046,-0.01],loss_line:[-0.021,-0.022,-0.021]}},not_held:[]};
function reader({answer=ANSWER,day=RAN,lang='en'}={}) {
  const asked=[],options={hash:'#page=risk-analysis',body:async url=>{if(!url.startsWith('/api/tools/'))return recorded(url)||{};asked.push(url);return typeof answer==='function'?answer():answer;}},c=lang==='en'?makeContext(options):localizedContext(lang,options),p=c.probe;
  p.Data.today=()=>({value:day,error:null,loading:false});c.patchMain=()=>{};p.readRoute();
  const page=()=>String(vm.runInContext("PAGES['risk-analysis']()",c));
  const say=(key,slots)=>words(String(vm.runInContext('t',c)('workbench.tools.book_risk_'+key,slots)));
  return {asked,page,say,open:async()=>{page();await settle();return page();}};
}
const card=(markup,name)=>words(markup.split(`data-part="${name}"`)[1]?.split('data-part=')[0].replace(/^[^>]*>/,'')||'');

run('workbench_book_risk',async()=>{
  await check('it asks for the day in view once, and says what the whole book could lose before anything else',async()=>{
    const r=reader(),markup=await r.open();r.page();assert.deepEqual(r.asked,['/api/tools/book-risk?task_id='+RAN.selector.update_task_id]);
    assert.deepEqual(figuresOf(markup),[['swing','20.3%','swing_note',{value:'14.2%'}],['beta','0.79','beta_note'],['loss','2.1%','loss_note'],['alike',r.say('alike_value',{n:'2'}),'alike_note',{n:'3'}]].map(([name,value,note,slots])=>[r.say(name),value,r.say(note,slots)]));
    assert.ok(markup.includes(r.say('as_of',{date:'2026-12-22'})),'the day whose close the model reads through stands in the head');assert.ok(/NEW.*10\.0%/.test(words(markup)),'a holding in none of the numbers is named with its weight');
  });
  await check('each part has its answer in its first line and its own picture under it',async()=>{
    const r=reader(),markup=await r.open(),nodes=markupNodes(markup),leads=(part,value,key,slots)=>assert.ok(card(markup,part).includes(value+' '+r.say(key,slots)),card(markup,part));
    leads('companies','100%','companies_note',{weight:'90%'});assert.equal(nodes.filter(n=>hasClass(n,'plot-spot')&&n.attrs['data-value']).length,3,'a dot a company');assert.ok(!markup.includes(r.say('closest'))&&!markup.includes('plot-tie'),'who moves with whom is no part of this picture');
    leads('sectors','70%','sectors_note',{sector:'Technology',weight:'50%'});assert.ok(card(markup,'sectors').includes('+20.0'));
    const together=card(markup,'groups');assert.ok(together.includes('72%')&&together.includes('0.57'),together);assert.equal((together.match(/Technology/g)||[]).length,1,'a Sector with less than a fifth of a group is not named under it');assert.ok(!together.includes('0.60'),'two that move together are no group');
    const falls=card(markup,'falls');leads('falls','\u221237.8%','falls_note',{span:r.say('falls_2020')});assert.ok(falls.includes(r.say('falls_worst')),falls);assert.ok(falls.includes(r.say('falls_priced',{names:'NEW 10.0%'})),'who had no price then, with its weight: '+falls);assert.equal(nodes.filter(n=>hasClass(n,'plot-line')).length,4);
    leads('record',r.say('record_value',{n:'7'}),'record_note',{n:'60',due:'3'});assert.equal(nodes.filter(n=>hasClass(n,'plot-spot')&&hasClass(n,'is-watch')).length,1,'the one day that lost more than the model said');assert.ok(card(markup,'record').includes(r.say('record_span',{n:'250',expected:'18.2%',came:'21.0%',beyond:'16',due:'13'})),card(markup,'record'));
  });
  await check('what the workspace does not hold is not drawn, and the rest keeps its place',async()=>{
    const {beside_index,groups,past_falls,model_record,closest,...bare}=ANSWER,markup=await reader({answer:{...bare,closest:{},uncovered:[]}}).open();
    assert.deepEqual([...markup.matchAll(/data-part="([^"]*)"/g)].map(([,name])=>name),['companies','sectors']);assert.equal(figuresOf(markup).length,3,'with no index there is no beta');assert.ok(!words(markup).includes('S&P'));
  });
  await check('without the prices the companies still stand, and many without a price are the first three and how many more',async()=>{
    const {beside_index,groups,past_falls,closest,...bare}=ANSWER,r=reader({answer:{...bare,not_held:[{part:'groups',reason:'book_risk.index_prices_not_held'}]}}),markup=await r.open();
    assert.equal(markupNodes(markup).filter(n=>hasClass(n,'plot-spot')&&n.attrs['data-value']).length,3);assert.ok(!markup.includes('index_prices_not_held'),'the page draws what it has and says nothing of the rest');
    const gone=['A','B','C','D','E'].map(name=>({name,weight:0.02})),many=reader({answer:{...ANSWER,past_falls:[fall('INDEX_FALL','2020-02-19','2020-03-23',-0.3,-0.3,gone)]}}),told=card(await many.open(),'falls');
    assert.ok(told.includes(many.say('falls_more',{names:'A 2.0%, B 2.0%, C 2.0%',n:'2',weight:'4.0%'})),told);
  });
  await check('a day whose risk was refused says why and can be read again; one not run says so',async()=>{
    const r=reader({answer:{status:'REFUSED',failure_code:'risk_research.positions_not_published',detail:'The update holds no positions.'}}),markup=await r.open();assert.ok(words(markup).includes('Try again')&&words(markup).includes('The update holds no positions.'),words(markup));assert.equal(r.asked.length,1);
    const none=reader({day:{status:'NO_DAY'}});await none.open();assert.deepEqual(none.asked,[]);
  });
  await check('every word of it is there in Chinese',async()=>{
    const r=reader({lang:'zh'}),text=words(await r.open());for(const key of ['companies','sectors','groups','falls','record'])assert.ok(/[\u4e00-\u9fff]/.test(r.say(key))&&text.includes(r.say(key)),key);
    assert.ok(!text.includes('workbench.tools')&&!/\bof the\b/.test(text),text);
  });
});

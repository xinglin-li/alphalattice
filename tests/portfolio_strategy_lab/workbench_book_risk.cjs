/* The risk page over an answer of its tool (`/api/tools/book-risk`): what it draws of each part, and what it leaves out. */
const {assert,check,run,vm,hasClass,localizedContext,makeContext,markupNodes,settle} = require('./workbench_route_context.cjs');
const {RAN,recorded,words,figuresOf} = require('./workbench_day.cjs');
const DAYS=['2026-12-17','2026-12-18','2026-12-21'],fall=(kind,from,to,book,index,without=[])=>({kind,from,to,book,index,without_a_price:without,path:{sessions:[from,to],book:[0,book],index:[0,index]}});
const ANSWER={status:'BOOK_RISK',risk_as_of:'2026-12-22',positions_for:'2026-12-23',volatility_annualized:0.203,volatility_per_session:0.0128,loss_one_day_in_twenty:0.021,shared_share:0.95,companies:3,as_many_as:2.2,covered_weight:0.9,
  expected_shortfall_one_day_in_twenty:0.0264,historical_tail_loss:{status:'ESTIMATED',sessions:252,tail_sessions:13,loss_one_day_in_twenty:0.024,expected_shortfall_one_day_in_twenty:0.036,without_a_price:[{name:'NEW',weight:0.1}]},
  sectors:[{sector:'Technology',weight:0.5,share:0.7},{sector:'Energy',weight:0.4,share:0.3}],
  holdings:[{name:'ADI',sector:'Technology',weight:0.3,share:0.45},{name:'VLO',sector:'Energy',weight:0.4,share:0.3},{name:'TXN',sector:'Technology',weight:0.2,share:0.25}],
  beside_index:{beta:0.79,index_volatility_annualized:0.142},closest:{ADI:{TXN:0.81}},uncovered:[{name:'NEW',weight:0.1}],
  groups:[{names:['ADI','TXN','VLO'],sectors:{Technology:0.5,Energy:0.02},weight:0.52,share:0.72,moves_alike:0.57},{names:['VLO','XOM'],sectors:{Energy:0.4},weight:0.4,share:0.3,moves_alike:0.6}],
  past_falls:[fall('INDEX_FELL','2020-02-19','2020-03-23',-0.378,-0.321,[{name:'NEW',weight:0.1}]),fall('WORST_MONTH_OF_THE_YEAR','2026-11-13','2026-12-15',-0.078,-0.078)],
  model_record:{spans:[60,250].map(n=>({sessions:n,expected_volatility_annualized:0.182,came_volatility_annualized:0.21,days_beyond_the_loss:n===60?7:16,days_beyond_expected:n/20})),days:{sessions:DAYS,came:[0.01,-0.046,-0.01],loss_line:[-0.021,-0.022,-0.021]}},not_held:[]};
function reader({answer=ANSWER,day=RAN,lang='en',study=null}={}) {
  const asked=[],options={hash:'#page=risk-analysis'+(study?'&study=saved':''),body:async url=>{if(study&&url.startsWith('/api/experiments/readback?')){asked.push(url);return study;}if(!url.startsWith('/api/tools/'))return recorded(url)||{};asked.push(url);return typeof answer==='function'?answer(new URL(url, 'http://workbench.test')):answer;}},c=lang==='en'?makeContext(options):localizedContext(lang,options),p=c.probe;
  p.Data.today=()=>({value:day,error:null,loading:false});c.patchMain=()=>{};p.readRoute();
  const page=()=>String(vm.runInContext("PAGES['risk-analysis']()",c)),press=key=>{vm.runInContext('Board',c).press(key);return page();};
  const say=(key,slots)=>words(String(vm.runInContext('t',c)('workbench.tools.book_risk_'+key,slots)));
  return {asked,page,say,press,select:value=>{day=value;},open:async()=>{page();await settle();return page();}};
}
const card=(markup,name)=>words(markup.split(`data-part="${name}"`)[1]?.split('data-part=')[0].replace(/^[^>]*>/,'')||'');

run('workbench_book_risk',async()=>{
  await check('it asks for the day in view once, and says what the whole book could lose before anything else',async()=>{
    const r=reader(),markup=await r.open();r.page();assert.deepEqual(r.asked,['/api/tools/book-risk?'+new URLSearchParams({task_id:RAN.selector.update_task_id,update_publication_hash:RAN.selector.update_publication_hash})]);
    assert.deepEqual(figuresOf(markup),[['swing_part','20.3%','swing_note',{value:'14.2%'}],['beta','0.79','beta_note'],['alike',r.say('alike_value',{n:'2'}),'alike_part',{n:'3'}]].map(([name,value,note,slots])=>[r.say(name,{weight:'90.0%'}),value,r.say(note,slots)]),'a figure of the covered holdings says so');
    const all=reader({answer:{...ANSWER,uncovered:[],covered_weight:1}}),whole=await all.open();assert.deepEqual([figuresOf(whole)[0][0],figuresOf(whole)[2][2]],[all.say('swing'),all.say('alike_note',{n:'3'})]);assert.ok(words(markup).includes(r.say('tail_normal_part',{weight:'90.0%'}))&&!words(whole).includes('90.0%'));
    for(const lang of ['en','zh']){const left=reader({lang,answer:{...ANSWER,without_a_group:{names:[{name:'TXN',weight:0.2,sessions_without_a_price:1}],in_words:''}}});assert.ok(words(await left.open()).includes(left.say('groups_left',{names:'TXN 20.0%'})),'one compared with no other is named');
      const moved=reader({lang,answer:{...ANSWER,over_fewer_sessions:{names:[{name:'NEW',weight:0.1,sessions:200}],in_words:''},together_lately:{count:4,pairs:['A','B','C','D'].map((name)=>({names:['TXN',name],last_quarter:0.9,year:0.31})),in_words:''}}}),told=words(await moved.open()),pair=(other)=>moved.say('groups_pair',{one:'TXN',other,year:'0.31',last:'0.90'});
      assert.ok(told.includes(moved.say('groups_fewer',{names:'NEW 200'})),'one compared over fewer sessions is named');assert.ok(told.includes(pair('C'))&&!told.includes(pair('D')),'the first three pairs that came together are told');}
    const fitted=async(both_lists)=>words(await reader({answer:{...ANSWER,industries_fitted_on:{companies:512,both_lists}}}).open()).includes(r.say('fitted_both',{n:'512'}));assert.deepEqual([await fitted(true),await fitted(false)],[true,false],'two lists in one fit are said');
    const away=reader({answer:{...ANSWER,beside_index:{...ANSWER.beside_index,through:'2026-12-21'}}});assert.deepEqual(figuresOf(await away.open())[1],[away.say('beta'),'0.79',away.say('beta_through',{day:'2026-12-21'})],'the last day both had a price, where it is not the book\'s own');
    assert.ok(markup.includes(r.say('as_of',{date:'2026-12-22'})),'the day whose close the model reads through stands in the head');assert.ok(/NEW.*10\.0%/.test(words(markup)),'a holding in none of the numbers is named with its weight');
  });
  await check('two publications of the same update have their own figures',async()=>{
    const other={...RAN,selector:{...RAN.selector,update_publication_hash:'other'}};
    const r=reader({answer:url=>({...ANSWER,volatility_annualized:url.searchParams.get('update_publication_hash')==='other'?0.381:0.203})});
    assert.ok(words(await r.open()).includes('20.3%'));
    r.select(other);
    const figures=words(await r.open());
    assert.ok(figures.includes('38.1%')&&!figures.includes('20.3%'));
    assert.deepEqual(r.asked.map(url=>new URL(url,'http://workbench.test').searchParams.get('update_publication_hash')),['hash-23','other']);
    r.select({...other,selector:{update_task_id:RAN.selector.update_task_id}});
    const unread=await r.open();
    assert.ok(!words(unread).includes('38.1%')&&unread.includes('risk_research.installed_risk_surface_absent'));
    assert.equal(r.asked.length,2);
  });
  await check('the tail rows compare the normal and historical figures in both languages',async()=>{
    for(const lang of ['en','zh']){
      const r=reader({lang}),tail=words((await r.open()).split('class="book-tail-loss"')[1].split('</div>')[0]);
      assert.ok(tail.includes(r.say('tail_var')+' 2.1% 2.4%'),tail);
      assert.ok(tail.includes(r.say('tail_es')+' 2.6% 3.6%'),tail);
      assert.ok(tail.includes(r.say('tail_sample',{tail:'13',n:'252'})),tail);
      assert.ok(tail.includes(r.say('tail_unpriced',{names:'NEW 10.0%'})),tail);
    }
  });
  await check('the basis opens from the head: this day\u2019s own figures, what was left out and why there are no directions; a second press closes it',async()=>{
    const directions={status:'NOT_HELD',reason:'TOO_LITTLE_HISTORY',sessions:186,needed:252,cash_weight:0},r=reader({answer:{...ANSWER,directions}}),shut=await r.open();
    assert.ok(/aria-expanded="false"[^>]*>Calculation basis/.test(shut)&&!shut.includes('id="risk-basis"'));
    const markup=r.press('basis'),panel=markup.split('id="risk-basis"')[1].split('</section>')[0],told=words(panel.slice(panel.indexOf('>')+1)),rows=[...panel.matchAll(/<dt>([^]*?)<\/dt><dd[^>]*>([^]*?)<\/dd>/g)].map(([,name,value])=>[words(name),words(value)]);
    assert.deepEqual(rows,[['basis_day','2026-12-22'],['basis_session','1.2800%'],['basis_quantile','1.6406'],['basis_loss','2.10%'],['basis_uncovered','NEW \u00b7 10.0%']].map(([key,value])=>[r.say(key),value]),'the coefficient is the day\u2019s loss over its volatility, not a number of the page');
    for(const [key,slots] of [['basis_normal'],['basis_said',{loss:'2.10%'}],['basis_covered'],['ways_too_little_history',{sessions:'186',needed:'252'}],['ways_needs_said',{needed:'252',short:'66'}]])assert.ok(told.includes(r.say(key,slots)),key+': '+told);
    assert.ok(markup.includes('page=plugins&amp;card=tool%3Abook_risk'),'the way to every method of the tool');assert.ok(!r.press('basis').includes('id="risk-basis"'));
  });
  await check('the directions are told where the day holds them, and each reason for none has its own words',async()=>{
    const told=async directions=>{const r=reader({answer:{...ANSWER,uncovered:[],directions}});await r.open();return [r,words(r.press('basis'))];};
    const [r,held]=await told({status:'HELD',effective_directions:1.83,largest_share:0.72,sessions:2011,needed:252});assert.ok(held.includes(r.say('ways_held',{n:'1.8',sessions:'2,011',share:'72%'})),held);assert.ok(held.includes(r.say('basis_beyond'))&&!held.includes(r.say('ways_needs')));
    for(const [given,key,slots] of [[{reason:'NO_PRICES',missing:[{name:'NEW',weight:0.1}]},'ways_no_prices',{names:'NEW \u00b7 10.0%'}],[{reason:'TOO_LITTLE_HISTORY',sessions:900,needed:252},'ways_one_holding'],[{reason:'TOO_FEW_MOVING_HOLDINGS',sessions:900,needed:252},'ways_too_few_moving_holdings'],[{reason:'NEAR_ZERO_VARIANCE',sessions:900,needed:252},'ways_near_zero_variance'],[{reason:'book_risk.prices_not_held'},'ways_not_read']]){
      const [one,text]=await told({status:'NOT_HELD',...given});assert.ok(text.includes(one.say(key,slots)),key+': '+text);assert.ok(!/prices_not_held|undefined|NaN/.test(text),text);}
    const none=reader();await none.open();assert.ok(!words(none.press('basis')).includes(none.say('ways')),'an answer kept before there were directions');
  });
  await check('each part has its answer in its first line and its own picture under it',async()=>{
    const r=reader(),markup=await r.open(),nodes=markupNodes(markup),leads=(part,value,key,slots)=>assert.ok(card(markup,part).includes(value+' '+r.say(key,slots)),card(markup,part));
    leads('companies','100%','companies_note',{weight:'90%'});assert.equal(nodes.filter(n=>hasClass(n,'plot-spot')&&n.attrs['data-value']).length,3,'a dot a company');assert.ok(!markup.includes(r.say('closest'))&&!markup.includes('plot-tie'),'who moves with whom is no part of this picture');
    leads('sectors','70%','sectors_note',{sector:'Technology',weight:'50%'});assert.ok(card(markup,'sectors').includes('+20.0%'));
    const together=card(markup,'groups');assert.ok(together.includes('72%')&&together.includes('0.57'),together);assert.equal((together.match(/Technology/g)||[]).length,1,'a Sector with less than a fifth of a group is not named under it');assert.ok(!together.includes('0.60'),'two that move together are no group');
    const falls=card(markup,'falls');leads('falls','\u221237.8%','falls_note',{span:r.say('falls_2020')});assert.ok(falls.includes(r.say('falls_worst')),falls);assert.ok(falls.includes(r.say('falls_priced',{names:'NEW 10.0%'})),'who had no price then, with its weight: '+falls);assert.equal(nodes.filter(n=>hasClass(n,'plot-line')).length,4);
    leads('record',r.say('record_value',{n:'7'}),'record_note',{n:'60',due:'3'});assert.equal(nodes.filter(n=>hasClass(n,'plot-spot')&&hasClass(n,'is-watch')).length,1,'the one day that lost more than the model said');const [,given]=/class="plot-level" d="M([^"]*)"/.exec(markup.split('data-part="record"')[1])||[],tops=given?.split('L').map(at=>at.split(' ').map(Number)[1]);assert.ok(tops?.length>=DAYS.length&&tops.every(Number.isFinite)&&new Set(tops).size===2,'and the loss the model gave each day is a line of its own: '+given);assert.ok(card(markup,'record').includes(r.say('record_span',{n:'250',expected:'18.2%',came:'21.0%',beyond:'16',due:'13'})),card(markup,'record'));
  });
  await check('what the workspace does not hold is not drawn, and the rest keeps its place',async()=>{
    const {beside_index,groups,past_falls,model_record,closest,expected_shortfall_one_day_in_twenty,historical_tail_loss,...bare}=ANSWER,markup=await reader({answer:{...bare,closest:{},uncovered:[]}}).open();
    assert.deepEqual([...markup.matchAll(/data-part="([^"]*)"/g)].map(([,name])=>name),['companies','sectors']);assert.equal(figuresOf(markup).length,3,'with no index there is no beta');assert.ok(!words(markup).includes('S&P'));
  });
  await check('without the prices the companies still stand, and many without a price are the first three and how many more',async()=>{
    const {beside_index,groups,past_falls,closest,...bare}=ANSWER,r=reader({answer:{...bare,not_held:[{part:'groups',reason:'book_risk.index_prices_not_held'}]}}),markup=await r.open();
    assert.equal(markupNodes(markup).filter(n=>hasClass(n,'plot-spot')&&n.attrs['data-value']).length,3);assert.ok(!markup.includes('index_prices_not_held'),'the page draws what it has and says nothing of the rest');
    const own=reader({answer:{...ANSWER,past_falls:[{...fall('INDEX_FALL','2020-02-18','2020-03-24',-0.3,-0.3,[]),index_fall:{from:'2020-02-19',to:'2020-03-23',came:-0.341}}]}}),its=card(await own.open(),'falls');
    assert.ok(its.includes(own.say('falls_own',{came:'\u221234.1%',from:'2020-02-19',to:'2020-03-23'})),'the index\'s own fall and days where the holdings\' exchange was closed: '+its);
    const shut={...fall('INDEX_FALL','2026-12-24','2026-12-28',null,-0.12,[])},since=reader({answer:{...ANSWER,past_falls:[{...shut,path:{...shut.path,book:null}}]}}),only=card(await since.open(),'falls');
    assert.ok(only.includes(since.say('falls_alone')),'a fall the holdings\' exchange has not opened since: '+only);
    const gone=['A','B','C','D','E'].map(name=>({name,weight:0.02})),many=reader({answer:{...ANSWER,past_falls:[fall('INDEX_FALL','2020-02-19','2020-03-23',-0.3,-0.3,gone)]}}),told=card(await many.open(),'falls');
    assert.ok(told.includes(many.say('falls_more',{names:'A 2.0%, B 2.0%, C 2.0%',n:'2',weight:'4.0%'})),told);
    for(const lang of ['en','zh']){
      const noTail=reader({lang,answer:{...ANSWER,historical_tail_loss:{status:'NOT_HELD',without_a_price:[{name:'NEW',weight:0.1}]}}});
      const tail=words((await noTail.open()).split('class="book-tail-loss"')[1].split('</div>')[0]);
      assert.ok(tail.includes(noTail.say('tail_var')+' 2.1% —')&&tail.includes(noTail.say('tail_es')+' 2.6% —'),tail);
      assert.ok(tail.includes(noTail.say('tail_unavailable'))&&tail.includes(noTail.say('tail_unpriced',{names:'NEW 10.0%'})),tail);
    }
  });
  await check('a day whose risk was refused says why and can be read again; one not run says so',async()=>{
    const r=reader({answer:{status:'REFUSED',failure_code:'risk_research.positions_not_published',detail:'The update holds no positions.'}}),markup=await r.open();assert.ok(words(markup).includes('Try again')&&words(markup).includes('The update holds no positions.'),words(markup));assert.equal(r.asked.length,1);
    const none=reader({day:{status:'NO_DAY'}});await none.open();assert.deepEqual(none.asked,[]);
  });
  const saved=(formation,next,expected,came,more={})=>({formation_session:formation,next_session:next,shrinkage:0.5,condition_number:292.1,annualized_volatility_median:0.2389,equal_weight_predicted_variance:expected,equal_weight_realized_squared_return:came,gaussian_log_score_per_asset:2.9,...more});
  const SAVED={status:'EXPERIMENT_PUBLISHED',task_id:'saved',program:{kind:'risk.covariance-development'},document:{risk:{estimator:{capability:'EWMA_STANDARDIZED_LEDOIT_WOLF_CORRELATION',parameters:{}}}},result:{evaluations:[saved('2026-08-03','2026-08-04',0.0001,0.0004),saved('2026-08-04','2026-08-05',0.0001,0),saved('2026-08-05','2026-08-06',0.0002,null,{condition_number:null})]}};
  await check('a saved study opened by its address says how large the days came against what the model expected, then a row a day',async()=>{
    for(const lang of ['en','zh']){
      const r=reader({study:SAVED,lang}),markup=await r.open(),nodes=markupNodes(markup),lead=card(markup,'study'),rows=[...markup.split('data-table="risk-study"')[1].matchAll(/<tr[^>]*data-key="([^"]*)"[^>]*>([^]*?)<\/tr>/g)].map(([,key,row])=>[key,words(row)]);
      assert.deepEqual(r.asked,['/api/experiments/readback?task_id=saved'],'the study alone is read, no day\u2019s risk');
      assert.ok(lead.includes('1.41% '+r.say('study_note',{expected:'1.00%',n:'2'})),lead);assert.equal(nodes.filter(n=>hasClass(n,'plot-spot')).length,2,'a dot a day that came');
      assert.deepEqual(rows.map(([key])=>key),['2026-08-05','2026-08-04','2026-08-03'],'the newest first');assert.ok(rows[2][1].includes('1.00%')&&rows[2][1].includes('2.00%')&&rows[2][1].includes('292.1'),rows[2][1]);assert.ok(!/NaN|undefined|null/.test(words(markup)),words(markup));
      assert.ok(markupNodes(markup).some(n=>n.tag==='a'&&/page=risk-analysis/.test(n.attrs.href)&&!/study=/.test(n.attrs.href)),'the way to the holdings of today');
    }
    const none=reader({study:{...SAVED,result:{evaluations:[]}}});assert.ok(words(await none.open()).includes(none.say('study_none')));
    const refused=reader({study:{status:'EXPERIMENT_BLOCKED',failure_code:'fixture.refused'}}),said=words(await refused.open());assert.ok(!/undefined|NaN/.test(said),said);
  });
  await check('every word of it is there in Chinese',async()=>{
    const r=reader({lang:'zh'}),text=words(await r.open());for(const key of ['companies','sectors','groups','falls','record'])assert.ok(/[\u4e00-\u9fff]/.test(r.say(key))&&text.includes(r.say(key)),key);
    const opened=words(r.press('basis'));assert.ok(opened.includes('\u5355\u65e5\u635f\u5931\u8d85\u8fc7 2.10% \u7684\u6982\u7387\u4e3a 5%')&&opened.includes('\u6b63\u6001\u5206\u5e03\u5047\u8bbe'),opened);
    assert.ok(!text.includes('workbench.tools')&&!/\bof the\b/.test(text),text);
    const study=reader({lang:'zh',study:SAVED}),saved_=words(await study.open());assert.ok(/[\u4e00-\u9fff]/.test(study.say('study'))&&!saved_.includes('workbench.tools'),saved_);
  });
});

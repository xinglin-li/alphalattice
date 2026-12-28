// Models: whether each still ranks what follows, what it leans on, what each training came to and whom it rates highest, read
// beside the list of every model trained here. The page's own scripts run over three small models; how the pictures look is the
// browser walk's.
const {run,assert,makeContext,check,q,settle,markupNodes,hasClass,decode} = require('./workbench_route_context.cjs');
const {words,rowsOf,figuresOf,RAN} = require('./workbench_day.cjs');
const {missing,countIn} = require('./page_lists.cjs');

const month=(name,ic,excess,trend=null)=>({month:name,ic,excess,days:20,trend});
const tenths=(...values)=>values.map((excess,i)=>({excess,t:excess===null?null:i/2}));
const RISING=tenths(-0.004,-0.003,-0.002,-0.001,0,0.001,0.002,0.003,0.004,0.005),MIXED=tenths(0.001,-0.002,0.003,-0.001,0,0.001,0.002,-0.003,0.004,0.002);
const RECORD={names:100,horizon:5,start:'2026-07-01',end:'2026-12-16',days:120,ic:0.05,ic_t:3.1,offered:{ic:0.02,ic_t:1.4},recent:0.04,before:0.06,excess:0.0021,excess_t:2.4,standing:'holds',trained:'2026-07',next:'2027-01',tenths:RISING,
  months:[month('2026-10',0.09,0.004),month('2026-11',-0.03,-0.002,0.05),month('2026-12',0.09,0.004,0.04)]};
const model=(task_id,name,more={})=>({task_id,name,short:name.split(' ')[0],method:'regularized_linear',features:12,made:'2026-12-01T10:00:00Z',start:'2020-01-02',end:'2026-07-31',serves:[],record:null,standing:null,ic:null,ic_t:null,excess:null,excess_t:null,leans:[],trainings:[],first:null,rule:null,candidates:[],...more});
const trained=(at,ic)=>({month:at,start:`${Number(at.slice(0,4))-5}-${at.slice(5)}-02`,end:at+'-01',rows:126000,ic}),QUARTERS=['2026-10','2026-07','2026-04','2026-01','2025-10','2025-07','2025-04'];
const USED=model('used','Trend ranking',{rule:{months:3,purge:5,weights:[4,3,2,1]},serves:['Trend Rebound'],record:RECORD,standing:'holds',ic:0.05,ic_t:3.1,excess:0.0021,excess_t:2.4,
  leans:[['ppo_12_26',0.4],['rev_5',0.3],['my_idea',0.2],['clv',0.1]].map(([factor,share])=>({factor,share})),trainings:QUARTERS.map((at,i)=>trained(at,[0.02,-0.01,0.03,0.01,-0.02,0.04,null][i])),
  first:{day:'2026-12-16',rows:[['Texas Instruments','TXN',1,4],['Oracle','ORCL',2,null],['Kroger','KR',3,3]].map(([name,ticker,rank,before])=>({name,ticker,rank,before}))}});
const WEAK=model('weak','Reversal ranking',{made:'2026-12-05T10:00:00Z',standing:'unproven',ic:0.01,ic_t:0.6}),BARE=model('bare','First try',{made:'2026-11-05T10:00:00Z'});
const fold=(at,ic)=>({fold:at,ic,start:'2016-08-01',end:'2019-08-01',from:'2019-08-05',to:'2020-08-03'});
const TRIED=model('tried','Two ways',{standing:'unproven',ic:0.03,ic_t:0.9,rule:{months:1,purge:0,weights:[1]},candidates:[{ic:-0.01,spread:-0.0002,coverage:1,folds:[fold(0,-0.01),fold(1,null)]},{ic:0.03,spread:0.00028,coverage:0.98,folds:[fold(0,0.05),fold(1,0.01)]}]});
const OWN=model(null,'My quiet names',{trial:'try-7',goal:'winners',method:null,features:null,made:'2026-12-20T10:00:00Z',record:{...RECORD,horizon:21,offered:null,excess:null,excess_t:null,trained:null,next:null,tenths:[],months:RECORD.months.map(x=>({...x,excess:null}))},standing:'fading',ic:0.03,ic_t:2.5});

function reader({hash='#page=alpha',models=[USED,WEAK,BARE],lost=[],fail=null,day=RAN}={}) {
  const reads=[],c=makeContext({hash,inspectorDom:true,body:async url=>{reads.push(url);if(url.startsWith('/api/workbench/models?')){if(fail?.())throw Error('fixture.unreadable: Not read.');return {status:'MODELS',names:20,models,lost};}
    if(url.startsWith('/api/workbench/factors'))return {status:'FACTORS',studies:[],test:{factors:[{factor:'rev_5'}]}};
    return url.startsWith('/api/workbench/plugins')?{status:'PLUGINS',days:30,kinds:[{kind:'model',parts:[]}],methods:{},lost:[]}:{};}}),p=c.probe;
  c.queueMicrotask=queueMicrotask;p.Data.today=()=>({value:day,error:null,loading:false});p.readRoute();
  const page=()=>String(p.LiveViews.page()),open=async()=>{page();await settle();page();await settle();return page();};
  return {c,p,page,reads,open,press:async(action,on='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);return open();},
    card:async key=>{c.setRoute('#page=alpha&card='+key);await open();await settle();page();await settle();return words(String(c.inspector.innerHTML));}};
}
/* The list, a row a model: its key, whether it is the one read, and what its row says but for how long ago it was trained. */
const list=markup=>[...markup.matchAll(/<button([^>]*reader-row[^>]*)>([\s\S]*?)<\/button>/g)].map(([,own,body])=>[/data-value="([^"]*)"/.exec(own)[1],own.includes('aria-current'),decode(words(body.replace(/<time[\s\S]*?<\/time>/,'')))]);
/* The parts of the one that is read, each by its name: how many it holds, its first line, and what it draws. */
const part=(markup,name)=>markup.split(`<section class="panel-section page-card" aria-label="${name}">`)[1]?.split('<section class="panel-section')[0].split('<aside')[0]||'',names=markup=>[...markup.matchAll(/<section class="panel-section page-card" aria-label="([^"]*)"/g)].map(([,name])=>name);
const said=(markup,name)=>{const own=part(markup,name);return [words(/class="page-count num">([^<]*)/.exec(own)?.[1]||''),decode(words(own.split('<p class="card-led">')[1]?.split('</p>')[0]||''))];};
const linesIn=markup=>[...markup.matchAll(/class="plot-line is-(\w+)/g)].map(([,kind])=>kind),barsIn=markup=>[...markup.matchAll(/class="plot-bar ?([^"]*)"/g)].map(([,kind])=>kind);
const asked=r=>r.reads.filter(url=>url.startsWith('/api/workbench/models')).length;

run('workbench_models',async()=>{
  await check('the models stand in a list, those in use first, and the first is read beside it: its figures, then what stands behind them',async()=>{
    const r=reader(),markup=await r.open();assert.deepEqual(list(markup),[['used',true,'Trend ranking Effective In use IC 0.050'],['weak',false,'Reversal ranking Not significant IC 0.010'],['bare',false,'First try No record']]);
    assert.deepEqual(figuresOf(markup),[['IC','0.050','t 3.10'],['IC, last 6 months','0.040','0.060 previously'],['5-day excess of the top 20','+0.21%','t 2.40'],['Days scored','120','from 2026-07']]);
    assert.deepEqual(names(markup),['IC by month','Return by decile','Factor contribution','Top scores','Trainings','Monthly excess of the top 20']);assert.equal(asked(r),1);
    const about=decode(words(markup.split('<aside')[1].split('</aside>')[0]));for(const one of ['Features 12','Training window 5 years \u00b7 2021-10 \u2013 2026-10','return over the next 5 sessions','Last trained 2026-07','ends 5 sessions before its scores','Trained again every 3 months','Score weights last 4 trainings, newest first 4:3:2:1','Next training 2027-01','IC, all stocks 0.020 \u00b7 t 1.40','Used by Trend Rebound'])assert.ok(about.includes(one),one+' in '+about);
  });
  await check('a model scored on too few days says how many more it needs in place of a verdict',async()=>{
    for(const [n,words_] of [[108,'The days it was scored on are too few to tell: 108 more are needed.'],[1,'The days it was scored on are too few to tell: 1 more is needed.']]){
      const markup=await reader({models:[{...WEAK,standing:'short',ic_t:null,sessions_missing:n}]}).open();
      assert.deepEqual(list(markup),[['weak',true,'Reversal ranking Insufficient sample IC 0.010']]);assert.ok(decode(words(markup)).includes(words_));assert.deepEqual(figuresOf(markup),[['IC','0.010']]);
    }
    assert.ok(!decode(words(await reader().open())).includes('too few to tell'));
  });
  await check('each part opens with its answer: how many months it ranked right, what the top tenth earned and whether they rise in order',async()=>{
    const markup=await reader().open(),mixed=await reader({models:[{...USED,record:{...RECORD,horizon:1,tenths:MIXED}}]}).open();
    assert.deepEqual(said(markup,'IC by month'),['','2 months with a positive IC, 1 negative']);assert.deepEqual(barsIn(part(markup,'IC by month')),['','is-below',''],'the order of its scores in one colour');
    assert.deepEqual(said(markup,'Return by decile'),['','+0.50% top group excess every 5 sessions; return rises with the score']);assert.deepEqual(barsIn(part(markup,'Return by decile')),[...Array(4).fill('is-rest is-below'),...Array(5).fill('is-rest'),''],'ten bars, the top one alone in colour');
    assert.deepEqual(said(mixed,'Return by decile'),['','+0.20% top group excess daily; return does not rise with the score']);
    const few=await reader({models:[{...USED,record:{...RECORD,tenths:tenths(...Array(9).fill(0.001),null)}}]}).open();assert.ok(!names(few).includes('Return by decile'),'where a tenth held no name there is no such picture');
  });
  await check('what it leans on is a bar a factor with its share, by its name, and one that was tested leads to its test',async()=>{
    const markup=await reader().open(),own=part(markup,'Factor contribution'),rows=[...own.matchAll(/<li>([\s\S]*?)<\/li>/g)].map(([,row])=>decode(words(row)));
    assert.deepEqual(said(markup,'Factor contribution'),['4','40.0% Moving average gap (12/26 days) contributes most']);assert.deepEqual(rows,['Moving average gap (12/26 days) 40.0%','Reversal (1 week) 30.0%','my idea 20.0%',"Close location in the day's range 10.0%"]);
    assert.equal(own.split('class="bar-part"').length-1,4);assert.deepEqual(markupNodes(own).filter(n=>n.tag==='a').map(n=>new URLSearchParams(n.attrs.href.slice(1))).map(to=>[to.get('page'),to.get('card')]),[['factor','rev_5']]);
  });
  await check('the companies it rates highest stand by rank with the day before beside them, those held are marked, and each opens over what is read',async()=>{
    const r=reader(),markup=await r.open();assert.deepEqual(rowsOf(markup,'model-first'),[['1 Texas Instruments TXN','4',''],['2 Oracle ORCL','unranked','\u2013'],['3 Kroger KR','3','\u2013']],'one sold today is not held');
    assert.deepEqual(said(markup,'Top scores'),['3','1 held; scores as of the 2026-12-16 close']);assert.equal(part(markup,'Top scores').split('aria-label="Held"').length-1,1);
    assert.deepEqual(markupNodes(part(markup,'Top scores')).filter(n=>hasClass(n,'table-open')).map(n=>[n.attrs['data-action'],n.attrs['data-value']]),['TXN','ORCL','KR'].map(key=>['panel-part',key]));
    await r.press('panel-part','TXN');assert.match(words(String(r.c.inspector.innerHTML)),/^Technology Texas Instruments TXN Minor Weight 2\.50% /);assert.deepEqual([q(r.c).get('part'),list(r.page())[0].slice(0,2)],['TXN',['used',true]]);
    await r.press('panel-step','1');await r.press('panel-step','1');assert.equal(q(r.c).get('part'),'KR','the arrows go through the ten');assert.match(words(String(r.c.inspector.innerHTML)),/^Kroger KR /,'one no one holds opens too');
    const bare=await reader({day:{status:'NO_BOOK'}}).open();assert.deepEqual(said(bare,'Top scores'),['3','2026-12-16 latest scoring day'],'without a day of positions nothing is said of what is held');assert.equal(rowsOf(bare,'model-first')[0].length,2);
  });
  await check('each training says what it learned from and how the months after it came out; the first six until all are asked for',async()=>{
    const r=reader(),markup=await r.open(),rows=rowsOf(markup,'model-trainings');assert.deepEqual(said(markup,'Trainings'),['7','4 trainings with a positive IC after, 2 negative']);
    assert.equal(rows.length,6);assert.deepEqual(rows[1],['2026-07 2021-07 \u2013 2026-07','126,000','Negative IC','\u22120.010']);
    const all=rowsOf(await r.press('ranking-whole','usedtrainings'),'model-trainings');assert.equal(all.length,7);assert.deepEqual(all[6].slice(2),['\u2013','\u2013'],'one before its record began says nothing');assert.equal(rowsOf(await r.press('ranking-whole','usedtrainings'),'model-trainings').length,6);
  });
  await check('whether its ranking still holds is in sight: the mean of six months over the months themselves, a measure of one colour either way; what those months earned is green and red',async()=>{
    const markup=await reader().open(),own=part(markup,'IC by month');assert.deepEqual(linesIn(own),['ours']);assert.deepEqual([...own.matchAll(/class="plot-ended is-(\w+)"[^>]*>([^<]*)/g)].map(([,kind,name])=>[kind,name]),[['ours','6-month mean']]);
    assert.deepEqual(linesIn(part(await reader({models:[{...USED,record:{...RECORD,months:RECORD.months.map(x=>({...x,trend:null}))}}]}).open(),'IC by month')),[],'and none before it has six months');
    const kinds=drawn=>[...drawn.matchAll(/class="plot-bar([^"]*)"/g)].map(([,more])=>/ is-(gain|loss)/.exec(more)?.[1]||''),earned=part(markup,'Monthly excess of the top 20');assert.deepEqual([kinds(own),kinds(earned)],[['','',''],['gain','loss','gain']]);assert.ok(words(earned).startsWith('Monthly excess of the top 20 2 months ahead of the mean, 1 behind'),words(earned));
  });
  await check('one whose ranking holds on today\'s members is undetermined, and says why',async()=>{
    const r=reader({models:[{...USED,standing:'untold'},WEAK]}),markup=await r.open(),say=key=>require('node:vm').runInContext('t',r.c)(key);
    assert.ok(list(markup).find(([key])=>key==='used')[2].includes(say('workbench.page.model_untold')));assert.ok(words(markup).includes(say('report.strategy.untold')));
  });
  await check('one whose records cannot be read says so on its own row and in its place, with a way to ask again, and the others stand',async()=>{
    const r=reader({models:[{...BARE,unread:{task_id:'bare',failure_code:'research_experiment.refused'}},WEAK],lost:[{task_id:'0000-lost1234',failure_code:'research_experiment.task_binding_mismatch'}],hash:'#page=alpha&card=bare'}),markup=await r.open(),rows=list(markup),say=key=>require('node:vm').runInContext('t',r.c)('workbench.page.'+key);
    assert.ok(rows.find(([key])=>key==='bare')[2].includes(say('judged_lost')));assert.ok(rows.find(([key])=>key==='weak')[2].includes(say('model_unproven')));
    const said=words(markup);assert.ok(said.includes(say('model_records_not_read'))&&!said.includes(say('model_no_record_said')));assert.ok(said.includes('lost1234'),'a study that cannot be read is named under the list');
    const before=r.reads.filter(x=>x.startsWith('/api/workbench/models?')).length;await r.press('ranking-again');assert.equal(r.reads.filter(x=>x.startsWith('/api/workbench/models?')).length,before+1);
  });
  await check('it holds its whole list',async()=>assert.deepEqual(missing('alpha',countIn(markupNodes(await reader().open()))),[]));
  await check('a press on another reads it, by its address too; one with no record says what to ask for and keeps no empty part',async()=>{
    const r=reader(),weak=await r.press('reader-open','weak');assert.deepEqual(list(weak).map(([key,on])=>[key,on]),[['used',false],['weak',true],['bare',false]]);assert.equal(q(r.c).get('card'),'weak');
    assert.deepEqual(figuresOf(weak),[['IC','0.010','t 0.60']]);assert.deepEqual(names(weak),[]);assert.match(words(weak),/Not significant/);
    const bare=await r.press('reader-open','bare');assert.ok(!bare.includes('page-strip'));assert.match(words(bare),/Ranking power was not recorded in training .*Copy/);assert.deepEqual(names(bare),[]);
  });
  await check('with four or more they can be put in the order of their IC',async()=>{
    const r=reader({models:[USED,WEAK,BARE,model('best','Low volatility ranking',{made:'2026-10-05T10:00:00Z',standing:'holds',ic:0.07,ic_t:4})]}),keys=markup=>list(markup).map(([key])=>key);assert.deepEqual(keys(await r.open()),['used','weak','bare','best']);
    assert.deepEqual(keys(await r.press('ranking-order','ic')),['best','used','weak','bare']);assert.ok(!(await reader().open()).includes('ranking-order'));
  });
  await check('a model written as a file stands in the same list and is read by its months, and leads to the try it was judged in',async()=>{
    const r=reader({models:[OWN,USED]});assert.deepEqual(list(await r.open()).map(([key,on])=>[key,on]),[['used',true],['try-7',false]]);
    const own=await r.press('reader-open','try-7');assert.deepEqual(names(own),['IC by month'],'no picture of what its scorecard does not hold');assert.deepEqual(figuresOf(own).map(([name])=>name),['IC','IC, last 6 months','Days scored']);
    const about=decode(words(own.split('<aside')[1].split('</aside>')[0]));for(const one of ['Method Own file','Assessed on Dec 20'])assert.ok(about.includes(one),one+' in '+about);assert.ok(!/Features|Training window/.test(about),about);
    const way=markupNodes(own).filter(n=>n.tag==='a').map(n=>new URLSearchParams(n.attrs.href.slice(1))).map(to=>[to.get('page'),to.get('goal'),to.get('card')]);assert.deepEqual(way,[['portfolio-studies','winners','try-7']]);
  });
  await check('one tested over folds names its candidates, the one its figures are of marked, and what each fold learned from and how the days after it came out',async()=>{
    const r=reader({models:[TRIED]}),markup=await r.open(),rows=name=>[...part(markup,name).matchAll(/<tr[^>]*data-key=[^>]*>([^]*?)<\/tr>/g)].map(([,row])=>row);assert.deepEqual(names(markup),['Candidates','Trainings']);
    assert.deepEqual(said(markup,'Candidates'),['2','0.030 highest IC, Candidate 2']);
    assert.deepEqual(rows('Candidates').map(row=>decode(words(row))),['Candidate 1 Coverage 100.0% \u22120.010 \u22120.02%','Candidate 2 Coverage 98.0% 0.030 +0.03%']);
    assert.deepEqual(said(markup,'Trainings')[0],'4');assert.equal(rows('Trainings').length,4);const told=decode(words(rows('Trainings')[2]));
    for(const one of ['Candidate 2 \u00b7 Fold 1','2016-08 \u2013 2019-08','2019-08 \u2013 2020-08','0.050'])assert.ok(told.includes(one),one+' in '+told);
    const about=decode(words(markup.split('<aside')[1].split('</aside>')[0]));assert.ok(about.includes('Trained again every month')&&!/Score weights|before its scores/.test(about),about);
    const alone=await reader({models:[{...TRIED,candidates:[TRIED.candidates[1]]}]}).open();assert.deepEqual(names(alone),['Trainings'],'one alone is compared with none');assert.ok(!words(part(alone,'Trainings')).includes('Candidate'));
  });
  await check('the menu leads to the models among the plugins',async()=>{
    const r=reader(),menu=markupNodes(await r.open()).filter(n=>n.attrs['data-action']==='plugin-kind');assert.deepEqual(menu.map(n=>n.attrs['data-value']),['model']);
    await r.press('plugin-kind','model');assert.deepEqual([r.p.app.page,q(r.c).get('kind')],['plugins','model']);
  });
  await check('with nothing trained it says what will stand there and the sentence to ask with; a failed read is tried again',async()=>{
    const none=words(await reader({models:[]}).open());assert.match(none,/Copy/);
    let works=false;const r=reader({fail:()=>!works}),failed=words(await r.open());assert.ok(failed.endsWith('Models unavailable Try again'),'one sentence, and no code: '+failed);works=true;assert.equal(list(await r.press('ranking-again')).length,3);
  });
  await check('while they are read the list and its reader stand in their own places',async()=>{
    const markup=reader().page();assert.equal(markup.split('reader-row is-waiting').length-1,6);assert.ok(markup.includes('class="reader-one" aria-busy="true"')&&!markup.includes('page-strip'));
  });
  await check('a finished Task brings the models again, and a language its own names',async()=>{
    const r=reader();await r.open();await r.open();assert.equal(asked(r),1);r.p.Data.tasks=()=>[{task_id:'t',lifecycle:'SUCCEEDED'}];await r.open();assert.equal(asked(r),2);
  });
});

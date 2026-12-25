// Models: whether the model in use still ranks what follows, month by month, and every model trained here. The page's own
// scripts run over three small models; how the pictures look is the browser walk's.
const {run,assert,makeContext,check,q,settle,markupNodes} = require('./workbench_route_context.cjs');
const {words,rowsOf} = require('./workbench_day.cjs');
const {missing,countIn} = require('./page_lists.cjs');

const month=(name,ic,excess,trend=null,trend_offered=null)=>({month:name,ic,excess,days:20,trend,trend_offered});
const RECORD={names:100,horizon:5,start:'2026-07-01',end:'2026-12-16',days:120,ic:0.05,ic_t:3.1,offered:{ic:0.02,ic_t:1.4},recent:0.04,before:0.06,excess:0.0021,excess_t:2.4,standing:'holds',trained:'2026-07',next:'2027-01',
  months:[month('2026-10',0.09,0.004),month('2026-11',-0.03,-0.002,0.05,0.03),month('2026-12',0.09,0.004,0.04,0.02)]};
const model=(task_id,name,more={})=>({task_id,name,method:'regularized_linear',features:12,made:'2026-12-01T10:00:00Z',start:'2020-01-02',end:'2026-07-31',serves:[],record:null,standing:null,ic:null,ic_t:null,excess:null,excess_t:null,...more});
const USED=model('used','Trend ranking',{serves:['Trend Rebound'],record:RECORD,standing:'holds',ic:0.05,ic_t:3.1,excess:0.0021,excess_t:2.4});
const WEAK=model('weak','Reversal ranking',{made:'2026-12-05T10:00:00Z',standing:'unproven',ic:0.01,ic_t:0.6}),BARE=model('bare','First try',{made:'2026-11-05T10:00:00Z'});

function reader({hash='#page=alpha',models=[USED,WEAK,BARE],fail=null}={}) {
  const reads=[],c=makeContext({hash,inspectorDom:true,body:async url=>{reads.push(url);if(url.startsWith('/api/workbench/models?')){if(fail?.())throw Error('fixture.unreadable: Not read.');return {status:'MODELS',names:20,models};}
    return url==='/api/models'?{models:[{model_id:'regularized_linear',state:'INSTALLED'},{model_id:'my_trees',state:'NOT_ACTIVE',next_requests:{}}]}:{capabilities:[{capability:'portfolio.my_rule',state:'ACTIVE',workspace:true}]};}}),p=c.probe;
  c.queueMicrotask=queueMicrotask;p.readRoute();
  const page=()=>String(p.LiveViews.page()),open=async()=>{page();await settle();return page();};
  return {c,p,page,reads,open,press:async(action,on='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);return open();},
    card:async key=>{c.setRoute('#page=alpha&card='+key);await open();await settle();page();await settle();return words(String(c.inspector.innerHTML));}};
}
const cardOf=(markup,key)=>words(markup.split(`data-part="${key}"`)[1].split('</section>')[0].replace(/^[^>]*>/,''));
const asked=r=>r.reads.filter(url=>url.startsWith('/api/workbench/models')).length;

run('workbench_models',async()=>{
  await check('it opens on the model in use: how it stands, what it says, and each figure in a card with its picture',async()=>{
    const r=reader(),markup=await r.open(),text=words(markup);assert.ok(text.startsWith('Trend ranking It works last trained 2026-07'),text);assert.ok(text.includes('Trend Rebound'),text);
    const lead=cardOf(markup,'ic');assert.match(lead,/0\.050 .*100.* t 3\.10 .*2.*3.* 0\.020 .* t 1\.40/,'over the names it ranks, then over all');
    assert.match(cardOf(markup,'trend'),/0\.040 .*0\.060/,'the last six months beside those before');assert.match(cardOf(markup,'excess'),/\+0\.21% .*t 2\.40/);
    const bars=[...markup.matchAll(/class="plot-bar ?([^"]*)"/g)].map(([,kind])=>kind);assert.deepEqual(bars,['','is-below','','is-gain','is-loss is-below','is-gain'],'the order of its scores in one colour, what it earned as gain and loss');
    assert.equal([...markup.matchAll(/class="plot-line is-(\w+)"/g)].length,2);assert.equal(asked(r),1);
  });
  await check('it holds its whole list',async()=>assert.deepEqual(missing('alpha',countIn(markupNodes(await reader().open()))),[]));
  await check('every model stands in one table, the newest first, and one with no record says so',async()=>{
    const rows=rowsOf(await reader().open(),'models');assert.deepEqual(rows.map(cells=>cells[0]),['Reversal ranking','Trend ranking','First try']);
    assert.deepEqual(rows[1].slice(1,5),['Trend Rebound','It works','0.050','3.10']);assert.deepEqual(rows[2].slice(2,5),['Not on record','\u2013','\u2013']);
  });
  await check('one that ranks every name has one figure and one line',async()=>{
    const markup=await reader({models:[{...USED,record:{...RECORD,offered:null}}]}).open();assert.equal(markup.split('class="card-led"').length-1,3);assert.equal([...markup.matchAll(/class="plot-line is-/g)].length,1);
  });
  await check('with two in use the page is of one, and a press makes it the other\'s',async()=>{
    const r=reader({models:[USED,model('second','Low volatility ranking',{serves:['Calm'],record:{...RECORD,ic:0.07},standing:'fading',ic:0.07})]});assert.ok(words(await r.open()).startsWith('Trend ranking'));
    const markup=await r.press('ranking-choose','second');assert.ok(words(markup).startsWith('Low volatility ranking Getting worse'),words(markup).slice(0,90));assert.equal(q(r.c).get('model'),'second');
  });
  await check('a model opens in the panel on what it is and each of its months; one with no record says what to ask for',async()=>{
    const text=await reader().card('used');assert.ok(text.includes('Trend ranking')&&/IC 0\.050 t 3\.10/.test(text),text);for(const part of ['2026-07','2027-01','2026-07-01 to 2026-12-16','Trend Rebound'])assert.ok(text.includes(part),part+' in '+text);
    assert.match(text,/2026-12 .*0\.090 \+0\.40% 20 2026-11 .*-?.*0\.030 .*0\.20% 20 2026-10/);
    const bare=await reader().card('bare');assert.ok(/First try/.test(bare)&&/Copy/.test(bare),bare);
  });
  await check('the menu opens the methods and the plugins, each on, off or installed',async()=>{
    const r=reader(),menu=markupNodes(await r.open()).filter(n=>n.attrs['data-action']==='card'&&n.attrs['data-value']==='kinds');assert.equal(menu.length,1);
    await r.card('kinds');await r.card('used');const text=await r.card('kinds');for(const part of ['Methods a model can be trained with','my trees Off','my rule On'])assert.ok(text.includes(part),part+' in '+text);
  });
  await check('with nothing trained it says what will stand there and the sentence to ask with; a failed read is tried again',async()=>{
    const none=words(await reader({models:[]}).open());assert.match(none,/Copy/);
    let works=false;const r=reader({fail:()=>!works});assert.match(words(await r.open()),/Try again/);works=true;assert.ok(words(await r.press('ranking-again')).startsWith('Trend ranking'));
  });
  await check('a finished Task brings the models again, and a language its own names',async()=>{
    const r=reader();await r.open();await r.open();assert.equal(asked(r),1);r.p.Data.tasks=()=>[{task_id:'t',lifecycle:'SUCCEEDED'}];await r.open();assert.equal(asked(r),2);
  });
});

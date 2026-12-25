// Data: how fresh and how whole what the workspace holds is, what a gap changes, and the companies that are not used. The
// page's own script runs over one small list; how the picture looks is the browser walk's.
const {run,assert,makeContext,check,settle,markupNodes} = require('./workbench_route_context.cjs');
const {words,rowsOf,figuresOf} = require('./workbench_day.cjs');
const {missing,countIn} = require('./page_lists.cjs');

const kind=(name,covered,through)=>({kind:name,covered,through}),company=(ticker,name,why=null,years)=>({ticker,name,why,...(years?{years}:{})});
const HELD={status:'PREPARED',since:'2016-12-15',through:'2026-12-16',closed:'2026-12-24',sessions:2514,late:6,used:2,filings:7,
  kinds:[kind('list',5,'2026-12-22T11:26:41Z'),kind('prices',2,'2026-12-16'),kind('actions',2,'2026-12-16'),kind('sectors',2,'2026-12-22T11:32:24Z'),kind('filings',1,'2026-12-22'),kind('index',null,'2026-12-16')],
  companies:[company('AAA','Alpha Works'),company('BBB','Beta Mills'),company('UBER','Uber','young',7.6),company('PLTR','Palantir','young',6.2),company('HUBB','Hubbell Incorporated','prices')]};
const AROUND={waits:0,settled:9,backfilled:true};
function reader({value=HELD,around=AROUND,hash='#page=data',fail=null}={}) {
  const reads=[],c=makeContext({hash,inspectorDom:true,body:async url=>{reads.push(url);if(fail?.())throw Error('fixture.unreadable: Not read.');return value;}}),p=c.probe;c.queueMicrotask=queueMicrotask;p.readRoute();
  const draw=()=>{p.LivePrices.read();return String(p.LivePrices.report(around));},open=async()=>{draw();await settle();return draw();};
  return {c,p,reads:()=>reads.filter(url=>url.startsWith('/api/workbench/data')).length,draw,open,press:async(action,on='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);return open();}};
}
const cardOf=(markup,key)=>words((markup.split(`data-part="${key}"`)[1]||'').split('</section>')[0].replace(/^[^>]*>/,''));

run('workbench_prices',async()=>{
  await check('its figures say how far the prices go, how many companies can be used, the years held, the issues that wait and the filings',async()=>{
    assert.deepEqual(figuresOf(await reader().open()),[['Prices to','2026-12-16','last close 12-24'],['Companies in use','2','of 5 on the list'],['History','10 years','since 2016-12-15'],['Price issues','0','9 settled'],['Filings','7','the last one 12-22']]);
    const early={...HELD,filings:0,kinds:HELD.kinds.map(x=>x.kind==='filings'?kind('filings',0,null):x)},figures=figuresOf(await reader({value:early,around:{...AROUND,waits:null,settled:0}}).open());
    assert.deepEqual(figures.slice(3),[['Price issues',''],['Filings','0','none read yet']],'an answer not in yet is not a nought');
  });
  await check('it holds its whole list',async()=>assert.deepEqual(missing('data',countIn(markupNodes(await reader().open()))),[]));
  await check('the picture has a row for each kind of data: the part of the list it covers, how many that is and the day it goes to',async()=>{
    const markup=await reader().open(),bars=[...markup.split('data-part="kinds"')[1].split('</section>')[0].matchAll(/<i class="is-(\w+)" style="width:([^"]*)"/g)].map(([,part,width])=>part+' '+width);
    assert.deepEqual(bars,['one 100.00%',...Array(3).fill(['one 40.00%','beside 60.00%']).flat(),'one 20.00%','beside 80.00%','one 100.00%'],'the index stands for no company, so nothing of it is missing');
    assert.match(cardOf(markup,'kinds'),/The list 5 names 12-22 Prices 2 names 12-16 Dividends and splits 2 names 12-16 Sectors 2 names 12-22 Filings 1 names 12-22 S&P 500 index SPY 12-16 Covered Missing$/);
  });
  await check('each gap stands beside what it changes, and with none there is no such card',async()=>{
    assert.equal(cardOf(await reader().open(),'gaps'),'What the gaps change No prices for the last 6 trading days The rebalances of those days are not worked out 3 companies are not used, 2 for less than 10 years of prices They stand in no study and are never held Companies that left the index earlier are not in the history Backtests read higher than they should');
    const whole={...HELD,late:0,companies:HELD.companies.slice(0,2)},r=reader({value:whole,around:{...AROUND,backfilled:false}}),markup=await r.open();assert.ok(!markup.includes('data-part="gaps"'));assert.equal(r.p.LivePrices.late(),0);
  });
  await check('the line that counts the companies not used opens them in the panel: each reason once, and under it its companies, the nearest to enough years first',async()=>{
    const r=reader(),markup=await r.open(),press=markupNodes(markup).filter(n=>n.attrs['data-action']==='card');assert.deepEqual(press.map(n=>n.attrs['data-value']),['out']);assert.ok(!markup.includes('data-table'),'no list stands on the page itself');
    r.c.setRoute('#page=data&card=out');await r.open();const panel=String(r.c.inspector.innerHTML);
    assert.deepEqual([...panel.matchAll(/data-table="(prices-\w+)"/g)].map(([,one])=>[one,...rowsOf(panel,one).map(cells=>cells.join(' '))]),[['prices-young','Uber UBER 7.6','Palantir PLTR 6.2'],['prices-prices','Hubbell Incorporated HUBB']]);
  });
  await check('it is read once, again when a Task ends, and a failed read is tried again',async()=>{
    const r=reader();await r.open();await r.open();assert.equal(r.reads(),1);r.p.Data.tasks=()=>[{task_id:'t',lifecycle:'SUCCEEDED'}];await r.open();assert.equal(r.reads(),2);
    let works=false;const failed=reader({fail:()=>!works});assert.match(words(await failed.open()),/Try again/);assert.equal(failed.p.LivePrices.late(),null);works=true;assert.equal(figuresOf(await failed.press('prices-again'))[1][1],'2');
  });
});

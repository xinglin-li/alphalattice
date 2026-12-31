// Data: how fresh and how whole what the workspace holds is, what a gap changes, and the companies that are not used. The
// page's own script runs over one small list; how the picture looks is the browser walk's.
const {run,assert,vm,makeContext,check,settle,markupNodes} = require('./workbench_route_context.cjs');
const {words,rowsOf,figuresOf} = require('./workbench_day.cjs');
const {missing,countIn} = require('./page_lists.cjs');

const NOW=Date.parse('2026-12-24T12:00:00Z');
const kind=(name,covered,through)=>({kind:name,covered,through}),company=(ticker,name,why=null,years)=>({ticker,name,why,...(years?{years}:{})});
const HELD={status:'PREPARED',since:'2016-12-15',through:'2026-12-16',closed:'2026-12-24',sessions:2514,late:6,missing:{closes:'2026-12-17',holdings:'2026-12-18'},used:2,filings:7,
  kinds:[kind('list',5,'2026-12-22T11:26:41Z'),kind('prices',2,'2026-12-16'),kind('actions',2,'2026-12-16'),kind('sectors',2,'2026-12-22T11:32:24Z'),kind('filings',1,'2026-12-22'),kind('index',null,'2026-12-16')],
  companies:[company('AAA','Alpha Works'),company('BBB','Beta Mills'),company('UBER','Uber','young',7.6),company('PLTR','Palantir','young',6.2),company('HUBB','Hubbell Incorporated','prices')]};
const AROUND={waits:0,settled:9,backfilled:true};
function reader({value=HELD,around=AROUND,hash='#page=data',fail=null}={}) {
  const reads=[],c=makeContext({hash,inspectorDom:true,body:async url=>{reads.push(url);if(fail?.())throw Error('fixture.unreadable: Not read.');return value;}}),p=c.probe;c.queueMicrotask=queueMicrotask;c.Date=class extends Date{constructor(...at){super(...(at.length?at:[NOW]));}static now(){return NOW;}};p.readRoute();
  const draw=()=>{p.LivePrices.read();return String(p.LivePrices.report(around));},open=async()=>{draw();await settle();return draw();};
  return {c,p,reads:()=>reads.filter(url=>url.startsWith('/api/workbench/data')).length,draw,open,press:async(action,on='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);return open();}};
}
const cardOf=(markup,key)=>words((markup.split(`data-part="${key}"`)[1]||'').split('</section>')[0].replace(/^[^>]*>/,''));

run('workbench_prices',async()=>{
  await check('its figures say how far the prices go, how many companies can be used, the years held, the issues that wait and the filings',async()=>{
    assert.deepEqual(figuresOf(await reader().open()),[['Prices through','12-16','last close 12-24'],['Usable companies','2','of 5 in the universe'],['History','10 years','since 2016-12-15'],['Price issues','0','9 price cases settled'],['Filings','7','latest 2 days ago']]);
    assert.deepEqual(figuresOf(await reader({around:{...AROUND,settled:1}}).open())[3], ['Price issues','0','1 price case settled']);
    const early={...HELD,filings:0,kinds:HELD.kinds.map(x=>x.kind==='filings'?kind('filings',0,null):x)},figures=figuresOf(await reader({value:early,around:{...AROUND,waits:null,settled:0}}).open());
    assert.deepEqual(figures.slice(3),[['Price issues',''],['Filings','0','None']],'an answer not in yet is not a nought');
  });
  await check('it holds its whole list',async()=>assert.deepEqual(missing('data',countIn(markupNodes(await reader().open()))),[]));
  await check('each kind of data has a row: how many of the list it covers and how old the last of it is, the day itself under the pointer',async()=>{
    const markup=await reader().open();assert.deepEqual(rowsOf(markup,'kinds'),[['Universe','5 / 5','2 days ago'],['Prices','2 / 5','8 days ago'],['Dividends and splits','2 / 5','8 days ago'],['Sectors','2 / 5','2 days ago'],['Filings','1 / 5','2 days ago'],['S&P 500 index','SPY','8 days ago']]);
    const ages=markupNodes(markup).filter(n=>n.tag==='time').map(n=>n.attrs['data-tip']);assert.match(ages[1],/^2026-12-2\d \d\d:\d\d$/,'an instant to the minute');assert.equal(ages[2],'2026-12-16');
  });
  await check('how long ago: by the minute, the hour and then the day, a date by the day alone, and what is over a month old by its date',()=>{
    const {c}=reader(),ago=at=>vm.runInContext('ago',c)(at),before=minutes=>new Date(NOW-minutes*60e3).toISOString();
    assert.deepEqual([before(0.5),before(1),before(59),before(60),before(23*60),before(25*60),'2026-12-24','2026-12-23','2026-11-24','2026-11-23',''].map(ago),['just now','1 minute ago','59 minutes ago','1 hour ago','23 hours ago','yesterday','today','yesterday','30 days ago','2026-11-23','']);
  });
  await check('while it is read each figure and each card stands in its place, grey, and how late the prices are is not known yet',()=>{
    const r=reader(),markup=r.draw();assert.deepEqual(figuresOf(markup).map(([name,value])=>[name,value]),['Prices through','Usable companies','History','Price issues','Filings'].map(name=>[name,'']));assert.equal(markup.split('class="card-held"').length-1,2);assert.equal(r.p.LivePrices.late(),undefined);
  });
  await check('what the person brought by sources of their own has a row a kind, with whose it is and the day it goes to, before the first prices too',async()=>{
    const own=[{source:'mine',kind:'prices',whose:'prices.csv',through:'2026-12-23'},{source:'rates',kind:'series',whose:'fred (OpenBB)',through:null}],rows=[['mine','Prices','prices.csv','yesterday'],['rates','Economic series','fred (OpenBB)','–']];
    assert.deepEqual(rowsOf(await reader({value:{...HELD,sources:own}}).open(),'sources'),rows);assert.ok(!(await reader().open()).includes('data-part="sources"'));
    const early=reader({value:{status:'NOT_PREPARED',sources:own}});assert.equal(await early.open(),'');assert.deepEqual(rowsOf(String(early.p.LivePrices.sources()),'sources'),rows);
  });
  await check('each gap stands beside what it changes, and with none there is no such card',async()=>{
    assert.equal(cardOf(await reader().open(),'gaps'),'Impact of data gaps No prices from Dec 17 Rebalances from Dec 18 pending 3 companies excluded, 2 with under 10 years of prices Not used in research or holdings Past index members are not in the history Backtest returns are overstated');
    const whole={...HELD,late:0,missing:null,companies:HELD.companies.slice(0,2)},r=reader({value:whole,around:{...AROUND,backfilled:false}}),markup=await r.open();assert.ok(!markup.includes('data-part="gaps"'));assert.equal(r.p.LivePrices.late(),0);
  });
  await check('the line that counts the companies not used opens them in the panel: each reason once, and under it its companies, the nearest to enough years first',async()=>{
    const r=reader(),markup=await r.open(),press=markupNodes(markup).filter(n=>n.attrs['data-action']==='card');assert.deepEqual(press.map(n=>n.attrs['data-value']),['out']);assert.deepEqual([...markup.matchAll(/data-table="([\w-]+)"/g)].map(([,one])=>one),['kinds'],'no list of companies stands on the page itself');
    r.c.setRoute('#page=data&card=out');await r.open();const panel=String(r.c.inspector.innerHTML);
    assert.deepEqual([...panel.matchAll(/data-table="(prices-\w+)"/g)].map(([,one])=>[one,...rowsOf(panel,one).map(cells=>cells.join(' '))]),[['prices-young','Uber UBER 7.6','Palantir PLTR 6.2'],['prices-prices','Hubbell Incorporated HUBB']]);
  });
  await check('while the first prices come one card says how many companies have theirs, how the last month went for them, and the ten that rose most in a year',()=>{
    const row=(symbol,month,year)=>({listing_id:'l-'+symbol,symbol,name:symbol+' Corp',last_close:12.345,return_1m:month,return_12m:year}),listings=[row('AAA',-0.02,0.5),row('BBB',0.1,2.25),{...row('NEW',0.3,null)},...Array.from({length:10},(_,i)=>row('C'+i,0,0.01*i))];
    const {p}=reader(),shown=market=>String(p.LivePrices.loaded({status:'PREVIEW',market})),markup=shown({loaded:236,candidates:518,listings,breadth:{listings_with_a_month:236,share_up_1m:0.612,median_return_1m:0.013}});
    assert.ok(cardOf(markup,'loaded').startsWith('Downloaded 236 of 518 companies 61% rose over the past month, median +1.3%'),cardOf(markup,'loaded'));assert.match(markup,/aria-valuenow="236" aria-valuemin="0" aria-valuemax="518"/);
    const rows=rowsOf(markup,'loaded');assert.deepEqual([rows.length,...rows.slice(0,2)],[10,['BBB Corp BBB','12.35','+10.0%','+225.0%'],['AAA Corp AAA','12.35','\u22122.0%','+50.0%']],'one without a year of prices is not among them');
    assert.ok(!shown({loaded:0,candidates:518,listings:[],breadth:null}).includes('data-table'));assert.deepEqual([null,{status:'PREVIEW',market:null},{status:'PREVIEW_UNAVAILABLE'}].map(one=>String(p.LivePrices.loaded(one))),['','',''],'nothing to show is no card');
  });
  await check('it is read once, again when a Task ends, and a failed read is tried again',async()=>{
    const r=reader();await r.open();await r.open();assert.equal(r.reads(),1);r.p.Data.tasks=()=>[{task_id:'t',lifecycle:'SUCCEEDED'}];await r.open();assert.equal(r.reads(),2);
    let works=false;const failed=reader({fail:()=>!works});assert.equal(words(await failed.open()),'Data coverage unavailable Try again','one sentence, and no code');assert.equal(failed.p.LivePrices.late(),null);works=true;assert.equal(figuresOf(await failed.press('prices-again'))[1][1],'2');
  });
});

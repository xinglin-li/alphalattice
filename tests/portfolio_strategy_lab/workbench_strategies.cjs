// Strategies: one card a strategy, the figures it names closed and pressed, and the span its picture covers. The page's
// own scripts run over two small strategies; layout, motion and touch are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass} = require('./workbench_route_context.cjs');
const {over} = require('./sheet_words.cjs');

const LINE=[['2024-04-02',0,0],['2025-06-02',0.2,0.1],['2026-12-22',0.7,0.4]].map(([date,ours,index])=>({date,ours,index}));
const figure=(name,value,meaning)=>({name,value,meaning});
const THREE=[figure('Annual','22.3%','A year'),figure('Excess','+7.5%','Over the index'),figure('Max drawdown','−25%','The largest fall')];
const strategy=(key,name,standing,forward,spans)=>({key,name,state:forward?'in_use':'saved',standing,forward,figures:THREE,
  opened:[...THREE.slice(0,2),figure('Sharpe','0.97','x'),THREE[2],figure('Volatility','24%','x'),figure('Daily turnover','15%','x')],
  tags:['momentum + reversal','121 stocks','equal weight','1/3 a day'],basis:['Backtest 2024 to 2026','after costs','survivorship bias'],spans});
const RUNS=strategy('task-1','Trend Rebound','in use',true,[{name:'1Y',line:LINE.slice(1)},{name:'All',line:LINE}]),SAVED=strategy('task-2','Study of Dec 9','saved',false,[{name:'All',line:LINE}]);
const VALUE={status:'STRATEGIES',names:['Strategy','S&P 500'],strategies:[RUNS,SAVED]};
const words=markup=>String(markup).replace(/<template[^]*?<\/template>/g,' ').replace(/<[^>]*>/g,' ').replace(/&#39;/g,"'").replace(/&amp;/g,'&').replace(/\s+/g,' ').trim();

function reader({hash='#page=strategies',value=VALUE,fail=null}={}) {
  const reads=[],c=makeContext({hash,body:async url=>{if(!url.startsWith('/api/workbench/strategies?'))return {};reads.push(url);if(fail?.())throw Error('fixture.unreadable: Not read.');return value;}}),p=c.probe;
  p.readRoute();
  const page=()=>String(p.LiveViews.page()),cards=()=>markupNodes(page()).filter(n=>hasClass(n,'page-card')).map(n=>[n.attrs['data-card'],n.tag==='button'?'closed':'open']);
  return {c,p,page,cards,reads,word:key=>vm.runInContext('t',c)('workbench.page.strategies_'+key),open:async()=>{page();await settle();return page();},press:async(action,on='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);await settle();page();await settle();return page();}};
}

run('workbench_strategies',async()=>{
  await check('one card a strategy, each with its line, three figures and whether it runs',async()=>{
    const r=reader(),markup=await r.open(),text=words(markup);
    assert.deepEqual(r.cards(),[['task-1','closed'],['task-2','closed']]);
    for(const one of [RUNS,SAVED])assert.ok(text.includes([one.name,one.standing,...one.figures.flatMap(f=>[f.name,f.value])].join(' ')),text);
    assert.ok(!/Sharpe|momentum|Backtest|Holdings/.test(text),'the rest waits for the press: '+text);
    assert.equal((markup.match(/class="plot-index"/g)||[]).length,2,'each beside the index');
    assert.deepEqual(r.reads,['/api/workbench/strategies?language=en'],'one read for the page');
  });
  await check('pressed, a card grows where it stands and says the six figures, the rules and what they are of',async()=>{
    const r=reader();await r.open();const markup=await r.press('card','task-1'),text=words(markup);
    assert.deepEqual(r.cards(),[['task-1','open'],['task-2','closed']]);assert.equal(q(r.c).get('card'),'task-1','the address keeps it');
    for(const part of ['Annual 22.3% Excess +7.5% Sharpe 0.97 Max drawdown −25% Volatility 24% Daily turnover 15%','momentum + reversal 121 stocks equal weight 1/3 a day Backtest 2024 to 2026 after costs survivorship bias'])assert.ok(text.includes(part),part+' in '+text);
    assert.equal((markup.match(/data-tip="Over the index"/g)||[]).length,2,'what a term means is on its hover');
    assert.ok(/href="[^"]*page=portfolio[^"]*book=task-1[^"]*"/.test(markup),'its holdings are one press away');
    await r.press('card','task-1');assert.deepEqual(r.cards().map(([,state])=>state),['closed','closed']);
    assert.ok(!/ui-segments/.test(await r.press('card','task-2')),'one span asks for no choice');
  });
  await check('the picture covers the span that is pressed, the whole backtest first',async()=>{
    const r=reader({hash:'#page=strategies&card=task-1'}),on=markup=>markupNodes(markup).filter(n=>n.attrs['data-action']==='strategy-span').map(n=>[n.attrs['data-value'],n.attrs['aria-pressed']]);
    const whole=await r.open();assert.deepEqual(on(whole),[['1Y','false'],['All','true']]);assert.ok(words(whole).includes('2024-04'),'a long line is dated by its months');
    const year=await r.press('strategy-span','1Y');assert.deepEqual(on(year),[['1Y','true'],['All','false']]);assert.ok(!words(year).includes('2024-04'));
  });
  await check('no strategy, one not read and one being read each say so',async()=>{
    assert.ok(words(await reader({value:{...VALUE,strategies:[]}}).open()).includes('No strategy yet'));
    const waiting=reader();assert.ok(words(waiting.page()).includes('Reading the strategies'));await settle();
    let failing=true;const r=reader({fail:()=>failing});assert.ok(words(await r.open()).includes(r.word('not_read')));
    failing=false;assert.ok(words(await r.press('strategies-again')).includes('Trend Rebound'));
  });
  await check('a strategy without a line keeps its figures and draws nothing',async()=>{
    const bare={...SAVED,spans:[],basis:[]},r=reader({value:{...VALUE,strategies:[bare]}});
    assert.ok(!(await r.open()).includes('plot-ours'));assert.ok(!(await r.press('card','task-2')).includes('<figure'));
  });
  await check('the board and a pressed card stay inside their limits',async()=>{
    const r=reader();assert.deepEqual(over(await r.open(),'strategies','en'),[]);assert.deepEqual(over(await r.press('card','task-1'),'strategies','en'),[]);
  });
});

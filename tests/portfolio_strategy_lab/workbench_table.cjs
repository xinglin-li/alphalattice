// The one table and the panel a row opens in: the order and its missing values, the words looked for, the pages of a long
// table, the rows ticked, the columns put away, and the arrows to the row above and below. Layout is the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,ancestors,hasClass} = require('./workbench_route_context.cjs');

const words=markup=>String(markup).replace(/<svg[^]*?<\/svg>/g,' ').replace(/<[^>]*>/g,' ').replace(/\s+/g,' ').trim();
const TRIES=[['Reversal',1.1],['Momentum',2.9],['Low volatility',null],['Quality',-0.4]].map(([name,t])=>({name,t}));

function table({rows=TRIES,...more}={}) {
  const c=makeContext(),p=c.probe,html=(x)=>vm.runInContext('html',c)`${x}`;
  const spec={label:'Tries',rows,key:row=>row.name,open:true,order:['t'],unit:'tries',find:{word:'Look for a try',of:row=>row.name},
    columns:[{key:'name',word:'Name',say:row=>row.name,by:row=>row.name},{key:'t',word:'t value',say:row=>row.t===null?'':html(String(row.t)),by:row=>row.t,width:'number',sum:'must pass 2.9'}],...more};
  const draw=()=>String(p.DataTable.render('tries',spec)),nodes=()=>markupNodes(draw());
  return {c,p,draw,nodes,keys:()=>nodes().filter(n=>n.tag==='tr'&&n.attrs['data-key']).map(n=>n.attrs['data-key']),press:(action,value)=>p.PRODUCT_ACTIONS[action](value),
    look:said=>p.DataTable.look('tries',said),tick:(key,on=true)=>p.DataTable.tick('tries',key,on)};
}

run('workbench_table',async()=>{
  await check('rows stand in the column\'s order, and one without the value stands last either way',async()=>{
    const r=table();
    assert.deepEqual(r.keys(),['Momentum','Reversal','Quality','Low volatility'],'the largest first');
    r.press('table-sort','tries:t');assert.deepEqual(r.keys(),['Quality','Reversal','Momentum','Low volatility'],'turned');
    r.press('table-sort','tries:name');assert.deepEqual(r.keys(),['Low volatility','Momentum','Quality','Reversal'],'words begin at their first letter');
    assert.deepEqual(r.nodes().filter(n=>n.attrs['aria-sort']).map(n=>[n.attrs.class,n.attrs['aria-sort']]),[['is-name','ascending']],'the column it stands by says so');
  });
  await check('a value that is missing is a dash with its word, never empty and never 0',async()=>{
    const r=table(),none=r.nodes().filter(n=>hasClass(n,'table-none'));
    assert.equal(none.length,1);assert.ok(none[0].attrs['aria-label']);assert.ok(words(r.draw()).includes('Low volatility \u2013'));
  });
  await check('the words looked for keep the rows that have them, and the count says how many of how many',async()=>{
    const r=table();r.look('it');assert.deepEqual(r.keys(),['Quality','Low volatility']);assert.ok(words(r.draw()).includes('2 of 4 tries'));
    r.look('value');assert.deepEqual(r.keys(),[]);assert.ok(words(r.draw()).includes('No match'));assert.ok(words(r.draw()).includes('0 of 4 tries'));
  });
  await check('a table past fifty rows turns its pages',async()=>{
    const r=table({rows:Array.from({length:120},(_,i)=>({name:'Try '+i,t:120-i}))}),turns=()=>r.nodes().filter(n=>n.attrs['data-action']==='table-page').map(n=>n.attrs['data-value']);
    assert.equal(r.keys().length,50);assert.ok(words(r.draw()).includes('Page 1 of 3'));assert.deepEqual(turns(),['tries:-1','tries:1']);
    r.press('table-page','tries:2');assert.deepEqual(r.keys().slice(0,1),['Try 100']);assert.equal(r.keys().length,20);
    assert.equal(table().nodes().filter(n=>n.attrs['data-action']==='table-page').length,0,'fifty or fewer have no page to turn');
  });
  await check('two rows ticked offer the comparison of both, and a row that is gone is ticked no more',async()=>{
    const r=table({compare:'compare-tries'}),way=()=>r.nodes().filter(n=>n.attrs['data-action']==='compare-tries').map(n=>n.attrs['data-value']);
    const choosing=()=>r.nodes().some(n=>n.tag==='table'&&hasClass(n,'is-choosing'));
    r.draw();assert.ok(!choosing());r.tick('Momentum');assert.deepEqual(way(),[]);assert.ok(choosing(),'once one is ticked every row offers its box');r.tick('Quality');assert.deepEqual(way(),['Momentum,Quality']);
    r.p.DataTable.render('tries',{label:'Tries',rows:TRIES.slice(0,2),key:row=>row.name,columns:[{key:'name',word:'Name',say:row=>row.name}],compare:'compare-tries'});
    assert.deepEqual([...r.p.DataTable.ticked('tries')],['Momentum']);
  });
  await check('a column put away stays away on the next visit, and the name never goes',async()=>{
    const r=table({columns:[{key:'name',word:'Name',say:row=>row.name},{key:'t',word:'t value',say:row=>row.t},{key:'n',word:'Days',say:()=>'743'}]});
    r.draw();r.press('table-column','tries:t');const heads=()=>r.nodes().filter(n=>n.tag==='th').length;
    assert.equal(heads(),2);assert.deepEqual([...vm.runInContext("readPreference('table.tries').shut",r.c)],['t']);
    assert.deepEqual(r.nodes().filter(n=>n.attrs['data-action']==='table-column').map(n=>[n.attrs['data-value'],n.attrs['aria-checked']]),[['tries:t','false'],['tries:n','true']]);
  });
  await check('while its rows are read it holds their place in grey, and names nothing',async()=>{
    const r=table({rows:null}),waits=r.nodes().filter(n=>hasClass(n,'is-waiting'));
    assert.equal(waits.length,8);assert.ok(r.nodes().some(n=>n.tag==='table'&&n.attrs['aria-busy']==='true'));assert.ok(!words(r.draw()).includes('0'));
  });
  await check('a row opens in the panel by the address; the arrows go to the row above and below, and nothing past the ends',async()=>{
    const c=makeContext({inspectorDom:true,hash:'#page=overview&card=Momentum'}),p=c.probe,read=[];c.queueMicrotask=queueMicrotask;c.patchMain=()=>{};
    p.DataTable.render('tries',{label:'Tries',rows:TRIES,key:row=>row.name,order:['t'],open:true,columns:[{key:'name',word:'Name',say:row=>row.name},{key:'t',word:'t',say:row=>row.t,by:row=>row.t}]});
    const follow=()=>p.Panel.follow({tables:['tries'],read:key=>{read.push(key);const row=TRIES.find(x=>x.name===key);return row?{name:key,measures:[['t',String(row.t)]],body:'What it came to'}:null;}});
    follow();await settle();
    assert.equal(p.Window.inspectorMode(),'thing');assert.ok(words(c.inspector.innerHTML).includes('Momentum t 2.9'),words(c.inspector.innerHTML));assert.ok(words(c.inspector.innerHTML).includes('What it came to'));
    p.Panel.step('1');assert.equal(q(c).get('card'),'Reversal');follow();await settle();assert.ok(words(c.inspector.innerHTML).includes('Reversal t 1.1'));
    p.Panel.step('-1');p.Panel.step('-1');assert.equal(q(c).get('card'),'Momentum','the first row has none above it');
    const press=(key,target={closest:()=>null})=>p.Panel.keys({key,target,preventDefault(){}});
    assert.ok(press('ArrowRight'));assert.equal(q(c).get('card'),'Reversal','the right arrow key goes to the row below');assert.ok(press('ArrowLeft'));assert.equal(q(c).get('card'),'Momentum','and the left one to the row above');
    assert.ok(!press('ArrowRight',{closest:()=>({})}),'a field that is typed in keeps its keys');assert.ok(!press('ArrowDown'));
    const first=TRIES.find(x=>x.name==='Momentum'),was=first.t;first.t=3.1;follow();await settle();assert.ok(words(c.inspector.innerHTML).includes('Momentum t 3.1'),'drawn again with its page, its head too');first.t=was;
    c.setRoute('#page=overview');follow();await settle();assert.equal(p.Window.inspectorMode(),null,'an address without a card closes it');assert.ok(!press('ArrowRight'));
  });
});

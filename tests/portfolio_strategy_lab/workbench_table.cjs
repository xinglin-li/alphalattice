// The one table and the panel a row opens in: the order and its missing values, the words looked for, the pages of a long
// table, the rows ticked, the columns put away, and the arrows to the row above and below. Layout is the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,ancestors,hasClass} = require('./workbench_route_context.cjs');
const sheet=require('node:fs').readFileSync(require('node:path').join(__dirname,'../../src/alphalattice/interface/local_application/assets/workbench-source/css/13-board.css'),'utf8');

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
    assert.deepEqual(r.nodes().filter(n=>n.tag==='col').map(n=>hasClass(n,'is-sorted')),[true,false],'and is tinted down its whole height');
  });
  await check('a kind is one chip wherever it is said: a mark of its own among those of its sort, its word, and a ground that is no state\'s colour',async()=>{
    const {p}=table();
    for(const [sort,{words:_,...kinds}] of Object.entries(p.Board.KINDS)) {
      const chips=Object.keys(kinds).map(key=>String(p.Board.kind(sort,key)));
      assert.equal(new Set(chips.map(chip=>/<svg[^]*<\/svg>/.exec(chip)[0])).size,chips.length,sort+': no two have one mark');
      for(const [i,chip] of chips.entries()) { const ground=/class="kind is-(\w+)"/.exec(chip)[1];assert.ok(sheet.includes(`.kind.is-${ground} {`),ground);assert.match(words(chip),/^[A-Z][a-z]/,Object.keys(kinds)[i]+' has its word'); }
    }
  });
  await check('a value that is missing is a dash with its word, never empty and never 0',async()=>{
    const r=table(),none=r.nodes().filter(n=>hasClass(n,'table-none'));
    assert.equal(none.length,1);assert.ok(none[0].attrs['aria-label']);assert.ok(words(r.draw()).includes('Low volatility \u2013'));
  });
  await check('the words looked for keep the rows that have them, and the count says how many of how many',async()=>{
    const r=table();r.look('it');assert.deepEqual(r.keys(),['Quality','Low volatility']);assert.ok(words(r.draw()).includes('2 of 4 tries'));
    r.look('value');assert.deepEqual(r.keys(),[]);assert.ok(words(r.draw()).includes('No results'));assert.ok(words(r.draw()).includes('0 of 4 tries'));
  });
  await check('a table past fifty rows turns its pages',async()=>{
    const r=table({rows:Array.from({length:120},(_,i)=>({name:'Try '+i,t:120-i}))}),turns=()=>r.nodes().filter(n=>n.attrs['data-action']==='table-page').map(n=>n.attrs['data-value']);
    assert.equal(r.keys().length,50);assert.ok(words(r.draw()).includes('Page 1 of 3'));assert.deepEqual(turns(),['tries:-1','tries:1']);
    r.press('table-page','tries:2');assert.deepEqual(r.keys().slice(0,1),['Try 100']);assert.equal(r.keys().length,20);
    assert.equal(table().nodes().filter(n=>n.attrs['data-action']==='table-page').length,0,'fifty or fewer have no page to turn');
  });
  await check('one menu says for its columns and for its order what is chosen now; a column may start put away, and its choices have a line back',async()=>{
    const r=table({columns:[{key:'name',word:'Research',say:row=>row.name,by:row=>row.name},{key:'t',word:'t value',say:row=>row.t,by:row=>row.t},{key:'n',word:'Days',say:()=>'743'},{key:'at',word:'When',off:true,say:()=>'today'}]});
    const heads=()=>words(r.draw().split('<thead>')[1].split('</thead>')[0]),lines=()=>words(r.draw().split('data-menu-part="">')[1].split('</div>')[0]);
    assert.equal(heads(),'Research t value Days');assert.equal(lines(),'Columns 2 / 3 Sort t value');assert.equal(r.nodes().filter(n=>hasClass(n,'is-back')).length,2,'a line back over each');
    r.press('table-column','tries:at');assert.equal(heads(),'Research t value Days When');r.press('table-sort','tries:name');assert.equal(lines(),'Columns All Sort Research');
    assert.ok(!table({columns:[{key:'name',word:'Research',say:row=>row.name}]}).draw().includes('table-menu'),'with nothing to choose there is no menu');
  });
  await check('two rows ticked offer the comparison of both, and a row that is gone is ticked no more',async()=>{
    const r=table({compare:'compare-tries'}),way=()=>r.nodes().filter(n=>n.attrs['data-action']==='compare-tries').map(n=>n.attrs['data-value']);
    const kept=()=>r.nodes().filter(n=>n.tag==='tr'&&hasClass(n,'is-ticked')).map(n=>n.attrs['data-key']);
    r.draw();assert.deepEqual(kept(),[]);r.tick('Momentum');assert.deepEqual(way(),[]);assert.deepEqual(kept(),['Momentum'],'its box alone stays, the others wait for the pointer');r.tick('Quality');assert.deepEqual(way(),['Momentum,Quality']);
    r.p.DataTable.render('tries',{label:'Tries',rows:TRIES.slice(0,2),key:row=>row.name,columns:[{key:'name',word:'Name',say:row=>row.name}],compare:'compare-tries'});
    assert.deepEqual([...r.p.DataTable.ticked('tries')],['Momentum']);
  });
  await check('a box stands in the place of the row\'s dot and in its colour; while one is ticked the line over the table holds what can be done with those alone',async()=>{
    const r=table({compare:'compare-tries',ink:row=>row.name==='Momentum'?'red':'grey',lead:'All'}),marks=()=>r.nodes().filter(n=>hasClass(n,'table-mark')),line=()=>words(r.draw().split('class="table-controls">')[1].split('<div class="table-body">')[0]);
    assert.deepEqual(marks().map(n=>n.attrs.style),['--dot-ink:red','--dot-ink:grey','--dot-ink:grey','--dot-ink:grey']);assert.ok(r.nodes().filter(n=>n.attrs['data-table-tick']).every(n=>hasClass(n.parent,'table-mark')));assert.ok(line().startsWith('All Look for a try'));
    r.tick('Momentum');assert.equal(line(),'Compare (1) Select one more to compare');r.tick('Quality');assert.equal(line(),'Compare (2)');r.press('table-untick','tries');assert.ok(line().startsWith('All'));assert.equal(r.p.DataTable.ticked('tries').size,0);
  });
  await check('a row under the pointer shows its small card under it, over it where the window ends, never on it and with nothing to press; a table without one has none',async()=>{
    const r=table({peek:row=>'About '+row.name}),{Inspect,DataTable}=r.p,rows=markup=>(markup.match(/<tr data-key="[^"]*" data-peek/g)||[]).length;
    assert.deepEqual([rows(r.draw()),rows(table().draw())],[4,0]);assert.deepEqual(['Quality','gone'].map(key=>String(DataTable.peek('tries',key))),['About Quality','']);
    const marks=new Set(),card={hidden:true,innerHTML:'',style:{},offsetHeight:120,classList:{add:x=>marks.add(x),remove:x=>marks.delete(x),contains:x=>marks.has(x),toggle:(x,on)=>on?marks.add(x):marks.delete(x)}},page=r.c.document,find=page.querySelector;r.c.getComputedStyle=()=>({zoom:1});page.querySelector=s=>s==='#objectPeek'?card:find(s);
    const box=(left,right,top)=>({getBoundingClientRect:()=>({left,right,top,bottom:top+34,width:right-left,height:34})}),row=top=>({...box(40,900,top),tagName:'TR',dataset:{key:'Quality'},isConnected:true,matches:s=>/\btr\b/.test(s),closest:s=>s==='[data-table]'?{dataset:{table:'tries'}}:null,querySelector:()=>box(40,240,top)});
    for(const [top,stands] of [[300,340],[940,814]]) {
      assert.equal(Inspect.hoverCard(row(top)),true);assert.deepEqual([card.hidden,card.innerHTML,card.style.left,card.style.width,card.style.top],[false,'About Quality','240px','412px',stands+'px'],String(top));assert.ok(marks.has('is-row'));
    }
    r.c.setRoute('#page=portfolio-studies&card=try-1');assert.equal(Inspect.hoverCard(row(300)),false,'nor while one is open beside the list');
  });
  await check('a column of words that a narrow table has no room for stands there under the name, and one put away does not',async()=>{
    const r=table({columns:[{key:'name',word:'Name',say:row=>row.name},{key:'why',word:'Why',say:row=>row.t===null?'':'came to '+row.t,least:'under'}]}),under=()=>r.nodes().filter(n=>hasClass(n,'table-under')&&hasClass(n,'is-narrow')).length;
    const row=/<tr data-key="Momentum"[^]*?<\/tr>/.exec(r.draw())[0];assert.deepEqual([...row.matchAll(/<td class="([^"]*)"/g)].map(([,kind])=>kind),['is-name','is-text is-least-2']);
    assert.equal(words(row.split('</td>')[0]),'Momentum came to 2.9');assert.equal(under(),3,'a row without the words has no line for them');
    r.press('table-column','tries:why');assert.equal(under(),0);
    const early=table({columns:[{key:'name',word:'Name',say:row=>row.name},{key:'t',word:'t value',say:row=>row.t,under:row=>row.t===null?'':'of '+row.t}]}),one=/<tr data-key="Momentum"[^]*?<\/tr>/.exec(early.draw())[0];
    assert.ok(/2\.9<\/span><span class="table-under is-narrow is-early">of 2\.9<\/span><\/td>/.test(one),'and what stands beside a figure is small under it, in its own cell: '+one);
  });
  await check('a column put away stays away on the next visit, and the name never goes',async()=>{
    const r=table({columns:[{key:'name',word:'Name',say:row=>row.name},{key:'t',word:'t value',say:row=>row.t},{key:'n',word:'Days',say:()=>'743'}]});
    r.draw();r.press('table-column','tries:t');const heads=()=>r.nodes().filter(n=>n.tag==='th').length;
    assert.equal(heads(),2);assert.deepEqual([...vm.runInContext("readPreference('table.tries').shut",r.c)],['t']);
    assert.deepEqual(r.nodes().filter(n=>n.attrs['data-action']==='table-column').map(n=>[n.attrs['data-value'],n.attrs['aria-checked']]),[['tries:t','false'],['tries:n','true']]);
  });
  await check('while its rows are read it holds their place in grey, and names nothing',async()=>{
    const r=table({rows:null}),waits=r.nodes().filter(n=>hasClass(n,'is-waiting'));
    assert.equal(waits.length,8);assert.ok(!r.nodes().some(n=>hasClass(n,'is-sorted')));
    const cells=table({rows:null,compare:'compare-tries'}).nodes(),row=cells.find(n=>hasClass(n,'is-waiting'));assert.equal(cells.filter(n=>n.tag==='td'&&n.parent===row).length,cells.filter(n=>n.tag==='col').length,'and every column stands where it will');assert.ok(r.nodes().some(n=>n.tag==='table'&&n.attrs['aria-busy']==='true'));assert.ok(!words(r.draw()).includes('0'));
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
    assert.ok(press('ArrowDown'));assert.equal(q(c).get('card'),'Reversal','the down key goes to the row below');assert.ok(press('ArrowUp'));assert.equal(q(c).get('card'),'Momentum','and the up key to the row above');
    assert.ok(!press('ArrowDown',{closest:()=>({})}),'a field, a menu and a slider keep their keys');assert.ok(!press('ArrowRight'),'left and right are a chart\'s');
    const first=TRIES.find(x=>x.name==='Momentum'),was=first.t;first.t=3.1;follow();await settle();assert.ok(words(c.inspector.innerHTML).includes('Momentum t 3.1'),'drawn again with its page, its head too');first.t=was;
    c.setRoute('#page=overview');follow();await settle();assert.equal(p.Window.inspectorMode(),null,'an address without a card closes it');assert.ok(!press('ArrowDown'));
  });
  const opened=(thing)=>{
    const c=makeContext({inspectorDom:true,hash:'#page=overview&card=one'}),p=c.probe,html=vm.runInContext('html',c);c.queueMicrotask=queueMicrotask;
    const draw=c.patchMain=()=>p.Panel.follow({list:['one','two'],read:key=>thing(p,key,html)});draw();
    return {c,p,draw,at:()=>String(c.inspector.innerHTML),nodes:()=>markupNodes(String(c.inspector.innerHTML)),
      within:(cls,end)=>String(c.inspector.innerHTML).split(cls)[1]?.split(end)[0]||''};
  };
  await check('its head says what kind it is, its name and its state; the figures stand under it, each word over its figure',async()=>{
    const r=opened(p=>({kind:'Reduced',name:'United Rentals',state:'Watch',tools:'Copy',measures:[['Weight','0.98%','','0.49 less'],['A year','+22.7%','gain']],body:'x'}));await settle();
    assert.equal(words(r.within('class="detail-head-row"','<dl').replace(/^[^>]*>/,'')),'Reduced United Rentals Watch Copy');
    const strip=markupNodes(r.at().slice(r.at().indexOf('<dl class="panel-measures"')).split('</dl>')[0]+'</dl>');
    assert.deepEqual(strip.filter(n=>['dt','dd'].includes(n.tag)).map(n=>n.tag),['dt','dd','dt','dd']);
    assert.equal(words(r.within('class="panel-measures"','</dl>').replace(/^[^>]*>/,'')),'Weight 0.98% 0.49 less A year +22.7%');assert.ok(strip.some(n=>hasClass(n,'gain')));
  });
  await check('what it is stands in a column at the right of what it did, and a thing without such facts has the whole width',async()=>{
    const facts=[{title:'The holding',rows:[['Since','12-10'],['Industry','Technology']]},{title:'None',rows:[]}];
    const r=opened((p,key)=>({name:key,body:'What it did',...(key==='one'?{aside:facts}:{})}));await settle();
    const about=r.nodes().filter(n=>hasClass(n,'panel-about'));assert.equal(about.length,1);
    assert.equal(words(r.within('class="panel-main"','<aside').replace(/^[^>]*>/,'')),'What it did');
    assert.equal(words(r.within('class="panel-about"','</aside>').replace(/^[^>]*>/,'')),'The holding Since 12-10 Industry Technology','a group with no row is not named');
    r.p.Panel.step('1');r.draw();await settle();assert.ok(!r.at().includes('panel-about')&&words(r.at()).includes('What it did'));
    const page=String(r.p.Panel.beside('On a page',facts));assert.ok(page.indexOf('On a page')<page.indexOf('panel-about')&&page.includes('Industry'),'and a page has the same two columns');
  });
  await check('a column too narrow for its figures or for the word over them takes the wider one\'s room, the others are measured again then, and the name gives what the table lacks',()=>{
    const c=makeContext(),{DataTable}=c.probe,ROOM=16;
    // a table of a fixed width: a column has its own width or its sheet's, those without either share the rest, and what is left over is shared by all
    const fitted=(wide,all)=>{ const cols=all.map(()=>({style:{width:''}})),own=i=>cols[i].style.width==='auto'?null:parseFloat(cols[i].style.width)||all[i].base,sum=()=>all.reduce((n,_,i)=>n+(own(i)||0),0),free=()=>all.filter((_,i)=>own(i)===null).length;
      const width=i=>own(i)===null?Math.max(0,wide-sum())/free():free()||sum()>wide?own(i):own(i)*wide/sum(),cell=i=>({cellIndex:i,get offsetWidth(){return width(i);}});
      const figures=all.flatMap((x,i)=>x.figure?[{closest:()=>cell(i),words:x.figure,getBoundingClientRect:()=>({width:width(i)-ROOM})}]:[]),words=all.flatMap((x,i)=>x.word?[{offsetWidth:x.word,closest:()=>cell(i),parentElement:{get clientWidth(){return width(i)-ROOM;}}}]:[]);
      const table={classList:{remove(){}},rows:[],parentElement:{clientWidth:wide},get offsetWidth(){return free()?wide:Math.max(wide,sum());},querySelectorAll:what=>what==='col'?cols:what.startsWith('td')?figures:words};
      c.document.createRange=()=>{let held;return {selectNodeContents(one){held=one;},getBoundingClientRect:()=>({width:held.words})};};
      c.document.querySelectorAll=what=>what==='table.is-sheet'?[table]:[];DataTable.fit();return all.map((_,i)=>Math.round(width(i))); };
    const date=112,count=52;
    assert.deepEqual(fitted(300,[{base:date},{base:count,word:26},{base:count,word:26}]),[156,72,72],'what fits is left as the sheet has it');
    const [name,few,more]=fitted(300,[{base:date},{base:count,figure:50,word:28},{base:count,figure:20,word:90}]);assert.ok(more>=90+ROOM-1&&few>=50+ROOM-1&&name>=date-1,'one that fitted while there was room to share is given its own once there is less: '+[name,few,more].join());
    const tight=fitted(260,[{base:date},{base:count,figure:60,word:28},{base:count,figure:20,word:90}]);assert.ok(tight[1]>=60+ROOM-1&&tight[2]>=90+ROOM&&tight[0]<date,'and the table stays in its card: '+tight.join());assert.equal(Math.round(tight.reduce((a,b)=>a+b)),260);
  });
  await check('a card has one head on a page and in the drawer: its mark, its name and how many it holds, and nothing in it folds; one that holds nothing is its head and a 0',async()=>{
    const p=makeContext().probe,face=(markup,tag)=>String(markup).split(`<header class="card-head"><${tag}>`)[1].split('</header>')[0].replace(`</${tag}>`,'');
    const part=p.Panel.section('Came to','Figures',{ic:'rise',n:3,tools:'All'}),card=p.Board.card('came',{name:'Came to',ic:'rise',n:3,tools:'All'},'Figures');
    assert.equal(face(part,'h3'),face(card,'h2'),'the same but for the depth of its heading');assert.ok(face(card,'h2').startsWith('<svg'));
    const all=[part,p.Panel.section('Filings','')].join('');assert.equal(words(all),'Came to 3 All Figures Filings 0');assert.ok(!all.includes('aria-expanded'));
    assert.ok(!String(p.Panel.own(()=>p.Panel.section('Came to','Figures',{ic:'rise'}))).includes('<svg'),'a part of a page of its own has no mark');
  });
});

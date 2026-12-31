// What the agents learned and what the person asked of every research: the sentence of numbers, the list with the lesson that is
// read beside it, the state chosen, the next page, and the press that takes a request back. The page's own scripts run over a small
// shelf; layout and colour are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,decode}=require('./workbench_route_context.cjs');
const {words}=require('./workbench_day.cjs');
const {missing,countIn}=require('./page_lists.cjs');

const DAY='2026-12-24T18:34:00+00:00',work=(id,title)=>({id,kind:'research',title,strategy:null,session:null,finished_at:DAY});
const CALM=work('w-calm','Calm names'),LATER=work('w-later','Calm again');
const lesson=(id,said,state,more={})=>({id,said,state,borne_out:0,same:1,about:[],work:CALM,at:DAY,...more});
const PAYS=lesson('l-pays','Calm pays, before costs.','verified',{borne_out:1,same:2,about:[{kind:'instrument',name:'TPL'},{kind:'factor',name:'value.momentum_12_1'}]});
const FEW=lesson('l-few','Two years are few.','unverified',{at:null,work:null}),DIP=lesson('l-dip','Buy every dip.','broken');
const HISTORY={'l-pays':{found:[{found:'fails',work:LATER,at:DAY,why:'Not after costs.',lesson:null},{found:'same',work:LATER,at:DAY,why:'Read again.',lesson:'Calm names pay.'}],by:{host:'claude-code',model:null},handed:[{work:LATER,at:DAY}]}};
HISTORY['l-few']={found:[{found:'apart',work:LATER,at:DAY,why:'Another span.',lesson:null},{found:'same',work:LATER,at:DAY,why:'So it is.',lesson:null}],by:null,handed:[]};
const opened=x=>x&&{...x,...(HISTORY[x.id]||{found:[],by:{host:'claude-code',model:null},handed:[]})};
const ASKS=[{id:'d-short',said:'Never short.',said_at:DAY,handed:2},{id:'d-ten',said:'Hold ten names.',said_at:DAY,handed:0}];

/* The Host over this shelf, at a place in its log: what it was asked, and what it was told to take back. A read that `holds` names
 * waits until it is let go. */
function reader({hash='#page=experience',lang='en',all=[PAYS,FEW,DIP],asks=ASKS,after=null,worked=null,fail=false,refuses=null}={}) {
  const reads=[],posts=[],told=[],log={at:9,all,holds:null,go:[]};let standing=[...asks];
  const c=makeContext({hash,lang,inspectorDom:true,body:async url=>{if(!url.startsWith('/api/workbench/lessons'))return {};
    reads.push(url);if(fail)throw Error('fixture.unreadable: Not read.');
    const asked=Object.fromEntries(new URLSearchParams(url.split('?')[1]||'')),state=asked.state,{all,at}=log,n=key=>all.filter(x=>x.state===key).length;
    if(log.holds?.(asked))await new Promise(go=>log.go.push(go));
    const shown=all.filter(x=>state==='all'||(state?x.state===state:x.state!=='broken')),rows=asked.from?[lesson('l-next','The next page.','unverified')]:shown;
    return {status:'LEARNED',at:Number(asked.at||at),counts:{lessons:all.length,verified:n('verified'),unverified:n('unverified'),broken:n('broken'),works:all.length?1:0,handed:all.length?1:0},rows:asked.works?[]:rows,after:asked.from?null:asked.works?worked:after,
      opened:opened(asked.lesson?all.find(x=>x.id===asked.lesson):rows[0])||null,works:asked.works&&asked.from?[LATER,null]:{taught:[CALM],handed:[LATER]}[asked.works]||[],directions:asked.at||asked.from?null:standing};}}),p=c.probe;c.queueMicrotask=queueMicrotask;
  p.Data.post=async(_path,asked)=>{posts.push(JSON.parse(JSON.stringify(asked)));if(refuses)throw refuses;standing=standing.filter(x=>x.id!==asked.direction_id);return {status:'TAKEN_BACK'};};
  p.readRoute();vm.runInContext(`I18N.set('${lang==='zh'?'zh-CN':'en'}')`,c);c.told=told;c.dialogs=[];
  vm.runInContext('notify=(message)=>{told.push(message);};openDialog=(...all)=>{dialogs.push(all.map(String));};closeDialog=()=>{dialogs.length=0;}',c);
  const page=()=>String(p.LiveViews.page()),open=async()=>{for(let i=0;i<4;i++){page();await settle();}return page();};
  return {c,p,reads,posts,told,open,log,dialogs:c.dialogs,at:()=>Object.fromEntries(q(c)),press:async(action,on='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);return open();}};
}
const rows=markup=>[...markup.matchAll(/class="reader-row is-whole"[^>]*>([^]*?)<\/button>/g)].map(([,row])=>decode(words(row)));
const read=markup=>decode(words(markup.split('class="reader-one"')[1]||'')),sum=markup=>decode(words((markup.split('class="learned-sum">')[1]||'').split('</p>')[0].replaceAll('\u2060','')));
const ways=markup=>markupNodes(markup).filter(n=>n.attrs.href).map(n=>new URLSearchParams(n.attrs.href.slice(1))).map(at=>`${at.get('page')} ${at.get('card')}`);

run('workbench_learned',async()=>{
  await check('one sentence says how much was learned from how much, and the first lesson is read beside the list by one read',async()=>{
    const r=reader(),markup=await r.open();
    assert.equal(sum(markup),'1 study left 3 lessons, 1 supported since; 1 later study was given them.');
    const [first,second]=rows(markup);assert.equal(rows(markup).length,2,'the refuted one waits behind its state');
    assert.match(first,/^Calm pays, before costs\. Supported TPL .+ Calm names \u00b7 .*2 works say the same$/);assert.match(second,/^Two years are few\. To be verified Not in this workspace\u2019s log \u00b7 Undated$/);
    assert.match(read(markup),/1 later finding supports it, 1 later finding refutes it/);assert.match(read(markup),/Does not hold Calm again .*Not after costs\..*Same conclusion Calm again .*Calm names pay\./);
    assert.match(read(markup),/not whether it used this lesson/);assert.ok(ways(markup).includes('requests w-later')&&ways(markup).includes('requests w-calm'));
    assert.deepEqual(r.reads,['/api/workbench/lessons']);assert.deepEqual(missing('experience',countIn(markupNodes(markup))),[]);
    assert.match(read(markup),/Written by Claude Code/);
    assert.doesNotMatch(words(markup),/momentum_12_1|w-calm|l-pays|EXTERNAL_AUTOMATION/);
  });
  await check('a lesson that an agent records or weighs while the page is open is read at once',async()=>{
    const r=reader();await r.open();assert.equal(r.reads.length,1);
    vm.runInContext("LiveActivity.retained=()=>[{items:[{ordinal:7,payload:{operation:'EXPERIENCE_WEIGH'}}]}]",r.c);
    await r.open();assert.equal(r.reads.length,2);
  });
  await check('the list and what is read beside it change together, when all of the new place in the log is there',async()=>{
    const r=reader({hash:'#page=experience&card=l-few'}),before=await r.open();assert.match(read(before),/^.*Two years are few\. To be verified/);
    assert.ok(r.reads.includes('/api/workbench/lessons?lesson=l-few&at=9'),'it is asked for at the place of the list');
    Object.assign(r.log,{at:12,all:[PAYS,{...FEW,state:'broken'},DIP],holds:asked=>asked.at==='12'});
    vm.runInContext("LiveActivity.retained=()=>[{items:[{ordinal:7,payload:{operation:'EXPERIENCE_WEIGH'}}]}]",r.c);
    const during=await r.open();assert.ok(r.reads.includes('/api/workbench/lessons?lesson=l-few&at=12'));
    assert.equal(sum(during),sum(before));assert.match(read(during),/^.*Two years are few\. To be verified/);assert.match(rows(during)[1],/To be verified/);
    r.log.go.forEach(go=>go());const after=await r.open();
    assert.match(read(after),/^.*Two years are few\. Refuted/);assert.match(rows(after)[0],/^Two years are few\. Refuted/);
  });
  await check('each number opens all it counts: every lesson, and the works a page at a time',async()=>{
    const r=reader({worked:'9:w-calm'}),markup=await r.open();
    assert.deepEqual(markupNodes(markup).filter(n=>n.attrs['data-action']==='learned-side').map(n=>n.attrs['data-value']).slice(0,2),['all','verified'],'the numbers of the sentence');
    assert.equal(rows(await r.press('learned-side','all')).length,3);
    const behind=reader({worked:'9:w-calm'}),beside=async()=>{vm.runInContext('Window.closeInspector(false)',behind.c);await settle();behind.c.setRoute('#page=experience&part=taught');await behind.open();return String(behind.c.inspector.innerHTML);};
    await behind.open();await behind.press('panel-part','taught');const part=await beside();
    assert.match(words(part),/Studies that left a lesson.*Calm names/);assert.match(part,/data-action="learned-more" data-value="works"/);
    await behind.press('learned-more','works');assert.ok(behind.reads.includes('/api/workbench/lessons?works=taught&from=9%3Aw-calm'));
    const whole=await beside();assert.match(words(whole),/Studies that left a lesson.*Calm names.*Calm again.*Not in this workspace/);assert.doesNotMatch(whole,/data-value="works"/);
  });
  await check('a state chosen shows its own, and an address finds a refuted lesson by itself',async()=>{
    const r=reader();await r.open();const refuted=await r.press('learned-side','broken');
    assert.deepEqual(rows(refuted).map(x=>x.split('.')[0]),['Buy every dip']);assert.ok(r.reads.includes('/api/workbench/lessons?state=broken'));
    const undone=read(await reader({hash:'#page=experience&card=l-few'}).open());assert.match(undone,/Not yet examined by a later study .*Judged a different lesson .*Same conclusion/,'a join undone supports nothing');assert.doesNotMatch(undone,/later finding supports/);
    const direct=await reader({hash:'#page=experience&card=l-dip'}).open();assert.match(read(direct),/^.*Buy every dip\. Refuted/);
    assert.deepEqual(markupNodes(direct).filter(n=>n.attrs['data-action']==='learned-side'&&n.attrs['aria-pressed']==='true').map(n=>n.attrs['data-value']),['broken'],'and its own state is the one chosen');
  });
  await check('the next page goes on where the first one ended',async()=>{
    const r=reader({after:'9:l-few'}),first=await r.open();assert.match(first,/data-action="learned-more"/);
    const more=await r.press('learned-more');assert.equal(rows(more).length,3);assert.match(rows(more)[2],/^The next page\./);
    assert.ok(r.reads.includes('/api/workbench/lessons?from=9%3Al-few'));assert.doesNotMatch(more,/data-action="learned-more"/);
  });
  await check('what the person asked stands in their words, and one is taken back after they confirm it',async()=>{
    const r=reader({hash:'#page=experience&kind=directions'}),markup=await r.open();
    assert.match(words(markup),/Never short\. Since .+ \u00b7 Given to 2 studies Withdraw Hold ten names\. Since .+ \u00b7 Not yet given to a study Withdraw/);
    await r.press('direction-back','d-short');assert.equal(r.posts.length,0,'nothing goes before the confirmation');assert.match(words(r.dialogs[0].join(' ')),/Withdraw this direction\? .*Never short\./);
    const after=await r.press('direction-back-commit','d-short');
    assert.deepEqual(r.posts,[{operation:'DIRECTION_TAKE_BACK',direction_id:'d-short',direction_said:'Withdrawn in the Workbench.'}]);
    assert.doesNotMatch(words(after),/Never short/);assert.deepEqual([r.told.length,r.dialogs.length],[1,0]);
  });
  await check('with nothing learned the page says what makes a lesson, with no number and no list; one that cannot be read says so',async()=>{
    const none=await reader({all:[],asks:[]}).open();assert.match(words(none),/No lessons yet.*records what it learned/);
    assert.equal(sum(none),'');assert.doesNotMatch(none,/reader-list|tab-count/);
    assert.match(words(await reader({fail:true}).open()),/Lessons unavailable/);
    assert.match(words(await reader({lang:'zh',all:[],asks:[],hash:'#page=experience&kind=directions'}).open()),/\u6682\u65e0\u957f\u671f\u8981\u6c42/);
  });
});

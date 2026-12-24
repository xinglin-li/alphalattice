// Today: our result beside the S&P 500, one picture and three things to press, and the list each press brings. The page's
// own scripts run over one small day; layout, motion and touch are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass} = require('./workbench_route_context.cjs');
const {over} = require('./sheet_words.cjs');

const LINE=[['2026-12-14',0,0],['2026-12-15',0.01,-0.004],['2026-12-16',0.012,0.002]].map(([date,ours,index])=>({date,ours,index}));
const row=(ticker,name,weight,line)=>({ticker,name,weight,...(line===undefined?{}:{line})}),many=(n,name)=>Array.from({length:n},(_,i)=>row(name+i,name+' '+i,'0.57%'));
const listed=(...lists)=>({count:lists.reduce((n,one)=>n+one.rows.length,0),lists});
const DAY={status:'TODAY',date:'2026-12-23',latest:true,newer:null,selector:{update_task_id:'update-23'},reviewed:{publication:'review-23'},waits:'',
  result:{day:'2026-12-16',ours:'+0.2%',index:'\u22120.6%',total:['+1.2%','+0.2%'],names:['Portfolio','S&P 500'],line:LINE},
  cards:{changes:listed({title:'Bought',rows:many(6,'New')},{title:'Sold',rows:[row('MPC','Marathon Petroleum','1.08%')]}),
    watch:listed({title:'',rows:[row('ACN','Accenture','0.86%','A probe'),row('MU','MU','0.57%','A patent case')]}),
    holdings:listed({title:'',rows:many(12,'Held')})}};

/* Today at one address: what the Host answers for the day, and what waits on the person. */
function reader({hash='#page=overview',value=DAY,decisions=[],goal=null,fail=null}={}) {
  const c=makeContext({hash,realData:true,body:async url=>{
    if(url.startsWith('/api/workbench/today?')){if(fail?.())throw Error('fixture.unreadable: Not read.');return typeof value==='function'?value(new URLSearchParams(url.split('?')[1])):value;}
    return {};}}),p=c.probe;
  c.queueMicrotask=queueMicrotask;p.readRoute();
  const page=()=>String(p.LiveViews.page()),nodes=()=>markupNodes(page());
  return {c,p,page,nodes,word:(key,slots)=>words(vm.runInContext('t',c)('workbench.page.today_'+key,slots)),ready:async()=>{if(!p.Data.ready)await p.Data.connect();p.Data.decisions=()=>decisions;if(goal)p.Data.currentGoal=()=>goal;},open:async function(){await this.ready();page();await settle();return page();},press:async(action,on='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);await settle();page();await settle();return page();},
    pressed:()=>nodes().filter(n=>hasClass(n,'page-press')).map(n=>[n.attrs['data-value'],n.attrs['aria-pressed']])};
}
const words=markup=>String(markup).replace(/<template[^]*?<\/template>/g,' ').replace(/<[^>]*>/g,' ').replace(/&#39;/g,"'").replace(/&amp;/g,'&').replace(/\s+/g,' ').trim();

run('workbench_today',async()=>{
  await check('an agent\'s question stands above the day with its choices, and is not counted in what one press holds',async()=>{
    const question={kind:'PERSON_QUESTION',decision_id:'q-1',question_code:'network.workspace_access',detail:'May it use the network?',detail_zh:'\u53ef\u4ee5\u8054\u7f51\u5417\uff1f',waits_on:'PERSON',next_requests:{approve:{},decline:{}}};
    const r=reader({decisions:[question]}),text=words(await r.open());
    assert.ok(text.includes(question.detail)&&text.startsWith(question.detail+' '+['yes','no'].map(one=>words(vm.runInContext('t',r.c)('person_answer.button.'+one))).join(' ')+' +0.2%'),'the question, its answers, then the figures: '+text);
    assert.deepEqual(r.nodes().filter(n=>n.attrs['data-action']==='question-answer').map(n=>n.attrs['data-value']),['q-1:approve','q-1:decline'],'its choices are pressed where it stands');
    assert.ok(!r.pressed().some(([value])=>value==='needs'),'nothing else waits, so no press says that something does');
  });
  await check('the day is asked while the workspace is still being read, and once',async()=>{
    let asked=0;const r=reader({value:()=>(asked++,DAY)});
    assert.equal(r.p.Data.workspaceStatus,'loading');r.page();await settle();
    assert.equal(asked,1,'the first draw asks for the day');
    assert.ok(words(await r.open()).startsWith('+0.2%'),'the workspace read, the day already stands');assert.equal(asked,1,'and is not asked again');
  });
  await check('a day opens on two figures, one picture and three things to press, each with its count',async()=>{
    const r=reader(),markup=await r.open(),text=words(markup);
    assert.ok(text.startsWith('+0.2% S&P 500 \u22120.6% Changes 7 To watch 2 Holdings 12'),'the last day\'s result, the index\'s, then what can be pressed: '+text);
    assert.deepEqual(r.nodes().filter(n=>n.attrs['data-tip']===r.word('measured')).length,2,'either figure says, under the pointer, how both are measured');
    assert.ok(/<b class="num gain"[^>]*>\+0\.2%/.test(markup),'green is for money');
    assert.equal((markup.match(/<figure/g)||[]).length,1,'one picture');
    assert.ok(/class="plot-ours"/.test(markup)&&/class="plot-index"/.test(markup)&&!markup.includes('<figcaption'),'its two lines are named above it, once');
    assert.deepEqual([...markup.matchAll(/class="plot-total num"[^>]*>([^<]*)/g)].map(m=>m[1]),['+1.2%','+0.2%'],'what both came to stands where their lines end');
    assert.deepEqual(r.pressed(),[['changes','false'],['watch','false'],['holdings','false']]);
    assert.ok(!/<input|<textarea|contenteditable/.test(markup),'no box to speak into');
  });
  await check('a press brings its list in the picture\'s place, and pressed again the picture is back',async()=>{
    const r=reader(),opening=await r.open();
    for(const [key,first] of [['changes','Bought New 0'],['watch','Accenture ACN A probe 0.86%'],['holdings','Held 0']]){
      const card=await r.press('card',key);
      assert.ok(words(card).includes(first)&&!card.includes('<figure')&&card.indexOf('page-presses')<card.indexOf('page-card')&&words(card).startsWith(words(opening).slice(0,40)),key+' stands where the picture stood, below the presses, which never move: '+words(card));
      assert.deepEqual(r.pressed().filter(([,on])=>on==='true'),[[key,'true']]);
      assert.equal(await r.press('card',key),opening.replace(' is-drawn',''),'the day as it was, its picture not drawn again');
    }
    assert.equal(q(r.c).get('card'),null);
  });
  await check('a list shows its largest, and the rest on one press',async()=>{
    const r=reader(),rows=markup=>markupNodes(markup).filter(n=>hasClass(n,'page-row')).length;await r.open();
    assert.equal(rows(await r.press('card','holdings')),10);assert.equal(rows(await r.press('today-all','holdings2026-12-23')),12);
    const changes=await r.press('card','changes');assert.equal(rows(changes),7);assert.ok(!words(changes).includes('All 7'),'six bought and the one sold are all of it');
    assert.ok(!words(await r.press('card','watch')).includes('All 2'),'a list that is whole asks nothing');
  });
  await check('a company to watch opens its own card in the review',async()=>{
    const r=reader();await r.open();const to=markupNodes(await r.press('card','watch')).find(n=>n.tag==='a'&&hasClass(n,'page-row')),at=new URLSearchParams(to.attrs.href.replace(/&amp;/g,'&').slice(1));
    assert.deepEqual(['page','card','review_publication'].map(key=>at.get(key)),['evidence','ACN','review-23']);
  });
  await check('an address keeps its list, and one the day does not hold opens on the day',async()=>{
    assert.ok(words(await reader({hash:'#page=overview&card=holdings'}).open()).includes('Held 0'));
    for(const hash of ['#page=overview&card=gone','#page=overview&card=watch'])
      assert.ok((await reader({hash,value:{...DAY,cards:{...DAY.cards,watch:null}}}).open()).includes('<figure'),hash);
  });
  await check('before the first day settles, it says when the first result comes and draws nothing',async()=>{
    const r=reader({value:{...DAY,result:null,waits:'First result after the Dec 24 close',cards:{...DAY.cards,watch:null}}}),markup=await r.open();
    assert.ok(!markup.includes('<figure')&&words(markup).startsWith('First result after the Dec 24 close Changes 7'));
    assert.deepEqual(r.pressed().map(([key])=>key),['changes','holdings'],'and no review, no companies to watch');
  });
  await check('a day beside this one is one press away',async()=>{
    const later=reader({value:{...DAY,newer:{date:'2026-12-24',review:'REVIEW_UNFINISHED'}}}),markup=await later.open();
    assert.ok(words(markup).includes(later.word('newer',{date:'Dec 24'}))&&/href="[^"]*date=2026-12-24/.test(markup));
    const early=reader({hash:'#page=overview&date=2026-12-21',value:{...DAY,date:'2026-12-21',latest:false}});assert.ok(words(await early.open()).includes(early.word('older')));
  });
  await check('what waits on the person is one more press, and its card lists it',async()=>{
    const decisions=[{kind:'PLAN_PREVIEW',study_kind:'factor.screening-development',plan_hash:'person-plan'}],r=reader({decisions});
    await r.open();
    assert.deepEqual(r.pressed().map(([key])=>key),['changes','watch','holdings','needs']);
    assert.ok(words(r.page()).includes(r.word('press_needs')+' 1'));
    assert.ok((await r.press('card','needs')).includes('data-key="person-plan"'));
    const none=reader({decisions,value:{status:'NO_BOOK',date:null}});await none.open();
    assert.deepEqual(none.pressed().map(([key])=>key),['needs'],'with no day yet as well');
    const begun=reader({value:{status:'NO_BOOK',date:null},goal:{state:'OPEN',goal_id:'first',question:'Positions for a day, reviewed.'}});assert.equal(words(await begun.open()),begun.word('no_day'),'a start under way: that, and not a word of its goal');
  });
  await check('no day, a day not read and a day being read each say so',async()=>{
    const shut=reader({value:{status:'NO_BOOK',date:'2026-12-12'}});assert.ok(words(await shut.open()).includes(shut.word('no_book',{date:'Dec 12'})+' '+shut.word('latest')));
    const waiting=reader();await waiting.ready();assert.ok(words(waiting.page()).includes("Reading the day's positions"));await settle();
    let failing=true;const r=reader({fail:()=>failing}),text=words(await r.open());
    assert.ok(text.includes("The day's positions were not read")&&text.includes('Try again'),text);
    failing=false;await r.press('today-again');assert.ok(words(r.page()).startsWith('+0.2%'));
  });
  await check('the head says the day and nothing else of the page',async()=>{
    const markup=await reader().open(),part=name=>markup.match(new RegExp('<template class="page-'+name+'">([^]*?)</template>'))?.[1]||'';
    assert.equal(part('day'),'Wed, Dec 16','the day of the figures');
    assert.deepEqual(['menu','actions','state','info'].map(part),['','','',''],'no menu, no verb, no state');
  });
  await check('the arrow keys read the picture day by day, and stop at its ends',async()=>{
    const r=reader();await r.open();
    const read={hidden:true,dataset:{},innerHTML:''},plot={dataset:{plot:'day:2026-12-23'},style:{setProperty(){}},querySelector:()=>read};
    const key=name=>r.p.Cards.keys({key:name,target:{closest:()=>plot}});
    assert.ok(key('ArrowLeft'));assert.ok(words(read.innerHTML).startsWith('Dec 16 Portfolio +1.20% S&P 500 +0.20%'),words(read.innerHTML));
    key('ArrowLeft');key('ArrowLeft');key('ArrowLeft');assert.ok(words(read.innerHTML).startsWith('Dec 14'));
    assert.equal(r.p.Cards.keys({key:'ArrowLeft',target:{closest:()=>null}}),false,'elsewhere the arrows are not the picture\'s');
  });
  await check('a day and each of its lists stay inside their limits',async()=>{
    const r=reader();assert.deepEqual(over(await r.open(),'overview','en'),[]);
    for(const key of ['changes','watch','holdings'])assert.deepEqual(over(await r.press('card',key),'overview','en'),[],key);
    assert.match(over('<p>'+'word '.repeat(26)+'</p>','overview','en')[0],/^overview says 26 of 25/,'a page that says more is named');
    assert.deepEqual(over('<p>'+'字'.repeat(40)+'</p><b class="page-name">Accenture</b><div class="page-card" data-card="x">'+'字'.repeat(80)+'</div>','overview','zh'),[],'a name is not counted, and a card by its own limit');
  });
});

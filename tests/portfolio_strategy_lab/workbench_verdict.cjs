// Risk notices: what the page says of one published review, how each company opens, where each control leads, and when it is
// read again. The page's own scripts run over one small review; layout and touch are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass,decode} = require('./workbench_route_context.cjs');
const {words,rowsOf,figuresOf} = require('./workbench_day.cjs');
const {missing,countIn} = require('./page_lists.cjs');

const BOOK={update_task_id:'book-late',update_publication_hash:'positions-late',position_basis:'CONDITIONAL_ESTIMATE'},EARLY={...BOOK,update_task_id:'book-early',update_publication_hash:'positions-early'};
const entry=(book,date,review=null,at='')=>({words:'Balanced package',raw:{entry_id:(review||'update')+':'+book.update_task_id+at,kind:review?'CRO_REVIEW':'CONTINUOUS_UPDATE',final_delivery:true,book,positions_session:date,strategy_package_id:'PACKAGE',...(review?{review_publication_hash:review,recorded_at:at}:{})}});
const HISTORY=[entry(BOOK,'2026-12-21','review-late','2026-12-21T21:00:00Z'),entry(BOOK,'2026-12-21','review-first','2026-12-21T20:00:00Z'),entry(EARLY,'2026-12-14')];
const LEGAL='LEGAL_REGULATORY',DEBT='LIQUIDITY_GOING_CONCERN',TAX='The IRS may prevail. The claim is large.\nA second paragraph.';
const holding=(ticker,name,share,level,more={})=>({ticker,name,entity:ticker,share:share.toFixed(2)+'%',weight:share,level,topic:null,reached:['quiet','missed'].includes(level)?level:'read',partly:false,missing:0,found:[],...more});
const found=(topic,words,passages=[],eases=false)=>({topic,words,passages,eases});
const passage=(id,text)=>({id,text}),filing=(form,filed,passages=[],unread=null)=>({form,filed,address:'https://www.sec.gov/'+form,passages,unread});
const part=(name,count,share)=>({...name,count,share}),level=(level,count,share)=>part({level},count,share),topic=(topic,count,share)=>part({topic},count,share);
const REVIEW={status:'REVIEW',selector:BOOK,publication:'review-late',date:'2026-12-21',window:30,says:'Passed, with limits',entry_passed:true,said:'Two holdings need a look.',
  times:{published:'2026-12-21T21:00:00Z',as_of:'2026-12-21T20:30:00Z',expires:'2026-12-22T13:00:00Z'},
  levels:[level('watch',2,'6.00%'),level('minor',1,'3.00%'),level('calm',1,'2.50%'),level('quiet',1,'1.50%'),level('missed',1,'1.00%')],whole:{count:3,share:'9.00%'},partly:{count:1,share:'2.50%'},topics:[topic(LEGAL,2,'7.00%'),topic(DEBT,1,'2.00%')],
  holdings:[holding('AAA','Alpha Works',4,'watch',{topic:LEGAL,found:[found(LEGAL,'The tax claim',['TAX']),found(DEBT,'Notes were issued',['NOTES']),found(null,'The factory reopened',[],true)]}),holding('FFF','Zeta Oil',2,'watch',{topic:DEBT}),
    holding('BBB','Beta Mills',3,'minor',{topic:LEGAL,found:[found(LEGAL,'A small suit',['SUIT'])]}),holding('CCC','Gamma Foods',2.5,'calm',{partly:true,missing:3}),holding('DDD','Delta Rail',1.5,'quiet'),holding('EEE','Epsilon Bank',1,'missed')],
  companies:[{tickers:['AAA','AAB'],line:'The IRS may prevail',against:3,said:[['ALPHA','OBJECT','AAA'],['CRO','CHALLENGE','AAA'],['PM','RESERVE','AAA'],['RISK','OBJECT','AAB']].map(([member,position,on])=>({member,position,on:[on]})),form:'10-K',filed:'2026-12-01'},{tickers:['FFF'],line:'Its debt rose',against:0,said:[],form:'10-Q',filed:'2026-12-08'}],
  risks:[{serious:true,tickers:['AAA'],title:'The IRS may prevail',why:'The IRS may prevail It is a large holding.',next:'Read the next filing.',passages:['TAX'],marks:{TAX:[[0,19]]}},{serious:false,tickers:['BBB'],title:'A small suit',why:'',next:'',passages:['SUIT'],marks:{}}],
  filings:{AAA:[filing('10-K','2026-12-01',[passage('TAX',TAX),passage('NOTES','Notes were issued.')])],BBB:[filing('8-K','2026-12-03',[passage('SUIT','A suit was filed.')])],CCC:[filing('10-Q','2026-12-05')],EEE:[filing('10-K','2026-12-10',[],'size')],FFF:[]},turns:{}};
const say=(id,member,kind,more)=>({id,member,kind,at:'2026-12-21T20:0'+id+':00Z',under:null,seconds:null,position:null,outcome:null,words:'',whole:'Said '+id,marks:{},...more});
const SEATED={...REVIEW,selector:EARLY,publication:'review-early',date:'2026-12-14',turns:{AAA:[say('1','ALPHA','STANCE',{position:'OBJECT',words:'Its score is low.',whole:'Its score is low. The rest of this message speaks of other companies.'}),
  say('2','CRO','CHALLENGE',{under:'1',seconds:40,whole:'The IRS may prevail, the filing says.',marks:{TAX:[[0,19]]}}),say('3','PM','REPLY',{under:'2',seconds:180}),say('4','CRO','RULING',{outcome:'ADOPT'})]}};

/* One reader at one address: its answers, the reads it made, and what its panel shows. */
function reader({hash='#page=evidence',answer=()=>REVIEW,history=HISTORY}={}) {
  const c=makeContext({hash,historyRows:history,inspectorDom:true,body:endpoint=>{assert.ok(endpoint.startsWith('/api/workbench/review?'),'the page reads one value: '+endpoint);return answer(new URLSearchParams(endpoint.split('?')[1]));}}),p=c.probe;
  c.queueMicrotask=queueMicrotask;p.readRoute();
  const page=()=>String(p.LiveViews.page()),nodes=()=>markupNodes(page()),read=async()=>{page();await settle();return page();};
  return {c,p,page,nodes,open:read,press:async(action,value='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(value);return read();},
    card:async(ticker,part='')=>{c.setRoute('#'+new URLSearchParams({page:'evidence',card:ticker,...(part?{part}:{})}));await read();return String(c.inspector.innerHTML);},
    reads:()=>c.records.requests.filter(r=>r.startsWith('/api/workbench/review?')).map(r=>new URLSearchParams(r.split('?')[1])),rows:markup=>rowsOf(markup||page(),'review')};
}
const text=markup=>decode(words(markup));
const kinds=markup=>markupNodes(markup).filter(n=>n.attrs['data-action']==='verdict-topic'&&hasClass(n,'bar-row')).map(n=>[n.attrs['data-value'],n.attrs['aria-pressed']]);
const bars=markup=>[...markup.split('data-part="topics"')[1].split('</section>')[0].matchAll(/<i class="is-([a-z]+)" style="width:([^"]*)"/g)].map(([,kind,width])=>kind+' '+width);

run('workbench_verdict',async()=>{
  await check('it opens on what the review came to, how the book stands by weight, and the companies to watch',async()=>{
    const r=reader(),markup=await r.open();assert.match(text(markup),/^Passed, with limits Reviewed .* 3 read in full, 9\.00% of the book 1 read in part, 2\.50% Entry has passed/,'how much of the book was read says how far it goes');
    assert.deepEqual(figuresOf(markup),[['To watch','2','6.00% of the book'],['Minor','1','3.00% of the book'],['Nothing found','1','2.50% of the book'],['No new filing','1','1.50% of the book'],['Not covered','1','1.00% of the book']]);
    assert.deepEqual(r.rows(markup),[['Alpha Works AAA','Legal','The IRS may prevail','2','4.00%','10-K 12-01'],['Zeta Oil FFF','Liquidity','Its debt rose','\u2013','2.00%','10-Q 12-08']],'the heaviest first');
    const calm=reader({answer:()=>({...REVIEW,companies:[],topics:[],holdings:REVIEW.holdings.slice(3)})}),none=await calm.open();assert.ok(!none.includes('data-part="topics"'),'no picture of nothing');assert.equal(calm.rows(none).length,3,'with nothing to watch the whole list stands');
  });
  await check('it holds its whole list',async()=>assert.deepEqual(missing('evidence',countIn(markupNodes(await reader().open()))),[]));
  await check('the picture has a row for each kind of risk, as long as its companies weigh; a press shows them alone, and again lets go',async()=>{
    const r=reader(),markup=await r.open();assert.deepEqual(kinds(markup),[[LEGAL,'false'],[DEBT,'false']]);
    assert.deepEqual(bars(markup),['watch 57.14%','beside 42.86%','watch 28.57%'],'to watch first, then the minor');
    const legal=await r.press('verdict-topic',LEGAL);assert.deepEqual(bars(legal),['watch 57.14%','beside 42.86%','rest 28.57%']);
    assert.deepEqual(r.rows(legal).map(row=>row[0]),['Alpha Works AAA','Beta Mills BBB']);assert.equal(q(r.c).get('topic'),LEGAL);
    const again=await r.press('verdict-topic',LEGAL);assert.deepEqual(kinds(again).map(([,on])=>on),['false','false']);assert.equal(r.rows(again).length,2);assert.equal(q(r.c).get('topic'),null);
  });
  await check('the choice leads to the minor and to all, a figure to its own, and an old list says it is no all-clear',async()=>{
    const r=reader();await r.open();assert.deepEqual(r.rows(await r.press('verdict-reach','minor')),[['Beta Mills BBB','Legal','A small suit','3.00%','8-K 12-03']]);
    const all=await r.press('verdict-reach','all');assert.deepEqual(r.rows(all).map(row=>row.slice(0,2)),[['Alpha Works AAA','To watch'],['Beta Mills BBB','Minor'],['Gamma Foods CCC','Nothing found'],['Zeta Oil FFF','To watch'],['Delta Rail DDD','No new filing'],['Epsilon Bank EEE','Not covered']]);
    const to=markupNodes(all).filter(n=>n.tag==='a'&&String(n.attrs.href).includes('reach=')).map(n=>new URLSearchParams(n.attrs.href.slice(1)).get('reach'));assert.deepEqual(to,['partly','watch','minor','calm','quiet','missed']);
    const quiet=await r.press('verdict-reach','quiet');assert.ok(text(quiet).endsWith('No new filing does not mean no risk.'),text(quiet));assert.deepEqual(r.rows(quiet).map(row=>row[0]),['Delta Rail DDD']);
    assert.deepEqual(r.rows(await r.press('verdict-reach','partly')).map(row=>row[0]),['Gamma Foods CCC']);assert.deepEqual(r.rows(await r.press('verdict-reach','missed'))[0].slice(0,3),['Epsilon Bank EEE','\u2013','10-K of 12-10: over the size limit, not downloaded']);
  });
  await check('what the chair wrote waits behind one press',async()=>{
    const markup=await reader().open(),fold=markup.split('class="risk-said"')[1].split('</button>')[0];
    assert.match(fold,/<p class="is-apart">Two holdings need a look\.<\/p>/);assert.ok(text(fold).endsWith('What the review says Show less'),text(fold));
  });
  await check('a company opens on its risk said once, what to watch next, the filing\'s own words with what was repeated marked, and what else was found',async()=>{
    const r=reader(),body=await r.card('AAA'),said=text(body);assert.ok(said.startsWith('Alpha Works To watch Weight 4.00% Object 2'),said);
    assert.match(said,/Risk The IRS may prevail It is a large holding\. Watch next Read the next filing\. The filing's words 10-K 2026-12-01 Open the filing The IRS may prevail \. The claim is large\. A second paragraph\./);
    assert.ok(body.includes('<p><mark>The IRS may prevail</mark>. The claim is large.</p><p class="is-apart">A second paragraph.</p>'),'a paragraph with nothing marked waits');
    assert.match(said,/Also found Liquidity Notes were issued Eases it The factory reopened$/,'what the risk rests on is not found again');
    assert.equal(markupNodes(body).find(n=>n.tag==='a').attrs.href,'https://www.sec.gov/10-K');
  });
  await check('one with nothing serious says what was read of it, and why where it was not',async()=>{
    const r=reader(),said=async ticker=>text(await r.card(ticker));
    assert.match(await said('BBB'),/Findings Legal A small suit 8-K 2026-12-03 Open the filing A suit was filed\./);assert.match(await said('CCC'),/Read, nothing found\. Filings read 10-Q 2026-12-05 Open the filing Not read 3 .*missing/);
    assert.match(await said('DDD'),/No filing in 30 days\. No new filing does not mean no risk\.$/);assert.match(await said('EEE'),/Not read 10-K of 12-10: over the size limit, not downloaded$/);
  });
  await check('where a committee read it, its record stands as a tree: each answer under what it answers, and a press opens what was said',async()=>{
    const opened=part=>reader({answer:()=>SEATED}).card('AAA',part),body=await opened(''),nodes=markupNodes(body).filter(n=>hasClass(n,'panel-node'));assert.deepEqual(nodes.map(n=>n.attrs['data-value']),['','1','2','3','4']);
    assert.deepEqual([...body.matchAll(/style="--deep:(\d)"/g)].map(([,deep])=>deep),['0','0','1','2','0']);assert.match(text(body),/Reviewer \u00b7 challenges 40 s later Manager \u00b7 replies 3 min later Reviewer \u00b7 upholds it/);
    const one=text(await opened('1'));assert.match(one,/Signal \u00b7 objects .* Its score is low\. In full Its score is low\. The rest of this message/,'what it says of this company stands first');
    const two=await opened('2');assert.match(text(two),/What it said The IRS may prevail, the filing says\. Show all Show less The filing's words 10-K/);assert.deepEqual([...two.matchAll(/<mark>([^<]*)</g)].map(([,said])=>said),['The IRS may prevail'],'what it repeats is marked in the filing');
  });
  await check('one read serves the page; a language, a new record or Try again reads once more',async()=>{
    const history=[...HISTORY],r=reader({history});await r.open();await r.open();assert.equal(r.reads().length,1);assert.deepEqual([...r.reads()[0]],[['language','en']]);
    r.c.setRoute('#page=evidence-stream');await r.open();assert.deepEqual([r.p.app.page,r.reads().length],['evidence',1],'the page it was opens this one');
    history.unshift(entry(EARLY,'2026-12-14','review-early','2026-12-22T01:00:00Z'));await r.open();assert.equal(r.reads().length,2,'a review recorded since may be the newest');
    await r.press('verdict-again');assert.equal(r.reads().length,3);
    vm.runInContext("I18N.set('zh-CN');",r.c);await r.open();assert.deepEqual([r.reads().length,r.reads().at(-1).get('language')],[4,'zh'],'its words are written by the Host, so a language is its own read');
    const named=reader({history,hash:'#page=evidence&'+new URLSearchParams({review_selector:JSON.stringify(BOOK),review_publication:'review-first'})});await named.open();
    assert.equal(named.reads()[0].get('review_publication_hash'),'review-first');assert.equal(named.reads()[0].get('update_task_id'),BOOK.update_task_id);
    history.unshift(entry(EARLY,'2026-12-14','review-again','2026-12-22T02:00:00Z'));await named.open();assert.equal(named.reads().length,1,'a review named by its publication never changes');
  });
  await check('a late answer of the review a reader left does not take the page',async()=>{
    let release;const first=new Promise(resolve=>{release=resolve;}),r=reader({answer:asked=>asked.get('update_task_id')===EARLY.update_task_id?SEATED:first.then(()=>REVIEW)});
    r.page();r.p.navigate('evidence',{review_selector:JSON.stringify(EARLY),review_publication:''});await r.open();assert.equal(r.p.LiveVerdict.context().review_publication_hash,'review-early');
    release();await settle();r.page();assert.equal(r.p.LiveVerdict.context().review_publication_hash,'review-early');
  });
  await check('the day: every saved book with each of its reviews, and the day before and after',async()=>{
    const r=reader();await r.open();
    const options=r.nodes().filter(n=>n.attrs['data-action']==='picker-choose').map(n=>JSON.parse(n.attrs['data-value']));
    assert.deepEqual(options.map(o=>[JSON.parse(o.review_selector).update_task_id,o.review_publication]),[['book-late','review-late'],['book-late','review-first'],['book-early','']]);
    const steps=()=>r.nodes().filter(n=>n.attrs['data-action']==='verdict-day');assert.equal(JSON.parse(JSON.parse(steps()[0].attrs['data-value']).review_selector).update_task_id,'book-early');assert.equal(steps()[1].attrs['data-value'],'','the newest day has none after it');
    await r.card('AAA');assert.equal(r.p.Window.inspectorMode(),'thing');
    await r.press('verdict-day',steps()[0].attrs['data-value']);assert.equal(r.p.Window.inspectorMode(),null,'a panel closes with the review it was opened from');assert.equal(JSON.parse(q(r.c).get('review_selector')).update_task_id,'book-early');assert.equal(r.reads().at(-1).get('update_task_id'),'book-early');
  });
  await check('a day with no review offers one, and a failed read says so and can be tried again',async()=>{
    const none=reader({answer:()=>({status:'NOT_REVIEWED',selector:EARLY,date:'2026-12-14'})});assert.match(text(await none.open()),/This day's holdings have no review yet Start the review/);
    await none.press('verdict-desk','again');assert.equal(q(none.c).get('desk'),'1');assert.equal(q(none.c).get('review_selector'),JSON.stringify(EARLY));
    let works=false;const broken=reader({answer:()=>{if(!works)throw Error('store closed');return REVIEW;}});assert.match(text(await broken.open()),/The review was not read.*Try again/);
    works=true;assert.match(text(await broken.press('verdict-again')),/Passed, with limits/);
    assert.match(text(await reader({history:[],answer:()=>({status:'NOT_REVIEWED',selector:null})}).open()),/No saved book yet/);
  });
  await check('the menu opens the desk on this book, and exports the publication on screen',async()=>{
    for(const [way,page,desk,publication] of [['again','evidence','1',null],['runs','evidence','1',null],['hand','handoff',null,null],['export','report',null,'review-late']]){
      const r=reader();await r.open();await r.p.PRODUCT_ACTIONS['verdict-desk'](way);
      assert.deepEqual([r.p.app.page,q(r.c).get('desk'),q(r.c).get('review_publication'),q(r.c).get('review_selector')],[page,desk,publication,JSON.stringify(BOOK)],way);assert.equal(q(r.c).get('parts'),way==='export'?'1':null,'Export opens the export page, not the day\'s report');
    }
  });
  /* The navigation as it is painted on one page, where Today last read the newest day. */
  const at=(page,book,publication='')=>`#page=${page}&review_selector=${encodeURIComponent(JSON.stringify(book))}${publication?'&review_publication='+publication:''}`;
  const swap=(r,nodes)=>{const known=r.c.document.querySelector;r.c.document.querySelector=s=>nodes[s]||known(s);return r;};
  /* Every page by every entry: an entry carries what the address on the screen names of a day, and leaves the rest to the
   * Host's own default. What Today read before never changes one. */
  const LATE='review-first',NAMED={date:'2026-12-14',forward_update:'book-early',performance:'forward'},OWN={performance:'forward',book:'strategy',date:'2026-12-14',forward_update:'book-early'};
  const entries=(address,kept)=>{const r=reader({hash:'#'+new URLSearchParams(address),answer:()=>SEATED}),side={innerHTML:'',querySelector:()=>null};
    swap(r,{'#side':side});r.p.Data.today=()=>({value:kept});r.p.Window.renderSide();
    return Object.fromEntries(markupNodes(side.innerHTML).filter(n=>n.attrs['data-entry']).map(n=>[n.attrs['data-entry'],Object.fromEntries(new URLSearchParams(n.attrs.href.split('#')[1]))]));};
  const review=(selector,publication)=>({review_selector:JSON.stringify(selector),review_publication:publication}),TRIAL={experiment_task_id:'trial',experiment_receipt_hash:'receipt',portfolio_session:'2024-08-12'};
  const waits=day=>({page:'overview',...day,open:'review'});
  const TABLE=[
    ...['report','evidence','evidence-reading','handoff'].map(page=>[page+' of a day',{page,...review(EARLY,'review-early')},NAMED,{page:'evidence',...review(EARLY,'review-early')}]),
    ['an earlier review of the newest day',{page:'report',...review(BOOK,LATE)},{date:'2026-12-21',forward_update:'book-late',performance:'forward'},{page:'evidence',...review(BOOK,LATE)}],
    ['the review of an experiment, which has no day',{page:'evidence-reading',...review(TRIAL,'review-trial')},{},{page:'evidence',...review(TRIAL,'review-trial')}],
    ['a committee\'s talk',{page:'team-committee',team:'session',committee:'book-early'},{forward_update:'book-early',performance:'forward'}],
    ['Today',{page:'overview'},{}],
    ['Today on a day',{page:'overview',date:'2026-12-14'},{date:'2026-12-14',performance:'forward'}],
    ['Today on one book\'s day',{page:'overview',...OWN},OWN],
    ['Holdings',{page:'portfolio'},{}],
    ['Holdings on one book\'s day',{page:'portfolio',...OWN},OWN],
    ['Performance on one book\'s day',{page:'performance',...OWN},OWN],
    ['Holdings of a saved book, a replay',{page:'portfolio',book:'saved'},{}],
    ['Settings, reached from a saved book',{page:'settings',book:'saved'},{}],
  ];
  const KEPT={'nothing read yet':undefined,'the same day, with a committee':{status:'TODAY',date:'2026-12-14',selector:EARLY,book_task_id:'strategy',counts:{held:5},earlier_update:'book-early',reviewed:{publication:'review-other'},committee:{native_session_id:'session',update_task_id:'book-early'}},
    'another strategy\'s book of that day':{status:'TODAY',date:'2026-12-14',selector:{...EARLY,update_task_id:'book-other',update_publication_hash:'positions-other'},book_task_id:'other',counts:{held:7},earlier_update:null,reviewed:null,committee:null}};
  await check('every page by every entry: what the address names is carried, and what Today read before is never taken for it',async()=>{
    for(const [name,address,day,to=waits(day)] of TABLE)for(const [before,kept] of Object.entries(KEPT)){
      const {overview,evidence}=entries(address,kept);assert.deepEqual({overview,evidence},{overview:{page:'overview',...day},evidence:to},name+', '+before);}
  });
  /* One day's report in its frame: what was asked of the Host, and the files it saved. */
  const report=()=>{const r=reader({hash:at('report',EARLY,'review-early')}),frames=[],asked=[],files=[],waits=[],host={hidden:true,firstElementChild:null,replaceChildren(){this.firstElementChild=null;},append(v){this.firstElementChild=v;frames.push(v);}};
    swap(r,{'#report':host,'#lane':{hidden:false}});r.c.document.createElement=()=>({setAttribute(){},addEventListener(_kind,done){this.loaded=done;},contentDocument:null});
    r.p.Data.readDocument=async src=>{asked.push(src);return {};};r.p.Data.postDocument=(_road,query)=>new Promise(done=>waits.push({query,done}));r.c.download=(_body,name)=>files.push(name);
    return {...r,frames,asked,files,waits,own:vm.runInContext('DayReport',r.c)};};
  await check('a report that did not come says so, and is asked for again only by its reader',async()=>{
    const r=report();r.own.sync();assert.equal(r.frames.length,1);await r.frames[0].loaded();await settle();
    assert.deepEqual([r.asked.length,r.frames.length],[0,1],'one press composes the day once');assert.match(text(r.page()),/The report was not read .*Read again/);
    r.own.sync();assert.equal(r.frames.length,1,'a repaint asks nothing');r.own.again();r.own.sync();assert.equal(r.frames.length,2,'Read again asks once more');
  });
  await check('a saved file carries the day it holds, whichever day its reader has gone on to',async()=>{
    for(const [what,name] of [['page','AlphaLattice-report-2026-12-14.html'],['delivery','AlphaLattice-delivery-2026-12-14.json']]){
      const r=report(),saving=r.own.exported(what);r.c.setRoute(at('report',BOOK,'review-late'));r.own.sync();
      r.waits[0].done({text:'{}',value:{html:'<!doctype html><title>Research report 2026-12-14</title><main><header>2026-12-21</header></main>'}});await saving;
      assert.deepEqual([r.waits[0].query.update_task_id,r.files],[EARLY.update_task_id,[name]]);
    }
  });
});

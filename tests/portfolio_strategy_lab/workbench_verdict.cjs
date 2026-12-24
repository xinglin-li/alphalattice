// The review's two pages: what each says of one published review, where each control leads, and when it is read
// again. The page's own scripts run over one small review; layout and touch are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,ancestors,hasClass,decode} = require('./workbench_route_context.cjs');

const BOOK={update_task_id:'book-late',update_publication_hash:'positions-late',position_basis:'CONDITIONAL_ESTIMATE'},EARLY={...BOOK,update_task_id:'book-early',update_publication_hash:'positions-early'};
const entry=(book,date,review=null,at='')=>({words:'Balanced package',raw:{entry_id:(review||'update')+':'+book.update_task_id+at,kind:review?'CRO_REVIEW':'CONTINUOUS_UPDATE',final_delivery:true,book,positions_session:date,strategy_package_id:'PACKAGE',...(review?{review_publication_hash:review,recorded_at:at}:{})}});
const HISTORY=[entry(BOOK,'2026-12-21','review-late','2026-12-21T21:00:00Z'),entry(BOOK,'2026-12-21','review-first','2026-12-21T20:00:00Z'),entry(EARLY,'2026-12-14')];
const holding=(ticker,name,share,reached,kind,findings=0,gaps={})=>({ticker,name,entity:ticker,share:share.toFixed(2)+'%',weight:share,reached,kind,findings,unread:0,missing:reached==='read'?0:null,uncounted:0,partly:false,...gaps});
const passage=(id,text)=>({id,text}),filing=(form,filed,passages=[],unread=null)=>({accession:form+filed,form,filed,address:'https://www.sec.gov/'+form,passages,unread,missing:unread?null:0});
const risk=(id,ticker,name,share,extra={})=>({id,tickers:[ticker],names:[name],share,weight:parseFloat(share)||0,stances:[],against:0,reserved:0,title:'Worry '+id,why:'Because '+id,next:'Look at '+id,serious:true,basis:'LIMITED',structure:'SINGLE_SOURCE',passages:[],...extra});
const REVIEW={status:'REVIEW',selector:BOOK,publication:'review-late',committee:null,entry_passed:false,expired:false,date:'2026-12-21',strategy:'PACKAGE',verdict:{words:'Passed, with limits',tone:'good'},said:'Two holdings need a look.',window:30,
  times:{published:'2026-12-21T21:00:00Z',as_of:'2026-12-21T20:30:00Z',expires:'2026-12-22T13:00:00Z'},
  groups:[{kind:'watch',count:1,share:'4.00%'},{kind:'read',count:2,share:'5.00%'},{kind:'quiet',count:1,share:'1.50%'},{kind:'missed',count:1,share:'1.00%'}],
  totals:[{reached:'read',count:3,share:'9.00%'},{reached:'quiet',count:1,share:'1.50%'},{reached:'missed',count:1,share:'1.00%'}],
  partly:{count:0,share:'0.00%'},
  holdings:[holding('AAA','Alpha Works',4,'read','watch',2),holding('BBB','Beta Mills',3,'read','read',1),holding('CCC','Gamma Foods',2,'read','read'),holding('DDD','Delta Rail',1.5,'quiet','quiet'),holding('EEE','Epsilon Bank',1,'missed','missed')],
  risks:[risk('ISSUE-1','AAA','Alpha Works','4.00%',{passages:['TAX']}),risk('ISSUE-2','ZZZ','Zeta Oil',''),risk('ISSUE-3','BBB','Beta Mills','3.00%',{serious:false,passages:['NOTES']})],
  filings:{AAA:[filing('10-K','2026-12-01',[passage('TAX','The tax claim may be upheld.')])],BBB:[filing('8-K','2026-12-03',[passage('NOTES','Notes were issued.')])],CCC:[filing('10-Q','2026-12-05')],EEE:[filing('10-K','2026-12-10',[],'size')]}};
const SEATED={...REVIEW,selector:EARLY,publication:'review-early',date:'2026-12-14',committee:{update_task_id:EARLY.update_task_id,native_session_id:'session',open:false},
  risks:[risk('ISSUE-1','AAA','Alpha Works','4.00%',{against:1,reserved:2,stances:[{member:'ALPHA',position:'OBJECT',line:'Held on an old batch'},{member:'PM',position:'SUPPORT',line:''}]}),REVIEW.risks[2]]};

/* One reader at one address: its answers, the reads it made, and what its side panel shows. */
function reader({hash='#page=evidence',answer=()=>REVIEW,history=HISTORY}={}) {
  const c=makeContext({hash,historyRows:history,body:endpoint=>{assert.ok(endpoint.startsWith('/api/workbench/review?'),'the two pages read one value: '+endpoint);return answer(new URLSearchParams(endpoint.split('?')[1]));}}),p=c.probe,panel={};
  p.Window.openInspector=o=>{Object.assign(panel,{title:String(o.title),kind:String(o.kind),tools:String(o.tools),body:String(o.body),by:o.by&&[...o.by],close:o.onClose});return true;};
  p.Window.closeInspector=()=>{panel.close?.();panel.by=null;};c.queueMicrotask=queueMicrotask;
  p.readRoute();
  const page=()=>String(p.LiveViews.page()),nodes=()=>markupNodes(page());
  return {c,p,panel,page,nodes,reads:()=>c.records.requests.filter(r=>r.startsWith('/api/workbench/review?')).map(r=>new URLSearchParams(r.split('?')[1])),
    open:async()=>{page();await settle();return page();},press:async(action,value='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(value);await settle();page();await settle();return page();},
    rows:()=>nodes().filter(n=>hasClass(n,'verdict-row')).map(n=>n.attrs['data-value']),to:cls=>new URLSearchParams(nodes().find(n=>n.tag==='a'&&hasClass(n,cls)).attrs.href.split('#')[1])};
}
const text=markup=>decode(String(markup).replace(/<[^>]+>/g,' ')).replace(/\s+/g,' ').trim();

run('workbench_verdict',async()=>{
  await check('the verdict stands beside its limit, and every holding is in one of the four groups',async()=>{
    const r=reader(),shown=text(await r.open());
    assert.match(shown,/Passed, with limits 1 not read · 1\.00%/);
    const missed=r.to('verdict-limit');assert.equal(missed.get('page'),'evidence-stream');assert.equal(missed.get('reach'),'missed');
    assert.equal(missed.get('review_selector'),JSON.stringify(BOOK));assert.equal(missed.get('review_publication'),'review-late','the sources open at the review on screen');
    const bars=r.nodes().filter(n=>hasClass(n,'reach-bar'));
    assert.deepEqual(bars.map(n=>n.attrs['data-value']),['AAA','BBB','CCC','DDD','EEE'],'one bar for each holding');
    assert.deepEqual(['is-read','is-quiet','is-missed'].map(k=>new URLSearchParams(r.nodes().find(n=>hasClass(n,'reach-key')&&hasClass(n,k)).attrs.href.split('#')[1]).get('reach')),['calm','quiet','missed']);
    assert.equal(r.nodes().find(n=>hasClass(n,'verdict-lead')).attrs['data-value'],'ISSUE-1','the first risk is one the book still holds');
  });
  await check('a verdict with nothing unread and nothing to watch says so',async()=>{
    const calm={...REVIEW,verdict:{words:'Passed',tone:'good'},risks:[],groups:REVIEW.groups.map(g=>g.kind==='missed'?{...g,count:0}:g),totals:REVIEW.totals.map(g=>g.reached==='missed'?{...g,count:0}:g)},r=reader({answer:()=>calm});
    const shown=text(await r.open());assert.match(shown,/^.*Passed .*Nothing to watch/);assert.ok(!r.nodes().some(n=>hasClass(n,'verdict-limit')||hasClass(n,'verdict-cols')));
  });
  await check('the risks: those still held, then those of a holding that left, and the minor ones on their own',async()=>{
    const r=reader();const shown=text(await r.open());assert.deepEqual(r.rows(),['ISSUE-1','ISSUE-2']);assert.match(shown,/Worry ISSUE-1.*Exited 1.*Worry ISSUE-2/);
    await r.press('verdict-list','minor');assert.deepEqual(r.rows(),['ISSUE-3']);
    await r.press('verdict-watch');assert.deepEqual(r.rows(),['ISSUE-1','ISSUE-2'],'the group to watch brings its list back');
  });
  await check('a committee day adds its column and says an objection before the weight',async()=>{
    const r=reader({answer:()=>SEATED});await r.open();
    assert.ok(r.nodes().some(n=>hasClass(n,'has-floor')));const row=r.page().match(/<button[^>]*verdict-row[\s\S]*?<\/button>/)[0];
    assert.match(text(row),/Committee 1 against · 2 reserved 1 against 4\.00%/);
    await r.press('verdict-risk','ISSUE-1');assert.match(text(r.panel.body),/What the committee said Signal Against Held on an old batch Manager For No further word/);
    assert.ok(!(await reader().open()).includes('verdict-votes'),'another day has no such column');
  });
  await check('a risk opens with its reasons and passage, and steps through its own list',async()=>{
    const r=reader();await r.open();await r.press('verdict-risk','ISSUE-1');
    assert.deepEqual([r.panel.title,r.panel.kind,r.panel.by[0]],['Alpha Works AAA','Weight 4.00%','verdict-risk']);
    assert.match(text(r.panel.body),/Worry ISSUE-1 Rests on one filing Why Because ISSUE-1 What to check next Look at ISSUE-1 Source · 10-K of 12-01 The tax claim may be upheld\./);
    const ends=()=>[...r.panel.tools.matchAll(/<button[^>]*>/g)].map(([b])=>/ disabled/.test(b));
    assert.deepEqual(ends(),[true,false],'the first has none before it');
    await r.press('verdict-step','1');assert.equal(r.panel.by[1],'ISSUE-2');assert.deepEqual(ends(),[false,true],'the last has none after it');
    await r.press('verdict-step','1');assert.equal(r.panel.by[1],'ISSUE-2','a step past the end stays');
    r.panel.close();r.panel.by=null;await r.press('verdict-step','-1');assert.equal(r.panel.by,null,'a closed sheet does not step');
  });
  await check('a bar opens the risk of a holding to watch, and the filings of any other',async()=>{
    const r=reader();await r.open();await r.press('verdict-holding','AAA');assert.deepEqual(r.panel.by,['verdict-risk','ISSUE-1']);
    await r.press('verdict-holding','CCC');assert.deepEqual(r.panel.by,['verdict-holding','CCC']);assert.match(text(r.panel.body),/10-Q of 12-05 Read, nothing found\./);
    await r.press('verdict-holding','EEE');assert.match(text(r.panel.body),/10-K of 12-10 10-K of 12-10: over the size limit/);
    await r.press('verdict-holding','DDD');assert.match(text(r.panel.body),/No filing in 30 days.*No new filing does not mean no risk\./);
  });
  await check('the verdict itself opens the reviewer’s words, what was not reached and its times',async()=>{
    const r=reader();await r.open();await r.press('verdict-told');const said=text(r.panel.body);
    assert.match(said,/Two holdings need a look\./);assert.match(said,/What it did not reach.*1\.00%.*1\.50%/);assert.match(said,/Entry 2026-12-21.*Sources as of.*Valid until/);assert.equal(r.panel.tools,'');
  });
  await check('the sources open on what was not read, and three totals choose the list',async()=>{
    const r=reader({hash:'#page=evidence-stream'});assert.match(text(await r.open()),/Epsilon Bank EEE 10-K of 12-10: over the size limit/);assert.deepEqual(r.rows(),['EEE']);
    await r.press('verdict-reach','quiet');assert.equal(q(r.c).get('reach'),'quiet');assert.match(text(r.page()),/No new filing does not mean no risk\..*Delta Rail/);
    await r.press('verdict-reach','read');assert.deepEqual(r.rows(),['AAA','BBB'],'the most findings first');
    await r.press('verdict-found','without');assert.deepEqual(r.rows(),['CCC']);
    const calm=reader({hash:'#page=evidence-stream&reach=calm'});await calm.open();assert.deepEqual(calm.rows(),['BBB'],'the group read with nothing major leaves out a holding to watch');
    const all={...REVIEW,totals:REVIEW.totals.map(g=>g.reached==='missed'?{...g,count:0}:g)},done=reader({hash:'#page=evidence-stream',answer:()=>all});await done.open();assert.deepEqual(done.rows(),['AAA','BBB'],'with nothing missed the page opens on what was read');
  });
  await check('a company read in part says so on both pages, and a review with no count says that',async()=>{
    const gap={unread:1,missing:3,partly:true},filings={...REVIEW.filings,CCC:[{...filing('10-Q','2026-12-05'),missing:3},filing('8-K','2026-12-04',[],'text')]};
    const part={...REVIEW,partly:{count:1,share:'2.00%'},filings,holdings:REVIEW.holdings.map(h=>h.ticker==='CCC'?{...h,...gap}:h)},r=reader({answer:()=>part});
    assert.match(text(await r.open()),/1 not read · 1\.00% 1 read in part · 2\.00%/,'both limits stand beside the word');
    await r.press('verdict-told');assert.match(text(r.panel.body),/What it did not reach.*1 company, 2\.00% of the holdings, was read only in part\./);assert.doesNotMatch(text(r.panel.body),/not recorded/);
    const link=r.nodes().filter(n=>n.tag==='a'&&hasClass(n,'verdict-limit')).map(n=>new URLSearchParams(n.attrs.href.split('#')[1]))[1];assert.equal(link.get('reach'),'partly');
    const sources=reader({hash:'#page=evidence-stream&reach=partly',answer:()=>part});assert.match(text(await sources.open()),/Gamma Foods CCC 10-Q 12-05 1 filing not read · 3 passages missing/);
    assert.doesNotMatch(text(sources.page()),/not recorded/);assert.deepEqual(sources.rows(),['CCC'],'one press leads to the companies it counts, with findings or without');
    await sources.press('verdict-holding','CCC');assert.match(text(sources.panel.body),/10-Q of 12-05 3 passages missing Read, nothing found\..*8-K of 12-04: downloaded, its text could not be read/);
    await sources.press('verdict-reach','read');assert.deepEqual(sources.rows(),['AAA','BBB'],'the filter clears');
    const kept={...part,filings:{...filings,BBB:[...filings.BBB,{...filing('10-Q','2026-11-02'),missing:null}]},holdings:part.holdings.map(h=>h.ticker==='BBB'?{...h,uncounted:1}:h)};
    const some=reader({answer:()=>kept});await some.open();await some.press('verdict-told');assert.match(text(some.panel.body),/Missing passages: not recorded for some filings of 1 company\./,'one text kept from before the count');
    await some.press('verdict-holding','BBB');assert.match(text(some.panel.body),/8-K of 12-03 Notes were issued\..*10-Q of 11-02 Missing passages: not recorded\. Read, nothing found\./);
    await some.press('go','evidence-stream');await some.press('verdict-reach','read');assert.match(text(some.page()),/Beta Mills BBB .*missing passages not recorded for 1 filing(?!s)/);
    const uncounted={...REVIEW,filings:Object.fromEntries(Object.entries(REVIEW.filings).map(([k,fs])=>[k,fs.map(f=>({...f,missing:null}))])),holdings:REVIEW.holdings.map(h=>({...h,missing:null}))};
    const old=reader({answer:()=>uncounted});await old.open();await old.press('verdict-told');assert.match(text(old.panel.body),/What it did not reach.*Missing passages: not recorded\./);
    await old.press('verdict-holding','CCC');assert.match(text(old.panel.body),/10-Q of 12-05 Missing passages: not recorded\. Read, nothing found\./);
    await old.press('verdict-holding','EEE');assert.doesNotMatch(text(old.panel.body),/not recorded/,'a company never read has none to miss');
    await old.press('go','evidence-stream');await old.press('verdict-reach','read');assert.match(text(old.page()),/Without 1 Missing passages: not recorded\. Company/,'its list of what was read says so once');
  });
  await check('the search finds a company by name or ticker',async()=>{
    const r=reader({hash:'#page=evidence-stream&reach=read'});await r.open();
    for(const [words,rows] of [['beta',['BBB']],['aaa',['AAA']],['nobody',[]]]){r.p.LiveVerdict.search(words);assert.deepEqual(r.rows(),rows,words);}
    assert.match(text(r.page()),/Nothing found\./);
    await r.press('verdict-reach','read');assert.deepEqual(r.rows(),['AAA','BBB'],'choosing a list clears the search');
  });
  await check('one read serves both pages; a language, a new record or Try again reads once more',async()=>{
    const history=[...HISTORY],r=reader({history});await r.open();await r.open();
    r.p.navigate('evidence-stream');await r.open();assert.equal(r.reads().length,1);assert.deepEqual([...r.reads()[0]],[['language','en']]);
    r.c.setRoute('#page=evidence');await r.open();assert.equal(r.reads().length,2,'an address naming no review asks for the newest');
    history.unshift(entry(EARLY,'2026-12-14','review-early','2026-12-22T01:00:00Z'));await r.open();assert.equal(r.reads().length,3,'a review recorded since may be the newest');
    await r.press('verdict-again');assert.equal(r.reads().length,4);
    vm.runInContext("I18N.set('zh-CN');",r.c);assert.match(text(await r.open()),/没读到/);assert.deepEqual([r.reads().length,r.reads().at(-1).get('language')],[5,'zh'],'its words are written by the Host, so a language is its own read');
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
    await r.press('verdict-risk','ISSUE-1');assert.ok(r.panel.by);
    await r.press('verdict-day',steps()[0].attrs['data-value']);assert.equal(r.panel.by,null,'a sheet closes with the review it was opened from');assert.equal(JSON.parse(q(r.c).get('review_selector')).update_task_id,'book-early');assert.equal(r.reads().at(-1).get('update_task_id'),'book-early');
  });
  await check('a day with no review offers one, and a failed read says so and can be tried again',async()=>{
    const none=reader({answer:()=>({status:'NOT_REVIEWED',selector:EARLY,date:'2026-12-14'})});assert.match(text(await none.open()),/Not reviewed yet This day's holdings have no review yet\..*Start the review/);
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
  const NEWEST={status:'TODAY',date:'2026-12-21',selector:BOOK,book_task_id:'strategy',earlier_update:'',reviewed:{publication:'review-late'},counts:{held:5}};
  const at=(page,book,publication='')=>`#page=${page}&review_selector=${encodeURIComponent(JSON.stringify(book))}${publication?'&review_publication='+publication:''}`;
  const swap=(r,nodes)=>{const known=r.c.document.querySelector;r.c.document.querySelector=s=>nodes[s]||known(s);return r;};
  /* Every page by every entry: an entry carries what the address on the screen names of a day, and leaves the rest to the
   * Host's own default. What Today read before never changes one. */
  const LATE='review-first',NAMED={date:'2026-12-14',forward_update:'book-early',performance:'forward'},OWN={performance:'forward',book:'strategy',date:'2026-12-14',forward_update:'book-early'};
  const entries=(address,kept)=>{const r=reader({hash:'#'+new URLSearchParams(address),answer:()=>SEATED}),side={innerHTML:'',querySelector:()=>null};
    swap(r,{'#side':side});r.p.Data.today=()=>({value:kept});r.p.Window.renderSide();
    return Object.fromEntries(markupNodes(side.innerHTML).filter(n=>n.attrs['data-entry']).map(n=>[n.attrs['data-entry'],Object.fromEntries(new URLSearchParams(n.attrs.href.split('#')[1]))]));};
  const review=(selector,publication)=>({review_selector:JSON.stringify(selector),review_publication:publication}),TRIAL={experiment_task_id:'trial',experiment_receipt_hash:'receipt',portfolio_session:'2024-08-12'};
  const waits=day=>({page:'overview',...day,open:'review'}),list=day=>({page:'portfolio',...day});
  const TABLE=[
    ...['report','evidence','evidence-stream','evidence-reading','handoff'].map(page=>[page+' of a day',{page,...review(EARLY,'review-early')},NAMED,{page:'evidence',...review(EARLY,'review-early')}]),
    ['an earlier review of the newest day',{page:'report',...review(BOOK,LATE)},{date:'2026-12-21',forward_update:'book-late',performance:'forward'},{page:'evidence',...review(BOOK,LATE)}],
    ['the review of an experiment, which has no day',{page:'evidence-reading',...review(TRIAL,'review-trial')},{},{page:'evidence',...review(TRIAL,'review-trial')}],
    ['a committee\'s talk',{page:'team-committee',team:'session',committee:'book-early'},{forward_update:'book-early',performance:'forward'}],
    ['Today',{page:'overview'},{}],
    ['Today on a day',{page:'overview',date:'2026-12-14'},{date:'2026-12-14',performance:'forward'}],
    ['Today on one book\'s day',{page:'overview',...OWN},OWN],
    ['Holdings',{page:'portfolio'},{}],
    ['Holdings on one book\'s day',{page:'portfolio',...OWN},OWN],
    ['Performance on one book\'s day',{page:'performance',...OWN},OWN],
    ['Holdings of a saved book, a replay',{page:'portfolio',book:'saved'},{},undefined,{book:'saved'}],
    ['Settings, reached from a saved book',{page:'settings',book:'saved'},{}],
  ];
  const KEPT={'nothing read yet':undefined,'the same day, with a committee':{status:'TODAY',date:'2026-12-14',selector:EARLY,book_task_id:'strategy',counts:{held:5},earlier_update:'book-early',reviewed:{publication:'review-other'},committee:{native_session_id:'session',update_task_id:'book-early'}},
    'another strategy\'s book of that day':{status:'TODAY',date:'2026-12-14',selector:{...EARLY,update_task_id:'book-other',update_publication_hash:'positions-other'},book_task_id:'other',counts:{held:7},earlier_update:null,reviewed:null,committee:null}};
  await check('every page by every entry: what the address names is carried, and what Today read before is never taken for it',async()=>{
    for(const [name,address,day,to=waits(day),own=day] of TABLE)for(const [before,kept] of Object.entries(KEPT))
      assert.deepEqual(entries(address,kept),{today:{page:'overview',...day},holdings:list(own),changes:{...list(own),list:'changes'},review:to},name+', '+before);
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

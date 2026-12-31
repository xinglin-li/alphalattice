// Risk notices: what the page says of one published review, how each company opens, where each control leads, and when it is
// read again. The page's own scripts run over one small review; layout and touch are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass,decode} = require('./workbench_route_context.cjs');
const {words,rowsOf,COMPANY} = require('./workbench_day.cjs');
const {missing,countIn} = require('./page_lists.cjs');

const BOOK={update_task_id:'book-late',update_publication_hash:'positions-late',position_basis:'CONDITIONAL_ESTIMATE'},EARLY={...BOOK,update_task_id:'book-early',update_publication_hash:'positions-early'};
const entry=(book,date,review=null,at='')=>({words:'Balanced package',raw:{entry_id:(review||'update')+':'+book.update_task_id+at,kind:review?'CRO_REVIEW':'CONTINUOUS_UPDATE',final_delivery:true,book,positions_session:date,strategy_package_id:'PACKAGE',...(review?{review_publication_hash:review,recorded_at:at}:{})}});
const HISTORY=[entry(BOOK,'2026-12-21','review-late','2026-12-21T21:00:00Z'),entry(BOOK,'2026-12-21','review-first','2026-12-21T20:00:00Z'),entry(EARLY,'2026-12-14')];
const LEGAL='LEGAL_REGULATORY',DEBT='LIQUIDITY_GOING_CONCERN',TAX='The IRS may prevail. The claim is large.\nA second paragraph.';
const holding=(ticker,name,share,level,more={})=>({ticker,name,entity:ticker,share:share.toFixed(2)+'%',weight:share,large:share>=1,level,topic:null,heavy:0,reached:['quiet','missed'].includes(level)?level:'read',partly:false,missing:0,found:[],...more});
const found=(topic,words,passages=[],eases=false)=>({topic,words,passages,eases});
const passage=(id,text)=>({id,text}),filing=(form,filed,passages=[],unread=null)=>({form,filed,address:'https://www.sec.gov/'+form,passages,unread});
const part=(name,count,share)=>({...name,count,share}),level=(level,count,share)=>part({level},count,share),topic=(topic,count,share)=>part({topic},count,share);
const REVIEW={status:'REVIEW',selector:BOOK,publication:'review-late',date:'2026-12-21',window:30,says:'Passed, with reservations',entry_passed:true,said:'Two holdings need a look.',
  times:{published:'2026-12-21T21:00:00Z',as_of:'2026-12-21T20:30:00Z'},read_to:'Filings read up to 2026-12-21 15:30, New York time',
  large:'1%',levels:[level('watch',2,'6.00%'),level('minor',1,'3.00%'),level('calm',1,'2.50%'),level('quiet',1,'1.50%'),level('missed',1,'1.00%')],whole:{count:3,share:'9.00%'},partly:{count:1,share:'2.50%'},topics:[topic(LEGAL,2,'7.00%'),topic(DEBT,1,'2.00%')],
  holdings:[holding('AAA','Alpha Works',4,'watch',{topic:LEGAL,heavy:3,found:[found(LEGAL,'The tax claim',['TAX']),found(DEBT,'Notes were issued',['NOTES']),found(null,'The factory reopened',[],true)]}),
    holding('BBB','Beta Mills',3,'minor',{topic:LEGAL,heavy:1,found:[found(LEGAL,'A small suit',['SUIT'])]}),holding('CCC','Gamma Foods',2.5,'calm',{partly:true,missing:3}),holding('FFF','Zeta Oil',2,'watch',{topic:DEBT,heavy:2}),holding('DDD','Delta Rail',1.5,'quiet'),holding('EEE','Epsilon Bank',1,'missed')],
  companies:[{tickers:['AAA','AAB'],line:'The IRS may prevail',against:3,said:[['ALPHA','OBJECT','AAA'],['CRO','CHALLENGE','AAA'],['PM','RESERVE','AAA'],['RISK','OBJECT','AAB']].map(([member,position,on])=>({member,position,on:[on]})),form:'10-K',filed:'2026-12-01',
      risks:[{title:'The IRS may prevail',why:'It is a large holding.',next:'Read the next filing.',quote:{text:TAX,form:'10-K',filed:'2026-12-01',address:'https://www.sec.gov/10-K',marks:[[0,19]]}}]},
    {tickers:['FFF'],line:'Its debt rose',against:0,said:[],form:'10-Q',filed:'2026-12-08',risks:[{title:'Its debt rose',why:'',next:'Watch the notes.',quote:null}]}],
  risks:[{serious:true,tickers:['AAA'],title:'The IRS may prevail',why:'The IRS may prevail It is a large holding.',next:'Read the next filing.',passages:['TAX'],marks:{TAX:[[0,19]]}},{serious:false,tickers:['BBB'],title:'A small suit',why:'',next:'',passages:['SUIT'],marks:{}}],
  filings:{AAA:[filing('10-K','2026-12-01',[passage('TAX',TAX),passage('NOTES','Notes were issued.')])],BBB:[filing('8-K','2026-12-03',[passage('SUIT','A suit was filed.')])],CCC:[filing('10-Q','2026-12-05')],EEE:[filing('10-K','2026-12-10',[],'size')],FFF:[]},turns:{}};
const say=(id,member,kind,more)=>({id,member,kind,at:'2026-12-21T20:0'+id+':00Z',under:null,seconds:null,position:null,outcome:null,words:'',whole:'Said '+id,...more});
const SEATED={...REVIEW,selector:EARLY,publication:'review-early',date:'2026-12-14',turns:{AAA:[say('1','ALPHA','STANCE',{position:'OBJECT',words:'Its score is low.',whole:'Its score is low. Other of this message speaks of other companies.'}),
  say('2','CRO','CHALLENGE',{under:'1',seconds:40,whole:'The IRS may prevail, the filing says.'}),say('3','PM','REPLY',{under:'2',seconds:180}),say('4','CRO','RULING',{outcome:'ADOPT'}),say('5','RISK','STANCE',{position:'SUPPORT'})]}};

/* What a company's own read answers, with what it came to since the filing its page was asked about came in. */
const own=asked=>({...COMPANY,ticker:asked.get('company'),...(asked.get('filed')?{filed:{key:'filed',name:'Since the filing',value:'\u22123.0%',note:'14 sessions, S&P 500 +1.0%',tone:'loss',tip:''}}:{})});
/* One reader at one address: its answers, the reads it made, and what its panel shows. */
function reader({hash='#page=evidence',answer=()=>REVIEW,history=HISTORY}={}) {
  const c=makeContext({hash,historyRows:history,inspectorDom:true,body:endpoint=>{const [path,asked]=endpoint.split('?'),query=new URLSearchParams(asked);if(path==='/api/workbench/company')return own(query);assert.equal(path,'/api/workbench/review','the page reads the review and the company that is read');return answer(query);}}),p=c.probe;
  c.queueMicrotask=queueMicrotask;p.readRoute();
  const page=()=>String(p.LiveViews.page()),nodes=()=>markupNodes(page()),read=async()=>{for(let i=0;i<2;i++){page();await settle();}return page();}; // the review, then the company it reads
  return {c,p,page,nodes,open:read,press:async(action,value='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(value);return read();},
    /* One company: opened over the table of them all, and read beside the list it is in, without its picture. */
    card:async ticker=>{c.setRoute('#'+new URLSearchParams({page:'evidence',reach:'all',card:ticker}));await read();return String(c.inspector.innerHTML);},
    beside:async ticker=>{c.setRoute('#'+new URLSearchParams({page:'evidence',card:ticker}));return (await read()).split('<article')[1].split('</article>')[0].replace(/^[^>]*>/,'');},
    reads:(path='review')=>c.records.requests.filter(r=>r.startsWith(`/api/workbench/${path}?`)).map(r=>new URLSearchParams(r.split('?')[1])),rows:markup=>rowsOf(markup||page(),'review')};
}
const text=markup=>decode(words(markup));
/* The list: each company by its code, how many of its three bars are filled, whether it is the one read, and what its row says but for how long ago that was. */
const list=markup=>[...markup.matchAll(/<button([^>]*reader-row[^>]*)>([\s\S]*?)<\/button>/g)].map(([,own,body])=>[/data-value="([^"]*)"/.exec(own)[1],body.split('class="is-on"').length-1,own.includes('aria-current'),text(body.replace(/<time[\s\S]*?<\/time>/,''))]);
/* A row of choices: each by its value, what it says, whether it is the one shown, and what the pointer says. */
const choice=(markup,action)=>[...markup.matchAll(/<button([^>]*)>([^]*?)<\/button>/g)].filter(([,face])=>face.includes(`data-action="${action}"`)).map(([,face,body])=>[/data-value="([^"]*)"/.exec(face)[1],text(body),face.includes('aria-pressed="true"'),/data-tip="([^"]*)"/.exec(face)?.[1]||'']);
const pressed=markup=>[...choice(markup,'verdict-reach'),...choice(markup,'verdict-topic')].filter(([,,on])=>on).map(([key])=>key),share=markup=>text(markup.split('class="risk-share num">')[1]?.split('</span>')[0]||'');
/* The parts of what is read, each its name and what it says; a picture is its figure alone. */
const partsOf=body=>body.split('<section class="risk-part"').slice(1).map(one=>[decode(/aria-label="([^"]*)"/.exec(one)[1]),text(one.split('</h3>')[1].split('</section>')[0].replace(/<figure class="page-picture(?:(?!<\/figure>)[^])*page-plot(?:(?!<\/figure>)[^])*<\/figure>/,''))]);
const factsOf=body=>text(body.split('class="panel-facts">')[1]).trim();

run('workbench_verdict',async()=>{
  await check('it opens on what the review came to, how the book stands and what its risks are about, and the companies to watch in a list, the heaviest read beside it',async()=>{
    const r=reader(),markup=await r.open();assert.match(text(markup),/^Passed, with reservations Reviewed .* 3 fully read, 9\.00% of the portfolio 1 partly read, 2\.50% Entry time passed Filings read up to 2026-12-21 15:30, New York time/,'how much of the book was read says how far it goes');
    assert.match(text(await reader({answer:()=>({...REVIEW,expired:true})}).open()),/Entry time passed Review expired Filings read up to/,'one made on evidence that had run out says so after the entry too');
    assert.deepEqual(choice(markup,'verdict-reach').map(([key,said,on])=>[key,said,on]),[['watch','Watch 2',true],['minor','Minor 1',false],['calm','No findings 1',false],['quiet','No new filing 1',false],['missed','Not covered 1',false],['all','All 6',false]]);
    assert.deepEqual(choice(markup,'verdict-topic'),[['legal_regulatory','Legal 2',false,'7.00% of the portfolio'],['liquidity_going_concern','Liquidity 1',false,'2.00% of the portfolio']]);assert.equal(share(markup),'6.00% of the portfolio','of those shown');
    assert.deepEqual(list(markup),[['AAA',3,true,'Alpha Works AAA Legal 2 against 4.00%'],['FFF',2,false,'Zeta Oil FFF Liquidity 2.00%']],'what the risk says stands in the reader alone');
    assert.equal(/<article[^>]*aria-label="([^"]*)"/.exec(markup)[1],'Alpha Works');assert.deepEqual([...markup.matchAll(/<time datetime="([^"]*)"/g)].map(([,day])=>day).slice(1),['2026-12-01','2026-12-01','2026-12-08'],'since the day of the filing it rests on');
    const light=reader({answer:()=>({...REVIEW,holdings:REVIEW.holdings.map(h=>h.ticker==='FFF'?{...h,heavy:3}:h.ticker==='AAA'?{...h,heavy:2}:h)})});assert.deepEqual(list(await light.open()).map(([key])=>key),['FFF','AAA'],'how heavy a risk is comes before how large its company');
    const calm=reader({answer:()=>({...REVIEW,companies:[],topics:[],levels:REVIEW.levels.map((x,i)=>i<2?{...x,count:0}:x),holdings:REVIEW.holdings.filter(h=>!h.topic)})}),none=await calm.open();assert.ok(!none.includes('class="risk-kinds"'),'no choice of nothing');assert.equal(calm.rows(none).length,3,'with nothing to watch the whole table stands');
    assert.match(text(await calm.press('verdict-reach','watch')),/Watch 0 Minor 0 .*No companies on watch\. Select All to see each result\.$/);
  });
  await check('a press on another company reads it beside the list, the keys go through the list, and one not read yet has a dot',async()=>{
    const r=reader(),fresh=markup=>[...markup.matchAll(/reader-new/g)].length,markup=await r.open();assert.equal(fresh(markup),1,'the first is being read');
    const next=await r.press('reader-open','FFF');assert.deepEqual(list(next).map(([key,,on])=>[key,on]),[['AAA',false],['FFF',true]]);assert.equal(q(r.c).get('card'),'FFF');assert.match(next,/<article[^>]*aria-label="Zeta Oil"/);
    assert.match(await r.beside('BBB'),/Beta Mills/,'an address that names a company opens the list it is in');assert.deepEqual(list(r.page()).map(([key])=>key),['BBB']);
  });
  await check('it holds its whole list',async()=>assert.deepEqual(missing('evidence',countIn(markupNodes(await reader().open()))),[]));
  await check('the two rows are one choice: a kind shows its companies alone whatever their weight and lets go of the standing, a standing lets go of the kind, and a kind pressed again leaves the page as it opened',async()=>{
    const r=reader();await r.open();const legal=await r.press('verdict-topic','legal_regulatory');
    assert.deepEqual([pressed(legal),share(legal),q(r.c).get('topic'),q(r.c).get('reach')],[['legal_regulatory'],'7.00% of the portfolio','legal_regulatory',null]);assert.deepEqual(list(legal).map(([key,,on])=>[key,on]),[['AAA',true],['BBB',false]]);
    const read=await r.press('verdict-read','BBB');assert.deepEqual([pressed(read),list(read).map(([key,,on])=>[key,on])],[['legal_regulatory'],[['AAA',false],['BBB',true]]],'another of the kind is read where it stands');
    const again=await r.press('verdict-topic','legal_regulatory');assert.deepEqual([pressed(again),list(again).map(([key])=>key),q(r.c).get('topic')],[['watch'],['AAA','FFF'],null]);
    await r.press('verdict-topic','liquidity_going_concern');const minor=await r.press('verdict-reach','minor');assert.deepEqual([pressed(minor),q(r.c).get('topic'),share(minor)],[['minor'],null,'3.00% of the portfolio']);
    assert.deepEqual(list(await (await r.press('verdict-reach','watch'),r.press('verdict-read','BBB'))).map(([key,,on])=>[key,on]),[['BBB',true]],'one of another standing is read in the list it is in');
    r.c.setRoute('#page=evidence&topic=LEGAL_REGULATORY');assert.deepEqual(pressed(await r.open()),['legal_regulatory'],'an address may say it as the review does');
  });
  await check('all of them, and those no one could read, stand in a table: one that was read leads to its reading, another opens its company, and an old list says it is no all-clear',async()=>{
    const r=reader();await r.open();assert.deepEqual(list(await r.press('verdict-reach','minor')),[['BBB',1,true,'Beta Mills BBB Legal 3.00%']]);assert.deepEqual(list(await r.press('verdict-reach','calm')),[['CCC',0,true,'Gamma Foods CCC 1 filing read 2.50%']]);
    const all=await r.press('verdict-reach','all');assert.deepEqual(r.rows(all),[['Alpha Works AAA','Watch','Legal','The IRS may prevail','2','4.00%','10-K 12-01'],['Beta Mills BBB','Minor','Legal','A small suit','\u2013','3.00%','8-K 12-03'],['Gamma Foods CCC','No findings','\u2013','\u2013','\u2013','2.50%','10-Q 12-05'],['Zeta Oil FFF','Watch','Liquidity','Its debt rose','\u2013','2.00%','10-Q 12-08'],['Delta Rail DDD','No new filing','\u2013','\u2013','\u2013','1.50%','\u2013'],['Epsilon Bank EEE','Not covered','\u2013','10-K of 12-10: over the size limit, not downloaded','\u2013','1.00%','\u2013']],'the largest first');
    const opens=markupNodes(all).filter(n=>hasClass(n,'table-open')).map(n=>n.tag==='a'?Object.fromEntries(new URLSearchParams(n.attrs.href.slice(1))).card:'opens '+n.attrs['data-value']);assert.deepEqual(opens,['AAA','BBB','CCC','FFF','opens DDD','opens EEE']);
    const to=markupNodes(all).find(n=>hasClass(n,'table-open')&&n.tag==='a').attrs.href;r.c.setRoute(to);assert.deepEqual(list(await r.open()).map(([key,,on])=>[key,on]),[['AAA',true],['FFF',false]],'in the list it is in');
    const quiet=await r.press('verdict-reach','quiet');assert.ok(text(quiet).endsWith('That does not mean no risk.'),text(quiet));assert.deepEqual([r.rows(quiet).map(row=>row[0]),share(quiet)],[['Delta Rail DDD'],'1.50% of the portfolio']);
    const partly=await r.press('verdict-reach','partly');assert.deepEqual(r.rows(partly).map(row=>row[0]),['Gamma Foods CCC']);assert.deepEqual(pressed(partly),[],'none of the choices');assert.deepEqual(r.rows(await r.press('verdict-reach','missed')).map(row=>row[0]),['Epsilon Bank EEE']);
  });
  await check('what the chair wrote waits behind one press',async()=>{
    const markup=await reader().open(),fold=markup.split('class="risk-said"')[1].split('</button>')[0];
    assert.match(fold,/<p class="is-apart">Two holdings need a look\.<\/p>/);assert.ok(text(fold).endsWith('Review opinion Collapse'),text(fold));
  });
  await check('a company is read part by part: its risk said once, what to watch next, what its price did since the filing, the filing\'s own words with what was repeated marked, the others of the same kind, and what else was found',async()=>{
    const r=reader(),body=await r.beside('AAA');assert.match(text(body),/^Alpha Works AAA Open company Watch Legal 2 against /);
    assert.deepEqual(partsOf(body),[['Risk','The IRS may prevail It is a large holding.'],['Watch next','Read the next filing.'],['Price since the filing','\u22123.0% 14 sessions, S&P 500 +1.0%'],['Filing text','10-K 2026-12-01 Open filing The IRS may prevail . The claim is large. A second paragraph. Expand Collapse'],
      ['Other holdings with this risk','7.00% of the portfolio; 2 companies in Legal Beta Mills 3.00%'],['Other findings','Liquidity Notes were issued Mitigating The factory reopened']],'what the risk rests on is not found again');
    assert.ok(body.includes('<p><mark>The IRS may prevail</mark>. The claim is large.</p><p class="is-apart">A second paragraph.</p>'),'a paragraph with nothing marked waits');
    assert.equal(markupNodes(body.split('class="risk-quote"')[1]).find(n=>n.tag==='a').attrs.href,'https://www.sec.gov/10-K');assert.match(body,/class="plot-since"[^>]*>(?:<[^>]*>)*10-K/,'the day it came in is marked in the picture');
    assert.deepEqual(r.reads('company').map(x=>[x.get('company'),x.get('date'),x.get('update'),x.get('filed')]),[['AAA','2026-12-21','book-late','2026-12-01']]);
    assert.deepEqual(markupNodes(body).filter(n=>n.attrs['data-action']==='verdict-read').map(n=>n.attrs['data-value']),['BBB']);
  });
  await check('at its right stands what it is and why it weighs what it does, and what the company is to the book, as its own page says it',async()=>{
    const r=reader();assert.match(factsOf(await r.beside('AAA')),/^About this risk Filing 10-K 2026-12-01 Category Legal Materiality Watch 1% of the portfolio or more \u00b7 2 against Reviewed 2026-12-2\d \d\d:\d\d Portfolio holding Weight 4\.00% Share of risk 2\.1% Held for 3 days Since entry \u22122\.4% from Dec 21$/);
    assert.match(factsOf(await r.beside('BBB')),/Materiality Minor Not among the review's main risks Reviewed/);
    const small=reader({answer:()=>({...REVIEW,holdings:REVIEW.holdings.map(h=>h.ticker==='FFF'?{...h,share:'0.40%',weight:0.4,large:false,heavy:1}:h)})});assert.match(factsOf(await small.beside('FFF')),/Materiality Watch Under 1% of the portfolio Reviewed/);
  });
  await check('the company itself opens over what is read, the same as from every page, and closes on it',async()=>{
    const r=reader();await r.beside('FFF');await r.press('panel-part','FFF');assert.match(text(String(r.c.inspector.innerHTML)),/^Zeta Oil FFF Watch Weight 2\.00% Share of risk 2\.1% .* Risk Its debt rose/);assert.deepEqual([q(r.c).get('card'),q(r.c).get('part')],['FFF','FFF']);
    r.p.Window.closeInspector();await settle();assert.deepEqual([q(r.c).get('card'),q(r.c).get('part'),list(r.page()).find(([,,on])=>on)[0]],['FFF',null,'FFF']);
  });
  await check('one with nothing serious says what was read of it, and why where it was not; one no one could read opens its company',async()=>{
    const r=reader();assert.deepEqual(partsOf(await r.beside('BBB')).slice(0,2),[['Findings','Legal A small suit 8-K 2026-12-03 Open filing A suit was filed. Expand Collapse'],['Price since the filing','\u22123.0% 14 sessions, S&P 500 +1.0%']]);
    const calm=await r.beside('CCC');assert.match(text(calm.split('class="panel-main">')[1]),/^Read, no findings\. /);assert.deepEqual(partsOf(calm).slice(1),[['Filings read','10-Q 2026-12-05'],['Not read','3 passages missing']]);assert.match(factsOf(calm),/^About this review Reviewed /);
    assert.deepEqual(r.reads('company').at(-1).get('filed'),'2026-12-05','its price since the newest that was read');
    assert.match(text(await r.card('DDD')),/^Delta Rail DDD No new filing Weight 1\.50% /);
  });
  await check('what the reviewers said stands as one part, the objections first: who said it, when and in what words, and each answer under what it answers',async()=>{
    const body=await reader({answer:()=>SEATED}).beside('AAA'),said=body.split('class="risk-talk">')[1].split('</ol>')[0];assert.equal(body.split('class="risk-talk">').length,2);
    assert.deepEqual([...said.matchAll(/style="--deep:(\d)"/g)].map(([,deep])=>deep),['0','1','2','0','0']);
    assert.match(text(said),/^Signal analyst objects Its score is low\. Its score is low\. Other of this message speaks of other companies\. Full text Collapse Reviewer challenges The IRS may prevail, the filing says\. Full text Collapse Portfolio manager replies Said 3 Full text Collapse Reviewer adopts Said 4 Full text Collapse Risk analyst supports Said 5 Full text Collapse$/,'what it says of this company stands first, and every opinion is drawn the same way');
    assert.deepEqual([...said.matchAll(/class="risk-by[^>]*data-tip="([^"]*)"/g)].map(([,when])=>when.replace(/^\d\d:/,'')),['01','40 s later','3 min later','04','05'],'when it was said is under the pointer');
    assert.match(said,/<div class="is-apart"><p>Its score is low\. Other/,'and the whole message waits behind a press');
    assert.deepEqual(partsOf(body).map(([name])=>name),['Risk','Watch next','Price since the filing','Filing text','Reviewers','Other holdings with this risk','Other findings']);assert.match(text(body),/Reviewers 4 Signal/,'and how many of them spoke');
  });
  await check('one that a reviewer objects to and no filing speaks of begins with the objection',async()=>{
    const line='It takes three days to sell.',raised={...REVIEW,companies:[{tickers:['CCC'],line,against:1,said:[{member:'RISK',position:'OBJECT',line,on:['CCC']}],form:'',filed:'',risks:[]}],holdings:REVIEW.holdings.map(h=>h.ticker==='CCC'?{...h,level:'watch',topic:'OBJECTED',heavy:2}:h),
      risks:[{serious:true,tickers:['CCC'],title:line,why:'',next:'',passages:[],marks:{}}],turns:{CCC:[say('6','RISK','STANCE',{position:'OBJECT',words:line,whole:line})]}};
    const body=await reader({answer:()=>raised}).beside('CCC'),[first,second]=partsOf(body);assert.equal(first[0],'Reviewers');assert.match(first[1],/^Risk analyst objects It takes three days to sell\. Full text Collapse$/);assert.deepEqual(second,['Filings read','10-Q 2026-12-05']);assert.match(body,/<time datetime="2026-12-21T20:06:00Z"/,'since it was raised');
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
  await check('the day: every update with each of its reviews, never what a backtest holds, and the day before and after',async()=>{
    const saved=entry({experiment_task_id:'backtest',experiment_receipt_hash:'receipt'},'2026-12-18'),r=reader({history:[saved,...HISTORY]});await r.open();
    const options=r.nodes().filter(n=>n.attrs['data-action']==='picker-choose').map(n=>JSON.parse(n.attrs['data-value']));
    assert.deepEqual(options.map(o=>[JSON.parse(o.review_selector).update_task_id,o.review_publication]),[['book-late','review-late'],['book-late','review-first'],['book-early','']]);
    const steps=()=>r.nodes().filter(n=>n.attrs['data-action']==='verdict-day');assert.equal(JSON.parse(JSON.parse(steps()[0].attrs['data-value']).review_selector).update_task_id,'book-early');assert.equal(steps()[1].attrs['data-value'],'','the newest day has none after it');
    await r.card('AAA');assert.equal(r.p.Window.inspectorMode(),'thing');
    await r.press('verdict-day',steps()[0].attrs['data-value']);assert.equal(r.p.Window.inspectorMode(),null,'a panel closes with the review it was opened from');assert.equal(JSON.parse(q(r.c).get('review_selector')).update_task_id,'book-early');assert.equal(r.reads().at(-1).get('update_task_id'),'book-early');
  });
  await check('a day with no review offers one, and a failed read says so and can be tried again',async()=>{
    const none=reader({answer:()=>({status:'NOT_REVIEWED',selector:EARLY,date:'2026-12-14'})});assert.match(text(await none.open()),/No review for this day's holdings Start the review/);
    await none.press('verdict-desk','again');assert.equal(q(none.c).get('desk'),'1');assert.equal(q(none.c).get('review_selector'),JSON.stringify(EARLY));
    let works=false;const broken=reader({answer:()=>{if(!works)throw Error('store closed');return REVIEW;}});assert.ok(text(await broken.open()).endsWith('Review unavailable Try again'),'one sentence, and no code');
    works=true;assert.match(text(await broken.press('verdict-again')),/Passed, with reservations/);
    assert.match(text(await reader({history:[],answer:()=>({status:'NOT_REVIEWED',selector:null})}).open()),/No active strategy .*Copy$/,'with no strategy it says so, and what to ask for');
  });
  await check('while it is read the page stands in its own form, grey',()=>{
    const markup=reader().page();assert.ok(markup.includes('class="risk-kinds"')&&markup.includes('class="reader-row is-waiting"')&&markup.includes('class="reader-one" aria-busy="true"'));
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
  const LATE='review-first',NAMED={date:'2026-12-14',forward_update:'book-early',update_publication_hash:EARLY.update_publication_hash,performance:'forward'},OWN={performance:'forward',book:'strategy',date:'2026-12-14',forward_update:'book-early'};
  const entries=(address,kept)=>{const r=reader({hash:'#'+new URLSearchParams(address),answer:()=>SEATED}),side={innerHTML:'',querySelector:()=>null};
    swap(r,{'#side':side});r.p.Data.today=()=>({value:kept});r.p.Window.renderSide();
    return Object.fromEntries(markupNodes(side.innerHTML).filter(n=>n.attrs['data-entry']).map(n=>[n.attrs['data-entry'],Object.fromEntries(new URLSearchParams(n.attrs.href.split('#')[1]))]));};
  const review=(selector,publication)=>({review_selector:JSON.stringify(selector),review_publication:publication}),TRIAL={experiment_task_id:'trial',experiment_receipt_hash:'receipt',portfolio_session:'2024-08-12'};
  const waits=day=>({page:'overview',...day,open:'review'});
  const TABLE=[
    ...['report','evidence','evidence-reading','handoff'].map(page=>[page+' of a day',{page,...review(EARLY,'review-early')},NAMED,{page:'evidence',...review(EARLY,'review-early')}]),
    ['an earlier review of the newest day',{page:'report',...review(BOOK,LATE)},{date:'2026-12-21',forward_update:'book-late',update_publication_hash:BOOK.update_publication_hash,performance:'forward'},{page:'evidence',...review(BOOK,LATE)}],
    ['the review of an experiment, which has no day',{page:'evidence-reading',...review(TRIAL,'review-trial')},{},{page:'evidence',...review(TRIAL,'review-trial')}],
    ['a committee\'s talk',{page:'team-committee',team:'session',committee:'book-early'},{forward_update:'book-early',performance:'forward'}],
    ['Current',{page:'overview'},{}],
    ['Today on a day',{page:'overview',date:'2026-12-14'},{date:'2026-12-14',performance:'forward'}],
    ['Today on one book\'s day',{page:'overview',...OWN},OWN],
    ['Holdings',{page:'portfolio'},{}],
    ['Holdings on one book\'s day',{page:'portfolio',...OWN},OWN],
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
    r.p.Data.readDocument=async src=>{asked.push(src);return {};};r.p.Data.postDocument=(_road,query)=>new Promise(done=>waits.push({query,done}));r.c.download=(body,name)=>files.push([name,body]);
    return {...r,frames,asked,files,waits,own:vm.runInContext('DayReport',r.c)};};
  await check('a report that did not come says so, and is asked for again only by its reader',async()=>{
    const r=report();r.own.sync();assert.equal(r.frames.length,1);await r.frames[0].loaded();await settle();
    assert.deepEqual([r.asked.length,r.frames.length],[0,1],'one press composes the day once');assert.match(text(r.page()),/Report unavailable .*Read again/);
    r.own.sync();assert.equal(r.frames.length,1,'a repaint asks nothing');r.own.again();r.own.sync();assert.equal(r.frames.length,2,'Read again asks once more');
  });
  await check('a saved file carries the day it holds, whichever day its reader has gone on to',async()=>{
    const day=words=>'<!doctype html><title>'+words+' 2026-12-14</title><main><header>2026-12-21</header></main>',sealed={html:day('Research report')};
    for(const [what,name,presentation,file] of [['page','AlphaLattice-report-2026-12-14.html',undefined,sealed.html],['page','AlphaLattice-report-2026-12-14.html',{html:day('持仓报告')},day('持仓报告')],['delivery','AlphaLattice-delivery-2026-12-14.json',undefined,'the bytes'],['delivery','AlphaLattice-delivery-2026-12-14.json',{html:day('持仓报告')},JSON.stringify(sealed)]]){
      const r=report(),saving=r.own.exported(what);r.c.setRoute(at('report',BOOK,'review-late'));r.own.sync();
      r.waits[0].done({text:'the bytes',value:{...sealed,...(presentation ? {presentation} : {})}});await saving;
      assert.deepEqual([r.waits[0].query.update_task_id,r.files],[EARLY.update_task_id,[[name,file]]],'the page saved is the one shown, and the record holds no page of a reader\'s');
    }
  });
});

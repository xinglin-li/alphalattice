// UIFOLLOW: real Task/Goal/activity checkpoints from the Python producer reach the
// actual data layer, router, Task inspector, study reader and published-review reader.
// Scientific readbacks below are transport fixtures, not scientific/native acceptance.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const library=require('./workbench_library.cjs'),finish=library.guard('workbench_goal_follow');
const appDir=path.resolve(process.argv[2]),fixture=JSON.parse(fs.readFileSync(process.argv[3],'utf8'));
const project=path.resolve(__dirname,'../..'),build=fs.readFileSync(path.join(project,'scripts/build_local_web_ui.py'),'utf8');
const files=[...build.slice(build.indexOf('APP_FILES = ['),build.indexOf('\n]',build.indexOf('APP_FILES = ['))).matchAll(/"js\/app\/([^"\n]+)"/g)].map(m=>m[1]).filter(n=>n!=='boot.js');
// Only immutable source is shared; every case creates fresh module state and DOM.
const scripts=new Map();
const script=n=>{if(!scripts.has(n))scripts.set(n,new vm.Script(fs.readFileSync(path.join(appDir,n),'utf8'),{filename:n}));return scripts.get(n);};
const clone=v=>JSON.parse(JSON.stringify(v)),tick=()=>new Promise(r=>setImmediate(r));
async function until(test,label){for(let i=0;i<100&&!test();i++)await tick();assert.ok(test(),label);}
async function settle(){for(let i=0;i<12;i++)await tick();}
const phase=name=>fixture.checkpoints.find(v=>v.phase===name);
const scope='goal:'+fixture.goal_id;
const hash='a'.repeat(64);
function element(){return {dataset:{},style:{setProperty(){}},classList:{add(){},remove(){},toggle(){},contains(){return false;}},innerHTML:'',childElementCount:1,open:false,hidden:false,querySelector:()=>null,querySelectorAll:()=>[],addEventListener(){},removeEventListener(){},contains:()=>false,setAttribute(){},focus(){},matches:()=>false,close(){this.open=false;},showModal(){this.open=true;}};}
function context(initial,{address='#page=overview&follow='+scope,typing=false,dialogOpen=false,narrative=null,decisions=null,standing=[],mode,day={status:'NO_BOOK',date:null}}={}){
  let checkpoint=clone(initial),overrideNarrative=narrative,overrideDecisions=decisions;
  const requests=[],moves=[],toasts=[],renders=[],gates=new Map(),storage=new Map(),main=element(),dialog=element(),live=element(),inspector=element();
  dialog.open=dialogOpen;
  const nodes=new Map([['#main',main],['#dialog',dialog],['#tpLive',live],['#inspector',inspector],['#toast',{...element(),hidden:true}]]);
  const location={hash:address,search:'',href:'http://127.0.0.1/workbench.html'+address};
  const setAddress=url=>{location.hash=url.includes('#')?'#'+url.split('#')[1]:url;location.href='http://127.0.0.1/workbench.html'+location.hash;};
  const document={hidden:false,activeElement:typing?{matches:()=>true}:null,querySelector:s=>nodes.get(s)||null,querySelectorAll:()=>[],getElementById:s=>nodes.get('#'+s)||null,addEventListener(){},
    body:element(),documentElement:{...element(),lang:'en',clientWidth:900},createElement:()=>({...element(),content:{children:[]}})};
  const localStorage={getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v)};
  const reviewEntry=()=>({entry_id:'review:'+fixture.publication,kind:'CRO_REVIEW',status:'REVIEW_PUBLISHED',task_id:fixture.review,recorded_at:'2026-10-08T04:00:00Z',review_publication_hash:fixture.publication,book:fixture.book});
  const listing=()=>[{task_id:fixture.factor,kind:'factor.screening-development',status:'SUCCEEDED'},{task_id:fixture.portfolio,kind:'portfolio.policy-development',status:'SUCCEEDED'}];
  const readback=id=>({status:'EXPERIMENT_PUBLISHED',task_id:id,program:{kind:id===fixture.portfolio?'portfolio.policy-development':'factor.screening-development'},research_input_id:'qa-follow-fixture',input_binding_hash:hash,
    ...(id===fixture.portfolio?{portfolio_source:{}}:{}),document:{},result:{},limitations:[]});
  async function fetch(endpoint,options={}){
    assert.ok(!options.method||options.method==='GET','following performs reads only');
    requests.push(endpoint);
    const url=new URL(endpoint,'http://127.0.0.1'),q=url.searchParams,held=gates.get(url.pathname);
    // Capture the owner's answer at request time: a late response cannot become a newer one.
    const at=clone(checkpoint),atNarrative=clone(overrideNarrative||at.narrative),atDecisions=clone(overrideDecisions??(at.phase==='review'?[]:at.decisions));
    let value;
    switch(url.pathname){
      case '/api/session':value={session_token:'fixture-only',workspace_id:'qa-goal-follow',execution_mode:mode,routes:library.hostRoutes(),research_context:{inputs:{inputs:[]},tasks:{tasks:at.tasks}}};break;
      case '/api/research-history':value={entries:at.phase==='review'?[reviewEntry()]:[],next_cursor:null};break;
      case '/api/experiments':value={experiments:listing()};break;
      case '/api/goals':value=at.listing;break;
      case '/api/goals/narrative':value=atNarrative;break;
      case '/api/decisions':value={decisions:atDecisions,standing};break;
      case '/api/tasks':value={tasks:at.tasks};break;
      case '/api/workbench/today':value=day;break;
      case '/api/tasks/recovery':value=at.recoveries[q.get('task_id')];assert.ok(value,'producer supplied the exact Task recovery view');break;
      case '/api/status':
        if(q.has('wait_seconds'))return new Promise(()=>{}); // bounded host wait is held, never fabricated as a move
        value=at.recoveries[q.get('task_id')]?.status;break;
      case '/api/tasks/incidents':value={incidents:[]};break;
      case '/api/tasks/guardian':value={tasks:[]};break;
      case '/api/research-inputs/readback':
        assert.equal(q.get('task_id'),fixture.factor,'the input owner reads exactly the advertised Task');
        // Labelled transport fixture: routing only, not a captured-input acceptance claim.
        value={status:'SUCCEEDED',task_id:fixture.factor,input_binding_hash:hash};break;
      case '/api/experiments/readback':value=readback(q.get('task_id'));break;
      case '/api/experiments/preview':value={plan_hash:q.get('experiment_plan_hash'),status:'AVAILABLE',document:{},yaml:''};break;
      case '/api/experiments/curation':value={choices:[],receipt_hash:hash,limitations:[]};break;
      case '/api/workbench/portfolio':value={subject:{task_id:q.get('task_id'),session:fixture.book.portfolio_session,input_id:'qa-follow-fixture',input_hash:hash},series:[],metrics:{},holdings:[],sessions:[fixture.book.portfolio_session]};break;
      case '/api/workbench/review':
        assert.equal(q.get('review_publication_hash'),fixture.publication,'the verdict pins the exact published review');
        for(const [key,value]of Object.entries(fixture.book))assert.equal(q.get(key),value,'the verdict retains exact book field '+key);
        value={status:'NOT_REVIEWED',selector:fixture.book};break;
      case '/api/evidence-cro':
        assert.equal(q.get('review_publication_hash'),fixture.publication,'the reader pins the exact published review');
        for(const [key,value]of Object.entries(fixture.book))assert.equal(q.get(key),value,'the review retains exact book field '+key);
        value={state:'REVIEW_PUBLISHED',review_publication_hash:fixture.publication,book:{formation_session:fixture.book.portfolio_session},issuer_rows:[],available_actions:[],required_actions:[],claim_limits:[],eligible_versions:[],issue_cards:[],reasons:[],citations:[],gaps:[]};break;
      case '/api/activity':value={...at.activity,items:[],tasks:{},more:false};break;
      default:throw Error('No declared fixture owner for '+endpoint);
    }
    if(held){gates.delete(url.pathname);held.entered=true;await held.promise;}
    return {ok:true,status:200,headers:{get:()=> 'application/json'},text:async()=>JSON.stringify(value)};
  }
  const c={console,URL,URLSearchParams,TextEncoder,Intl,Date,Math,Set,Map,Promise,AbortController,document,location,localStorage,sessionStorage:localStorage,fetch,
    history:{state:{alpha:1},pushState(state,_title,url){this.state=state;moves.push(url);setAddress(url);},replaceState(state,_title,url){this.state=state;setAddress(url);}},
    window:{ALPHA_PRODUCT:true,AlphaStaticMark:require(path.resolve(appDir,'../engines/static-mark.js')),innerWidth:900,innerHeight:1000,addEventListener(){},removeEventListener(){},matchMedia:()=>({matches:false,addEventListener(){}})},
    navigator:{platform:'Win32'},innerWidth:900,innerHeight:1000,matchMedia:()=>({matches:false,addEventListener(){}}),addEventListener(){},removeEventListener(){},
    requestAnimationFrame:fn=>{fn();return 1;},cancelAnimationFrame(){},queueMicrotask:fn=>Promise.resolve().then(fn),setTimeout:()=>1,clearTimeout(){},setInterval:()=>1,clearInterval(){},
    MutationObserver:class{observe(){}disconnect(){}},ResizeObserver:class{observe(){}disconnect(){}},HTMLElement:class{},
    $:s=>nodes.get(s)||null,$$:()=>[],getSelection:()=>'',clone,...library(appDir)};
  c.crypto=globalThis.crypto;library.context(c);script('../data/zh.js').runInContext(c);c.window.ALPHA_ZH_READY=true;
  for(const file of files)script(file).runInContext(c);
  vm.runInContext('globalThis.probe={Data,app,LiveActivity,LiveTasks,LiveStudy,LiveReview,LiveViews,LiveWorkspace,LiveResearch,Inspect,Window,Geometry,Events,ACTIONS,PRODUCT_ACTIONS,dispatchAction,readRoute,hashParams,t,codeWords,stageOf,durationOf};',c);
  const p=c.probe,shown={mode:null,by:null,body:'',opens:0,onClose:null};
  // Presentation primitives only. All route mechanics, readers and wanted boundaries stay real.
  c.render=()=>{renders.push(p.app.page);};c.patchMain=()=>{};c.preserveSurface=()=>({});c.restoreSurface=()=>{};c.notify=m=>toasts.push(m);c.closeDialog=()=>{dialog.open=false;};c.hideToast=()=>{};
  for(const key of ['render','renderSide','renderTop','afterRender','syncFrame','syncRoutes','onNavigate','trailMark','trailAfter','markDetail'])p.Window[key]=()=>{};
  p.Window.openInspector=o=>{shown.mode=o.mode;shown.by=o.by;shown.body=String(o.body);shown.onClose=o.onClose;shown.opens++;return true;};
  p.Window.inspectorMode=()=>shown.mode;p.Window.inspectorOpen=()=>Boolean(shown.mode);
  p.Window.openedBy=(a,v)=>shown.by?.[0]===a&&shown.by?.[1]===v;
  p.Window.setInspectorBody=body=>{shown.body=String(body);};
  p.Window.closeInspector=()=>{const onClose=shown.onClose;Object.assign(shown,{mode:null,by:null,onClose:null});onClose?.();return true;};
  p.Window.closeDetail=()=>{};p.LiveResearch.ready=()=>{};
  p.readRoute();
  return {c,p,shown,dialog,nodes,requests,moves,toasts,renders,checkpoint:name=>{checkpoint=clone(phase(name));},stand:value=>{checkpoint=clone(value);},feed:name=>p.LiveActivity.absorbPage(clone(phase(name).activity)),
    setNarrative:value=>{overrideNarrative=value;},setDecisions:value=>{overrideDecisions=value;},
    hold:route=>{let release;const held={promise:new Promise(r=>{release=r;}),entered:false,release:()=>release()};gates.set(route,held);return held;},
    connect:async()=>{await p.Data.connect();assert.equal(p.Data.workspaceStatus,'ready',p.Data.workspaceError);await settle();},
    boot:()=>{for(const owner of [p.Window,p.Geometry,p.Events,p.LiveViews,p.LiveTasks,p.LiveWorkspace])owner.bind=()=>{};script('boot.js').runInContext(c);}};
}
function q(ctx){return new URLSearchParams(ctx.c.location.hash.slice(1));}
function followed(ctx){assert.equal(q(ctx).get('follow'),scope,'the exact Goal remains followed');assert.equal(ctx.p.LiveActivity.state().following,scope);}
async function manual(ctx,page='history'){await ctx.p.dispatchAction('go',page);await settle();assert.equal(ctx.p.app.page,page);assert.equal(q(ctx).get('follow'),scope);assert.equal(q(ctx).get('follow_paused'),'1');assert.equal(ctx.p.LiveActivity.state().paused,scope);}
// Today pressed, as its entry is.
async function today(ctx){ctx.p.LiveActivity.comeBack();await ctx.c.navigate('overview');await settle();}
const checks=[];
async function check(name,fn){await fn();checks.push(name);}
(async()=>{
  await check('actual checkpoints open progress, Factor, Portfolio, a person decision and published review',async()=>{
    const ctx=context(phase('running'));await ctx.connect();
    await until(()=>ctx.shown.by?.[1]===fixture.factor,'the running attributed Task inspector opens');
    assert.equal(ctx.shown.mode,'task');followed(ctx);
    const opens=ctx.shown.opens;ctx.feed('running');await settle();assert.equal(ctx.shown.opens,opens,'the same Task state does not reopen');
    ctx.checkpoint('factor');ctx.feed('factor');
    await until(()=>ctx.p.app.page==='factor'&&q(ctx).get('study')===fixture.factor,'the finished Factor opens its actual reader');
    await settle();assert.equal(ctx.p.LiveStudy.routeContext('factor').study,fixture.factor);followed(ctx);
    const readCount=ctx.requests.filter(v=>v.startsWith('/api/experiments/readback')).length;
    ctx.feed('factor');await settle();assert.equal(ctx.requests.filter(v=>v.startsWith('/api/experiments/readback')).length,readCount,'unchanged completion opens once');
    ctx.checkpoint('portfolio');ctx.feed('portfolio');
    await until(()=>ctx.p.app.page==='portfolio'&&ctx.p.app.book===fixture.portfolio,'the finished Portfolio opens its exact book');await settle();followed(ctx);
    ctx.checkpoint('decision');ctx.feed('decision');
    await until(()=>ctx.p.app.page==='issues'&&q(ctx).get('page')==='issues','the actual attributed data decision opens the page of the prices in doubt');
    assert.ok(ctx.p.Data.decisions().some(v=>v.case_token===fixture.case_token&&v.waits_on==='PERSON'&&v.goal_ids.includes(fixture.goal_id)));followed(ctx);
    ctx.checkpoint('review');ctx.feed('review');
    await until(()=>q(ctx).get('review_publication')===fixture.publication,'the published CRO review opens its exact publication');await settle();ctx.p.LiveViews.page();await settle();ctx.p.LiveViews.page();await settle();
    for(const [key,value]of Object.entries(fixture.book))assert.equal(JSON.parse(q(ctx).get('review_selector'))[key],value);
    assert.equal(ctx.requests.filter(v=>v.startsWith('/api/workbench/review?')).length,1,'the verdict page read its pinned publication once');assert.ok(!ctx.requests.some(v=>v.startsWith('/api/evidence-cro?')),'the review desk is not read behind the verdict');followed(ctx);
  });
  await check('paused following retains moving rows and closing preserves the recorded Task',async()=>{
    const ctx=context(phase('running'));await ctx.connect();await until(()=>ctx.shown.by?.[1]===fixture.factor,'progress opened');
    await manual(ctx);ctx.feed('running');await settle();assert.equal(ctx.p.app.page,'history');
    const {t,durationOf}=ctx.p,rows=[],verbs=[];
    ctx.c.runRow=(run,options)=>{rows.push({run,options});return '';};ctx.c.btn=(word,action,value)=>{verbs.push({word,action,value});return '';};
    assert.equal(ctx.p.LiveActivity.followWord(),t('Following paused'));assert.notEqual(ctx.p.LiveActivity.followWord(),t('Following latest'));
    ctx.p.LiveTasks.currentGroup();await settle();rows.length=verbs.length=0;ctx.p.LiveTasks.currentGroup();
    const owner=ctx.p.Data.tasks().find(v=>v.task_id===fixture.factor),recordedDuration=durationOf(owner);
    assert.deepEqual(rows.map(v=>v.run.id),[fixture.factor]);assert.equal(rows[0].run.current,owner.current_stage);assert.equal(rows[0].run.state,owner.lifecycle);assert.equal(durationOf(rows[0].run.object),recordedDuration);
    assert.equal(rows[0].options.pinned,true);
    const slot=element();ctx.nodes.set('#currentWork',slot);let writes=0;ctx.c.fillStackSlot=target=>{writes++;target.innerHTML='normalized SVG';};
    ctx.p.LiveTasks.paintActivity();ctx.p.LiveTasks.paintActivity();assert.equal(writes,1);
    ctx.nodes.delete('#currentWork');
    await ctx.p.dispatchAction('task',fixture.factor);await settle();assert.equal(ctx.shown.by?.[1],fixture.factor);
    ctx.p.LiveTasks.close();assert.equal(ctx.shown.mode,null);assert.equal(ctx.p.LiveTasks.selected(),null);assert.equal(ctx.p.Data.tasks().find(v=>v.task_id===fixture.factor).lifecycle,owner.lifecycle);
    rows.length=0;ctx.c.Date=class extends Date{static now(){return 9999999999999;}};ctx.p.LiveTasks.currentGroup();
    assert.deepEqual(rows.map(v=>v.run.id),[fixture.factor]);assert.equal(durationOf(rows[0].run.object),recordedDuration);
    await ctx.p.dispatchAction('task',fixture.factor);await settle();assert.equal(ctx.shown.by?.[1],fixture.factor);
    const address=ctx.c.location.hash,badGoal=clone(phase('factor').narrative);badGoal.goal.goal_id='not-the-followed-goal';ctx.setNarrative(badGoal);
    ctx.checkpoint('factor');ctx.feed('factor');await settle();assert.equal(ctx.c.location.hash,address);assert.ok(String(ctx.p.LiveActivity.section()).includes('goal.not_found'));assert.equal(ctx.toasts.filter(v=>v==='goal.not_found').length,1);
    ctx.feed('factor');await settle();assert.equal(ctx.toasts.filter(v=>v==='goal.not_found').length,1);ctx.setNarrative(null);ctx.feed('factor');await settle();assert.ok(!String(ctx.p.LiveActivity.section()).includes('goal.not_found'));rows.length=0;ctx.p.LiveTasks.currentGroup();assert.deepEqual(rows,[]);
    await today(ctx);assert.equal(ctx.p.app.page,'overview','what had ended is Today\'s to say');followed(ctx);assert.ok(!q(ctx).has('follow_paused'));
    ctx.checkpoint('portfolio');ctx.feed('portfolio');await until(()=>ctx.p.app.page==='portfolio','and what comes next moves the page again');
  });
  await check('a late result cannot move a manually chosen page',async()=>{
    const ctx=context(phase('running'));await ctx.connect();await until(()=>ctx.shown.by?.[1]===fixture.factor,'running Task opened');
    const held=ctx.hold('/api/experiments/readback');ctx.checkpoint('factor');ctx.feed('factor');await until(()=>held.entered,'the actual final reader is held');
    await manual(ctx);const address=ctx.c.location.hash;held.release();await settle();
    assert.equal(ctx.p.app.page,'history');assert.equal(ctx.c.location.hash,address,'the late answer changes no manual address');
  });
  await check('a newer Task checkpoint rejects a held older Goal narrative',async()=>{
    const ctx=context(phase('running')),held=ctx.hold('/api/goals/narrative');
    const connecting=ctx.connect();await until(()=>held.entered,'the real running Goal narrative is held before acceptance');
    ctx.checkpoint('factor');ctx.feed('factor');await settle();held.release();await connecting;await settle();
    assert.equal(ctx.shown.opens,0,'the captured old running narrative cannot open an inspector after the finished event');
    assert.equal(ctx.p.app.page,'overview','a late old narrative opens no obsolete page');
    ctx.feed('factor');await until(()=>ctx.p.app.page==='factor'&&q(ctx).get('study')===fixture.factor,'the next existing heartbeat opens the exact finished Factor');
    followed(ctx);
  });
  for(const busy of ['typing','dialogOpen'])await check('following waits during '+busy,async()=>{
    const ctx=context(phase('factor'),{[busy]:true});await ctx.connect();ctx.feed('factor');await settle();
    assert.equal(ctx.p.app.page,'overview');assert.equal(ctx.shown.opens,0,'no inspector replaces the busy surface');
    ctx.c.document.activeElement=null;ctx.dialog.open=false;ctx.feed('factor');
    await until(()=>ctx.p.app.page==='factor','the pending checkpoint opens when the busy surface is released');
  });
  await check('only exactly attributed person decisions are opened',async()=>{
    const checkpoint=phase('decision'),stop=checkpoint.decisions.find(v=>v.task_id===fixture.blocked);
    assert.ok(stop,'the producer supplies its actual blocked decision');
    const none=clone(checkpoint.narrative);none.record.tasks=[];
    const ctx=context(checkpoint,{narrative:none,decisions:[{...stop,waits_on:'AGENT'},{...stop,goal_ids:['unrelated-goal'],waits_on:'PERSON'}]});await ctx.connect();ctx.feed('decision');await settle();
    assert.equal(ctx.shown.opens,0,'AGENT and other-Goal decisions never navigate');assert.equal(ctx.p.app.page,'overview');
    const own=checkpoint.decisions.find(v=>v.case_token===fixture.agent_case_token);
    assert.equal(own.waits_on,'AGENT');assert.ok(own.goal_ids.includes(fixture.goal_id));
    const ownCtx=context(checkpoint,{narrative:none,decisions:[own]});await ownCtx.connect();ownCtx.feed('decision');await settle();
    assert.equal(ownCtx.shown.opens,0,'a data issue the agent settles itself opens nothing');assert.equal(ownCtx.p.app.page,'overview');assert.equal(ownCtx.moves.length,0);
    const legacy=clone(stop);delete legacy.waits_on;
    const legacyCtx=context(checkpoint,{narrative:none,decisions:[legacy]});await legacyCtx.connect();legacyCtx.feed('decision');
    await until(()=>legacyCtx.shown.by?.[1]===fixture.blocked,'an exact legacy decision with no waits_on is person-facing');
  });
  await check('a delayed exact person decision opens on the existing cadence without a new Goal or Task event',async()=>{
    const checkpoint=phase('decision'),none=clone(checkpoint.narrative);none.record.tasks=[];
    const person=checkpoint.decisions.find(v=>v.case_token===fixture.case_token);
    assert.equal(person.waits_on,'PERSON');assert.ok(person.goal_ids.includes(fixture.goal_id));
    // The initial owner answer is partial: the same real decision is temporarily absent.
    const partial=checkpoint.decisions.filter(v=>v!==person);
    const ctx=context(checkpoint,{narrative:none,decisions:partial});await ctx.connect();
    ctx.feed('decision');await settle();assert.equal(ctx.p.app.page,'overview');assert.equal(ctx.moves.length,0);
    const reads=ctx.requests.filter(v=>v.startsWith('/api/goals/narrative')).length;
    const taskState=JSON.stringify(ctx.p.Data.tasks());
    ctx.setDecisions(checkpoint.decisions);ctx.feed('decision');
    await until(()=>ctx.p.app.page==='issues'&&q(ctx).get('page')==='issues','the late owner answer opens the same exact Goal decision');await settle();
    assert.equal(JSON.stringify(ctx.p.Data.tasks()),taskState,'the Task lifecycle and hashes did not change');
    assert.equal(ctx.requests.filter(v=>v.startsWith('/api/goals/narrative')).length,reads,'no narrative event was needed');
    assert.ok(ctx.p.Data.decisions().some(v=>v.case_token===person.case_token&&v.goal_ids.includes(fixture.goal_id)));followed(ctx);
    const moves=ctx.moves.length;ctx.feed('decision');await settle();assert.equal(ctx.moves.length,moves,'an unchanged accepted decision opens once');
  });
  await check('prices past the newest research input stand beside the decisions: they open nothing, and nobody is asked',async()=>{
    // the dates of one kept real use on each host: Claude Code on 2026-12-10, Codex on 2026-12-15
    for(const [input_through,data_through] of [['2026-12-08','2026-12-09'],['2026-12-07','2026-12-15']]){
      const standing=[{kind:'INPUT_VERSION',goal_ids:[fixture.goal_id],research_input_id:'factor-development',input_through,data_through}];
      const ctx=context(phase('portfolio'),{decisions:[],standing});await ctx.connect();ctx.feed('portfolio');
      await until(()=>ctx.p.app.page==='portfolio'&&ctx.p.app.book===fixture.portfolio,'the followed work goes on to its result');await settle();followed(ctx);
      assert.equal(ctx.p.LiveViews.needs(),0);assert.ok(!ctx.moves.some(v=>String(v).includes('page=inputs')));
    }
  });
  await check('a Daily is paused by the update its own schedule names, never by one a person started',async()=>{
    // both run one operation and stop on one code: only the schedule's own record tells them apart
    const ctx=context(phase('running'));await ctx.connect();const kind='portfolio_public_watermark_advancement',judged='data.truth_review_required';
    const stopped=(task_id,more={})=>({task_id,task_kind:kind,lifecycle:'BLOCKED',latest_failure_code:judged,attention:{unresolved:true,resolution:'STOPPED'},...more});
    const schedule=(task_id,status='ENABLED_SERVICE_LIFETIME')=>({value:{status,last_attempts:task_id?{OTHER:{outcome:{status:'REFUSED'}},PACKAGE:{outcome:{status:'ADMITTED',task_id}}}:{}},refused:''});
    const held=(daily,...tasks)=>{ctx.p.Data.setTasks(tasks);return ctx.p.Data.dailyHeld(daily);};
    assert.equal(held(schedule('own'),stopped('own'),stopped('by-hand')),true,'the schedule names the stopped update');
    for(const [why,daily,...tasks] of [
      ['a person started the stopped one',schedule('own'),{...stopped('own'),lifecycle:'SUCCEEDED',latest_failure_code:'',attention:{unresolved:false}},stopped('by-hand')],
      ['the schedule has run nothing',schedule(''),stopped('by-hand')],['the schedule is off',schedule('own','DISABLED'),stopped('own')],
      ['it stopped for another reason',schedule('own'),stopped('own',{latest_failure_code:'research_update.inputs_incomplete'})],
      ['it is settled since',schedule('own'),stopped('own',{attention:{unresolved:false,resolution:'SUPERSEDED'}})],
    ])assert.equal(held(daily,...tasks),false,why);
    for(const [why,daily] of [['not read yet',{value:null,refused:''}],['refused',{value:null,refused:'store.lost'}],['refused after it had answered',{...schedule('own'),refused:'store.lost'}]])assert.equal(held(daily,stopped('own')),null,why);
  });
  await check('a finished reading of filings opens nothing: the review it is for opens once, as it is published',async()=>{
    const read=clone(phase('factor').narrative);read.record.tasks=[{task_id:fixture.factor,kind:'alternative_evidence.document_intelligence',state:'SUCCEEDED'}];
    const ctx=context(phase('factor'),{narrative:read,decisions:[]});await ctx.connect();ctx.feed('factor');await settle();
    assert.equal(ctx.p.app.page,'overview');assert.equal(ctx.shown.opens,0);assert.equal(ctx.moves.length,0);followed(ctx);
  });
  await check('legacy un-attributed Tasks are not guessed from the activity feed',async()=>{
    const none=clone(phase('factor').narrative);none.record.tasks=[];
    const ctx=context(phase('factor'),{narrative:none,decisions:[]});await ctx.connect();ctx.feed('factor');await settle();
    assert.equal(ctx.p.app.page,'overview');assert.equal(ctx.shown.opens,0);
  });
  /* The printed launch link follows the latest work: only a Task that runs moves the page, once, and never
   * after the reader chose a page, scrolled or typed. A named Goal's follow is the cases above. */
  const latest=(name,options={})=>context(phase(name),{address:'#page=overview&follow=latest',decisions:[],...options});
  const stayed=(ctx,why)=>{assert.equal(ctx.p.app.page,'overview',why);assert.equal(ctx.shown.opens,0,why);assert.equal(ctx.moves.length,0,why);};
  await check('the latest follow leaves a finished journey on Home, whatever finished or waits there',async()=>{
    for(const name of ['factor','portfolio','review']){
      const ctx=latest(name);await ctx.connect();ctx.feed(name);await settle();
      stayed(ctx,name+': finished work moves nobody');assert.equal(q(ctx).get('follow'),'latest');assert.ok(!q(ctx).has('follow_paused'),'nothing was refused, so nothing is paused');
      assert.ok(ctx.requests.some(v=>v.startsWith('/api/goals/narrative')),'the actual active Goal is read');
    }
    const waiting=latest('decision',{decisions:phase('decision').decisions,narrative:{...clone(phase('factor').narrative)}});await waiting.connect();waiting.feed('decision');await settle();
    stayed(waiting,'a question that waited before the page opened is Home\'s to say');
  });
  await check('the latest follow opens a running Task once and not again when it ends',async()=>{
    const ctx=latest('running');await ctx.connect();await until(()=>ctx.shown.by?.[1]===fixture.factor,'the running Task opens');
    assert.equal(ctx.shown.opens,1);ctx.checkpoint('factor');ctx.feed('factor');await settle();
    assert.equal(ctx.p.app.page,'overview','the Task that moved the page once does not move it again');assert.equal(ctx.shown.opens,1);assert.equal(q(ctx).get('follow'),'latest');
    ctx.setDecisions(phase('decision').decisions);ctx.checkpoint('decision');ctx.feed('decision');
    await until(()=>ctx.p.app.page==='issues'&&q(ctx).get('page')==='issues','a first use it follows still brings the person its question');
  });
  for(const [act,does] of [['chose a page',ctx=>ctx.p.dispatchAction('go','history')],['scrolled or typed',ctx=>ctx.p.LiveActivity.acted()]])await check('the latest follow moves nobody who '+act,async()=>{
    // Labelled absence before the work starts; the Task that runs afterwards and its events are real.
    const quiet=clone(phase('running'));quiet.tasks=[];quiet.narrative.record.tasks=[];quiet.activity={...quiet.activity,items:[],tasks:{}};
    const ctx=context(quiet,{address:'#page=overview&follow=latest',decisions:[]});await ctx.connect();ctx.p.LiveActivity.absorbPage(clone(quiet.activity));await settle();
    await does(ctx);await settle();const page=ctx.p.app.page,address=ctx.c.location.hash;
    ctx.checkpoint('running');ctx.feed('running');await settle();
    assert.equal(ctx.p.app.page,page);assert.equal(ctx.shown.opens,0,'the running Task leaves the page alone');
    assert.equal(q(ctx).get('page'),new URLSearchParams(address.slice(1)).get('page'));assert.equal(ctx.p.LiveActivity.state().paused,'latest');
    await today(ctx);ctx.feed('running');await settle();assert.equal(ctx.p.app.page,'overview','Today pressed comes back to Today, whatever runs');assert.equal(ctx.shown.opens,0);assert.equal(ctx.p.LiveActivity.state().following,'latest','and follows again');assert.ok(!q(ctx).has('follow_paused'));
  });
  await check('an act while the latest answer is still being read keeps the page',async()=>{
    const ctx=latest('running'),held=ctx.hold('/api/goals/narrative'),connecting=ctx.connect();await until(()=>held.entered,'the narrative is held');
    ctx.p.LiveActivity.acted();held.release();await connecting;await settle();stayed(ctx,'the late answer moves nobody');
  });
  await check('the latest follow leaves work that only waits for its place on Home, and its question',async()=>{
    const queued=clone(phase('running'));queued.tasks[0].lifecycle='QUEUED';for(const task of queued.narrative.record.tasks)task.state='QUEUED';
    for(const decisions of [[],phase('decision').decisions]){const ctx=context(queued,{address:'#page=overview&follow=latest',decisions});await ctx.connect();await settle();stayed(ctx,'a queued Task has not started');}
    const ctx=context(queued,{address:'#page=overview&follow=latest',decisions:[]});await ctx.connect();await settle();
    ctx.checkpoint('running');ctx.feed('running');await until(()=>ctx.shown.by?.[1]===fixture.factor,'it opens once it runs');
  });
  for(const [last,options] of [['/api/tasks/recovery',{}],['/api/research-history',{decisions:[{...phase('decision').decisions.find(v=>v.case_token===fixture.case_token),review_publication_hash:fixture.publication}]}]])await check('an act while an opening\'s last read is out keeps the page: '+last,async()=>{
    // The opening has begun: the Task's record, or the History a review's question needs, is still being read.
    const quiet=clone(phase('running'));quiet.tasks=[];quiet.narrative.record.tasks=[];quiet.activity={...quiet.activity,items:[],tasks:{}};
    const ctx=context(quiet,{address:'#page=overview&follow=latest',...{decisions:[],...options}});await ctx.connect();ctx.p.LiveActivity.absorbPage(clone(quiet.activity));await settle();stayed(ctx,'nothing runs yet');
    ctx.checkpoint('running');const judged=ctx.hold('/api/decisions');ctx.feed('running');await until(()=>judged.entered,'the follow is about to judge');
    const held=ctx.hold(last);judged.release();await until(()=>held.entered,'the opening reads '+last);
    ctx.p.LiveActivity.acted();held.release();await settle();stayed(ctx,'its late answer moves nobody');
    ctx.feed('running');await settle();assert.equal(ctx.p.LiveActivity.state().paused,'latest','the next beat pauses it');stayed(ctx,'and still moves nobody');
  });
  await check('a followed PLAN settles its panel while the person types in the Lab',async()=>{
    const plan={kind:'PLAN_PREVIEW',plan_hash:hash,study_kind:'factor.screening-development',previewed_by:'HUMAN',waits_on:'PERSON',goal_ids:[fixture.goal_id]};
    const ctx=context(phase('running'),{decisions:[plan]}),held=ctx.hold('/api/experiments/preview');
    const connecting=ctx.connect();await until(()=>held.entered,'the Lab reads the followed PLAN');
    assert.equal(ctx.p.app.page,'lab');assert.equal(ctx.p.LiveResearch.shared().loading,true);
    ctx.c.document.activeElement={matches:()=>true};held.release();await connecting;await settle();
    const lab=ctx.p.LiveResearch;assert.equal(lab.shared().loading,false,'the panel says what came');assert.equal(lab.shared().body.plan_hash,hash);assert.equal(lab.closeReader(),false,'nothing opened over the editor');
    ctx.c.document.activeElement=null;ctx.feed('running');await settle();assert.equal(lab.closeReader(),false,'nor once they stop typing');assert.equal(lab.shared().loading,false);
  });
  await check('the latest follow brings a question only of the Goal whose work moved the page',async()=>{
    const ctx=latest('running');await ctx.connect();await until(()=>ctx.shown.by?.[1]===fixture.factor,'the first Goal\'s Task opens');
    const other=clone(phase('decision')),id='another-goal';other.listing.current_goal={...other.listing.current_goal,goal_id:id};other.narrative.goal.goal_id=id;other.narrative.record.tasks=[];
    ctx.p.LiveTasks.close();ctx.setDecisions(other.decisions.map(v=>({...v,goal_id:id,goal_ids:[id]})));ctx.stand(other);ctx.feed('decision');await settle();
    assert.ok(ctx.requests.some(v=>v.endsWith('goal_id='+id)),'the Goal that became current is read');
    assert.equal(ctx.p.app.page,'overview','its waiting question is Home\'s to say');assert.equal(ctx.moves.length,0);
  });
  await check('a paused launch address keeps its declared meaning',async()=>{
    const paused=context(phase('factor'),{address:'#page=history&follow='+scope+'&follow_paused=1'});await paused.connect();paused.feed('factor');await settle();
    assert.equal(paused.p.app.page,'history');assert.equal(paused.p.LiveActivity.state().paused,scope);assert.equal(paused.shown.opens,0);
  });
  await check('bare followed launches start Home, then follow a newly attributed Task',async()=>{
    // Labelled absence transport fixture; the later Goal/Task checkpoint and events are real.
    const empty=clone(phase('running'));empty.listing={goals:[]};empty.tasks=[];empty.decisions=[];
    empty.activity={...empty.activity,items:[],tasks:{}};
    const none=clone(empty.narrative);none.record.tasks=[];
    const exact=context(empty,{address:'#follow='+scope,narrative:none}),session=exact.hold('/api/session');exact.boot();
    await until(()=>session.entered,'boot starts the real workspace read');
    assert.equal(exact.p.Data.workspaceStatus,'loading');assert.equal(exact.renders[0],'overview','the first paint is Home while workspace facts are still unknown');
    exact.c.window.AlphaLattice.setLocale('en');
    assert.equal(exact.p.app.page,'overview');assert.equal(q(exact).get('page'),'overview','an early language preference cannot pin the Host default History');
    session.release();await until(()=>exact.p.Data.workspaceStatus==='ready','the held session connects');await settle();
    assert.equal(exact.p.app.page,'overview');assert.equal(q(exact).get('page'),'overview');followed(exact);
    assert.equal(exact.shown.opens,0,'a Goal with no Task or person decision stays on Home');
    const ctx=context(empty,{address:'#follow=latest'});ctx.boot();await until(()=>ctx.p.Data.workspaceStatus==='ready','the bare latest launch connects');await settle();
    ctx.p.LiveActivity.absorbPage(clone(empty.activity));await settle(); // establish the owner's initial feed epoch
    const reads=ctx.requests.filter(v=>v==='/api/goals').length;
    assert.ok(reads,'latest checks the actual Goal owner even before a Goal exists');
    for(let i=0;i<2;i++){ctx.p.LiveActivity.absorbPage(clone(empty.activity));await settle();}
    assert.equal(ctx.p.app.page,'overview');assert.equal(ctx.shown.opens,0);assert.equal(ctx.moves.length,0,'an empty Goal list makes no navigation');
    assert.equal(ctx.requests.filter(v=>v==='/api/goals').length,reads,'unchanged quiet heartbeats do not reread the Goal list');
    assert.ok(!ctx.requests.some(v=>v.startsWith('/api/goals/narrative')),'no unknown Goal is opened or guessed');
    ctx.checkpoint('running');ctx.feed('running');
    await until(()=>ctx.shown.by?.[1]===fixture.factor,'new real Task events release the empty heartbeat and open their attributed Task');
    assert.equal(ctx.shown.mode,'task');assert.equal(ctx.p.LiveActivity.state().following,'latest');assert.equal(q(ctx).get('follow'),'latest');
    const opens=ctx.shown.opens;ctx.feed('running');await settle();assert.equal(ctx.shown.opens,opens,'the newly followed state opens once');
  });
  await check('a visit that names no page opens the entry last left, after what the workspace waits for',async()=>{
    const empty=clone(phase('running'));empty.listing={goals:[]};empty.tasks=[];empty.decisions=[];empty.activity={...empty.activity,items:[],tasks:{}};
    const visit=async(left,mode)=>{const ctx=context(empty,{address:'',mode});if(left)vm.runInContext(`savePreference('entry',${JSON.stringify(left)})`,ctx.c);
      ctx.boot();const first=ctx.renders[0];await until(()=>ctx.p.Data.workspaceStatus==='ready','the visit connects');await settle();return [first,ctx.p.app.page,q(ctx).get('list')||''];};
    assert.deepEqual(await visit(''),['overview','overview','']);assert.deepEqual(await visit('today'),['overview','overview','']);
    assert.deepEqual(await visit('strategies'),['strategies','strategies','']);assert.deepEqual(await visit('requests'),['requests','requests','']);
    for(const gone of ['holdings','record'])assert.deepEqual(await visit(gone),['overview','overview',''],'an entry that is no more opens Today');
    assert.deepEqual(await visit('review'),['overview','overview',''],'Review waits on Today, which says why, while no day is read');
    assert.deepEqual((await visit('strategies','UPGRADE')).slice(1),['upgrade',''],'an upgrade that waits comes before the entry');
  });
  await check('Review asked for before the day is read opens that day\'s review, never another',async()=>{
    const selector={position_basis:'CONDITIONAL_ESTIMATE',update_task_id:'task-of-the-day',update_publication_hash:'blake3:'+hash};
    const opened=async day=>{const ctx=context(phase('running'),{address:'#page=overview&open=review',day});await ctx.connect();
      const depth=ctx.moves.length;ctx.p.Data.today();assert.equal(ctx.p.app.page,'overview','the page that reads the day holds the place');await settle();
      assert.equal(ctx.moves.length,depth,'the review takes the place of the wait, so Back passes it');return [ctx.p.app.page,q(ctx)];};
    const said={status:'TODAY',date:'2026-12-14',selector},reviewed={at:'2026-12-14T12:00:00Z',publication:'blake3:'+'b'.repeat(64)};
    for(const [day,page,names] of [
      [{...said,reviewed},'evidence',{review_publication:reviewed.publication,review_selector:JSON.stringify(selector)}],
      [{...said,reviewed,committee:{native_session_id:'desk',update_task_id:selector.update_task_id}},'evidence',{review_publication:reviewed.publication,review_selector:JSON.stringify(selector)}], // whoever met on it
      [said,'evidence',{review_selector:JSON.stringify(selector),review_publication:null}],
      [{status:'NO_BOOK',date:null},'evidence',{review_selector:null,review_publication:null}], // no day at all: Review's own page says there is no review
      [{status:'NO_BOOK',date:'2026-12-12'},'overview',{open:'review'}], // a day named that held nothing says so, with the way to the latest
    ]){const [at,address]=await opened(day);assert.equal(at,page);for(const [key,value] of Object.entries(names))assert.equal(address.get(key),value,page+' '+key);}
  });
  const DAY={position_basis:'CONDITIONAL_ESTIMATE',update_task_id:'task-of-the-day',update_publication_hash:'blake3:'+hash},REVIEW='blake3:'+'c'.repeat(64);
  await check('the report asked for before the day is read opens that day\'s report, reviewed or not',async()=>{
    for(const reviewed of [null,{at:'2026-12-14T12:00:00Z',publication:REVIEW}]){
      const ctx=context(phase('running'),{address:'#page=overview&open=report',day:{status:'TODAY',date:'2026-12-14',selector:DAY,reviewed}});await ctx.connect();ctx.p.Data.today();await settle();
      assert.equal(ctx.p.app.page,'report');assert.deepEqual(JSON.parse(q(ctx).get('review_selector')),DAY);assert.equal(q(ctx).get('review_publication'),reviewed?REVIEW:null);}
  });
  // The Goal's own record once it completed: its references name the review over one update's positions.
  const finished=()=>{const at=clone(phase('review'));at.narrative.goal.state='COMPLETE';
    at.narrative.goal.references=[{reference_id:'positions',request:{operation:'RESEARCH_UPDATE_READBACK',task_id:DAY.update_task_id}},{reference_id:'review',request:{operation:'EVIDENCE_CRO_EXPORT',...DAY,review_publication_hash:REVIEW}}];return at;};
  const reported=ctx=>{assert.equal(ctx.p.app.page,'report');assert.deepEqual(JSON.parse(q(ctx).get('review_selector')),DAY);assert.equal(q(ctx).get('review_publication'),REVIEW);assert.equal(ctx.p.LiveActivity.reportReady(),false);};
  await check('a completed Goal opens its report on the page its link follows, once',async()=>{
    const ctx=context(finished());await ctx.connect();await settle();reported(ctx);followed(ctx);
    await ctx.p.dispatchAction('go','overview');await settle();const depth=ctx.moves.length;ctx.feed('review');await settle();
    assert.equal(ctx.p.app.page,'overview');assert.equal(ctx.moves.length,depth,'a report once opened brings nobody back');
  });
  await check('a completed Goal tells a reader who went elsewhere that its report is ready, and moves nobody',async()=>{
    for(const does of [ctx=>ctx.p.dispatchAction('go','history'),ctx=>ctx.p.LiveActivity.acted()]){
      const ctx=context(phase('running'));await ctx.connect();await settle();ctx.p.LiveTasks.close();await does(ctx);await settle();const page=ctx.p.app.page,address=ctx.c.location.hash;
      assert.equal(ctx.p.LiveActivity.reportReady(),false);ctx.stand(finished());ctx.feed('review');await settle();
      assert.equal(ctx.p.app.page,page);assert.equal(ctx.c.location.hash,address);assert.equal(ctx.p.LiveActivity.reportReady(),true,'the top row says the report is ready');
      await ctx.p.dispatchAction('day-report-ready','');await settle();reported(ctx);
    }
  });
  await check('the latest follow opens the report of the Goal whose work moved the page, never of one that had finished',async()=>{
    const old=context(finished(),{address:'#page=overview&follow=latest'});await old.connect();old.feed('review');await settle();stayed(old,'yesterday\'s report is Home\'s to offer');assert.equal(old.p.LiveActivity.reportReady(),false);
    const ctx=latest('running');await ctx.connect();await until(()=>ctx.shown.by?.[1]===fixture.factor,'its running Task opens');ctx.p.LiveTasks.close();
    ctx.stand(finished());ctx.feed('review');await until(()=>ctx.p.app.page==='report','then its report');reported(ctx);
  });
  await check('a day\'s row in History opens that day\'s report; the same record elsewhere keeps its page',async()=>{
    const rows=[{entry_id:'update:'+DAY.update_publication_hash,kind:'CONTINUOUS_UPDATE',status:'SUCCEEDED',task_id:DAY.update_task_id,recorded_at:'2026-12-14T04:00:00Z',final_delivery:true,positions_session:'2026-12-14',book:DAY}];
    const ctx=context(phase('factor'),{address:'#page=history'});await ctx.connect();
    const known=ctx.p.Data.history;ctx.p.Data.history=()=>rows.map(raw=>({id:raw.entry_id,raw}));
    await ctx.p.dispatchAction('history-open',rows[0].entry_id);await settle();ctx.p.Data.history=known;
    assert.equal(ctx.p.app.page,'report');assert.deepEqual(JSON.parse(q(ctx).get('review_selector')),DAY);
  });
  async function transportTask(kind){
    const ctx=context(phase('factor'),{address:'#page=overview&follow='+scope+'&follow_paused=1'});await ctx.connect();
    // Only the advertised transport kind changes. Recovery remains the real owner record.
    ctx.p.Data.setTasks(ctx.p.Data.tasks().map(v=>v.task_id===fixture.factor?{...v,task_kind:kind}:v));
    return ctx;
  }
  await check('an advertised data-update result opens exactly its Data update',async()=>{
    const ctx=await transportTask('workspace_data_update');
    assert.equal(await ctx.p.LiveTasks.openResult(fixture.factor),true);
    assert.equal(ctx.p.app.page,'data');assert.equal(q(ctx).get('update'),fixture.factor);
    assert.equal(ctx.dialog.open,false,'opening the result requires no invented confirmation');
    assert.equal(ctx.shown.opens,0);assert.equal(q(ctx).get('follow_paused'),'1');
  });
  await check('an advertised input capture resolves its exact Task to the binding version',async()=>{
    const ctx=await transportTask('research_input_capture');
    assert.equal(await ctx.p.LiveTasks.openResult(fixture.factor),true);
    assert.equal(ctx.p.app.page,'inputs');assert.equal(q(ctx).get('version'),hash);
    assert.deepEqual(ctx.requests.filter(v=>v.startsWith('/api/research-inputs/readback?')),['/api/research-inputs/readback?task_id='+fixture.factor]);
    assert.equal(ctx.dialog.open,false);assert.equal(ctx.shown.opens,0);
  });
  await check('an advertised evidence Task uses its real recovery without inventing a book',async()=>{
    const ctx=await transportTask('alternative_evidence.document_intelligence');
    await ctx.p.LiveTasks.openResult(fixture.factor);
    assert.equal(ctx.p.app.page,'handoff');assert.equal(q(ctx).get('work'),fixture.factor);
    assert.equal(q(ctx).get('review_selector'),null);assert.equal(q(ctx).get('review_publication'),null);
    const facts=ctx.p.LiveReview.facts();assert.equal(facts.work.book,null);
    assert.equal(facts.unresolved.view.task_kind,phase('factor').recoveries[fixture.factor].task_kind,'the original producer recovery remains authoritative');
    assert.ok(ctx.requests.some(v=>v==='/api/tasks/recovery?task_id='+fixture.factor));
    assert.equal(ctx.dialog.open,false);
  });
  await check('a late advertised evidence recovery cannot replace a manual page',async()=>{
    const ctx=await transportTask('alternative_evidence.document_intelligence'),held=ctx.hold('/api/tasks/recovery');
    const opening=ctx.p.LiveTasks.openResult(fixture.factor);await until(()=>held.entered,'the actual evidence recovery reader is held');
    await manual(ctx);const address=ctx.c.location.hash;held.release();assert.equal(await opening,false);await settle();
    assert.equal(ctx.p.app.page,'history');assert.equal(ctx.c.location.hash,address);assert.equal(ctx.dialog.open,false);
  });
  await check('an unknown no-result kind opens the ordinary original Task inspector',async()=>{
    const ctx=await transportTask('qa_unknown_transport_kind');
    assert.equal(await ctx.p.LiveTasks.openResult(fixture.factor),true);
    assert.equal(ctx.shown.mode,'task');assert.equal(ctx.shown.by?.[1],fixture.factor);
    assert.equal(q(ctx).get('task'),fixture.factor);assert.equal(ctx.dialog.open,false);
    assert.ok(ctx.shown.body.includes(fixture.factor),'the inspector holds the original exact Task');
    assert.ok(ctx.requests.some(v=>v==='/api/tasks/recovery?task_id='+fixture.factor));
  });
  console.log(JSON.stringify({holder:'workbench_goal_follow',checks:checks.length,proof:'Task checkpoints and activity/Goal attribution through actual UI consumers; labelled scientific transport fixtures',names:checks}));finish();
})().catch(error=>{console.error(error.stack);process.exitCode=1;});

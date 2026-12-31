// The component library's constants and the parameters the build hands the scripts, for a
// harness context: read from
// the source itself -- the marked section of components.js and design/parameters.json -- so a
// context carries the product's values, never a copy of them.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const catalog = '../../src/alphalattice/interface/local_application/message_catalog.cjs';
const messages = fs.existsSync(path.join(__dirname, catalog)) ? require(catalog) : () => ({});
let appWords;
function declaredAppWords() {
  if (appWords) return appWords;
  const supplied = process.env.ALPHALATTICE_TEST_APP_WORDS;
  if (supplied) return appWords = JSON.parse(supplied);
  const project = path.resolve(__dirname, '..', '..');
  const local = path.join(project, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  const python = fs.existsSync(local) ? local : (process.env.PYTHON || 'python');
  const printed = require('node:child_process').execFileSync(python, ['-B', '-c',
    'import json; from scripts.build_local_web_ui import app_words; print(json.dumps(app_words()))'],
    {cwd: project, encoding: 'utf8', timeout: 10000});
  return appWords = JSON.parse(printed);
}

// Create each harness context in one place; only an explicit app directory adds library defaults.
library.context = function(c, appDir) {
  c.DATA_PAGES ??= new Set(['portfolio', 'compare']); // the book's pages, for a harness that leaves the router out
  c.TOOL_PAGES ??= []; // the tools' pages, for a harness that leaves their list out
  const context = vm.createContext(arguments.length === 1 ? c : library.into(c, appDir));
  for (const [owner, file] of [['CommitteeAgenda','live-committee.js'],['ReviewPositions','review-positions.js']])
    if (appDir && fs.existsSync(path.join(appDir,file)) && !vm.runInContext(`typeof ${owner} !== 'undefined'`, context))
      vm.runInContext(fs.readFileSync(path.join(appDir, file), 'utf8'), context);
  return context;
};
// The shared pieces of a page, for a harness that reads words and actions alone.
library.board = {title:(name,state='',end='')=>`TITLE(${name}|${state}|${end})`,rooms:(label,all,now,body)=>`ROOMS(${all.map(x=>x.page+(x.page===now?'*':'')+(x.waits?'='+x.waits:'')).join(',')})${body}`,
  card:(key,{name,value='',note='',tools=''},body='')=>`CARD(${key}|${name}|${value}|${note}|${tools})${body}`,held:()=>'HELD',none:words=>`NONE(${words})`,state:(key,word)=>word};
// These pure renderers retain the formats their callers assert, including meaningful spaces.
library.stubs = {
  empty: ()=>'',
  label: label=>label,
  labelSpace: l=>l+' ',
  buttonHeldReason: (l,a,v,cls,off)=>'<'+a+':'+v+(off?' off='+off:'')+'>{'+l+'} ',
  buttonHeld: (l,a,v,cls,off)=>'<'+a+':'+v+(off?' off':'')+'>{'+l+'} ',
  buttonFields: (l,a,v,cls,reason)=>`[${l}|${a}|${v}|${reason||''}]`,
  headingTextSpace: (n,m,a)=>n+' '+m+' '+a+' ',
  headingText: (n,m,a)=>n+' '+m+' '+a,
  headingTitleSpace: (title)=>'HEAD('+title+') ',
  headingNameMeta: (name,meta)=>name+String(meta||''),
  headingStateFields: (n,meta,actions,state)=>'HEAD('+n+'|'+meta+'|'+actions+'|'+(state||'')+') ',
  headingSubject: (name,meta,actions,state,tools,details={})=>`<header class="object-header"><h1${details.headingId?` id="${details.headingId}"`:''}>${name}</h1>${state||''}${meta||''}${actions||''}</header>`+(details.subject?`<div class="object-subject">${details.subject}</div>`:''),
  subjectSelected: (label,id,choices,o={})=>label+' '+choices.map(ch=>{const [v,l]=Array.isArray(ch)?ch:[ch.value,ch.title];return '('+(v===o.selected?'*':'')+l+')';}).join(''),
  subjectListed: (label,id,choices,o={})=>label+' '+choices.map(ch=>{const [,l]=Array.isArray(ch)?ch:[ch.value,ch.title];return '('+l+')';}).join(''),
  subjectPicker: (label,id,choices,o={})=>`<picker id="${id}">`+choices.map(c=>`<button data-value="${c.value}" aria-selected="${c.value===o.selected}">${c.title}<small>${c.meta||''}</small></button>`).join('')+'</picker>',
};

function library(appDir) {
  const source = JSON.parse(fs.readFileSync(path.join(appDir, '..', '..', 'design', 'parameters.json'), 'utf8'));
  const BREAKPOINTS = {};
  for (const [kind, body] of Object.entries(source.breakpoints || {})) {
    if (kind === 'about') continue;
    BREAKPOINTS[kind] = {};
    for (const [name, step] of Object.entries(body)) BREAKPOINTS[kind][name] = step.width ?? step.height;
  }
  const tokens = Object.assign({}, ...Object.values(source.groups).map((group) => group.tokens));
  const PARAMETER_VALUES = Object.fromEntries([...(source.scripts || []), ...(source.counts || [])].map((name) => [name, parseFloat(tokens[name].base)]).concat((source.tones || []).map((name) => [name, tokens[name].base]))); // a meaning's tone is a name
  const text = fs.readFileSync(path.join(appDir, 'components.js'), 'utf8');
  const from = text.indexOf("/* ---- the library's constants"), to = text.indexOf("/* ---- end of the library's constants ---- */");
  if (from < 0 || to < 0) throw Error("components.js: the library's constants are not marked");
  // the label table the build embeds, read from its one source
  const table = JSON.parse(fs.readFileSync(path.join(appDir, '..', '..', '..', '..', 'labels.json'), 'utf8'));
  const LABELS = Object.fromEntries(table.labels.map((l) => [l.id, {kind: l.kind, title: l.title, title_zh: l.title_zh, summary: l.summary, summary_zh: l.summary_zh}]));
  const context = {String, BREAKPOINTS, PARAMETER_VALUES};
  library.context(context);
  vm.runInContext(text.slice(from, to) + ';globalThis.out={SHORT,short,LIST_PAGE,LEGEND,LOBBY,param};', context);
  // Formal overlays on pre-bridge source retain the legacy-only context; retire with that base.
  return {...context.out, BREAKPOINTS, PARAMETER_VALUES, LABELS, MESSAGE_WORDS: messages(), MESSAGE_ONE: messages('one'), AGENT_APPS: declaredAppWords()};
}
// the Evidence library's builders: the marked section of components.js evaluated inside the
// harness's own context, so each builder composes that harness's stubs (html, btnAttrs, panel ...)
// and a builder moved into the library needs no copy in any harness
function builders(c, appDir) {
  const text = fs.readFileSync(path.join(appDir, 'components.js'), 'utf8');
  const from = text.indexOf('/* ---- the Evidence library'), to = text.indexOf('/* ---- end of the Evidence library ---- */');
  if (from < 0 || to < 0) throw Error('components.js: the Evidence library is not marked');
  const section = text.slice(from, to);
  const names = [...section.matchAll(/^(?:function\s+(\w+)|const\s+(\w+)\s*=)/gm)].map((m) => m[1] || m[2]);
  library.context(c);
  return vm.runInContext(`(() => {${section}; return {${names.join(',')}};})()`, c);
}
// The page chrome a lobby composes (law 136) from outside the library's sections: the first axis,
// every fact shown, no filter chips, nothing remembered; a harness that reads them keeps its own.
// The page stands at its top and moves nowhere, and a page's name is its short word.
const chrome = {
  lanePlace: () => ({x: 0, y: 0}), laneTo() {}, dockWord: (page) => page,
  readPreference: () => null, savePreference() {}, displayOptions: () => '', filterBar: () => '',
  displayState: (name, spec) => ({show: spec?.current?.show ?? (spec?.shows?.[0]?.[0] || ''), group: spec?.groupings?.[0]?.[0] || '', order: spec?.orderings?.[0]?.[0] || '', props: {}, density: 'comfortable'}),
  setDisplay: (name, patch) => ({...patch}),
  chipValues: (v) => (v ? String(v).split(',').filter(Boolean) : []),
};
// The Host's routes, from its own two tables in local_web_session.py: the session answer names them, and a
// page's `Data.route` turns an operation into its path by them -- a harness's Data stub gains the same
function hostRoutes() {
  const src = fs.readFileSync(path.join(__dirname, '..', '..', 'src', 'alphalattice', 'control', 'product_host', 'composition', 'local_web_session.py'), 'utf8');
  const routes = {};
  for (const name of ['OPERATION_ROUTES', 'HANDLED_OPERATION_ROUTES']) {
    const at = src.indexOf('\n' + name + ':'), end = src.indexOf('\n)\n', at);
    if (at < 0 || end < 0) throw Error('local_web_session.py: no ' + name + ' table');
    for (const m of src.slice(at, end).matchAll(/\(\s*"(GET|POST)",\s*"([^"]+)",\s*"([A-Z_]+)",?\s*\)/g)) routes[m[3]] = {method: m[1], path: m[2]};
  }
  return routes;
}
library.hostRoutes = hostRoutes;
// the context gains what it does not define itself (a harness may keep its own stub)
library.countedWords = (c, appDir) => {
  let words;
  const actual = () => words ??= library.words(appDir);
  c.count ??= (value) => actual().count(value);
  const text = c.t;
  if (typeof text === 'function') c.t = (key, vars) => {
    if (!Object.hasOwn(messages('one'), key)) return text(key, vars);
    const reader = actual();
    reader.I18N.set(c.I18N?.zh ? 'zh-CN' : 'en');
    return reader.t(key, vars);
  };
};

library.into = (c, appDir) => {
  library.countedWords(c, appDir);
  c.unsettled ??= (code, words) => String(code).startsWith('local_web.outcome_unknown') ? c.t('local_web.outcome_unknown.word') : words;
  if (!c.refusalParts) {
    const source = fs.readFileSync(path.join(appDir, 'components.js'), 'utf8');
    c.refusalParts = vm.runInNewContext(source.slice(source.indexOf('function refusalParts('), source.indexOf('function notRead(')) + ';refusalParts;');
  }
  if (!c.dataDecisionWords) {
    const source = fs.readFileSync(path.join(appDir,'data.js'),'utf8');
    library.context(c);
    const from=source.indexOf('function dataDecisionWords('), to=source.indexOf('/* ---- end of data decision words ---- */',from);
    if(from<0 || to<0)throw Error('data decision words are not marked');
    vm.runInContext(source.slice(from,to),c);
  }
  // Presentation-only harnesses supply their own Data port. These defaults keep
  // their unrelated flows usable; lifetime tests load the actual Data module.
  if (c.Data && typeof c.Data === 'object') {
    if (!c.Data.navigationIntent) c.Data.navigationIntent = () => null;
    if (!c.Data.decisions) c.Data.decisions = () => [];
    if (!c.Data.navigationCurrent) c.Data.navigationCurrent = () => true;
    if (!c.Data.beginNavigation) c.Data.beginNavigation = () => null;
    if (!c.Data.uniqueRows) c.Data.uniqueRows = (rows, key) => {
      const seen = new Set();
      return rows.filter(row => { const id = key(row); if (seen.has(id)) return false; seen.add(id); return true; });
    };
  }
  // Data-only compositions have no inspector consumer; real address/lifecycle
  // contracts use actual Inspect in routes and follow_readers, never this adapter.
  if (c.Inspect && !c.Inspect.reopenFromAddress) c.Inspect.reopenFromAddress = () => {};
  if (!c.hashParams) c.hashParams = () => new URLSearchParams((c.location?.hash || '').slice(1));
  if (c.Data && typeof c.Data === 'object' && !c.Data.route) {
    const routes = hostRoutes();
    c.Data.offers = (op) => Boolean(routes[op]);
    if (!c.Data.posts) c.Data.posts = (op) => routes[op]?.method === 'POST';
    c.Data.route = (op) => { if (!routes[op]) throw Error('local_web.operation_route_absent: ' + op); return routes[op].path; };
  }
  // html.js's reads of a fragment, for a context whose html is its own stub (a fragment there is its markup string)
  if (!('markupOf' in c)) c.markupOf = (value) => Array.isArray(value) ? value.map(c.markupOf).join('') : String(value ?? '');
  if (!('isBlank' in c)) c.isBlank = (value) => !c.markupOf(value).trim();
  if (!('textOf' in c)) c.textOf = (value) => c.markupOf(value).replace(/<[^>]*>/g, '');
  // the reading helpers (`when`) read the locale: a context reads English unless it says otherwise
  if (!('I18N' in c)) c.I18N = {zh: false};
  if (!('said' in c)) c.said = (value) => c.I18N.said ? c.I18N.said(value) : c.t(String(value ?? ''));
  for (const [name, value] of Object.entries(library(appDir))) if (!(name in c)) c[name] = value;
  for (const [name, value] of Object.entries(chrome)) if (!(name in c)) c[name] = value;
  for (const [name, value] of Object.entries(builders(c, appDir))) if (!(name in c)) c[name] = value;
  return c;
};
// The shared reading rules without the tooltip's page-global event listeners. Harnesses that
// need owner words and route helpers evaluate only the marked reading regions they consume.
library.readingSource = (appDir) => {
  const text = fs.readFileSync(path.join(appDir, 'components.js'), 'utf8');
  const from = text.indexOf('/* ---- percentages for reading');
  const tooltip = text.indexOf('/* One tooltip (');
  const grammar = text.indexOf('/* One number grammar.', tooltip);
  const fraction = text.indexOf('const pctFraction', grammar);
  const end = text.indexOf('\n', fraction);
  if (from < 0 || tooltip < 0 || grammar < 0 || fraction < 0 || end < 0)
    throw Error('components.js: shared reading rules are not marked');
  return text.slice(from, tooltip) + text.slice(grammar, end + 1) +
    ';globalThis.pctNumber=pctNumber;globalThis.pctText=pctText;globalThis.pctFraction=pctFraction;' +
    'globalThis.short=short;globalThis.mono=mono;globalThis.roundDecimalText=roundDecimalText;' +
    'globalThis.CODE_WORDS=CODE_WORDS;globalThis.codeWords=codeWords;' +
    'globalThis.coded=coded;globalThis.explainCode=explainCode;globalThis.methodWords=methodWords;' +
    'globalThis.whenText=whenText;globalThis.prerequisiteWays=prerequisiteWays;';
};
// A small isolated prerequisite reader for flow harnesses that deliberately keep their own word
// stubs. Its only UI dependencies are supplied by that harness; tooltip and reader globals stay out.
library.prerequisiteWaysSource = (appDir) => {
  const text = fs.readFileSync(path.join(appDir, 'components.js'), 'utf8');
  const from = text.indexOf('const PREREQ_RESULTS =');
  const to = text.indexOf('\nfunction prerequisitesPanel', from);
  if (from < 0 || to < 0) throw Error('components.js: prerequisite ways are not marked');
  return 'globalThis.prerequisiteWays = (() => {' + text.slice(from, to) +
    '\nconst joinMarkup = (items, separator = \'\') => items.join(separator); return prerequisiteWays; })();';
};
// The Task projection's refusal sentence has its own table. Isolate that table and function so the
// harness can use the real sentence while keeping its own codeWords/coded display stubs.
library.explainCodeSource = (appDir) => {
  const text = fs.readFileSync(path.join(appDir, 'components.js'), 'utf8');
  const from = text.indexOf('const CODE_WORDS = {');
  const explain = text.indexOf('const explainCode =', from);
  const end = text.indexOf('\n', explain);
  if (from < 0 || explain < 0 || end < 0) throw Error('components.js: explanation words are not marked');
  return 'globalThis.explainCode = (() => {' + text.slice(from, end) +
    '\nglobalThis.CODE_WORDS=CODE_WORDS; globalThis.CODE_LINES=CODE_LINES; return explainCode; })();';
};
// The refusal renderer lives outside the Evidence builders. A reader harness that uses the product
// renderer can load this one function after status.js and the reading helpers, without evaluating
// the whole presentation file or maintaining a second copy of its wording and route behavior.
library.refusal = (c, appDir) => {
  const text = fs.readFileSync(path.join(appDir, 'components.js'), 'utf8');
  const from = text.indexOf('function refusal(body, tone =');
  const to = text.indexOf('\n/* ---- run shapes', from);
  if (from < 0 || to < 0) throw Error('components.js: the refusal renderer is not marked');
  if (!vm.isContext(c)) library.context(c);
  vm.runInContext(text.slice(from, to) + '\nglobalThis.refusal=refusal;', c);
  return c.refusal;
};
// A harness proves it finished. An async harness whose await never settles exits 0 with its later
// assertions unrun (handoffs: this hid 13 flows in earlier revisions), so a harness takes
// `finish` from here at its start and calls it at its end; an exit without it is a failure.
library.guard = (name) => {
  let complete = false;
  process.on('exit', (code) => {
    if (code === 0 && !process.exitCode && !complete) {
      console.error(name + ' did not complete: an await never settled');
      process.exitCode = 1;
    }
  });
  return () => { complete = true; console.log(name + ' complete'); };
};
// Real shared words in an isolated context: legacy layout stubs cannot translate a state.
library.words = (appDir, routeUrl = null) => {
  const c = {console, window: {}, document: {documentElement: {}}, app: {},
    html: (parts, ...values) => parts.reduce((out, part, i) => out + part + (values[i] ?? ''), ''),
    ...(routeUrl ? {routeUrl} : {}), ...library(appDir)};
  library.context(c);
  for (const name of ['html.js', '../data/zh.js', 'i18n.js', 'status.js', 'icons.js', 'tools.js', 'components.js'])
    vm.runInContext(fs.readFileSync(path.join(appDir, name), 'utf8'), c);
  return vm.runInContext('({MESSAGE_WORDS, I18N, t, said, html, link, coded, badge, count, actorWords, ACTORS, codeWords, declaredCodeWord, stageOf, stageWord, stateLine, stateOf, signed, typedBtn, refCell, hashCell, locatorCell, codeCell, notRead,refusedRow, refusal, refusalParts, causeLine, evidenceRow, goalReferenceIntegrity, hint, objectRow, stat, figureTile, glyphWord, measureStrip, TONE, EVIDENCE, CODE_WORDS, STATES, STAGES, MESSAGE_KINDS})', c);
};
// The handover's one-argument Node command also enumerates the public owners. Pytest
// supplies this JSON directly so its eight harnesses need no extra interpreter process.
library.codes = () => {
  if (process.argv[3]) return JSON.parse(process.argv[3]);
  const project = path.resolve(__dirname, '..', '..');
  const local = path.join(project, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  const python = fs.existsSync(local) ? local : (process.env.PYTHON || 'python');
  const result = require('node:child_process').spawnSync(python, ['-B', '-c',
    'import ast,json; from pathlib import Path; from alphalattice.control.observation_runtime.contracts import ObservationAuthority; from alphalattice.control.task_control.contracts import TaskLifecycle; tree=ast.parse(Path("src/alphalattice/control/product_host/composition/goals.py").read_text(encoding="utf-8")); operations=next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="REFERENCE_OPERATIONS" for t in n.targets)); refusals=next(sorted(ast.literal_eval(n.value.args[0])) for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="COMPARISON_REFUSALS" for t in n.targets)); print(json.dumps({"authorities": list(ObservationAuthority), "lifecycles": list(TaskLifecycle), "goal_reference_operations": operations, "goal_comparison_refusals": refusals}))'],
    {cwd: project, encoding: 'utf8', timeout: 10000, env: {...process.env, ALPHALATTICE_NETWORK_DISABLED: '1'}});
  if (result.status !== 0) throw new Error('owner enums unreadable: ' + (result.stderr || result.error));
  return JSON.parse(result.stdout);
};
// A clock for a harness that never waits: what is put off to the next turn runs there, and nothing with a time of its own beats.
library.clock = {setTimeout: (go, ms) => ms ? 0 : setImmediate(go), clearTimeout() {}};
/* A Task's page over the owner's recovery projection it is given: the product's own views, Tasks and words, with ports a
 * harness may take the place of. */
library.tasksPage = function(appDir, recovery) {
  const copy = value => JSON.parse(JSON.stringify(value));
  const state = {recovery:copy(recovery), preparation:null, tasks:[], body:'', dialog:null,
    hash:new URLSearchParams(), inspector:null, writes:[]};
  const emptyPage = {pages:new Set(), page:()=>''};
  const c = {console, URLSearchParams, Date, setTimeout, clearTimeout, queueMicrotask,
    window:{AlphaStaticMark:require(path.resolve(appDir,'../engines/static-mark.js'))},
    document:{documentElement:{}, hidden:false},
    app:{page:'overview',workspace:'recovery-fixture'}, DATA_PAGES:new Set(), ...library(appDir),
    render() {}, patchMain() {}, closeDialog() {}, notify() {}, $:()=>null,
    readPreference:()=>null, savePreference() {},
    routeUrl:(page, extra={})=>'#'+new URLSearchParams({page,...extra}),
    hashParams:()=>state.hash, replaceHash:patch=>{
      for(const [key,value] of Object.entries(patch)) value ? state.hash.set(key,value) : state.hash.delete(key);
    },
    openTaskCount:()=>state.tasks.length,
    openDialog:(kind,title,body)=>{state.dialog={kind,title,body:String(body)};},
    Settings:{...emptyPage,dailyUpdate:()=>({value:null,refused:''})}, LiveTeam:emptyPage, LiveGoals:emptyPage, LivePlugins:emptyPage,
    LiveFeatureResearch:emptyPage, LiveReview:emptyPage, LiveVerdict:{...emptyPage,shows:()=>false}, LiveHistory:{...emptyPage,shows:()=>false}, LiveStrategies:{...emptyPage,shows:()=>false}, LiveStudy:emptyPage,
    LiveOverview:emptyPage, LiveRanking:{...emptyPage,shows:()=>false}, LiveRecord:{...emptyPage,shows:()=>false}, LiveMembers:{...emptyPage,shows:()=>false}, LiveEvaluation:{...emptyPage,shows:()=>false}, LiveLearned:{...emptyPage,shows:()=>false}, LiveCounts:{...emptyPage,shows:()=>false}, LiveShelf:{...emptyPage,shows:()=>false}, LivePrices:{late:()=>null,loaded:()=>'',read(){},report:()=>''}, LiveTries:{...emptyPage,shows:()=>false}, LiveBeside:{...emptyPage,shows:()=>false}, LiveFactors:{...emptyPage,shows:()=>false},
    LiveResearch:emptyPage,
    LiveActivity:{refresh:async()=>{},markSeen(){},starterOf:()=>'',logLines:()=>[],retained:()=>[]},
    Inspect:{focus:false,selectAddressMode:(_mode,keys)=>c.replaceHash(keys),
      addressedMode:()=>state.hash.has('task') ? 'task' : '',closeLens(){},hasFacts:()=>false},
    Window:{renderSide(){},inspectorMode:()=>state.inspector ? 'task' : '',
      openedBy:(kind,id)=>state.inspector===id,
      openInspector:options=>{state.inspector=options.by[1];state.body=String(options.body);},
      setInspectorBody:body=>{state.body=String(body);}, pageTabs:()=>''},
  };
  const read = async request => {
    const route=request.split('?')[0];
    switch(route) {
      case '/api/tasks/recovery':return copy(state.recovery);
      case '/api/tasks':return {tasks:[copy(state.recovery.status)],refusals:[]};
      case '/api/status':return copy(state.recovery.status);
      case '/api/tasks/incidents':return {incidents:[]};
      case '/api/tasks/guardian':return {tasks:[]};
      case '/api/workspace/preparation':return {status:'NOT_PREPARED',profile:'DAILY',inputs:[],sources:[],limits:[]};
      case '/api/data-update':return {status:'BLOCKED',task_id:state.recovery.task_id,
        inputs:{data_through:'2026-10-02',panel_through:'2026-10-02'},
        failure_code:state.recovery.stop.code,detail:state.recovery.stop.detail};
      case '/api/workspace/data-issues':return {issues:[],continuations:[]};
      case '/api/workspace/storage':return {status:'AVAILABLE',budget:{active_listing_count:3,research_session_count:252},inputs:[],pending_cleanup:[]};
      default:throw Error('Unexpected fixture read: '+request);
    }
  };
  c.Data={read,readShared:read,post:async(...args)=>{state.writes.push(args);throw Error('Readback sent work');},
    workspaceStatus:'ready',workspace:()=>c.app.workspace,workspaceName:()=>c.app.workspace?.workspace_name||'',
    preparation:()=>state.preparation,setPreparation:body=>{state.preparation=body;},
    tasks:()=>state.tasks,dailyHeld:()=>null,setTasks:tasks=>{state.tasks=tasks;},
    actionableTasks:()=>[],taskRefusals:()=>[],history:()=>[],recent:()=>[],decisions:()=>[],
    inputs:()=>[],setInputs(){},inputVersion:()=>null,setWorking(){},clocks:()=>({data:'',feature:''}),
    workspaceFacts:()=>({}),currentGoal:()=>null,today:()=>({value:{status:'NO_BOOK',date:null},error:null,loading:false}),todayAsked:()=>'',navigationIntent:()=>null,navigationCurrent:()=>true,
    offers:operation=>Boolean(library.hostRoutes()[operation]),
    route:operation=>library.hostRoutes()[operation].path,
    posts:operation=>library.hostRoutes()[operation]?.method==='POST',
    runsOf:()=>[],groupByDay:()=>new Map(),
    // BADGE's attention facts: this scene holds no unrecoverable Task and no successor.
    unrecoverableTasks:()=>[],taskSuccessor:()=>null,taskAttention:()=>null,taskOf:()=>null};
  library.context(c,appDir);
  for(const file of ['html.js','../data/zh.js','i18n.js','status.js','icons.js','components.js',
    'board.js','live-today.js','live-views.js','live-workarea.js','live-workspace.js','live-tasks.js'])
    vm.runInContext(fs.readFileSync(path.join(appDir,file),'utf8'),c,{filename:file});
  const api=vm.runInContext('({LiveWorkspace,LiveViews,LiveTasks,I18N,t,codeWords,esc})',c);
  return {c,state,...api};
};
library.textOf = markup => String(markup).replace(/<template\b[^>]*>[\s\S]*?<\/template>/g,'')
  .replace(/<[^>]*>/g,'').replace(/&(amp|lt|gt|quot|#39);/g,(_whole,entity)=>
    ({amp:'&',lt:'<',gt:'>',quot:'"','#39':"'"})[entity]).replace(/\s+/g,' ').trim();
module.exports = library;

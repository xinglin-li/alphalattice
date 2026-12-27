// A page and its Host: the real transport against one port, whoever holds it, on a clock the harness turns.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const library = require('./workbench_library.cjs');
const appDir = process.argv[2] || path.resolve(__dirname, '../../src/alphalattice/interface/local_application/assets/workbench-source/js/app');
const finish = library.guard('lost host');
const settle = async () => { for (let i = 0; i < 30; i++) await new Promise((go) => setImmediate(go)); };
const LIVENESS = '/api/liveness', SESSION = '/api/session', READING = '/api/session/reading', REPORT = '/api/fixture/report', COMMAND = '/api/fixture/command';

/* A Host of one instance: it knows its own token and, while `stops`, refuses what would start work. */
function hostOf(instance, more = {}) {
  const host = {instance, token: 'token-' + instance, known: true, stops: false, answers: 0, ...more};
  host.answer = (url, init) => {
    const where = url.split('?')[0], refused = (code, extra = {}) => ({status: 403, value: {refused: code, ...extra}});
    if (where === LIVENESS) return {value: {status: 'HOST_HERE', instance}};
    if (!host.known) return refused('local_web.session_token_absent', init.method ? {} : {next_action: 'REOPEN_FROM_LAUNCH_URL'});
    if (init.method && init.headers['X-Alphalattice-Session'] !== host.token) return refused('local_web.session_token_invalid');
    if (init.method && host.stops) return {status: 400, value: {status: 'REFUSED', failure_code: 'local_application.dispatcher_closed', refused: 'local_application.dispatcher_closed'}};
    if (where === SESSION) return {value: {session_token: host.token, instance, workspace_id: 'fixture', research_context: {tasks: {tasks: []}}}};
    host.answers++;
    return {value: {status: 'OK', by: instance}};
  };
  return host;
}
const stranger = () => ({answer: () => ({text: '<h1>another program</h1>', value: null})});

async function page(first) {
  const sent = [], timers = new Map(), shown = [];
  let now = 1_000_000, next = 0, network = first, faults = 0;
  class Clock extends Date { static now() { return now; } }
  const c = {
    console, URLSearchParams, Number, Math, Set, Map, Object, Array, String, Promise, JSON, Boolean, Error, AbortController, queueMicrotask, Date: Clock,
    AbortSignal: {timeout: () => undefined},
    setTimeout: (run, after = 0) => { timers.set(++next, {run, at: now + after}); return next; }, clearTimeout: (id) => { timers.delete(id); },
    app: {page: 'history', inputs: [], tasks: []}, DATA_PAGES: new Set(), t: (words) => words,
    window: {addEventListener() {}}, document: {hidden: false, addEventListener() {}, body: {dataset: {page: 'history'}}, getElementById: () => null},
    location: {hash: '#page=history', search: ''}, performance: {getEntriesByType: () => []},
    Window: {render() {}, syncHost: () => shown.push(c.D.lost)}, Inspect: {reopenFromAddress() {}}, LiveResearch: {ready() {}}, LiveActivity: {setFollowing() {}},
    hashParams: () => new URLSearchParams('page=history'), replaceHash() {}, stateMoving: () => false, patchMain() {}, render() {},
    fetch: async (url, init = {}) => {
      const one = {url, init, to: network}; sent.push(one);
      if (!network || faults-- > 0) throw new TypeError('Failed to fetch');
      one.answered = true;
      const said = await network.answer(url, init);
      if (!said) throw new TypeError('Failed to fetch');
      const {status = 200, value, text, cut} = said;
      return {ok: status === 200, status, headers: {get: () => (text ? 'text/html' : 'application/json')}, text: async () => { if (cut) throw new TypeError('network error'); return text ?? JSON.stringify(value); }};
    },
  };
  library.context(c, appDir);
  vm.runInContext(fs.readFileSync(path.join(appDir, 'data.js'), 'utf8') + ';globalThis.D=Data;', c, {filename: 'data.js'});
  const world = {
    D: c.D, c, sent, shown,
    put: (holder) => { network = holder; }, holder: () => network, stumble: (times) => { faults = times; },
    since: (mark) => sent.slice(mark),
    async pass(ms) {
      const until = now + ms;
      for (;;) {
        await settle();
        const due = [...timers].filter(([, v]) => v.at <= until).sort((a, b) => a[1].at - b[1].at)[0];
        if (!due) break;
        timers.delete(due[0]); now = Math.max(now, due[1].at); due[1].run();
      }
      now = until;
      await settle();
    },
  };
  void c.D.connect();
  await settle();
  return world;
}
const read = (w, signal) => { const held = {done: false}; w.D.readShared(REPORT).then((v) => Object.assign(held, {done: true, value: v}), (e) => Object.assign(held, {done: true, error: e})); return held; };
const command = async (w) => { try { return await w.D.post(COMMAND, {secret: 'order'}); } catch (e) { return e; } };
/* What reached a holder of the port that is not this page's Host. */
const nothingOfTheSession = (requests) => {
  assert.ok(requests.length, 'the port was asked who answers there');
  for (const {url, init} of requests) {
    assert.equal(url, LIVENESS); assert.equal(init.credentials, 'omit');
    assert.equal(init.body, undefined); assert.equal(init.headers, undefined);
  }
};

async function anotherTakesThePort(holder) {
  const own = hostOf('own'), w = await page(own);
  assert.equal(w.D.workspaceStatus, 'ready'); assert.equal(w.D.lost, false);
  await w.pass(6000);
  const mark = w.sent.length;
  w.put(holder);
  const held = read(w), sending = command(w);
  await w.pass(90_000);
  const refused = await sending;
  assert.equal(w.D.lost, true); assert.equal(held.done, false, 'a read waits; it never fails what the page shows');
  assert.equal(refused.body.refused, 'local_web.service_ended'); assert.match(refused.message, /local_web\.service_ended/);
  if (holder) nothingOfTheSession(w.since(mark));
  assert.deepEqual(w.shown, [true], 'one line, said once');
  assert.ok(w.since(mark).length <= 12, 'a lost page looks at its slow pace: ' + w.since(mark).length);
  // the same instance alone ends it: its token is read again and the waiting read is answered
  w.put(own);
  await w.pass(10_000);
  assert.equal(w.D.lost, false); assert.equal(held.value?.by, 'own'); assert.deepEqual(w.shown, [true, false]);
  assert.equal((await command(w)).by, 'own');
}

/* What a press begins with a read is refused at once, as a command is: it is never carried out when the Host is back. */
async function aPressWaitsForNoHost(read) {
  const own = hostOf('own'), w = await page(own), press = async () => { try { return await read(w.D); } catch (e) { return e; } };
  assert.equal((await press()).by, 'own');
  w.put(null);
  let pressed = press(); await w.pass(2500); // the Host ends as it is read
  assert.equal((await pressed).body?.refused, 'local_web.service_ended'); assert.equal(w.D.lost, true);
  const mark = w.sent.length;
  w.put(own); await w.pass(10_000);
  assert.equal(w.D.lost, false); assert.ok(!w.since(mark).some((x) => x.url === REPORT), 'nothing pressed before is carried out now');
  w.stumble(1); // the connection is lost for a moment only
  pressed = press(); await w.pass(5000);
  assert.equal((await pressed).body?.refused, 'local_web.service_unreachable'); assert.equal(w.D.lost, false);
  assert.ok(!w.since(mark).some((x) => x.url === REPORT && x.answered), 'a press ends with the connection that carried it');
  own.known = false;
  pressed = press(); await settle();
  assert.equal((await pressed).body?.refused, 'local_web.service_ended', 'nor where the session is not known');
}

/* The connection ends after a command left and before its answer, or an answer comes that nobody can read: nobody knows whether it was taken. */
async function anAnswerThatNeverCame() {
  for (const [stands, when] of [[true, 'fetch'], [true, 'text'], [false, 'fetch'], [true, 'html'], [true, 'null']]) {
    const own = hostOf('own'), w = await page(own), answer = own.answer;
    own.answer = (url, init) => {
      const said = answer(url, init);
      if (url !== COMMAND) return said;
      if (!stands) w.put(null);
      return {text: {...said, cut: true}, html: {status: 502, text: '<h1>Bad gateway</h1>'}, null: {value: null}}[when] || null;
    };
    const taken = own.answers, mark = w.sent.length, refused = await command(w);
    assert.equal(own.answers, taken + 1, 'it was taken');
    assert.equal(refused.body?.refused, 'local_web.outcome_unknown'); assert.match(refused.message, /^local_web\.outcome_unknown: /);
    assert.doesNotMatch(refused.message, /not delivered|nothing was/);
    await w.pass(3000);
    assert.equal(w.D.lost, !stands);
    assert.equal(w.since(mark).filter((x) => x.url === COMMAND).length, 1, 'it is not sent again');
    if (stands) assert.ok(w.since(mark).some((x) => x.url === '/api/decisions'), 'and the page reads what stands now');
  }
}

/* A stopped Task as its owner tells it, with a cancellation and a re-plan to press. */
const ACTION = {available: true, scope: '', expected_effect: '', reason: ''};
const STOPPED = {task_id: 'stopped-task', task_kind: 'workspace_data_update', task_record_hash: 'a'.repeat(64), lifecycle: 'BLOCKED', verified_stage_count: 0, total_stage_count: 1, stages: [], artifact_refs: [], liveness: {status: 'NOT_APPLICABLE'}, health: {status: 'HEALTHY'}, next_requests: {replan: {operation: 'DATA_UPDATE_PLAN'}},
  status: {task_id: 'stopped-task', task_kind: 'workspace_data_update', lifecycle: 'BLOCKED', goal_summary: ''}, actions: [{...ACTION, action: 'CANCEL'}, {...ACTION, action: 'RECOVER', available: false}, {...ACTION, action: 'REPLAN', admits: true}]};

/* A press on a page whose Host is gone, or whose answer never came: it is answered at once, and nothing of it is left to
 * be sent when the Host is back. A read that no press began waits, as `data.js` makes it. */
async function pressesOnALostPage() {
  const settle=async()=>{for(let i=0;i<10;i++)await new Promise(go=>setImmediate(go));};
  const answered=async pressed=>{let end='WAITS';pressed.then(()=>{end='DONE';},e=>{end=e.message;});await settle();return end;};
  for(const code of ['local_web.service_ended','local_web.outcome_unknown']) {
    const r=library.tasksPage(appDir, STOPPED), notes=[], id=STOPPED.task_id, {read,readShared}=r.c.Data;
    const refused=()=>Object.assign(Error(code+': '+r.t(code)),{body:{refused:code,detail:r.t(code)}});
    r.c.notify=words=>notes.push(words);
    const question={kind:'PERSON_QUESTION',decision_id:'q-1',next_requests:{approve:{operation:'DECISION_ANSWER',decision_id:'q-1',decision_answer:'approve'}}};
    await r.LiveTasks.open(id);
    await r.LiveTasks.replanPreview(id);
    const lose=lost=>Object.assign(r.c.Data,{
      read:(path,_allow,press)=>!lost?read(path):press?Promise.reject(refused()):new Promise(()=>{}),
      readShared:(path,_allow,_signal,press)=>!lost?readShared(path):press?Promise.reject(refused()):new Promise(()=>{}),
      post:async(...args)=>{r.state.writes.push(args);throw refused();},decisions:()=>[question],refreshDecisions:()=>lost?new Promise(()=>{}):Promise.resolve()});
    lose(true);
    void r.LiveTasks.replanCommit('replan');await settle();
    assert.ok(library.textOf(r.state.body).includes(r.t(code)),'the refusal stands on the Task before anything is read again');
    assert.equal(library.textOf(r.state.body).includes('Not done'),code==='local_web.service_ended','an unknown outcome is not headed as one that was not done');
    assert.ok((await answered(r.LiveViews.answerQuestion('q-1:approve'))).startsWith(code),'an answer that was not taken says so');
    if(code==='local_web.outcome_unknown')continue;
    Object.assign(r,library.tasksPage(appDir, STOPPED));r.c.notify=words=>notes.push(words);
    await r.LiveTasks.preview('cancel',id);assert.ok(r.state.dialog);
    const held=[],now={read:r.c.Data.read};
    Object.assign(r.c.Data,{readShared:(path,_allow,_signal,press)=>press?Promise.reject(refused()):new Promise(go=>held.push(()=>go(now.read(path))))});
    void r.LiveTasks.commit();await settle();
    held.splice(0).forEach(answer=>answer());await settle(); // the same Host is back, and what waited is read
    assert.deepEqual(r.state.writes,[],'a press from before is not sent');
    assert.ok(notes.some(words=>String(words).startsWith(code)),'and it was answered');
    await r.LiveTasks.preview('cancel',id);assert.ok(r.state.dialog,'a fresh press may be made');
  }
}

async function aSlowMomentSaysNothing() {
  const w = await page(hostOf('own'));
  w.stumble(1); // the read itself
  let held = read(w); await w.pass(100);
  assert.equal(held.value?.by, 'own'); assert.deepEqual(w.shown, []);
  await w.pass(6000);
  w.stumble(2); // two looks of three
  held = read(w); await w.pass(2100);
  assert.equal(held.value?.by, 'own'); assert.deepEqual(w.shown, []); assert.equal(w.D.lost, false);
}

async function aHeardHostIsNotAskedAgain() {
  const w = await page(hostOf('own'));
  await w.pass(3000);
  const mark = w.sent.length;
  read(w); await w.pass(100);
  assert.deepEqual(w.since(mark).map((x) => x.url), [REPORT], 'a page in use asks nothing beside its reads');
}

async function theSessionIsNotKnown() {
  const own = hostOf('own', {known: false}), w = await page(own);
  assert.equal(w.D.lost, true); assert.equal(w.D.workspaceStatus, 'loading', 'nothing was read, and nothing says it failed');
  own.known = true; // the link was opened in another tab
  await w.pass(10_000);
  assert.equal(w.D.lost, false); assert.equal(w.D.workspaceStatus, 'ready');
  own.known = false;
  assert.equal((await command(w)).body.refused, 'local_web.service_ended'); assert.equal(w.D.lost, true);
}

async function aHostThatStopsSaysSo() {
  const own = hostOf('own'), w = await page(own);
  own.stops = true;
  assert.equal((await command(w)).body.failure_code, 'local_application.dispatcher_closed', "the Host's own words stay");
  assert.equal(w.D.lost, true);
  const mark = w.sent.length;
  await w.pass(120_000);
  assert.equal(w.since(mark).length, 0, 'it said so itself: it is not looked for');
}

async function inputKeepsTheHost() {
  const w = await page(hostOf('own')), listened = {};
  w.D.hear({addEventListener: (kind, run, how) => { assert.equal(how.passive, true); listened[kind] = run; }});
  const told = () => w.sent.filter((x) => x.url === READING).length, input = async (kind, isTrusted = true) => { listened[kind]({isTrusted}); await settle(); };
  read(w); await w.pass(100);
  assert.equal(told(), 0, 'a read is no input');
  await input('wheel', false); assert.equal(told(), 0, 'nor is what a script does');
  w.c.document.hidden = true; await input('keydown'); assert.equal(told(), 0, 'nor a hidden page');
  w.c.document.hidden = false;
  await input('wheel'); await input('keydown'); await input('pointerdown'); assert.equal(told(), 1, 'at most once a minute');
  await w.pass(60_000); assert.equal(told(), 2, 'and what came since, as the minute ends');
  await w.pass(180_000); assert.equal(told(), 2, 'a page merely in view tells nothing');
  await input('pointerdown'); assert.equal(told(), 3);
  await input('wheel'); w.c.document.hidden = true; await w.pass(60_000); assert.equal(told(), 3, 'what was noted is not told from a tab that is hidden since');
  w.c.document.hidden = false; await w.pass(60_000); assert.equal(told(), 3, 'nor once it is seen again');
  await input('wheel'); assert.equal(told(), 4); await input('wheel'); w.D.seen(false); w.D.seen(true); await w.pass(60_000); assert.equal(told(), 4, 'nor where it was hidden for a moment');
  await w.pass(60_000);
  await input('wheel'); assert.equal(told(), 5); await w.pass(66_000); // quiet: the next is told only once the Host is asked for
  const own = w.holder(); let go; w.put({...own, answer: (url, init) => (url === LIVENESS ? new Promise((open) => { go = () => open(own.answer(url, init)); }) : own.answer(url, init))});
  void input('wheel'); await settle(); w.D.seen(false); w.D.seen(true); go(); await settle();
  assert.equal(told(), 5, 'nor where the tab was hidden while the Host was asked for');
  w.put(null); await w.pass(60_000); await input('wheel'); await w.pass(3000);
  assert.equal(w.D.lost, true); assert.equal(told(), 5, 'a command asks first');
}

async function twoTabsAreTwoPages() {
  const [one, two] = [await page(hostOf('one')), await page(hostOf('two'))];
  one.put(null); await one.pass(6000); read(one); await one.pass(3000);
  assert.equal(one.D.lost, true); assert.equal(two.D.lost, false);
  const held = read(two); await two.pass(100); assert.equal(held.value?.by, 'two');
}

(async () => {
  for (const holder of [null, stranger(), hostOf('other')]) await anotherTakesThePort(holder);
  for (const read of [(D) => D.read(REPORT, false, true), (D) => D.readShared(REPORT, false, undefined, true)]) await aPressWaitsForNoHost(read);
  await anAnswerThatNeverCame();
  await pressesOnALostPage();
  await aSlowMomentSaysNothing();
  await aHeardHostIsNotAskedAgain();
  await theSessionIsNotKnown();
  await aHostThatStopsSaysSo();
  await inputKeepsTheHost();
  await twoTabsAreTwoPages();
  finish();
})().catch((error) => { console.error(error); process.exit(1); });

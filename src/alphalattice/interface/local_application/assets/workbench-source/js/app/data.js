/* Shared transport and readback: the product's owners answer every read; nothing is fabricated here. */
const Data = (() => {
  let source = null;
  let portfolioPerformanceMode = 'historical';
  let portfolioUpdate = ''; // the earlier update whose day the forward reading stands at
  let accepted = {mode: 'historical', update: ''}; // the reading `source` holds, which an abandoned open leaves standing
  let status = source ? 'ready' : 'empty', error = '', generation = 0, loader = null;
  let workspaceStatus = 'loading', workspaceError = '';
  const REOPEN = 'REOPEN_FROM_LAUNCH_URL'; // HB: the Host issues a session only through the URL it printed at launch
  let historyError = null; // a failed collection read stays on History, never the workspace gateway
  let historyGeneration = 0, historyPaging = null, historyInitialized = false;
  let experimentsGeneration = 0, decisionsGeneration = 0, connectionGeneration = 0;
  const historyCursors = new Set();
  const uniqueRows = (rows, key) => { const seen = new Set(); return rows.filter(row => { const id = key(row); if (seen.has(id)) return false; seen.add(id); return true; }); };
  const refusalKey = row => row.entry_id || row.task_id || row.goal_id || JSON.stringify(row);
  let workspace = null, histories = [], historyRefusals = [], inputVersions = [], activeTasks = [], taskRefusals = [], historyCursor = null;
  let taskOwners = new Map();
  let experiments = null, experimentsError = '', experimentRefusals = []; // declared parameters and unreadable per-Task plans from one listing
  let preparation = null; // the preparation owner's readback: with the session, then as the scene re-reads it
  let home = {key: '', value: null, goal: undefined, error: null, loading: false}, homeVersion = 0;
  let decisions = null, decisionsError = ''; // U5: what waits on a person, the Host's one answer (PENDING_DECISIONS)
  let decisionsReading = false; // the first answer is on its way: its place says so, and nothing is counted from its absence
  let decisionsEntry = null; // the bare entry an upgrade in that answer still opens in place of, while its reader has not moved
  const decisionsPending = () => decisionsReading && !decisions && !decisionsError;
  const undecidedTasks = () => activeTasks.filter(task => taskAttention(task)?.unresolved === true);
  // A comparison is identified by A, B and the holdings date it was requested at (`comparisonKey`);
  // a response is kept only while that identity is still the selection.
  let comparison = null, comparisonStatus = 'empty', comparisonError = '', comparisonGeneration = 0, comparisonText = '', comparisonKey = null;
  // The one open in flight and the last one asked for: book, date, page and comparison member.
  // Every step after an await checks the open is still current; a newer one supersedes all of it.
  let opening = null, opened = null;
  // Linked Risk reports of the opened book, discovered when the report area is shown; discarded
  // when another book is opened (a date change keeps them: links are per task, not per date).
  let riskLinks = {task: null, links: null, error: ''};
  let sessionToken = null; // Private to transport: never in state, exports or localStorage.
  // A navigation is the person's intent, even when Back returns to the same address.
  // Readers keep this ticket across awaits; an old answer cannot start another navigation.
  let navigationGeneration = 0;
  const beginNavigation = () => {
    if (comparisonStatus === 'loading') resetComparison();
    const ticket = ++navigationGeneration;
    return ticket;
  };
  const readingObject = () => typeof readingAddress === 'function' ? readingAddress() : (typeof routeObject === 'function' ? routeObject() : null);
  const navigationIntent = () => ({generation: navigationGeneration, page: app.page, object: readingObject()});
  const navigationCurrent = (ticket) => typeof ticket === 'number' ? ticket === navigationGeneration
    : ticket.generation === navigationGeneration && ticket.page === app.page && ticket.object === readingObject();
  const portfolioReading = () => opening?.inPlace && opening.ticket === generation && navigationCurrent(opening.navigation)
    && DATA_PAGES.has(app.page) && app.book === opening.task ? opening : null;
  /* The example workspace (`alphalattice demo`) has no Host behind it: each read it holds stands in a file beside the page, named
   * by the reader's language, the path and its fields in order (`example_pack.read_key`), and nothing is written. */
  const EXAMPLE = typeof window !== 'undefined' && window.ALPHA_EXAMPLE || null, MOVING = new Set(['after', 'language', 'tz', 'wait', 'watch']);
  const unheld = (code, words) => Object.assign(Error(code + ': ' + words), {body: {refused: code}});
  function addressOf(path) {
    if (!EXAMPLE) return path;
    const [at, asked = ''] = path.split('?'), fields = [...new URLSearchParams(asked)].filter(([key]) => !MOVING.has(key)).map((one) => one.join('=')).sort();
    const held = EXAMPLE.reads[`${viewerLanguage()} ${at}${fields.length ? '?' : ''}${fields.join('&')}`];
    if (!held) throw unheld('example.not_recorded', t('workbench.example.not_recorded'));
    return held;
  }
  /* Whether a read with this field may be asked: any of a Host, and in the example one that it holds. */
  const HELD = new Set(EXAMPLE ? Object.keys(EXAMPLE.reads).flatMap((key) => (key.split('?')[1] || '').split('&').map((one) => key.split(' ')[0] + ' ' + one)) : []);
  const holds = (field, value) => !EXAMPLE || HELD.has(`${viewerLanguage()} ${field}=${value}`);
  // Share only an unfinished wire read, not its accepted value or a mutation. Each caller
  // still checks its own generation and refusal policy before accepting the owner's answer.
  // A cancelled subscriber leaves immediately; the wire stops only after its last reader.
  const reads = new Map();
  function wireRead(path, signal) {
    if (signal?.aborted) return Promise.reject(cancelled());
    const language = viewerLanguage(), key = language + ':' + path;
    let wire = reads.get(key);
    if (!wire) {
      const controller = typeof AbortController === 'function' ? new AbortController() : null;
      wire = {controller, readers: 0, settled: false, pending: null};
      reads.set(key, wire);
      wire.pending = (async () => {
        const response = await fetch(addressOf(path), {credentials: 'same-origin', headers: {Accept: acceptedMedia, 'X-Alphalattice-Language': language, ...(path.startsWith('/api/activity?') && typeof Shown !== 'undefined' ? {'X-Alphalattice-Page': Shown.says()} : {})}, ...(controller ? {signal: controller.signal} : {})});
        return {ok: response.ok, status: response.status, headers: response.headers, text: await response.text()};
      })().finally(() => {
        wire.settled = true;
        if (reads.get(key) === wire) reads.delete(key);
      });
    }
    wire.readers++;
    return new Promise((resolve, reject) => {
      let done = false;
      const finish = (complete, value) => {
        if (done) return;
        done = true;
        signal?.removeEventListener('abort', abort);
        wire.readers--;
        if (!wire.readers && !wire.settled) {
          // A revisit starts a fresh wire even if the abandoned transport settles late.
          if (reads.get(key) === wire) reads.delete(key);
          wire.controller?.abort();
        }
        complete(value);
      };
      const abort = () => finish(reject, cancelled());
      signal?.addEventListener('abort', abort, {once: true});
      wire.pending.then(value => finish(resolve, value), error => finish(reject, error));
      if (signal?.aborted) abort();
    });
  }
  /* The Host works on one answer at a time, so what a page stands on is asked for first. What the side and the head say besides
   * waits until none of it is under way: a page asks for its next part as it draws the one before. `within` is the most it waits. */
  const OWN = /^\w+:\/api\/(workbench\/|session\b|research-history\b|experiments$|data-update\b|workspace\/data-issues\b)/, PATIENCE = 6000;
  async function afterOwn(within = PATIENCE) {
    const until = Date.now() + within, own = () => [...reads].filter(([key]) => OWN.test(key)).map(([, wire]) => wire.pending);
    for (let waits = own(); waits.length && Date.now() < until; waits = own()) {
      let bell;
      await Promise.race([Promise.allSettled(waits), new Promise((go) => { bell = setTimeout(go, until - Date.now()); })]);
      clearTimeout(bell);
      await new Promise((go) => setTimeout(go, 0)); // the answer's page is drawn, and has asked for what it wants next
    }
  }
  const get = (key, fallback) => source?.[key] !== undefined ? source[key] : fallback;
  const forwardPerformance = () => source?.forward_performance || null;
  const rollingPerformance = () => source?.rolling_performance || null;
  /* How far the working data reach: read when a fact or the research data first name it, since the opening waits for
   * nothing it does not show. The data page hands on what it reads, and a new connection reads it again. */
  let working = null;
  function setWorking(body) { working = body?.after || body?.inputs || body || {}; }
  function ensure() { // once
    if (working || workspaceStatus !== 'ready') return;
    const asked = working = {};
    void read('/api/data-update').then((v) => { if (working === asked) { setWorking(v); refresh(); } }).catch(() => {}); // unread, the date is not said
  }
  const workingInputs = () => { ensure(); return working || {}; };
  // A repaint replaces only the sections that changed; a page not yet painted, or a page that
  // changed, is rendered whole (patchMain falls back to render for those).
  const refresh = () => { if (!document.body.dataset.page) return; (typeof patchMain === 'function' ? patchMain : render)(); };
  // activation changes outside this page need the book owner's current Standing.
  // Read the exact selection; keep its sealed result, paging, comparison and route.
  async function refreshStanding() {
    const shown = source, ticket = generation;
    if (status !== 'ready' || shown?.subject?.source_kind !== 'INSTALLED_RESULT') return false;
    try {
      const value = await read('/api/workbench/portfolio?' + new URLSearchParams({task_id: shown.subject.task_id, portfolio_session: shown.subject.session}));
      if (ticket !== generation || source !== shown || value?.subject?.task_id !== shown.subject.task_id || value.subject.session !== shown.subject.session || value.subject.result_hash !== shown.subject.result_hash) return false;
      source = {...shown, standing: value.standing};
      refresh();
      return true;
    } catch (_) { return false; } // keep the last reading; the ordinary observation retries
  }
  // Page reads share one visit; application observations explicitly use readShared.
  // Cancelling a read never cancels an admitted Task or a mutation.
  let readVisit = null;
  function visitPage(page = app.page) {
    if (readVisit?.page === page && !readVisit.controller?.signal.aborted) return readVisit;
    readVisit?.controller?.abort();
    return readVisit = {page, controller: typeof AbortController === 'function' ? new AbortController() : null};
  }
  function leavePage(page) {
    if (readVisit?.page !== page) return;
    readVisit.controller?.abort(); readVisit = null;
    if(opening){generation++;opening=null;status=source?'ready':'empty';error='';if(source?.subject)app.session=source.subject.session;portfolioPerformanceMode=accepted.mode;portfolioUpdate=accepted.update;}
    if(comparisonStatus==='loading')resetComparison();
    if(riskLinks.links===null)riskLinks={task:null,links:null,error:''};
  }
  const cancelled = () => Object.assign(new Error('Read cancelled'), {name: 'AbortError'});
  async function pageRead(path, allowUnavailable = false, press = false) {
    const visit = visitPage();
    const value = await read(path, allowUnavailable, visit.controller?.signal, press);
    if (visit !== readVisit || visit.controller?.signal.aborted) throw cancelled();
    return value;
  }
  async function pageDocument(path, representation = 'json') {
    const visit = visitPage();
    const value = await request(path, undefined, false, representation, visit.controller?.signal);
    if (visit !== readVisit || visit.controller?.signal.aborted) throw cancelled();
    return value;
  }
  const jsonMedia = 'application/json', problemMedia = 'application/problem+json';
  const acceptedMedia = `${jsonMedia}, ${problemMedia}`;
  const viewerLanguage = () => typeof I18N !== 'undefined' && I18N.zh ? 'zh' : 'en';
  const mediaType = response => response.headers?.get('content-type')?.split(';', 1)[0].trim().toLowerCase();
  function decodeAnswer(text, media) {
    if (media === jsonMedia) return JSON.parse(text);
    if (media !== problemMedia) throw Error('Unexpected response media type');
    const problem = JSON.parse(text), answer = problem?.legacy_answer;
    if (!answer || typeof answer !== 'object' || Array.isArray(answer)
      || typeof problem.category !== 'string' || typeof problem.reason !== 'string'
      || !Array.isArray(problem.field_violations)) throw Error('Invalid Problem Details');
    answer.error_info = {
      ...answer.error_info,
      category: problem.category, reason: problem.reason, field_violations: problem.field_violations,
    };
    return answer;
  }
  /* ---- the Host of this page ----
   * A page is one Host's: the instance its session answer names. A Host ends, and another program may take its port. So a
   * page that has heard nothing for a while asks who answers there, with no credentials, before it sends anything that
   * carries its session, and a command always asks first. What leaves in the seconds between may still reach that
   * program: the session in it opens no other Host, since each draws its own as it starts and holds it in memory alone;
   * and the address of the page (`Shown.says`), on the activity read: its name, ids of ours, a day and a ticker, never what was typed.
   * A page that has lost its Host keeps all it has read: its reads wait, no command leaves it, nor what a person's press
   * begins with a read, and the same instance alone ends that (`Window.syncHost` says it in one line). */
  const host = {instance: '', heard: 0, lost: false, stopping: false, asking: null, seeking: null, back: null, found: null, timer: null};
  const LOOK = {quiet: 5000, wait: 5000, again: [0, 500, 1500], lost: 10000, hidden: 15000, reading: 60000}; // ms
  const UNREACHABLE = 'local_web.service_unreachable', UNKNOWN = 'local_web.outcome_unknown', SERVICE_ENDED = 'local_web.service_ended', STOPPING = 'local_application.dispatcher_closed';
  const outcome = (code, more = {}) => Object.assign(new Error(code + ': ' + t(code)), {body: {refused: code, detail: t(code), ...more}});
  const ended = () => outcome(SERVICE_ENDED);
  async function whoAnswers() {
    try {
      const response = await fetch('/api/liveness', {credentials: 'omit', cache: 'no-store', referrerPolicy: 'no-referrer', signal: AbortSignal.timeout(LOOK.wait)});
      const {instance} = JSON.parse(await response.text());
      host.instance ||= instance || ''; // a page that never had a session waits for the one that answers now
      return instance && instance === host.instance ? 'ours' : 'another';
    } catch (e) { return e.name === 'SyntaxError' ? 'another' : 'nobody'; }
  }
  /* Whether this page's Host is there. It is asked three times, so one that is slow for a moment loses nothing. */
  function here() {
    if (host.lost || !host.instance) return Promise.resolve(!host.lost);
    return host.asking ||= (async () => {
      for (const pause of LOOK.again) {
        if (pause) await new Promise((go) => setTimeout(go, pause));
        const who = await whoAnswers();
        if (who === 'ours') { host.heard = Date.now(); return !host.lost; }
        if (who === 'another') break;
      }
      lose();
      return false;
    })().finally(() => { host.asking = null; });
  }
  const quiet = () => host.lost || Boolean(host.instance) && Date.now() - host.heard > LOOK.quiet;
  /* What a read waits for once its Host is quiet: until it is there again. */
  async function attended(signal) {
    while (host.lost || (quiet() && !(await here()))) {
      await new Promise((go, stop) => {
        const leave = () => stop(cancelled());
        signal?.addEventListener('abort', leave, {once: true});
        host.back.then(() => { signal?.removeEventListener('abort', leave); go(); });
        if (signal?.aborted) leave();
      });
    }
  }
  /* A read that is no request of this module's (a frame's address): run now, or once the Host is there. */
  const behind = (run) => { if (quiet()) void attended().then(run); else run(); };
  const told = () => { if (typeof Window !== 'undefined') Window.syncHost?.(); };
  /* `stopping`: the Host said it itself, so it is not looked for again. */
  function lose(stopping = false) {
    host.stopping ||= stopping;
    if (host.lost) return;
    Object.assign(host, {lost: true, back: new Promise((found) => { host.found = found; })});
    told();
    if (workspaceStatus === 'loading') refresh(); // what waited for its first read says no more that it is loading
    later();
  }
  function later() {
    clearTimeout(host.timer);
    // Host timer: a Host that is gone holds no wait, so the same one is looked for at a slow pace until it answers.
    host.timer = setTimeout(seek, document.hidden ? LOOK.hidden : LOOK.lost);
  }
  function seek() {
    if (!host.lost || host.stopping) return Promise.resolve();
    return host.seeking ||= (async () => {
      if (await whoAnswers() !== 'ours' || !(await renewSession()).renewed || host.stopping) return later();
      Object.assign(host, {lost: false, heard: Date.now()});
      host.found();
      told();
    })().finally(() => { host.seeking = null; });
  }
  /* The person's own input keeps their Host. It is told at most once a minute, what came since as the minute ends unless
   * the page was hidden meanwhile; no poll, hidden page or page merely in view tells it. */
  let keptAt = 0, owed = null, visit = null;
  function keep(event) {
    if (!event.isTrusted || document.hidden || host.lost || !host.instance || !sessionToken) return;
    const left = keptAt + LOOK.reading - Date.now();
    if (left <= 0) tell(); else owed ??= setTimeout(tell, left);
  }
  function tell() {
    clearTimeout(owed); owed = null;
    if (host.lost || document.hidden) return;
    keptAt = Date.now();
    visit = new AbortController();
    void request('/api/session/reading', {}, false, 'json', visit.signal).catch(() => {}); // a refusal that ends the page is `request`'s
  }
  /* The page came into view, or left it: a lost Host is looked for at once, and what was noted to be told, or is about to be, is dropped. */
  const seen = (inView) => { if (inView) void seek(); else { clearTimeout(owed); owed = null; visit?.abort(); } };
  const hear = (root, kinds = ['pointerdown', 'keydown', 'wheel', 'touchmove']) => { for (const kind of kinds) root.addEventListener(kind, keep, {capture: true, passive: true}); };
  /* Every request of the page: behind its Host, and said to nobody else. `press`: a read that a person's press begins,
   * refused at once where the Host is gone; a click never takes effect later. */
  async function request(path, payload, allowUnavailable = false, representation = 'json', signal = undefined, press = false) {
    if (payload !== undefined && EXAMPLE) throw unheld('example.read_only', t('workbench.example.read_only'));
    const command = payload !== undefined;
    for (let again = 0; ; again++) {
      if (host.lost && (command || press)) throw ended();
      if (command ? host.instance && !(await here()) : press && quiet() && !(await here())) throw ended();
      if (command && signal?.aborted) throw cancelled(); // the page was left while its Host was asked for
      if (!command && !press && quiet()) await attended(signal); // a Host just heard costs a read nothing, not a turn
      try { return await send(path, payload, allowUnavailable, representation, signal); } catch (e) {
        if (command && e.body?.failure_code === STOPPING) lose(true);
        else if (!command && e.body?.next_action === REOPEN) { lose(); continue; } // the session is not known
        else if (command && e.body?.refused === UNKNOWN) void here().then((there) => { if (there) void resync(); }); // what stands now tells
        if (command || !host.instance || e.body?.refused !== UNREACHABLE) throw e;
        if (press) throw await here() ? e : ended(); // it ends with the connection that carried it: a press is made again by its reader
        if (await here() && again > 1) throw e;
      }
    }
  }
  async function send(path, payload, allowUnavailable, representation, signal) {
    if (payload !== undefined && !sessionToken) throw Error('local_web.session_required_refresh');
    const sentToken = sessionToken;
    let response, text;
    try {
      response = payload === undefined ? await wireRead(path, signal) : await fetch(path, {credentials: 'same-origin', method: 'POST',
        headers: {Accept: acceptedMedia, 'Content-Type': jsonMedia, 'X-Alphalattice-Session': sessionToken,
          'X-Alphalattice-Language': viewerLanguage()}, body: JSON.stringify(payload)});
      text = payload === undefined ? response.text : await response.text();
    } catch (e) {
      if (e.name === 'AbortError' || signal?.aborted) throw cancelled();
      if (e.body) throw e; // the example says itself what it does not hold
      // No answer at all (the service stopped or is restarting, or the path to it is gone). That is not an owner's
      // refusal and is named apart from one, with the browser's own words kept: nothing was read, but a command may
      // have been taken before its answer was lost, and no browser says which.
      if (payload !== undefined) throw outcome(UNKNOWN, {transport: e.message});
      const outage = new Error(UNREACHABLE + ': the service could not be reached, so nothing was read (' + e.message + '). Read again once the service answers.');
      outage.body = {refused: UNREACHABLE, transport: e.message};
      throw outage;
    }
    const media = mediaType(response);
    if (representation === 'html' && response.ok && media === 'text/html') { host.heard = Date.now(); return {value: null, text}; }
    let value;
    try { value = decodeAnswer(text, media); if (!value) throw Error('no answer'); } catch (e) {
      if (payload !== undefined) throw outcome(UNKNOWN, {status: response.status}); // it may have been taken all the same
      const unreadable = new Error('local_web.service_answer_unreadable: the service answered ' + response.status + ' with something other than JSON; nothing is inferred from it. Read again once the service answers.');
      unreadable.body = {refused: 'local_web.service_answer_unreadable', status: response.status};
      throw unreadable;
    }
    host.heard = Date.now();
    // Negotiation can give an existing Task or descriptive unavailable answer an HTTP
    // error status. The legacy answer still drives the Task or unavailable view.
    const existingTask = typeof value.task_id === 'string' && value.task_id && typeof value.lifecycle === 'string';
    const acceptsProblemAnswer = media === problemMedia
      && (existingTask || (allowUnavailable && value.failure_code && !value.task_id));
    // a transport's refusal names its code (`refused`: a string); an answer may hold a list of that name (CONTROLS' refused controls, U73)
    if ((!response.ok && !acceptsProblemAnswer) || String(value.status || value.disposition).startsWith('REFUSED') || (!allowUnavailable && value.failure_code && !value.task_id) || typeof value.refused === 'string') {
      // The mutation was sent and refused before dispatch: the service's preflight did not
      // accept the page's session token (its cookie or header), so nothing was read or
      // admitted. One renewal is tried and checked; the refused request is never resent by
      // itself -- on success the person confirms again, on failure they reload the page.
      if (payload !== undefined && ['local_web.session_token_invalid', 'local_web.session_token_absent'].includes(value.refused)) {
        const renewal = await renewSession(sentToken);
        if (renewal.reopen) lose();
        if (host.lost) throw ended();
        const refused = value.refused + ': the request was sent and refused before dispatch; its session token was not accepted and nothing was admitted.';
        const outcome = new Error(renewal.renewed
          ? 'local_web.session_renewed: ' + refused + ' The session was renewed; confirm again to send it.'
          : 'local_web.session_renewal_failed: ' + refused + ' Renewing the session failed (' + renewal.reason + '); reload the page for a new session, then confirm again.');
        outcome.body = value;
        throw outcome;
      }
      const {code, detail} = refusalParts({body:value, message:''});
      const refusal = new Error([code || 'Request refused', detail].filter(Boolean).join(': '));
      refusal.body = value; // the owner's typed refusal fields, for a caller that reads them
      throw refusal;
    }
    return {value, text};
  }
  /* One checked renewal (U1): the session read re-issues the token under the cookie the launch URL
   * gave; the document route issues none (HB). Each answer is checked and the token must be a
   * non-empty string other than the one just refused; anything else is a failed renewal with its
   * reason, and the refused token is left as it is (never presented as new). A refusal naming
   * `REOPEN_FROM_LAUNCH_URL` ends the page: the Host knows no session of it. No mutation is sent here. */
  async function renewSession(refusedToken) {
    let response;
    try {
      response = await wireRead('/api/session');
    } catch (e) {
      return {renewed: false, reason: e.message};
    }
    let session = null;
    try { session = decodeAnswer(response.text, mediaType(response)); } catch (e) { return {renewed: false, reason: response.ok ? 'the session read is not JSON' : 'the session read answered ' + response.status}; }
    if (!response.ok) return {renewed: false, reopen: session?.next_action === REOPEN, reason: 'the session read answered ' + response.status};
    const token = session && typeof session === 'object' ? session.session_token : undefined;
    if (typeof token !== 'string' || !token) return {renewed: false, reason: 'the session read carries no token'};
    if (token === refusedToken) return {renewed: false, reason: 'the session read returned the token that was refused'};
    if (host.instance && session.instance !== host.instance) return {renewed: false, reopen: true, reason: 'another instance answered'};
    sessionToken = token;
    return {renewed: true};
  }
  const read = async (path, allowUnavailable = false, signal = undefined, press = false) => (await request(path, undefined, allowUnavailable, 'json', signal, press)).value;
  /* an operation's route as the session names it -- the Host's one table (`local_web_session`); a page keeps
   * no map of its own. An operation the session does not name is refused by name, never guessed. */
  const offers = (operation) => Boolean(workspace?.routes?.[operation]?.path);
  // a request that writes (a preview's admission among them) is a POST in the session's routes; a read is not
  const posts = (operation) => workspace?.routes?.[operation]?.method === 'POST';
  function route(operation) {
    if (!offers(operation)) throw Error('local_web.operation_route_absent: ' + operation);
    return workspace.routes[operation].path;
  }
  const post = async (path, payload) => (await request(path, payload)).value;
  function setTasks(tasks, refusals = []) {
    const was = new Map(activeTasks.map((v) => [v.task_id, v.lifecycle]));
    activeTasks = tasks.map((v) => ({...v, status: v.lifecycle, kind: v.task_kind}));
    taskOwners = new Map(activeTasks.map(v => [v.task_id, v]));
    taskRefusals = refusals;
    app.tasks = activeTasks;
    settledSince(was);
    if (was.size && activeTasks.some((v) => was.get(v.task_id) !== v.lifecycle)) resync();
  }
  /* A Task that stopped moving since the last report is said once, by the activity reader (a toast; in
   * the background, a system notification the viewer turned on); the first read reports nothing, and
   * a report of the same move by the other path finds it already moved (the user, 2026-09-25). */
  function settledSince(was) {
    if (!was.size || typeof LiveActivity === 'undefined' || !LiveActivity.taskSettled) return;
    for (const v of activeTasks) {
      const before = was.get(v.task_id);
      if (before && before !== v.lifecycle && stateMoving(before) && !stateMoving(v.lifecycle)) LiveActivity.taskSettled(v);
    }
  }
  /* Projections that arrived with the activity feed: a Task admitted elsewhere joins the list
   * (or replaces its own older projection) so the dock count is truthful between task reads. */
  function mergeTasks(projections) {
    const was = new Map(activeTasks.map((v) => [v.task_id, v.lifecycle]));
    const byId = new Map(activeTasks.map((v) => [v.task_id, v]));
    const refusedById = new Map(taskRefusals.map((v) => [v.task_id, v]));
    let moved = false;
    for (const v of projections) {
      if (v.status === 'REFUSED') { byId.delete(v.task_id); refusedById.set(v.task_id, v); continue; }
      refusedById.delete(v.task_id);
      const previous = byId.get(v.task_id);
      if (previous?.lifecycle !== v.lifecycle) moved = true;
      // Activity reports the version without recovery attention; keep that owner's fact
      // only while it still describes the same canonical Task record.
      const carried = !Object.hasOwn(v, 'attention') && v.task_record_hash && v.task_record_hash === previous?.task_record_hash
        ? {attention: previous.attention} : {};
      byId.set(v.task_id, {...carried, ...v, status: v.lifecycle, kind: v.task_kind});
    }
    activeTasks = [...byId.values()];
    taskOwners = byId;
    taskRefusals = [...refusedById.values()];
    app.tasks = activeTasks;
    settledSince(was);
    if (moved) resync();
  }
  /* A Task's lifecycle as a listing recorded it (the research history, the experiments), overlaid
   * by Task Control's projection when one has arrived since -- the activity feed and the Task reads
   * keep those current: an ended word is final; any other gives way to the newer report (W, the
   * user's reading 2026-09-23: a finished run stayed blue in every list until a reload). */
  const ENDED = new Set(['SUCCEEDED', 'FAILED', 'CANCELLED', 'REFUSED']);
  const lifecycleOf = (taskId, recorded) => (ENDED.has(recorded) ? recorded : activeTasks.find((v) => v.task_id === taskId)?.lifecycle || recorded);
  const rowTaskId = (row) => row.task_id || row.object?.task_id || row.raw?.task_id || row.id;
  const rowTaskHash = (row) => row.task_record_hash || row.object?.task_record_hash || row.raw?.task_record_hash;
  const taskAttention = (row) => {
    const owner = row.attention ? row : row.object?.attention ? row.object : row.raw?.attention ? row.raw : taskOwners.get(rowTaskId(row));
    const fact = owner?.attention, current = taskOwners.get(rowTaskId(row));
    return fact && (!owner.task_record_hash || owner.task_record_hash === fact.task_record_hash) && (!current || current.task_record_hash === fact.task_record_hash) ? fact : null;
  };
  const taskSuccessor = (row) => {
    const fact = taskAttention(row);
    const current = fact && taskOwners.get(fact.successor_task_id);
    return fact?.unresolved === false && fact.resolution === 'SUCCESSOR_SUCCEEDED' && fact.successor_task_id && fact.successor_task_hash && fact.successor_lifecycle === 'SUCCEEDED' && (!current || current.task_record_hash === fact.successor_task_hash) ? fact : null;
  };
  /* A canonical successor is one item; its earlier stop remains an exact, disclosed row.
   * A successor outside this loaded collection has only its owner's exact Task reference. */
  function groupTaskSuccessors(rows) {
    const earlier = new Map(), folded = new Set(), references = new Map(), fronts = new Map(), byTask = new Map();
    for (const row of rows) {
      const id = rowTaskId(row), versions = byTask.get(id) || new Map(), hash = rowTaskHash(row);
      if (!versions.has(hash)) versions.set(hash, row);
      byTask.set(id, versions);
    }
    for (const row of rows) {
      const fact = taskSuccessor(row);
      const successor = fact && byTask.get(fact.successor_task_id)?.get(fact.successor_task_hash);
      if (!fact) continue;
      if (!successor) {
        let front = references.get(fact.successor_task_id);
        if (!front) {
          front = {id: fact.successor_task_id, task_id: fact.successor_task_id, kind: 'Task', name: 'Task', status: stateName(lifecycleOf(fact.successor_task_id, fact.successor_lifecycle)), successorReference: fact, earlierStops: []};
          references.set(fact.successor_task_id, front); fronts.set(row, front);
        }
        front.earlierStops.push(row); folded.add(row); continue;
      }
      const stops = earlier.get(successor) || []; stops.push(row); earlier.set(successor, stops); folded.add(row);
    }
    return rows.flatMap(row => fronts.has(row) ? [fronts.get(row)] : folded.has(row) ? [] : [earlier.has(row) ? {...row, earlierStops: earlier.get(row)} : row]);
  }
  /* When Task Control reports a Task's lifecycle moving, the listings are read again -- the
   * history's newest page and the experiments, together -- and the page repaints: a run that ends
   * turns green where it is listed, a new one joins its lists. One read at a time; a move reported
   * meanwhile reads once more after it; a failed read keeps what is painted. */
  let resyncing = false, resyncAgain = false;
  /* a page's read that a Task's move can change (the daily update's outcome and next run) is
   * registered here and read again with the lists, so every page showing it is current without a reload. */
  const taskReaders = new Set();
  const followTasks = (reader) => { taskReaders.add(reader); };
  async function resync() {
    homeVersion++;
    if (workspaceStatus !== 'ready') return; // the first read lists them
    if (resyncing) { resyncAgain = true; return; }
    resyncing = true;
    const ticket = ++historyGeneration;
    try {
      const [value] = await Promise.all([readHistory(new URLSearchParams({history_limit: 50}), ticket), refreshExperiments(true), refreshDecisions(), ...[...taskReaders].map((reader) => reader())]);
      if (!value || ticket !== historyGeneration) return;
      const first = uniqueRows(value.entries || [], row => row.entry_id), ids = new Set(first.map((e) => e.entry_id));
      histories = [...first, ...histories.filter((e) => !ids.has(e.entry_id))]; // the pages read further down stay
      historyRefusals = uniqueRows([...(value.blocked_entries || []), ...historyRefusals], refusalKey);
      if (!historyInitialized || (!historyCursors.size && histories.length <= first.length && historyCursor)) historyCursor = historyCursors.has(value.next_cursor) ? null : value.next_cursor;
      historyInitialized = true;
    } catch (e) {
      // nothing is inferred from a failed read: the lists keep what they showed
    } finally {
      resyncing = false;
      refresh();
      if (resyncAgain) { resyncAgain = false; resync(); }
    }
  }
  function setInputs(body) {
    inputVersions=(body?.inputs || []).flatMap(item=>(item.versions || []).map(v=>({
      id:item.input_id,binding_hash:v.binding_hash,name:item.input_id,date:v.end || '',
      start:v.start || null,cutoff:v.end || null,available:v.available===true,lifecycle:v.lifecycle,pinned:v.configured_default===true})));
    app.inputs=inputVersions;
  }
  const load = (next) => settle(++generation, next);
  function acceptSource(value, keepReadingPlace = false) {
    source = value && typeof value === 'object' ? value : null;
    status = source ? 'ready' : 'empty';
    accepted = {mode: portfolioPerformanceMode, update: portfolioUpdate};
    if (!source?.subject) return;
    app.book = source.subject.task_id;
    app.input = source.subject.input_id;
    app.session = source.subject.session;
    if (!keepReadingPlace) {
      Inspect.resetWindow();
      Inspect.selectObservation(Math.max(0, (get('series', []).length || 1) - 1));
    }
  }
  async function settle(ticket, next) {
    if (opening && opening.ticket !== ticket) opening = null; // a plain load supersedes an unfinished open
    if (typeof next === 'function') loader = next;
    status = 'loading'; error = ''; refresh();
    try {
      const value = await (typeof next === 'function' ? next() : next);
      if (ticket !== generation) return;
      acceptSource(value);
    } catch (reason) {
      if (ticket !== generation) return;
      status = 'error'; error = String(reason?.message || reason);
    }
    refresh();
  }
  const kindName = (kind) => ({
    'portfolio.policy-development': 'Portfolio study', 'alpha.model-development': 'Alpha modeling', // law 134: the dock's word for the kind's list
    'factor.screening-development': 'Factor screening', 'risk.covariance-development': 'Risk modeling',
    'CRO_REVIEW': 'CRO review', 'INSTALLED_RESULT': 'Installed strategy result', 'TASK_RECORD': 'Task record',
    'CONTINUOUS_UPDATE': 'Continuous update',
  })[kind] || kind;
  const stateName = (state) => ({
    SUCCEEDED: 'historical', BLOCKED: 'blocked', CANCELLED: 'cancelled',
    RECOVERY_REQUIRED: 'recovery_required', DEFERRED: 'deferred', RUNNING: 'running',
    QUEUED: 'queued', REVIEW_PENDING: 'review_pending',
  })[state] || 'metadata';
  // The input version an entry or study was bound to. Its recorded cutoff is absent (null) when the
  // owner recorded none; `available` is local source-file presence, never integrity verification.
  const inputVersion = (bindingHash) => (bindingHash ? inputVersions.find((v) => v.binding_hash === bindingHash) || null : null);
  const dateOf = (iso) => (iso ? dayOf(iso) || String(iso).slice(0, 10) : null); // law 133: the reader's day
  // Declared parameters come from the existing experiment listing, joined by task id: one
  // request for the whole collection, never a readback per row, and absent when it was refused.
  const declaredOf = (taskId) => (taskId && experiments ? experiments.find((v) => v.task_id === taskId) || null : null);
  const historyRows = () => histories.map((entry) => {
    const declared = declaredOf(entry.task_id); // a review shares its subject's task id; only same-kind rows join
    const facts = LiveViews.studyFacts(declared?.kind === entry.kind ? declared : {kind: entry.kind}, entry);
    return {
      id: entry.entry_id, kind: kindName(entry.kind), status: stateName(lifecycleOf(entry.task_id, entry.status)),
      name: kindName(entry.kind), summary: facts.summary, words: facts.words, wordsMarkup: facts.wordsMarkup, reference: facts.reference, ref: facts.ref,
      origin: facts.origin, interval: facts.interval, mode: 'readback',
      input: entry.input_id || '', ...LiveViews.inputState(entry.input_binding_hash),
      recordedAt: dateOf(entry.recorded_at), holdingsSession: entry.book?.portfolio_session || null,
      note: entry.failure_code || '', task_id: entry.task_id, raw: entry,
    };
  });
  const portfolioEntries = () => histories.filter((x) => ['portfolio.policy-development','INSTALLED_RESULT'].includes(x.kind) && x.status === 'SUCCEEDED');
  /* Runs: everything that ran or runs as one shape -- {id, kind, name, state, starter,
   * started, finished, running_seconds, current, verified, object} -- from the owners' projections: the Tasks
   * ('task'), the data updates and preparations among them ('update'), the Team's retained
   * sessions ('session', the Team's own reading). `groupByDay` orders runs newest first under
   * the date, by the owner's instant -- the date itself, never a relative day word (   * a recorded instant is a fact; a word about the present is a claim the replay must not make). */
  const RUN_KINDS = {update: new Set(['workspace_data_update', 'workspace_preparation'])};
  // A Task stopped for a data decision is waiting for it (A2A's input-required), not broken.
  const decisionOwed = (v) => v.lifecycle === 'BLOCKED' && (v.latest_failure_code || v.failure_code) === 'data.truth_review_required';
  /* Whether the Daily waits for a price only a person can judge: the update its schedule says it ran stopped for one. A
   * person's own update runs the same operation and stops on the same code, so nothing else tells them apart; null while
   * the schedule is not read. */
  const dailyHeld = ({value, refused}) => !value || refused ? null : value.status !== 'DISABLED' && undecidedTasks().some((v) => v.task_id === value.last_attempt_in_service?.outcome?.task_id && decisionOwed(v));
  function runsOf(kind = 'task') {
    if (kind === 'session') return typeof LiveTeam !== 'undefined' && LiveTeam.runs ? LiveTeam.runs() : [];
    const starter = (id) => (typeof LiveActivity !== 'undefined' && LiveActivity.starterOf ? LiveActivity.starterOf(id) : '');
    return activeTasks.filter((v) => kind === 'task' || RUN_KINDS[kind].has(v.task_kind)).map((v) => ({id: v.task_id, kind: v.task_kind, name: LiveViews.nameOf(v).name, markup: LiveViews.nameOf(v).markup || null, state: decisionOwed(v) ? 'DATA_DECISION_PENDING' : v.lifecycle, starter: starter(v.task_id), started: v.running_since || '', finished: stateMoving(v.lifecycle) ? '' : v.last_activity_at || '', running_seconds: v.running_seconds, current: v.current_stage || '', verified: [v.verified_stage_count, v.total_stage_count], object: v}));
  }
  const runAt = (r) => String(r.finished || r.started || '');
  function groupByDay(runs) {
    const dayKey = (r) => { const d = dayOf(runAt(r)); return !d ? t('Undated') : when(d); }; // law 133: the reader's day
    const groups = new Map();
    for (const r of [...runs].sort((a, b) => runAt(b).localeCompare(runAt(a)))) { const k = dayKey(r); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(r); }
    return groups;
  }
  async function refreshExperiments(keep = false) { // keep: a background re-read that fails keeps the listing it had
    const ticket = ++experimentsGeneration;
    try {
      const value = await read('/api/experiments');
      if (ticket !== experimentsGeneration) return;
      experiments = value.experiments || []; experimentRefusals = value.refusals || []; experimentsError = '';
    } catch (reason) {
      if (ticket !== experimentsGeneration) return;
      if (keep && experiments) return;
      experiments = []; experimentRefusals = []; experimentsError = String(reason?.message || reason); // rows fall back to history metadata
    }
  }
  /* What waits on a person (U5): the Host reads every owner's part at one moment and names each
   * decision's request; the page reads that answer whole and never assembles its own. A failed read
   * keeps the rows it had and says it was not read. */
  async function refreshDecisions() {
    const ticket = ++decisionsGeneration;
    decisionsReading = true;
    try {
      await afterOwn();
      if (ticket !== decisionsGeneration) return;
      const value = await read('/api/decisions');
      if (ticket !== decisionsGeneration) return;
      decisions = value.decisions || []; decisionsError = '';
    } catch (reason) {
      if (ticket !== decisionsGeneration) return;
      decisionsError = String(reason?.message || reason);
    }
    decisionsReading = false;
    const entry = decisionsEntry;
    decisionsEntry = null;
    if (entry && !decisionsError && upgradeWaits() && navigationCurrent(entry)) { app.page = 'upgrade'; replaceHash({page: 'upgrade'}); }
  }
  const upgradeWaits = () => Boolean(decisions?.some(d => d.kind === 'UPGRADE'));
  async function readHistory(query, ticket) {
    try {
      const value = await read('/api/research-history?' + query);
      if (ticket === historyGeneration) historyError = null;
      return value;
    } catch (reason) {
      if (ticket === historyGeneration) historyError = reason?.body || {status: 'REFUSED', detail: 'History could not be read'};
      return null;
    }
  }
  async function refreshHistory(more = false) {
    if (more && !historyCursor) return;
    if (more && historyPaging?.generation === historyGeneration && historyPaging.cursor === null) return historyPaging.promise;
    if (more && historyPaging?.generation === historyGeneration && historyPaging.cursor === historyCursor) return historyPaging.promise;
    const ticket = more ? historyGeneration : ++historyGeneration, cursor = more ? historyCursor : null;
    if (!more) historyCursors.clear();
    const query = new URLSearchParams({history_limit: 50});
    if (cursor) query.set('history_cursor', cursor);
    const paging = {generation: ticket, cursor, promise: null};
    historyPaging = paging;
    paging.promise = (async () => {
      try {
        const [value] = await Promise.all([readHistory(query, ticket), more ? null : refreshExperiments()]);
        if (ticket !== historyGeneration || (more && cursor !== historyCursor)) return;
        if (!value) return;
        histories = uniqueRows([...(more ? histories : []), ...(value.entries || [])], row => row.entry_id);
        historyRefusals = uniqueRows([...(more ? historyRefusals : []), ...(value.blocked_entries || [])], refusalKey);
        if (cursor) historyCursors.add(cursor);
        historyCursor = value.next_cursor && !historyCursors.has(value.next_cursor) ? value.next_cursor : null;
        historyInitialized = true;
      } finally {
        if (historyPaging === paging) historyPaging = null;
        refresh();
      }
    })();
    refresh();
    return paging.promise;
  }
  function bareEntry(h = hashParams(), q = new URLSearchParams(location.search)) {
    return !h.get('page') && !q.has('review_experiment') && !q.has('review_update') && !h.get('book') && !q.get('task_id') && !h.get('study') && !h.get('foundation') && !h.get('task') && !q.get('task') && !h.get('plan') && !q.get('plan') && !q.get('history') && q.get('panel') !== 'workspace' && !h.get('feature_plan') && !q.get('feature_plan');
  }
  function entryPage(h = hashParams(), q = new URLSearchParams(location.search)) {
    if (!bareEntry(h, q)) return null;
    if (workspace?.execution_mode === 'UPGRADE') return 'upgrade'; // the Host serves only its first start's plan
    if (h.get('follow') || preparation && !preparation.inputs?.length) return 'overview';
    return upgradeWaits() ? 'upgrade' : null;
  }
  async function connect() {
    const ticket = ++connectionGeneration;
    let navigation = navigationIntent();
    // The first open shows the loading box; a later read (Refresh) keeps the page painted and
    // repaints once the owners have answered, so nothing blinks or restarts.
    const again = workspaceStatus === 'ready';
    if (!again) { workspaceStatus = 'loading'; refresh(); }
    workspaceError = ''; decisionsEntry = null; working = null;
    try {
      // (the latency table): the history and experiments reads need nothing from the
      // session and start beside it; the object's own read waits for it (the page's admission).
      // What waits on a person starts with them and the page does not wait for it: its own
      // place says it is being read, and the answer repaints that place when it comes.
      const first = Promise.all([read('/api/session?context=1'), refreshHistory()]);
      void refreshDecisions().then(() => { if (ticket === connectionGeneration && workspaceStatus === 'ready') refresh(); });
      const [session] = await first;
      if (ticket !== connectionGeneration) return;
      // Pressed on another site's page, the launch link opens the page without the cookie it has just set (SameSite=Strict),
      // so as the Host serves it to anyone: a trial's is asked for once more, and comes with its label.
      if (session.workspace_purpose === 'TRYOUT' && !document.getElementById('tryout-banner') && performance.getEntriesByType('navigation')[0]?.type !== 'reload') { location.reload(); return; }
      const {session_token: token, ...safe} = session;
      if (host.instance && safe.instance !== host.instance) { lose(); return connect(); } // its token is not taken
      sessionToken = token;
      host.instance = safe.instance || '';
      workspace = safe;
      const context = safe.research_context || {};
      setInputs(context.inputs);
      setTasks(context.tasks?.tasks || [], context.tasks?.refusals || []);
      app.workspace = safe.workspace_id;
      preparation = context.preparation?.status ? context.preparation : null;
      app.tasks = activeTasks;
      workspaceStatus = 'ready';
      // the chrome names the workspace as soon as it is known: a page that patches its sections
      // (the Team console) never re-renders the shell by itself
      if (typeof Window !== 'undefined') Window.render();
      // Connection populates the shared workspace, but its launch link belongs to the
      // initial navigation. A page chosen while these reads waited owns every way on.
      if (!navigationCurrent(navigation)) { LiveResearch.ready(); refresh(); return; }
      const q = new URLSearchParams(location.search);
      const h = new URLSearchParams(location.hash.slice(1));
      const selected = h.get('book') || q.get('task_id');
      const featurePlan = h.get('feature_plan') || q.get('feature_plan');
      const reviewAddress = q.has('review_experiment') || q.has('review_update');
      // A bare followed entry starts on Home until its owner has work to show. Without a
      // verified research input Home opens preparation; explicit destinations keep their route.
      const bare = bareEntry(h, q);
      const entrance = entryPage(h, q);
      if (entrance) { app.page = entrance; replaceHash({page: entrance}); }
      if (bare) navigation = navigationIntent();
      if (bare && !entrance && decisionsPending()) decisionsEntry = navigation;
      if (!h.get('page') && reviewAddress) {
        // These issued addresses name the owner's exact book, not a latest Portfolio result.
        // Keep missing/empty/mixed fields for its existing typed selector refusals.
        const fields = [['review_experiment', 'experiment_task_id'], ['r', 'experiment_receipt_hash'], ['d', 'portfolio_session'], ['review_update', 'update_task_id'], ['p', 'update_publication_hash'], ['b', 'position_basis']];
        const selector = Object.fromEntries(fields.filter(([key]) => q.has(key)).map(([key, field]) => [field, q.get(key)]));
        const pending = LiveReview.open(selector, '', 'handoff');
        navigation = navigationIntent();
        await pending;
      } else if (selected && !h.get('study') && !h.get('foundation') && /^[0-9a-f-]{36}$/i.test(selected)) {
        const known = experiments?.find(v=>v.task_id===selected);
        const studyPage = {'factor.screening-development':'factor','alpha.model-development':'alpha','risk.covariance-development':'risk'}[known?.kind];
        if (studyPage) {app.book='';replaceHash({book:'',session:''});await LiveStudy.open(selected,studyPage);}
        else {
          const pending = openPortfolio(selected, h.get('session') || q.get('portfolio_session'), h.get('page') || 'portfolio', h.get('compare') || null, null, h.get('performance') === 'forward' || q.get('performance') === 'forward' ? 'forward' : 'historical', null, h.get('forward_update') || '');
          navigation = navigationIntent();
          await pending;
        }
      } else if (!h.get('page') && q.get('history')) {
        navigation = beginNavigation();
        await openEntry(q.get('history'), false, q.get('portfolio_session'), navigation);
      } else {
        if (!h.get('page') && q.get('panel') === 'workspace') { app.page = 'data'; replaceHash({page: 'data'}); }
        refresh();
      }
      if (ticket !== connectionGeneration || !navigationCurrent(navigation)) return;
      // A shared PLAN link opens the editor with that PLAN beside the draft; never adopted by
      // itself, and never over a page the reader had moved on to (a reload keeps their page).
      const plan = h.get('page') && h.get('page') !== 'lab' ? null : h.get('plan') || q.get('plan');
      if (plan) { app.page = 'lab'; replaceHash({page: 'lab', plan}); refresh(); }
      LiveResearch.ready();
      const task = hashParams().get('task') || (!h.get('task') ? q.get('task') : '');
      if (task && !hashParams().get('task')) replaceHash({task});
      Inspect.reopenFromAddress();
      if (featurePlan && !h.get('page') && !task) { app.page = 'features'; replaceHash({page: 'features', feature_plan: featurePlan}); refresh(); } // the client's link to a saved PLAN opens its page
      const follow = h.get('follow');
      if (follow) LiveActivity.setFollowing(follow, h.get('follow_paused') === '1');
    } catch (reason) {
      if (ticket !== connectionGeneration) return;
      workspaceStatus = 'error'; workspaceError = String(reason?.message || reason);
      refresh();
    }
  }
  /* Open one saved book at one date. The projection is the only read: its verified body already
   * carries the policy and source references the page shows. The comparison member travels with
   * the open and is requested, on the compare page, only once this same open is still current. */
  /* `update` stands a day the book ran at one earlier update; '' at the book's latest. */
  function openPortfolio(task, session, page = 'portfolio', compareWith = null, place = null, performanceMode = 'historical', navigation = null, update = '') {
    performanceMode = performanceMode === 'forward' ? 'forward' : 'historical';
    if (performanceMode === 'historical') update = '';
    if (opening && opening.language === viewerLanguage() && navigationCurrent(opening.navigation) && opening.task === task && opening.session === (session || null) && opening.page === page && opening.compareWith === (compareWith || '') && opening.performanceMode === performanceMode && opening.update === update) return opening.promise;
    const pending = readPortfolio(task, session, page, compareWith, place, performanceMode, navigation, update);
    if (opening) opening.promise = pending;
    return pending;
  }
  async function readPortfolio(task, session, page, compareWith, place, performanceMode, navigation, update) {
    // the same book on another day is a patch of the shown book; the book must be the
    // one shown (`app.book`), not only the one last read -- after the way up the list is shown
    // and the source is still held (2026-09-21, the user's reading: the row did nothing, twice)
    const sameBook = DATA_PAGES.has(page) && app.page === page && app.book === task && status === 'ready' && source?.subject?.task_id === task;
    const previous = {source, opened, session: source?.subject?.session || app.session, performanceMode: portfolioPerformanceMode, update: portfolioUpdate};
    const intent = {ticket: ++generation, navigation: navigation ?? beginNavigation(), task, session: session || null, page, compareWith: compareWith || '', performanceMode, update, language: viewerLanguage(), inPlace: sameBook};
    const holdingsOnlyRead = sameBook
      && Boolean(session)
      && session !== previous.session
      && intent.performanceMode === 'historical'
      && previous.performanceMode === 'historical';
    opening = opened = intent;
    portfolioPerformanceMode = intent.performanceMode; portfolioUpdate = update;
    resetComparison();
    if (riskLinks.task !== task) riskLinks = {task: null, links: null, error: ''};
    // This reader writes the book's route in place. The one history entry for the place being
    // left -- the exact Team scene (session, actor, event), a study, the History list -- is
    // made by the explicit navigation that called it (`objectEntry`), never here: a load, a
    // Back/Forward re-open, a date change and a reload pass through this same open.
    app.page = page; app.book = task; app.compareOther = intent.compareWith;
    visitPage(page); // establish the destination visit before its loading repaint closes the prior page
    const params = {task_id: task};
    if (session) params.portfolio_session = session;
    if (intent.performanceMode === 'forward') params.performance = 'latest';
    if (update) params.update_task_id = update;
    if (holdingsOnlyRead) params.scope = 'holdings';
    replaceHash({page, book: task, session: session || '', compare: intent.compareWith, performance: intent.performanceMode === 'forward' ? 'forward' : '', forward_update: update, ...(intent.performanceMode === 'forward' || sameBook ? {} : {date: ''}), study: '', foundation: ''});
    if (sameBook) {
      // The selector and retained rows describe the accepted date until this read answers.
      // The open's requested date still owns rapid steps and supersedes an earlier choice.
      app.session = previous.session;
      refresh();
      try {
        let value = await pageRead('/api/workbench/portfolio?' + new URLSearchParams(params));
        if (intent.ticket !== generation || !navigationCurrent(intent.navigation)) return;
        if (holdingsOnlyRead) {
          const prior = previous.source?.subject;
          const sameSavedResult = typeof prior?.result_hash === 'string'
            && prior.result_hash.length > 0
            && value?.subject?.task_id === task
            && value.subject.task_id === prior.task_id
            && value.subject.session === session
            && value.subject.result_hash === prior.result_hash;
          if (sameSavedResult) {
            const retained = {};
            for (const key of ['rolling_performance', 'forward_holdings']) {
              if (Object.hasOwn(previous.source, key)) retained[key] = previous.source[key];
            }
            value = {...value, ...retained};
          } else {
            // A scoped response may not carry new daily facts. If its saved result identity moved,
            // get the full owner read before accepting it; never attach the prior facts by task id alone.
            const fullParams = {...params};
            delete fullParams.scope;
            value = await pageRead('/api/workbench/portfolio?' + new URLSearchParams(fullParams));
            if (intent.ticket !== generation || !navigationCurrent(intent.navigation)) return;
          }
        }
        if (!value?.subject || value.subject.task_id !== task) throw new Error('portfolio_application.result_readback_mismatch');
        error = '';
        acceptSource(value, true);
      } catch (reason) {
        if (intent.ticket !== generation || !navigationCurrent(intent.navigation)) return;
        source = previous.source; opened = previous.opened; opening = null; app.session = previous.session; portfolioPerformanceMode = previous.performanceMode; portfolioUpdate = previous.update;
        replaceHash({session: previous.session, performance: previous.performanceMode === 'forward' ? 'forward' : '', forward_update: previous.update});
        refresh();
        if (place) laneTo(place);
        notify(t('Session unchanged') + ': ' + String(reason?.message || reason));
        return;
      }
      opening = null;
      if (!navigationCurrent(intent.navigation) || app.book !== task || app.page !== page) return;
      replaceHash({session: source.subject.session, ...(intent.performanceMode === 'forward' ? {} : {date: ''})});
      refresh();
      if (place) laneTo(place);
      if (page === 'compare' && intent.compareWith) await compare(intent.compareWith);
      return;
    }
    await settle(intent.ticket, () => pageRead('/api/workbench/portfolio?' + new URLSearchParams(params)));
    if (intent.ticket !== generation) return; // a newer open (another book, or this book at another date) owns the page now
    opening = null;
    if (status !== 'ready' || source?.subject?.task_id !== task) return;
    // The route is written only while this book is still the view being shown: a reader who
    // moved to another page meanwhile keeps that page and route; the book stays opened.
    if (!navigationCurrent(intent.navigation) || app.book !== task || app.page !== page) return;
    replaceHash({session: source.subject.session});
    if (app.page === 'compare' && intent.compareWith) await compare(intent.compareWith); // elsewhere the member is kept and read when the compare page is shown
  }
  async function rereadPortfolioPerformance() {
    if (portfolioReading() || !['portfolio', 'performance'].includes(app.page) || document.visibilityState === 'hidden' || status !== 'ready' || source?.subject?.source_kind !== 'INSTALLED_RESULT' || !source?.subject?.task_id) return;
    return openPortfolio(source.subject.task_id, source.subject.session || null, app.page, app.compareOther || null, null, portfolioPerformanceMode, null, portfolioUpdate);
  }
  taskReaders.add(rereadPortfolioPerformance);
  function resetComparison() {
    ++comparisonGeneration;
    comparison = null; comparisonStatus = 'empty'; comparisonError = ''; comparisonText = ''; comparisonKey = null;
  }
  // Discovery for the opened book, started when the report area is shown; one request per book
  // unless explicitly refreshed. A response is kept only while that book is still open.
  async function discoverRiskLinks(task, force = false) {
    if (!task || (!force && riskLinks.task === task)) return false;
    if (source?.subject?.task_id === task && source.subject.source_kind === 'INSTALLED_RESULT') {
      riskLinks = {task, links: [], error: ''}; return true;
    }
    const requestState = {task, links: null, error: ''};
    riskLinks = requestState;
    const settled = (next) => { if (riskLinks === requestState && source?.subject?.task_id === task) riskLinks = next; };
    try {
      const value = await pageRead('/api/experiments/risk-links?' + new URLSearchParams({task_id: task}));
      settled({task, links: value.links || [], refusals: value.refused_links || [], error: ''});
    } catch (reason) {
      if(reason.name==='AbortError'){if(riskLinks===requestState)riskLinks={task:null,links:null,error:''};return false;}
      settled({task, links: null, error: String(reason?.message || reason)});
    }
    return true;
  }
  /* The saved result of one installed Portfolio replay Task, through the owners the Host's own
   * artifact resolver uses: the Portfolio index names each result with the Task that first produced
   * it, and the REPORT of that exact result names every Task that used it (`used_by_task_ids`, U10).
   * Exact Task metadata names its publishing or reusing manifest, then one REPORT verifies it.
   * `null` when no result names the Task; an answer for another object is a typed refusal. No cache:
   * every ask is a read. */
  async function installedResult(task) {
    const visit=visitPage();
    const selectedRead=async path=>{const value=await read(path,false,visit.controller?.signal);if(visit!==readVisit || visit.controller?.signal.aborted)throw cancelled();return value;};
    const collection=await selectedRead('/api/results?'+new URLSearchParams({task_id:task}));
    if(collection.refusals?.length){const refused=collection.refusals[0],error=new Error(refused.failure_code);error.body=refused;throw error;}
    const listed=(collection.results || [])[0];if(!listed)return null;
    if(listed.task_id!==task)throw Error('portfolio_application.result_readback_mismatch');
    const report=await selectedRead('/api/report?'+new URLSearchParams({result_hash:listed.result_hash}));
    if(report.result_hash!==listed.result_hash || !(report.used_by_task_ids || []).includes(task))throw Error('portfolio_application.result_readback_mismatch');
    return report;
  }

  /* Open one saved object the reader chose (History, a dossier card, an activity row, the
   * team scene, a follow). A reader that navigates -- a review, a study, a saved Portfolio --
   * first makes the one history entry for the place being left (`objectEntry`); the metadata
   * dialog of a record without a connected view changes no route and makes none. */
  // `push`: a reader's own choice makes one history entry (objectEntry); a step between the
  // records of a list makes none, so Back returns to the list, not to the last record
  async function openEntry(id, push = true, portfolioSession = null, navigation = null) {
    if (navigation === null) { beginNavigation(); navigation = navigationIntent(); }
    const study = id.startsWith('experiment:') ? experiments?.find(v=>v.task_id===id.slice('experiment:'.length)) : null;
    let entry = histories.find((x) => x.entry_id === id) || (study ? {...study,status:study.lifecycle} : null);
    if (!entry && (id.startsWith('result:') || id.startsWith('task:'))) {
      let exact;
      try { exact = await pageRead('/api/research-history?' + new URLSearchParams({history_entry_id:id})); }
      catch (error) { if (navigationCurrent(navigation)) throw error; return; }
      if (!navigationCurrent(navigation)) return;
      entry = (exact.entries || []).find(x=>x.entry_id===id) || null;
      if (entry) histories.push(entry);
    }
    if (!entry) {alertDialog(t('Saved reference unavailable'),t('This exact reference was not discovered. No latest result was selected.'),btn(t('Close'),'close','','button'));return;} // an alert hides its X: its one answer closes it
    if (entry.kind === 'TASK_RECORD' && entry.task_id) return LiveTasks.open(entry.task_id);
    if(entry.review_publication_hash && entry.book) { if (push) objectEntry('review:' + entry.review_publication_hash); return navigate('evidence', {review_selector: JSON.stringify(entry.book), review_publication: entry.review_publication_hash}); }
    if(entry.kind==='CONTINUOUS_UPDATE' && entry.book) { if(push)objectEntry('update:'+entry.book.update_publication_hash); return navigate('evidence', {review_selector: JSON.stringify(entry.book), review_publication: ''}); }
    const studyPage={'factor.screening-development':'factor','alpha.model-development':'alpha','risk.covariance-development':'risk'}[entry.kind];
    if(studyPage && entry.task_id) { if (push) objectEntry('study:' + entry.task_id); return LiveStudy.open(entry.task_id,studyPage); }
    if (['portfolio.policy-development','INSTALLED_RESULT'].includes(entry.kind) && entry.status === 'SUCCEEDED') {
      if (push) objectEntry('book:' + entry.task_id);
      return openPortfolio(entry.task_id, portfolioSession || entry.book?.portfolio_session, app.page === 'compare' ? 'compare' : 'portfolio', null, null, 'historical', navigationGeneration); // Compare's list opens the study in Compare
    }
    LiveViews.existing(id);
  }
  // A, B and the holdings date travel in the route (`book`, `session`, `compare`). The owner reads
  // both books at that date through its existing portfolio_session field; changing any of the
  // three invalidates the shown comparison and its export, and a slow older response never
  // relabels a newer selection. While an open is still loading, the choice joins that open
  // instead of being compared against the book it is replacing.
  async function compare(task) {
    visitPage(app.page);
    app.compareOther = task || '';
    replaceHash({compare: app.compareOther});
    if (opening) { opening.compareWith = app.compareOther; resetComparison(); refresh(); return; }
    const key = selection();
    if (sameComparison(key) && comparisonStatus !== 'error') return; // already shown, or on its way
    resetComparison();
    if (!key.left || !key.right) { refresh(); return; }
    const ticket = comparisonGeneration;
    const navigation = navigationIntent();
    comparisonKey = key; comparisonStatus = 'loading'; refresh();
    try {
      let path;
      if (source?.subject?.source_kind === 'INSTALLED_RESULT') {
        const other = await installedResult(key.right);
        if (ticket !== comparisonGeneration || !navigationCurrent(navigation)) return;
        if (!other) throw new Error('portfolio_application.mixed_result_comparison_not_supported');
        path = '/api/compare?' + new URLSearchParams({left:source.subject.result_hash,right:other.result_hash});
      } else path = '/api/experiments/compare?' + new URLSearchParams({left_task_id: key.left, right_task_id: key.right, ...(key.session ? {portfolio_session: key.session} : {})});
      const {value, text} = await pageDocument(path);
      if (ticket !== comparisonGeneration || !navigationCurrent(navigation) || !sameComparison(selection())) return;
      comparison = value; comparisonText = text; comparisonStatus = 'ready';
    } catch (reason) {
      if (ticket !== comparisonGeneration || !navigationCurrent(navigation) || !sameComparison(selection())) return;
      comparisonStatus = 'error'; comparisonError = String(reason?.message || reason);
    }
    refresh();
  }
  const selection = () => ({left: source?.subject?.task_id || '', right: app.compareOther || '', session: source?.subject?.session || ''});
  const sameComparison = (key) => Boolean(comparisonKey) && comparisonKey.left === key.left && comparisonKey.right === key.right && comparisonKey.session === key.session;
  // The owner's exact response text, only while it still describes the selected pair and date.
  function exportComparison() {
    const key = selection();
    if (comparisonStatus !== 'ready' || !comparison || !sameComparison(key) || comparison.left?.task_id !== key.left || comparison.right?.task_id !== key.right) throw new Error('Comparison export unavailable for the selected pair');
    download(comparisonText, 'AlphaLattice-comparison-' + key.left + '-' + key.right + (key.session ? '-' + key.session : '') + '.json');
  }
  async function exportStudy(format = 'json') {
    const subject = source?.subject;
    if (!subject) return;
    if (subject.source_kind === 'INSTALLED_RESULT') {
      if (format === 'html') {
        const saved = await pageDocument('/report?' + new URLSearchParams({result_hash:subject.result_hash}), 'html');
        download(saved.text,'AlphaLattice-' + subject.task_id + '.html','text/html');
      } else {
        const value = await pageRead('/api/report?' + new URLSearchParams({result_hash:subject.result_hash,portfolio_session:subject.session}));
        download(JSON.stringify(value,null,2),'AlphaLattice-' + subject.task_id + '.json','application/json');
      }
      return;
    }
    const value = await pageRead('/api/experiments/export?' + new URLSearchParams({
      task_id: subject.task_id, portfolio_session: subject.session,
    }));
    if (typeof value[format] !== 'string') throw new Error('Export format unavailable');
    download(value[format], 'AlphaLattice-' + subject.task_id + '.' + format, format === 'html' ? 'text/html' : 'application/json');
  }
  const currentGoal = () => {
    const followed = typeof LiveActivity !== 'undefined' ? LiveActivity.currentGoal?.() : null;
    const exact = hashParams().get('follow')?.startsWith('goal:');
    if (!exact && home.navigation && navigationCurrent(home.navigation) && home.goal !== undefined) return home.goal;
    return exact ? followed : (followed?.question ? followed : null) || workspace?.research_context?.goals?.current_goal || null;
  };
  /* The review History records for exactly these positions, the newest first; '' where it records none. */
  const reviewOf = (selector) => histories.find((r) => r.kind === 'CRO_REVIEW' && r.review_publication_hash && r.book?.update_publication_hash === selector?.update_publication_hash)?.review_publication_hash || '';
  /* The saved book the day is read of: the one Today's address names, or the group's in view once the day answered is
   * another's -- a second strategy may run on the same dates -- or the strategy file its address names, which has no book. */
  const dayOf = () => !DATA_PAGES.has(app.page) ? hashParams().get('performance') === 'forward' && hashParams().get('book') || app.page === 'overview' && hashParams().get('strategy') || '' : !app.book ? hashParams().get('strategy') || '' : home.of === app.book || home.value && home.value.book_task_id !== app.book ? app.book : '';
  /* Home's one read: a day's first screen, the latest delivered by default (`/api/workbench/today`), and then
   * the goal it was made for. A reread of the day on screen keeps what it says until it answers, and so does the
   * portfolio's group while another day is on its way: the day it names stays the day it shows. */
  const todayAsked = () => hashParams().get('date') || '';
  function observeToday() {
    if (!['overview', 'strategies', 'factor', 'alpha', ...TOOL_PAGES.map((x) => x.id)].includes(app.page) && !DATA_PAGES.has(app.page)) return; // a factor's page and a model's mark what is held
    const asked = todayAsked(), update = hashParams().get('forward_update') || '', language = I18N.zh ? 'zh' : 'en', navigation = !DATA_PAGES.has(app.page) ? navigationIntent() : navigationGeneration, of = dayOf(), keyOf = (...named) => JSON.stringify([...named, language, navigation, homeVersion]), key = keyOf(asked, update, of);
    if (home.key === key) return;
    const same = home.asked === asked && home.update === update && home.of === of, group = DATA_PAGES.has(app.page), kept = same || group && home.group, another = home.of !== of, reading = home = {key, asked, update, of, group, other: kept && !same, value: kept ? home.value : null, goal: same ? home.goal : undefined, error: null, loading: true, navigation};
    const current = () => home === reading && navigationCurrent(navigation);
    void pageRead('/api/workbench/today?' + new URLSearchParams({...(asked ? {date: asked} : {}), ...(update ? {update} : {}), ...(of ? {book: of} : {}), language})).then((value) => {
      if (!current()) return;
      reading.value = app.book && of && value.status !== 'TODAY' && reading.value ? reading.value : value; reading.other = false; // a saved book that never ran keeps the day answered, which names its companies; a strategy file's own absence is shown
      if (value.latest && !group && (asked || update || of)) { // the day Today opens by itself needs no name, and one kept would hold the page there tomorrow
        replaceHash({date: '', forward_update: '', performance: '', book: '', ...(app.page === 'overview' ? {strategy: ''} : {})}); Object.assign(reading, {key: keyOf('', '', ''), asked: '', update: '', of: ''});
      }
      if (value.selector) void pageRead('/api/goals?' + new URLSearchParams({task_id: value.selector.update_task_id})).then((goals) => { if (current()) { reading.goal = goals.current_goal || null; refresh(); } }).catch(() => {}); // the goal is a fact beside the answer
    }).catch((error) => { if (!current() || error.name === 'AbortError') return; reading.error = error; if (another && !app.book) Object.assign(reading, {value: null, other: false}); }).finally(() => { if (!current()) return; reading.loading = false; if (!LiveToday.land(reading.value)) refresh(); });
  }
  const today = () => { observeToday(); return home; };
  const todayAgain = () => { homeVersion++; refresh(); };
  return {
    example: EXAMPLE, addressOf, holds, read: pageRead, readShared: read, visitPage, leavePage, post, route, offers, posts, navigationIntent, navigationCurrent, beginNavigation, uniqueRows, readDocument:pageDocument, postDocument:(path,payload)=>request(path,payload),
    currentGoal, today, todayAsked, todayAgain, reviewOf, setTasks, mergeTasks, followTasks, setInputs, entryPage, connect, runsOf, kindName, groupByDay, openEntry, openPortfolio, installedResult, refreshHistory, refreshStanding, compare, exportComparison, exportStudy,
    riskLinks: (task) => (task && riskLinks.task === task ? riskLinks.links : null), riskLinkRefusals: (task) => (task && riskLinks.task === task ? riskLinks.refusals || [] : []), get riskLinksError() { return riskLinks.error; },
    discoverRiskLinks: async (task) => { if (await discoverRiskLinks(task)) refresh(); },
    refreshRiskLinks: async (task) => { await discoverRiskLinks(task, true); refresh(); },
    get status() { return status; }, get error() { return error; },
    get ready() { return status === 'ready'; },
    get workspaceStatus() { return workspaceStatus; }, get workspaceError() { return workspaceError; }, get lost() { return host.lost; }, here, behind, seen, hear,
    get comparisonStatus() { return comparisonStatus; }, get comparisonError() { return comparisonError; },
    // Reloading a book repeats the same open: book, shown date, page and comparison member.
    load, reload: () => workspaceStatus === 'error' ? connect() : opened ? openPortfolio(opened.task, source?.subject?.task_id === opened.task ? source.subject.session : opened.session, app.page, app.compareOther || null, null, opened.performanceMode || 'historical', null, opened.update || '') : (loader ? load(loader) : undefined),
    workspace: () => workspace?.workspace_id || '',
    workspaceName: () => EXAMPLE ? t('workbench.example.name') : workspace?.workspace_name || workspace?.workspace_id || '', // its folder, as a person named it
    /* the objects the viewer opened last (the router keeps their keys), then the newest
     * recorded ones — the Home's third group and the command menu's Recent. Local, not a record. */
    recent: (n = 8) => { const opened = readPreference('objects.recent'), ids = Array.isArray(opened) ? opened.map((k) => String(k).split(':').slice(1).join(':')) : []; const rows = historyRows(); const first = ids.map((id) => rows.find((r) => r.task_id === id || r.id.endsWith(':' + id))).filter(Boolean); return groupTaskSuccessors([...new Set([...first, ...rows])]).slice(0, n); },
    workspaceFacts: () => workspace, history: historyRows, historyRefusals: () => historyRefusals, historyError: () => historyError, portfolioEntries, hasMoreHistory: () => Boolean(historyCursor), get historyLoading() { return Boolean(historyPaging); },
    experiments: () => experiments, experimentRefusals: () => experimentRefusals, get experimentsError() { return experimentsError; }, refreshExperiments, declaredOf, inputVersion, lifecycleOf,
    afterOwn, decisions: () => decisions, get decisionsError() { return decisionsError; }, get decisionsPending() { return decisionsPending(); }, refreshDecisions,
    preparation: () => preparation, setPreparation: (body) => { preparation = body?.status ? body : preparation; },
    inputs: () => inputVersions, tasks: () => activeTasks, dailyHeld, taskRefusals: () => taskRefusals, comparison: () => comparison,
    taskAttention, taskSuccessor, groupTaskSuccessors, taskOf: id => taskOwners.get(id) || null,
    // which stopped Tasks the agent carries is the Host's answer: none is a person's before it comes
    get tasksPending() { return decisionsPending() && undecidedTasks().length > 0; },
    actionableTasks: () => decisionsPending() ? [] : undecidedTasks().filter(task => !(decisions || []).some(d => d.kind === 'STOPPED_TASK' && d.task_id === task.task_id && d.waits_on === 'AGENT' && taskAttention(d)?.task_record_hash === task.task_record_hash)),
    unrecoverableTasks: () => activeTasks.filter(task => { const fact = taskAttention(task); return fact?.unresolved === false && fact.resolution === 'UNRECOVERABLE'; }),
    comparisonKey: () => comparisonKey, comparisonShown: () => !app.compareOther || sameComparison(selection()),
    subject: () => get('subject', null), schema: () => get('schema', ''),
    notice: () => t(get('notice', '')), now: () => get('now', ''),
    setWorking, clocks: () => ({data: workingInputs().market_through || workingInputs().data_through || '', feature: workingInputs().panel_through || '',
      input: inputVersions.find((v) => v.binding_hash === source?.subject?.input_hash)?.date || ''}),
    universe: () => get('universe', {eligible: null, total: null, quarantine: null, definition: ''}),
    series: () => get('series', []), metrics: () => get('metrics', {}), metricAbsences: () => get('metricAbsences', {}), benchmarkMetrics: () => get('benchmarkMetrics', {}),
    performanceMode: () => portfolioPerformanceMode, acceptedMode: () => accepted.mode, portfolioUpdate: () => portfolioUpdate, forwardPerformance, rollingPerformance,
    holdings: () => get('holdings', []), sessions: () => get('sessions', []), cro: () => get('cro', null),
    portfolioReading: () => Boolean(portfolioReading()), portfolioSession: () => portfolioReading()?.session || source?.subject?.session || app.session,
    raw: () => source,
  };
})();

/* A recorded data choice names its actual executor and its retained delegation. */
function dataDecisionWords(receipt) {
  const actor=receipt?.actor_submission, rationale=receipt?.submission?.proposal?.rationale || '';
  const delegated=rationale.startsWith('first-use-goal:') || actor?.actor_id?.startsWith('first-use-goal:');
  const rule=/^blake3:([a-f0-9]{16})[a-f0-9]{48}$/.exec(rationale.split('; rule:')[1] || '');
  const ruled=actor?.actor_kind==='HOST_FALLBACK' && rule && actor.actor_id==='host-rule:'+rule[1];
  return {word:t(actor?.actor_kind==='HUMAN'?'Your decision':'Decision'), facts:[
    ruled ? ['',t('Decided by rule')] : [t('Decided by'),actor?.actor_kind && !(delegated && actor.actor_kind==='HUMAN') ? actorWords(actor.actor_kind) : ''],
    [t('Decision'),delegated ? t('Decided under first-use delegation') : ''],
  ].filter(([,value])=>value)};
}

/* ---- end of data decision words ---- */

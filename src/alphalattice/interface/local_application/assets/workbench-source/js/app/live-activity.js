/* Workspace activity: what the shared operation owner, Task Control and the artifact owners
 * recorded, read in bounded pages from one cursor. Nothing here runs, retries or selects work.
 * A new Task or result is announced; the reader's open object is never replaced.
 *
 * Everything retained is bounded: at most MAX_GROUPS groups of MAX_ITEMS observations, one Task
 * projection per retained group, and a cursor. Catch-up after an absence reads at most MAX_PAGES
 * pages per refresh and continues on the next tick. Polling never stops because the document
 * reports itself hidden (an embedded pane does so permanently); it slows down instead. */
const LiveActivity = (() => {
  // The first read is the feed's tail and the only way back in time the read offers, so it asks
  // for the most the read gives: the Team page's retained sessions are whatever that
  // tail holds; later reads continue from the cursor.
  const LIMIT = 200, VISIBLE = 50, MAX_GROUPS = 200, MAX_ITEMS = 40, MAX_PAGES = 4;
  const INTERVAL = 3000, HIDDEN_INTERVAL = 15000, BACKOFF = 10000, CATCH_UP = 250, BEHIND = 400;
  const S = {cursor: null, epoch: null, watermark: 0, groups: new Map(), tasks: {}, calls: {}, error: '', observer: null,
    notice: '', unavailable: 0, unseen: 0, primed: false, fetching: null, timer: null, cost: null, disposition: null, stopped: false,
    stale: false, following: null, paused: null, followGeneration: 0, pendingOpen: null, pendingNoticed: null, opening: null, reconciled: 0, acted: false};
  // A Goal follows only the Tasks and decisions its owners attributed, never a similar name.
  const G = {scope: '', id: '', body: null, stamp: '', reading: null, shown: new Set(), moved: '', error: '', open: '', told: '', report: null}; // `moved`: the Goal whose running work last moved the page; `open`: the one this page last saw unfinished; `told`: the one whose `report` opened, or waits to be
  const scopeOf = () => S.following || S.paused;
  const goalScope = () => scopeOf() === 'latest' || scopeOf()?.startsWith('goal:');
  const followedTasks = () => goalScope() ? (G.body?.record?.tasks || []).map(v => v.task_id) : scopeOf() ? [scopeOf()] : [];
  const followWord = () => S.paused ? t('Following paused') : S.following === 'latest' ? t('Following latest') : goalScope() ? t('Following this Goal') : '';
  // `S.epoch` is the store whose ordinals the retained groups, watermark and cursor belong to.
  /* The declared Team event kinds the feed can name in words; any other kind is shown as declared.
   * The raw kind and payload stay in the row's exact observations. */
  // Whose setting let admitted work reach the network: the Host names it on the answer and the row.
  const NETWORK_USE = {PERSON: 'Network on by your setting', ASKED: 'network_use.asked', RELAYED_YES: 'Network on by your daily yes', FIRST_USE_DELEGATION: "Network on by the first use's delegation", TRYOUT_DELEGATION: 'Network on by your trial'};
  const DECLARED_KINDS = {NATIVE_COORDINATION_MESSAGE: 'Team message', NATIVE_SUBAGENT_START_HOOK: 'Team hook · start', NATIVE_SUBAGENT_STOP_HOOK: 'Team hook · stop'};
  const declaredWords = (p) => { const kind = p?.event_kind; if (!DECLARED_KINDS[kind]) return {operation: kind || 'DECLARED', state: kind || 'DECLARED'}; const s = p.subject || {}; return {operation: t(DECLARED_KINDS[kind]), state: kind === 'NATIVE_COORDINATION_MESSAGE' ? (s.message_kind || t('message kind not declared')) : (s.native_hook_event || t('hook event not declared'))}; };
  const mayChange = (life) => stateMoving(life) || stateHeld(life);
  const shortRef = (v) => short(v, SHORT.id);
  const clock = (iso) => when(iso);
  /* One group per Task when the observation names one, else per operation reference; the group
   * is the row the reader sees, its items are the exact observations behind it. */
  const keyOf = (item) => item.task_id || item.payload?.operation_ref || item.observation_id;
  function absorb(item) {
    if (item.ordinal <= S.watermark) return null; // pages are in commit order: a re-delivered row is not a second event
    S.watermark = item.ordinal;
    const key = keyOf(item), ref = item.payload?.operation_ref;
    let g = S.groups.get(key);
    if (!g) { g = {key, items: [], task_id: item.task_id || null, last: 0}; S.groups.set(key, g); }
    // The REQUESTED half of an operation was recorded before its Task existed; once the RETURNED
    // half names the Task, the operation's earlier rows move under that Task.
    if (item.task_id && ref && ref !== key && S.groups.has(ref)) { g.items.push(...S.groups.get(ref).items); S.groups.delete(ref); }
    g.items.push(item); g.items.sort((a, b) => a.ordinal - b.ordinal);
    if (g.items.length > MAX_ITEMS) g.items.splice(0, g.items.length - MAX_ITEMS);
    g.last = Math.max(g.last, item.ordinal); g.at = item.occurred_at;
    if (item.task_id) g.task_id = item.task_id;
    return g;
  }
  /* Retention: the newest MAX_GROUPS groups by last ordinal; Task state only for retained groups. */
  function prune() {
    if (S.groups.size > MAX_GROUPS) {
      for (const g of [...S.groups.values()].sort((a, b) => a.last - b.last).slice(0, S.groups.size - MAX_GROUPS)) S.groups.delete(g.key);
    }
    const keep = new Set([...S.groups.values()].map((g) => g.task_id).filter(Boolean));
    for (const task of followedTasks()) keep.add(task);
    for (const id of Object.keys(S.tasks)) if (!keep.has(id)) delete S.tasks[id];
    const traced = new Set([...S.groups.values()].flatMap((g) => g.items.map((v) => v.call_key)));
    for (const trace of Object.keys(S.calls)) if (!traced.has(trace)) delete S.calls[trace];
  }
  /* Facts of a group. Three truths stay apart: what the operation returned, what Task Control
   * says *now* (the fresh projection wins over any recorded transition), and whether an owner
   * verified a result. A recorded RECOVERY_REQUIRED never outranks a current RUNNING. */
  function facts(g) {
    const ops = g.items.filter((v) => v.schema_kind === 'ProductOperationObserved');
    const declared = g.items.filter((v) => v.schema_kind === 'ExternalActivityObserved');
    const transition = g.items.filter((v) => v.schema_kind === 'TaskControlTransition').at(-1);
    const artifact = g.items.filter((v) => v.schema_kind === 'ArtifactVerificationObserved').at(-1);
    const returned = ops.filter((v) => v.payload?.phase !== 'REQUESTED').at(-1);
    const requested = ops.find((v) => v.payload?.phase === 'REQUESTED') || ops[0];
    const p = (returned || requested)?.payload || {};
    const live = g.task_id ? S.tasks[g.task_id] || null : null;
    const gap = g.items.some((v) => v.availability !== 'AVAILABLE');
    const call = S.calls[(returned || requested)?.call_key || g.items.at(-1)?.call_key] || null;
    let state, tone, basis;
    if (live?.status === 'REFUSED') { state = 'REFUSED'; tone = 'refused'; basis = 'unavailable'; }
    else if (live) { state = live.lifecycle; tone = state.toLowerCase(); basis = 'current'; }
    else if (transition?.payload) { state = transition.payload.task_lifecycle; tone = state.toLowerCase(); basis = 'recorded'; }
    else if (returned) { state = p.status || (p.phase === 'FAILED' ? 'FAILED' : 'RETURNED'); tone = state.toLowerCase(); basis = 'returned'; }
    else if (requested) { state = 'REQUESTED'; tone = 'running'; basis = 'returned'; }
    else if (declared.length) { state = declaredWords(declared.at(-1).payload).state; tone = 'metadata'; basis = 'declared'; }
    else { state = gap ? 'PAYLOAD_NOT_RETAINED' : 'RECORDED'; tone = 'metadata'; basis = 'recorded'; }
    return {ops, declared, transition, artifact, returned, requested, payload: p, live, gap, state, tone, basis, call,
      verified: Boolean(artifact?.payload), artifactKind: artifact?.payload?.artifact_kind || null, artifactHash: artifact?.payload?.artifact_hash || null,
      taskKind: live?.task_kind || transition?.payload?.task_class || null,
      operation: p.operation || (declared.length ? declaredWords(declared.at(-1).payload).operation : '') || (transition ? transition.payload?.task_class : '') || '',
      caller: p.caller || (declared.length ? 'EXTERNAL_CLIENT' : transition ? 'TASK_CONTROL' : '')};
  }
  function subjectLine(f, g, locators = false) {
    const s = f.payload.subject || {};
    const parts = [];
    if (f.ops.length && f.caller === 'EXTERNAL_AUTOMATION' && !(s.agent_vendor && typeof s.agent_session === 'string' && s.agent_session)) parts.push(t('Session unknown'));
    const identity = (value) => /^[0-9a-f]{16,}$|^[0-9a-f]{8}-[0-9a-f-]{27}$/i.test(String(value));
    const named = (label, value) => locators ? html`${label} ${identity(value) ? hashCell(value, SHORT.id) : locatorCell(value)}` : label + ' ' + (identity(value) ? shortRef(value) : value);
    if (g.task_id) parts.push(locators ? html`${t('Task')} ${hashCell(g.task_id, SHORT.id)}` : t('Task') + ' ' + shortRef(g.task_id));
    for (const [k, label] of [['spec_hash', 'spec'], ['plan_hash', 'plan'], ['experiment_plan_hash', 'plan'], ['result_hash', 'result'], ['cached_result_hash', 'cached result'], ['publication_task_id', 'published task'], ['research_input_id', 'input'], ['strategy_package_id', 'strategy'], ['candidate_hash', 'candidate'], ['review_publication_hash', 'review']]) {
      if (s[k] !== undefined && s[k] !== null && s[k] !== '') parts.push(named(t(label), s[k]));
    }
    if (NETWORK_USE[s.network_used_under]) parts.push(t(NETWORK_USE[s.network_used_under]));
    for (const q of g.items.flatMap(i => i.person_questions || [])) {
      const words = I18N.zh ? q.words_zh : q.words, road = q.road ? t(q.road === 'page' ? 'person_answer.on_the_page' : 'person_answer.relayed') : '';
      parts.push(locators ? html`<code>${q.code || ""}</code> ${q.state} ${road} ${words || ''}` : [q.code, q.state, road, words].filter(Boolean).join(' '));
    }
    if (f.verified) parts.push(locators ? html`${codeWords(f.artifactKind)} ${hashCell(f.artifactHash, SHORT.id)}` : codeWords(f.artifactKind));
    if (f.declared.length && !parts.length) parts.push(f.declared.at(-1).payload?.summary || '');
    return locators ? joinMarkup(parts) : parts.join(' · ');
  }
  function metaLine(f) {
    return [html`<span>${codeWords(f.state)}</span>`, // the state in words, never the code
      f.basis === 'recorded' && f.transition ? html`<span>${t('recorded at command return · not re-read')}</span>` : '',
      f.live?.status === 'REFUSED' ? html`<span>${explainCode(f.live.failure_code) || t(f.live.detail)}</span>` : f.live ? html`<span>${f.live.verified_stage_count} / ${f.live.total_stage_count} ${t('stages')}${f.live.current_stage ? ' · ' + codeWords(f.live.current_stage) : ''}</span>` : '',
      f.verified ? stateLine('verified', {word: t('Result verified by its owner')}) : f.transition?.payload?.task_lifecycle === 'SUCCEEDED' ? html`<span>${t('completed · result through its readback')}</span>` : '',
      f.payload.failure_code ? html`<span>${codeWords(f.payload.failure_code)}${f.payload.failure_type && f.payload.failure_code === 'activity.failure_detail_withheld' ? html` · ${codeWords(f.payload.failure_type)}` : ''}</span>` : '',
      f.live?.worker_failure_type ? html`<span>${t('worker stop')} · ${codeWords(f.live.worker_failure_type)}</span>` : '',
      f.gap ? html`<span>${t('some payloads no longer retained')}</span>` : ''];
  }
  /* The one read that follows: opening goes by the clicked object's own kind and reference. */
  function nextRead(f, g) {
    const read = f.payload.next_read, out = [];
    if (f.live?.status === 'REFUSED') out.push(prerequisiteWays(f.live.next_requests));
    if (f.verified) out.push(btn(t('Open result'), 'activity-open', g.key, 'menu-row'));
    else if (g.task_id) out.push(btn(t('Inspect task'), 'task', g.task_id, 'menu-row'));
    else if (read?.operation === 'REPORT' && read.result_hash) out.push(LiveViews.savedObjectLink(t('Open this Portfolio result'), 'result:' + read.result_hash, 'menu-row'));
    if (followable(f, g)) out.push(g.task_id && S.following === g.task_id ? btn(t('Following'), 'activity-pin', '', 'menu-row') : btn(t('Follow'), 'activity-follow', g.key, 'menu-row'));
    const session = typeof LiveTeam !== 'undefined' ? g.items.map(LiveTeam.sessionOf).find(Boolean) : null;
    if (session) out.push(btn(t('Team scene'), 'team-open', session, 'menu-row'));
    return out;
  }
  /* Following is a viewer's choice to be moved along: a Task still in flight, or a shared PLAN
   * that can be inspected. Pinning (the default) keeps the current view whatever arrives. */
  const sharedPlanOf = (f) => f.payload.subject?.plan_hash || f.payload.subject?.experiment_plan_hash || null;
  function followable(f, g) {
    if (f.live?.status === 'REFUSED') return false;
    if (g.task_id) return !f.verified && (!f.live || mayChange(f.live.lifecycle));
    return Boolean(sharedPlanOf(f)) && f.payload.operation === 'EXPERIMENT_PLAN' && f.payload.phase === 'RETURNED';
  }
  function follow(key) {
    const g = S.groups.get(key);
    if (!g) throw Error('This activity entry is no longer retained.');
    const f = facts(g);
    if (g.task_id) { setFollowing(g.task_id); notify('Following Task {task} · its verified result will open here', {task: shortRef(g.task_id)}); return; }
    const hash = sharedPlanOf(f);
    if (hash) return LiveResearch.inspectShared(hash);
    throw Error('Nothing to follow in this entry.');
  }
  /* A Task that stopped moving (Data reports the move): said once, as a toast with one press to open
   * it, and, while the page is out of view and the viewer asked for it in Settings, as the system's own
   * notice. The followed Task says its own ending (its result opens) and is not said twice. The words
   * are the state's. */
  const ENDED_WORDS = {succeeded: 'Task completed', failed: 'Task failed', cancelled: 'Task cancelled', refused: 'Task refused', blocked: 'Task blocked', review_pending: 'Task needs a decision', recovery_required: 'Task needs recovery', deferred: 'Task deferred'};
  const noticesOffered = () => typeof Notification !== 'undefined', noticesWanted = () => readPreference('taskNotices') === true;
  const noticesState = () => !noticesOffered() ? 'unsupported' : Notification.permission === 'denied' ? 'denied' : noticesWanted() && Notification.permission === 'granted' ? 'on' : 'off';
  /* The browser asks once, as the viewer turns it on; a refusal is said on the row. */
  async function setNotices(on) {
    if (on && noticesOffered() && Notification.permission === 'default') await Notification.requestPermission();
    savePreference('taskNotices', on && noticesOffered() && Notification.permission === 'granted');
    if (app.page === 'settings') patchMain();
  }
  function taskSettled(v) {
    if (!v || v.task_id === S.following) return;
    const word = ENDED_WORDS[String(v.lifecycle || '').toLowerCase()];
    if (!word) return;
    const name = (typeof LiveViews !== 'undefined' && LiveViews.nameOf ? LiveViews.nameOf(v)?.name : '') || (v.goal_summary ? t(v.goal_summary) : '') || codeWords(v.task_kind || v.kind || '');
    notify(word, {name}, {action: 'task', value: v.task_id, word: t('Open')});
    if (!document.hidden || noticesState() !== 'on') return;
    const notice = new Notification(String(name), {body: t(word), tag: 'alphalattice-task-' + v.task_id});
    notice.onclick = () => { window.focus(); notice.close(); ACTIONS.task(v.task_id); };
  }
  /* Following is one choice at a time: each change bumps a generation, and an automatic open
   * decided under an older generation, or on another page, is abandoned at the point where it
   * would actually move the reader. The hash records the choice so a reload restores it. */
  function setFollowing(taskId, paused = false) {
    S.paused = paused ? taskId : null;
    S.following = paused ? null : taskId || null; S.followGeneration += 1; S.pendingOpen = S.pendingNoticed = null; S.reconciled = 0; S.acted = false;
    if (paused) replaceHash({follow: taskId, follow_paused: '1'});
    else if (typeof hashParams === 'function' && hashParams().has('follow_paused')) replaceHash({follow_paused: ''});
    if (!paused) {
      replaceHash({follow: S.following || ''});
      if (S.following) reconcileFollowed();
    }
    if (typeof Window.renderTop === 'function') Window.renderTop();
    paint();
  }
  function pin() { setFollowing(null); }
  function pauseFollowing() {
    const scope = S.following || S.paused;
    if (!scope) return;
    if (S.following) setFollowing(scope, true);
    else replaceHash({follow: scope, follow_paused: '1'}); // Back or a pre-painted link keeps the pause
  }
  /* A scroll or a typed word makes the page the reader's, as choosing one does: the latest work no longer
   * moves it, and following pauses once some would have. */
  const acted = () => { S.acted = true; };
  /* What the page was moved to, once for each state of it; the latest work's Task once for all its states. */
  const decisionKey = (d) => JSON.stringify(['decision', d.kind, d.decision_id, d.task_id, d.task_record_hash, d.plan_hash, d.review_publication_hash, d.case_token]);
  const taskKey = (v) => scopeOf() === 'latest' ? v.task_id : v.task_id + ':' + v.state;
  /* Today pressed: the latest work moves the page again, from what comes next. What stands as the reader comes back
   * stays Today's to say. */
  function comeBack() {
    if (!S.paused || !goalScope()) return;
    for (const key of [...(G.body?.record?.tasks || []).map(taskKey), ...(Data.decisions() || []).map(decisionKey)]) G.shown.add(key);
    setFollowing(S.paused);
  }
  const SETTLED = new Set(['SUCCEEDED', 'FAILED', 'BLOCKED', 'CANCELLED']);
  const busy = () => Boolean((typeof LiveResearch !== 'undefined' && LiveResearch.dirty && LiveResearch.dirty()) || document.querySelector('#dialog')?.open || document.activeElement?.matches?.('input, textarea, select, [contenteditable="true"]'));
  const route = () => app.page + '|' + (app.book || '') + '|' + (typeof location !== 'undefined' ? location.hash.replace(/([#&])follow(?:_paused)?=[^&]*/g, '$1') : '');
  const groupOfTask = (task) => [...S.groups.values()].find((g) => g.task_id === task) || null;
  /* What is known about the followed Task right now: a retained verified result opens; a
   * settled Task whose verification this reader never saw (restored after the event, or the
   * event left retention) is reconciled once against the owner's own readback; a Task that
   * ended without a result ends the follow. A moving Task waits for the feed. */
  function reconcileFollowed() {
    if (goalScope()) { void reconcileGoal(); return; }
    const task = S.following;
    if (!task || S.pendingOpen || S.opening) return;
    const g = groupOfTask(task);
    if (g && facts(g).verified) { S.pendingOpen = g.key; return openFollowed(); }
    const live = S.tasks[task] || Data.tasks().find((v) => v.task_id === task) || null;
    if (!live || !SETTLED.has(live.lifecycle) || S.reconciled === S.followGeneration) return;
    S.reconciled = S.followGeneration;
    if (live.lifecycle !== 'SUCCEEDED') { notify('Followed Task {task} ended {state}; there is no result to open', {task: shortRef(task), state: codeWords(live.lifecycle)}); setFollowing(null); return; }
    S.pendingOpen = 'task:' + task; openFollowed();
  }
  // Reuse the feed's cadence. Own read receipts cannot dirty the Goal again; canonical Task
  // state changes still do, including a result whose verification left the retained feed.
  const FOLLOW_READS = new Set(['GOAL_LIST', 'GOAL_NARRATIVE', 'GOAL_PROFILE', 'GOAL_SHOW', 'GOAL_REFERENCE', 'GOAL_EXPORT', 'CASE_NARRATIVE', 'CASE_READBACK', 'PENDING_DECISIONS', 'STATUS', 'TASK_RECOVERY', 'TASK_RECOVERY_VIEW', 'EXPERIMENT_READBACK', 'REPORT', 'RESEARCH_HISTORY']);
  function goalStamp() {
    const ordinal = Math.max(0, ...[...S.groups.values()].flatMap(g => g.items).filter(v => v.schema_kind !== 'ProductOperationObserved' || !(FOLLOW_READS.has(v.payload?.operation) || (Data.offers?.(v.payload?.operation) && !Data.posts(v.payload.operation)))).map(v => v.ordinal));
    return JSON.stringify([S.epoch, ordinal, followedTasks().map(id => { const v = S.tasks[id] || Data.tasks().find(t => t.task_id === id); return [id, v?.lifecycle, v?.task_record_hash]; })]);
  }
  async function publishedReview(task, wanted) {
    const view = await Data.readShared('/api/tasks/recovery?' + new URLSearchParams({task_id: task}));
    if (!wanted()) return false;
    const pub = (view.artifact_refs || []).map(v => String(v).match(/cro_review_publication\/([^/?#]+)/)?.[1]).find(Boolean);
    if (!pub) return false;
    await Data.refreshHistory();
    if (!wanted()) return false;
    const entry = Data.history().find(v => v.raw?.review_publication_hash === pub && v.raw?.book);
    if (!entry) return false;
    return Data.openEntry(entry.id);
  }
  /* The dated report a completed Goal delivered: the review its own references name, over one update's positions. */
  function delivered(body) {
    if (body?.goal?.state !== 'COMPLETE') return null;
    const named = (body.goal.references || []).map((r) => r.request || {}).filter((q) => q.review_publication_hash && q.update_task_id && q.update_publication_hash && q.position_basis).at(-1);
    return named ? {selector: {update_task_id: named.update_task_id, update_publication_hash: named.update_publication_hash, position_basis: named.position_basis}, publication: named.review_publication_hash} : null;
  }
  /* It opens by itself once, on the page that follows its Goal: the one its link named, or whose work moved this page.
   * A reader who has moved on, scrolled or typed stays where they are: the top row says that it is ready. */
  function openReport() {
    const at = G.report;
    if (!at) return;
    G.report = null;
    DayReport.open(at.selector, at.publication);
  }
  function tellReport(report, latest) {
    if (!report) { G.open = G.id; return; }
    if (G.told === G.id || latest && G.open !== G.id) return; // told already, or finished before this page was opened
    G.told = G.id; G.report = report;
    if (!S.paused && !S.acted && (!latest || G.moved === G.id)) return openReport();
    if (typeof Window !== 'undefined') Window.renderTop?.();
  }
  async function openDecision(decision, wanted) {
    if (decision.review_publication_hash) {
      await Data.refreshHistory();
      if (!wanted()) return false;
    }
    const way = LiveViews.decisionRow(decision, [decision])?.to;
    if (!wanted() || !way) return false;
    if (way.action === 'task') return LiveTasks.open(way.value, wanted);
    if (way.action === 'task-result') return LiveTasks.openResult(way.value, wanted);
    if (way.action === 'history-open') return Data.openEntry(way.value);
    if (decision.kind === 'PLAN_PREVIEW') return LiveResearch.inspectShared(decision.plan_hash, wanted);
    // Following shows the decision's page; it never previews or confirms a write itself.
    if (way.action === 'workspace-preview') { navigate('data'); return true; }
    if (way.page) { navigate(way.page, way.extra || {}); return true; }
    return false;
  }
  async function reconcileGoal() {
    if (!goalScope() || G.reading || busy() || S.stale || S.error) return;
    const scope = scopeOf(), generation = S.followGeneration;
    let origin = route();
    let stamp = goalStamp();
    const wanted = () => scopeOf() === scope && S.followGeneration === generation && route() === origin && goalStamp() === stamp && !busy();
    if (G.scope !== scope) Object.assign(G, {scope, id: scope.startsWith('goal:') ? scope.slice(5) : '', body: null, stamp: '', shown: new Set(), moved: '', error: '', open: '', told: '', report: null});
    G.reading = true;
    return (async () => {
      try {
        if (!G.body && G.stamp === stamp) return;
        if (!G.body || G.stamp !== stamp) {
          if (scope === 'latest') {
            const list = await Data.readShared('/api/goals');
            if (!wanted()) return;
            G.id = list.current_goal?.goal_id || '';
            if (!G.id) { G.body = null; G.stamp = stamp; return; }
          }
          const body = await Data.readShared('/api/goals/narrative?' + new URLSearchParams({goal_id: G.id}));
          if (!wanted()) return;
          if (body.goal?.goal_id !== G.id) throw Error('goal.not_found');
          G.body = body; stamp = goalStamp(); G.stamp = stamp; G.error = '';
        }
        const report = delivered(G.body);
        tellReport(report, scope === 'latest');
        if (S.paused || report) return;
        // Decisions can finish their own bounded read after this Goal's last Task event.
        await Data.refreshDecisions();
        if (!wanted()) return;
        // The latest work moves the page only while it runs, a Task once; what waits for its place, had finished or
        // asked before is Home's to say. A question comes only of the Goal whose work runs or moved the page.
        const latest = scope === 'latest', tasks = G.body.record?.tasks || [], runs = v => latest ? v.state === 'RUNNING' : stateMoving(v.state);
        const decision = (!latest || tasks.some(runs) || G.moved === G.id ? Data.decisions() || [] : []).find(v => v.waits_on !== 'AGENT' && v.kind !== 'FIRST_USE' && (v.goal_ids || [v.goal_id]).includes(G.id));
        const task = [...tasks].reverse().find(v => runs(v) || !latest && v.state === 'SUCCEEDED');
        const key = decision ? decisionKey(decision) : task ? taskKey(task) : '';
        if (!key || G.shown.has(key) || !wanted()) return;
        if (latest && S.acted) { pauseFollowing(); return; }
        const free = () => wanted() && !(latest && S.acted); // through the opening's own last read
        let opening;
        if (decision) opening = openDecision(decision, free);
        else if (runs(task)) opening = LiveTasks.open(task.task_id, free);
        else if (task.kind === 'alternative_evidence.document_intelligence') opening = true; // read in place: the review these filings are for opens once, as it is published
        else if (task.kind === 'chief_risk_officer.portfolio_review') opening = publishedReview(task.task_id, free);
        else opening = LiveTasks.openResult(task.task_id, free);
        origin = route();
        // Progress opens its inspector synchronously, then checks its own wanted boundary.
        // The scope generation still protects every late read from a manual navigation.
        const opened = await opening;
        if (S.following === scope && S.followGeneration === generation && opened !== false) {
          G.shown.add(key); G.moved = G.id;
          if (G.shown.size > MAX_GROUPS) G.shown.delete(G.shown.values().next().value);
        }
      } catch (e) { if (scopeOf() === scope && S.followGeneration === generation && e.name !== 'AbortError' && G.error !== e.message) { G.error = e.message; notify(e.message); } }
      finally { G.reading = null; }
    })();
  }
  /* A followed Task's verified result opens once the reader is free to be moved: not over an
   * unsaved draft, a confirmation or an open dialog. Until then it waits, announced once. */
  function openFollowed() {
    const key = S.pendingOpen;
    if (!key) return;
    if (!key.startsWith('task:') && !S.groups.has(key)) { S.pendingOpen = null; return; }
    if (S.opening) return; // one automatic open at a time
    const task = key.startsWith('task:') ? key.slice(5) : S.groups.get(key).task_id;
    if (busy()) {
      if (S.pendingNoticed !== key) { S.pendingNoticed = key; notify('Followed Task {task} has a verified result; it opens when you finish editing', {task: shortRef(task)}); }
      return;
    }
    const intent = {key, task, generation: S.followGeneration, route: route()};
    S.pendingOpen = null; S.opening = intent;
    const wanted = () => intent.generation === S.followGeneration && S.following === intent.task && route() === intent.route && !busy();
    const settle = (opened) => {
      if (S.opening === intent) S.opening = null;
      if (intent.generation !== S.followGeneration) return; // the viewer chose again meanwhile
      if (opened === false) {
        // Abandoned at the boundary: a dialog or edit keeps it pending; a navigation cancels it.
        if (busy() && route() === intent.route) { S.pendingOpen = key; return; }
        setFollowing(null);
        notify('Followed Task {task} has a verified result; open it from the activity list', {task: shortRef(task)});
        return;
      }
      setFollowing(null);
    };
    const opening = key.startsWith('task:') ? openSettled(task, wanted) : open(key, wanted);
    Promise.resolve(opening).then(settle, (e) => { if (S.opening === intent) S.opening = null; notify(e.message); if (intent.generation === S.followGeneration) setFollowing(null); });
  }
  /* A settled followed Task without a retained verification: the owner says whether a result
   * exists. An experiment answers through its readback; an installed Portfolio replay through
   * the Portfolio owner's index and the REPORT of that exact result -- the same owners the
   * Host's artifact resolver reads -- and its reader is the saved `result:` entry. History's
   * `INSTALLED_RESULT` row is that entry; it is never searched for an authored study's kind. */
  async function openSettled(task, wanted) {
    const live = S.tasks[task] || Data.tasks().find((v) => v.task_id === task) || null;
    if (live?.task_kind === 'research_experiment') return LiveTasks.openResult(task, wanted);
    if (live && live.task_kind !== 'portfolio_public_development_replay') throw Error('This Task kind has no result reader in the workbench; open it from the original product.');
    const report = await Data.installedResult(task);
    if (!wanted()) return false;
    if (!report) throw Error('The Portfolio owner records no result for the followed Task; History lists it once discovered.');
    return openSavedResult(report.result_hash, wanted);
  }
  /* A saved Portfolio result opens the way History opens it; until History lists the entry, the
   * original product's link to that exact entry is offered. Reading only; nothing recomputes. */
  async function openSavedResult(hash, wanted = () => true) {
    const entry = 'result:' + hash;
    if (!Data.history().some((r) => r.id === entry)) await Data.refreshHistory();
    if (!wanted()) return false;
    if (Data.history().some((r) => r.id === entry)) return Data.openEntry(entry);
    return openDialog(t('Saved object · readback'), shortRef(hash), html`<p class="caption">${t('This result is not in the discovered history yet; History lists it once discovered.')}</p>`, LiveViews.savedObjectLink(t('Find it in History'), entry));
  }
  /* Open the verified result of one group by what it is: a Portfolio result is a saved
   * `result:` object and opens the way History opens it; an experiment result opens through
   * the experiment readback. Neither consults which Task the Task Center has selected. An
   * automatic open passes `wanted`, re-checked after every wait and before the move itself. */
  async function open(key, wanted = () => true) {
    const g = S.groups.get(key);
    if (!g) throw Error('This activity entry is no longer retained. Refresh and open it from History.');
    const f = facts(g);
    if (!f.verified) { if (g.task_id) return LiveTasks.open(g.task_id); throw Error('No verified result is recorded for this entry.'); }
    if (f.artifactKind === 'PortfolioResearchResult') return openSavedResult(f.artifactHash, wanted);
    if (f.artifactKind === 'ResearchExecutionEvidence' && g.task_id) return LiveTasks.openResult(g.task_id, wanted);
    if (g.task_id) return LiveTasks.open(g.task_id);
    throw Error('This result kind has no reader in the workbench yet.');
  }
  /* One recorded group as a row: the state as a dot, the operation and its caller as
   * the title, the reference and the state's words as properties, the clock at the end; the way
   * is the verified result or the Task; the reads that follow are the row's hover actions and the
   * exact observations and the full state facts a fact opener on the row. The key anchors reading state through a
   * repaint (an open disclosure, focus, scroll), as before. */
  function row(g) {
    const f = facts(g);
    const attention = ['REFUSED', 'FAILED', 'BLOCKED', 'RECOVERY_REQUIRED', 'CANCELLED'].includes(f.state) || f.gap;
    const state = codeWords(f.state);
    const exact = g.items.map((v) => logLine(lineOf(v))), meta = metaLine(f);
    const lead = statusDot(f.tone, state);
    const called = f.call?.command ? t(f.call.ended_at ? 'activity.call' : 'activity.call_running', {command: f.call.command}) : '';
    const title = html`${codeWords(f.operation)}<span class="fv-log-by"> · ${actorWords(f.caller, f.payload?.producer_id)}${called ? html` · ${called}` : ''}</span>`;
    const way = f.verified ? {action: 'activity-open', value: g.key} : g.task_id ? {action: 'task', value: g.task_id} : null;
    const refusedSubject = f.state === 'REFUSED' ? subjectLine(f, g, true) : '';
    if (refusedSubject) meta[4] = joinMarkup([meta[4], refusedSubject].filter(Boolean));
    const verifiedReference = f.verified && !refusedSubject ? html`<p>${codeWords(f.artifactKind)} ${hashCell(f.artifactHash)}</p>` : '';
    const observations = html`${factsRef(html`${t('Exact observations')} · ${g.items.length}`, html`${meta.filter(Boolean).map(bit => html`<p>${bit}</p>`)}${verifiedReference}${exact}${f.payload.latency_milliseconds !== undefined ? html`<p>${t('Owner latency')}: ${f.payload.latency_milliseconds} ms</p>` : ''}`)}`;
    const values = Object.entries(f.call?.inputs?.values || {}).map(([name, value]) => name + '=' + JSON.stringify(value)).join(' ? ');
    const omitted = f.call?.inputs?.left_out || [];
    const request = [
      values && t('activity.call_inputs', {inputs: values}),
      omitted.length && t('activity.call_left_out', {fields: omitted.join(', ')}),
      f.call?.app && t('activity.call_app', {app: f.call.app}),
    ].filter(Boolean).join(' ? ');
    const why = refusedSubject ? '' : subjectLine(f, g) || t('No reference recorded');
    return objectRow({lead: lead, name: title, why: request ? html`<span>${request}</span>${why ? html`<br>${why}` : ''}` : why, to: way, cls: 'activity-row' + (attention ? ' attention' : '')}, {columns: ['state', 'basis', 'live', 'result', 'failure', 'worker', 'gap', 'observations'], props: [...meta.map((bit, index) => bit && index && !attention && f.basis === 'current' ? ['', bit, 'drop'] : bit), observations], time: clock(g.at), actions: nextRead(f, g), attrs: html`data-activity-key="${g.key}"`});
  }
  /* The record of one object: the recorded groups that name its Task, as the feed's
   * own rows in recorded order; the exact observations under each. */
  function recordOf(taskId) {
    const groups = [...S.groups.values()].filter((g) => g.task_id === taskId).sort((a, b) => a.last - b.last);
    if (!groups.length) return html`<p class="caption">${t('Nothing recorded for this object in the retained activity window.')}</p>`;
    return html`<div class="card-list lines slotted">${groups.map(row)}</div>`;
  }
  /* The Task's log: every retained observation of the Task as one line -- the instant,
   * who, the words, the telling reference as code -- in recorded order; `starterOf` is who admitted
   * it (the first operation the record holds for it). */
  const lineOf = (v) => observationLine(v, (p) => { const d = declaredWords(p); return [t('External client · not verified'), html`${codeWords(d.operation)} · ${codeWords(d.state)}`, '']; });
  const logLines = (taskId) => [...S.groups.values()].filter((g) => g.task_id === taskId).sort((a, b) => a.last - b.last).flatMap((g) => g.items).map(lineOf);
  function starterOf(taskId) {
    for (const g of [...S.groups.values()].filter((g) => g.task_id === taskId).sort((a, b) => a.last - b.last)) for (const v of g.items) if (v.schema_kind === 'ProductOperationObserved' && v.payload?.caller) return actorWords(v.payload.caller, v.payload.producer_id);
    return '';
  }
  function ordered() {
    return [...S.groups.values()].sort((a, b) => b.last - a.last).slice(0, VISIBLE);
  }
  function banners() {
    const out = [], o = S.observer;
    if (o?.host?.instance && !S.error) out.push(noteLine(t('host.serving', o.host)));
    if (S.error) out.push(banner(t('Activity feed unreachable'), html`${S.error}<br>${t('A transport failure is not an execution failure: Tasks continue and their owners are re-read when the feed returns.')}`, 'warning'));
    if (o?.status === 'UNAVAILABLE') out.push(banner(t('Activity recording unavailable'), html`<span class="mono">${o.store_failure || ''}</span><br>${t('The product runs unobserved: operations, Tasks and results still work and are read through their own routes.')}${S.stale ? html`<br>${t('Entries shown are retained from before the store became unavailable; they are not current.')}` : ''}`, 'warning'));
    else if (o?.status === 'DEGRADED') out.push(banner(t('Activity recording degraded'), html`${t('{n} observations missing since {since}', {n: o.missing_observations, since: o.first_failure_at || ''})} · <span class="mono">${o.last_failure_code || o.hook_failure_type || o.entry_failure_type || ''}</span><br>${t(o.recording === 'OK' ? 'Recording works again; the gap remains a gap.' : 'Recording is still failing; operations and Tasks are unaffected.')}`, 'warning'));
    if (S.notice) out.push(noteLine(t('Activity feed reset'), t(S.notice)));
    if (S.unavailable) out.push(noteLine(t('Retention gap'), t('{n} recorded entries no longer retain their payload.', {n: S.unavailable})));
    return out;
  }
  /* The read cost of the latest poll. It changes every poll, so it is written into the
   * painted section's own status line (`paintCost`) rather than into the markup a repaint
   * compares: a poll that changed nothing the reader sees replaces nothing. */
  const costLine = () => (S.cost ? t('{n} entries read in {ms} ms · cursor {cursor}', {n: S.cost.observations, ms: S.cost.elapsed_ms, cursor: String(S.cursor || '').slice(-8)}) : t('Not read yet'));
  function paintCost() { if (typeof document === 'undefined' || !document.querySelectorAll) return; for (const el of document.querySelectorAll('[data-activity-cost]')) el.textContent = costLine(); }
  // the followed Task is a state with its control (notes); the log's sentence is the label's (i)
  function section() {
    const rows = ordered();
    const following = S.paused ? followWord() : S.following ? html`${goalScope() ? followWord() : t('Following Task {task} · its verified result will open here; pin to keep the current view.', {task: shortRef(S.following)})} ${btn(t('Pin current view'), 'activity-pin', '', 'text-btn')}` : '';
    return runLog({id: 'activityLog', title: t('Workspace activity'), caption: t('Recorded operations, Task returns and verified results · newest first · no simulated progress'), notes: html`${following ? html`<p class="run-log-following">${following}</p>` : ''}${G.error ? notRead(t('Goal'),G.error) : ''}${banners()}`, lines: rows.map(row), empty: emptyState(t('No recorded activity yet.')), status: html`<span data-activity-cost>${t('Not read yet')}</span>`, cls: 'activity-log', linesCls: 'card-list lines slotted activity-rows'});
  }

  /* Announce, never navigate (count, never toast): a new Task, a verified result, a
   * refusal or a declared event counts as unseen -- the sidebar's number, the rows' state lines
   * and the record say it; a toast is for the person's own actions. The reader's open object,
   * page and Task Center selection stay exactly where they are. */
  function notice(item) {
    const p = item.payload || {};
    if (item.schema_kind === 'ArtifactVerificationObserved') return ['Result verified · Task {task} · open it from the activity list', {task: shortRef(item.task_id)}];
    if (item.schema_kind === 'ProductOperationObserved' && p.phase === 'RETURNED' && p.task_id && p.status === 'ADMITTED') return ['{caller} admitted {op} · Task {task} {state}', {caller: actorWords(p.caller, p.producer_id), op: codeWords(p.operation), task: shortRef(p.task_id), state: codeWords(p.task_lifecycle) || ''}];
    if (item.schema_kind === 'TaskControlTransition' && ['BLOCKED', 'CANCELLED', 'RECOVERY_REQUIRED'].includes(p.task_lifecycle)) return ['Task {task} · {state}', {task: shortRef(item.task_id), state: codeWords(p.task_lifecycle)}];
    if (item.schema_kind === 'ProductOperationObserved' && p.status === 'REFUSED') return ['{op} refused · {code}', {op: codeWords(p.operation), code: codeWords(p.failure_code) || ''}];
    if (item.schema_kind === 'ExternalActivityObserved') { if (!DECLARED_KINDS[p.event_kind]) return ['External client declared {kind}', {kind: p.event_kind}]; const w = declaredWords(p); return ['External client declared {kind} · {state}', {kind: w.operation, state: String(w.state).replaceAll('_', ' ')}]; }
    return null;
  }
  function announce(item) {
    if (S.following && item.task_id === S.following && item.schema_kind === 'ArtifactVerificationObserved') S.pendingOpen = keyOf(item);
    if (S.primed && notice(item)) S.unseen += 1;
  }
  function rebuild(reason) {
    // Only this module's own state: never the open object, the Task Center selection or a draft.
    S.notice = reason; S.groups.clear(); S.tasks = {}; S.calls = {}; S.watermark = 0;
  }
  /* One page into state. Retained groups, the watermark and the cursor all belong to one store
   * (`S.epoch`). A page from another store -- RESET, or a TAIL/CONTINUED that names a different
   * epoch -- rebuilds that state from the page; a TAIL on the same store after an outage keeps
   * the retained groups and names the rows it could not read. UNAVAILABLE keeps everything,
   * including the cursor, so the next read continues on the same store or is RESET by a new one. */
  function absorbPage(body) {
    const continuous = S.primed && !S.stale && !S.error && body.epoch === S.epoch && body.disposition === 'CONTINUED' && !body.more;
    if (typeof LiveTeam !== 'undefined' && LiveTeam.arrivals) LiveTeam.arrivals(body, continuous);
    if (body.disposition === 'UNAVAILABLE') {
      S.disposition = body.disposition; S.observer = body.observer || null; S.cost = body.read_cost || null;
      S.stale = S.groups.size > 0;
      mergeFresh(body); S.primed = true;
      return;
    }
    const storeChanged = S.epoch !== null && body.epoch !== S.epoch;
    if (storeChanged) rebuild('The activity store changed; the list was rebuilt from the tail of the new store and Task owners are re-read.');
    else if (body.disposition === 'RESET') rebuild('The cursor was no longer valid for this store; the list was rebuilt from the current tail and Task owners are re-read.');
    else if (body.disposition === 'TAIL' && S.watermark > 0 && body.items?.length && body.items[0].ordinal > S.watermark + 1) {
      S.notice = 'The feed resumed from the tail of the store; entries recorded in between were not read and are not shown.';
    }
    // A rebuilt list (another store, or a cursor the store no longer honours) is read from the
    // tail as a baseline: its rows are retained facts, not events that just happened, so none of
    // them is announced or counted as unseen -- the reset notice above says what happened. Rows
    // that arrive after that baseline, and every row of an ordinary CONTINUED or TAIL page,
    // announce as before. A followed Task's verification in the baseline still reconciles below.
    const baseline = storeChanged || body.disposition === 'RESET';
    let asked = false;
    S.disposition = body.disposition; S.epoch = body.epoch; S.cursor = body.cursor; S.observer = body.observer || null; S.cost = body.read_cost || null;
    S.stale = false;
    S.unavailable += body.unavailable || 0;
    for (const item of body.items || []) {
      if(!absorb(item))continue;
      if(!baseline)announce(item);
      asked ||= Boolean(item.person_questions);
      const p=item.payload, id=item.task_id || p?.task_id;
      if(item.schema_kind==='ProductOperationObserved' && p?.phase==='RETURNED' && p.status!=='REFUSED' && id && Data.offers?.(p.operation) && Data.posts(p.operation))LiveTasks.subjectContext?.(id,true);
    }
    mergeFresh(body);
    prune();
    if (asked && S.primed) void Data.refreshDecisions().then(render); // a question asked or answered since
    S.primed = true;
    if (S.pendingOpen) openFollowed(); else if (S.following || S.paused && goalScope()) reconcileFollowed();
  }
  function mergeFresh(body) {
    Object.assign(S.calls, body.calls || {}); // a running call's later read ends it
    const fresh = Object.values(body.tasks || {});
    for (const v of fresh) if (S.tasks[v.task_id] || followedTasks().includes(v.task_id) || [...S.groups.values()].some((g) => g.task_id === v.task_id)) S.tasks[v.task_id] = v;
    if (fresh.length) Data.mergeTasks(fresh);
  }
  function watched() {
    const moving = [...S.groups.values()].filter((g) => g.task_id && (!S.tasks[g.task_id] || mayChange(S.tasks[g.task_id].lifecycle))).sort((a, b) => b.last - a.last).map((g) => g.task_id);
    // The followed Task is watched even without a retained group, so a restored follow can reconcile.
    return [...new Set([...followedTasks(), ...moving])].slice(0, 16);
  }
  const cadence = () => (S.error ? BACKOFF : document.hidden ? HIDDEN_INTERVAL : INTERVAL);
  async function refresh() {
    if (S.fetching) return S.fetching;
    clearTimeout(S.timer);
    let behind = false;
    S.fetching = (async () => {
      try {
        // The first read is the longest: what the page stands on is asked before it, and this waits for that BEHIND ms at most.
        if (!S.primed) { await Data.afterOwn(BEHIND); if (S.stopped) return; }
        for (let pages = 0; pages < MAX_PAGES; pages++) {
          const query = new URLSearchParams({limit: String(LIMIT)});
          if (S.cursor) query.set('after', S.cursor);
          const watch = watched();
          if (watch.length) query.set('watch', watch.join(','));
          const page = await Data.readShared('/api/activity?' + query, true);
          absorbPage(page);
          if (typeof Shown !== 'undefined') Shown.heard(page.show);
          behind = Boolean(page.more);
          if (!behind || page.disposition === 'UNAVAILABLE' || Data.example) break; // the example has its first page alone
        }
        S.error = '';
      } catch (e) { S.error = e.message; }
    })();
    try { await S.fetching; }
    finally {
      S.fetching = null; paint();
      // Host timer: the activity route serves bounded pages and has no wait. Catch up within the page limit and back off on errors.
      if (!S.stopped && !Data.example) S.timer = setTimeout(() => { S.timer = null; refresh(); }, behind && !S.error ? CATCH_UP : cadence());
    }
  }
  function paint() {
    if (typeof LiveTasks !== 'undefined' && LiveTasks.paintActivity) LiveTasks.paintActivity();
    else Window.renderSide(); // the Tasks row's count
    paintCost();
    if (typeof LiveTeam !== 'undefined' && LiveTeam.refresh) LiveTeam.refresh();
    if (typeof LiveGoals !== 'undefined' && LiveGoals.observe) void LiveGoals.observe();
    if (typeof LiveHistory !== 'undefined') LiveHistory.observe();
    if (typeof LiveRecord !== 'undefined') LiveRecord.observe();
    if (typeof LiveStrategies !== 'undefined') LiveStrategies.observe();
    if (typeof LiveWorkspace !== 'undefined' && LiveWorkspace.observe) LiveWorkspace.observe();
    if (typeof LiveResearch !== 'undefined' && LiveResearch.observe) LiveResearch.observe(); // the experiment Task read on the Lab page
    if (typeof LiveReview !== 'undefined' && LiveReview.observe) LiveReview.observe(); // the evidence or review Task read on the review pages
    if (typeof Settings !== 'undefined' && Settings.observeUpdate) void Settings.observeUpdate();
    if (typeof Settings !== 'undefined' && Settings.observeStorageCap) void Settings.observeStorageCap();
    if (typeof Settings !== 'undefined' && Settings.observeUsage) void Settings.observeUsage();
    if (typeof Settings !== 'undefined' && Settings.observeLimits) void Settings.observeLimits();
  }
  function markSeen() { S.unseen = 0; S.notice = ''; S.unavailable = 0; paint(); }
  /* Teardown and return. `pagehide` ends the loop for a page that is going away or into the
   * back/forward cache; a `pageshow` that restores that page resumes it. `refresh` joins an
   * in-flight request instead of starting a second loop, and its completion schedules exactly
   * one timer once the page is live again. */
  function stop() { S.stopped = true; clearTimeout(S.timer); S.timer = null; }
  /* a Team or Goal page asks the Host to read the bound Sessions' usage once as it opens;
   * nothing reads on a timer, and a failed read shows only in the usage state. */
  let usageAskedAt = 0;
  function readSessionUsage() {
    if (!Data.offers('SESSION_USAGE_READ') || Date.now() - usageAskedAt < 10000) return;
    usageAskedAt = Date.now();
    Promise.resolve().then(() => Data.post(Data.route('SESSION_USAGE_READ'), {})).catch(() => {});
  }
  /* Usage for a page: its Session's own standing where the Host names it (`sessions`), so a
   * note speaks only for the Session it is shown on; the workspace's where none is shown. */
  function usageOf(session, host) {
    const all = S.observer?.native_usage || null;
    if (!session) return all;
    const own = host ? all?.sessions?.[host + ':' + session] : null;
    return own || (['OFF', 'UNAVAILABLE'].includes(all?.status) ? all : null);
  }
  function usageNote(session, host) {
    // Team reads this notice separately from the exact facts it can attribute to one Session.
    const unnamed = [...S.groups.values()].some((g) => g.items.some((item) => item.schema_kind === 'ProductOperationObserved' && item.source_kind === 'PRODUCT_OPERATION' && item.authority === 'OPERATIONAL_ASSERTION' && item.availability === 'AVAILABLE' && item.payload?.caller === 'EXTERNAL_AUTOMATION' && !(AGENT_APPS[item.payload?.subject?.agent_vendor]?.nativeAnswers && typeof item.payload?.subject?.agent_session === 'string' && item.payload.subject.agent_session)));
    const attribution = unnamed ? noteLine(t('Some sessions are unknown'), t('workbench.sessionless_requests_unassigned'), 'neutral') : '';
    const all = S.observer?.native_usage || null;
    const usage = usageOf(session, host);
    if (session && !usage && all?.status !== 'OFF') return html`${attribution}${noteLine(t('Session usage unknown'), t('No usage reading is recorded for this session.'), 'neutral')}`;
    const catching = usage?.status === 'OBSERVING' && usage?.reason === 'native_bridge.usage_catching_up';
    const measured = Number.isSafeInteger(usage?.read_through) && Number.isSafeInteger(usage?.total_bytes);
    return html`${attribution}${catching ? noteLine(t('Reading usage'), html`<span data-usage-notice="CATCHING_UP">${measured ? t('Usage read through {read} of {total} bytes; the next read continues.', {read: usage.read_through, total: usage.total_bytes}) : ''}</span>${usage.detail && measured ? infoMark(t(usage.detail, {read: usage.read_through, total: usage.total_bytes})) : ''}`, 'neutral') : usage?.status === 'UNAVAILABLE' ? noteLine(t('Usage observation unavailable'), html`<span data-tip="${usage.reason || ''}">${t(usage.detail || 'The usage reading is unavailable; research can continue.')}</span>`, 'neutral') : usage?.rescan ? noteLine(t('Usage rescanned'), t('The session file changed; its usage was read again.'), 'neutral') : ''}`;
  }
  function resume() { if (!S.stopped) return; S.stopped = false; void refresh(); }
  function bind() {
    document.addEventListener('visibilitychange', () => { if (!document.hidden && !S.stopped) refresh(); });
    window.addEventListener('pagehide', stop);
    window.addEventListener('pageshow', (event) => { if (event.persisted) resume(); });
    document.querySelector('#lane')?.addEventListener('scroll', (event) => { if (event.target.scrollTop > 0) acted(); }, {passive: true});
    document.addEventListener('input', (event) => { if (event.isTrusted) acted(); }, true);
  }
  return {currentGoal: () => G.body ? {...G.body.goal, question: G.body.record?.question} : null, section, logLines, starterOf, recordOf, refresh, markSeen, bind, facts, nextRead, absorbPage, open, openSavedResult, cadence, stop, resume, follow, pin, acted, setFollowing, pauseFollowing, comeBack, followWord, busy, reportReady: () => Boolean(G.report), openReport, taskSettled, setNotices, noticesState, readSessionUsage,
    retained: () => [...S.groups.values()],
    nativeUsageState: usageOf, usageNote,
    state: () => ({cursor: S.cursor, epoch: S.epoch, groups: S.groups.size, unseen: S.unseen, error: S.error, notice: S.notice, tasks: Object.keys(S.tasks).length, watermark: S.watermark, disposition: S.disposition, stale: S.stale, stopped: S.stopped, fetching: Boolean(S.fetching), timer: S.timer !== null, following: S.following, paused: S.paused, pendingOpen: S.pendingOpen, opening: Boolean(S.opening), generation: S.followGeneration}),
    groups: ordered, unseen: () => S.unseen};
})();

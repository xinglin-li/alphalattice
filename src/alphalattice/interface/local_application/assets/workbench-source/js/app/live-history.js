/* History: what was asked of the workspace, one row a request with its result, how long it took and when it was done,
 * from the Host's one value (`/api/workbench/history`). A row opens that very result. The goals, tasks, sessions and
 * saved records behind it keep their own pages, reached from the menu. */
const LiveHistory = (() => {
  const S = {key: '', rows: null, before: null, error: null, loading: false, paging: false, again: 0, only: false};
  const say = (key, slots) => t('workbench.page.history_' + key, slots);
  const many = (n, key) => countText(n, `workbench.page.history_${key}_one`, `workbench.page.history_${key}`);
  const shows = () => app.page === 'requests';

  /* ---- the read: the newest requests, read again when a Task or a goal moves ---- */
  const CHANGES = new Set(['GOAL_OPEN', 'GOAL_SUBMIT', 'GOAL_ABANDON']);
  const moved = () => (LiveActivity.retained?.() || []).flatMap((g) => g.items || []).filter((x) => CHANGES.has(x.payload?.operation)).reduce((most, x) => Math.max(most, x.ordinal), 0);
  function read() {
    if (Data.workspaceStatus !== 'ready') return;
    const language = I18N.zh ? 'zh' : 'en', key = JSON.stringify([language, S.again, moved(), Data.tasks().map((x) => x.task_id + x.lifecycle)]);
    if (S.key !== key) {
      const kept = S.rows && S.language === language, reading = S.reading = {};
      Object.assign(S, {key, language, loading: true, error: null, rows: kept ? S.rows : null});
      void Data.read('/api/workbench/history?' + new URLSearchParams({language})).then((v) => {
        if (S.reading !== reading) return;
        const fresh = new Set(v.requests.map((r) => r.goal_id)); // pages read further down stay
        const below = kept && v.before ? S.rows.filter((r) => !fresh.has(r.goal_id)) : [];
        Object.assign(S, {rows: [...v.requests, ...below], before: below.length ? S.before : v.before});
      }).catch((error) => { if (S.reading === reading) { if (error.name === 'AbortError') S.key = ''; else S.error = error; } })
        .finally(() => { if (S.reading === reading) { S.loading = false; if (shows()) patchMain(); } });
    }
  }
  async function more() {
    if (!S.before || S.paging) return;
    const {reading, before} = S;
    S.paging = true; patchMain();
    try {
      const v = await Data.read('/api/workbench/history?' + new URLSearchParams({before, language: S.language}));
      if (S.reading === reading) Object.assign(S, {rows: [...S.rows, ...v.requests], before: v.before});
    } catch (error) { if (error.name !== 'AbortError' && S.reading === reading) S.error = error; }
    finally { S.paging = false; if (shows()) patchMain(); }
  }
  /* ---- the words of a request ---- */
  const nameOf = (r) => ({FIRST_USE: say('first'), DAILY: say('daily')}[r.kind] || goalWords(r).title);
  const dayWord = (iso) => LiveToday.dayWords(iso).slice(I18N.zh ? 1 : 0, 2).join(''); // the day and its weekday; the year is the date picker's
  const clock = (iso) => { const p = instantParts(iso); return p ? `${p.hh}:${p.mm}` : ''; };
  const seconds = (r) => Math.max(0, Math.round((Date.parse(r.ended || new Date().toISOString()) - Date.parse(r.started)) / 1000));
  function span(s) {
    const m = Math.round(s / 60);
    return !m ? say('under') : m < 120 ? say('minutes', {n: count(m)}) : say('hours', {h: count(Math.floor(m / 60)), m: m % 60});
  }
  /* What a request came to: its positions and the review's word, or why one of them is not said. */
  function came(r) {
    if (r.unreadable) return html`<em>${say('request_unreadable')}</em>`;
    const x = r.result, state = r.state === 'ABANDONED' ? t('Abandoned') : r.state === 'OPEN' ? say('open') : '';
    if (!x) return html`<span>${LiveGoals.outcomeWord(r.outcome) || say('no_result')}</span>${state ? html`<em>${state}</em>` : ''}`;
    const word = x.waits ? t('workbench.page.today_committee_open') : x.verdict ? x.verdict.words : x.unreadable ? '' : state || say('no_review');
    return html`${x.held == null ? '' : html`<span>${many(x.held, 'held')}</span>`}${word ? html`<em${x.verdict ? html` class="is-${x.verdict.tone}"` : ''}>${word}</em>` : ''}${x.unreadable ? html`<em>${say('unreadable')}</em>` : ''}`;
  }

  /* The very result a request gave: its positions, in the book and by the update that made them, else its goal's results. */
  function resultOf(r) {
    const x = r.result;
    return x?.day && x.book ? {page: 'portfolio', extra: {book: x.book, performance: 'forward', date: x.day, forward_update: x.update, session: ''}} : r.outcome ? {page: 'goal-results', extra: {goal: r.goal_id}} : null;
  }

  /* ---- what runs or stopped, above the list ---- */
  function live() {
    const stopped = Data.actionableTasks(), all = [...stopped.map((x) => ({x, held: true})), ...Data.tasks().filter((x) => stateMoving(x.lifecycle)).map((x) => ({x, held: false}))];
    return all.map((row) => ({...row, request: (S.rows || []).find((r) => r.tasks?.includes(row.x.task_id))}));
  }
  function now(rows) {
    const shown = rows.filter((row) => row.held || !S.only);
    if (!shown.length) return '';
    const line = ({x, held, request}) => {
      const what = codeWords(x.task_kind), why = held ? explainCode(x.latest_failure_code) : '';
      const words = html`<span>${held ? html`<i class="asked-dot" aria-hidden="true"></i>${why ? say('stopped_why', {why}) : say('stopped')}` : say('doing', {what})}</span>`;
      const time = request ? seconds(request) : Math.round(Number(x.running_seconds) || 0);
      const act = held ? (x.resume_refusal ? btn(say('ways'), 'task', x.task_id, 'button compact') : btn(say('resume'), 'task-recovery', x.task_id, 'button compact')) : x.cancel_pending ? html`<span class="verdict-note">${say('stopping')}</span>` : x.cancel_available ? btn(say('stop'), 'task-cancel', x.task_id, 'button compact') : '';
      const row = html`<span class="asked-for"><b>${request?.asked_for ? dayWord(request.asked_for) : ''}</b><small>${request ? nameOf(request) : what}</small></span><span class="asked-came">${words}</span><span class="asked-took num">${span(time)}</span>`;
      return html`<li class="asked-now">${btnAttrs(row, 'task', x.task_id, 'asked-row')}${act}</li>`;
    };
    return html`<section class="asked is-now" aria-label="${say('now')}"><header class="today-head"><h2>${say('now')}</h2></header><ul class="today-rows">${shown.map(line)}</ul></section>`;
  }

  /* ---- the list ---- */
  function list(rows) {
    const busy = new Set(live().map((x) => x.request?.goal_id)), ended = rows.filter((r) => r.unreadable || r.ended || !busy.has(r.goal_id)).sort((a, b) => String(b.ended || b.started || '').localeCompare(String(a.ended || a.started || '')));
    const days = new Set(ended.map((r) => dayOf(r.ended))), one = days.size === 1 && !days.has('') ? [...days][0] : '';
    const title = one ? say('done_on', {day: dayWord(one)}) : say('done');
    const line = (r) => {
      const to = !r.unreadable && resultOf(r), inner = r.unreadable ? html`<span class="asked-for"><b class="mono">${short(r.goal_id)}</b></span><span class="asked-came">${came(r)}</span><span></span><span></span>`
        : html`<span class="asked-for"><b>${r.result ? r.result.day ? dayWord(r.result.day) : say('no_day') : ''}</b><small>${nameOf(r)}</small></span><span class="asked-came">${came(r)}</span><span class="asked-took num">${r.ended ? span(seconds(r)) : ''}</span><span class="asked-end num">${r.ended ? one ? clock(r.ended) : when(r.ended) : ''}</span>`;
      return html`<li>${to ? link(inner, to.page, 'asked-row', to.extra) : html`<div class="asked-row is-still">${inner}</div>`}</li>`;
    };
    const head = html`<div class="asked-cols" aria-hidden="true"><span>${say('for')}</span><span>${say('result')}</span><span>${say('took')}</span><span>${say('ended')}</span></div>`;
    const older = S.before ? html`<div class="flow">${btn(S.paging ? say('reading') : say('earlier'), 'history-earlier', '', 'text-btn', S.paging)}</div>` : '';
    return html`<section class="asked${one ? '' : ' has-dates'}" aria-label="${title}"><header class="today-head"><h2>${title}</h2><span class="verdict-note num">${count(ended.length)}${S.before ? '+' : ''}</span></header>${head}<ul class="today-rows">${ended.map(line)}</ul>${older}</section>`;
  }

  /* ---- the page ---- */
  const go = (ic, word, page, extra = {}) => ({ic, action: 'history-go', value: JSON.stringify([page, extra]), word});
  const tools = () => [...(S.only || live().some((x) => x.held) && live().some((x) => !x.held) ? [{ic: 'filter', action: 'history-only', word: say(S.only ? 'show_all' : 'only_stopped')}] : []),
    go('team', say('by_session'), 'team-sessions'), go('task', t('Tasks'), 'tasks'), go('flag', t('Goals'), 'goals'), go('archive', t(dockWord('history')), 'history'), {ic: 'plus', action: 'goal-new', word: t('New goal')}];
  const waiting = () => html`<div class="asked-page is-reading" role="status"><p class="verdict-note">${say('reading')}</p>${skeleton('head')}${skeleton('rows', 6)}</div>`;
  function page() {
    read();
    const head = objectHead(t(dockWord('requests')), '', '', '', tools());
    if (S.error) return html`${head}${notRead(say('not_read'), S.error, '', btn(t('Try again'), 'history-again'))}`;
    if (!S.rows) return html`${head}${waiting()}`;
    const none = html`<section class="verdict-none"><strong>${say('none')}</strong><p>${say('none_said')}</p></section>`;
    return html`${head}<div class="asked-page"${S.loading ? ' aria-busy="true"' : ''}>${now(live())}${S.only ? '' : S.rows.length ? list(S.rows) : none}</div>`;
  }
  return {page, more, shows, observe: () => { if (shows()) read(); }, again: () => { S.again++; patchMain(); }, only: () => { S.only = !S.only; patchMain(); }, go: (to) => { const [page, extra] = JSON.parse(to); navigate(page, extra); }};
})();

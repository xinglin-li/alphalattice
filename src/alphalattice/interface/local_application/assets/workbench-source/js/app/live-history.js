/* Record: one line a day and one a try, the newest first, from the Host's one value (`/api/workbench/history`): what a
 * day bought and sold and what its holdings came to. A line opens the day itself, or what the try came to. */
const LiveHistory = (() => {
  const S = {key: '', rows: null, before: null, error: null, loading: false, paging: false, again: 0, all: false};
  const FIRST = 6; // the lines a page opens with; the rest is one press away
  const say = (key, slots) => t('workbench.page.history_' + key, slots);
  const shows = () => app.page === 'requests';

  /* ---- the read: the newest requests, read again when a Task or a goal moves ---- */
  const CHANGES = new Set(['GOAL_OPEN', 'GOAL_SUBMIT', 'GOAL_ABANDON']);
  const moved = () => (LiveActivity.retained?.() || []).flatMap((g) => g.items || []).filter((x) => CHANGES.has(x.payload?.operation)).reduce((most, x) => Math.max(most, x.ordinal), 0);
  function read() {
    if (Data.workspaceStatus !== 'ready') return;
    const key = JSON.stringify([S.again, moved(), Data.tasks().map((x) => x.task_id + x.lifecycle)]);
    if (S.key === key) return;
    const reading = S.reading = {};
    Object.assign(S, {key, loading: true, error: null});
    void Data.read('/api/workbench/history').then((v) => {
      if (S.reading !== reading) return;
      const fresh = new Set(v.requests.map((r) => r.goal_id)); // pages read further down stay
      const below = S.rows && v.before ? S.rows.filter((r) => !fresh.has(r.goal_id)) : [];
      Object.assign(S, {rows: [...v.requests, ...below], before: below.length ? S.before : v.before});
    }).catch((error) => { if (S.reading === reading) { if (error.name === 'AbortError') S.key = ''; else S.error = error; } })
      .finally(() => { if (S.reading === reading) { S.loading = false; if (shows()) patchMain(); } });
  }
  /* The rest of what was read, then the page before it. */
  async function more() {
    if (!S.all) { S.all = true; patchMain(); return; }
    if (!S.before || S.paging) return;
    const {reading, before} = S;
    S.paging = true; patchMain();
    try {
      const v = await Data.read('/api/workbench/history?' + new URLSearchParams({before}));
      if (S.reading === reading) Object.assign(S, {rows: [...S.rows, ...v.requests], before: v.before});
    } catch (error) { if (error.name !== 'AbortError' && S.reading === reading) S.error = error; }
    finally { S.paging = false; if (shows()) patchMain(); }
  }

  /* ---- the lines ---- */
  const dated = (r) => r.result?.day || (r.unreadable ? '' : dayOf(r.ended || r.started));
  /* A day asked for twice is one line, its newest; a request that gave no positions is a line of its own. */
  function lines() {
    const seen = new Set(), of = (r) => r.result?.day && `${r.result.book} ${r.result.day}`;
    return S.rows.filter((r) => { const day = of(r); if (!day) return true; if (seen.has(day)) return false; seen.add(day); return true; })
      .sort((a, b) => dated(b).localeCompare(dated(a)));
  }
  function came(r) {
    const x = r.result;
    if (r.unreadable || x?.unreadable) return say('unreadable');
    if (!x) return r.state === 'OPEN' ? say('open') : goalWords(r).title;
    const {bought, sold} = x;
    return bought == null ? say('held') : bought && sold ? say('traded', {bought: count(bought), sold: count(sold)}) : bought ? say('bought', {n: count(bought)}) : sold ? say('sold', {n: count(sold)}) : say('unchanged');
  }
  const net = (part) => part == null ? '' : signed(100 * part, 'ratio').replace(/%?$/, '%');
  /* A day opens on Today, by the update that made it; any other request opens what it came to. */
  function way(r) {
    const x = r.result;
    if (x?.day && x.book) return ['overview', {performance: 'forward', book: x.book, date: x.day, forward_update: x.update}];
    return r.outcome && !r.unreadable ? ['goal-results', {goal: r.goal_id}] : null;
  }
  function line(r) {
    const part = r.result?.net, to = way(r), day = dated(r);
    const words = html`<span class="page-day num">${day ? LiveToday.dayOnly(day) : ''}</span><span class="page-line">${came(r)}</span><span class="page-figure num${part ? part > 0 ? ' gain' : ' loss' : ''}">${net(part)}</span>`;
    return html`<li>${to ? link(words, to[0], 'page-row is-company is-day', to[1]) : html`<div class="page-row is-company is-day is-still">${words}</div>`}</li>`;
  }

  /* ---- the page ---- */
  function page() {
    read();
    const head = objectHead(t(dockWord('requests')), '', '', '', [], {day: ''});
    if (S.error) return html`${head}${notRead(say('not_read'), S.error, '', btn(t('Try again'), 'history-again'))}`;
    if (!S.rows) return html`${head}<div class="page-column is-reading" aria-busy="true"><p class="sr-only" role="status">${say('reading')}</p></div>`;
    const all = lines(), shown = S.all ? all : all.slice(0, FIRST), rest = shown.length < all.length || S.before;
    const body = all.length ? html`<ul class="page-rows">${shown.map(line)}</ul>${rest ? html`<p class="page-way">${btn(S.paging ? say('reading') : say('earlier'), 'history-earlier', '', 'text-btn', S.paging)}</p>` : ''}` : Cards.first(say('none'));
    return html`${head}<div class="page-column"${S.loading ? ' aria-busy="true"' : ''}><section class="page-body">${body}</section></div>`;
  }
  return {page, more, shows, observe: () => { if (shows()) read(); }, again: () => { S.again++; patchMain(); }};
})();

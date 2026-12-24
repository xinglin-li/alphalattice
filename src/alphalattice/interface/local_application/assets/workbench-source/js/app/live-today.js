/* Today (the approved picture of 2026-12-21): whether the date passed, what changed and what needs the
 * person, from the Host's one value (`/api/workbench/today`). Every figure is the value's own; the page
 * orders, draws and words them, and its chart scales one share against the largest. */
const LiveToday = (() => {
  const S = {order: 'now', way: -1, list: 'moved', query: ''};
  const say = (key, slots) => t('workbench.page.today_' + key, slots);
  const day = (iso) => String(iso).slice(5);
  const points = (row) => signed(row.points, 'ratio');
  const tone = (row) => ({opened: 'gain', increased: 'gain', reduced: 'loss', exited: 'loss'})[row.move] || 'still';
  const shareNow = (row) => row.move === 'exited' ? say('exited') : row.now;
  const reading = () => Data.today();
  const rowOf = (v, ticker) => v.holdings.find((row) => row.ticker === ticker);
  const held = (v) => v.holdings.filter((row) => row.move !== 'exited');
  /* The day's own positions, never at a session a reader left behind: the book's page on that day, standing at its
   * update where a later one exists. */
  const positionsAt = (v) => ({page: 'portfolio', extra: {book: v.book_task_id, performance: 'forward', date: v.earlier_update || Data.todayAsked() ? v.date : '', forward_update: v.earlier_update || '', session: ''}});
  const at = (to, body, cls) => link(body, to.page, cls, to.extra);
  const named = (row) => row.name && row.name !== row.ticker;
  const figure = (words) => String(words).endsWith('%') ? html`${String(words).slice(0, -1)}<small>%</small>` : words;

  /* ---- the top row: the day, what it came to, and what waits on a person ---- */
  /* The days with positions, as History records their final deliveries, the newest first. */
  function days(v) {
    const known = Data.history().filter((x) => x.raw?.kind === 'CONTINUOUS_UPDATE' && x.raw.final_delivery === true && x.raw.positions_session).map((x) => x.raw.positions_session);
    return [...new Set([v?.date, ...known].filter(Boolean))].sort().reverse();
  }
  function dayWords(iso) {
    const at = new Date(iso + 'T12:00:00Z'), weekday = at.toLocaleDateString(I18N.zh ? 'zh-CN' : 'en-US', {weekday: 'short', timeZone: 'UTC'});
    const [year, month, date] = [at.getUTCFullYear(), at.getUTCMonth() + 1, at.getUTCDate()];
    return I18N.zh ? [`${year} 年 `, `${month} 月 ${date} 日 ${weekday}`, ''] : [`${weekday}, `, `${at.toLocaleDateString('en-US', {month: 'short', timeZone: 'UTC'})} ${date}`, `, ${year}`];
  }
  const dayOnly = (iso) => (iso ? dayWords(String(iso).slice(0, 10))[1].replace(/ 周\S+$/, '') : ''); // the day alone, without its weekday
  function dayPicker(v) {
    const shown = v?.date || Data.todayAsked();
    if (!shown) return '';
    return picker('todayDate', days(v).map((d) => [d, dayWords(d).join('')]), {kind: 'text', selected: shown, label: say('day'), face: dayFace(shown)});
  }
  function dayFace(iso) {
    const [before, words, after] = dayWords(iso), wide = (part) => part ? html`<span class="today-wide">${part}</span>` : '';
    return html`${wide(before)}${words}${wide(after)}`;
  }
  const unfinished = (review) => say(review === 'COMMITTEE_OPEN' ? 'committee_open' : 'review_unfinished');
  /* One state for the date, the most useful one: a review whose evidence ran out before the entry opened has to be
   * made again; else what the day came to. What else has passed is in the facts panel. */
  function verdictOf(v) {
    const passed = (what) => v.late.find((one) => one.what === what);
    return !passed('open_passed') && passed('expired') ? {words: passed('expired').words, tone: 'warn'} : v.verdict;
  }
  /* What the page on screen names of a day: a review's pages the update reviewed and that review, a committee's the update
   * it met on, Today and the portfolio's group what their address says. Every other page names none. */
  function dayNamed() {
    const q = hashParams(), said = (key) => q.get(key) || '', day = {date: '', book: '', forward_update: ''};
    if (app.page === 'team-committee') return {...day, forward_update: said('committee')};
    if (app.page === 'overview' || DATA_PAGES.has(app.page)) return {date: said('date'), book: said('performance') === 'forward' ? said('book') : '', forward_update: said('forward_update')};
    if (!LiveReview.pages.has(app.page)) return day;
    const report = DayReport.subject();
    let selector = null;
    try { selector = JSON.parse(q.get('review_selector') || 'null') || (LiveVerdict.shows() ? LiveVerdict.shown() : null); } catch { return day; }
    if (!selector) return day;
    const hash = selector.update_publication_hash;
    return {...day, date: hash && Data.history().find((x) => x.raw?.book?.update_publication_hash === hash && x.raw.positions_session)?.raw.positions_session || '', forward_update: selector.update_task_id || '', selector, publication: report?.publication || said('review_publication')};
  }
  /* Where a day's verdict is read: its committee, else its review. */
  function reviewAt(v) {
    if (v?.committee) return {page: 'team-committee', extra: {team: v.committee.native_session_id, committee: v.committee.update_task_id}};
    return v ? {page: 'evidence', extra: {review_selector: JSON.stringify(v.selector), review_publication: v.reviewed?.publication || ''}} : {page: 'overview', extra: {open: 'review'}};
  }
  /* The day's report, reviewed or not: the page itself says what it still waits for. */
  const reportAt = (v) => DayReport.at(v.selector, v.reviewed?.publication || '');
  /* The review or the report asked for before a day was read waits on Today, and takes its place once the day has answered. */
  function land(v) {
    const way = {review: reviewAt, report: reportAt}[hashParams().get('open')];
    if (!way || v?.status !== 'TODAY') return false;
    const to = way(v);
    navigate(to.page, to.extra, {replace: true});
    return true;
  }
  function verdict(v) {
    if (v?.status !== 'TODAY') return '';
    if (!v.verdict) return html`<span class="today-verdict is-open">${icon('clock')}<span>${unfinished(v.review)}</span></span>`;
    const {words, tone} = verdictOf(v);
    return at(reviewAt(v), html`${icon('approve')}<span>${words}</span>`, `text-btn today-verdict is-${tone}`);
  }
  /* The day's whole report, one press from its first screen. */
  function whole(v) {
    if (v?.status !== 'TODAY') return '';
    return at(reportAt(v), html`${icon('file')}<span class="today-wide">${say('whole')}</span>`, 'text-btn today-whole');
  }
  /* The day's other states and dates, and what the report tells its reader of the review, for the facts panel. */
  function facts(v) {
    if (v?.status !== 'TODAY') return [];
    return [{title: say('review'), body: html`${kv([[say('state'), v.verdict ? v.verdict.words : unfinished(v.review)], ...v.late.map((one) => [say('late_' + one.what), one.words]), ...(v.reviewed ? [[say('reviewed_at'), when(v.reviewed.at)]] : [])])}${v.notices.map((one) => html`<p class="caption">${one}</p>`)}`}];
  }
  const needs = (n) => {
    const words = n ? countText(n, 'workbench.page.today_needs_one', 'workbench.page.today_needs') : '';
    return n ? btnAttrs(html`<i class="today-gem" aria-hidden="true"></i><span class="today-wide">${words}</span><span class="today-narrow num">${count(n)}</span>`, 'today-needs', '', 'text-btn today-needs', html`aria-label="${words}"`) : '';
  };

  /* ---- beside the answer, in a line: a later day still under review, an earlier day, work that runs ---- */
  function notes(v, running) {
    const latest = days(v)[0], unread = Data.historyRefusals().length, said = [];
    if (v.newer) said.push(link(say('newer', {date: day(v.newer.date), state: unfinished(v.newer.review)}), 'overview', 'text-btn', {date: v.newer.date}));
    else if (latest > v.date) said.push(link(say('older', {date: day(latest)}), 'overview', 'text-btn', {date: ''}));
    if (running) said.push(link(countText(running, 'workbench.page.today_running_one', 'workbench.page.today_running'), 'tasks', 'text-btn'));
    if (unread) said.push(link(countText(unread, 'workbench.page.today_unread_one', 'workbench.page.today_unread'), 'history', 'text-btn')); // a day among them could be a later one
    return said.length ? html`<p class="today-notes">${said}</p>` : '';
  }

  /* ---- the two answers: what to watch and what moved most ---- */
  function lead(kind, row, compared) {
    const watch = kind !== 'moved', word = {watch: 'watch', disputed: 'disputed', moved: 'most_moved'}[kind];
    const figures = compared && row.move !== 'kept'
      ? html`<span class="today-was">${figure(row.before)}</span>${icon('arrow')}<span class="today-now">${figure(shareNow(row))}</span><span class="today-delta ${tone(row)}"><b>${points(row)}</b><small>${say('points')}</small></span>`
      : html`<span class="today-now">${figure(row.now)}</span>${compared ? html`<span class="today-delta still">${say('kept')}</span>` : ''}`;
    return btnAttrs(html`<span class="today-lead-name">${watch ? html`<i class="today-gem" aria-hidden="true"></i>` : icon('swap')}<span class="today-lead-kind">${say(word)}</span><b>${row.name || row.ticker}</b>${named(row) ? html`<small>${row.ticker}</small>` : ''}</span>${row.line ? html`<span class="today-why">${row.line}</span>` : ''}<span class="today-figures num">${figures}</span>`,
      'today-holding', row.ticker, `today-lead${watch ? ' is-watch' : ''}`);
  }
  /* The two holdings the day's answer names, in large above the chart and by their tickers on it. */
  const watched = (v) => v.watch[0] ? ['watch', v.watch[0]] : v.disputes[0] ? ['disputed', v.disputes[0]] : null;
  const movedMost = (v) => v.changes.find((ticker) => ticker !== watched(v)?.[1]);
  function leads(v) {
    const watch = watched(v), moved = movedMost(v);
    const first = watch ? lead(watch[0], rowOf(v, watch[1]), v.compared) : html`<p class="today-calm">${icon(v.verdict ? 'checkcircle' : 'clock')}<span>${v.verdict ? say('nothing_watch') : html`${unfinished(v.review)}<small>${say('watch_later')}</small>`}</span></p>`;
    return html`<div class="today-leads">${first}${moved ? lead('moved', rowOf(v, moved), v.compared) : ''}</div>`;
  }

  /* ---- every holding by its share: added in green, taken away hatched, to watch in amber ---- */
  const MOVES = ['opened', 'increased', 'reduced', 'exited'];
  const share = (part, whole) => (100 * part / whole).toFixed(2) + '%';
  const tallest = (v) => Math.max(...v.holdings.map((row) => Math.max(row.held, row.was)));
  function ordered(v) {
    if (S.order !== 'before' || !v.compared) return [held(v), v.holdings.filter((row) => row.move === 'exited'), 'exited'];
    const was = v.holdings.filter((row) => row.move !== 'opened').sort((a, b) => b.was - a.was || a.ticker.localeCompare(b.ticker));
    return [was, v.holdings.filter((row) => row.move === 'opened'), 'opened'];
  }
  function column(row, peak, top) {
    const add = tone(row) === 'gain', cut = tone(row) === 'loss', body = add ? row.was : row.held;
    const tip = `${named(row) ? row.name + ' ' : ''}${row.ticker} · ${row.before ? row.before + ' → ' : ''}${shareNow(row)}`;
    return html`<i class="relief-col${row.marked ? ' is-marked' : top ? ' is-top' : ''}" data-action="today-holding" data-value="${row.ticker}" data-tip="${tip}">${body > 0 ? html`<b class="relief-body" style="height:${share(body, peak)}"></b>` : ''}${add ? html`<b class="relief-add" style="bottom:${share(row.was, peak)};height:${share(row.held - row.was, peak)}"></b>` : ''}${cut ? html`<b class="relief-cut" style="bottom:${share(row.held, peak)};height:${share(row.was - row.held, peak)}"></b>` : ''}</i>`;
  }
  function relief(v) {
    const [main, tail, kind] = ordered(v), peak = tallest(v), top = new Set(main.slice(0, v.top.count).map((row) => row.ticker)), n = main.length;
    const marks = [[movedMost(v), 'is-moved'], [watched(v)?.[1], 'is-watch']].filter(([ticker]) => ticker);
    const flag = (rows) => ([ticker, mark]) => { const i = rows.findIndex((row) => row.ticker === ticker), row = rows[i], at = (i + 0.5) / rows.length, by = mark === 'is-watch' ? at - (rows.findIndex((row) => row.ticker === marks[0][0]) + 0.5) / rows.length : 1; // beside the other's line, its words go the other way
      const end = at < 0.05 || by > 0 && by < 0.07 ? ' data-end="first"' : at > 0.95 || by < 0 && by > -0.07 ? ' data-end="last"' : ''; return row ? html`<span class="relief-flag ${mark}"${end} style="left:${share(at, 1)};--relief-peak:${share(Math.max(row.held, row.was), peak)}" aria-hidden="true">${ticker}</span>` : ''; };
    const part = (rows, cls, axis) => html`<div class="relief-part ${cls}" style="flex-grow:${rows.length}"><div class="relief-cols">${rows.map((row) => column(row, peak, top.has(row.ticker)))}${marks.map(flag(rows))}</div><div class="relief-axis num" aria-hidden="true">${axis}</div></div>`;
    const ticks = main.map((_, i) => i + 1).filter((k) => k === 1 || k === n || k % 20 === 0 && k < n - 7);
    const axis = ticks.map((k) => html`<span style="left:${share(k - 0.5, n)}"${k === 1 ? ' data-end="first"' : k === n ? ' data-end="last"' : ''}>${k === 1 ? '01' : count(k)}</span>`);
    return html`<div class="relief" role="group" tabindex="0" data-relief aria-label="${say('chart')}">${part(main, 'is-main', axis)}${tail.length ? part(tail, 'is-tail', html`<span class="${kind === 'exited' ? 'loss' : 'gain'}" style="left:50%">${say(kind)} ${count(tail.length)}</span>`) : ''}</div>`;
  }
  function book(v) {
    return html`<section class="today-book" aria-label="${say('holdings')}">${counts(v, true)}${relief(v)}</section>`;
  }
  /* What a day holds in a line: how many and the net change, the top ten's share, each kind of change, and the order. */
  function counts(v, linked = false) {
    const c = v.counts, net = c.net > 0 ? 'net_up' : c.net < 0 ? 'net_down' : 'net_same', now = html`<span class="num">${say('count', {n: count(c.held)})}</span>`;
    const counted = c.before != null ? html`<span class="today-was num">${count(c.before)}</span>${icon('arrow')}${now}<span class="today-net ${c.net > 0 ? 'gain' : c.net < 0 ? 'loss' : ''}">${say(net, {n: count(Math.abs(c.net))})}</span>` : now;
    const keys = v.compared ? html`<ul class="relief-key">${MOVES.filter((move) => c[move]).map((move) => html`<li><i data-move="${move}" aria-hidden="true"></i>${say(move)} <b class="num">${count(c[move])}</b></li>`)}</ul>` : '';
    const sort = v.compared ? html`<div class="ui-segments today-sort" role="group" aria-label="${say('order')}">${segBtn(v.compared.session, 'today-order', 'before', S.order === 'before')}${segBtn(day(v.date), 'today-order', 'now', S.order === 'now' || linked && S.order !== 'before')}</div>` : '';
    const title = html`<h2>${say('holdings')}</h2>${counted}`;
    return html`<header class="today-head">${linked ? at(positionsAt(v), html`${title}${icon('chevron')}`, 'today-title') : html`<span class="today-title">${title}</span>`}${v.top ? html`<span class="today-top">${say('top')} <b class="num">${v.top[S.order === 'before' && v.compared ? 'before' : 'now']}</b></span>` : ''}<span class="today-room"></span>${keys}${sort}</header>`;
  }

  /* ---- the two lists ---- */
  const ROWS = 5;
  const move = (row, peak) => row.before !== null ? html`<span class="today-move ${tone(row)}" aria-hidden="true" style="--move-from:${share(Math.min(row.was, row.held), peak)};--move-span:${share(Math.abs(row.was - row.held), peak)};--move-was:${share(row.was, peak)};--move-now:${share(row.held, peak)}"><i></i><b></b><em></em></span>` : html`<span></span>`;
  const company = (row) => html`<span class="today-company"><span>${row.name || row.ticker}</span>${named(row) ? html`<small>${row.ticker}</small>` : ''}</span>`;
  const shareCell = (row) => html`<span class="today-share num${row.move === 'exited' ? ' is-exit' : ''}">${shareNow(row)}</span>`;
  function line(row, peak, compared) {
    const alone = compared ? '' : ' is-alone';
    return html`<li>${btnAttrs(html`${company(row)}${compared ? move(row, peak) : html`<span></span>`}${compared ? html`<span class="today-was num">${row.before || ''}</span>` : ''}${shareCell(row)}`, 'today-holding', row.ticker, `today-row${alone}`)}</li>`;
  }
  function list(v, rows) {
    const peak = tallest(v);
    return html`<div class="today-cols${v.compared ? '' : ' is-alone'}" aria-hidden="true"><span>${say('company')}</span><span></span>${v.compared ? html`<span>${v.compared.session}</span>` : ''}<span>${day(v.date)}</span></div><ul class="today-rows">${rows.slice(0, ROWS).map((row) => line(row, peak, v.compared))}</ul>`;
  }
  const found = (row) => `${row.ticker} ${row.name}`.toLocaleLowerCase().includes(S.query.trim().toLocaleLowerCase());
  const searchField = () => html`<label class="search-field today-search">${icon('search')}<span class="sr-only">${say('search')}</span><input id="todaySearch" class="search-input" type="search" value="${S.query}" placeholder="${say('search')}" autocomplete="off"></label>`;
  function matches(v) {
    const rows = S.query.trim() ? v.holdings.filter(found) : held(v);
    return rows.length ? list(v, rows) : html`<p class="today-none">${say('not_found')}</p>`;
  }
  function tables(v) {
    const of = (move) => v.holdings.filter((row) => row.move === move), kinds = {moved: v.changes.map((ticker) => rowOf(v, ticker)), opened: of('opened'), exited: of('exited')};
    const kind = kinds[S.list].length ? S.list : 'moved';
    const search = searchField();
    const tabs = tabStrip(say('changes'), [['moved', say('largest')], ['opened', say('opened')], ['exited', say('exited')]].filter(([key]) => kinds[key].length).map(([key, word]) => ({word, action: 'today-list', value: key, on: key === kind, count: key === 'moved' ? '' : count(kinds[key].length)})), 'today-tabs');
    const head = (word, tools) => html`<header class="today-head">${at(positionsAt(v), html`<h2>${say(word)}</h2>${icon('chevron')}`, 'today-title')}${tools}</header>`;
    return html`<div class="today-tables"><section aria-label="${say('largest_holdings')}">${head('largest_holdings', search)}<div id="todayMatches">${matches(v)}</div></section>${v.compared && kinds.moved.length ? html`<section aria-label="${say('changes')}">${head('changes', tabs)}${list(v, kinds[kind])}</section>` : ''}</div>`;
  }

  /* ---- one holding, in the window's detail ---- */
  function holding(ticker) {
    const v = reading().value, row = v?.status === 'TODAY' && rowOf(v, ticker);
    if (!row) return;
    const said = detail(v, row, html`<section class="inspector-section"><div class="flow">${at(positionsAt(v), say('all_positions'), 'text-btn')}</div></section>`);
    Window.openInspector({mode: 'detail', readHeader: () => ({title: said.title, kind: say('holding')}), ...said, by: ['today-holding', ticker]});
  }
  /* A holding on a day: its share before and now, its place in the book and why it is marked; `more` is the page's own. */
  function detail(v, row, more) {
    const ticker = row.ticker, compared = v.compared && row.before !== null, figure = (words) => html`<span class="num">${words}</span>`;
    const facts = kv([...(compared ? [[v.compared.words || v.compared.session, figure(row.before)]] : []), [day(v.date), figure(shareNow(row))], ...(compared && row.move !== 'kept' ? [[say('change'), html`<span class="num">${points(row)}</span> ${say('points')}`]] : [])]);
    const rank = held(v).indexOf(row) + 1, extra = {review_selector: JSON.stringify(v.selector), review_publication: v.reviewed?.publication || ''};
    const why = row.why ? html`<h3>${say(v.disputes.includes(ticker) && !v.watch.includes(ticker) ? 'disputed' : 'watch')}</h3><p class="today-reason">${row.why}</p>${row.line === row.why ? '' : html`<p class="caption">${say('as_written')}</p>`}` : '';
    const body = html`<section class="inspector-section">${facts}${row.unpriced ? html`<p class="caption">${row.unpriced}</p>` : ''}${rank ? html`<p class="caption">${say('rank', {n: count(rank), total: count(v.counts.held)})}</p>` : ''}${why}${row.why ? html`<div class="flow">${link(say('read_review'), 'evidence', 'text-btn', extra)}</div>` : ''}</section>${more}`;
    const id = named(row) ? `${row.name} ${row.ticker}` : row.ticker;
    return {title: id, kind: say('holding'), body};
  }

  /* ---- the page's own read and choices ---- */
  const refused = (error) => notRead(say('not_read'), error, '', btn(t('Try again'), 'today-again'));
  /* No day yet: the goal under way is the next step; with no goal and nothing saved, the page's own empty state says it. */
  const waiting = (goal) => goal || Data.history().length ? html`<p class="today-calm">${icon('calendar')}<span>${say('no_day')}${goal ? html`<small>${t('Current goal')} ${goal}</small>` : ''}</span></p>` : '';
  function answer(running, unprepared, goal) {
    const {value: v, error, loading} = reading();
    if (v?.status === 'TODAY') return html`<div class="today"${loading ? ' aria-busy="true"' : ''}>${notes(v, running)}${leads(v)}${book(v)}${tables(v)}${error ? refused(error) : ''}</div>`;
    if (error) return refused(error);
    if (v?.status === 'NO_BOOK') return v.date ? emptyState(say('no_book', {date: day(v.date)}), link(say('latest'), 'overview', 'button primary', {date: ''}), 'page-empty') : unprepared ? '' : waiting(goal);
    return loading ? html`<div class="today is-reading" aria-busy="true"><p class="today-notes" role="status">${say('reading')}</p>${skeleton('head')}${skeleton('rows', ROWS)}</div>` : '';
  }
  function order(value) { arrange(value); patchMain(); }
  /* What the lists stand in order of and which way: a head pressed again turns it round; names run from A. */
  const ordering = () => [S.order, S.way];
  const arrange = (key) => { S.order = key; S.way = -1; };
  function sort(key) {
    S.way = S.order === key ? -S.way : ['company', 'sector'].includes(key) ? 1 : -1;
    S.order = key;
  }
  function show(value) { S.list = value; patchMain(); }
  function search(value) {
    S.query = value;
    const place = document.getElementById('todayMatches'), v = reading().value;
    if (place && v?.status === 'TODAY') place.innerHTML = markupOf(matches(v));
    LiveHoldings.paintList();
  }
  /* The chart is one stop: arrows step its columns, whose words the shared tip says, and Enter opens the one read. */
  function keys(e) {
    const chart = e.target.closest?.('[data-relief]');
    if (!chart || e.target !== chart) return false;
    const cols = [...chart.querySelectorAll('[data-tip]')], here = cols.findIndex((col) => col.classList.contains('is-read')), step = {ArrowRight: 1, ArrowLeft: -1}[e.key];
    if (e.key === 'Enter' && here >= 0) { cols[here].click(); return true; }
    if (!step) return false;
    const next = cols[Math.max(0, Math.min(cols.length - 1, here < 0 ? 0 : here + step))];
    cols[here]?.classList.remove('is-read');
    next.classList.add('is-read');
    chart.setAttribute('aria-label', next.dataset.tip);
    Tip.show(next);
    return true;
  }
  return {answer, days, dayWords, dayOnly, dayFace, dayPicker, verdict, reviewAt, dayNamed, land, whole, facts, needs, holding, detail, order, ordering, arrange, sort, show, search, keys, positionsAt, say, points, shareCell, tallest, counts, move, company, found, searchField, refused};
})();

/* Today (2026-12-24): our result beside the S&P 500, one picture of both, and three things to press, each with its count.
 * A press brings its list in the picture's place. Every figure is the Host's one value (`/api/workbench/today`); the page
 * orders and draws them. */
const LiveToday = (() => {
  const S = {order: 'now', way: -1, query: '', whole: ''};
  const say = (key, slots) => t('workbench.page.today_' + key, slots);
  const day = (iso) => String(iso).slice(5);
  const points = (row) => signed(row.points, 'ratio');
  const tone = (row) => ({opened: 'gain', increased: 'gain', reduced: 'loss', exited: 'loss'})[row.move] || 'still';
  const shareNow = (row) => row.move === 'exited' ? say('exited') : row.now;
  const reading = () => Data.today();
  const held = (v) => v.holdings.filter((row) => row.move !== 'exited');
  /* The day's own positions, never at a session a reader left behind: the book's page on that day, standing at its
   * update where a later one exists. */
  const named = (row) => row.name && row.name !== row.ticker;

  /* ---- the top row: the day, what it came to, and what waits on a person ---- */
  function dayWords(iso) {
    const at = new Date(iso + 'T12:00:00Z'), weekday = at.toLocaleDateString(I18N.zh ? 'zh-CN' : 'en-US', {weekday: 'short', timeZone: 'UTC'});
    const [year, month, date] = [at.getUTCFullYear(), at.getUTCMonth() + 1, at.getUTCDate()];
    return I18N.zh ? [`${year} 年 `, `${month} 月 ${date} 日 ${weekday}`, ''] : [`${weekday}, `, `${at.toLocaleDateString('en-US', {month: 'short', timeZone: 'UTC'})} ${date}`, `, ${year}`];
  }
  const dayOnly = (iso) => (iso ? dayWords(String(iso).slice(0, 10))[1].replace(/ 周\S+$/, '') : ''); // the day alone, without its weekday
  /* The day as the head says it: the weekday and the date. */
  const headDay = (iso) => dayWords(iso).slice(0, 2).join('').replace(/^\d{4} 年 /, '');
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
  /* Where a day's verdict is read: its review, whoever met on it. */
  const reviewAt = (v) => ({page: 'evidence', extra: {review_selector: JSON.stringify(v.selector), review_publication: v.reviewed?.publication || ''}});
  /* The day's report, reviewed or not: the page itself says what it still waits for. */
  const reportAt = (v) => DayReport.at(v.selector, v.reviewed?.publication || '');
  /* The review or the report asked for before a day was read waits on Today, and takes its place once the day has
   * answered; with no day at all, Review's own page says there is none. */
  function land(v) {
    const open = hashParams().get('open'), way = {review: reviewAt, report: reportAt}[open], none = open === 'review' && v?.status === 'NO_BOOK' && !v.date;
    if (!way || v?.status !== 'TODAY' && !none) return false;
    const to = none ? {page: 'evidence', extra: {}} : way(v);
    navigate(to.page, to.extra, {replace: true});
    return true;
  }
  function verdict(v) {
    if (v?.status !== 'TODAY') return '';
    if (!v.verdict) return html`<span class="today-verdict is-open">${icon('clock')}<span>${unfinished(v.review)}</span></span>`;
    const {words, tone} = verdictOf(v);
    const to = reviewAt(v);
    return link(html`${icon('approve')}<span>${words}</span>`, to.page, `text-btn today-verdict is-${tone}`, to.extra);
  }
  /* The day's other states and dates, and what the report tells its reader of the review, for the facts panel. */
  function facts(v) {
    if (v?.status !== 'TODAY') return [];
    return [{title: say('review'), body: html`${kv([[say('state'), v.verdict ? v.verdict.words : unfinished(v.review)], ...v.late.map((one) => [say('late_' + one.what), one.words]), ...(v.reviewed ? [[say('reviewed_at'), when(v.reviewed.at)]] : [])])}${v.notices.map((one) => html`<p class="caption">${one}</p>`)}`}];
  }
  /* ---- one holding's share and its move, as Holdings lists them ---- */
  const MOVES = ['opened', 'increased', 'reduced', 'exited'];
  const share = (part, whole) => (100 * part / whole).toFixed(2) + '%';
  const tallest = (v) => Math.max(...v.holdings.map((row) => Math.max(row.held, row.was)));
  /* What a day holds in a line: how many and the net change, the top ten's share, each kind of change, and the order. */
  function counts(v) {
    const c = v.counts, net = c.net > 0 ? 'net_up' : c.net < 0 ? 'net_down' : 'net_same', now = html`<span class="num">${say('count', {n: count(c.held)})}</span>`;
    const counted = c.before != null ? html`<span class="today-was num">${count(c.before)}</span>${icon('arrow')}${now}<span class="today-net ${c.net > 0 ? 'gain' : c.net < 0 ? 'loss' : ''}">${say(net, {n: count(Math.abs(c.net))})}</span>` : now;
    const keys = v.compared ? html`<ul class="relief-key">${MOVES.filter((move) => c[move]).map((move) => html`<li><i data-move="${move}" aria-hidden="true"></i>${say(move)} <b class="num">${count(c[move])}</b></li>`)}</ul>` : '';
    const sort = v.compared ? html`<div class="ui-segments today-sort" role="group" aria-label="${say('order')}">${segBtn(v.compared.session, 'today-order', 'before', S.order === 'before')}${segBtn(day(v.date), 'today-order', 'now', S.order === 'now')}</div>` : '';
    return html`<header class="today-head"><span class="today-title"><h2>${say('holdings')}</h2>${counted}</span>${v.top ? html`<span class="today-top">${say('top')} <b class="num">${v.top[S.order === 'before' && v.compared ? 'before' : 'now']}</b></span>` : ''}<span class="today-room"></span>${keys}${sort}</header>`;
  }

  const move = (row, peak) => row.before !== null ? html`<span class="today-move ${tone(row)}" aria-hidden="true" style="--move-from:${share(Math.min(row.was, row.held), peak)};--move-span:${share(Math.abs(row.was - row.held), peak)};--move-was:${share(row.was, peak)};--move-now:${share(row.held, peak)}"><i></i><b></b><em></em></span>` : html`<span></span>`;
  const shareCell = (row) => html`<span class="today-share num${row.move === 'exited' ? ' is-exit' : ''}">${shareNow(row)}</span>`;
  const company = (row) => html`<span class="today-company"><span>${row.name || row.ticker}</span>${named(row) ? html`<small>${row.ticker}</small>` : ''}</span>`;
  const found = (row) => `${row.ticker} ${row.name}`.toLocaleLowerCase().includes(S.query.trim().toLocaleLowerCase());
  const searchField = () => html`<label class="search-field today-search">${icon('search')}<span class="sr-only">${say('search')}</span><input id="todaySearch" class="search-input" type="search" value="${S.query}" placeholder="${say('search')}" autocomplete="off"></label>`;
  /* ---- one holding, in the window's detail ---- */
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

  function order(value) { arrange(value); patchMain(); }
  /* What the lists stand in order of and which way: a head pressed again turns it round; names run from A. */
  const ordering = () => [S.order, S.way];
  const arrange = (key) => { S.order = key; S.way = -1; };
  function sort(key) {
    S.way = S.order === key ? -S.way : ['company', 'sector'].includes(key) ? 1 : -1;
    S.order = key;
  }
  function search(value) { S.query = value; LiveHoldings.paintList(); }

  /* ---- the page ---- */
  const refused = (error) => notRead(say('not_read'), error, '', btn(t('Try again'), 'today-again'));
  /* No day yet, with a start under way or a record of one; with neither, the page's own way to begin stands here. */
  const waiting = (begun) => begun || Data.history().length ? Cards.first(say('no_day')) : '';
  function answer(needs, unprepared, begun) {
    const {value: v, error, loading} = reading(), today = v?.status === 'TODAY', asks = needs.count > 0 || needs.unread, waits = Cards.opened() === 'needs' && asks;
    if (today || waits) return html`<div class="page-column"${loading ? ' aria-busy="true"' : ''}>${today ? beside(v) : ''}${presses(v, needs)}${waits ? html`<div class="page-card" data-card="needs">${needs.list()}</div>` : today ? shownCard(v) || picture(v) : ''}${error ? refused(error) : ''}</div>`;
    const column = (first) => first || asks ? html`<div class="page-column">${first}${asks ? presses(null, needs) : ''}</div>` : '';
    if (error) return html`${refused(error)}${column('')}`;
    if (v?.status === 'NO_BOOK') return v.date ? emptyState(say('no_book', {date: dayOnly(v.date)}), link(say('latest'), 'overview', 'button primary', {date: ''}), 'page-empty') : column(unprepared ? '' : waiting(begun));
    return loading ? html`<div class="page-column is-reading" aria-busy="true"><p class="sr-only" role="status">${say('reading')}</p></div>` : '';
  }
  /* The last settled day's result, ours and the index's, which name the picture's two lines; before the first day has
   * settled, when it comes. What stands below the presses changes, and they never move. */
  function beside(v) {
    const r = v.result, moved = (said) => (said.startsWith('+') ? 'gain' : said.startsWith('\u2212') ? 'loss' : ''), other = (words, date) => link(words, 'overview', 'text-btn', {date});
    const how = html`data-tip="${say('measured')}" tabindex="0"`; // both sides alike: a close-to-close figure looked up elsewhere differs
    const near = v.newer ? other(say('newer', {date: dayOnly(v.newer.date)}), v.newer.date) : v.latest === false ? other(say('older'), '') : '';
    return html`${near ? html`<p class="page-way">${near}</p>` : ''}${r ? html`<p class="page-result"><b class="num ${moved(r.ours)}" ${how}>${r.ours}</b><span>${r.names[1]} <b class="num" ${how}>${r.index}</b></span></p>` : v.waits ? html`<p class="page-result"><span class="is-waiting">${v.waits}</span></p>` : ''}`;
  }
  const picture = (v) => v.result ? Cards.picture('day:' + v.date, {line: v.result.line, names: v.result.names, total: v.result.total, label: `${v.result.names[0]} ${v.result.ours}, ${v.result.names[1]} ${v.result.index}`, key: false}) : '';
  /* The three things to press, each with its count, and what waits on the person where something does, or was not read; the
   * one whose card is open is held down. */
  const MOST = {changes: 6, watch: 6, holdings: 10}; // the rows of a list shown before the rest is asked for
  const presses = (v, needs) => html`<nav class="page-presses" aria-label="${t('workbench.page.today')}">${Object.keys(MOST).filter((key) => v?.cards?.[key]).map((key) => Cards.pill(key, say('press_' + key), v.cards[key].count))}${needs.count || needs.unread ? Cards.pill('needs', say('press_needs'), needs.unread ? null : needs.count) : ''}</nav>`;

  /* ---- the lists ---- */
  const face = (row) => html`${Cards.name(row)}${row.line === undefined ? '' : html`<span class="page-line">${row.line}</span>`}<span class="page-figure num">${row.weight}</span>`;
  function shownCard(v) {
    const key = Cards.opened(), card = MOST[key] && v.cards[key];
    if (!card) return '';
    const whole = S.whole === key + v.date, most = whole ? Infinity : MOST[key], rest = !whole && card.lists.some((one) => one.rows.length > most);
    const to = {review_selector: JSON.stringify(v.selector), review_publication: v.reviewed?.publication || ''};
    const row = (x) => html`<li>${key === 'watch' ? link(face(x), 'evidence', 'page-row is-company is-line', {...to, card: x.ticker}) : html`<span class="page-row">${face(x)}</span>`}</li>`;
    const list = (one) => html`<section>${one.title ? html`<h2>${one.title}</h2>` : ''}<ul class="page-rows">${one.rows.slice(0, most).map(row)}</ul></section>`;
    return html`<div class="page-card" data-card="${key}"><div class="page-lists">${card.lists.filter((one) => one.rows.length).map(list)}</div>${rest ? html`<p class="page-way">${btn(say('all', {n: count(card.count)}), 'today-all', key + v.date, 'text-btn')}</p>` : ''}</div>`;
  }
  function whole(key) { S.whole = key; patchMain(); }
  return {answer, dayWords, dayOnly, dayFace, headDay, verdict, dayNamed, land, facts, detail, order, ordering, arrange, sort, search, say, points, shareCell, tallest, counts, move, company, found, searchField, whole, refused};
})();

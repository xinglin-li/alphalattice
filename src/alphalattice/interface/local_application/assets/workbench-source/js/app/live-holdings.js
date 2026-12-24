/* The portfolio's group, one book on one day: Holdings says what the day holds and what changed, in one list;
 * Performance how the book did, the days it has run first and its sealed report as a past replay. A day the book ran
 * reads the Host's one value for it (`/api/workbench/today`), a replayed session the book's own dated read; no figure
 * is computed here. One switcher changes the day for the group. */
const LiveHoldings = (() => {
  const S = {marked: false, holding: '', replay: null, checks: false};
  const say = (key, slots) => t('workbench.page.holdings_' + key, slots);
  const day = (iso) => String(iso).slice(5);
  /* Whether the day on screen is one the book ran: a replayed one takes its place only once it is read. */
  const ran = () => Data.performanceMode() === 'forward' || Data.portfolioReading() && Data.acceptedMode() === 'forward';
  const asked = () => hashParams().get('performance') === 'forward'; // a day the book ran, whether or not its read has come
  /* Another day is on its way: the one on screen stays whole until it comes. */
  const reading = () => Boolean(Data.today().other || !asked() && Data.portfolioReading());
  /* The read of the book in view; a book or a day still on its way lends nothing to the one asked for. */
  const book = () => Data.ready && app.book && Data.subject()?.task_id === app.book ? Data.raw() : null;
  function dated() {
    if (!ran()) return book()?.holdings_basis || null;
    const read = book()?.forward_holdings, v = running();
    return read && (v ? read.entry_session === v.date : !Data.today().loading) ? read : null;
  }
  const rowsRead = () => (ran() ? dated()?.holdings : book() && Data.holdings()) || [];
  const tone = (points) => points > 0 ? 'gain' : points < 0 ? 'loss' : 'still';
  /* The running strategy's day, where it is this book's; the group with no book named is that strategy's. */
  function running() {
    const v = Data.today().value;
    return v?.status === 'TODAY' && (!app.book || v.book_task_id === app.book) ? v : null;
  }

  /* The update a link names for the day: the book as that update left it, though a later one stands for the day now. */
  const named = () => asked() ? hashParams().get('forward_update') || '' : '';
  /* The day's own value, where it is of the update in view. */
  function current() {
    const v = running();
    return v && (!named() || [v.earlier_update, v.selector.update_task_id].includes(named())) ? v : null;
  }

  /* No strategy runs forward here: the group with no book named is the list of saved ones. */
  function noneRuns() {
    const {value, loading, error} = Data.today();
    return !loading && !error && value?.status !== 'TODAY';
  }

  /* ---- the day: a book the group opens, and the switcher ---- */
  /* No book in the address is the running strategy's; a day it ran stands at that day's update, which a link may name
   * though no later one exists. */
  function ensure() {
    if (!DATA_PAGES.has(app.page)) return;
    const v = running();
    if (!v || Data.today().loading || app.book && !asked() || app.book && ran() && (named() ? [named()] : [v.earlier_update || '', v.selector.update_task_id]).includes(Data.portfolioUpdate())) return;
    void Data.openPortfolio(v.book_task_id, null, app.page, app.compareOther || null, null, 'forward', Data.navigationIntent().generation, named() || v.earlier_update || ''); // the same visit: the day is not asked for again
  }
  const RAN = 'ran:';
  /* Every day of the book in view, the newest first: those it ran, then its replay's; a comparison reads a replayed one. */
  function days() {
    const v = app.page !== 'compare' && running(), read = book() ? Data.sessions() : [];
    return [...(v ? v.days.map((d) => RAN + d) : []), ...[...read].reverse()];
  }
  const shownDay = () => ran() && app.page !== 'compare' ? RAN + (running()?.date || Data.todayAsked() || dated()?.entry_session || '') : Data.subject()?.session || '';
  /* The day last chosen, which the one on screen gives way to: a further step counts from it. */
  const chosenDay = () => asked() && app.page !== 'compare' ? RAN + (Data.todayAsked() || running()?.date) : Data.portfolioSession();
  function choose(value) {
    if (!value || value === chosenDay()) return;
    if (!value.startsWith(RAN)) return Data.openPortfolio(app.book, value, app.page, app.compareOther || null, lanePlace(), 'historical', null, '');
    Data.beginNavigation();
    replaceHash({performance: 'forward', date: value.slice(RAN.length), session: '', forward_update: ''}); // a day chosen is the page's own choice, never a place to go back to
    patchMain();
  }
  function step(by) {
    const all = days(), here = all.indexOf(chosenDay());
    if (here >= 0 && all[here - by]) return choose(all[here - by]);
  }
  function switcher() {
    const all = days(), shown = shownDay(), here = all.indexOf(shown), iso = shown.replace(RAN, '');
    if (!iso) return '';
    const move = (action, at, glyph, word) => btnAttrs(icon(glyph), action, '', 'icon-btn compact day-step', html`aria-label="${t(word)}"${all[at] ? '' : ' disabled'}`);
    const choices = all.map((value) => ({value, title: LiveToday.dayWords(value.replace(RAN, '')).join(''), meta: value.startsWith(RAN) ? '' : say('replayed')}));
    return html`<span class="day-switch"${reading() ? ' aria-busy="true"' : ''}>${picker('holdingsSession', choices, {kind: 'text', selected: shown, label: LiveToday.say('day'), face: LiveToday.dayFace(iso)})}${move('session-prev', here + 1, 'back', 'Previous holdings session')}${move('session-next', here < 0 ? -1 : here - 1, 'arrow', 'Next holdings session')}</span>`;
  }
  /* The review's state in one word: the day's own, or the standing of the book a replay is of. */
  function standing() {
    if (ran()) return LiveToday.verdict(current());
    const reviewed = book()?.review_standing?.status === 'REVIEWED';
    return book() ? html`<span class="today-verdict is-open">${icon(reviewed ? 'approve' : 'history')}<span>${reviewed ? codeWords('REVIEWED') : say('replayed')}</span></span>` : '';
  }
  /* A book beside the running strategy's opens the path by its name. */
  const scope = () => book() && !running() ? {scope: {name: LiveViews.bookTitle(Data.subject()), href: routeUrl('portfolio-studies'), self: false}} : {};
  const head = (word) => objectHead(t(word), '', standing(), switcher(), book() ? LiveViews.bookTools(Data.subject()) : [], scope());

  /* ---- every holding of the day in one list, and the day's exits at its end ---- */
  /* A day the Host composes no value for, in that value's shape: each figure, move and count as its own read gives it. */
  function recorded() {
    const basis = dated(), names = new Map((Data.today().value?.holdings || []).map((row) => [row.ticker, row.name])), companies = I18N.zh && book()?.presentation?.companies || {};
    const share = (part) => part == null ? null : fmt(100 * part) + '%';
    const holdings = rowsRead().map((row) => {
      const before = share(row.preceding_weight), now = share(row.current_weight);
      return {id: row.listing_id, ticker: row.ticker || row.listing_id, name: companies[row.listing_id] || row.name || names.get(row.ticker) || '', before, now, was: 100 * (row.preceding_weight || 0), held: 100 * (row.current_weight || 0), points: 100 * (row.weight_change || 0), move: row.move, why: ''};
    }).sort((a, b) => b.held - a.held || b.was - a.was || a.ticker.localeCompare(b.ticker));
    const from = basis?.preceding_formation_session;
    return {date: (ran() ? basis?.entry_session : basis?.formation_session) || Data.subject()?.session || '', compared: holdings.some((row) => row.before !== null) ? {session: from ? day(from) : say('before')} : null, counts: basis?.counts || {}, holdings};
  }
  const shown = () => ran() || !app.book ? current() || (dated() ? recorded() : null) : book() ? recorded() : null;
  /* A holding by its listing where its read names one -- two may share a ticker -- else by the ticker the day's value gives. */
  const keyOf = (row) => row.id || row.ticker;
  const recordOf = (key) => rowsRead().find((row) => row.listing_id === key) || rowsRead().find((row) => row.ticker === key);
  const sectorsOf = () => new Map(rowsRead().filter((row) => row.sector).flatMap((row) => [[row.ticker, row.sector], [row.listing_id, row.sector]]));
  /* A sector's own word where the page has it, else as its classification spells it. */
  function sectorWord(name) {
    const key = 'workbench.sector.' + String(name || '').toLowerCase().replace(/\W+/g, '_'), word = name ? t(key) : '';
    return word === key ? name : word;
  }
  const ORDERS = {company: (row) => row.name || row.ticker, change: (row) => row.points, moved: (row) => Math.abs(row.points), before: (row) => row.was, now: (row) => row.held};
  /* The list has two entries: by share, and by what changed most. Each opens in its own order; a head pressed after that holds. */
  const byChange = () => hashParams().get('list') === 'changes';
  function enter() {
    if (S.byChange === byChange()) return;
    S.byChange = byChange();
    LiveToday.arrange(S.byChange ? 'moved' : 'now');
  }
  function arranged(v, sectors) {
    const [key, way] = LiveToday.ordering(), of = key === 'sector' ? (row) => sectorWord(sectors.get(keyOf(row))) : ORDERS[key];
    const order = (a, b) => { const [x, y] = [of(a), of(b)]; return way * (typeof x === 'string' ? x.localeCompare(y) : x - y) || b.held - a.held || b.was - a.was || a.ticker.localeCompare(b.ticker); };
    const rows = v.holdings.filter((row) => LiveToday.found(row) && (!S.marked || row.why)).sort(order);
    return key === 'moved' ? [rows, []] : [rows.filter((row) => row.move !== 'exited'), rows.filter((row) => row.move === 'exited')]; // by what changed most, an exit stands where its change does
  }
  function line(v, row, peak, sectors) {
    const why = row.why ? html`<span class="hold-why"><i class="today-gem" aria-hidden="true"></i>${row.line}</span>` : '';
    const change = v.compared ? html`${LiveToday.move(row, peak)}<span class="hold-delta num ${tone(row.move === 'kept' ? 0 : row.points)}">${row.move === 'kept' ? '' : LiveToday.points(row)}</span><span class="today-was num">${row.before || ''}</span>` : '';
    return html`<li>${btnAttrs(html`${LiveToday.company(row)}<span class="hold-sector">${sectorWord(sectors.get(keyOf(row)))}</span>${change}${LiveToday.shareCell(row)}${why}`, 'holding', keyOf(row), `hold-row${v.compared ? '' : ' is-alone'}`)}</li>`;
  }
  function columns(v) {
    const [by, way] = LiveToday.ordering();
    const sort = (key, word) => btnAttrs(word, 'holding-sort', key, 'hold-sort', html`aria-label="${t('Sort by {label}', {label: word})}"${by === key ? html` aria-pressed="true" data-way="${way < 0 ? 'down' : 'up'}"` : ' aria-pressed="false"'}`);
    return html`<div class="hold-cols${v.compared ? '' : ' is-alone'}" role="group" aria-label="${LiveToday.say('order')}">${sort('company', LiveToday.say('company'))}${sort('sector', say('sector'))}${v.compared ? html`${sort('change', say('change'))}<span>${LiveToday.say('points')}</span>${sort('before', v.compared.session)}` : ''}${sort('now', day(v.date))}</div>`;
  }
  function list(v) {
    const sectors = sectorsOf(), [held, exits] = arranged(v, sectors), peak = LiveToday.tallest(v), rows = (group) => html`<ul class="today-rows">${group.map((row) => line(v, row, peak, sectors))}</ul>`;
    if (!held.length && !exits.length) return html`<p class="today-none">${LiveToday.say('not_found')}</p>`;
    return html`${columns(v)}${rows(held)}${exits.length ? html`<h3 class="hold-exits">${LiveToday.say('exited')} <span class="num">${count(exits.length)}</span></h3>${rows(exits)}` : ''}`;
  }
  function paintList() {
    const place = document.getElementById('holdingsMatches'), v = shown();
    if (place && v) place.innerHTML = markupOf(list(v));
  }

  /* ---- what the day's holdings are exposed to, as the day's own read says it ---- */
  const figure = (value, word, lead = false) => html`<div${lead ? ' class="is-lead"' : ''}><span class="risk-figure num">${value}</span><small>${word}</small></div>`;
  function riskFigures(risk) {
    return html`<div class="risk-facts">${figure(pctFraction(risk.volatility_per_session), say('risk_day'), true)}${figure(pctFraction(risk.systematic_share), say('risk_shared'))}${figure(pctFraction(risk.specific_share), say('risk_own'))}</div>`;
  }
  /* A replayed session says what it came to: its return, what it turned over and what that cost. */
  function sessionFigures() {
    const p = book()?.position;
    return p?.netReturn == null ? '' : html`<div class="risk-facts">${figure(signed(p.netReturn, 'percent'), say('session_return'), true)}${figure(num(p.turnover, 'percent'), say('session_turnover'))}${figure(num(p.costFraction, 'percent'), say('session_cost'))}</div>`;
  }
  function contributors(v, risk) {
    const rows = risk.top_contributors || [], most = rows[0]?.share;
    if (!rows.length) return '';
    const held = new Map(v.holdings.map((row) => [row.ticker, row])), strip = (cls, part) => html`<i class="${cls}" style="width:${Math.min(100, 100 * part / most)}%"></i>`;
    return html`<section><h3>${say('risk_most')}</h3><div class="risk-row risk-cols" aria-hidden="true"><span></span><span></span><span>${say('weight')}</span><span>${say('risk_share')}</span></div><ul class="today-rows">${rows.map((row) => html`<li class="risk-row">${LiveToday.company(held.get(row.name) || {ticker: row.name})}<span class="risk-pair" aria-hidden="true">${strip('is-weight', row.weight)}${strip('is-risk', row.share)}</span><span class="num today-was">${fmt(100 * row.weight)}%</span><span class="num today-share">${fmt(100 * row.share)}%</span></li>`)}</ul></section>`;
  }
  function bySector() {
    const read = ran() ? dated()?.sectors : book()?.sectors, slices = (read?.weights || []).map((part) => [sectorWord(part.sector), 100 * part.weight]);
    return slices.length ? html`<section><h3>${say('by_sector')}</h3>${meter({kind: 'composition', slices, limit: slices.length, label: say('by_sector'), places: 2, cls: 'risk-sectors'})}</section>` : '';
  }
  function exposure(v) {
    const risk = ran() ? dated()?.date_risk : null, read = risk?.risk_status === 'EVALUATED';
    const title = ran() ? 'risk' : 'session', note = read ? html`<span class="today-top">${say('risk_note', {date: day(risk.risk_as_of)})}</span>` : '';
    const unread = risk && !read ? html`<div data-date-risk="${risk.risk_status}">${stateLine('metadata', {word: codeWords(risk.risk_status), next: ''})}${risk.reason ? html`<p>${declaredCodeWord(risk.reason) ? codeWords(risk.reason) : coded(risk.reason)}</p>` : ''}</div>` : '';
    const figures = read ? riskFigures(risk) : ran() ? unread : sessionFigures(), tables = html`${read ? contributors(v, risk) : ''}${bySector()}`;
    return isBlank(figures) && isBlank(tables) ? '' : html`<section class="hold-risk" id="holdingsRisk" aria-label="${say(title)}"><header class="today-head"><h2>${say(title)}</h2>${note}</header>${figures}<div class="risk-tables">${tables}</div></section>`;
  }
  function page() {
    queueMicrotask(() => { ensure(); followHolding(); });
    enter();
    const {error} = Data.today(), v = shown(), named = head(placeWord());
    if (!v) return html`${named}${error ? LiveToday.refused(error) : skeleton('rows')}`;
    const risk = ran() ? dated()?.date_risk : null, marked = v.holdings.filter((row) => row.why).length;
    const only = marked ? btnAttrs(html`<i class="today-gem" aria-hidden="true"></i>${LiveToday.say('watch')} <b class="num">${count(marked)}</b>`, 'holdings-marked', '', 'text-btn', html`aria-pressed="${S.marked ? 'true' : 'false'}"`) : '';
    const toRisk = risk?.risk_status === 'EVALUATED' ? btnAttrs(html`${say('risk_day')} <b class="num">${pctFraction(risk.volatility_per_session)}</b>${icon('chevron')}`, 'holdings-risk', '', 'text-btn') : '';
    return html`${named}<div class="today holdings-page"${reading() ? ' aria-busy="true"' : ''}><section class="hold-list" aria-label="${LiveToday.say('holdings')}">${LiveToday.counts(v)}<div class="hold-tools">${LiveToday.searchField()}${only}${toRisk}</div><div id="holdingsMatches">${list(v)}</div></section>${exposure(v)}</div>`;
  }
  /* One holding in the window's detail: the day's own words on it, then what the book's read records. */
  function detail(key) {
    const v = shown(), row = v?.holdings.find((one) => keyOf(one) === key), record = recordOf(key);
    return row && LiveToday.detail(v, row, record ? LiveViews.holdingDetail(record) : '');
  }
  function holding(key) {
    const said = detail(key);
    if (said) { S.holding = key; Window.openInspector({mode: 'detail', readHeader: () => detail(key) || said, ...said, by: ['holding', key]}); }
  }
  /* An open holding stays with the day: another day says it anew, and one that does not hold it closes it. */
  function followHolding() {
    if (!S.holding || !Window.openedBy('holding', S.holding)) return;
    const said = shown() && detail(S.holding);
    if (said) Window.setInspectorBody(said.body); else if (shown()) Window.closeInspector(false);
  }

  /* ---- how the book did: the days it has run as figures, their chart from five on, and its replay ---- */
  const CHART_FROM = 5;
  const moved = (part) => html`${signed(100 * part, 'ratio')}<span class="num-unit">%</span>`; // a column of returns keeps its decimals
  const outcomes = () => (Data.forwardPerformance()?.available === true && Data.forwardPerformance().series) || [];
  const PENDING = {ENTRY_SETTLED_OUTCOME_PENDING: 'pending', PROPOSAL_NOT_YET_SETTLED: 'proposed'};
  function realized() {
    if (!dated() || !Data.forwardPerformance()) return Data.portfolioReading() || Data.today().loading ? skeleton('rows') : ''; // the day's own read is on its way
    const read = Data.forwardPerformance(), rows = outcomes(), open = (Data.rollingPerformance()?.open_positions || []).filter((one) => PENDING[one.status]), total = read?.selected_window_metrics?.cumulative_return, cost = read?.cost_bps_per_side;
    const held = (from, to) => html`<span class="perf-held num"><span>${day(from)}</span>${icon('arrow')}<span>${day(to)}</span></span>`;
    const waiting = [...open].reverse().map((one) => html`<li class="perf-row">${held(one.entry_session, one.holding_end_session)}<span class="perf-state">${say(PENDING[one.status])}</span></li>`);
    const lines = [...waiting, ...[...rows].reverse().slice(0, CHART_FROM).map((row) => html`<li class="perf-row">${held(row.entry_session, row.holding_end_session)}<span class="num today-share ${tone(row.net_simple_return)}">${moved(row.net_simple_return)}</span></li>`)];
    if (!lines.length) return html`<p class="today-calm">${icon('clock')}<span>${say('none_realized')}<small>${LiveActivation.forwardAbsence(Data.subject()) || ''}</small></span></p>`;
    const lead = total == null ? html`<p class="perf-none">${say('none_realized')}</p>` : html`<span class="perf-total num">${moved(total)}</span><span class="perf-days num"><b>${count(rows.length)}</b><small>${say(rows.length === 1 ? 'days_one' : 'days')}</small></span>`;
    return html`<section class="perf" aria-label="${say('since')}"><div class="perf-lead"><p class="perf-key">${say('since')}</p><div class="perf-figure">${lead}</div></div>
      <div class="perf-ledger"><div class="perf-key"><span>${say('held')}</span><span>${say('return')}</span></div><ul class="today-rows">${lines}</ul><p class="caption">${cost == null ? '' : say('perf_note', {cost: num(Number(cost) / 100, 'percent')})}${rows.length < CHART_FROM ? ' ' + say('chart_from', {n: CHART_FROM}) : ''} ${rows.length ? btn(t('Underlying values'), 'chart-data', 'forward', 'text-btn') : ''}</p></div></section>${rows.length < CHART_FROM ? '' : ranChart(rows)}`;
  }
  /* The realized days' own chart, on its own scale and named for itself; the replay's stays in its place. */
  function ranChart(rows) {
    const drawn = rows.map((row) => ({date: row.holding_end_session, daily: 100 * row.net_simple_return}));
    return html`<section class="perf-chart" aria-label="${say('daily')}"><h2>${say('daily')}</h2>${chart('daily', false, {id: 'realized', rows: drawn, lines: [{key: 'daily', daily: 'daily', cls: 'series', label: 'workbench.page.holdings_daily'}], title: say('daily'), label: say('daily'), note: say('daily_note')})}</section>`;
  }
  const fold = (action, value, open, word, facts = '') => btnAttrs(html`${icon('chevron')}<span class="perf-fold-name">${word}</span>${facts}`, action, value, 'perf-fold', html`aria-expanded="${open ? 'true' : 'false'}"`);
  /* The replay stands open while the book has run too few days to draw, and on a day of its own; a reader's own
   * choice holds for this book on days like the one it was made on. */
  const replayPlace = () => app.book + (ran() ? ' ran' : '');
  const replayOpen = () => S.replay?.place === replayPlace() ? S.replay.open : !ran() || outcomes().length < CHART_FROM;
  function replay() {
    const s = Data.sessions(), m = Data.metrics(), open = replayOpen(), fact = (word, value) => value ? html`<span class="perf-fact">${word} <b class="num">${value}</b></span>` : '';
    const facts = html`<span class="num perf-range">${s[0]} — ${s.at(-1)}</span>${open ? '' : html`${fact(say('report_days'), count(s.length))}${fact(t('Annualized return'), num(m.annual, 'percent'))}${fact(t('Maximum drawdown'), num(m.drawdown, 'percent'))}`}`;
    return html`<section class="perf-replay" aria-label="${say('replay')}">${fold('portfolio-performance', open ? 'forward' : 'historical', open, say('replay'), facts)}${open ? Portfolio.report() : ''}</section>`;
  }
  function checks() {
    const subject = Data.subject(), raw = book();
    const inside = S.checks ? html`${LiveViews.portfolioDetails()}${LiveActivation.runs() ? LiveActivation.panel(subject) : ''}${standingPanel(raw?.standing)}${LiveViews.researchTiming(raw?.timing)}` : '';
    return html`<section class="perf-checks" aria-label="${t('Diagnostics')}">${fold('portfolio-tab', 'diagnostics', S.checks, say('checks'))}${inside}</section>`;
  }
  function performance() {
    queueMicrotask(ensure);
    const named = head('workbench.page.holdings_performance'), subject = Data.subject();
    if (!book()) return html`${named}${skeleton('rows')}`;
    queueMicrotask(() => void LiveActivation.ensure(subject));
    return html`${named}<div class="today performance-page"${reading() ? ' aria-busy="true"' : ''}>${ran() ? realized() : ''}${LiveActivation.runs() ? '' : LiveActivation.panel(subject)}${replay()}${checks()}</div>`;
  }
  function compare() {
    queueMicrotask(ensure);
    return book() ? LiveViews.comparePage() : html`${head('workbench.page.compare')}${skeleton('body')}`;
  }
  const showReplay = (value) => { S.replay = {place: replayPlace(), open: value === 'historical'}; patchMain(); };
  const showChecks = () => { S.checks = !S.checks; patchMain(); };

  /* ---- the facts panel: every other date, window and state of the day in view ---- */
  function facts() {
    const v = ran() ? current() : null, d = dated(), risk = ran() ? d?.date_risk : null, run = Data.forwardPerformance(), p = run?.selected_window_metric_provenance || {}, whole = Data.rollingPerformance();
    const some = (rows) => { const said = rows.filter(([, value]) => value !== '' && value != null); return said.length ? kv(said) : ''; };
    const span = (from, to) => from && to ? dateRange(from, to) : '';
    const sections = [
      ...LiveToday.facts(v),
      {title: say('facts_day'), body: some([[t('Formation'), d?.formation_session], [t('Entry'), d?.entry_session], [t('Holding end'), d?.holding_end_session], [say('compared'), v?.compared?.words || d?.preceding_formation_session], [say('weights'), basisWords(d)],
        [t('Risk as-of'), risk?.risk_as_of], [t('Risk gap to positions (sessions)'), risk?.sessions_before_the_positions == null ? '' : count(risk.sessions_before_the_positions)], [t('Covered weight'), risk?.covered_weight == null ? '' : pctFraction(risk.covered_weight)], [t('Ex-ante volatility annualized'), risk?.volatility_annualized == null ? '' : pctFraction(risk.volatility_annualized)]])},
      run && ran() ? {title: say('facts_run'), body: some([[t('Selected window'), span(p.selected_start, p.selected_end)], [t('Observations'), p.observation_count == null ? '' : count(p.observation_count)], [t('Observed through'), p.observed_through], [t('Published'), p.published_at ? when(p.published_at) : ''], [t('Cost lane'), run.cost_bps_per_side ? `${run.cost_bps_per_side} ${t('bps per side')}` : ''], [t('Claim'), p.claim ? codeWords(p.claim) : ''], [t('Execution basis'), p.execution_basis === 'DAILY_BAR_QA_NOT_VERIFIED_VENUE_EXECUTION' ? t('Daily bar QA returns; not verified venue execution.') : ''], [t('Source book task'), p.source_book_task_id ? hashCell(p.source_book_task_id, Infinity) : ''], [t('Publication'), p.publication_hash ? hashCell(p.publication_hash) : ''], [t('Window proof'), p.window_hash ? hashCell(p.window_hash) : '']])} : null,
      whole ? {title: say('facts_whole'), body: some([[t('Formation range'), span(whole.formation_range?.start, whole.formation_range?.end)], [t('Outcomes observed through'), whole.outcomes_observed_through], [t('Observations'), whole.observation_count == null ? '' : count(whole.observation_count)], [say('total'), pctFraction(whole.metrics?.cumulative_return)], [t('Annualized return'), pctFraction(whole.metrics?.annualized_return)], [t('Volatility'), pctFraction(whole.metrics?.annualized_volatility)], [t('Maximum drawdown'), pctFraction(whole.metrics?.maximum_drawdown)], ['Sharpe', fmt(whole.metrics?.sharpe)], ['Sortino', fmt(whole.metrics?.sortino)], [t('Rolling head'), whole.head_hash ? hashCell(whole.head_hash) : ''], [t('Base report'), whole.base_report_hash ? hashCell(whole.base_report_hash) : '']])} : null,
    ];
    return sections.filter((one) => one && !isBlank(one.body));
  }
  /* What the day's weights are, in the words of the read that gives them. */
  const BASES = {HISTORICAL_REPLAY: 'weights_replay', CONDITIONAL_ESTIMATE: 'weights_estimate', OBSERVED_RESEARCH_ENTRY: 'weights_entry'};
  const basisWords = (d) => BASES[d?.basis] ? say(BASES[d.basis]) : '';

  const sort = (key) => { LiveToday.sort(key); patchMain(); };
  const onlyMarked = () => { S.marked = !S.marked; patchMain(); };
  const toRisk = () => document.getElementById('holdingsRisk')?.scrollIntoView({block: 'start'});
  return {byChange, page, noneRuns, scope, performance, compare, holding, sort, onlyMarked, toRisk, paintList, choose, step, switcher, standing, showReplay, showChecks, facts, sectorWord};
})();

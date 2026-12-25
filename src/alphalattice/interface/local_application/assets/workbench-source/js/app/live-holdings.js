/* A book's holdings on any day it ran or replayed, what a day it ran changed and why, and how the book did: the days it has
 * run first and its sealed report as a past replay. A day the book ran reads the Host's one value for it
 * (`/api/workbench/today`), a replayed session the book's own dated read; no figure is computed here. One switcher
 * changes the day for the group. */
const LiveHoldings = (() => {
  const S = {replay: null, checks: false};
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

  /* No strategy runs here, or none did on the day asked for: the page says so, and what to say so that one does. */
  function noneRuns() {
    const {value, loading, error} = Data.today();
    return !loading && !error && value?.status !== 'TODAY';
  }
  function none() {
    const v = Data.today().value, saved = LiveStrategies.first();
    return html`${objectHead(t(dockWord('portfolio')), '', '', '', [], {plain: true})}${v?.date ? LiveToday.missed(v) : emptyState(say('none'), '', 'page-empty', '', {ask: saved ? say('none_ask', {name: saved.name}) : saved === null ? t('workbench.page.strategies_none_ask') : ''})}`;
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
  /* The day last chosen, which the one on screen gives way to. */
  const chosenDay = () => asked() && app.page !== 'compare' ? RAN + (Data.todayAsked() || running()?.date) : Data.portfolioSession();
  function choose(value) {
    if (!value || value === chosenDay()) return;
    if (!value.startsWith(RAN)) return Data.openPortfolio(app.book, value, app.page, app.compareOther || null, lanePlace(), 'historical', null, '');
    Data.beginNavigation();
    replaceHash({performance: 'forward', date: value.slice(RAN.length), session: '', forward_update: ''}); // a day chosen is the page's own choice, never a place to go back to
    patchMain();
  }
  function switcher() {
    const v = running(), noted = v ? LiveHistory.noted(v.book_task_id) : new Map();
    const shown = shownDay(), all = days().map((value) => ({value, title: LiveToday.dayWords(value.replace(RAN, '')).join(''), meta: value.startsWith(RAN) ? noted.get(value.slice(RAN.length)) || '' : say('replayed')}));
    return shown.replace(RAN, '') ? Board.days('holdingsSession', 'holdings-day', all, shown, shown.replace(RAN, ''), reading(), chosenDay()) : '';
  }
  /* The review's state in one word: the day's own, or the standing of the book a replay is of. */
  function standing() {
    if (ran()) return current() ? html`<span>${LiveToday.say('review')}</span>${LiveToday.verdict(current())}` : '';
    const reviewed = book()?.review_standing?.status === 'REVIEWED';
    return book() ? html`<span class="page-verdict">${reviewed ? codeWords('REVIEWED') : say('replayed')}</span>` : '';
  }
  const head = (word) => objectHead(t(word), '', current() ? LiveToday.report(current()) : '', switcher(), book() ? LiveViews.bookTools(Data.subject()) : []);
  /* The strategy a day is of, one press from its own page. */
  const strategyOf = (v) => link(v.strategy, 'strategies', '', {strategy: v.book_task_id});

  /* ---- every holding of the day in one list, and the day's exits at its end ---- */
  /* A day the Host composes no value for, in that value's shape: each figure, move and count as its own read gives it. */
  function recorded() {
    const basis = dated(), names = new Map((Data.today().value?.holdings || []).map((row) => [row.ticker, row.name])), companies = book()?.presentation?.companies || {};
    const share = (part) => part == null ? null : fmt(100 * part) + '%';
    const holdings = rowsRead().map((row) => {
      const before = share(row.preceding_weight), now = share(row.current_weight);
      return {id: row.listing_id, ticker: row.ticker || row.listing_id, name: companies[row.listing_id] || row.name || names.get(row.ticker) || '', before, now, was: 100 * (row.preceding_weight || 0), held: 100 * (row.current_weight || 0), points: 100 * (row.weight_change || 0), move: row.move, sector: row.sector || ''};
    }).sort((a, b) => b.held - a.held || b.was - a.was || a.ticker.localeCompare(b.ticker));
    const from = basis?.preceding_formation_session;
    return {date: (ran() ? basis?.entry_session : basis?.formation_session) || Data.subject()?.session || '', compared: holdings.some((row) => row.before !== null) ? {session: from ? day(from) : say('before')} : null, counts: basis?.counts || {}, holdings, sectors: ((ran() ? basis?.sectors : book()?.sectors)?.weights || []).map((part) => ({sector: part.sector, held: 100 * part.weight, share: share(part.weight)}))};
  }
  const shown = () => ran() || !app.book ? current() || (dated() ? recorded() : null) : book() ? recorded() : null;
  /* A holding by its listing where its read names one -- two may share a ticker -- else by the ticker the day's value gives. */
  const recordOf = (row) => rowsRead().find((one) => one.listing_id === row.id) || rowsRead().find((one) => one.ticker === row.ticker);
  /* What the book's own read records on a holding, under what the day says of it. */
  const more = (row) => { const record = recordOf(row); return record ? LiveViews.holdingDetail(record) : Data.portfolioReading() ? skeleton('rows') : ''; };

  /* ---- the holdings: where the money is ---- */
  /* The risk a day's holdings are predicted to run, as the day's own read gives it. */
  const riskOf = () => ran() ? dated()?.date_risk : null;
  /* A replayed session says first what it came to. */
  function came() {
    const p = ran() ? null : book()?.position;
    return p?.netReturn == null ? '' : Board.strip([{name: say('session_return'), value: signed(p.netReturn, 'percent'), tone: Board.toneOf(signed(p.netReturn, 'percent'))}, {name: say('session_turnover'), value: num(p.turnover, 'percent')}, {name: say('session_cost'), value: num(p.costFraction, 'percent')}], say('session'));
  }
  /* The companies the most of a day's risk comes from, each beside its weight. The book's own read brings it after the day, so
   * its place is held until then; a day whose risk was not read says why. */
  function risk(v) {
    const read = riskOf(), at = {ic: 'bars', name: say('risk_most')};
    if (!read) return current() && !dated() ? Board.card('risk', at, html`<div class="plot-held" aria-busy="true"></div>`) : '';
    if (read.risk_status !== 'EVALUATED') return Board.card('risk', at, html`<p class="page-none">${codeWords(read.reason)}</p>`);
    const held = new Map(v.holdings.map((row) => [row.ticker, row])), share = (part) => fmt(100 * part, 1) + '%';
    const note = html`<span class="hint" data-tip="${say('risk_note', {date: day(read.risk_as_of)})}" tabindex="0">${say('risk_day')}</span> \u00b7 ${say('risk_split', {share: fmt(100 * read.systematic_share, 0) + '%'})}`;
    return Board.card('risk', {...at, value: pctFraction(read.volatility_per_session), note}, Chart.rows({label: say('risk_most'), names: [say('risk_share'), say('risk_weight')],
      rows: read.top_contributors.map((row) => ({key: 'held:' + (held.get(row.name)?.id || row.name), name: LiveToday.company(held.get(row.name) || {ticker: row.name}), part: row.share, said: share(row.share), beside: row.weight, besides: share(row.weight)}))}));
  }
  function pictures(v) {
    const {leading, top} = v, before = (value) => value ? t('workbench.page.overview_before', {value}) : '';
    const sectors = v.sectors.length ? Board.card('sectors', {ic: 'pie', name: LiveToday.say('by_sector'), value: leading?.now, note: leading ? [say('leading', {n: leading.count}), before(leading.before)].filter(Boolean).join(' \u00b7 ') : ''}, LiveToday.besideList(v)) : '';
    return html`<div class="page-cards">${sectors}${Board.card('top', {ic: 'bars', name: LiveToday.say('top'), value: top?.now, note: before(top?.before)}, LiveToday.largest(v, v.compared ? [day(v.date), v.compared.session] : null))}${risk(v)}</div>`;
  }
  function holdings(v) {
    const day = current(), {held, net} = v.counts, n = held ?? v.holdings.filter((row) => row.move !== 'exited').length;
    return html`${Board.title(say('stocks', {n: count(n)}), html`${day ? strategyOf(day) : html`<span>${LiveViews.bookTitle(Data.subject())}</span>`}${net ? html`<span>${say(net > 0 ? 'more' : 'fewer', {n: count(Math.abs(net))})}</span>` : ''}${standing()}`)}${came()}${pictures(v)}${LiveToday.positions(v)}`;
  }

  /* ---- the rebalance: how much the day turned over, what each kind of change moved, and why each company's did ---- */
  const WAYS = {opened: 'in', increased: 'in', reduced: 'out', exited: 'out'};
  function rebalance(v) {
    const {counts, moved, rule} = v, n = LiveToday.movedOf(v), of = html`${strategyOf(v)}${v.compared ? html`<span class="num">${v.compared.session} \u2192 ${day(v.date)}</span>` : ''}`;
    if (!v.compared) return html`${Board.title(LiveToday.say('first_day'), of)}<p class="page-way">${link(t('workbench.page.strategies_holdings'), 'portfolio', 'text-btn', {list: ''})}</p>`;
    if (!n) return Board.title(LiveToday.say('unchanged'), of);
    const kind = (move) => ({name: LiveToday.say(move), value: count(counts[move] || 0), note: html`${moved[move] ? html`<b class="${Board.toneFor(move)}">${moved[move]}</b>` : ''}${moved[move] && rule ? ' \u00b7 ' : ''}${rule ? rule[WAYS[move]] : ''}`});
    return html`${Board.title(say('changed', {n: count(n)}), of)}${Board.strip([{name: say('session_turnover'), value: moved.turnover, note: rule?.trades}, ...Object.keys(WAYS).map(kind)], LiveToday.say('changes'))}${v.sectors.length ? Board.card('sectors', {ic: 'pie', name: say('sectors_moved'), value: moved.across, note: say('across')}, LiveToday.sectorsMoved(v)) : ''}${LiveToday.changed(v)}`;
  }
  /* The holdings of the day in view, or what that day changed. */
  function page() {
    queueMicrotask(ensure);
    const {error} = Data.today(), v = shown(), day = current(), changes = hashParams().get('list') === 'changes' && day, named = head(dockWord('portfolio'));
    if (!v) return html`${named}${error ? LiveToday.refused(error) : skeleton('rows')}`;
    LiveToday.follow(v, more);
    return html`${named}<div class="page-column"${reading() ? ' aria-busy="true"' : ''}>${day ? LiveToday.near(day) : ''}${changes ? rebalance(day) : holdings(v)}</div>`;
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
    const lines = [...waiting, ...[...rows].reverse().slice(0, CHART_FROM).map((row) => html`<li class="perf-row">${held(row.entry_session, row.holding_end_session)}<span class="num ${tone(row.net_simple_return)}">${moved(row.net_simple_return)}</span></li>`)];
    if (!lines.length) return html`<p class="page-none">${say('none_realized')} ${LiveActivation.forwardAbsence(Data.subject()) || ''}</p>`;
    const lead = total == null ? html`<p class="perf-none">${say('none_realized')}</p>` : html`<span class="perf-total num">${moved(total)}</span><span class="perf-days num"><b>${count(rows.length)}</b><small>${say(rows.length === 1 ? 'days_one' : 'days')}</small></span>`;
    return html`<section class="perf" aria-label="${say('since')}"><div class="perf-lead"><p class="perf-key">${say('since')}</p><div class="perf-figure">${lead}</div></div>
      <div class="perf-ledger"><div class="perf-key"><span>${say('held')}</span><span>${say('return')}</span></div><ul class="page-rows">${lines}</ul><p class="caption">${cost == null ? '' : say('perf_note', {cost: num(Number(cost) / 100, 'percent')})}${rows.length < CHART_FROM ? ' ' + say('chart_from', {n: CHART_FROM}) : ''} ${rows.length ? btn(t('Underlying values'), 'chart-data', 'forward', 'text-btn') : ''}</p></div></section>${rows.length < CHART_FROM ? '' : ranChart(rows)}`;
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
    const facts = html`<span class="num perf-range">${s[0]} — ${s.at(-1)}</span>${open ? '' : html`${fact(say('report_days'), count(s.length))}${m.annual == null ? fact(say('total'), num(m.total, 'percent')) : fact(t('Annualized return'), num(m.annual, 'percent'))}${fact(t('Maximum drawdown'), num(m.drawdown, 'percent'))}`}`;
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
    return html`${named}<div class="page-column performance-page"${reading() ? ' aria-busy="true"' : ''}>${ran() ? realized() : ''}${LiveActivation.runs() ? '' : LiveActivation.panel(subject)}${replay()}${checks()}</div>`;
  }
  function compare() {
    queueMicrotask(ensure);
    return book() ? LiveViews.comparePage() : html`${head('workbench.page.compare')}${skeleton('body')}`;
  }
  const showReplay = (value) => { S.replay = {place: replayPlace(), open: value === 'historical'}; patchMain(); };
  const showChecks = () => { S.checks = !S.checks; patchMain(); };

  /* ---- the facts panel: every other date, window and state of the day in view; a strategy's measures stand on its own page,
   * beside whether it passed ---- */
  function facts() {
    const v = ran() ? current() : null, d = dated(), risk = ran() ? d?.date_risk : null, run = Data.forwardPerformance(), p = run?.selected_window_metric_provenance || {}, whole = Data.rollingPerformance();
    const some = (rows) => { const said = rows.filter(([, value]) => value !== '' && value != null); return said.length ? kv(said) : ''; };
    const span = (from, to) => from && to ? dateRange(from, to) : '';
    const sections = [
      ...LiveToday.facts(v),
      {title: say('facts_day'), body: some([[t('Formation'), d?.formation_session], [t('Entry'), d?.entry_session], [t('Holding end'), d?.holding_end_session], [say('compared'), v?.compared?.words || d?.preceding_formation_session], [say('weights'), basisWords(d)],
        [t('Risk as-of'), risk?.risk_as_of], [t('Risk gap to positions (sessions)'), risk?.sessions_before_the_positions == null ? '' : count(risk.sessions_before_the_positions)], [t('Covered weight'), risk?.covered_weight == null ? '' : pctFraction(risk.covered_weight)], [t('Ex-ante volatility annualized'), risk?.volatility_annualized == null ? '' : pctFraction(risk.volatility_annualized)]])},
      run && ran() ? {title: say('facts_run'), body: some([[t('Selected window'), span(p.selected_start, p.selected_end)], [t('Observations'), p.observation_count == null ? '' : count(p.observation_count)], [t('Observed through'), p.observed_through], [t('Published'), p.published_at ? when(p.published_at) : ''], [t('Cost lane'), run.cost_bps_per_side ? `${run.cost_bps_per_side} ${t('bps per side')}` : ''], [t('Claim'), p.claim ? codeWords(p.claim) : ''], [t('Execution basis'), p.execution_basis === 'DAILY_BAR_QA_NOT_VERIFIED_VENUE_EXECUTION' ? t('Daily bar QA returns; not verified venue execution.') : ''], [t('Source book task'), p.source_book_task_id ? hashCell(p.source_book_task_id, Infinity) : ''], [t('Publication'), p.publication_hash ? hashCell(p.publication_hash) : ''], [t('Window proof'), p.window_hash ? hashCell(p.window_hash) : '']])} : null,
      whole ? {title: say('facts_whole'), body: some([[t('Formation range'), span(whole.formation_range?.start, whole.formation_range?.end)], [t('Outcomes observed through'), whole.outcomes_observed_through], [t('Observations'), whole.observation_count == null ? '' : count(whole.observation_count)], [t('Rolling head'), whole.head_hash ? hashCell(whole.head_hash) : ''], [t('Base report'), whole.base_report_hash ? hashCell(whole.base_report_hash) : '']])} : null,
    ];
    return sections.filter((one) => one && !isBlank(one.body));
  }
  /* What the day's weights are, in the words of the read that gives them. */
  const BASES = {HISTORICAL_REPLAY: 'weights_replay', CONDITIONAL_ESTIMATE: 'weights_estimate', OBSERVED_RESEARCH_ENTRY: 'weights_entry'};
  const basisWords = (d) => BASES[d?.basis] ? say(BASES[d.basis]) : '';

  return {page, noneRuns, none, performance, compare, choose, switcher, standing, showReplay, showChecks, facts};
})();

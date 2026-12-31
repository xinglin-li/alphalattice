/* A book's holdings on any day it ran or replayed, and what a day it ran changed and why. A day the book ran reads the Host's one value for it
 * (`/api/workbench/today`), a replayed session the book's own dated read; no figure is computed here. One switcher
 * changes the day for the group. */
const LiveHoldings = (() => {
  const say = (key, slots) => t('workbench.page.holdings_' + key, slots);
  const day = (iso) => String(iso).slice(5);
  /* Whether the day on screen is one the book ran: a replayed one takes its place only once it is read. */
  const ran = () => Boolean(publication() || running()?.file) || Data.performanceMode() === 'forward' || Data.portfolioReading() && Data.acceptedMode() === 'forward';
  const asked = () => hashParams().get('performance') === 'forward' || hashParams().has('strategy') || hashParams().has('forward_update'); // a day the book ran, whether or not its read has come
  /* Another day is on its way: the one on screen stays whole until it comes. */
  const reading = () => Boolean(Data.today().other || !asked() && Data.portfolioReading());
  /* A day of the backtest, as the book's own read tells it. */
  const replayed = () => Boolean(app.book) && !ran();
  const changesAsked = () => app.page === 'portfolio' && hashParams().get('list') === 'changes';
  /* The read of the book in view; a book or a day still on its way lends nothing to the one asked for. */
  function book() {
    const read = Data.ready && app.book && Data.subject()?.task_id === app.book ? Data.raw() : null;
    if (!read || !publication()) return read;
    const selected = current()?.selector, held = read.forward_holdings;
    return selected && held?.reading_task_id === selected.update_task_id && held.reading_publication_hash === selected.update_publication_hash ? read : null;
  }
  function dated() {
    if (!ran()) return book()?.holdings_basis || null;
    const read = book()?.forward_holdings, day = running()?.date || Data.todayAsked();
    return read && (day ? read.entry_session === day : !Data.today().loading) ? read : null;
  }
  const rowsRead = () => (ran() ? dated()?.holdings : book() && Data.holdings()) || [];
  /* The running strategy's day, where it is this book's; the group with no book named is that strategy's. */
  function running() {
    const v = Data.today().value;
    const named = hashParams().get('strategy') || app.book;
    return v?.status === 'TODAY' && (!named || v.book_task_id === named) ? v : null;
  }

  /* The update a link names for the day: the book as that update left it, though a later one stands for the day now. */
  const named = () => asked() ? hashParams().get('forward_update') || '' : '';
  const publication = () => hashParams().get('update_publication_hash') || '';
  /* The day's own value, where it is of the update in view; a day of the backtest has none, and borrows no other day's. */
  function current() {
    const {value, other, loading} = Data.today();
    if (!publication() && other && loading && value?.status === 'TODAY') return value;
    const v = replayed() || publication() && other ? null : running();
    return v && (!named() || [v.earlier_update, v.selector.update_task_id].includes(named())) ? v : null;
  }

  /* No strategy runs here, or none did on the day asked for: the page says so, and what to say so that one does; the strategy
   * file asked for has no day yet. */
  function noneRuns() {
    const {value, loading, error} = Data.today();
    return !loading && !error && value?.status !== 'TODAY';
  }
  function none() {
    const v = Data.today().value, file = hashParams().has('strategy'), saved = file ? null : LiveStrategies.first();
    return html`${objectHead(t(dockWord('portfolio')), '', '', v?.date ? LiveToday.days(v) : '', [], {plain: true})}${v?.date ? LiveToday.missed(v) : file ? emptyState(LiveToday.say('no_day'), '', 'page-empty') : emptyState(say('none'), '', 'page-empty', '', {ask: saved ? say('none_ask', {name: saved.name}) : saved === null ? t('workbench.page.strategies_none_ask') : ''})}`;
  }

  /* ---- the day: a book the group opens, and the switcher ---- */
  /* No book in the address is the running strategy's; a day it ran stands at that day's update, which a link may name
   * though no later one exists. What a day's page shows is its own read and its companies': the whole book comes after them,
   * and a strategy file has none. */
  function ensure() {
    if (!DATA_PAGES.has(app.page)) return;
    const v = running();
    if (!v || v.file || Data.today().loading || app.book && !asked() || app.book && ran() && (named() ? [named()] : [v.earlier_update || '', v.selector.update_task_id]).includes(Data.portfolioUpdate()) && publication() === Data.portfolioPublication()) return;
    const {value, error} = app.page === 'portfolio' ? companiesOf(v) : {value: v};
    if (!value && !error) return;
    void Data.openPortfolio(v.book_task_id, null, app.page, app.compareOther || null, null, 'forward', Data.navigationIntent().generation, named() || v.earlier_update || '', publication()); // the same visit: the day is not asked for again
  }
  const RAN = 'ran:';
  /* Every day of the book in view, the newest first: those it ran, then its replay's; a comparison reads a replayed one, and what a
   * day changed is told of those it ran alone. The example holds a few of the replay's, and says how many. */
  function days() {
    const v = app.page !== 'compare' && (running() || asked() && Data.today().value), read = book() && !changesAsked() ? Data.sessions() : [];
    const ran = v?.days || [], own = v?.date && !ran.includes(v.date) ? [...ran, v.date].sort().reverse() : ran; // a day it did not run stands among them, as on the first page
    return [...own.map((d) => RAN + d), ...read.filter((day) => Data.holds('portfolio_session', day)).reverse()];
  }
  /* The day the figures on screen are of, as their own read says it. */
  const figuresOf = () => !replayed() ? current()?.date || dated()?.entry_session || '' : book()?.holdings_basis?.formation_session || Data.subject()?.session || '';
  const shownDay = () => replayed() || app.page === 'compare' ? figuresOf() : RAN + (figuresOf() || Data.today().value?.date || Data.todayAsked());
  /* The day last chosen, which the one on screen gives way to. */
  const chosenDay = () => asked() && app.page !== 'compare' ? RAN + (Data.todayAsked() || running()?.date) : Data.portfolioSession();
  function choose(value) {
    if (!value || value === chosenDay()) return;
    if (!value.startsWith(RAN)) return Data.openPortfolio(app.book, value, app.page, app.compareOther || null, lanePlace(), 'historical', null, '');
    Data.beginNavigation();
    replaceHash({performance: 'forward', date: value.slice(RAN.length), session: '', forward_update: '', update_publication_hash: ''}); // a day chosen is the page's own choice, never a place to go back to
    patchMain();
  }
  function switcher() {
    const v = running(), noted = v ? LiveHistory.noted(v.book_task_id) : new Map();
    const shown = shownDay(), all = days().map((value) => ({value, title: LiveToday.dayWords(value.replace(RAN, '')).join(''), meta: value.startsWith(RAN) ? noted.get(value.slice(RAN.length)) || '' : say('replayed')}));
    return shown.replace(RAN, '') ? Board.days('holdingsSession', 'holdings-day', all, shown, shown.replace(RAN, ''), reading(), chosenDay(), Data.example && !changesAsked() ? t('workbench.example.days', {n: count(all.length), all: count(all.length + Data.sessions().filter((day) => !Data.holds('portfolio_session', day)).length)}) : '') : '';
  }
  /* The review's state in one word: the day's own, or the standing of the book a replay is of. */
  function standing() {
    if (ran()) return current() ? html`<span>${LiveToday.say('review')}</span>${LiveToday.verdict(current())}` : '';
    const reviewed = book()?.review_standing?.status === 'REVIEWED';
    return book() ? html`<span class="page-verdict">${reviewed ? codeWords('REVIEWED') : say('replayed')}</span>` : '';
  }
  const head = (word) => objectHead(t(word), '', current() ? LiveToday.report(current()) : '', switcher(), book() ? LiveViews.bookTools(Data.subject()) : []);
  /* The strategy a day is of, one press from its own page, and the list it ran on where that is one of its own. */
  const strategyOf = (v) => html`${link(v.strategy, 'strategies', '', {strategy: v.book_task_id})}${v.list ? html`<span class="hint" data-tip="${v.list.said}" tabindex="0">${v.list.line}</span>` : ''}`;

  /* ---- every holding of the day in one list, and the day's exits at its end ---- */
  /* A day the Host composes no value for, in that value's shape: each figure, move and count as its own read gives it. */
  function recorded() {
    const basis = dated(), shown = current(), on = figuresOf(), companies = book()?.presentation?.companies || {};
    const names = new Map((shown?.date === on ? shown.holdings : []).map((row) => [row.id, row.name]));
    const share = (part) => part == null ? null : fmt(100 * part) + '%';
    const holdings = rowsRead().map((row) => {
      const before = share(row.preceding_weight), now = share(row.current_weight);
      return {id: row.listing_id, ticker: row.ticker || row.listing_id, name: companies[row.listing_id] || row.name || names.get(row.listing_id) || '', before, now, was: 100 * (row.preceding_weight || 0), held: 100 * (row.current_weight || 0), points: 100 * (row.weight_change || 0), move: row.move, sector: row.sector || ''};
    }).sort((a, b) => b.held - a.held || b.was - a.was || a.ticker.localeCompare(b.ticker));
    const from = basis?.preceding_formation_session;
    return {date: on, compared: holdings.some((row) => row.before !== null) ? {session: from ? day(from) : say('before')} : null, counts: basis?.counts || {}, holdings, sectors: ((ran() ? basis?.sectors : book()?.sectors)?.weights || []).map((part) => ({sector: part.sector, held: 100 * part.weight, share: share(part.weight)}))};
  }
  const shown = () => ran() || !app.book ? current() || (dated() ? recorded() : null) : book() ? recorded() : null;
  /* A holding by its listing where its read names one -- two may share a ticker -- else by the ticker the day's value gives. */
  const recordOf = (row) => rowsRead().find((one) => one.listing_id === row.id) || rowsRead().find((one) => one.ticker === row.ticker);
  /* What the book's own read records on a holding, under what the day says of it. */
  const more = (row) => { const record = recordOf(row); return record ? LiveViews.holdingDetail(record) : Data.portfolioReading() ? skeleton('rows') : ''; };

  /* ---- the holdings: where the money is ---- */
  /* What the read of a day's companies says of them, and of the whole book's risk; a replayed session is asked for none. */
  const companiesOf = (v) => v.book_task_id ? LiveCompany.cards(v) : {value: {}}, percents = (value) => value + '%';
  const leftOut = (v) => LiveToday.leftOut(companiesOf(v).value?.left_out);
  /* The day in figures: what a replayed session came to; the ten largest together, and the largest; and how far the holdings are
   * expected to move, which comes with the day's companies, so that the places are held until then. */
  function figures(v) {
    const p = ran() ? null : book()?.position, came = p?.netReturn == null ? '' : signed(p.netReturn, 'percent'), {top} = v, first = v.holdings.reduce((one, row) => !one || row.held > one.held ? row : one, null);
    const {value, error} = companiesOf(v), known = value?.risk?.day ? value.risk : null, risk = (key, name, said) => (known || !value && !error) && {name, ...(known ? {value: known[key], ...said()} : {})};
    return Board.strip([...(came ? [{name: say('session_return'), value: came, tone: Board.toneOf(came)}, {name: say('session_turnover'), value: num(p.turnover, 'percent')}, {name: say('session_cost'), value: num(p.costFraction, 'percent')}] : []),
      top && {name: LiveToday.say('top'), value: top.now, note: top.before ? t('workbench.page.overview_before', {value: top.before}) : ''}, first?.held > 0 && {name: say('largest'), value: first.now, note: first.ticker},
      risk('day', say('risk_day'), () => ({tip: say(v.list ? 'risk_note_own' : 'risk_note', {date: day(known.as_of), ...(v.list ? {list: v.list.line} : {})}), note: known.covered ? say('risk_part', {value: known.year, weight: known.covered}) : say('risk_year', {value: known.year})})), risk('market', say('risk_market'), () => ({note: say('risk_rest')}))], say('figures'), true);
  }
  /* How much of the day's risk each company brings beside how much it weighs, as the read of the day's companies gives it: one over
   * the line brings more than its weight, and the few that bring the most are named. A day whose risk was not read says why. */
  const FEW = 5;
  function risk(v) {
    const at = {name: say('risk_most'), lined: true}, {value, error} = companiesOf(v), why = value?.risk?.why;
    if (!value) return Board.card('risk', at, error ? Board.unread(say('risk_unread'), 'researches-again') : Board.held());
    const all = (value.rows || []).filter((row) => row.now > 0 && row.risk != null).sort((a, b) => b.risk - a.risk), few = all.slice(0, FEW), sum = (key) => percents(fmt(few.reduce((n, row) => n + row[key], 0), 1));
    if (!all.length) return why ? Board.card('risk', at, Board.none(codeWords(why))) : '';
    const saidOf = (row) => [[LiveToday.say('weight'), percents(fmt(row.now))], [say('risk_share'), percents(fmt(row.risk, 1))]], dot = (row, i) => ({key: 'held:' + row.ticker, lifts: Chart.lifts(row.ticker, saidOf(row)), name: row.name || row.ticker, x: row.now, y: row.risk, ...(i < FEW ? {told: row.ticker, kind: 'lead'} : {}), said: saidOf(row)});
    return Board.card('risk', {...at, value: sum('risk'), note: say('risk_few', {n: count(few.length), weight: sum('now')})}, Chart.points({label: say('risk_most'), rows: all.map(dot), x: {name: LiveToday.say('weight'), words: percents}, y: {name: say('risk_share'), words: percents}, same: say('risk_even'), lined: true, opens: say('risk_opens')}));
  }
  function pictures(v) {
    const {apart} = v, sectors = v.sectors.length ? Board.card('sectors', {name: say('apart'), lined: true, tools: Chart.sides([say('listed'), LiveToday.say('holdings')]), value: apart?.over, note: apart ? html`<span class="hint" data-tip="${say('apart_note')}" tabindex="0">${say('apart_over')}</span> \u00b7 ${say('apart_most', {over: LiveToday.sectorWord(apart.most), under: LiveToday.sectorWord(apart.least)})}` : ''}, LiveToday.besideList(v)) : '';
    const cards = [sectors, risk(v)].filter(String);
    return cards.length ? html`<div class="page-cards">${cards}</div>` : '';
  }
  function holdings(v) {
    const day = current(), {held, net} = v.counts, n = held ?? v.holdings.filter((row) => row.move !== 'exited').length;
    return html`${Board.title(say('stocks', {n: count(n)}), html`${day ? strategyOf(day) : html`<span>${LiveViews.bookTitle(Data.subject())}</span>`}${net ? html`<span>${say(net > 0 ? 'more' : 'fewer', {n: count(Math.abs(net))})}</span>` : ''}${standing()}${leftOut(v)}`)}${figures(v)}${pictures(v)}${LiveToday.positions(v)}`;
  }

  /* ---- the rebalance: how much the day turned over, what each kind of change moved, and why each company's did ---- */
  const WAYS = {opened: 'in', increased: 'in', reduced: 'out', exited: 'out'};
  /* What the owner's limits changed of the day, each in the Host's words, before the trades they changed; then what they changed of
   * the entry that is held, on its own open, which the day before could only estimate. */
  const limitRows = (key, title, rows, foot = '') => rows?.length || foot ? plainRows(title, html`${(rows || []).map((one) => formRow({title: t('workbench.page.settings_limit_' + one.limit), line: one.words, detail: one.value}))}`, {key, ic: 'measure', foot}) : '';
  const limited = (v) => html`${limitRows('limits', LiveToday.say('limits'), v.limits, v.limits_moved)}${limitRows('limits-entered', v.limits_entered?.title, v.limits_entered?.limits)}`;
  function rebalance(v) {
    const {counts, moved, rule} = v, n = LiveToday.movedOf(v), of = html`${strategyOf(v)}${v.compared ? html`<span class="num">${v.compared.session} \u2192 ${day(v.date)}</span>` : ''}${leftOut(v)}`;
    if (!v.compared) return html`${Board.title(LiveToday.say('first_day'), of)}${limited(v)}<p class="page-way">${link(t('workbench.page.strategies_holdings'), 'portfolio', 'text-btn', {list: ''})}</p>`;
    if (!n) return html`${Board.title(LiveToday.say('unchanged'), of)}${limited(v)}`;
    const kind = (move) => ({name: LiveToday.say(move), value: count(counts[move] || 0), note: html`${moved[move] ? html`<b class="${Board.toneFor(move)}">${moved[move]}</b>` : ''}${moved[move] && rule ? ' \u00b7 ' : ''}${rule ? rule[WAYS[move]] : ''}`});
    return html`${Board.title(say('changed', {n: count(n)}), of)}${Board.strip([{name: say('session_turnover'), value: moved.turnover, note: rule?.trades}, ...Object.keys(WAYS).map(kind)], LiveToday.say('changes'), true)}${v.sectors.length ? Board.card('sectors', {name: say('sectors_moved'), lined: true, tools: Chart.sides(LiveToday.SIDES()), value: moved.across, note: say('across')}, LiveToday.sectorsMoved(v)) : ''}${limited(v)}${LiveToday.changed(v)}`;
  }
  /* The page while its day is read: in its own form, grey where its words will stand. */
  const waiting = (changes) => html`<div class="page-column" aria-busy="true"><p class="sr-only" role="status">${LiveToday.say('reading')}</p>${Board.title()}${changes
    ? html`${Board.strip([say('session_turnover'), ...Object.keys(WAYS).map((move) => LiveToday.say(move))].map((name) => ({name})), LiveToday.say('changes'), true)}${Board.card('sectors', {name: say('sectors_moved'), lined: true}, Board.held())}${LiveToday.awaited('moved')}`
    : html`${Board.strip([LiveToday.say('top'), say('largest'), say('risk_day'), say('risk_market')].map((name) => ({name})), say('figures'), true)}<div class="page-cards">${[['sectors', say('apart')], ['risk', say('risk_most')]].map(([key, name]) => Board.card(key, {name, lined: true}, Board.held()))}</div>${LiveToday.awaited('held')}`}</div>`;
  /* What a day changed that no read tells: said, with the ways on; the latest day never stands in for it. */
  const untold = (v) => emptyState(say('changes_none', {date: LiveToday.dayOnly(v.date)}), html`${link(t('workbench.page.strategies_holdings'), 'portfolio', 'button primary', {list: ''})}${link(LiveToday.say('latest'), 'portfolio', 'button', {book: '', session: '', performance: '', date: '', forward_update: '', update_publication_hash: ''})}`, 'page-empty');
  /* The holdings of the day in view, or what that day changed. A day the strategy did not run says so. */
  function page() {
    queueMicrotask(ensure);
    const {error, value} = Data.today(), v = shown(), day = current(), changes = changesAsked(), named = head(dockWord('portfolio'));
    if (!v && !Data.portfolioReading() && noneRuns() && value?.date) return html`${named}${LiveToday.missed(value)}`;
    if (!v) return html`${named}${error ? LiveToday.refused() : waiting(changes)}`;
    LiveToday.follow(v, more);
    return html`${named}<div class="page-column"${reading() ? ' aria-busy="true"' : ''}>${day ? LiveToday.near(day) : ''}${!changes ? holdings(v) : day ? rebalance(day) : untold(v)}</div>`;
  }

  function compare() {
    queueMicrotask(ensure);
    return book() ? LiveViews.comparePage() : html`${head('workbench.page.compare')}${skeleton('body')}`;
  }

  /* ---- the facts panel: every other date, window and state of the day in view; a strategy's measures stand on its own page,
   * beside whether it passed ---- */
  function facts() {
    const v = ran() ? current() : null, d = dated(), risk = ran() ? d?.date_risk : null, read = book(), run = read?.forward_performance, p = run?.selected_window_metric_provenance || {}, whole = read?.rolling_performance;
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

  return {page, noneRuns, none, compare, choose, switcher, standing, facts, book};
})();

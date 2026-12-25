/* The portfolio that runs, on one day (`/api/workbench/today`), in the pieces the first page, the holdings and the
 * rebalance draw: every holding with its industry and what the review came to on it, what the day opened, increased,
 * reduced and exited and why, and a company opened. Every figure is the Host's; the pages order and draw them. */
const LiveToday = (() => {
  const S = {kind: '', level: '', sector: ''};
  const say = (key, slots) => t('workbench.page.today_' + key, slots);
  const day = (iso) => String(iso).slice(5);
  const reading = () => Data.today();
  const held = (v) => v.holdings.filter((row) => row.move !== 'exited');

  /* ---- a day in words ---- */
  function dayWords(iso) {
    const at = new Date(iso + 'T12:00:00Z'), weekday = at.toLocaleDateString(I18N.zh ? 'zh-CN' : 'en-US', {weekday: 'short', timeZone: 'UTC'});
    const [year, month, date] = [at.getUTCFullYear(), at.getUTCMonth() + 1, at.getUTCDate()];
    return I18N.zh ? [`${year} 年 `, `${month} 月 ${date} 日 ${weekday}`, ''] : [`${weekday}, `, `${at.toLocaleDateString('en-US', {month: 'short', timeZone: 'UTC'})} ${date}`, `, ${year}`];
  }
  const dayOnly = (iso) => (iso ? dayWords(String(iso).slice(0, 10))[1].replace(/ 周\S+$/, '') : ''); // the day alone, without its weekday
  const unfinished = (review) => say(review === 'COMMITTEE_OPEN' ? 'committee_open' : 'review_unfinished');
  /* One state for the date, the most useful one: a review whose evidence ran out before the entry opened has to be
   * made again; else what the day came to. */
  function verdictOf(v) {
    const passed = (what) => v.late.find((one) => one.what === what);
    return !passed('open_passed') && passed('expired') ? {words: passed('expired').words, tone: 'warn'} : v.verdict;
  }

  /* ---- which day: what the page on screen names of one, and the days before and after it ---- */
  /* A review's pages the update reviewed and that review, a committee's the update it met on, the portfolio's group what
   * their address says. Every other page names none. */
  function dayNamed() {
    const q = hashParams(), said = (key) => q.get(key) || '', none = {date: '', book: '', forward_update: ''};
    if (app.page === 'team-committee') return {...none, forward_update: said('committee')};
    if (['overview', 'strategies'].includes(app.page) || DATA_PAGES.has(app.page)) return {date: said('date'), book: said('performance') === 'forward' ? said('book') : '', forward_update: said('forward_update')};
    if (!LiveReview.pages.has(app.page)) return none;
    const report = DayReport.subject();
    let selector = null;
    try { selector = JSON.parse(q.get('review_selector') || 'null') || (LiveVerdict.shows() ? LiveVerdict.shown() : null); } catch { return none; }
    if (!selector) return none;
    const hash = selector.update_publication_hash;
    return {...none, date: hash && Data.history().find((x) => x.raw?.book?.update_publication_hash === hash && x.raw.positions_session)?.raw.positions_session || '', forward_update: selector.update_task_id || '', selector, publication: report?.publication || said('review_publication')};
  }
  /* Where a day's verdict is read: its review, whoever met on it. */
  const reviewAt = (v) => ({page: 'evidence', extra: {review_selector: JSON.stringify(v.selector), review_publication: v.reviewed?.publication || ''}});
  /* The day's report, reviewed or not: the page itself says what it still waits for. */
  const reportAt = (v) => DayReport.at(v.selector, v.reviewed?.publication || '');
  /* The review or the report asked for before a day was read waits here, and takes its place once the day has answered;
   * with no day at all, Review's own page says there is none. */
  function land(v) {
    const open = hashParams().get('open'), way = {review: reviewAt, report: reportAt}[open], none = open === 'review' && v?.status === 'NO_BOOK' && !v.date;
    if (!way || v?.status !== 'TODAY' && !none) return false;
    const to = none ? {page: 'evidence', extra: {}} : way(v);
    navigate(to.page, to.extra, {replace: true});
    return true;
  }
  /* The day in view, chosen from all it has run and one press from the day before and after; the day on screen stays
   * whole until the one asked for has come. */
  function days(v) {
    const all = v?.days || [], shown = v?.date || Data.todayAsked(), noted = v?.book_task_id ? LiveHistory.noted(v.book_task_id) : new Map();
    return shown ? Board.days('todayDate', 'today-day', (all.includes(shown) ? all : [shown, ...all]).map((d) => ({value: d, title: dayWords(d).join(''), meta: noted.get(d) || ''})), shown, shown, reading().loading, Data.todayAsked() || shown) : '';
  }
  function go(date) {
    if (!date || date === (Data.todayAsked() || reading().value?.date)) return;
    Data.beginNavigation();
    replaceHash({date, card: '', forward_update: '', performance: '', book: ''}); // a day chosen is the page's own choice, never a place to go back to
    patchMain();
  }

  /* ---- the verdict, and the report ---- */
  function verdict(v) {
    if (v?.status !== 'TODAY') return '';
    if (!v.verdict) return html`<span class="page-verdict">${unfinished(v.review)}</span>`;
    const {words, tone} = verdictOf(v), to = reviewAt(v);
    return link(html`<i class="is-${tone}" aria-hidden="true"></i>${words}`, to.page, 'page-verdict', to.extra);
  }
  function report(v) {
    if (v?.status !== 'TODAY') return '';
    const to = reportAt(v);
    return link(say('whole'), to.page, 'button', to.extra);
  }
  /* The day's other states and dates, and what the report tells its reader of the review, for the facts panel. */
  function facts(v) {
    if (v?.status !== 'TODAY') return [];
    return [{title: say('review'), body: html`${kv([[say('state'), v.verdict ? v.verdict.words : unfinished(v.review)], ...(v.reviewed ? [[say('reviewed_at'), when(v.reviewed.at)]] : [])])}${[...v.late.map((one) => one.words), ...v.notices].map((one) => html`<p class="caption">${one}</p>`)}`}];
  }

  /* ---- the day's companies in the shared table: every one held, and those it changed; one opens in the panel ---- */
  const MOVES = ['opened', 'increased', 'reduced', 'exited'];
  const keyOf = (table) => (row) => `${table}:${row.id || row.ticker}`;
  /* A sector's own word where the page has it, else as its classification spells it. */
  function sectorWord(name) {
    const key = 'workbench.sector.' + String(name || '').toLowerCase().replace(/\W+/g, '_'), word = name ? t(key) : '';
    return word === key ? name : word;
  }
  const sectorName = (x) => x.sector ? sectorWord(x.sector) : say('no_sector');
  /* The industry a reader pressed in the picture above a table, where the day still has it; the table shows its companies
   * alone, and says so beside its other choice. */
  const sectorOf = (v) => v.sectors?.some((x) => x.sector === S.sector) ? S.sector : '';
  const within = (v, rows) => { const sector = sectorOf(v); return sector ? rows.filter((row) => row.sector === sector) : rows; };
  const letGo = (v) => { const sector = sectorOf(v); return sector ? btn(html`${sectorWord(sector)}${icon('close')}`, 'today-sector', sector, 'button') : ''; };
  const company = (row) => html`${row.name || row.ticker}${row.name && row.name !== row.ticker ? html` <small>${row.ticker}</small>` : ''}`;
  const moves = (v) => v.holdings.filter((row) => MOVES.includes(row.move));
  const movedOf = (v) => MOVES.reduce((n, move) => n + (v.counts[move] || 0), 0);
  const kindWords = (v) => MOVES.filter((move) => v.counts[move]).map((move) => `${say(move)} ${count(v.counts[move])}`).join(' \u00b7 ');
  const names = () => ({key: 'company', word: say('company'), say: company, by: (row) => row.name || row.ticker});
  const industry = () => ({key: 'sector', word: say('sector'), say: (row) => sectorWord(row.sector), by: (row) => sectorWord(row.sector), least: 1});
  const change = (by) => ({key: 'change', word: say('change'), say: (row) => html`<span class="${Board.toneFor(row.move)}">${Board.points(row)}</span>`, by, width: 'number'});
  /* An industry is found by its word, as a company by its name. */
  const table = (id, label, rows, columns, order, lead) => DataTable.render(id, {label, rows, key: keyOf(id), columns: columns.filter(Boolean), open: true, order: [order], lead,
    unit: say('companies'), find: {word: say('search'), of: (row) => `${row.ticker} ${row.name} ${sectorWord(row.sector)}`}});
  /* What the review came to on a holding. */
  const levelOf = (row) => row.level ? Board.level(row.level) : '';
  function positions(v) {
    const levels = (v.reviewed_as?.levels || []).filter((x) => x.count), level = levels.some((x) => x.level === S.level) ? S.level : '';
    const lead = levels.length ? Board.choose(say('review'), 'today-level', level, [['', say('every')], ...levels.map((x) => [x.level, Board.levelWord(x.level), x.count])]) : '';
    return table('held', say('all_held'), within(v, held(v)).filter((row) => !level || row.level === level), [names(), industry(), v.rule && {key: 'ranks', word: say('ranks'), say: (row) => row.ranks, least: 1}, {key: 'weight', word: say('weight'), say: (row) => row.now, by: (row) => row.held, width: 'number'},
      v.compared && change((row) => row.points), levels.length && {key: 'review', word: say('review'), say: levelOf, by: (row) => levels.findIndex((x) => x.level === row.level), width: 'state'}], 'weight', html`${lead}${letGo(v)}`);
  }
  /* What the day changed stands by how far each went, either way, with the score that made it. */
  function changed(v) {
    const c = v.counts, kind = c[S.kind] ? S.kind : '', top = Chart.shiftTop(v.holdings);
    const lead = Board.choose(say('changes'), 'today-kind', kind, [['', say('every')], ...MOVES.filter((move) => c[move]).map((move) => [move, say(move)])]);
    return table('moved', say('changes'), within(v, moves(v)).filter((row) => !kind || row.move === kind), [names(), v.rule && {key: 'reason', word: say('reason'), say: (row) => row.reason}, industry(),
      {key: 'road', word: say('road'), face: Chart.shiftScale(top), say: (row) => Chart.shift(lined(row), top), width: 'road', least: 1}, {key: 'weight', word: say('weight'), say: Board.weights, by: (row) => row.held, width: 'figures'}, change((row) => Math.abs(row.points))], 'change', html`${lead}${letGo(v)}`);
  }
  /* ---- the short lists of the first page, each row of which opens in the panel ---- */
  /* The few the day moved the most, either way; the first to watch; the ten largest. */
  const watchKey = keyOf('watch'), FEW = {biggest: 5, risks: 4, largest: 10};
  const LISTS = {
    biggest: (v) => v.compared ? moves(v).sort((a, b) => Math.abs(b.points) - Math.abs(a.points)).slice(0, FEW.biggest) : [],
    watch: (v) => v.reviewed_as?.companies || [],
    top: (v) => [...held(v)].sort((a, b) => b.held - a.held).slice(0, FEW.largest),
  };
  const lined = (row) => ({was: row.was, held: row.held, tone: Board.toneFor(row.move)});
  const SIDES = () => [say('was'), say('now')];
  function biggest(v) {
    const rows = LISTS.biggest(v);
    return rows.length ? Chart.moves({label: say('changes'), names: SIDES(), rows: rows.map((row) => ({...lined(row), key: keyOf('biggest')(row), name: company(row), said: Board.weights(row)}))}) : '';
  }
  const watchRows = (rows) => html`<ul class="page-rows">${rows.map((x) => Board.watched(x, watchKey(x), false))}</ul>`;
  const risks = (v) => LISTS.watch(v).length ? watchRows(LISTS.watch(v).slice(0, FEW.risks)) : '';
  /* What each industry holds, and the ten largest; on the holdings' own page each industry stands beside its part of the list
   * the strategy picks from and is pressed to show its companies, and each of the ten beside its weight the day before. */
  const inSectors = (v) => v.sectors.filter((x) => x.held);
  const bySector = (v) => v.sectors?.length ? Chart.rows({label: say('by_sector'), rows: inSectors(v).map((x) => ({name: sectorName(x), part: x.held, said: x.share}))}) : '';
  const besideList = (v) => Chart.rows({label: say('by_sector'), act: 'today-sector', names: v.sectors.some((x) => x.listed) ? [say('holdings'), t('workbench.page.holdings_listed')] : null,
    rows: inSectors(v).map((x) => ({key: x.sector, name: sectorName(x), part: x.held, said: x.share, beside: x.of_list, besides: x.listed, on: x.sector && x.sector === sectorOf(v)}))});
  const largest = (v, names = null) => Chart.rows({label: say('top'), names, rows: LISTS.top(v).map((row) => ({key: keyOf('top')(row), name: company(row), part: row.held, said: row.now, beside: row.was, besides: row.before ?? say('opened')}))});
  /* The industries the day moved, the furthest gone first: what each held before and holds now. */
  const sectorsMoved = (v) => Chart.moves({label: say('by_sector'), names: SIDES(), act: 'today-sector', rows: v.sectors.filter((x) => x.share !== x.before).sort((a, b) => Math.abs(b.held - b.was) - Math.abs(a.held - a.was))
    .map((x) => ({key: x.sector, name: sectorName(x), was: x.was, held: x.held, tone: Board.toneOf(x.change), said: Board.weights({before: x.before, now: x.share}), change: x.change, on: x.sector && x.sector === sectorOf(v)}))});
  /* When a day's holdings were picked, and when they are held from. */
  const dates = (picked, entered, rest = []) => Panel.facts([{title: t('workbench.page.holdings_dates'), rows: [[t('workbench.page.holdings_picked'), picked], [t('workbench.page.holdings_entered'), entered], ...rest].filter(([, value]) => value)}]);
  /* One of the day's companies, opened: what it weighs, what the review found of it, and its dates, which the day itself
   * knows; a day without them has what `more` its page knows. */
  function opened(v, key, more = () => '') {
    if (key === 'said') return v.reviewed_as?.said ? {name: say('said'), state: verdict(v), body: html`<p>${v.reviewed_as.said}</p>`} : null;
    const id = key.slice(key.indexOf(':') + 1), row = v.holdings.find((one) => one.id === id) || v.holdings.find((one) => one.ticker === id), x = v.reviewed_as?.companies.find((one) => one.tickers.includes(row ? row.ticker : id));
    if (!row && !x) return null;
    const ranked = held(v), rank = ranked.indexOf(row) + 1;
    return {
      name: company(row || x), state: row ? levelOf(row) : '',
      measures: [[say('weight'), row ? Board.weights(row) : x.share], row && v.compared && [say('change'), Board.points(row), Board.toneFor(row.move)], rank && [say('rank'), `${count(rank)} / ${count(ranked.length)}`], row?.sector && [say('sector'), sectorWord(row.sector)], row?.ranks && [say('ranks'), row.ranks], row?.reason && [say('reason'), row.reason]].filter(Boolean),
      body: html`${row?.unpriced ? html`<p>${row.unpriced}</p>` : ''}${x ? Panel.section(t('workbench.page.review_risk'), html`<div class="page-opened">${x.line ? html`<p>${x.line}</p>` : ''}${Board.reason(x)}</div>`) : ''}${row ? v.picked ? dates(v.picked, v.date) : more(row) : ''}`,
    };
  }

  /* What a page's panel follows: the tables of the day, the short list what is open stands in, and what else (`own`) the page
   * opens. */
  function follow(v, more, own = {}) {
    const from = Board.opened().split(':')[0];
    return Panel.follow({tables: ['held', 'moved'], list: v && LISTS[from] ? LISTS[from](v).map(keyOf(from)) : [], read: (key) => own[key] ? own[key]() : v && opened(v, key, more || undefined)});
  }
  /* ---- the states a page of the day may be in ---- */
  /* A day the strategy did not run, and the way to the latest. */
  const missed = (v) => emptyState(say('no_book', {date: dayOnly(v.date)}), link(say('latest'), app.page, 'button primary', {date: ''}), 'page-empty');
  const refused = (error) => notRead(say('not_read'), error, '', btn(t('Try again'), 'today-again'));
  /* A later day still under review, or an older one in view. */
  function near(v) {
    const other = (words, date) => btn(words, 'today-day', date, 'text-btn');
    const words = v.newer ? other(say('newer', {date: dayOnly(v.newer.date)}), v.newer.date) : v.latest === false ? link(say('older'), 'overview', 'text-btn', {date: '', forward_update: '', performance: '', book: ''}) : '';
    return words ? html`<p class="page-way">${words}</p>` : '';
  }
  const set = (name) => (value) => { S[name] = value; patchMain(); };
  return {movedOf, kindWords, positions, changed, biggest, risks, bySector, besideList, largest, sectorsMoved, company, dates, follow, opened, near, missed, dayWords, dayOnly, days, go, reviewAt, reportAt, verdict, verdictOf, report, unfinished, dayNamed, land, facts, kind: set('kind'), level: set('level'), sector: (name) => { S.sector = S.sector === name ? '' : name; patchMain(); }, say, refused};
})();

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
  const wholeDay = (iso) => { const [year, day, after] = dayWords(String(iso).slice(0, 10)); return I18N.zh ? `${year}${day.replace(/ 周\S+$/, '')}` : day + after; }; // with its year
  /* What a day still waits for: a review nobody has begun is only pending. */
  const unfinished = (v) => say(v.review === 'COMMITTEE_OPEN' ? 'committee_open' : v.review_begun === false ? 'review_pending' : 'review_unfinished');
  /* One state for the date, the most useful one: what the day came to. A review stands for its day however many hours pass;
   * the Host says `expired` only of one made on evidence that had run out already, which has to be made again before the open. */
  function verdictOf(v) {
    const passed = (what) => v.late.find((one) => one.what === what);
    return !passed('open_passed') && passed('expired') ? {words: passed('expired').words, tone: 'warn'} : v.verdict;
  }

  /* Whose day an address names: a saved book's, or a strategy file's, which has none and is asked for by its own ID. */
  const whose = ({book, file}) => file ? {strategy: book, book: '', performance: ''} : {strategy: '', book: book || '', performance: 'forward'};
  /* ---- which day: what the page on screen names of one, and the days before and after it ---- */
  /* A review's pages the update reviewed and that review, a committee's the update it met on, the portfolio's group what
   * their address says. Every other page names none. */
  function dayNamed() {
    const q = hashParams(), said = (key) => q.get(key) || '', none = {date: '', book: '', strategy: '', forward_update: '', update_publication_hash: ''};
    if (app.page === 'team-committee') return {...none, forward_update: said('committee')};
    if (['overview', 'strategies', ...TOOL_PAGES.map((x) => x.id)].includes(app.page) || DATA_PAGES.has(app.page)) return {date: said('date'), book: said('performance') === 'forward' ? said('book') : '', strategy: app.page === 'strategies' ? '' : said('strategy'), forward_update: said('forward_update'), update_publication_hash: said('update_publication_hash')};
    if (!LiveReview.pages.has(app.page)) return none;
    const report = DayReport.subject();
    let selector = null;
    try { selector = JSON.parse(q.get('review_selector') || 'null') || (LiveVerdict.shows() ? LiveVerdict.shown() : null); } catch { return none; }
    if (!selector) return none;
    const hash = selector.update_publication_hash;
    return {...none, date: hash && Data.history().find((x) => x.raw?.book?.update_publication_hash === hash && x.raw.positions_session)?.raw.positions_session || '', forward_update: selector.update_task_id || '', update_publication_hash: hash || '', selector, publication: report?.publication || said('review_publication')};
  }
  /* Where a day's verdict is read: its review, whoever met on it. */
  const reviewAt = (v) => ({page: 'evidence', extra: {review_selector: JSON.stringify(v.selector), review_publication: v.reviewed?.publication || ''}});
  /* The day's report, reviewed or not: the page itself says what it still waits for. */
  const reportAt = (v) => DayReport.at(v.selector, v.reviewed?.publication || '');
  /* The review or the report asked for before a day was read waits here, and takes its place once the day has answered;
   * with no day at all, Review's own page says there is none. */
  function land(v) {
    const open = hashParams().get('open'), way = {review: reviewAt, report: reportAt}[open], none = open === 'review' && v?.status === 'NO_BOOK' && !v.date;
    if (open === 'map') { replaceHash({open: ''}); Inspect.researchMap(); } // the old map, by its address alone
    if (!way || v?.status !== 'TODAY' && !none) return false;
    const to = none ? {page: 'evidence', extra: {}} : way(v);
    navigate(to.page, to.extra, {replace: true});
    return true;
  }
  /* The day in view, chosen from all it has run and one press from the day before and after; the day on screen stays
   * whole until the one asked for has come. */
  const damageWord = (record) => say(record.review ? 'review_unread' : 'update_unread');
  function days(v) {
    const all = v?.days || [], shown = v?.date || Data.todayAsked() || all[0], noted = v?.book_task_id ? LiveHistory.noted(v.book_task_id) : new Map();
    const damaged = new Map((v?.damage || []).flatMap((record) => record.dates.map((date) => [date, damageWord(record)])));
    if (!shown && reading().loading) return Board.days('todayDate', 'today-day', [], '', Board.bar(), true);
    return shown ? Board.days('todayDate', 'today-day', (all.includes(shown) ? all : [shown, ...all].sort().reverse()).map((d) => ({value: d, title: dayWords(d).join(''), meta: damaged.get(d) || noted.get(d) || ''})), shown, shown, reading().loading, Data.todayAsked() || shown) : '';
  }
  function dayOwner(value) {
    const {book, strategy} = dayNamed(), named = strategy || book;
    if (named) return whose({book: named, file: Boolean(strategy)});
    return value?.book_task_id ? whose({book: value.book_task_id, file: value.file}) : {};
  }
  function go(date) {
    const value = reading().value;
    if (!date || date === (Data.todayAsked() || value?.date)) return;
    Data.beginNavigation();
    replaceHash({...dayOwner(value), date, card: '', forward_update: '', update_publication_hash: ''}); // a day chosen is the page's own choice
    patchMain();
  }

  /* ---- the verdict, and the report ---- */
  function verdict(v) {
    if (v?.status !== 'TODAY') return '';
    if (!v.verdict) return html`<span class="page-verdict">${unfinished(v)}</span>`;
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
    return [{title: say('review'), body: html`${kv([[say('state'), v.verdict ? v.verdict.words : unfinished(v)], ...(v.reviewed ? [[say('reviewed_at'), aged(v.reviewed.at)]] : [])])}${[...v.late.map((one) => one.words), ...(v.read_to ? [v.read_to] : []), ...v.notices].map((one) => html`<p class="caption">${one}</p>`)}`}];
  }

  /* ---- the day's companies in the shared table: every one held, and those it changed; one opens in the panel ---- */
  const MOVES = ['opened', 'increased', 'reduced', 'exited'];
  const keyOf = (table) => (row) => `${table}:${row.id || row.ticker}`;
  /* A sector's own word where the page has it, else as its classification spells it; and the same on its chip. */
  const keyed = (name) => String(name || '').toLowerCase().replace(/\W+/g, '_');
  function sectorWord(name) {
    const key = 'workbench.sector.' + keyed(name), word = name ? t(key) : '';
    return word === key ? name : word;
  }
  const sectorKind = (name) => Array.isArray(Board.KINDS.sector[keyed(name)]) ? Board.kind('sector', keyed(name)) : sectorWord(name);
  const sectorName = (x) => x.sector ? sectorWord(x.sector) : say('no_sector');
  /* The industry a reader pressed in the picture above a table, where the day still has it; the table shows its companies
   * alone, and says so beside its other choice. */
  const sectorOf = (v) => v.sectors?.some((x) => x.sector === S.sector) ? S.sector : '';
  const within = (v, rows) => { const sector = sectorOf(v); return sector ? rows.filter((row) => row.sector === sector) : rows; };
  const letGo = (v) => { const sector = sectorOf(v); return sector ? btn(html`${sectorWord(sector)}${icon('close')}`, 'today-sector', sector, 'button') : ''; };
  const company = (row) => html`${row.name || row.ticker}${row.name && row.name !== row.ticker ? html` <small>${row.ticker}</small>` : ''}`;
  const moves = (v) => v.holdings.filter((row) => MOVES.includes(row.move));
  /* What the entry before was to buy and could not: a row of its own kind beside the day's changes, held on neither day. */
  const putOff = (v) => (v.put_off || []).map((row) => ({...row, move: 'put_off', before: row.planned, now: '\u2013', held: 0, points: 0}));
  const movedOf = (v) => MOVES.reduce((n, move) => n + (v.counts[move] || 0), 0);
  const kindWords = (v) => [...MOVES, 'put_off'].filter((move) => v.counts[move]).map((move) => `${say(move)} ${count(v.counts[move])}`).join(' \u00b7 ');
  /* In a table the tickers stand under one another, after names of any length. */
  const names = (width) => ({key: 'company', word: say('company'), say: (row) => row.name && row.name !== row.ticker ? html`<span class="table-coded"><span data-tip="@overflow">${row.name}</span><small>${row.ticker}</small></span>` : row.ticker, by: (row) => row.name || row.ticker, width});
  const industry = (face = sectorKind, least = 1) => ({key: 'sector', word: say('sector'), say: (row) => face(row.sector), by: (row) => sectorWord(row.sector), least});
  const change = (by) => ({key: 'change', word: say('change'), say: (row) => html`<span class="${Board.toneFor(row.move)}">${row.move === 'put_off' ? '\u2013' : Board.points(row)}</span>`, by, width: 'number'});
  /* An industry is found by its word, as a company by its name. */
  const table = (id, label, rows, columns, order, lead, v = null) => DataTable.render(id, {label, rows, key: keyOf(id), columns: columns.filter(Boolean), open: true, order: [order], lead, ...(v?.book_task_id ? {peek: (row) => LiveCompany.rowCard(v, row)} : {}),
    unit: say('companies'), find: {word: say('search'), of: (row) => `${row.ticker} ${row.name} ${sectorWord(row.sector)}`}});
  /* What the review came to on a holding. */
  const levelOf = (row) => row.level ? Board.level(row.level, row.heavy) : '';
  function positions(v) {
    const levels = (v.reviewed_as?.levels || []).filter((x) => x.count), level = levels.some((x) => x.level === S.level) ? S.level : '';
    const lead = levels.length ? Board.choose(say('review'), 'today-level', level, [['', say('every')], ...levels.map((x) => [x.level, Board.levelWord(x.level), x.count])]) : '';
    return table('held', say('all_held'), within(v, held(v)).filter((row) => !level || row.level === level), [names('quarter'), {...industry(), width: 'quarter'}, v.rule && {key: 'ranks', word: say('ranks'), say: (row) => row.ranks, least: 2}, {key: 'weight', word: say('weight'), say: (row) => row.now, by: (row) => row.held, width: 'number'},
      v.compared && change((row) => row.points), levels.length && {key: 'review', word: say('review'), say: levelOf, by: (row) => levels.findIndex((x) => x.level === row.level), width: 'state'}], 'weight', html`${lead}${letGo(v)}`, v);
  }
  /* What the day changed stands by how far each went, either way, with the score that made it. */
  function changed(v) {
    const c = v.counts, kind = c[S.kind] ? S.kind : '', top = Chart.shiftTop(v.holdings);
    const lead = Board.choose(say('changes'), 'today-kind', kind, [['', say('every')], ...[...MOVES, 'put_off'].filter((move) => c[move]).map((move) => [move, say(move)])]);
    return table('moved', say('changes'), within(v, [...moves(v), ...putOff(v)]).filter((row) => !kind || row.move === kind), [names('fifth'), {key: 'move', word: say('move'), say: (row) => Board.kind('move', row.move), width: 'move'}, v.rule && {key: 'reason', word: say('reason'), say: (row) => row.reason, least: 'under', width: 'after-move'}, {...industry(sectorWord, 2), width: 'fifth'},
      {key: 'road', word: say('road'), face: Chart.shiftScale(top), say: (row) => row.move === 'put_off' ? '' : Chart.shift(lined(row), top), width: 'road', least: 1}, {key: 'weight', word: say('weight'), say: Board.weights, by: (row) => row.held, width: 'figures'}, change((row) => Math.abs(row.points))], 'change', html`${lead}${letGo(v)}`, v);
  }
  /* ---- the short lists of the first page, each row of which opens in the panel ---- */
  /* The few the day moved the most, either way; the first to watch. */
  const watchKey = keyOf('watch'), FEW = {biggest: 5, risks: 3};
  const LISTS = {
    biggest: (v) => v.compared ? moves(v).sort((a, b) => Math.abs(b.points) - Math.abs(a.points)).slice(0, FEW.biggest) : [],
    watch: (v) => v.reviewed_as?.companies || [],
  };
  const lined = (row) => ({was: row.was, held: row.held, tone: Board.toneFor(row.move)});
  const SIDES = () => [say('was'), say('now')];
  function biggest(v) {
    const rows = LISTS.biggest(v);
    return rows.length ? Chart.pairs({label: say('changes'), names: SIDES(), rows: rows.map((row) => ({key: keyOf('biggest')(row), name: company(row), was: row.was, now: row.held, tone: Board.toneFor(row.move), said: Board.points(row), tip: Board.weighed(row)}))}) : '';
  }
  const watchRows = (rows) => html`<ul class="page-rows">${rows.map((x) => Board.watched(x, watchKey(x), false))}</ul>`;
  const risks = (v) => LISTS.watch(v).length ? watchRows(LISTS.watch(v).slice(0, FEW.risks)) : '';
  /* What each industry holds: it stands as far as it is from its part of
   * the list the strategy picks from, the furthest over first and the two the card names in colour, and is pressed to show its
   * companies. */
  const besideList = (v) => Chart.pairs({label: say('by_sector'), act: 'today-sector',
    rows: v.sectors.filter((x) => x.held || (x.sector && x.of_list)).sort((a, b) => !a.sector - !b.sector || b.gap - a.gap).map((x) => ({key: x.held ? x.sector : '', name: sectorName(x), now: x.held, was: x.of_list, tone: x.sector && [v.apart?.most, v.apart?.least].includes(x.sector) ? 'one' : '', said: Board.percent(x.over), tip: `${t('workbench.page.holdings_listed')} ${x.listed} \u00b7 ${say('holdings')} ${x.share}`, on: x.sector && x.sector === sectorOf(v)}))});
  /* The industries the day moved, the furthest gone first: what each held before and holds now. */
  const sectorsMoved = (v) => Chart.pairs({label: say('by_sector'), act: 'today-sector', rows: v.sectors.filter((x) => x.share !== x.before).sort((a, b) => Math.abs(b.held - b.was) - Math.abs(a.held - a.was))
    .map((x) => ({key: x.sector, name: sectorName(x), was: x.was, now: x.held, tone: Board.toneOf(x.change), said: Board.percent(x.change), tip: `${x.before} \u2192 ${x.share}`, on: x.sector && x.sector === sectorOf(v)}))});
  /* When a day's holdings were picked, and when they are held from. */
  const dates = (picked, entered) => [[t('workbench.page.holdings_picked'), picked], [t('workbench.page.holdings_entered'), entered]];
  /* One of the day's companies, opened (`LiveCompany`): one it holds or let go, or one its review names; a day without its own dates
   * has those its page knows (`more`). */
  function opened(v, key, more = () => []) {
    if (key === 'said') return v.reviewed_as?.said ? {name: say('said'), state: verdict(v), body: html`<p>${v.reviewed_as.said}</p>`} : null;
    const id = key.slice(key.indexOf(':') + 1), row = v.holdings.find((one) => one.id === id) || v.holdings.find((one) => one.ticker === id), risk = v.reviewed_as?.companies.find((one) => one.tickers.includes(row ? row.ticker : id)), ranked = held(v), rank = ranked.indexOf(row) + 1;
    const off = !row && putOff(v).find((one) => one.ticker === id);
    return row || risk || off ? LiveCompany.opened(v, row?.id || id, {name: company(row || risk || off), ticker: row?.ticker || id, row, risk, share: risk?.share, state: row ? levelOf(row) : off ? html`${Board.kind('move', 'put_off')} ${say('put_off_open', {day: off.since.slice(5), share: off.planned})}` : '', dates: v.picked ? dates(v.picked, v.date) : row ? more(row) : [], rank: rank ? `${count(rank)} / ${count(ranked.length)}` : ''}) : null;
  }

  /* What a page's panel follows: the tables of the day, the short list what is open stands in, and what else (`own`) the page
   * opens. */
  function follow(v, more, own = {}) {
    const from = Board.opened().split(':')[0];
    return Panel.follow({tables: ['held', 'moved'], list: v && LISTS[from] ? LISTS[from](v).map(keyOf(from)) : [], read: (key) => own[key] ? own[key]() : v && opened(v, key, more || undefined)});
  }
  /* What was done with the companies a data fault kept from being judged on the day, as the read of its companies says it: one
   * held yesterday or planned for today may be in no list, and this says why. */
  const leftOut = (rows) => rows?.length ? html`<span class="hint day-left" data-tip="${rows.map((x) => x.words).join(I18N.zh ? '' : ' ')}" tabindex="0">${say('left_out', {n: count(rows.reduce((n, x) => n + x.tickers.length, 0))})}</span>` : '';
  /* ---- the states a page of the day may be in ---- */
  /* A day with no positions says why, as the Host tells it: of an update that stopped, the reason and the work that holds it; of
   * a day that only waits for one, what to say to the agent. The latest day is a press away. */
  const ways = (v, first, then) => html`${v.work ? link(say('work'), 'requests', first, {card: v.work}) : ''}${link(say('latest'), app.page, v.work ? then : first, {date: '', forward_update: '', update_publication_hash: ''})}`;
  const reason = (v) => v.why ? html`<p class="day-why">${Board.state('stopped', v.why.replace(/[.\u3002]\s*$/, ''))}</p>` : '';
  const missed = (v) => emptyState(v.said, ways(v, 'button primary', 'button'), 'page-empty', '', {why: reason(v), ask: v.ask});
  const refused = () => Board.unread(say('not_read'), 'today-again');
  /* The same in the day's place on a page that holds more than the day: a day not read (`failed`), or one with no positions. */
  const instead = (v, failed) => failed ? Board.card('day', {name: say('not_read'), tools: btn(t('Try again'), 'today-again', '', 'text-btn')})
    : Board.card('day', {name: v.said, tools: ways(v, 'text-btn', 'text-btn')}, html`${reason(v)}${v.ask ? toAsk(v.ask) : ''}`);
  /* A table of the day whose rows are on their way. */
  const awaited = (id) => table(id, say(id === 'held' ? 'all_held' : 'changes'), null, [names(), industry(), {key: 'weight', word: say('weight'), say: () => '', width: 'number'}, change(null)], id === 'held' ? 'weight' : 'change');
  /* A later day still under review, or an older one in view; a strategy's own last day is no older one, whatever
   * another strategy delivered since. */
  function near(v) {
    const last = v.running && !v.earlier_update && v.days?.[0] === v.date;
    const other = (words, date) => btn(words, 'today-day', date, 'text-btn');
    const words = v.newer ? other(say((v.newer.review_begun === false ? 'newer_pending' : 'newer') + (v.newer.strategy ? '_of' : ''), {date: dayOnly(v.newer.date), strategy: v.newer.strategy}), v.newer.date) : v.latest === false && !last ? link(say('older'), 'overview', 'text-btn', {...dayOwner(v), date: '', forward_update: '', update_publication_hash: ''}) : '';
    return words ? html`<p class="page-way">${words}</p>` : '';
  }
  const set = (name) => (value) => { S[name] = value; patchMain(); };
  return {whose, names, movedOf, kindWords, positions, changed, biggest, risks, besideList, sectorsMoved, SIDES, sectorWord, sectorKind, company, dates, follow, opened, near, missed, leftOut, instead, awaited, dayWords, dayOnly, wholeDay, days, damageWord, go, reviewAt, reportAt, verdict, verdictOf, report, unfinished, dayNamed, land, facts, kind: set('kind'), level: set('level'), sector: (name) => { S.sector = S.sector === name ? '' : name; patchMain(); }, say, refused};
})();

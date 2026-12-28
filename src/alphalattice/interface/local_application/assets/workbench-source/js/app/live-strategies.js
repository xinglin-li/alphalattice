/* One strategy: what it does in a sentence, its figures beside the index's own, its line over its backtest or since it began
 * to run, and what each year, month and, for the one that runs, day came to; over it those at work (`LiveWatch`). From the Host's values
 * (`/api/workbench/strategies`, the day's and Record's); another strategy is chosen beside its name. */
const LiveStrategies = (() => {
  const S = {key: '', value: null, error: null, again: 0, span: '', by: ''};
  const say = (key, slots) => t('workbench.page.strategies_' + key, slots);
  const shows = () => app.page === 'strategies', stands = () => shows() || ['overview', 'alpha-compare'].includes(app.page); // the first page leads with one, and a few stand beside one another
  const RAN = 'ran', BESIDE = 3, ROOM = 400, FIGURES = 5; // the span since it began, how many strategies stand beside one another and in how many px of words, and how many figures one opens on

  /* ---- the read: again when a Task ends, since a finished book or study is a strategy here, and when one is put to work or stopped ---- */
  function read() {
    if (Data.workspaceStatus !== 'ready') return;
    const language = I18N.zh ? 'zh' : 'en', key = JSON.stringify([language, S.again, Settings.told(S, S.value?.strategies.filter((x) => x.forward).map((x) => x.runs_as)), Data.tasks().filter((x) => x.lifecycle === 'SUCCEEDED').map((x) => x.task_id)]);
    if (S.key === key) return;
    const reading = S.reading = {};
    Object.assign(S, {key, error: null, value: S.language === language ? S.value : null, language});
    void Data.read('/api/workbench/strategies?' + new URLSearchParams({language})).then((v) => { if (S.reading === reading) S.value = v; })
      .catch((error) => { if (S.reading === reading) { if (error.name === 'AbortError') S.key = ''; else S.error = error; } })
      .finally(() => { if (S.reading === reading && stands()) patchMain(); });
  }

  /* ---- the strategy in view ---- */
  const chosen = (all) => all.find((x) => x.key === hashParams().get('strategy')) || all.find((x) => x.forward) || all[0];
  /* Its key, for what the page says of itself: an address that names none shows one all the same. */
  const standing = () => { const all = S.value?.strategies || []; return LiveWatch.sole(all) || (all.length ? chosen(all).key : ''); };
  /* The day this strategy runs on, where it is the one that runs. */
  function running(x) {
    const v = x.forward ? Data.today().value : null;
    return v?.status === 'TODAY' && v.book_task_id === x.key ? v : null;
  }
  /* What a course is marked with: its highest day, unless it ends there, and, of the `whole` alone since a part of it starts both
   * from nothing again, the month from which it has stood ahead of the index where it once was behind. */
  function marked(line, whole) {
    const top = line.reduce((best, x, i) => x.ours > line[best].ours ? i : best, 0), ahead = line.every((x) => Number.isFinite(x.index)) ? line.findLastIndex((x) => x.ours < x.index) + 1 : 0; // between two month ends nobody knows
    return {calls: top && top < line.length - 1 ? [{at: top, of: 1, name: signedShare(line[top].ours)}] : [], since: whole && ahead && ahead < line.length ? {at: ahead, name: say('since_month', {month: line[ahead].date.slice(0, 7)})} : null};
  }
  /* Its line beside the index over one of its spans, and the spans to choose from. Under the line stand how it was judged and
   * the days it is of, unless they are the whole and the page has said it (`said`); the days it ran are no backtest, and one with
   * an update leads to what it held. `under` is what stands in a lower field of the same days. */
  function drawn(x, v, {under = '', said = false, ended = true, tall = false} = {}) {
    const ran = v?.result?.line || [], spans = [...x.spans, ...(ran.length > 1 ? [{name: say('since'), line: ran, key: RAN}] : [])];
    if (!spans.length) return null;
    const keyOf = (span) => span.key || span.name, shown = spans.find((span) => keyOf(span) === S.span) || x.spans.at(-1) || spans[0], {line} = shown, names = [x.name, shown.key === RAN ? S.value.names[1] : x.against];
    const ways = new Map(shown.key === RAN ? (LiveHistory.ran(x.key) || []).map((one) => [one.day, one.way]) : []), go = (i) => { const [page, extra] = ways.get(line[i].date) || []; return page && {word: say('that_day'), page, extra: {...extra, list: ''}}; };
    return {led: Chart.led(line), names, ends: line.at(-1), lengths: spans.length > 1 ? Board.choose(say('span'), 'strategy-span', keyOf(shown), spans.map((span) => [keyOf(span), span.name])) : '',
      picture: Chart.lines(`${x.key}:${keyOf(shown)}:${under}`, {line, names, ended, tall, ...marked(line, shown.key === RAN || shown === x.spans.at(-1)), under, go, label: x.name, monthly: S.value.grain === 'month', beside: said && shown === x.spans.at(-1) ? '' : html`<span class="plot-beside">${Board.judged({...x.judged, from: line[0].date, to: line.at(-1).date})}${shown.key === RAN ? '' : html`<span>${x.basis.join(' \u00b7 ')}</span>`}</span>`})};
  }
  /* Its course beside the index, with how far it stood below its own peak: what each came to over the span stands at the head, so its
   * line ends on its name alone; with no card beside it, it is the picture the page is of. */
  function course(x, v, lined = true) {
    const one = drawn(x, v, {under: 'fall', said: true, ended: 'name', tall: lined});
    return one ? Board.card('line', {name: say('returns'), lined, value: one.led, note: [say('ahead'), ...[one.ends.ours, one.ends.index].map((part, i) => `${one.names[i]} ${signedShare(part)}`)].join(' \u00b7 '), tools: one.lengths}, one.picture) : '';
  }
  /* Cards that share a row where both have room; one alone has the whole of it. */
  const row = (...cards) => { const there = cards.filter((one) => !isBlank(one)); return there.length ? html`<div class="page-cards is-halves">${there}</div>` : ''; };
  /* Its course, and from its twentieth day in use how it has gone since at the left of it, the two pictures at one height. */
  function led(x, v) { const since = LiveWatch.card(x, eachDay(x, v)), whole = course(x, v, isBlank(since)); return isBlank(since) ? whole : html`<div class="page-cards is-led">${since}${whole}</div>`; }
  /* How steadily it was ahead: what each month came to above the index, and what the year up to each day did. */
  function steady(x) {
    const index = x.against;
    const months = x.monthly && Chart.bars('months:' + x.key, {label: say('monthly'), parts: true, rows: [...x.periods.month].reverse().map((row) => ({name: row.key, value: row.amounts.excess, kind: row.amounts.excess < 0 ? 'loss' : 'gain', said: [[say('excess'), row.excess], [x.name, row.ours], [index, row.index]]}))});
    const rolling = x.rolling && Chart.lines('rolling:' + x.key, {label: say('rolling'), draws: 'level', words: Chart.parts, days: x.rolling.days, lines: [{kind: 'ours', name: say('excess'), values: x.rolling.values}]});
    return row(months && Board.card('months', {name: say('monthly'), value: x.monthly.value, note: x.monthly.note}, months), rolling && Board.card('rolling', {name: say('rolling'), value: x.rolling.value, note: x.rolling.note}, rolling));
  }
  /* What each year, month and day it ran came to, one of the three at a press: a day opens on what it changed. */
  const MOVES = ['opened', 'increased', 'reduced', 'exited'], TONES = {good: 'passed', warn: 'watch', bad: 'failed'};
  const moved = (key, word, of) => ({key, word, say: (row) => { const {[key]: said} = of(row); return said ? html`<span class="${key === 'excess' ? Board.toneOf(said) : ''}">${said}</span>` : ''; }, by: (row) => row.amounts?.[key], width: 'number'});
  const sides = (against, of = (row) => row) => [moved('ours', LiveToday.say('ours'), of), moved('index', against, of), moved('excess', say('excess'), of)];
  const span = ({key, from, to}) => key.length > 4 ? key : html`${key} <small>${from.slice(5)} \u2013 ${to.slice(5)}</small>`;
  /* `settled`: what each day that ended came to, one held before the first update among them. */
  function dayColumns(settled) {
    const own = new Map(settled.map((one) => [one.date, one])), of = (row) => own.get(row.day) || {ours: row.net == null ? row.counts ? say('unsettled') : '' : signed(100 * row.net, 'ratio', 1).replace(/%?$/, '%')};
    const kind = (move) => ({key: move, word: LiveToday.say(move), width: 'count', least: 1, by: (row) => row.counts?.[move], say: (row) => row.counts?.before == null ? '' : count(row.counts[move] || 0)});
    return [{key: 'when', word: t('workbench.page.history_day'), say: (row) => row.day, by: (row) => row.day}, ...sides(S.value.names[1], of).map((x) => ({...x, by: undefined, least: x.key === 'index' ? 1 : undefined})), ...MOVES.map(kind),
      {key: 'review', word: LiveToday.say('review'), width: 'state', say: (row) => row.verdict ? Board.state(TONES[row.verdict.tone], t('report.' + row.verdict.word, row.verdict.slots)) : row.waits ? LiveToday.unfinished({review: row.waits}) : ''}];
  }
  /* The days it has run, the newest first: undefined while they are read. */
  const settled = (x, v) => x.forward && v?.result?.days || [];
  function daysOf(x, v) {
    const ran = x.forward ? LiveHistory.ran(x.key) : [];
    return ran && [...ran, ...settled(x, v).filter(({date}) => !ran.some((row) => row.day === date)).map(({date}) => ({day: date}))].sort((a, b) => b.day.localeCompare(a.day));
  }
  const byDay = (x, v) => { const days = x.forward ? daysOf(x, v) : []; return !days || days.length > 0; }; // not read yet, or not to be read, it is told there
  const eachDay = (x, v) => byDay(x, v) ? btn(say('each_day'), 'strategy-days', '', 'text-btn') : '';
  function periods(x, v) {
    const own = settled(x, v), days = daysOf(x, v), kinds = [...['year', 'month'].filter((kind) => x.periods[kind].length), ...(byDay(x, v) ? ['day'] : [])];
    if (!kinds.length) return '';
    const kind = kinds.includes(S.by) ? S.by : kinds[0], tools = Board.choose(say('by'), 'strategy-by', kind, kinds.map((one) => [one, say('by_' + one)])), label = say('by_' + kind), card = (table) => Board.card('periods', {name: t('workbench.page.holdings_performance'), ic: 'calendar', tools}, table);
    if (kind === 'day') return card(DataTable.render('day', {label, rows: days === undefined ? null : days || [], key: (row) => row.update || row.day, plain: true, columns: dayColumns(own), open: (row) => row.way && {page: row.way[0], extra: row.way[1]}, empty: days ? '' : LiveHistory.failed()}));
    return card(DataTable.render(kind, {label, rows: x.periods[kind], key: (row) => row.key, plain: true, columns: [{key: 'when', word: say('when'), say: span, by: (row) => row.key}, ...sides(x.against), moved('fall', t('workbench.board.fall'), (row) => row)]}));
  }
  /* ---- what it holds now, and the last days its book changed ---- */
  /* Of the one that runs on its latest day, of any other on the last day of its backtest. A day it ran opens as that day; one of its
   * backtest opens nothing, since no page tells what it changed. A strategy file has only days it ran, and is asked for them by its
   * own ID: one that stopped or is stopping shows the last of them. */
  const TEN = 10, bookOf = (x, v) => v ? LiveCompany.cards(v) : LiveCompany.book(x.key), heldIn = (value) => (value?.rows || []).filter((row) => row.now > 0).sort((a, b) => b.now - a.now);
  const NO_DAY = {book: '', strategy: '', performance: '', session: '', date: '', forward_update: ''};
  const dayOf = (x, v, one) => (v ? v.days.includes(one.date) : x.file) ? {page: 'portfolio', extra: {...NO_DAY, ...LiveToday.whose({book: x.key, file: x.file}), date: one.date, list: 'changes'}} : null;
  function recent(x, v, value) {
    if (!value) return Board.card('recent', {name: say('recent'), ic: 'swap'}, Board.held());
    if (!value.moves?.length) return '';
    const kinds = MOVES.map((move) => ({key: move, word: LiveToday.say(move), say: (one) => count(one[move] || 0), width: 'count'}));
    return Board.card('recent', {name: say('recent'), ic: 'swap'}, DataTable.render('recent', {label: say('recent'), rows: value.moves, key: (one) => one.date, plain: true, open: (one) => dayOf(x, v, one),
      columns: [{key: 'when', word: t('workbench.page.history_day'), width: 'date', say: (one) => one.date}, ...kinds, {key: 'turnover', word: t('workbench.page.holdings_session_turnover'), say: (one) => one.turnover, width: 'number'}]}));
  }
  const share = (row) => fmt(row.now, 2) + '%';
  function holds(x, value) {
    if (!value) return Board.card('holds', {name: say('holds'), ic: 'pie'}, Board.held(true));
    const rows = heldIn(value);
    return rows.length ? Board.card('holds', {name: say('holds'), ic: 'pie', tools: holdings(x, say('holds_all', {n: count(rows.length)}))}, DataTable.render('holds', {label: say('holds'), rows: rows.slice(0, TEN), key: (row) => 'held:' + row.ticker, plain: true, open: true,
      peek: (row) => LiveCompany.small(row, {name: LiveToday.company(row), sector: row.sector, weight: html`${row.before > 0 ? html`<span class="still">${fmt(row.before, 2)} \u2192</span> ` : ''}${share(row)}`, days: value.days.length}), columns: [
      LiveToday.names(), {key: 'sector', word: LiveToday.say('sector'), say: (row) => LiveToday.sectorKind(row.sector)}, {key: 'days', word: say('days', {n: count(value.days.length)}), say: LiveCompany.lately, width: 'number'}, {key: 'weight', word: LiveToday.say('weight'), say: share, width: 'count'}]})) : '';
  }
  /* A company it holds, opened on the day the book is of. */
  function opened(x, v, value, key) {
    const row = heldIn(value).find((one) => 'held:' + one.ticker === key);
    return !row ? null : v ? LiveToday.opened(v, key) : LiveCompany.opened({date: value.date, book_task_id: x.key}, row.id, {name: LiveToday.company(row), ticker: row.ticker, row: {...row, now: share(row)}});
  }
  /* What it is, beside what it did: its rule with what trading takes, of a file what stands beside its verdict, and the days it was
   * measured on. */
  const about = (x) => [{title: say('rule'), rows: x.built.map((one) => [one.name, one.value])}, LiveWatch.facts(x), Researches.robust(x), {title: say('about'), rows: [[say('measured'), x.judged.from && t('workbench.page.judged_span', {from: x.judged.from, to: x.judged.to})], ...x.read.map((one) => [one.name, one.value]), [t('workbench.page.record_id'), hashCell(x.key, Infinity)]].filter(([, value]) => value)}];
  /* What it holds: the one that runs on its latest day, any other on the last day of its backtest. */
  const holdings = (x, word = say('holdings')) => link(word, 'portfolio', 'text-btn', {...NO_DAY, ...(x.file ? {strategy: x.key} : {book: x.forward ? '' : x.key}), list: ''});
  /* Every strategy in one table once there are two: how each was judged, over which months, and what it came to. A press on
   * one makes the page its own; two or more ticked open beside one another. */
  const byMonth = (judged) => ({...judged, from: judged.from.slice(0, 7), to: judged.to.slice(0, 7)});
  const amount = (x, key) => x.opened.find((one) => one.key === key)?.amount;
  const tone = (f) => f.key === 'excess' || f.key === 'beyond' ? Board.toneOf(f.value) : ''; // what it earned above its benchmark alone has a colour
  const told = (key, word, least) => ({key, word, say: (x) => { const f = x.opened.find((one) => one.key === key); return f ? html`<span class="${tone(f)}">${f.value}</span>` : ''; }, by: (x) => amount(x, key), width: 'number', least});
  function every(all, x) {
    if (all.length < 2) return '';
    const against = new Set(all.map((one) => one.against)).size > 1 && {key: 'against', word: say('against'), say: (one) => one.against, by: (one) => one.against, least: 1}; // where they do not all stand beside the same
    const word = (key) => all.flatMap((one) => one.opened).find((one) => one.key === key)?.name, some = (key, least) => word(key) && told(key, word(key), least);
    const table = DataTable.render('strategies', {label: say('every'), rows: all, key: (one) => one.key, here: x.key, plain: true, compare: 'strategies-compare', open: (one) => ({page: 'strategies', extra: {strategy: one.key}}), columns: [{key: 'name', word: t('workbench.nav.strategies'), say: (one) => html`${one.name} <small>${one.standing}</small>`, by: (one) => one.name},
        {key: 'judged', word: say('judged'), say: (one) => Board.judged(byMonth(one.judged)), width: 'judged'}, some('annual', 1), some('excess'), against, some('sharpe', 1), some('drawdown', 1)].filter(Boolean)});
    return Board.card('strategies', {name: say('every'), tools: DataTable.comparison('strategies')}, table);
  }
  /* The others stand beside it while they are few and their names short, and in a list otherwise. */
  function others(all, x) {
    if (!all.some((one) => one.key !== x.key)) return '';
    if (all.length <= BESIDE && all.reduce((wide, one) => wide + Chart.wideOf(one.name), 0) <= ROOM) return Board.choose(say('choose'), 'strategy-choose', x.key, all.map((one) => [one.key, one.name]));
    return picker('strategyPick', all.map((one) => ({value: one.key, title: one.name, meta: one.standing})), {action: 'strategy-choose', kind: 'text', selected: x.key, label: say('choose'), face: say('choose')});
  }

  /* The one the address names, or the only one at work where it names none, of which no backtest was read: what it came to in use, or
   * that it is in use no more, and never another's page; null while neither is known. */
  function alone(all, read) {
    const id = hashParams().get('strategy') || LiveWatch.sole(all);
    if (id === undefined) return null;
    const at = {key: id, runs_as: id, forward: true}, runs = LiveWatch.runs(id);
    if (!id || all.some((x) => x.key === id) || !runs && !read) return '';
    if (runs === undefined) return LiveWatch.unread() || null;
    const told = (one) => { const card = LiveWatch.card(one); return isBlank(card) ? '' : Panel.beside(card, [LiveWatch.facts(one)]); };
    return html`${Board.title(LiveWatch.nameOf(null, id), runs ? html`<span class="page-running">${say('in_use')}</span>` : '', others(all, at))}<p class="page-note">${say(runs ? 'no_backtest' : 'not_at_work')}</p>${runs ? html`${LiveWatch.line(at)}${told(at)}` : ''}${LiveWatch.table(all, at)}`;
  }

  const failed = () => S.error ? Board.unread(say('not_read'), 'strategies-again') : '';
  /* The page while it is read, in its own form: the pictures have their names, and what is not known yet is grey. */
  const waiting = () => { const later = (key, name, ic) => Board.card(key, {name, ic, lined: key === 'line'}, Board.held()), grey = (n) => Array.from({length: n}, () => [Board.bar(), Board.bar()]); return html`<div class="page-column" aria-busy="true"><p class="sr-only" role="status">${say('reading')}</p>${Board.title()}<p class="page-note">${Board.bar()}</p>${Board.strip(Array.from({length: FIGURES}, () => ({name: Board.bar(), note: Board.bar()})), t('workbench.nav.strategies'), true)}
    ${Panel.beside(later('line', say('returns')), [{title: say('rule'), rows: grey(6)}, {title: say('about'), rows: grey(2)}])}${row(later('holds', say('holds'), 'pie'), later('recent', say('recent'), 'swap'))}${row(later('months', say('monthly')), later('rolling', say('rolling')))}</div>`; };
  function page() {
    read();
    const {value: v} = S, again = failed();
    const head = objectHead(t('workbench.nav.strategies'), '', '', '', [], {plain: true});
    if (!v && !again) return html`${head}${waiting()}`;
    const lone = alone(v?.strategies || [], Boolean(v));
    if (lone === null) return html`${head}${waiting()}`;
    if (lone) return html`${head}<div class="page-column">${lone}${v ? every(v.strategies, {}) : ''}${v ? Board.lost(v.lost) : ''}${again}</div>`;
    if (!v?.strategies.length) { const working = LiveWatch.table([]); return html`${head}${working && html`<div class="page-column">${working}</div>`}${v ? Board.lost(v.lost) : ''}${again || (working ? '' : emptyState(say('none'), '', 'page-empty', '', {ask: say('none_ask')}))}`; } // one at work has its own answer
    const x = chosen(v.strategies), day = running(x), book = Data.today().loading ? {} : bookOf(x, day), held = book.value?.status === 'COMPANIES' ? book.value : book.value || book.error ? {} : null, standing = html`<span class="page-running${x.forward ? '' : ' is-still'}">${x.standing}</span>${Board.judged(x.judged)}<span>${x.basis.join(' · ')}</span>`;
    return html`${head}<div class="page-column">${Board.title(x.name, standing, html`${others(v.strategies, x)}${holdings(x)}`)}<div class="page-said">${x.said}</div>${LiveWatch.line(x, eachDay(x, day))}${Board.strip(x.opened.filter((f) => f.key !== 'turnover').map((f) => ({name: f.name, value: f.value, tone: tone(f), note: f.note, tip: f.meaning})), x.name, true)}
      ${Panel.beside(led(x, day), about(x))}${LiveWatch.table(v.strategies, x)}${row(holds(x, held), recent(x, day, held))}${steady(x)}${periods(x, day)}${every(v.strategies, x)}${Board.lost(v.lost)}${again}${Panel.follow({tables: ['holds'], read: (key) => opened(x, day, held, key)})}</div>`;
  }
  /* The strategy the first page leads with, the one its day is of, read once the day has come: undefined while on its way, null
   * where there is none. */
  const leading = (all) => all.find((x) => x.key === Data.today().value?.book_task_id) || chosen(all);
  function first() {
    if (!Data.today().loading) read();
    return S.value ? leading(S.value.strategies) || null : S.error ? null : undefined;
  }
  const table = () => S.value ? every(S.value.strategies, leading(S.value.strategies)) : '';
  const set = (name) => (value) => { S[name] = value; patchMain(); };
  const below = () => S.value || S.error ? LiveWatch.below(S.value?.strategies || []) : []; // once the strategies are read, by whose names they are told, or cannot be
  /* All of them, as the comparison reads them. */
  const all = () => { read(); return S; };
  return {shows, page, standing, first, below, all, failed, drawn, table, observe: () => { if (shows()) read(); }, again: () => { S.again++; patchMain(); }, span: set('span'), by: set('by'), days: () => { set('by')('day'); jumpTo('[data-part="periods"]'); },
    choose: (key) => { S.span = ''; replaceHash({strategy: key}); patchMain(); }};
})();

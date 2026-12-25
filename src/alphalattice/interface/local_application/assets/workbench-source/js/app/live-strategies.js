/* One strategy: what it does in a sentence, its figures beside the index's own, its line over its backtest or since it began
 * to run, and what each year, month and, for the one that runs, day came to. From the Host's values
 * (`/api/workbench/strategies`, the day's and Record's); another strategy is chosen beside its name. */
const LiveStrategies = (() => {
  const S = {key: '', value: null, error: null, again: 0, span: '', by: ''};
  const say = (key, slots) => t('workbench.page.strategies_' + key, slots);
  const shows = () => app.page === 'strategies', stands = () => shows() || ['overview', 'alpha-compare'].includes(app.page); // the first page leads with one, and a few stand beside one another
  const RAN = 'ran', BESIDE = 3; // the span since it began, and how many strategies stand beside one another

  /* ---- the read: again when a Task ends, since a finished book or study is a strategy here ---- */
  function read() {
    if (Data.workspaceStatus !== 'ready') return;
    const language = I18N.zh ? 'zh' : 'en', key = JSON.stringify([language, S.again, Data.tasks().filter((x) => x.lifecycle === 'SUCCEEDED').map((x) => x.task_id)]);
    if (S.key === key) return;
    const reading = S.reading = {};
    Object.assign(S, {key, error: null, value: S.language === language ? S.value : null, language});
    void Data.read('/api/workbench/strategies?' + new URLSearchParams({language})).then((v) => { if (S.reading === reading) S.value = v; })
      .catch((error) => { if (S.reading === reading) { if (error.name === 'AbortError') S.key = ''; else S.error = error; } })
      .finally(() => { if (S.reading === reading && stands()) patchMain(); });
  }

  /* ---- the strategy in view ---- */
  const chosen = (all) => all.find((x) => x.key === hashParams().get('strategy')) || all.find((x) => x.forward) || all[0];
  /* The day this strategy runs on, where it is the one that runs. */
  function running(x) {
    const v = x.forward ? Data.today().value : null;
    return v?.status === 'TODAY' && v.book_task_id === x.key ? v : null;
  }
  /* Its line beside the index over one of its spans, and the spans to choose from. Under the line stand how it was judged and
   * the days it is of, unless they are the whole and the page has said it (`said`); the days it ran are no backtest. `under`
   * is what stands in a lower field of the same days. */
  function drawn(x, v, {under = '', said = false} = {}) {
    const ran = v?.result?.line || [], spans = [...x.spans, ...(ran.length > 1 ? [{name: say('since'), line: ran, key: RAN}] : [])];
    if (!spans.length) return null;
    const keyOf = (span) => span.key || span.name, shown = spans.find((span) => keyOf(span) === S.span) || x.spans.at(-1) || spans[0], {line} = shown;
    return {lengths: spans.length > 1 ? Board.choose(say('span'), 'strategy-span', keyOf(shown), spans.map((span) => [keyOf(span), span.name])) : '',
      picture: Chart.lines(`${x.key}:${keyOf(shown)}:${under}`, {line, names: [x.name, S.value.names[1]], under, label: x.name, beside: said && shown === x.spans.at(-1) ? '' : html`<span class="plot-beside">${Board.judged({...x.judged, from: line[0].date, to: line.at(-1).date})}${shown.key === RAN ? '' : html`<span>${x.basis.join(' \u00b7 ')}</span>`}</span>`})};
  }
  /* The pictures: its course beside the index with how far it stood below its own peak, and under it how steadily it was ahead:
   * what each month came to above the index, and what the year up to each day did. */
  function pictures(x, v) {
    const one = drawn(x, v, {under: 'fall', said: true}), index = S.value.names[1];
    const months = x.monthly && Chart.bars('months:' + x.key, {label: say('monthly'), parts: true, rows: [...x.periods.month].reverse().map((row) => ({name: row.key, value: row.amounts.excess, kind: row.amounts.excess < 0 ? 'loss' : 'gain', said: [[say('excess'), row.excess], [x.name, row.ours], [index, row.index]]}))});
    const rolling = x.rolling && Chart.lines('rolling:' + x.key, {label: say('rolling'), draws: 'level', words: Chart.parts, days: x.rolling.days, lines: [{kind: 'ours', name: say('excess'), values: x.rolling.values}]});
    const card = (key, ic, name, {value, note}, picture) => Board.card(key, {ic, name, value, note, tone: Board.toneOf(value)}, picture);
    return html`<div class="page-cards is-led">${one ? Board.card('line', {ic: 'rise', name: say('returns'), tools: one.lengths}, one.picture) : ''}${months ? card('months', 'bars', say('monthly'), x.monthly, months) : ''}${rolling ? card('rolling', 'rise', say('rolling'), x.rolling, rolling) : ''}</div>`;
  }
  /* What each year, month and day it ran came to, one of the three at a press: a day opens on what it changed. */
  const MOVES = ['opened', 'increased', 'reduced', 'exited'], TONES = {good: 'passed', warn: 'watch', bad: 'failed'};
  const moved = (key, word, of) => ({key, word, say: (row) => { const {[key]: said} = of(row); return said ? html`<span class="${key === 'excess' ? Board.toneOf(said) : ''}">${said}</span>` : ''; }, by: (row) => row.amounts?.[key], width: 'number'});
  const sides = (of = (row) => row) => [moved('ours', LiveToday.say('ours'), of), moved('index', S.value.names[1], of), moved('excess', say('excess'), of)];
  const span = ({key, from, to}) => key.length > 4 ? key : html`${key} <small>${from.slice(5)} \u2013 ${to.slice(5)}</small>`;
  /* `settled`: what each day that ended came to, one held before the first update among them. */
  function dayColumns(settled) {
    const own = new Map(settled.map((one) => [one.date, one])), of = (row) => own.get(row.day) || {ours: row.net == null ? row.counts ? say('unsettled') : '' : signed(100 * row.net, 'ratio', 1).replace(/%?$/, '%')};
    const kind = (move) => ({key: move, word: LiveToday.say(move), width: 'count', least: 1, by: (row) => row.counts?.[move], say: (row) => row.counts?.before == null ? '' : count(row.counts[move] || 0)});
    return [{key: 'when', word: t('workbench.page.history_day'), say: (row) => row.day, by: (row) => row.day}, ...sides(of).map((x) => ({...x, by: undefined, least: x.key === 'index' ? 1 : undefined})), ...MOVES.map(kind),
      {key: 'review', word: LiveToday.say('review'), say: (row) => row.verdict ? Board.state(TONES[row.verdict.tone], t('report.' + row.verdict.word, row.verdict.slots)) : row.waits ? LiveToday.unfinished(row.waits) : ''}];
  }
  function periods(x, v) {
    const ran = x.forward ? LiveHistory.ran(x.key) : [], own = x.forward && v?.result?.days || [], days = ran && [...ran, ...own.filter(({date}) => !ran.some((row) => row.day === date)).map(({date}) => ({day: date}))].sort((a, b) => b.day.localeCompare(a.day)), kinds = [...['year', 'month'].filter((kind) => x.periods[kind].length), ...(x.forward && (!days || days.length) ? ['day'] : [])];
    if (!kinds.length) return '';
    const kind = kinds.includes(S.by) ? S.by : kinds[0], lead = Board.choose(say('by'), 'strategy-by', kind, kinds.map((one) => [one, say('by_' + one)])), label = say('by_' + kind);
    if (kind === 'day') return DataTable.render('day', {label, rows: days === undefined ? null : days || [], key: (row) => row.update || row.day, plain: true, lead, columns: dayColumns(own), open: (row) => row.way && {page: row.way[0], extra: row.way[1]}, empty: days ? '' : LiveHistory.failed()});
    return DataTable.render(kind, {label, rows: x.periods[kind], key: (row) => row.key, plain: true, lead, columns: [{key: 'when', word: say('when'), say: span, by: (row) => row.key}, ...sides(), moved('fall', t('workbench.board.fall'), (row) => row)]});
  }
  /* What it holds: the one that runs on its latest day, any other on the last day of its backtest. */
  const holdings = (x) => link(say('holdings'), 'portfolio', 'text-btn', {book: x.forward ? '' : x.key, performance: '', session: '', date: '', forward_update: '', list: ''});
  /* Every strategy in one table once there are two: how each was judged, over which months, and what it came to. A press on
   * one makes the page its own; two or more ticked open beside one another. */
  const byMonth = (judged) => ({...judged, from: judged.from.slice(0, 7), to: judged.to.slice(0, 7)});
  const amount = (x, key) => x.opened.find((one) => one.key === key)?.amount;
  const told = (key, word, least) => ({key, word, say: (x) => { const f = x.opened.find((one) => one.key === key); return f ? html`<span class="${Board.toneOf(f.value)}">${f.value}</span>` : ''; }, by: (x) => amount(x, key), width: 'number', least});
  function every(all, x) {
    if (all.length < 2) return '';
    const word = (key) => all.flatMap((one) => one.opened).find((one) => one.key === key)?.name, some = (key, least) => word(key) && told(key, word(key), least);
    const table = DataTable.render('strategies', {label: say('every'), rows: all, key: (one) => one.key, here: x.key, plain: true, compare: 'strategies-compare', open: (one) => ({page: 'strategies', extra: {strategy: one.key}}), columns: [{key: 'name', word: t('workbench.nav.strategies'), say: (one) => html`${one.name} <small>${one.standing}</small>`, by: (one) => one.name},
        {key: 'judged', word: say('judged'), say: (one) => Board.judged(byMonth(one.judged)), width: 'judged'}, some('annual', 1), some('excess'), some('sharpe', 1), some('drawdown', 1)].filter(Boolean)});
    return Board.card('strategies', {ic: 'list', name: say('every'), tools: DataTable.comparison('strategies')}, table);
  }
  /* The others stand beside it while they are few, and in a list once they are many. */
  function others(all, x) {
    if (all.length < 2) return '';
    if (all.length <= BESIDE) return Board.choose(say('choose'), 'strategy-choose', x.key, all.map((one) => [one.key, one.name]));
    return picker('strategyPick', all.map((one) => ({value: one.key, title: one.name, meta: one.standing})), {action: 'strategy-choose', kind: 'text', selected: x.key, label: say('choose'), face: say('choose')});
  }

  const failed = () => S.error ? notRead(say('not_read'), S.error, '', btn(t('Try again'), 'strategies-again')) : '';
  function page() {
    read();
    const {value: v} = S, again = failed();
    const head = objectHead(t('workbench.nav.strategies'), '', '', '', [], {plain: true});
    if (!v) return html`${head}${again || html`<div class="page-column is-reading" aria-busy="true"><p class="sr-only" role="status">${say('reading')}</p></div>`}`;
    if (!v.strategies.length) return html`${head}${again || emptyState(say('none'), '', 'page-empty', '', {ask: say('none_ask')})}`;
    const x = chosen(v.strategies), day = running(x), standing = html`<span class="page-running${x.forward ? '' : ' is-still'}">${x.standing}</span>${Board.judged(x.judged)}<span>${x.basis.join(' · ')}</span>`;
    return html`${head}<div class="page-column">${Board.title(x.name, standing, html`${others(v.strategies, x)}${holdings(x)}`)}<div class="page-said">${x.said}</div>${Board.strip(x.opened.map((f) => ({name: f.name, value: f.value, tone: f.key === 'excess' || f.key === 'beyond' ? Board.toneOf(f.value) : '', note: f.note, tip: f.meaning})), x.name)}
      ${pictures(x, day)}${periods(x, day)}${every(v.strategies, x)}${again}</div>`;
  }
  /* The strategy the first page leads with, read once the day has come: undefined while on its way, null where there is none. */
  function first() {
    if (!Data.today().loading) read();
    return S.value ? chosen(S.value.strategies) || null : S.error ? null : undefined;
  }
  const table = () => S.value ? every(S.value.strategies, chosen(S.value.strategies)) : '';
  const set = (name) => (value) => { S[name] = value; patchMain(); };
  /* All of them, as the comparison reads them. */
  const all = () => { read(); return S; };
  return {shows, page, first, all, failed, drawn, table, observe: () => { if (shows()) read(); }, again: () => { S.again++; patchMain(); }, span: set('span'), by: set('by'),
    choose: (key) => { S.span = ''; replaceHash({strategy: key}); patchMain(); }};
})();

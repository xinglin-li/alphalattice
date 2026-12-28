/* How each strategy at work has gone since it went to work, beside the range its own history gives: the table Strategies opens on,
 * the two cards of the one in view, and what the first page says of one below its history. All of it is the Host's one answer
 * (`/api/strategy/watch`), the same an agent reads: no figure and no state is worked out here. */
const LiveWatch = (() => {
  const all = {}, one = {}, BELOW = 'BELOW_ITS_HISTORY', PLACES = ['strategies', 'overview']; // every strategy at work, and the one in view with its days
  const say = (key, slots) => t('workbench.page.watch_' + key, slots);
  let again = 0;

  /* ---- the read: again when a Task ends, since a day it brought counts, and when one is put to work or stopped ---- */
  function read(S, name = '') {
    if (Data.workspaceStatus !== 'ready') return S;
    const key = JSON.stringify([name, again, Settings.told(S, S.value?.map((x) => x.strategy_package_id)), Data.tasks().filter((x) => x.lifecycle === 'SUCCEEDED').map((x) => x.task_id)]);
    if (S.key === key) return S;
    const reading = S.reading = {};
    Object.assign(S, {key, error: null, value: S.name === name ? S.value : null, name});
    void Data.read('/api/strategy/watch' + (name ? '?' + new URLSearchParams({strategy_package_id: name}) : '')).then((v) => { if (S.reading === reading) S.value = v.strategies; })
      .catch((error) => { if (S.reading === reading) { if (error.name === 'AbortError') S.key = ''; else S.error = error; } })
      .finally(() => { if (S.reading === reading && PLACES.includes(app.page)) patchMain(); });
    return S;
  }

  /* ---- what is said of one ---- */
  const why = (reason) => explainCode(reason.failure_code) || t('workbench.page.read_failed_why');
  const since = (v) => say('below', {day: v.below_since.slice(5)});
  /* Its state in a word: the one below its history alone has a colour. The state is told by the run of its days, and the range by
   * its whole excess, so the two are never said to be one. */
  const STATES = {
    USUAL: () => Board.state('seen', say('usual')), [BELOW]: (v) => Board.state('watch', since(v)),
    TOO_FEW_DAYS: (v) => Board.state('short', say('few', {needed: count(v.days.needed)})), NOT_READABLE: (v) => Board.state('lost', why(v.reason)),
  };
  const share = (part) => Number.isFinite(part) ? signedShare(part) : '', range = (usual) => usual ? say('range', {low: signedShare(usual.low), high: signedShare(usual.high)}) : '';
  /* The days that are none of its own, by why, so that few days beside a longer run are explained. */
  const uncounted = ({not_counted: others}) => Object.keys(others).length ? say('uncounted', {days: Object.entries(others).map(([kind, n]) => say('uncounted_' + kind.toLowerCase(), {n: count(n)})).join(' \u00b7 ')}) : '';

  const way = (x, id) => ({page: 'strategies', extra: {strategy: x?.key || id}}); // and opens by that name

  /* Why the schedule could not run its day, in the refusal's own words, until its day runs or the next session begins. A list that
   * was not published says its own sentence and what refused it: the day itself ran. */
  const refusedDay = ({refused_day: day}) => {
    if (!day) return '';
    const {failure_code: code = '', detail = '', cause = ''} = day.outcome, [name, subject] = code.split(':');
    if (name === 'research_update.list_not_published') return [t(name, {subject}), explainCode(cause)].filter(Boolean).join(' ');
    return say('refused_day', {why: catalogWord(name) ? t(name, {subject}) : detail ? t(detail) : code});
  };
  const nameOf = (x, id) => x?.name || (labelOf(id) ? labelWords(labelOf(id)) : id); // one whose backtest was not read has its label, or the name it runs by

  /* ---- those at work, the one below its history first: by their own answer, whether or not a backtest of them was read ---- */
  function table(strategies, here) {
    const {value, error} = read(all), known = new Map(strategies.map((x) => [x.runs_as, x])), idOf = (row) => row.strategy_package_id;
    const rows = value ? [...value].sort((a, b) => (b.state === BELOW) - (a.state === BELOW)) : strategies.filter((x) => x.forward).map((x) => ({strategy_package_id: x.runs_as}));
    if (!rows.length && !error) return '';
    const told = (of) => (row) => value ? of(row) : Board.bar(), figure = (key, word, of, rest) => ({key, word, say: told(of), width: 'number', ...rest});
    return Board.card('at_work', {name: say('at_work'), ic: 'layers'}, error ? Board.unread(say('not_read'), 'watch-again') : DataTable.render('at_work', {label: say('at_work'), rows, key: idOf, here: rows.length > 1 ? here?.runs_as : '', plain: true, ...(rows.some((row) => row.refused_day) && {under: refusedDay}),
      open: (row) => way(known.get(idOf(row)), idOf(row)),
      columns: [{key: 'name', word: say('name'), width: 'rest', say: (row) => nameOf(known.get(idOf(row)), idOf(row))},
        figure('days', say('days'), (row) => row.days ? count(row.days.counted) : '', {width: 'figures'}), figure('month', say('month'), (row) => share(row.last_month?.excess), {width: 'figures', under: (row) => row.last_month?.usual ? html`${say('range_word')}<br>${range(row.last_month.usual)}` : ''}), figure('range', say('range_word'), (row) => range(row.last_month?.usual), {width: 'figures', least: 2}),
        figure('fall', say('fall'), (row) => share(row.fall?.now), {width: 'figures', under: (row) => row.fall ? say('deepest_is', {value: share(row.fall.deepest_of_history)}) : ''}), figure('deepest', say('deepest'), (row) => share(row.fall?.deepest_of_history), {width: 'figures', least: 2}), {key: 'state', word: say('state'), say: told((row) => STATES[row.state](row))}]}));
  }

  /* ---- the one in view: its excess in the range its history gives, and its fall beside the deepest of that history ---- */
  function cards(x) {
    if (!x.forward) return '';
    const {value, error} = read(one, x.runs_as), name = say('since'), v = value?.[0], pair = (...both) => html`<div class="page-cards">${both}</div>`;
    if (error) return Board.card('since', {name, ic: 'rise'}, Board.unread(say('not_read'), 'watch-again'));
    if (!value) return pair(Board.card('since', {name, ic: 'rise'}, Board.held()), Board.card('since_fall', {name: say('fall_since'), ic: 'below'}, Board.held()));
    if (!v) return '';
    if (v.reason) return Board.card('since', {name, ic: 'rise'}, notRead(say('unknown'), {body: v.reason}));
    const {course, days, since_work: came, fall} = v, few = v.state === 'TOO_FEW_DAYS', at = course.findIndex((one) => one.day === v.below_since);
    const line = (key, word, of, rest) => Chart.lines(`watch-${key}:${x.key}`, {days: course.map((one) => one.day), lines: [{kind: 'ours', name: word, values: course.map(of)}], draws: 'level', words: Chart.parts, label: word, ended: false, ...rest});
    const usual = few ? null : {name: say('range_word'), low: course.map((one) => one.usual.low), high: course.map((one) => one.usual.high)}, rest = isBlank(uncounted(days)) ? '' : html`<span>${uncounted(days)}</span>`, against = say('against_' + v.benchmark.toLowerCase()), beside = html`<span class="plot-beside">${usual ? Chart.ground(usual.name, say('range_what')) : ''}<span>${against}</span>${rest}</span>`;
    const told = few ? days.counted ? t('workbench.page.watch_few_days', {n: count(days.counted), needed: count(days.needed)}) : say('no_days', {needed: count(days.needed)}) : v.below_since ? since(v) : say('usual_days', {n: count(days.counted)});
    if (!came) return Board.card('since', {name, ic: 'rise'}, html`<p>${told}</p>${rest ? html`<p>${rest}</p>` : ''}`); // no figure yet, so the sentence is the answer
    const own = Board.card('since', {name, ic: 'rise', value: share(came.excess), note: told}, line('excess', say('excess'), (one) => one.excess, {usual, since: at >= 0 ? {at, name: say('from', {day: v.below_since.slice(5)})} : null, ...(course.length > 1 ? {beside} : {mark: {value: 0, name: against}, beside: rest})}));
    return few ? own : pair(own, Board.card('since_fall', {name: say('fall_since'), ic: 'below', value: share(fall.now), note: say('fall_note')}, line('fall', say('fall_since'), (one) => one.fall, {mark: {value: fall.deepest_of_history, name: say('deepest_is', {value: share(fall.deepest_of_history)})}})));
  }

  /* Those below their history, for what the first page says is worth a look; none while they are read. */
  const below = (strategies) => (read(all).value || []).filter((row) => row.state === BELOW).map((row) => { const x = strategies.find((one) => one.runs_as === row.strategy_package_id); return {name: nameOf(x, row.strategy_package_id), said: STATES[BELOW](row), at: '', way: way(x, row.strategy_package_id)}; });
  /* Whether one runs by this name: undefined while that is not known. */
  const runs = (id) => { const {value} = read(all); return value ? value.some((row) => row.strategy_package_id === id) : undefined; };
  return {table, cards, below, runs, nameOf, again: () => { again++; patchMain(); }};
})();

/* How each strategy at work has gone since it went to work, beside the range its own history gives: the table of them once
 * there are two, the line or the card of the one in view, and what the first page says of one below its history. All of it is the Host's one answer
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
  /* Its state in a word: the one below its history alone has a colour. The state is told by the run of its days, and the range by
   * its whole excess, so the two are never said to be one. */
  const STATES = {
    USUAL: () => Board.state('seen', say('usual')), [BELOW]: (v) => Board.state('watch', say('below', {day: v.alarm.spoke_on})),
    TOO_FEW_DAYS: (v) => Board.state('short', say('few', {needed: count(v.days.needed)})), NOT_READABLE: (v) => Board.state('lost', why(v.reason)),
  };
  const SHORT = new Set(['TOO_FEW_DAYS', 'NOT_READABLE']); // what has no days to draw against its history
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
  /* One alone has no list where the page leads to it: what the list would say stands under its name (`line`) and in its card. A column
   * that no row fills is not there. */
  const unread = () => read(all).error ? Board.card('at_work', {name: say('at_work'), ic: 'layers'}, Board.unread(say('not_read'), 'watch-again')) : '';
  function table(strategies, here) {
    const {value, error} = read(all), known = new Map(strategies.map((x) => [x.runs_as, x])), idOf = (row) => row.strategy_package_id;
    const rows = value ? [...value].sort((a, b) => (b.state === BELOW) - (a.state === BELOW)) : strategies.filter((x) => x.forward).map((x) => ({strategy_package_id: x.runs_as}));
    if (error) return rows.length < 2 && here?.forward ? '' : unread(); // the one in view says so itself
    if (rows.length < 2 && rows.every((row) => idOf(row) === here?.runs_as || known.has(idOf(row)))) return '';
    const figure = (key, word, of, rest) => rows.some((row) => !value || of(row)) && {key, word, say: (row) => value ? of(row) : Board.bar(), width: 'figures', ...rest};
    return Board.card('at_work', {name: say('at_work'), ic: 'layers'}, DataTable.render('at_work', {label: say('at_work'), rows, key: idOf, here: here?.runs_as, plain: true, ...(rows.some((row) => row.refused_day) && {under: refusedDay}),
      open: (row) => way(known.get(idOf(row)), idOf(row)),
      columns: [{key: 'name', word: say('name'), width: 'rest', say: (row) => nameOf(known.get(idOf(row)), idOf(row))},
        figure('days', say('days'), (row) => row.days ? count(row.days.counted) : ''), figure('month', say('month'), (row) => share(row.last_month?.excess), {under: (row) => row.last_month?.usual ? html`${say('range_word')}<br>${range(row.last_month.usual)}` : ''}), figure('range', say('range_word'), (row) => range(row.last_month?.usual), {least: 2}),
        figure('fall', say('fall'), (row) => share(row.fall?.now), {under: (row) => row.fall ? say('deepest_is', {value: share(row.fall.deepest_of_history)}) : ''}), figure('deepest', say('deepest'), (row) => share(row.fall?.deepest_of_history), {least: 2}), figure('state', say('state'), (row) => STATES[row.state](row), {width: undefined})].filter(Boolean)}));
  }

  /* ---- the one in view ---- */
  /* Until days enough are counted it is one line under its name: what came of those there are, what they are held against, when its
   * history begins to be, and the way to `each` of them. The day the schedule could not run stands there too, where no list says it. */
  function line(x, each = '') {
    if (!x.forward) return '';
    const {value, error} = read(one, x.runs_as), v = value?.[0], said = (parts, end = '') => html`<div class="page-said" data-part="since">${parts.filter((part) => !isBlank(part)).map((part, i) => html`${i ? ' \u00b7 ' : ''}${part}`)}${end}</div>`;
    if (error) return said([say('not_read'), btn(t('Try again'), 'watch-again', '', 'text-btn')]);
    if (!value) return said([Board.bar()]);
    if (!v) return '';
    const listed = read(all).value?.length > 1, refused = listed ? '' : refusedDay(v), {days, since_work: came, fall} = v;
    if (v.reason) return html`${refused ? said([refused]) : ''}${notRead(say('unknown'), {body: v.reason})}`;
    if (v.state !== 'TOO_FEW_DAYS') return refused ? said([refused]) : '';
    return said([say('since'), came && html`${say('excess')} <b class="num">${share(came.excess)}</b> ${against(v)}`, came && fall && html`${say('fall')} <b class="num">${share(fall.now)}</b>`,
      days.counted ? t('workbench.page.watch_few_days', {n: count(days.counted), needed: count(days.needed)}) : say('no_days', {needed: count(days.needed)}),
      listed || !fall ? '' : say('deepest_fall', {value: share(fall.deepest_of_history)}), uncounted(days), refused], each);
  }
  const against = (v) => say('against_' + v.benchmark.toLowerCase());
  /* From then on its card stands before its backtest: its excess in the range its history gives, and under it its fall beside the deepest
   * of that history. The list knows before the days are read whether they come. */
  function card(x, tools = '') {
    if (!x.forward) return '';
    const {value, error} = read(one, x.runs_as), v = value?.[0], known = value ? v : read(all).value?.find((row) => row.strategy_package_id === x.runs_as), name = say('since');
    if (error || !known || SHORT.has(known.state)) return '';
    if (!v) return Board.card('since', {name, ic: 'rise'}, Board.held());
    const {course, days, since_work: came, fall} = v, at = course.findIndex((one) => one.day === v.below_since), rest = uncounted(days);
    const under = {name: say('fall_since'), unit: `${say('fall_since')} \u00b7 ${say('fall_note')}`, values: course.map((one) => one.fall), mark: {value: fall.deepest_of_history, name: say('deepest_is', {value: share(fall.deepest_of_history)})}};
    const usual = {name: say('range_word'), low: course.map((one) => one.usual.low), high: course.map((one) => one.usual.high)};
    const beside = html`<span class="plot-beside">${Chart.ground(usual.name, say('range_what'))}<span>${against(v)}</span>${rest ? html`<span>${rest}</span>` : ''}</span>`;
    const chart = Chart.lines(`watch:${x.key}`, {days: course.map((one) => one.day), lines: [{kind: 'ours', name: say('excess'), values: course.map((one) => one.excess)}], draws: 'level', words: Chart.parts, label: name, ended: false, usual, since: at >= 0 ? {at, name: say('from', {day: v.below_since.slice(5)})} : null, under, beside});
    const warning = v.state === BELOW ? [say('estimated_start', {day: v.below_since}), v.warning?.recent_range && say('recent_in_range'), say('warning_evidence'), say('estimate_evidence')].filter(Boolean) : [];
    return Board.card('since', {name, ic: 'rise', tools, value: share(came.excess), note: v.state === BELOW ? STATES[v.state](v) : say('usual_days', {n: count(days.counted)})}, html`${warning.map((text) => html`<p class="page-said">${text}</p>`)}${chart}`);
  }

  /* What stands beside that card among the facts, where no list says it: its days, unless the card does, and its last month in its range. */
  function facts(x) {
    const v = x.forward && read(one, x.runs_as).value?.[0], month = v && v.last_month, said = v && !SHORT.has(v.state) && !(read(all).value?.length > 1);
    return {title: say('since'), rows: said ? [[say('days'), v.below_since && count(v.days.counted)], [say('month'), month && html`${share(month.excess)}${month.usual ? html`<br>${say('range_word')} <span class="num">${range(month.usual)}</span>` : ''}`]].filter(([, value]) => value) : []};
  }

  /* Those below their history, for what the first page says is worth a look; none while they are read. */
  const below = (strategies) => (read(all).value || []).filter((row) => row.state === BELOW).map((row) => { const x = strategies.find((one) => one.runs_as === row.strategy_package_id); return {name: nameOf(x, row.strategy_package_id), said: STATES[BELOW](row), at: '', way: way(x, row.strategy_package_id)}; });
  /* Whether one runs by this name: undefined while that is not known. */
  const runs = (id) => { const {value} = read(all); return value ? value.some((row) => row.strategy_package_id === id) : undefined; };
  /* The one at work that no strategy of the page is, by the name it runs as: a page opened without a choice is its own. Undefined
   * while that is not known. */
  function sole(strategies) {
    const {value, error} = read(all);
    if (!value) return error || strategies.some((x) => x.forward) ? '' : undefined;
    return value.length === 1 && !strategies.some((x) => x.runs_as === value[0].strategy_package_id) ? value[0].strategy_package_id : '';
  }
  return {table, unread, line, card, facts, below, runs, sole, nameOf, refusedDay, again: () => { again++; patchMain(); }};
})();

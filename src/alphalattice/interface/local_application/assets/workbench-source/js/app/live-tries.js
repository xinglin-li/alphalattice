/* Backtests: one research at a time, as its tries. A picture of every try's t value in the order they were made, with the mark
 * that rises with their count; the table of them; and the ideas nobody has tried. A try opens in the panel, at the left the
 * tries it came from, at the right what the chosen one came to beside holding its whole list. */
const LiveTries = (() => {
  const S = {kind: 'all', draws: 'net'};
  const {say, share, plain, kindOf, markOf, wordOf, stateOf, nameOf, scoreOf, alike, span} = Researches;
  const shows = () => app.page === 'portfolio-studies';

  /* ---- the research in view: the one the address names, else the one asked last ---- */
  const chosen = (rows) => rows.find((row) => Researches.keyOf(row) === hashParams().get('goal')) || rows[0];
  const titleOf = (row) => row.title || say('loose');
  const numberOf = (x) => say('number', {n: x.number}); // its place among the research's tries, in the order they were made
  /* The mark a try has to pass today, which every try the workspace made has raised, those of its other researches too. */
  const counted = (one, x) => say('counted', {mark: fmt(scoreOf(x).today, 2), n: count(one.files_tried_in_all)});
  const best = (tries) => tries.reduce((most, x) => (scoreOf(x).score ?? -Infinity) > (most ? scoreOf(most).score : -Infinity) ? x : most, null);

  /* ---- the research in figures ---- */
  /* How many it tried and how many of them pass; then the one that stands farthest above nothing, named once, and what it came
   * to. A try that passed was never measured on a day after its span, and it says so. */
  function figures(row, one) {
    const x = one && best(one.tries), {score, today} = x ? scoreOf(x) : {}, passed = row.passed_today;
    const since = one && one.passed !== passed ? say('passed_then', {n: count(one.passed)}) : passed ? say('unproved') : '';
    return Board.strip([
      {name: say('tried'), value: count(row.tried), note: row.to_test ? say('left', {n: count(row.to_test)}) : ''},
      {name: t('workbench.page.judged_passed'), value: count(passed), note: since},
      x && {name: say('best'), value: btnAttrs(nameOf(x), 'card', x.trial, 'table-open'), note: say('scored', {t: fmt(score, 2), mark: fmt(today, 2)}), tip: html`${say('t_tip')} \u00b7 ${counted(one, x)}`},
      x && Researches.excessOf(x) && {name: say('excess'), value: Researches.excess(x), note: span(x, Researches.years), tip: say('excess_tip')},
      x && x.deepest_fall !== undefined && {name: say('fall'), value: share(x.deepest_fall), note: span(x, Researches.years)},
    ], titleOf(row));
  }

  /* ---- the picture ---- */
  const LEGEND = () => [['passed', t('workbench.page.judged_passed')], ['failed', t('workbench.page.judged_failed')]];
  /* The tries a try came from, the first of them first, and the try itself. */
  function lineOf(tries, x) {
    const held = new Map(tries.map((one) => [one.trial, one])), line = [];
    for (let at = x; at && !line.includes(at); at = held.get(at.changed_from)) line.unshift(at);
    return line;
  }
  /* Each try by its t value, in the order they were made, under the mark that rises with them; the ways to the tries each came
   * from. `first`: the first page's picture, which draws no way and whose dots lead to their research. */
  function drawn(one, {shown = () => true, first = false} = {}) {
    const placed = one.tries.filter((x) => scoreOf(x).score !== undefined), ticked = first ? new Set() : DataTable.ticked('tries'), open = one.tries.find((x) => x.trial === Board.opened());
    if (!placed.length) return '';
    const said = (x) => { const {score, today} = scoreOf(x); return [[nameOf(x), wordOf(x)], ...(score === undefined ? [] : [[say('t'), fmt(score, 2)], [say('needed'), fmt(today, 2)]])]; };
    const rows = one.tries.map((x) => ({key: first ? `${Researches.keyOf(one)}:${x.trial}` : x.trial, name: numberOf(x), value: scoreOf(x).score, kind: kindOf(x), said: said(x), ink: ticked.has(x.trial) ? inkOf(x, ticked) : '', faded: !shown(x) || ticked.size > 1 && !ticked.has(x.trial) && x !== open}));
    const line = new Set(open ? lineOf(placed, open) : []), at = new Map(one.tries.map((x, i) => [x.trial, i])), last = placed.at(-1);
    const ways = first ? [] : placed.filter((x) => scoreOf(one.tries[at.get(x.changed_from)] || {}).score !== undefined).map((x) => { const from = one.tries[at.get(x.changed_from)]; return [at.get(from.trial), at.get(x.trial), line.has(from) && line.has(x)]; });
    const mark = {name: say('mark_now', {mark: fmt(scoreOf(last).today, 2)}), tip: counted(one, last), values: one.tries.map((x) => scoreOf(x).mark)};
    return Chart.dots((first ? 'first:' : 'tries:') + Researches.keyOf(one), {label: say('picture'), rows, line: mark, ways, legend: LEGEND(), act: first ? 'tries-open' : 'card', beside: first ? html`<span class="plot-beside">${say('picture')}</span>` : ''});
  }
  /* A try's course beside its whole list's, over the days it was judged on; nothing until its two books are read. */
  function course(x) {
    const {value: v} = Researches.tried(x.trial);
    return v ? lined(x, v) : '';
  }
  const lined = (x, v, draws = 'net') => Chart.lines(`try:${x.trial}:${draws}`, {line: v.days.map((date, i) => ({date, ours: v.came_to.strategy[i], index: v.came_to.list[i]})), names: [nameOf(x), say('its_list')], draws, label: nameOf(x)});
  function picture(one, shown) {
    const own = drawn(one, {shown});
    return own && Board.card('t', {ic: 'rise', name: say('picture')}, own);
  }

  /* ---- the table ---- */
  const KINDS = {all: () => true, passed: (x) => kindOf(x) === 'passed', other: (x) => kindOf(x) !== 'passed'};
  /* A study's results stand on their own page. */
  const PAGE_OF = {'factor.screening-development': ['factor', 'test'], 'alpha.model-development': ['alpha', 'study'], 'risk.covariance-development': ['risk', 'study']};
  const studyOf = (x) => { const [page, key] = PAGE_OF[x.method]; return {page, extra: {[key]: x.task}}; };
  const ORDER = ['passed', 'failed', 'short', 'running', 'queued', 'none', 'stopped'];
  /* `row` is the research in view and `one` its tries; a table whose research or tries are still read holds their place. */
  function table(rows = [], row = null, one = null) {
    const tries = one?.tries || null, held = new Map((tries || []).map((x) => [x.trial, x])), parent = (x) => held.get(x.changed_from), spans = tries ? alike(tries, span) : '', years = tries ? alike(tries, (x) => x.from && Researches.years(x.from, x.to)) : '', mark = tries ? alike(tries, Researches.markSaid) : '';
    const columns = [
      {key: 'name', word: say('name'), say: (x) => html`${nameOf(x)}<small class="num">${numberOf(x)}</small>`, by: (x) => x.number},
      {key: 'state', word: say('ended'), width: 'state', say: stateOf, by: (x) => -ORDER.indexOf(kindOf(x))},
      {key: 'excess', word: say('excess'), width: 'figures', sum: years, say: Researches.excess, by: (x) => Researches.excessOf(x)?.part},
      {key: 't', word: say('t'), width: 'number', sum: mark, say: (x) => fmt(scoreOf(x).score, 2), by: (x) => scoreOf(x).score},
      {key: 'fall', word: say('fall'), width: 'number', least: 1, say: (x) => share(x.deepest_fall), by: (x) => x.deepest_fall},
      ...(tries && !spans ? [{key: 'span', word: say('span'), width: 'wide', least: 1, say: span, by: (x) => x.from}] : []),
      {key: 'from', word: say('changed'), least: 2, say: (x) => parent(x) && html`${nameOf(parent(x))}<small class="num">${numberOf(parent(x))}</small>`, by: (x) => parent(x)?.number},
      {key: 'at', word: say('at'), width: 'date', least: 1, say: (x) => when(x.asked_at), by: (x) => x.asked_at},
    ];
    const research = rows.length > 1 ? picker('researchPick', rows.map((x) => ({value: Researches.keyOf(x), title: titleOf(x), meta: say('row', {n: count(x.tried), passed: count(x.passed_today)})})), {action: 'research-choose', selected: Researches.keyOf(row), label: say('research')}) : '';
    const n = (kind) => tries?.filter(KINDS[kind]).length, kinds = Board.choose(say('ended'), 'tries-show', S.kind, [['all', say('all'), n('all')], ['passed', t('workbench.page.judged_passed'), n('passed')], ['other', t('workbench.page.judged_failed'), n('other')]]);
    return DataTable.render('tries', {label: say('name'), rows: tries && tries.filter(KINDS[S.kind]), key: (x) => x.trial, columns, order: ['t'], unit: say('unit'), lead: html`${research}${kinds}`, find: {word: say('find'), of: (x) => `${nameOf(x)} ${x.idea || ''}`},
      open: (x) => PAGE_OF[x.method] && x.task ? studyOf(x) : {}, ink: inkOf, compare: 'tries-compare', empty: html`<p class="page-none">${say('no_such')}</p>`});
  }
  /* The one colour of a try wherever it stands: how it ended, or while it is ticked its own among the few compared. */
  const INKS = ['var(--try-1)', 'var(--try-2)', 'var(--try-3)', 'var(--try-4)', 'var(--try-5)'];
  function inkOf(x, ticked = DataTable.ticked('tries')) {
    const at = [...ticked].indexOf(x.trial);
    return at >= 0 ? INKS[at] || INKS.at(-1) : kindOf(x) === 'passed' ? 'var(--line-ink)' : 'var(--rest-ink)';
  }
  const ideas = (one) => one?.to_test.length ? Board.section('to-test', say('ideas'), html`<ul class="page-rows">${one.to_test.map((x) => html`<li class="page-item"><div class="page-row is-idea"><span>${x.idea}</span><span class="num still">${when(x.stated_at)}</span></div></li>`)}</ul>`, {n: one.to_test.length}) : '';

  /* ---- one try, opened ---- */
  function opened(one, key) {
    const x = one.tries.find((y) => y.trial === key);
    if (!x) return null;
    const line = lineOf(one.tries, x), at = line.find((y) => y.trial === Panel.part()) || x, {score, today} = scoreOf(x);
    const steps = line.map((y, deep) => ({key: y.trial, ic: Board.SHAPES[markOf(y)], kind: markOf(y), name: nameOf(y), time: when(y.asked_at), deep}));
    return {name: nameOf(x), state: stateOf(x), body: Panel.parts(Panel.tree(say('line'), steps, at.trial), step(one, at)),
      measures: [[say('excess'), Researches.excess(x)], [say('t'), score === undefined ? '' : html`${fmt(score, 2)} <small>${say('mark', {mark: fmt(today, 2)})}</small>`], [say('fall'), share(x.deepest_fall)]].filter(([, value]) => !isBlank(value))};
  }
  /* What a figure cannot say by itself stands beside it: that its span is short, that it passed once and no longer does. */
  function notes(x) {
    const kind = kindOf(x);
    return [kind === 'short' ? say('too_short') : '', x.word === 'better' && kind !== 'passed' ? say('no_longer', {day: dayOf(x.asked_at), today: dayOf(new Date().toISOString())}) : '', x.failed ? `${x.failed.what}. ${x.failed.change}.` : ''].filter(Boolean);
  }
  function step(one, x) {
    const from = one.tries.find((y) => y.trial === x.changed_from), warned = notes(x);
    return html`<div class="try-one"><section class="try-step"><p class="try-idea">${x.idea || nameOf(x)}</p><p class="page-note">${from ? say('changed_from', {name: nameOf(from)}) : say('first')}</p><p class="page-judged">${stateOf(x)}${x.from ? html`<span class="num">${[t('workbench.page.judged_span', {from: x.from, to: x.to}), ...Researches.biased(x)].join(' \u00b7 ')}</span>` : ''}${scoreOf(x).today === undefined ? '' : html`<span class="num">${counted(one, x)}</span>`}</p>${warned.map((said) => html`<p class="try-note">${icon('warning')}<span>${said}</span></p>`)}</section>${x.deepest_fall === undefined ? '' : books(x)}</div>`;
  }
  /* Both books on the same days: their lines, what each came to, and each calendar year. */
  function books(x) {
    const {value: v, error} = Researches.tried(x.trial);
    if (error) return notRead(say('try_not_read'), error, '', btn(t('Try again'), 'researches-again'));
    if (!v) return html`<div class="try-waiting" aria-busy="true"><span class="ph"></span></div>`;
    const draws = Board.choose(say('picture_of'), 'tries-draws', S.draws, ['net', 'excess', 'fall'].map((one) => [one, t('workbench.page.strategies_' + one)]));
    const two = (name, of) => v.strategy[of.key] === undefined ? null : {name, ours: of.say(v.strategy[of.key]), list: of.say(v.list[of.key])};
    const one = (key, how) => ({key, say: how}), times = (value) => say('times', {n: fmt(value, 1)});
    const measured = [two(say('yearly'), one('yearly_return', plain)), two(say('rough'), one('yearly_volatility', plain)), two(say('sharpe'), one('sharpe', (value) => fmt(value, 2))), two(say('fall'), one('deepest_fall', plain)), two(say('traded'), one('traded_a_year', times)), two(say('cost'), one('costs_a_year', (value) => plain(value, 2))), two(say('names'), one('names_held', (value) => fmt(value, 0))), two(say('largest'), one('largest_name', plain)), two(say('cash'), one('cash', plain))].filter(Boolean);
    const heads = (word) => [{key: 'name', word, say: (row) => row.name}, {key: 'ours', word: say('it'), width: 'number', say: (row) => row.ours}, {key: 'list', word: say('its_list'), width: 'number', say: (row) => row.list}];
    const years = v.years.map((row) => ({name: Researches.yearOf(row), key: String(row.year), ours: share(row.strategy), list: share(row.list), ahead: row.strategy - row.list}));
    return html`<div>${Board.card('books', {ic: 'rise', name: t('workbench.page.strategies_returns'), tools: draws}, lined(x, v, S.draws))}<p class="page-note try-after">${say('after_costs', {n: fmt(v.basis_points_a_side, 0)})}${v.says?.parts > 1 ? html` \u00b7 ${say('in_parts', {n: count(v.says.parts)})}` : ''}${v.says?.largest_name ? html` \u00b7 ${say('at_most', {part: plain(v.says.largest_name, 0)})}` : ''}</p></div>
      <div class="try-tables">${Panel.section(say('came_to'), DataTable.render('try-measures', {label: say('came_to'), rows: measured, key: (row) => row.name, columns: heads(say('measure')), plain: true}))}
      ${Panel.section(say('by_year'), DataTable.render('try-years', {label: say('by_year'), rows: years, key: (row) => row.key, columns: [...heads(say('year')), {key: 'ahead', word: say('ahead'), width: 'number', say: (row) => html`<span class="${Board.toneOf(share(row.ahead))}">${share(row.ahead)}</span>`}], plain: true}))}</div>`;
  }

  /* ---- the page ---- */
  function page() {
    const head = objectHead(t(dockWord('portfolio-studies')), '', '', '', [], {plain: true}), {value, error} = Researches.all(), again = btn(t('Try again'), 'researches-again');
    if (error) return html`${head}${notRead(say('not_read'), error, '', again)}`;
    if (!value) return html`${head}<div class="page-column">${table()}</div>`;
    const row = chosen(value.researches);
    if (!row) return html`${head}<div class="page-column">${emptyState(say('none'), '', 'page-empty', '', {ic: 'rise', ask: say('none_ask')})}</div>`;
    const read = Researches.one(Researches.keyOf(row)), one = read.value;
    Panel.follow({tables: ['tries'], read: (key) => one && opened(one, key)});
    return html`${head}<div class="page-column"><div>${Board.title(titleOf(row), say('asked', {day: when(row.asked_at)}))}${Researches.question(row.question, one?.tries || [])}</div>${figures(row, one)}${one ? picture(one, KINDS[S.kind]) : ''}${table(value.researches, row, one)}${read.error ? notRead(say('not_read'), read.error, '', again) : ''}${ideas(one)}</div>`;
  }
  /* The first page's card: the research tried last that has a try with a t value, how many of its tries pass, and its
   * picture. `way` gives the way to a research's page. */
  function card(way) {
    const {value, error} = Researches.all(), row = value && (value.researches.find((x) => x.best) || value.researches[0]), at = {ic: 'rise', name: t(dockWord('portfolio-studies'))};
    if (error) return Board.card('tries', at, notRead(say('not_read'), error));
    if (!row) return '';
    const goal = Researches.keyOf(row), {value: one} = Researches.one(goal), own = one && drawn(one, {first: true});
    const body = own || (one || !row.best ? '' : html`<div class="plot-held" aria-busy="true"></div>`);
    return Board.card('tries', {...at, value: titleOf(row), note: say('row', {n: count(row.tried), passed: count(row.passed_today)}), tools: way(goal)}, body);
  }
  const set = (name) => (value) => { S[name] = value; patchMain(); };
  /* A dot of the first page's picture: its research, with the try opened. */
  const lead = (value) => { const [goal, card] = value.split(':'); navigate('portfolio-studies', {goal, card}); };
  return {shows, page, card, lead, drawn, course, opened, titleOf, numberOf, INKS, goal: () => Researches.keyOf(chosen(Researches.all().value.researches)), show: set('kind'), draws: set('draws'), choose: (goal) => { replaceHash({goal, card: '', part: ''}); patchMain(); }};
})();

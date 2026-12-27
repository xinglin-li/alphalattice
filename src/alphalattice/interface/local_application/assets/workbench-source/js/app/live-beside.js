/* The few chosen beside one another, two to five tries of one research or as many saved strategies, on the days they share
 * (`/api/workbench/compare`). The first is the baseline: the others stand beside it, each with its dot, their lines in one
 * picture, then a row a measure and a row a year, with the difference from the baseline in grey. The address names them
 * (`kind`, `chosen`), the baseline first. */
const LiveBeside = (() => {
  const S = {draws: 'net'}, MOST = 5;
  const {share, plain} = Researches, say = (key, slots) => t('workbench.page.beside_' + key, slots), tried = (key, slots) => t('workbench.page.tries_' + key, slots);
  const asked = (key) => hashParams().get(key) || '', chosen = () => asked('chosen').split(',').filter(Boolean).slice(0, MOST), saved = () => asked('kind') === 'strategies';
  /* The two comparisons of an earlier version keep their own reader: of model studies, and of saved portfolios. */
  const shows = () => app.page === 'alpha-compare' && (chosen().length > 0 || asked('kind') !== 'models' && !asked('study') && !asked('alpha_left_task'));

  /* ---- who can stand there ---- */
  /* The tries of the research the address names, or the saved strategies: `title` is what they are of, and each is told by its
   * `key`, its name with a grey word beside it, how it was judged, what its figures are read with (`basis`), whether it has any
   * (`known`) and what a press on its name opens (`way`). */
  function held() {
    const {value, error} = saved() ? LiveStrategies.all() : Researches.one(asked('goal') || Researches.LOOSE);
    if (!value) return {error};
    if (saved()) return {title: t(dockWord('strategies')), all: value.strategies.map((x) => ({key: x.key, name: x.name, note: x.standing, state: Board.judged({word: x.judged.word, kind: x.judged.kind, tries: x.judged.tries}), basis: x.basis, known: x.spans.length > 0, way: (face) => link(face, 'strategies', 'beside-head', {strategy: x.key, kind: '', chosen: ''})}))};
    return {title: LiveTries.titleOf(value), one: value, all: value.tries.map((x) => ({key: x.trial, name: Researches.nameOf(x), note: Researches.wordOf(x), state: Researches.stateOf(x), basis: Researches.biased(x), known: x.deepest_fall !== undefined, way: (face) => btnAttrs(face, 'card', x.trial, 'beside-head')}))};
  }
  const dot = (i) => html`<i class="table-dot" aria-hidden="true" style="--dot-ink:${LiveTries.INKS[i]}"></i>`;
  function bar(members, others) {
    const choice = (x) => ({value: x.key, title: x.name, meta: x.note}), [first, ...rest] = members;
    const face = (x, i) => html`${dot(i)}<span>${x.name}</span>`;
    return html`<div class="beside-bar" role="group" aria-label="${say('chosen')}"><span>${say('base')}</span>${picker('besideBase', [...members, ...others].map(choice), {action: 'beside-base', selected: first.key, label: say('base'), face: face(first, 0)})}<span>${say('with')}</span>${rest.map((x, i) => html`<span class="beside-one">${face(x, i + 1)}${btnAttrs(icon('close'), 'beside-drop', x.key, 'icon-btn compact', html`aria-label="${say('drop')}" data-tip="${say('drop')}"`)}</span>`)}${members.length < MOST && others.length ? picker('besideAdd', others.map(choice), {action: 'beside-add', label: say('add'), face: html`${icon('plus')} <span>${say('add')}</span>`}) : ''}</div>`;
  }

  /* ---- a row a measure ---- */
  const points = (part) => signed(100 * part, 'ratio', 1), times = (value) => tried('times', {n: fmt(value, 1)});
  /* What each measure is called, how it is said, how its difference is, and which way is better: more, less, or neither. */
  const MEASURES = [
    ['lead', 'excess', share, points, 1], ['t', 't', (x) => fmt(x, 2), (x) => signed(x, 'ratio', 2), 1], ['yearly_return', 'yearly', plain, points, 1], ['yearly_volatility', 'rough', plain, points, -1],
    ['sharpe', 'sharpe', (x) => fmt(x, 2), (x) => signed(x, 'ratio', 2), 1], ['deepest_fall', 'fall', share, points, 1], ['traded_a_year', 'traded', times, (x) => signed(x, 'ratio', 1), 0],
    ['costs_a_year', 'cost', (x) => plain(x, 2), (x) => signed(100 * x, 'ratio', 2), -1], ['names_held', 'names', (x) => fmt(x, 0), (x) => signed(x, 'ratio', 0), 0], ['largest_name', 'largest', plain, points, 0], ['cash', 'cash', plain, points, 0],
  ];
  /* A value beside the others: the best of its row in bold, and after it, in grey, how far it stands from the baseline's. */
  function against(value, all, [, , said, apart, way], i) {
    if (value === undefined) return '';
    const known = all.filter((x) => x !== undefined), best = way && known.length > 1 && new Set(known).size > 1 && value === (way > 0 ? Math.max : Math.min)(...known);
    return html`${best ? html`<b>${said(value)}</b>` : said(value)}${i && all[0] !== undefined ? html`<small class="beside-apart">${apart(value - all[0])}</small>` : ''}`;
  }
  function columns(members, word, cell) {
    const head = (x, i) => x.way(html`${dot(i)}<span>${x.name}</span>${i ? '' : html`<small>${say('base')}</small>`}`);
    return [{key: 'name', word, say: (row) => row.name}, ...members.map((x, i) => ({key: x.key, word: x.name, face: head(x, i), say: (row) => row.cells ? row.cells[i] : cell(row, i)}))];
  }
  function measures(members, figures) {
    const rows = MEASURES.map((one) => ({key: one[1], name: tried(one[1]), all: figures.map((x) => x[one[0]]), one})).filter((row) => row.all.some((x) => x !== undefined));
    return DataTable.render('beside-measures', {label: say('measures'), rows: [{key: 'ended', name: tried('ended'), cells: members.map((x) => x.state)}, ...rows], key: (row) => row.key, plain: true, columns: columns(members, tried('measure'), (row, i) => against(row.all[i], row.all, row.one, i))});
  }
  /* What each came to every calendar year, and at the foot in how many of them each stood ahead of the baseline. */
  const YEAR = ['', '', share, points, 1];
  function years(members, figures) {
    const rows = figures[0].years.map((one, at) => ({key: String(one.year), name: Researches.yearOf(one), all: figures.map((x) => x.years[at].strategy)}));
    const ahead = {key: 'ahead', name: say('ahead'), cells: members.map((x, i) => i ? say('years', {n: count(rows.filter((row) => row.all[i] > row.all[0]).length), all: count(rows.length)}) : '')};
    return rows.length < 2 ? '' : Board.section('years', tried('by_year'), DataTable.render('beside-years', {label: tried('by_year'), rows: [...rows, ahead], key: (row) => row.key, plain: true, columns: columns(members, tried('year'), (row, i) => against(row.all[i], row.all, YEAR, i))}));
  }

  /* ---- the page ---- */
  function page() {
    const head = objectHead(t(dockWord('alpha-compare')), '', '', '', [], {plain: true, views: ''}), keys = chosen(), again = btn(t('Try again'), 'researches-again');
    const none = html`${head}<div class="page-column">${emptyState(say('none'), html`${link(t(dockWord('portfolio-studies')), 'portfolio-studies', 'button primary')}${link(say('models'), 'alpha-compare', 'button', {kind: 'models', goal: '', chosen: ''})}${link(say('books'), 'compare', 'button')}`, 'page-empty', '', {ic: 'beside', ask: ''})}</div>`;
    const waiting = html`${head}<div class="page-column"><div class="try-waiting" aria-busy="true"><span class="ph"></span></div></div>`;
    if (keys.length < 2) return none;
    const {title, one, all, error} = held(), here = new Map((all || []).map((x) => [x.key, x])), named = keys.map((key) => here.get(key)).filter(Boolean);
    if (error) return html`${head}${notRead(say('not_read'), error, '', again)}`;
    if (!all) return waiting;
    /* One without figures, or whose result the Host cannot read, is named and left out, and the others stand. */
    const known = named.filter((x) => x.known);
    if (known.length < 2) return none;
    const compared = Researches.beside(known.map((x) => x.key), saved() ? 'strategy' : 'trial');
    if (compared.error) return html`${head}${notRead(say('not_read'), compared.error, '', again)}`;
    if (!compared.value) return waiting;
    const {days, tries: figures, same_span: same, lost = []} = compared.value, others = all.filter((x) => !keys.includes(x.key) && x.known);
    const gone = new Set(lost.map((x) => x.trial)), members = known.filter((x) => !gone.has(x.key)), left = named.filter((x) => !members.includes(x));
    if (one) Panel.follow({tables: [], list: keys, read: (key) => LiveTries.opened(one, key)});
    const span = days.length ? [Researches.months(days[0], days.at(-1)), ...new Set(members.flatMap((x) => x.basis))].join(' \u00b7 ') : '';
    const top = html`<div>${Board.title(title, span)}${same ? '' : html`<p class="try-note">${icon('warning')}<span>${days.length ? say('shared', {span: Researches.months(days[0], days.at(-1))}) : say('apart')}</span></p>`}${left.length ? html`<p class="try-note">${icon('warning')}<span>${say('left_out', {names: left.map((x) => x.name).join(I18N.zh ? '\u3001' : ', ')})}</span></p>` : ''}</div>${bar(members, others)}`;
    if (!days.length) return html`${head}<div class="page-column">${top}${measures(members, [])}</div>`;
    const lines = members.map((x, i) => ({name: x.name, ink: LiveTries.INKS[i], dashed: i === MOST - 1, values: figures[i].came_to}));
    const draws = Board.choose(tried('picture_of'), 'beside-draws', S.draws, [['net', t('workbench.page.strategies_net')], ['excess', say('over')], ['fall', t('workbench.page.strategies_fall')]]);
    return html`${head}<div class="page-column">${top}${Board.card('line', {name: t('workbench.page.strategies_returns'), tools: draws}, Chart.lines(`beside:${keys.join()}:${S.draws}`, {days, lines, draws: S.draws, label: members.map((x) => x.name).join(', ')}))}${Board.section('measures', say('measures'), measures(members, figures), {note: say('grey')})}${years(members, figures)}</div>`;
  }
  const go = (keys) => { replaceHash({chosen: keys.join(), card: '', part: ''}); patchMain(); };
  return {shows, page, draws: (key) => { S.draws = key; patchMain(); },
    open: (keys, goal) => navigate('alpha-compare', {kind: 'tries', goal, chosen: keys, study: '', alpha_left_task: '', alpha_left_candidate: '', alpha_right_task: '', alpha_right_candidate: ''}),
    base: (key) => go([key, ...chosen().filter((x) => x !== key)].slice(0, Math.max(chosen().length, 2))), add: (key) => go([...chosen(), key]), drop: (key) => go(chosen().filter((x) => x !== key))};
})();

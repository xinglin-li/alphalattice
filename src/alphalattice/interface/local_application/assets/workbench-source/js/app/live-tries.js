/* Backtests: one research at a time, as its tries. A picture of them by t value, in the order they were made, against the mark
 * each has to pass today; the table of them; and the ideas nobody has tried. A try opens in the panel, at the left the
 * tries it came from, at the right what the chosen one came to beside holding its whole list. */
const LiveTries = (() => {
  const S = {kind: 'all', draws: 'net', whole: ''};
  const {say, share, plain, kindOf, markOf, wordOf, stateOf, nameOf, scoreOf, alike, span} = Researches;
  const shows = () => app.page === 'portfolio-studies';

  /* ---- the research in view: the one the address names, else the newest with a try to judge, as on the first page ---- */
  const newest = (rows) => rows.find((row) => row.best) || rows[0];
  const chosen = (rows) => rows.find((row) => Researches.keyOf(row) === hashParams().get('goal')) || newest(rows);
  const titleOf = (row) => row.title || say('loose');
  /* A try with too few days and one that never ran are no failures: each is counted by itself, and has no dot. */
  const UNTOLD = new Set(['untold', 'repeats']); // it leads, and nobody can tell
  const falls = (x) => kindOf(x) !== 'passed' && !UNTOLD.has(kindOf(x)); // short of the mark
  const APART = ['untold', 'repeats', 'short', 'stopped', 'elsewhere', 'lost'], apart = (tries) => APART.map((kind) => [kind, tries.filter((x) => kindOf(x) === kind).length]).filter(([, n]) => n);
  /* The mark a try has to pass today, which every try the workspace made has raised, those of its other researches too. */
  const counted = (one, x) => t('workbench.page.tries_counted', {mark: fmt(scoreOf(x).today, 2), n: count(one.files_tried_in_all)});
  /* The best of them: one that passed before one that did not, and among those the one farthest past its own mark or nearest it. */
  const past = (x) => { const {score, today} = scoreOf(x); return score === undefined ? -Infinity : score - today; };
  const owed = (one) => one?.search?.owed || [];
  function best(one, tries = one.tries) {
    if (owed(one).length) return null;
    const passed = tries.filter((x) => kindOf(x) === 'passed');
    return (passed.length ? passed : tries).reduce((most, x) => past(x) > (most ? past(most) : -Infinity) ? x : most, null);
  }

  /* ---- the research in figures ---- */
  /* How many of its tries pass, and of the one that stands farthest above nothing its name, what it was changed from and what it came
   * to, each once on the page. A try that passed was never measured on a day after its span, and it says so. What is still read has
   * its place. */
  const from = (tries, x) => { const one = tries.find((y) => y.trial === x.changed_from); return one ? say('changed_from', {name: nameOf(one)}) : ''; };
  function figures(row, one) {
    const names = owed(one || row), x = one && best(one), passed = row?.passed_today, untold = one?.tries.filter((y) => UNTOLD.has(kindOf(y))).length, held = !row || !one && row.best;
    const waiting = names.length ? t('strategy_judge.search_owed', {names: names.join(I18N.zh ? '\u3001' : ', ')}) : '';
    const since = one && one.passed !== passed ? say('passed_then', {n: count(one.passed)}) : passed ? say('unproved') : untold ? t('workbench.page.judged_untold_n', {n: count(untold)}) : '';
    const cell = (name, value, note = '', tip = '') => (x || held) && {name: say(name), value: x ? value() : undefined, note: x ? note : '', tip};
    return Board.strip([
      {name: t('workbench.page.judged_passed'), value: row ? `${count(passed)}/${count(row.tried)}` : undefined, note: [since, waiting].filter(Boolean).join(' \u00b7 ')},
      cell('best', () => btnAttrs(nameOf(x), 'card', x.trial, 'table-open'), x && from(one.tries, x)),
      ...(x && ranks(x) ? [{name: 'IC', value: rankOf(x), note: span(x, Researches.years)}] : [cell('excess', () => Researches.excess(x), x && span(x, Researches.years), say('excess_tip')), cell('fall', () => share(x.deepest_fall))]),
    ], row ? titleOf(row) : say('research'));
  }

  /* ---- the picture ---- */
  /* The tries a try came from, the first of them first, and the try itself. */
  function lineOf(tries, x) {
    const held = new Map(tries.map((one) => [one.trial, one])), line = [];
    for (let at = x; at && !line.includes(at); at = held.get(at.changed_from)) line.unshift(at);
    return line;
  }
  /* The tries that have a dot, those with a t value; the one the blue road leads to, which is the one that is open, else the best;
   * and the road. */
  const placedOf = (one) => one.tries.filter((x) => scoreOf(x).score !== undefined);
  /* The line that leads to the best one, where it came through three tries or more; between two there is none. */
  const roadOf = (one) => { const road = DataTable.ticked('tries').size < 2 ? lineOf(placedOf(one), best(one)) : []; return road.length > 2 ? road : []; };
  /* Did any pass, and how near came the best: a dot each in the order they were made, full past its mark, blue where it passed, and
   * a ring short of it. Every try raises the mark for them all, and one measured over other days has one of its own. The best alone
   * is named, up to `MOST` of them.
   * `away`: another page's picture, whose dots lead to their research; the `first` page's has no line. */
  const MOST = 40;
  function drawn(one, {shown = () => true, away = ''} = {}) {
    const top = best(one), ticked = away ? new Set() : DataTable.ticked('tries'), road = away === 'first' ? [] : roadOf(one);
    if (one.tries.length < 2 || !top && (!owed(one).length || !placedOf(one).length)) return '';
    const said = (x) => { const {score, today} = scoreOf(x); return [[say('ended'), wordOf(x)], ...(score === undefined ? [] : [[say('t'), fmt(score, 2)], [say('needed'), fmt(today, 2)]]), ...(overOf(x) ? [[say('over'), !x.set_against ? say('not_asked') : x.set_against.files ? say('over_of', {n: count(x.set_against.files), of: count(x.set_against.of)}) : say('over_list')]] : [])]; };
    const back = (x) => !shown(x) || ticked.size > 1 && !ticked.has(x.trial);
    const rows = one.tries.map((x, i) => ({key: away ? `${Researches.keyOf(one)}:${x.trial}` : x.trial, name: nameOf(x), told: x === top && one.tries.length <= MOST ? `${nameOf(x)} ${fmt(scoreOf(x).score, 2)}` : '', held: true, foot: count(i + 1), value: scoreOf(x).score, kind: kindOf(x) === 'passed' ? 'lead' : falls(x) ? 'short' : '', said: said(x), ink: ticked.has(x.trial) || x === top && !back(x) ? inkOf(x, ticked, top) : '', faded: back(x)}));
    const marks = one.tries.map((x) => scoreOf(x).today), printed = [...new Set(marks.filter(Number.isFinite).map((mark) => fmt(mark, 2)))];
    return Chart.path((away || 'tries') + ':' + Researches.keyOf(one), {label: say('picture'), rows, way: road.map((x) => one.tries.indexOf(x)), unit: say('t'), order: say('order'), line: {name: printed.length > 1 ? say('needed') : say('mark_now', {mark: printed[0]}), values: marks}, act: away ? 'tries-open' : 'card', beside: away === 'first' ? html`<span class="plot-beside">${say('picture')}</span>` : ''});
  }
  const overSpan = (x) => `${t('workbench.page.strategies_ahead')} \u00b7 ${Researches.years(x.from, x.to)}`, aheadBy = (x, v) => Board.led(share(v.ahead), overSpan(x)); // over the whole of its days, by the Host's own sum
  const lineOver = (v) => v.days.map((date, i) => ({date, ours: v.came_to.strategy[i], index: v.came_to.list[i]}));
  const lined = (x, v, draws = 'net', under = '') => Chart.lines(`try:${x.trial}:${draws}${under}`, {line: lineOver(v), names: [nameOf(x), say('its_list')], draws, under, label: nameOf(x), monthly: v.grain === 'month'});
  const roadSaid = (one) => roadOf(one).length ? html`<span class="plot-said"><span class="plot-key is-line">${say('road')}</span></span>` : '';
  /* The card opens with the best one's t value, said to be its where there is more than one, and how that stands to the mark. One try alone makes no picture of them: its course
   * stands beside its list's in the same place, with the same said of it. */
  function stood(one, top) { const score = fmt(scoreOf(top).score, 2); return {value: html`<span class="hint" data-tip="${say('t_tip')} \u00b7 ${counted(one, top)}" tabindex="0">${one.tries.length > 1 ? say('led', {t: score}) : 't ' + score}</span>`, note: [t('workbench.page.tries_stands', {word: wordOf(top), mark: fmt(scoreOf(top).today, 2), n: count(one.files_tried_in_all)}), overOf(top)].filter(Boolean).join(I18N.zh ? '' : ' ')}; }
  function picture(one, shown) {
    const alone = one.tries.length === 1, x = alone && owed(one).length ? placedOf(one)[0] : best(one);
    if (!alone && owed(one).length) {
      const graph = drawn(one, {shown});
      return graph && Board.card('t', {name: say('picture')}, graph);
    }
    if (!x) return '';
    if (!alone || ranks(x)) return Board.card('t', {name: say('picture'), ...stood(one, x), tools: roadSaid(one)}, drawn(one, {shown}));
    const v = judged(x) && Researches.tried(x.trial).value, {value, note} = stood(one, x);
    return Board.card('line', {name: t('workbench.page.strategies_returns'), value: v ? share(v.ahead) : '', note: html`${overSpan(x)} \u00b7 ${value} ${note}`}, v ? lined(x, v) : Board.held());
  }
  /* The same among the parts of its work's page, where a picture needs two of them. */
  function roads(one) {
    const own = drawn(one, {away: 'work'}), top = best(one), line = top && stood(one, top);
    return own && Panel.section(say('picture'), html`${line ? Board.led(line.value, line.note) : ''}${own}`, {ic: 'rise', tools: roadSaid(one)});
  }

  /* ---- the table ---- */
  /* The tries of one choice: every one, those that passed, those that did not, or one of the two kinds that say nothing. */
  const among = (kind) => (x) => kind === 'all' || kindOf(x) === kind;
  const kindIn = (tries) => APART.includes(S.kind) && !tries.some(among(S.kind)) ? 'all' : S.kind;
  /* A study's results stand on their own page. */
  const studyOf = (x) => { const [page, key] = LiveRecord.placeOf(x.method); return {page, extra: {[key]: x.task}}; };
  const ORDER = ['passed', 'untold', 'repeats', 'failed', 'short', 'running', 'queued', 'none', 'elsewhere', 'lost', 'stopped'];
  /* `row` is the research in view and `one` its tries; a table whose research or tries are still read holds their place. */
  function table(rows = [], row = null, one = null) {
    const tries = one?.tries || null, held = new Map((tries || []).map((x) => [x.trial, x])), parent = (x) => held.get(x.changed_from), spans = tries ? alike(tries, span) : '';
    const columns = [
      {key: 'name', word: say('name'), say: nameOf, by: nameOf},
      {key: 'state', word: say('ended'), width: 'state', say: stateOf, by: (x) => -ORDER.indexOf(kindOf(x))},
      {key: 'excess', word: say('excess'), width: 'figures', say: Researches.excess, by: (x) => Researches.excessOf(x)?.part},
      {key: 't', word: say('t'), width: 'number', say: (x) => fmt(scoreOf(x).score, 2), by: (x) => scoreOf(x).score},
      {key: 'fall', word: say('fall'), width: 'figures', least: 1, say: (x) => share(x.deepest_fall), by: (x) => x.deepest_fall},
      ...(tries && !spans ? [{key: 'span', word: say('span'), width: 'wide', least: 1, say: span, by: (x) => x.from}] : []),
      ...(!tries || tries.some(parent) ? [{key: 'from', word: say('changed'), least: 2, say: (x) => parent(x) && nameOf(parent(x)), by: (x) => parent(x) && nameOf(parent(x))}] : []),
      {key: 'at', word: say('at'), width: 'date', least: 1, off: true, say: (x) => aged(x.asked_at), by: (x) => x.asked_at},
    ];
    const research = rows.length > 1 ? picker('researchPick', rows.map((x) => ({value: Researches.keyOf(x), title: titleOf(x), meta: Researches.tally(x.tried, x.passed_today)})), {action: 'research-choose', selected: Researches.keyOf(row), label: say('research')}) : '';
    const top = one && best(one), n = (kind) => tries?.filter(among(kind)).length, kind = kindIn(tries || []), kinds = Board.choose(say('ended'), 'tries-show', kind, [['all', say('all'), n('all')], ...['passed', 'failed', ...apart(tries || []).map(([one]) => one)].map((one) => [one, t('workbench.page.judged_' + one), n(one)])]);
    return DataTable.render('tries', {label: say('name'), rows: tries && tries.filter(among(kind)), key: (x) => x.trial, columns, order: ['t'], unit: say('unit'), lead: html`${research}${kinds}`, find: {word: say('find'), of: (x) => `${nameOf(x)} ${x.idea || ''}`},
      open: (x) => LiveRecord.placeOf(x.method) && x.task ? studyOf(x) : waits(x) ? null : {}, ink: (x) => inkOf(x, DataTable.ticked('tries'), top), ring: falls, compare: 'tries-compare', among: judged, empty: html`<p class="page-none">${say('no_such')}</p>`});
  }
  /* The one colour of a try wherever it stands: its dot's in the picture, or while it is ticked its own among the few compared. */
  const INKS = ['var(--try-1)', 'var(--try-2)', 'var(--try-3)', 'var(--try-4)', 'var(--try-5)'];
  function inkOf(x, ticked, top = null) {
    const at = [...ticked].indexOf(x.trial);
    return at >= 0 ? INKS[at] || INKS.at(-1) : kindOf(x) === 'passed' || x === top && falls(x) ? 'var(--line-ink)' : 'var(--rest-ink)';
  }
  const ideas = (one) => one?.to_test.length ? Board.section('to-test', say('ideas'), html`<ul class="page-rows">${one.to_test.map((x) => html`<li class="page-item"><div class="page-row is-idea"><span>${x.idea}</span><span class="num still">${aged(x.stated_at)}</span></div></li>`)}</ul>`, {n: one.to_test.length}) : '';

  /* ---- one try, opened ---- */
  /* What it came to, each part under the line that answers it: its course beside its list, each year, what was changed from the try
   * it came from, how its months fall and what it held at the end; and at the right what it is. One that did not run says why. One
   * that came to no figure here has nothing to open to: it is on its way, or its result is another page's or another workspace's. A
   * model's file holds no book (`judged`): it opens to how it ranked what followed, and to what was changed. */
  const judged = (x) => x.deepest_fall !== undefined, ranks = (x) => x.kind === 'model' && Boolean(x.measure), waits = (x) => !judged(x) && !ranks(x) && !x.failed;
  /* Why it has no verdict, and for a strategy's file where it can have one. */
  const untoldOf = (x) => [kindOf(x) === 'repeats' && say('shown_already'), t('report.strategy.' + kindOf(x)), kindOf(x) === 'untold' && judged(x) && t('report.strategy.untold_way')].filter(Boolean).join(I18N.zh ? '' : ' ');
  function opened(one, key, toned = true) {
    const x = one.tries.find((y) => y.trial === key);
    if (!x || waits(x)) return null;
    const short = kindOf(x) === 'short' ? note(say('too_short')) : UNTOLD.has(kindOf(x)) ? note(untoldOf(x)) : '', {value: v, error} = judged(x) ? Researches.tried(x.trial) : {}, body = ranks(x) ? short : !judged(x) ? broken(x) : error ? notRead(say('try_not_read'), error, '', btn(t('Try again'), 'researches-again')) : html`${short}${overOf(x) && note(overOf(x))}${onward(x, v)}${claimed(v)}${returns(x, v)}${byYear(v)}`;
    return {kind: stateOf(x), name: nameOf(x), measures: judged(x) || ranks(x) ? measures(x, v, toned) : [], body: html`${body}${toUse(x, v)}${changed(one, x, v)}${v ? html`${byMonth(x, v)}${lastBook(x, v)}` : ''}${x.failed ? html`${Panel.section(say('go_on'), toAsk(say('ask_again', {name: nameOf(x), id: x.trial.slice(-8)})), {ic: 'play'})}${others(one)}` : ''}`, aside: about(one, x, v || (ranks(x) ? Researches.tried(x.trial).value : null))};
  }
  /* What can be done with one that does not pass, before anything else of it: how far it is from passing, what holds it there and what
   * answers that, as its judge says them; and where a change takes a try, what to say in the conversation to go on with it. */
  function onward(x, v) {
    const told = v?.direction;
    if (!told?.in_words.length) return '';
    const held = Math.max(told.causes.length, 1), joined = (all) => html`<p class="page-said">${all.join(I18N.zh ? '' : ' ')}</p>`;
    const goes = told.changes.some((one) => one.tries) && toAsk(...[x.trial.slice(-8), x.trial].map((id) => say('onward_ask', {name: nameOf(x), id})));
    return Panel.section(say('go_on'), html`${told.short_by ? Board.led(say('short_by', {part: plain(told.short_by)})) : ''}${joined(told.in_words.slice(0, held))}${joined(told.in_words.slice(held))}${goes || ''}`, {ic: 'play'});
  }
  /* Where a publisher's figure went: from the return it was shown with to the one judged here, a row for each way it was run apart from
   * its judge, the last of them the judge's own. */
  function claimed(v) {
    const {yearly, priced_again: again} = v?.claim || {};
    if (yearly === undefined || !again) return '';
    const {steps, not_explained: rest, not_compared: apart = [], left_out: left = []} = again, judge = steps[0], rate = judge.basis_points_a_side, bps = fmt(rate, 0);
    const why = left.filter((one) => one.why === 'not_judged' || one.step === 'at_the_close'), shared = steps.find((one) => one.step === 'shared_days'), told = (key, slots) => t('report.strategy.claim_' + key, slots);
    const went = steps.slice(1).map((step, i) => ({name: step.step === 'its_costs' && rate === undefined ? say('claim_its_costs_native') : say('claim_' + step.step, {bps, first: step.first, last: step.last}) + (step.days_at_the_open ? told('open_days', {days: fmt(step.days_at_the_open, 0)}) : ''), change: step.step === 'shared_days' ? null : steps[i].yearly_return - step.yearly_return, after: steps[i].yearly_return}));
    /* A figure over days that were not all judged here is of another period: the gap is laid to no choice of days. */
    const rows = [...went, ...(rest === undefined ? [] : [{name: say('claim_not_explained'), change: -rest, after: steps.at(-1).yearly_return}])].reverse(), bar = Chart.cells(rows.map((row) => row.change || 0));
    const notes = [...(shared ? [told('shared_days', {days: apart.map((one) => told('stretch', one)).join(I18N.zh ? '、' : ', '), first: shared.first, last: shared.last, earned: plain(shared.yearly_return), listed: plain(shared.list)})] : []), ...why.map((one) => told('left_' + one.step, {rows: fmt(one.rows, 0)})), say('claim_no_verdict')];
    return Panel.section(say('claimed'), html`${Board.led(say('claim_to', {claimed: plain(yearly), left: plain(judge.yearly_return)}), say('claim_list', {list: plain(judge.list)}))}${DataTable.render('try-claimed', {label: say('claimed'), rows, key: (row) => row.name, plain: true,
      columns: [{key: 'name', word: say('claim_step'), say: (row) => row.name}, {key: 'change', word: say('claim_change'), width: 'bar', say: (row) => row.change === null ? '' : bar(row.change, html`<span class="${Board.toneOf(share(row.change))}">${share(row.change)}</span>`, row.change < 0 ? 'loss' : 'gain')}, {key: 'after', word: say('claim_after'), width: 'figures', say: (row) => plain(row.after)}]})}${notes.map((words) => html`<p class="page-note">${words}</p>`)}`, {ic: 'swap'});
  }
  /* One that passes today and does not run: what to say in the conversation to put it to work. What is copied has its whole id. */
  const toUse = (x, v) => v && !v.at_work && Researches.kindOf(x) === 'passed' ? Panel.section(say('use'), toAsk(...[x.trial.slice(-8), x.trial].map((id) => say('use_ask', {name: nameOf(x), id}))), {ic: 'play'}) : '';
  /* What the page of its work says of its tries: the best of them by its name, with its measures over its course beside its list. Of an
   * only try it is all that one opens to, with what it is. `leading` holds the same places while they are read. */
  const LED = 4, strip = (all) => Board.strip(all.map(([name, value, tone, note]) => ({name, value, tone, note})), say('best')), leading = () => ({body: Panel.section(say('best'), html`${strip(['excess', 't', 'sharpe', 'fall'].map((name) => [say(name)]))}${Board.held()}`)});
  const strongest = (one) => best(one, one.tries.filter((y) => judged(y) || ranks(y)));
  function led(one) {
    const x = strongest(one), gained = x && kindOf(x) === 'passed', only = one.tries.length === 1 && opened(one, one.tries[0].trial, gained); // what did not pass is no gain here
    if (only) return {body: html`${only.measures.length ? Panel.section(say('measures'), strip(only.measures)) : ''}${only.body}`, aside: only.aside.slice(1)};
    if (!x) return {};
    const {value: v, error} = judged(x) ? Researches.tried(x.trial) : {}, to = link(nameOf(x), 'portfolio-studies', 'text-btn', {goal: Researches.keyOf(one), card: x.trial, part: ''});
    return {body: Panel.section(say('best'), html`${strip(measures(x, v, gained).slice(0, LED))}${error ? notRead(say('try_not_read'), error, '', btn(t('Try again'), 'researches-again')) : v ? html`${aheadBy(x, v)}${lined(x, v, 'net', 'fall')}` : judged(x) ? Board.held() : ''}`, {said: html`${to}${stateOf(x)}`})};
  }
  /* Beside one that did not run, what its research has to show all the same: the strongest that were judged. */
  const THREE = 3;
  function others(one) {
    if (owed(one).length) return '';
    const rows = placedOf(one).sort((a, b) => scoreOf(b).score - scoreOf(a).score).slice(0, THREE);
    return rows.length ? Panel.section(say('others'), DataTable.render('try-others', {label: say('others'), rows, key: (x) => x.trial, open: true, plain: true, columns: [{key: 'name', word: say('name'), say: nameOf}, {key: 'state', word: say('ended'), width: 'state', say: stateOf},
      {key: 'excess', word: say('excess'), width: 'figures', say: Researches.excess}, {key: 't', word: say('t'), width: 'number', say: (x) => fmt(scoreOf(x).score, 2)}, {key: 'fall', word: say('fall'), width: 'number', least: 1, say: (x) => share(x.deepest_fall)}]}), {ic: 'lab'}) : '';
  }
  const note = (words) => html`<p class="try-note">${icon('warning')}<span>${words}</span></p>`;
  /* Why one did not run, in a sentence by what stopped it; the line its file stopped at is the agent's to read. */
  const STOPS = {strategy_failed: 'failed_line', strategy_answer_invalid: 'failed_answer', strategy_sells_short: 'failed_short', strategy_borrows: 'failed_borrowed', strategy_memory: 'failed_room', strategy_no_room: 'failed_room', strategy_too_slow: 'failed_time', strategy_unanswered: 'failed_ended'};
  const whyNot = ({failed}) => failed ? say(STOPS[failed.code.split('.').at(-1)] || 'failed_reach') : '', broken = (x) => x.failed ? Panel.section(say('why_not'), html`<p>${whyNot(x)}</p>`, {ic: 'info'}) : '';

  /* A book's figures, each with how it is said. */
  const times = (value) => say('times', {n: fmt(value, 1)}), two = (value) => fmt(value, 2);
  const FIGURES = {yearly: ['yearly_return', plain], rough: ['yearly_volatility', plain], sharpe: ['sharpe', two], fall: ['deepest_fall', share], traded: ['traded_a_year', times], cost: ['costs_a_year', (value) => plain(value, 2)], names: ['names_held', (value) => fmt(value, 0)], largest: ['largest_name', plain], cash: ['cash', plain]};
  const figure = (book, name) => { const [key, how] = FIGURES[name]; return book?.[key] === undefined ? '' : how(book[key]); };
  const showsCash = (v) => v?.strategy?.cash > 0.1;
  const rankOf = (x) => ranks(x) ? fmt(x.measure.value, 3) : '';
  /* Its measures: what it earned over its list, or how a model ranked, how sure that is, and its risk and its trading, each beside the list's own. */
  /* `toned`: whether an excess has the colour of a gain or a loss. */
  function measures(x, v, toned = true) {
    const {score, today} = scoreOf(x), own = (name) => v ? figure(v.strategy, name) : judged(x) ? Board.bar() : '', its = (name) => { const said = figure(v?.list, name); return said && say('list_has', {value: said}); }, cost = figure(v?.strategy, 'cost');
    return [[say('excess'), Researches.excess(x, toned), '', Researches.years(x.from, x.to)], ['IC', rankOf(x), '', Researches.years(x.from, x.to)], [say('t'), score === undefined ? '' : two(score), '', say('mark_now', {mark: two(today)})], [say('sharpe'), own('sharpe'), '', its('sharpe')], [say('fall'), share(x.deepest_fall), '', its('fall')], [say('traded'), own('traded'), '', cost && say('costs_it', {value: cost})]].filter(([, value]) => !isBlank(value));
  }
  /* Its course and its list's over the days it was judged on, with how far each stood below its own peak under them. */
  function returns(x, v) {
    const name = t('workbench.page.strategies_returns');
    if (!v) return Panel.section(name, Board.held(), {ic: 'rise'});
    const draws = Board.choose(say('picture_of'), 'tries-draws', S.draws, ['net', 'excess'].map((one) => [one, t('workbench.page.strategies_' + one)]));
    return Panel.section(name, html`${aheadBy(x, v)}${lined(x, v, S.draws, 'fall')}`, {ic: 'rise', tools: draws});
  }
  /* How far ahead of its list it was in each of `rows`: in how many, and the farthest either way. */
  const aheadOf = (rows, nameOf) => rows.map((row) => ({...row, name: nameOf(row), ahead: Chart.ahead(row.strategy, row.list)}));
  function ledBy(rows, key) {
    if (!rows.length) return '';
    const most = rows.reduce((a, b) => b.ahead > a.ahead ? b : a), least = rows.reduce((a, b) => b.ahead < a.ahead ? b : a);
    return Board.led(say(key, {n: count(rows.filter((row) => row.ahead > 0).length), all: count(rows.length)}), rows.length > 1 ? say('most_least', {most: share(most.ahead), best: most.name, least: share(least.ahead), worst: least.name}) : '');
  }
  function byYear(v) {
    if (!v) return Panel.section(say('by_year'), Board.held(), {ic: 'calendar'});
    const rows = aheadOf(v.years, (row) => String(row.year)), bar = Chart.cells(rows.map((row) => row.ahead)), most = rows.filter((row) => 2 * row.sessions >= Researches.WHOLE_YEAR);
    const book = (key, word, width = 'number') => ({key, word, width, say: (row) => share(row[key])});
    return Panel.section(say('by_year'), html`${ledBy(most, 'years_ahead')}${DataTable.render('try-years', {label: say('by_year'), rows, key: (row) => row.name, plain: true,
      columns: [{key: 'name', word: say('year'), width: 'date', say: Researches.yearOf}, {key: 'ahead', word: say('ahead'), width: 'bar', say: (row) => bar(row.ahead, html`<span class="${Board.toneOf(share(row.ahead))}">${share(row.ahead)}</span>`, row.ahead < 0 ? 'loss' : 'gain')}, book('strategy', say('it')), book('list', say('its_list'), 'figures')]})}`, {ic: 'calendar', n: rows.length});
  }
  /* The idea in its own words and the try it was changed from, then every figure before the change and after it, with the list's. */
  function changed(one, x, v) {
    const from = one.tries.find((y) => y.trial === x.changed_from), old = from && judged(from) ? Researches.tried(from.trial).value : null, own = (y, of) => y && (judged(y) || ranks(y)) ? of(y) : '';
    if (!x.idea && !from) return '';
    const own2 = [[say('excess'), Researches.excess], ['IC', rankOf], [say('t'), (y) => two(scoreOf(y).score)]].map(([name, of]) => ({name, was: own(from, of), now: own(x, of), list: ''}));
    const rows = [...own2, ...Object.keys(FIGURES).filter((name) => name !== 'cash' || showsCash(v)).map((name) => ({name: say(name), was: figure(old?.strategy, name), now: figure(v?.strategy, name), list: figure(v?.list, name)}))].filter((row) => !isBlank(row.was) || !isBlank(row.now));
    const column = (key, word, sum = '') => ({key, word, sum, width: 'figures', say: (row) => row[key]});
    return Panel.section(say(from ? 'what_changed' : 'idea'), html`${x.idea ? html`<p>${x.idea}</p>` : ''}${from ? html`<p class="page-note">${say('changed')} ${waits(from) ? nameOf(from) : btnAttrs(nameOf(from), 'card', from.trial, 'text-btn')}</p>` : ''}
      ${rows.length ? DataTable.render('try-changed', {label: say('what_changed'), rows, key: (row) => row.name, plain: true, columns: [{key: 'name', word: say('measure'), say: (row) => row.name}, from && column('was', say('before')), (judged(x) || ranks(x)) && column('now', say('it')), column('list', say('its_list'))].filter(Boolean)}) : ''}`, {ic: 'branch'});
  }
  /* How its months fall by how far ahead of its list each was; a few months say nothing of it. */
  const MONTHS = 12;
  function byMonth(x, v) {
    const rows = aheadOf(v.months, (row) => row.month);
    return rows.length < MONTHS ? '' : Panel.section(say('by_month'), html`${ledBy(rows, 'months_ahead')}${Chart.falls('try-months:' + x.trial, {values: rows.map((row) => row.ahead), label: say('by_month'), counted: say('months')})}`, {ic: 'bars'});
  }
  /* What it held once its last day was filled, the largest first: ten, and every one of them on request. */
  const TEN = 10;
  function lastBook(x, {last_book: {names, cash, session}}) {
    if (!names.length) return '';
    const whole = S.whole === x.trial, bar = Chart.cells(names.map((row) => row.weight)), ten = names.slice(0, TEN).reduce((all, row) => all + row.weight, 0);
    return Panel.section(say('last_book'), html`${Board.led(say('ten_hold', {n: count(Math.min(TEN, names.length)), part: plain(ten)}), [dayOf(session), say('in_cash', {part: plain(cash)})].join(' \u00b7 '))}${DataTable.render('try-held', {label: say('last_book'), rows: whole ? names : names.slice(0, TEN), key: (row) => row.listing_id, plain: true,
      columns: [{key: 'name', word: LiveToday.say('company'), say: LiveToday.company}, {key: 'sector', word: LiveToday.say('sector'), say: (row) => LiveToday.sectorWord(row.sector)}, {key: 'weight', word: LiveToday.say('weight'), width: 'bar', say: (row) => bar(row.weight, plain(row.weight))}]})}`,
      {ic: 'pie', n: names.length, tools: names.length > TEN ? btn(say(whole ? 'the_largest' : 'every_one', {n: count(whole ? TEN : names.length)}), 'try-whole', whole ? '' : x.trial, 'text-btn') : ''});
  }
  /* What it adds to the files tested before it, and the ones that had shown most of its excess: a try of this research opens. */
  const LEFT = 'report.strategy.prior_left_out';
  function leftOut({left_out: out, left_out_files: files = []}) {
    if (!out) return '';
    const more = out - files.length, names = [...files.map(({name}) => name), ...(more ? [t('report.strategy.prior_more', {count: count(more)})] : [])];
    return t(files.length ? LEFT + '_named' : LEFT, {count: count(out), names: names.join(I18N.zh ? '\u3001' : ', ')});
  }
  /* What a passed try is better than: it is read with its word wherever that stands, since the mark counts every version tested to this day and its word stands over those it was set against alone. */
  function overOf(x) {
    if (kindOf(x) !== 'passed' || !judged(x)) return '';
    const files = x.set_against?.files;
    return files === undefined ? t('report.strategy.prior_untested') : files ? t('report.strategy.prior_over', {count: count(files)}) : t('report.strategy.prior_over_list');
  }
  function beside(one, v) {
    if (!v) return [];
    if (!v.before_it) return [[say('own'), html`<small>${say('not_asked')}</small>`]];
    const {yearly, error, against, days, shown_by: shown} = v.before_it, out = leftOut(v.before_it), short = out ? html`<small>${out}</small>` : '';
    if (!against) return out ? [[say('own'), short]] : [];
    const named = ({trial, name, better, yearly: part}) => html`<span>${one.tries.some((y) => y.trial === trial) ? btnAttrs(name, 'card', trial, 'text-btn') : name} <span class="num">${share(part)}</span></span>${better ? html`<small>${say('shown_better')}</small>` : ''}`;
    return [[say('own'), html`<span class="num" data-tip="${say('own_tip')}" tabindex="0">${say('own_error', {value: share(yearly), error: plain(error)})}</span><small>${say('own_of', {n: count(against)})}</small>${days ? html`<small>${say('own_days', {days: count(days)})}</small>` : ''}${short}`],
      ...(shown.length ? [[say('shown_by'), html`${shown.map((one) => html`<div>${named(one)}</div>`)}`]] : [])];
  }
  /* What it is: its id, when it was asked for, over which companies and days and at what cost; how it trades; and how it was judged,
   * by the mark of the day and by the one that every try since has raised. */
  function about(one, x, v) {
    const {mark, today} = scoreOf(x), {says} = v || {}, held = (rows) => rows.filter(([, value]) => !isBlank(value));
    const stood = (word, of, tries) => { const kind = Researches.endedAs(word); return html`${Board.state(kind, t('workbench.page.judged_' + kind))}${of === undefined ? '' : html`<small>${[say('mark', {mark: two(of)}), tries].filter(Boolean).join(' \u00b7 ')}</small>`}`; };
    return [
      {title: say('about'), rows: held([[t('workbench.page.record_id'), hashCell(x.trial, Infinity)], [say('at'), exactly(x.asked_at)], [say('claim_source'), v?.claim && html`${v.claim.source}${v.claim.public ? html`<small>${say('claim_public', {day: dayOf(v.claim.public)})}</small>` : ''}`], [t('workbench.page.record_list'), v?.judged_on ? v.judged_on.replace(/^names: /, '') : Window.listsNow().name], [say('span'), x.from && html`<span data-tip="${t('workbench.page.judged_span', {from: x.from, to: x.to})}">${Researches.months(x.from, x.to)}</span>${Researches.biased(x).map((word) => html`<small>${word}</small>`)}`]])},
      {title: say('trades'), rows: held([[say('costs'), v?.basis_points_a_side ? say('a_side', {n: fmt(v.basis_points_a_side, 0)}) : ''], [say('parts'), says?.parts > 1 ? say('in_parts', {n: count(says.parts)}) : ''], [say('names'), figure(v?.strategy, 'names')], [say('largest'), figure(v?.strategy, 'largest')], [say('most'), says?.largest_name ? plain(says.largest_name, 0) : ''], [say('cash'), showsCash(v) ? figure(v.strategy, 'cash') : '']])},
      {title: say('verdict'), rows: judged(x) || ranks(x) ? held([[say('then'), stood(x.word, mark)], [say('now'), stood(x.word_today, today, t('workbench.page.tries_of_all', {n: count(one.files_tried_in_all)}))]]) : []},
      {title: say('earlier'), rows: judged(x) ? beside(one, v) : []},
      Researches.robust(v || undefined),
    ];
  }

  /* ---- the page ---- */
  function page() {
    const head = objectHead(t(dockWord('portfolio-studies')), '', '', '', [], {plain: true}), {value, error} = Researches.all(), again = btn(t('Try again'), 'researches-again');
    if (error) return html`${head}${notRead(say('not_read'), error, '', again)}`;
    if (!value) return html`${head}<div class="page-column">${Board.title()}${figures()}${Board.card('t', {name: say('picture')}, Board.held())}${table()}</div>`;
    const row = chosen(value.researches);
    if (!row) return html`${head}<div class="page-column">${emptyState(say('none'), '', 'page-empty', '', {ic: 'rise', ask: say('none_ask')})}</div>`;
    const read = Researches.one(Researches.keyOf(row)), one = read.value;
    Panel.follow({tables: ['tries'], read: (key) => one && opened(one, key)});
    return html`${head}<div class="page-column">${Researches.heading(titleOf(row), {question: row.question, at: row.asked_at, goal: row.goal_id})}${figures(row, one)}${one ? picture(one, among(kindIn(one.tries))) : row.best && !read.error ? Board.card('t', {name: say('picture')}, Board.held()) : ''}${table(value.researches, row, one)}${read.error ? notRead(say('not_read'), read.error, '', again) : ''}${ideas(one)}</div>`;
  }
  /* The first page's card: the research tried last that has a try with a t value, how many of its tries pass, and its
   * picture. `way` gives the way to a research's page. */
  function card(way) {
    const {value, error} = Researches.all(), row = value && newest(value.researches), at = {name: t(dockWord('portfolio-studies'))};
    if (error) return Board.card('tries', at, notRead(say('not_read'), error));
    if (!row) return '';
    const goal = Researches.keyOf(row), {value: one} = Researches.one(goal), own = one && drawn(one, {away: 'first'});
    const top = one && !own && best(one), said = top ? stood(one, top) : null, body = own || (said ? html`<p>${said.value} ${said.note}</p>` : one || !row.best ? '' : Board.held());
    return Board.card('tries', {...at, value: titleOf(row), note: Researches.tally(row.tried, row.passed_today), tools: way(goal)}, body);
  }
  const set = (name) => (value) => { S[name] = value; patchMain(); };
  /* A dot of the first page's picture: its research, with the try opened. */
  const lead = (value) => { const [goal, card] = value.split(':'); navigate('portfolio-studies', {goal, card}); };
  return {shows, page, card, lead, led, strongest, leading, roads, whyNot, opened, titleOf, INKS, goal: () => Researches.keyOf(chosen(Researches.all().value.researches)), show: set('kind'), draws: set('draws'), whole: set('whole'), choose: (goal) => { replaceHash({goal, card: '', part: ''}); patchMain(); }};
})();

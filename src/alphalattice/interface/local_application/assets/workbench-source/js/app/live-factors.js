/* Which factors still tell the returns that follow: one finished study at a time (`/api/workbench/factors`). A picture of every
 * factor's t value and spread, with the mark the correction for all of them asks for: what holds stands past it. Then the
 * table of them, and each factor opened in the panel: its results, then what is known of its limits; what it measures and
 * where it comes from stand beside them. The study's own page keeps its address (`study`). */
const LiveFactors = (() => {
  const S = {kind: ''}, say = (key, slots) => t('workbench.page.factor_' + key, slots), tried = (key, slots) => t('workbench.page.tries_' + key, slots), share = (part) => Researches.share(part, 2); // what a few days bring is hundredths of a percent
  const shows = () => app.page === 'factor' && !hashParams().get('study');

  /* ---- a factor in words ---- */
  /* What the Host says of a factor the product computes: its family, and the paper it comes from or the person it is named after. */
  const from = (x) => S.sources?.factors[x.factor] || {}, worded = (x) => catalogWord('workbench.page.factor_name_' + x.factor), nameOf = (x) => worded(x) ? say('name_' + x.factor) : x.factor.replaceAll('_', ' '), // one with no name here goes by the one it was given
    familyOf = (x) => from(x).family ? say('family_' + from(x).family) : '';
  /* A paper by its authors and year, opened at its DOI. */
  function paper(key) {
    const {by, doi} = S.sources.papers[key], cut = by.lastIndexOf(' ') + 1;
    return html`<a class="factor-paper" href="${S.sources.papers_at}${doi}" target="_blank" rel="noopener noreferrer">${by.slice(0, cut)}<span>${by.slice(cut)}${icon('arrow')}</span></a>`;
  }
  const wordOf = (x) => t('workbench.page.judged_' + x.state), stateOf = (x) => Board.state(x.state, wordOf(x));
  const number = (value, places) => value == null ? '' : fmt(value, places), rise = (part) => part == null ? '' : html`<span class="${Board.toneOf(share(part))}">${share(part)}</span>`;
  const titleOf = (study) => study.title || say('untitled', {day: dayOf(study.ended_at)});
  const counted = (key, x) => t('workbench.page.factor_' + key, {n: count(x.horizon)}), each = (x) => counted('each', x);

  /* The factors of one choice: those the study was asked about, every one, or those that ended one way. */
  const ENDED = ['passed', 'untold', 'failed', 'short'], RARE = new Set(['untold', 'short']), KINDS = {asked: (one) => one.asked, all: () => true, ...Object.fromEntries(ENDED.map((state) => [state, (one) => one.state === state]))};
  const kindIn = (x) => S.kind && x.factors.some(KINDS[S.kind]) ? S.kind : some(x) ? 'asked' : 'all';

  /* ---- the study in figures ---- */
  /* A study is asked about some factors and tests every one its input holds, since the mark is raised for them all: the
   * figures count those it tested, and the strongest is one it was asked about. */
  const some = (x) => x.factors.some((one) => !one.asked);
  function figures(study, x, away = false) {
    const best = x.factors.find((one) => one.asked && one.t != null), open = away ? link(nameOf(best || {}), 'factor', 'table-open', {test: x.study, card: best?.factor, part: ''}) : btnAttrs(nameOf(best || {}), 'card', best?.factor, 'table-open');
    return Board.strip([
      {name: say('tested'), value: count(x.tested), note: [some(x) && say('asked', {n: count(study.factors)}), counted('ahead', x)].filter(Boolean).join(' \u00b7 ')},
      best && {name: say(some(x) ? 'best_asked' : 'best'), value: open, note: `${tried('t')} ${number(best.t, 2)}`, tip: say('t_tip', {n: count(x.tested)})},
      best && {name: say('ic'), value: number(best.ic, 3), note: html`<span class="hint" data-tip="${unread(x)}" tabindex="0">${Researches.span(x, Researches.years)}</span>`, tip: say('ic_tip')},
      best && {name: say('spread'), value: share(best.spread), tone: Board.toneOf(share(best.spread)), note: each(x), tip: say('spread_tip')},
    ], titleOf(study));
  }

  const waiting = () => Board.strip(['tested', 'best', 'ic', 'spread'].map((name) => ({name: say(name)})), say('picture'));
  /* Why it ends before today: the last year is sealed for one last test, and what lies before it and makes no whole year is
   * in no span. */
  const APART = 31 * 864e5, unread = (x) => say(Date.parse(x.sealed_from) - Date.parse(x.to) > APART ? 'sealed_between' : 'sealed', {to: Researches.month(x.to), from: Researches.month(x.sealed_from)});

  /* ---- the picture ---- */
  /* The factors that have a dot, the highest t value first; and those of them that are blue and named: of the ones shown the highest,
   * and the few after it that come at least half the way to the mark. */
  const NAMED = 5, placedOf = (x) => x.factors.filter((one) => one.t != null && one.spread != null).sort((a, b) => b.t - a.t);
  const nearest = (x, shown) => new Set(placedOf(x).filter(shown).slice(0, NAMED).filter((one, i) => !i || one.t >= x.needed / 2));
  /* Each factor by how sure its effect is and how much it separates, and the line it has to pass; those that are not shown are
   * a lighter grey. `away`: another page's picture, whose dots lead to the factor on this one. */
  function drawn(x, {shown = KINDS.asked, away = false} = {}) {
    const placed = placedOf(x), near = nearest(x, shown);
    if (!placed.length) return '';
    const dot = (one) => ({key: away ? `${x.study}:${one.factor}` : one.factor, name: nameOf(one), x: one.t, y: one.spread, kind: near.has(one) ? 'lead' : shown(one) ? 'shown' : '', told: near.has(one) ? `${nameOf(one)} ${number(one.t, 2)}`.replace('\uff09 ', '\uff09') : '', faded: !shown(one), said: [[tried('ended'), wordOf(one)], [tried('t'), number(one.t, 2)], [say('spread'), share(one.spread)]]});
    return Chart.points({label: say('picture'), rows: placed.map(dot), x: {name: tried('t')}, y: {name: say('spread_over', {each: each(x)}), words: Chart.parts}, mark: {value: x.needed, name: tried('mark_now', {mark: number(x.needed, 2)})}, act: away ? 'factors-open' : 'card'});
  }
  /* Its card opens with how many passed, or on a list that cannot tell how many would have, and how the highest stands to the mark. */
  const untold = (x) => x.factors.filter(KINDS.untold).length;
  const stood = (x) => [untold(x) ? t('workbench.page.judged_untold_n', {n: count(untold(x))}) : say('passed', {n: count(x.passed)}), say('stands', {mark: number(x.needed, 2), most: number(placedOf(x)[0].t, 2)})];
  function picture(x, shown) {
    const own = drawn(x, {shown}), [value, note] = own ? stood(x) : [];
    return own && Board.card('t', {name: say('picture'), ic: 'bars', value, note}, own);
  }
  /* What the page of the work that asked for the study says of it: its measures over the picture, one of that page's parts.
   * `unread`: its results are kept and cannot be read. How many passed is that page's own answer, so the picture says how many came
   * at least half the way to the mark. */
  function led(study, x, unread = null) {
    if (unread) return {body: Panel.section(say('picture'), Board.none(html`<p>${say('results_not_read')}</p>`, true), {ic: 'bars'})};
    const own = x && drawn(x, {shown: KINDS.asked, away: true}), way = study && link(say('all', {n: count(x.tested)}), 'factor', 'text-btn', {test: x.study, card: '', part: ''});
    return {body: Panel.section(say('picture'), !x ? html`${waiting()}${Board.held()}` : html`${figures(study, x, true)}${own && html`${Board.led(say('near', {n: count(placedOf(x).filter((one) => one.t >= x.needed / 2).length)}), stood(x)[1])}${own}`}`, {ic: 'bars', tools: way})};
  }

  /* ---- the table ---- */
  /* The studies, one of them in view: `study` is none where that one is no longer among them. */
  const chooser = (studies, study) => studies.length > (study ? 1 : 0) ? picker('factorStudy', studies.map((one) => ({value: one.study, title: titleOf(one), meta: `${t('workbench.page.factor_count', {n: count(one.factors)})} \u00b7 ${counted('ahead', one)}`})), {action: 'factor-study', selected: study?.study || '', label: say('study')}) : '';
  /* `x` is the test of the study in view; without it the table holds its place while they are read. */
  function table(studies = [], study = null, x = null) {
    const rows = x?.factors, n = (kind) => rows?.filter(KINDS[kind]).length, kind = x ? kindIn(x) : 'all';
    const kinds = Board.choose(tried('ended'), 'factors-show', kind, [...(x && some(x) ? [['asked', say('asked_about'), n('asked')]] : []), ['all', tried('all'), n('all')], ...ENDED.filter((state) => !RARE.has(state) || n(state)).map((state) => [state, t('workbench.page.judged_' + state), n(state)])]);
    const columns = [
      {key: 'name', word: say('factor'), say: nameOf},
      {key: 'family', word: say('family'), least: 1, width: 'state', say: (one) => Board.kind('family', from(one).family || 'own'), by: familyOf},
      {key: 'state', word: tried('ended'), width: 'state', say: stateOf, by: (one) => -ENDED.indexOf(one.state)},
      {key: 't', word: tried('t'), width: 'number', say: (one) => number(one.t, 2), by: (one) => one.t},
      {key: 'ic', word: say('ic'), width: 'number', say: (one) => number(one.ic, 3), by: (one) => one.ic},
      {key: 'recent', word: say('recent'), width: 'figures', sum: rows?.length ? say('since', {month: Researches.month(rows[0].spans.at(-1).from)}) : '', least: 1, off: true, say: (one) => number(one.spans.at(-1).ic, 3), by: (one) => one.spans.at(-1).ic},
      {key: 'spread', word: say('spread'), width: 'figures', least: 1, say: (one) => rise(one.spread), by: (one) => one.spread},
      {key: 'better', word: say('better'), least: 2, off: true, width: 'date', say: (one) => say('better_' + one.better)},
    ];
    const near = x ? nearest(x, KINDS[kind]) : new Set(), looks = {word: say('look'), of: (one) => `${nameOf(one)} ${familyOf(one)}`};
    return DataTable.render('factors', {label: say('factor'), rows: rows && rows.filter(KINDS[kind]), key: (one) => one.factor, columns, order: ['t'], unit: say('unit'), lead: html`${study ? chooser(studies, study) : ''}${kinds}`, find: looks, open: true, ink: (one) => near.has(one) ? 'var(--line-ink)' : 'var(--muted)', empty: html`<p class="page-none">${say('no_such')}</p>`});
  }

  /* ---- one factor, opened ---- */
  const held = (rows) => rows.filter(([, value]) => !isBlank(value));
  /* How it is worked out: the product's own in words, by its name and the days it looks back over, and one of the workspace's as its
   * author wrote it. */
  const FORM = /^(.*?)_(\d+)(?:_|$)/;
  function worked(one) {
    const [, stem, n] = FORM.exec(one.factor) || [null, one.factor, ''];
    return worded(one) ? say('how_' + stem, {n}) : Researches.factor(one.factor).value?.formula || '';
  }
  /* What it measures and how, and where it comes from. */
  function about(one) {
    const {paper: own, person, origin} = from(one);
    return held([[say('measures'), worded(one) && say('says_' + one.factor)], [say('how'), worked(one)], [say('source'), own ? paper(own) : person || origin && say('origin_' + origin)]]);
  }
  /* What is known of its limits, in the words of the entry that covers it, each with its papers; and what a published one earns
   * afterwards. */
  function limits(one) {
    const {known, paper: own} = from(one), said = known ? [...S.sources.known[known], own && S.sources.published].filter(Boolean) : [];
    return said.length ? Panel.section(say('known'), said.map((x) => html`<p class="factor-known">${I18N.zh ? x.zh : x.en}${x.by.map((by) => html` ${paper(by)}`)}</p>`), {ic: 'info'}) : '';
  }
  /* Its study's days, one span after another: how well it ranked the companies in each, and what the highest tenth came to over the
   * lowest. */
  function byYear(one, x) {
    const rows = one.spans.filter((span) => span.spread != null).map((span) => ({...span, name: Researches.months(span.from, span.to)})), [ic, spread] = ['ic', 'spread'].map((key) => Chart.cells(rows.map((row) => row[key])));
    if (!rows.length) return '';
    const kind = (value) => value < 0 ? 'loss' : 'gain', most = rows.reduce((a, b) => b.spread > a.spread ? b : a), least = rows.reduce((a, b) => b.spread < a.spread ? b : a);
    return Panel.section(tried('by_year'), html`${Board.led(say('course_up', {n: count(rows.filter((row) => row.spread > 0).length), all: count(rows.length)}), rows.length > 1 ? tried('most_least', {most: share(most.spread), best: Researches.month(most.from), least: share(least.spread), worst: Researches.month(least.from)}) : '')}${DataTable.render('factor-spans', {label: tried('by_year'), rows, key: (row) => row.from, plain: true, columns: [
      {key: 'name', word: tried('span'), width: 'wide', say: (row) => row.name}, {key: 'ic', word: say('ic'), width: 'bar', say: (row) => ic(row.ic, number(row.ic, 3))}, {key: 'spread', word: say('spread'), sum: each(x), width: 'bar', say: (row) => spread(row.spread, rise(row.spread), kind(row.spread))}]})}`, {ic: 'calendar', n: rows.length});
  }
  /* The companies it puts first and last on the newest day it holds, first the end that did better, with a mark on those the book
   * holds. Where its values are all very small, the head says what they are counted in. */
  const RAISED = [...'\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079'], small = (n) => `10\u207b${[...String(n)].map((digit) => RAISED[digit]).join('')}`;
  function written(values) {
    const top = Math.max(...values.map(Math.abs)), tiny = top && top < 0.001 ? Math.ceil(-Math.log10(top)) : 0, large = new Intl.NumberFormat(I18N.locale, {notation: 'compact', maximumSignificantDigits: 3});
    return {unit: tiny ? '\u00d7 ' + small(tiny) : '', say: (value) => top >= 1e5 ? large.format(value) : fmt(value * 10 ** tiny, 10 * top >= 100 ? 1 : 3)};
  }
  function ends(one) {
    const {value: v, error} = Researches.factor(one.factor), title = say('ends');
    if (error && !v) return Panel.section(title, notRead(say('ends_not_read'), error, '', btn(t('Try again'), 'researches-again')), {ic: 'list'});
    if (!v) return Panel.section(title, Board.held(), {ic: 'list'});
    if (!v.session) return '';
    const mine = new Set((Data.today().value?.holdings || []).filter((row) => row.move !== 'exited').map((row) => row.ticker)), [first, last] = one.better === 'low' ? [v.lowest, v.highest] : [v.highest, v.lowest], n = (rows) => count(rows.filter((row) => mine.has(row.ticker)).length), how = written([...first, ...last].map((row) => row.value));
    const side = (id, word, rows) => DataTable.render(id, {label: word, rows, key: (row) => row.ticker, plain: true, columns: [{key: 'name', word, width: 'rest', say: (row) => html`<span class="factor-stands"><span>${LiveToday.company(row)}</span>${mine.has(row.ticker) ? html`<span class="kind is-blue"><span>${say('is_held')}</span></span>` : ''}</span>`}, {key: 'value', word: say('value'), sum: how.unit, width: 'number', say: (row) => how.say(row.value)}]});
    return Panel.section(title, html`${Board.led(mine.size ? say('ends_held', {first: n(first), last: n(last), n: count(first.length)}) : say('ends_first', {name: first[0].name}), say('ends_of', {day: v.session, n: count(v.companies)}))}<div class="factor-ends">${side('factor-first', say('ends_top'), first)}${side('factor-last', say('ends_bottom'), last)}</div>`, {ic: 'list'});
  }
  /* The factors that rank the companies much as it does, each opened by its name. */
  function alike(one, x) {
    const rows = x.factors.filter((other) => one.alike.includes(other.factor));
    return rows.length ? Panel.section(say('alike'), DataTable.render('factor-alike', {label: say('alike'), rows, key: (other) => other.factor, open: true, plain: true, columns: [{key: 'name', word: say('factor'), say: nameOf}, {key: 't', word: tried('t'), width: 'number', say: (other) => number(other.t, 2)}, {key: 'ic', word: say('ic'), width: 'number', say: (other) => number(other.ic, 3)}, {key: 'spread', word: say('spread'), width: 'figures', say: (other) => rise(other.spread)}]}), {ic: 'nodes', n: rows.length}) : '';
  }
  /* The models that take it, with its place among what each learned from and how much of the gain it brought. */
  function used(one) {
    const rows = (Researches.models().value?.models || []).map((model) => { const all = model.leans || [], at = all.findIndex((x) => x.factor === one.factor); return at >= 0 && {...model, at: at + 1, of: all.length, share: all[at].share}; }).filter(Boolean);
    if (!rows.length) return '';
    const bar = Chart.cells(rows.map((row) => row.share)), first = rows.reduce((a, b) => b.share > a.share ? b : a);
    return Panel.section(say('used'), html`${Board.led(say('used_most', {part: Researches.plain(first.share)}), first.name)}${DataTable.render('factor-used', {label: say('used'), rows, key: (row) => row.name, plain: true, columns: [{key: 'name', word: t(dockWord('models')), say: (row) => row.name}, {key: 'at', word: say('place'), width: 'number', say: (row) => `${count(row.at)} / ${count(row.of)}`}, {key: 'share', word: say('gain'), width: 'bar', say: (row) => bar(row.share, Researches.plain(row.share))}]})}`, {ic: 'layers', n: rows.length});
  }
  function opened(x, key, study) {
    const one = x.factors.find((y) => y.factor === key);
    if (!one) return null;
    const measures = held([[tried('t'), number(one.t, 2), '', tried('mark', {mark: number(x.needed, 2)})], [say('ic'), number(one.ic, 3)], [say('spread'), rise(one.spread), '', one.spread_t == null ? '' : `t ${number(one.spread_t, 2)}`], [say('hit'), Researches.plain(one.hit_rate, 0)], [say('q'), number(one.q, 3)]]);
    return {kind: Board.kind('family', from(one).family || 'own'), name: nameOf(one), state: stateOf(one), measures, body: html`${one.state === 'untold' ? html`<p>${t('report.strategy.untold')}</p>` : ''}${byYear(one, x)}${limits(one)}${ends(one)}${alike(one, x)}${used(one)}`,
      aside: [{title: say('about'), rows: about(one)}, {title: say('this_test'), rows: held([[say('better'), say('better_' + one.better)], [tried('span'), html`${Researches.months(x.from, x.to)}${Researches.biased(x).map((word) => html`<small>${word}</small>`)}`], [say('looks'), counted('ahead', x)], [say('tested'), count(x.tested)], [say('from_work'), study?.goal_id ? link(titleOf(study), 'requests', 'text-btn', {card: study.goal_id, part: ''}) : '']])}]};
  }

  /* ---- the page ---- */
  function page() {
    const head = objectHead(t(dockWord('factor')), '', '', '', [], {plain: true, views: ''}), {value, error} = Researches.factors(hashParams().get('test')), again = btn(t('Try again'), 'researches-again');
    if (error) return html`${head}${notRead(say('not_read'), error, '', again)}`;
    if (!value) return html`${head}<div class="page-column">${Board.title()}${waiting()}${Board.card('t', {name: say('picture'), ic: 'bars'}, Board.held())}${table()}</div>`;
    const {studies, test: x, running, unread = null, lost = []} = value, study = studies.find((one) => one.study === (x?.study || unread?.task_id)), apart = Board.lost(lost.filter((one) => one.task_id !== unread?.task_id)), choice = unread ? chooser(studies, study) : '';
    S.sources = value.sources;
    if (unread) return html`${head}<div class="page-column">${study ? Researches.heading(titleOf(study), {question: study.question, at: study.ended_at, goal: study.goal_id}) : ''}${notRead(say('results_not_read'), {body: unread}, '', again)}${choice ? html`<div class="table-controls">${choice}</div>` : ''}${apart}</div>`;
    if (!study) return html`${head}${apart}${emptyState(running ? say('under_way') : say('none'), '', 'page-empty', '', {ic: 'bars', ask: running ? '' : say('none_ask')})}`;
    Panel.follow({tables: ['factors'], read: (key) => opened(x, key, study)});
    return html`${head}<div class="page-column">${Researches.heading(titleOf(study), {question: study.question, at: study.ended_at, goal: study.goal_id})}${figures(study, x)}${picture(x, KINDS[kindIn(x)])}${table(studies, study, x)}${apart}</div>`;
  }
  const lead = (value) => { const [test, card] = value.split(':'); navigate('factor', {test, card}); };
  return {shows, page, led, nameOf, worked, lead, show: (kind) => { S.kind = kind; patchMain(); }, choose: (test) => { replaceHash({test, card: ''}); patchMain(); }};
})();

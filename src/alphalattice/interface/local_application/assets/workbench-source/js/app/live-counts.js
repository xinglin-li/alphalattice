/* How the agents' work went, a page of figures beside each of two lists: beside the record the works (`work-counts`), beside the
 * shelf the calls of each tool (`tool-counts`), over the last days or all of them. A refusal that kept a rule, a call whose fields
 * were wrong, one that passed on another try and a finished work are four counts, and no page makes one rate of them. Every figure
 * leads to what it counts: a bar to its day or its work, a reason to the step it was met on. Of too few calls or works, which the
 * Host judges, no chart is drawn and no middle told: the counts stand alone, and the works by their names. */
const LiveCounts = (() => {
  const WORKS = 'work-counts', TOOLS = 'tool-counts', SPANS = ['7', '28', 'all'], LAST = 40, asked = (key) => hashParams().get(key) || '';
  const say = (key, slots) => t('workbench.page.counts_' + key, slots), shows = () => [WORKS, TOOLS].includes(app.page);
  const span = () => SPANS.includes(asked('span')) ? asked('span') : '28', took = (seconds) => seconds === null ? '' : durationText(1000 * seconds);
  const choose = () => html`<div class="table-controls">${Board.choose(say('span'), 'counts-span', span(), SPANS.map((key) => [key, say('span_' + key)]))}</div>`;
  const column = (key, more) => ({key, word: say(key), ...more}), held = (n) => n ? html`<span class="num">${count(n)}</span>` : '';
  const kindOf = (kind) => t('report.entry.kind.' + kind), work = (id, step = '') => ({page: 'requests', extra: {card: id, part: step && 'steps', step}});

  /* ---- the calls of tools ---- */
  /* What each count is stands under the pointer. A kind of refusal that was never met has no place, but the two a reader asks for. */
  function figures(x) {
    const left = [x.unfinished && say('unfinished', {n: count(x.unfinished)}), x.unanswered && say('unanswered', {n: count(x.unanswered)})].filter(Boolean).join(' \u00b7 ');
    const kinds = ['rule', 'fields', 'fault', 'unnamed'].filter((kind, i) => i < 2 || x.refusals[kind]).map((kind) => ({name: say(kind), value: count(x.refusals[kind]), tip: say(kind + '_tip')}));
    return Board.strip([{name: say('asked'), value: count(x.asked), note: left}, ...kinds, {name: say('retried'), value: count(x.retried), tip: say('retried_tip')}, x.middle !== null && {name: say('middle'), value: took(x.middle), note: say('ninetieth', {time: took(x.ninetieth), n: count(x.answered)})}], say('asked'));
  }
  const counted = () => [
    column('asked', {width: 'count', by: (x) => x.counted.asked, say: (x) => held(x.counted.asked)}),
    {key: 'passed', word: say('way_answered'), width: 'count', least: 1, by: (x) => x.counted.answered, say: (x) => held(x.counted.answered)},
    column('refused', {width: 'count', by: (x) => x.counted.refused, say: (x) => held(x.counted.refused)}),
    column('fields', {width: 'count', least: 1, by: (x) => x.counted.refusals.fields, say: (x) => held(x.counted.refusals.fields)}),
    column('middle', {width: 'number', least: 1, by: (x) => x.counted.middle, say: (x) => took(x.counted.middle)}),
  ];
  const named = (x) => x.name || say('others');
  function tools(value) {
    const columns = [{key: 'tool', word: say('tool'), say: named}, ...counted(), column('last', {width: 'date', least: 2, by: (x) => x.counted.last_at, say: (x) => aged(x.counted.last_at)})];
    if (!value.tools.length) return html`${choose()}<p class="page-none">${say('no_calls')}</p>`;
    return html`${choose()}${figures(value.counted)}${DataTable.render(TOOLS, {label: say('tool'), plain: true, rows: value.tools, key: (x) => x.id, columns, unit: say('unit_tools'), open: (x) => ({page: TOOLS, extra: {card: x.id, span: span()}})})}${value.unused.length ? html`<p class="page-note">${say('unused', {names: value.unused.join(I18N.zh ? '\u3001' : ', ')})}</p>` : ''}`;
  }
  const WAYS = [['answered', 'var(--work-day)'], ['refused', 'var(--work-model)'], ['unanswered', 'var(--muted)']]; // the three ends of a call
  const byDay = (value) => value.days.map(({date, counts}) => ({name: date.slice(5), of: counts, value: Object.values(counts).reduce((n, one) => n + one, 0), said: [[say('no_calls'), '']]}));
  /* A reason in its registered words, to a person: what it says of a command is left out, a field's name stands without its marks, and
   * a word it leaves open for the one case leaves no gap. */
  const commands = (words) => [...words.matchAll(/`([^`]*)`/g)].some(([, code]) => /\s|^alphalattice/.test(code)) || /(^|[^\w-])--[a-z]/.test(words);
  const plainly = (words) => words.split(/(?<=[.;]\s)|(?<=[\u3002\uff1b])/).filter((one) => !commands(one)).join('').replaceAll('`', '').replace(/ +(?=[:,.;])|(?<=[\u3400-\u9fff]) +(?=[\u3400-\u9fff])/g, '').trim().replace(/;$/, '.').replace(/\uff1b$/, '\u3002');
  const because = (x) => (x.says && plainly(t(x.says))) || say('no_reason'); // its code stands on the opened step
  const step = (x) => declaredCodeWord(x.operation) ? codeWords(x.operation) : say('others'); // the step a call asked for, by its operation's registered title
  function tool(value) {
    const calls = value.counted;
    if (!calls.asked && !calls.unfinished) return html`${choose()}<p class="page-none">${say('no_calls')}</p>`;
    const rows = byDay(value), most = rows.reduce((a, b) => b.value > a.value ? b : a, {value: 0}), open = (x) => x.work && work(x.work, x.step);
    const reasons = [{key: 'why', word: say('why'), width: 'rest', say: because}, {key: 'kind', word: say('kind'), width: 'state', least: 1, say: (x) => say(x.kind)}, {key: 'times', word: say('times'), width: 'count', say: (x) => held(x.times)}, column('retried', {width: 'count', least: 2, say: (x) => held(x.retried)}), column('met', {width: 'date', least: 1, say: (x) => aged(x.at)})];
    const versions = [{key: 'version', word: say('version'), say: (x) => x.version || say('version_unsure')}, ...counted()];
    return html`${choose()}${figures(calls)}
      ${rows.length ? Board.card('days', {name: say('by_day'), ic: 'bars', value: say('most_day', {day: most.name, n: count(most.value)})}, Chart.bars('tool-days', {label: say('by_day'), low: true, sorts: WAYS.map(([key, ink]) => ({key, name: say('way_' + key), ink})), rows})) : ''}
      ${value.reasons.length ? Board.card('reasons', {name: say('reasons'), ic: 'warning', value: say('refused_n', {n: count(calls.refused)}), note: say('reasons_n', {n: count(value.reasons.length)})}, DataTable.render('tool-reasons', {label: say('reasons'), plain: true, rows: value.reasons, key: (x) => `${x.operation} ${x.kind} ${x.says}`, columns: reasons, open, under: step, unit: say('unit_reasons')})) : ''}
      ${value.versions.length ? Board.card('versions', {name: say('versions'), ic: 'layers'}, DataTable.render('tool-versions', {label: say('versions'), plain: true, rows: value.versions, key: (x) => x.version || '-', columns: versions, unit: say('versions')})) : ''}`;
  }

  /* ---- the works ---- */
  const INKS = {day: 'var(--work-day)', research: 'var(--work-research)', backtest: 'var(--work-backtest)', factor: 'var(--work-factor)'}, KINDS = Object.keys(INKS), sorts = () => KINDS.map((key) => ({key, name: kindOf(key), ink: INKS[key]}));
  const plain = (id, rows, key, columns, more = {}) => DataTable.render(id, {label: say(id), plain: true, rows, key, columns, unit: '', ...more});
  function finished(value) {
    const rows = value.days.map(({date, counts}) => ({key: date, name: date.slice(5), of: counts, value: KINDS.reduce((n, kind) => n + (counts[kind] || 0), 0), said: [[say('none_done'), '']]}));
    return Board.card('agent', {name: say('done'), value: say('done_n', {n: count(value.finished)})}, rows.length ? Chart.bars('works-days', {label: say('done'), act: 'record-day', opens: say('open_day'), sorts: sorts(), rows}) : '');
  }
  function lasted({took: all}) {
    const rows = all.filter((x) => x.middle !== null);
    return all.length ? Board.card('took', {name: say('lasted'), ic: 'clock'}, html`${rows.length ? plain('lasted', rows, (x) => x.kind, [{key: 'kind', word: say('kind'), say: (x) => kindOf(x.kind)}, column('works', {width: 'number', say: (x) => held(x.works)}), column('middle', {width: 'date', say: (x) => took(x.middle)})]) : ''}${rows.length < all.length ? html`<p class="page-note">${say('few_works')}</p>` : ''}`) : '';
  }
  const stopped = ({stopped: rows}) => Board.card('stopped', {name: say('stopped'), ic: 'warning'}, rows.length ? plain('stopped', rows, (x) => `${x.state} ${x.code}`, [{key: 'why', word: say('why'), width: 'rest', say: (x) => x.state === 'dropped' ? say('dropped') : because(x)}, column('works', {width: 'number', say: (x) => held(x.works.length)})], {open: (x) => work(x.works[0])}) : html`<p class="page-note">${say('none_stopped')}</p>`);
  /* The works stand in the order they ended, the newest last, each as high as the calls it was refused; a few, which have no middle,
   * by their names, the most refused first. */
  function refused({refused: {works, middle, alone}}) {
    const all = say('refused_n', {n: count(works.reduce((n, x) => n + x.refused, 0))}), rest = alone.asked ? html`<p class="page-note">${say('alone', {n: count(alone.asked), refused: count(alone.refused)})}</p>` : '';
    if (middle === null) return works.length || alone.asked ? Board.card('refused', {name: say('refused_in'), ic: 'bars', value: works.length ? all : ''}, html`${works.length ? plain('refused-works', works, (x) => x.id, [{key: 'work', word: say('work'), width: 'rest', say: (x) => x.title}, {key: 'kind', word: say('kind'), width: 'state', least: 1, say: (x) => kindOf(x.kind)}, column('refused', {width: 'count', say: (x) => held(x.refused)})], {label: say('refused_in'), open: (x) => work(x.id)}) : ''}${rest}`) : '';
    const shown = works.slice(-LAST), rows = shown.map((x) => ({key: x.id, name: dayOf(x.at).slice(5), whole: kindOf(x.kind), of: {[x.kind]: x.refused}, value: x.refused, said: [[say('none_refused'), '']]}));
    return Board.card('refused', {name: say('refused_in'), ic: 'bars', value: say('refused_middle', {n: fmt(middle, Number.isInteger(middle) ? 0 : 1)}), note: works.length > LAST ? say('last_works', {n: count(LAST)}) : ''}, html`${Chart.bars('works-refused', {label: say('refused_in'), act: 'counts-work', opens: say('open_work'), low: true, sorts: sorts(), mark: {value: middle, name: say('middle_mark')}, rows})}${rest}`);
  }
  const tries = ({tries: rows}) => rows.length ? Board.card('tries', {name: say('tries'), ic: 'lab'}, plain('tries', rows, (x) => x.key, [{key: 'strategy', word: say('strategy'), say: (x) => x.name}, column('tested', {width: 'count', say: (x) => held(x.tries)})], {open: (x) => work(x.work)})) : '';
  const VENDORS = {codex: 'Codex', 'claude-code': 'Claude Code'}, thousands = (n) => n ? fmt(n / 1000, n < 1e4 ? 1 : 0) + 'K' : '';
  const usage = ({usage: {read, models}}) => Board.card('usage', {name: say('usage'), ic: 'agent', tools: read ? '' : link(say('to_settings'), 'settings', 'text-btn')}, !read ? html`<p class="page-note">${say('usage_off')}</p>` : !models.length ? html`<p class="page-note">${say('usage_none')}</p>`
    : html`${plain('usage', models, (x) => `${x.app} ${x.model}`, [{key: 'model', word: say('model'), say: (x) => x.model}, column('sessions', {width: 'count', say: (x) => held(x.sessions)}), column('input', {width: 'date', say: (x) => html`<span class="num">${thousands(x.input)}</span>`}), column('output', {width: 'date', say: (x) => html`<span class="num">${thousands(x.output)}</span>`})], {under: (x) => VENDORS[x.app] || x.app})}<p class="page-note">${say('usage_whole')}</p>`);
  const pair = (...cards) => { const all = cards.filter((one) => !isBlank(one)); return all.length ? html`<div class="page-cards is-row">${all}</div>` : ''; };
  const works = (value) => html`${choose()}${finished(value)}${refused(value)}${pair(lasted(value), stopped(value))}${pair(tries(value), usage(value))}`;

  /* ---- the page ---- */
  const PLACE = {[WORKS]: ['requests', 'note'], [TOOLS]: ['plugins', 'blocks']};
  function page() {
    const [place, ic] = PLACE[app.page], one = app.page === TOOLS ? Board.opened() : '';
    const {value, error} = Researches.counts(app.page, {span: span(), tool: one});
    const head = one ? objectHead(html`<span class="shelf-tile" aria-hidden="true">${value?.glyph ? glyph(value.glyph) : icon('more')}</span><span>${value ? named(value) : Board.bar()}</span>`, '', '', '', [], {object: true, cls: 'is-thing is-told', views: ''})
      : objectHead(html`<span class="kind is-tile is-blue" aria-hidden="true">${icon(ic)}</span>${t(dockWord(place))}`, '', '', '', [], {object: true, cls: 'is-thing is-place'});
    const body = error && !value ? notRead(say('not_read'), error, '', btn(t('Try again'), 'researches-again')) : !value ? html`${choose()}${Board.held(true)}` : one ? tool(value) : app.page === TOOLS ? tools(value) : works(value);
    return html`${head}<div class="page-column is-thing is-counts"${value ? '' : ' aria-busy="true"'}>${body}</div>`;
  }
  return {shows, page, span: (value) => navigate(app.page, {...Board.opened() ? {card: Board.opened()} : {}, span: value}, {replace: true}), open: (id) => navigate('requests', {card: id, part: ''})};
})();

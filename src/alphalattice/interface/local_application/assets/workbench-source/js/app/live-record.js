/* The library: everything done in the workspace, a row a work of any kind, the last moved first (`/api/workbench/record`):
 * what was asked, what it came to in one sentence, how it ended and when. What is under way stands above it. A row opens its
 * report, which has the same parts for every kind of work; a finished day's opens that day's own. What a day came to is read
 * after the list, for the rows on screen alone. */
const LiveRecord = (() => {
  const S = {kind: '', state: '', words: '', held: null, typing: 0}, LIST = 'record';
  const say = (key, slots) => t('workbench.page.record_' + key, slots), word = (key, slots) => t('report.entry.' + key, slots);
  const shows = () => app.page === 'requests', keyOf = (x) => x.id;
  const KINDS = ['research', 'backtest', 'factor', 'day'], STATES = ['finished', 'stopped', 'dropped', 'running'];

  /* ---- a work in words ---- */
  /* What the Host or a session opened by itself is named by what it did, a day by its strategy; any other as it was asked. */
  const own = (x) => x.first_use ? t('First use') : x.kind === 'day' ? x.strategy || word('kind.day') : x.session_work ? codeWords(x.session_work) : '';
  const titleOf = (x) => own(x) || x.title || word('kind.' + x.kind);
  const under = (x, day) => [word('kind.' + x.kind), day?.day || x.session || !own(x) && x.asked].filter(Boolean).join(' \u00b7 ');
  const triedOf = (x) => Researches.say('row', {n: count(x.tries), passed: count(x.passed)});
  const OUTCOMES = {ACHIEVED: 'seen', PARTLY_ACHIEVED: 'short', NOT_ACHIEVED: 'none'}, HALTED = {running: 'running', reading: 'waiting', dropped: 'none'};
  const reviewed = (day) => day.unreadable ? Board.state('stopped', word('state.unreadable')) : day.waits ? Board.state('waiting', t('workbench.page.today_review_unfinished')) : day.watched ? Board.state('watch', t('workbench.page.overview_risks', {n: count(day.watched)})) : day.verdict ? Board.state('seen', say('day_clear')) : Board.state('none', t('workbench.page.review_none'));
  /* How it ended: a try by its verdict and how many passed, a day by what its review found, any other as its report answered. */
  function ended(x, day) {
    if (x.state !== 'finished') return Board.state(HALTED[x.state] || 'stopped', x.source === 'file' && x.state === 'stopped' ? t('workbench.page.judged_stopped') : word('state.' + x.state));
    if (day) return reviewed(day);
    if (x.tries) return Board.state(x.word, html`${t('workbench.page.judged_' + x.word)}${x.tries > 1 ? html` <small class="num">${count(x.passed)}/${count(x.tries)}</small>` : ''}`);
    return Board.state(OUTCOMES[x.outcome] || 'seen', word(x.outcome ? 'outcome.' + x.outcome.toLowerCase() : 'state.finished'));
  }
  /* What a day changed: the companies that came in and went out, else those whose part moved; and once settled, its return. */
  function moved({counts: c, net}) {
    if (!c) return '';
    const n = Object.fromEntries(Object.entries(c).map(([key, value]) => [key, count(value)])), part = net == null ? '' : Researches.share(net, 2);
    const did = c.before == null ? say('day_first', n) : c.opened || c.exited ? say('day_names', n) : c.increased || c.reduced ? say('day_parts', n) : say('day_same', n);
    return html`${did}${part ? html` \u00b7 ${LiveToday.say('ours')} <b class="num ${Board.toneOf(part)}">${part}</b>` : ''}`;
  }
  /* A file tried for no goal has the words of its scorecard alone, which are the agent's and in one language: what it came to is
   * its excess, over the years it was measured on. */
  function measured(x) {
    const one = Researches.one(Researches.LOOSE).value?.tries.find((row) => row.trial === x.id), lead = one && Researches.excessOf(one);
    return lead ? say(lead.whole ? 'file_whole' : 'file_yearly', {excess: Researches.share(lead.part), span: (lead.whole ? Researches.months : Researches.years)(one.from, one.to)}) : '';
  }
  /* What it came to in one sentence, or why it did not. */
  const came = (x, day) => x.state === 'running' ? x.tries ? triedOf(x) : '' : x.state !== 'finished' ? x.why : x.update ? day && moved(day) : x.source === 'file' ? measured(x) : x.conclusion;
  /* What a person says to have it gone on with: its name and its day, and the end of its id, which tells it from any other. */
  const idOf = (x) => x.id.slice(-8);
  const onward = (x) => say('ask_on', {name: titleOf(x), day: LiveToday.dayOnly(x.session || dayOf(x.opened_at)), id: idOf(x)});

  /* ---- the read ---- */
  const PAGE = 50, UNDER = 5, DAY = 864e5; // the rows a page of the list holds, and the most that stand above it
  /* Under way: what moved within a day; an older one that was never closed stays in the list. */
  const going = (all) => all.filter((x) => x.state === 'running' && Date.now() - Date.parse(x.moved_at) < DAY).slice(0, UNDER);
  /* The works asked for, page after page as far as the reader has turned, each asked for by the cursor the one before it gave;
   * those that stand above the list are not in it. What was read last stands until the next comes. */
  function listed(above) {
    const asked = {kind: S.kind, state: S.state, words: S.words}, first = Researches.record(asked), rows = [], most = (DataTable.at(LIST) + 1) * PAGE;
    let lifted = 0;
    for (let page = first; page?.value; page = page.value.next && rows.length < most ? Researches.record({...asked, cursor: page.value.next}) : null) {
      const left = page.value.entries.filter((x) => !above.has(keyOf(x)));
      lifted += page.value.entries.length - left.length;
      rows.push(...left);
    }
    if (first.value) S.held = {rows, total: first.value.total - lifted};
    return first.error && !first.value ? {rows: [], total: 0, error: first.error} : S.held || {};
  }
  const unread = (error) => notRead(say('not_read'), error, '', btn(t('Try again'), 'researches-again'));

  /* ---- the list ---- */
  const line = (x) => html`<li class="page-item">${btnAttrs(html`<span class="work-name">${titleOf(x)}</span><span class="work-said">${x.tries ? triedOf(x) : x.asked || word('kind.' + x.kind)}</span><span class="work-day num">${say('since', {when: when(x.opened_at)})}</span>`, 'card', keyOf(x), 'page-row is-work')}</li>`;
  const above = (all) => all.length ? Board.section('under', t('workbench.page.overview_doing'), html`<ul class="page-rows">${all.map(line)}</ul>`, {n: all.length}) : '';
  /* A finished day opens its own report, by the update it came from; any other work opens its report in the panel. */
  const open = (x) => x.update && x.state === 'finished' ? {page: 'overview', extra: {performance: 'forward', forward_update: x.update, date: '', book: '', session: '', open: 'report'}} : {};
  function table({rows = null, total, counts, error}) {
    const at = DataTable.at(LIST), told = rows ? Researches.told(rows.slice(at * PAGE, (at + 1) * PAGE)).days : {}, dayOf = (x) => told[x.update];
    const columns = [
      {key: 'work', word: say('work'), say: titleOf},
      {key: 'came', word: word('conclusion'), width: 'wide', say: (x) => came(x, dayOf(x))},
      {key: 'ended', word: Researches.say('ended'), width: 'ended', say: (x) => x.update && !dayOf(x) ? '' : ended(x, dayOf(x))},
      {key: 'when', word: say('when'), width: 'date', say: (x) => when(x.finished_at || x.moved_at)},
    ];
    const all = counts && Object.values(counts).reduce((n, held) => n + held, 0), kinds = Board.choose(say('kind'), 'record-kind', S.kind, [['', Researches.say('all'), all], ...KINDS.map((kind) => [kind, word('kind.' + kind), counts?.[kind]])]);
    const state = picker('recordState', [['', say('any_state')], ...STATES.map((x) => [x, word('state.' + x)])].map(([value, title]) => ({value, title})), {action: 'record-state', selected: S.state, label: Researches.say('ended')});
    return DataTable.render(LIST, {label: t(dockWord('requests')), rows, total, key: keyOf, columns, open, tall: true, unit: say('unit'), lead: html`${kinds}${state}`, find: {word: say('find'), ask: look}, empty: error ? unread(error) : html`<p class="page-none">${t('workbench.page.table_not_found')}</p>`, under: (x) => under(x, dayOf(x))});
  }

  /* ---- the report ---- */
  const lines = (all) => all.length ? html`<ul class="record-lines">${all.map((x) => html`<li>${x}</li>`)}</ul>` : '', text = (value) => value ? html`<p>${value}</p>` : '';
  const FACTORS = 'factor.screening-development', STUDY_PAGES = {[FACTORS]: ['factor', 'test'], 'alpha.model-development': ['alpha', 'study'], 'risk.covariance-development': ['risk', 'study']};
  const FIRST = 5, held = html`<div class="plot-held" aria-busy="true"></div>`;
  /* The strategy files it tried, the strongest first, each with its verdict over its days, and the way to all of them. Over
   * them stands their picture: several under the mark that rises with them, a single one beside the list it was judged by. */
  function tries(x) {
    if (!x.tries_list.length) return '';
    const mine = new Set(x.tries_list.map((one) => one.trial)), goal = x.source === 'goal' ? x.id : Researches.LOOSE, {value} = Researches.one(goal), {scoreOf, alike} = Researches;
    const tried = value && value.tries.filter((one) => mine.has(one.trial)), scored = tried?.filter((one) => scoreOf(one).score !== undefined);
    const picture = !tried ? held : scored.length > 1 ? LiveTries.drawn({...value, tries: tried}, {first: true}) : scored.length ? LiveTries.course(scored[0]) || held : '';
    const rows = tried && [...tried].sort((a, b) => (scoreOf(b).score ?? -Infinity) - (scoreOf(a).score ?? -Infinity)), years = rows ? alike(rows, (one) => one.from && Researches.years(one.from, one.to)) : '', mark = rows ? alike(rows, Researches.markSaid) : '';
    return html`${picture}${DataTable.render('record-tries', {label: Researches.say('name'), rows, key: (one) => one.trial, short: FIRST, way: mine.size > FIRST ? html`<p class="page-way">${link(say('all_tries', {n: count(mine.size)}), 'portfolio-studies', 'text-btn', {goal, card: ''})}</p>` : '',
      open: (one) => ({page: 'portfolio-studies', extra: {goal, card: one.trial}}),
      columns: [{key: 'name', word: Researches.say('name'), say: Researches.nameOf}, {key: 'state', word: Researches.say('ended'), width: 'state', say: Researches.stateOf}, {key: 'excess', word: Researches.say('excess'), width: 'figures', sum: years, say: Researches.excess}, {key: 't', word: Researches.say('t'), width: 'number', sum: mark, say: (one) => fmt(scoreOf(one).score, 2)}]})}`;
  }
  /* The factors of the first test it rests on, by strength. */
  function factors(x) {
    const test = x.rests_on.find((one) => one.method === FACTORS), {value, error} = test ? Researches.factors(test.task_id) : {};
    return !test || error && !value ? '' : !value ? held : value.test ? LiveFactors.drawn(value.test, {first: true}) : '';
  }
  /* What it rests on: its tries; its studies, a line a kind, how many where more than one, and the way to its page where there is
   * one; the filings its review quotes, each opened where it was filed. */
  function basis(x) {
    const of = (kind) => x.rests_on.filter((one) => one.kind === kind), studies = new Map();
    for (const one of of('study')) studies.set(one.name, [...(studies.get(one.name) || []), one]);
    const study = ([name, all]) => { const [page, key] = STUDY_PAGES[all[0].method] || [], face = html`${name}${all.length > 1 ? html` <small class="num">\u00d7${count(all.length)}</small>` : ''}`; return all.length === 1 && page ? link(face, page, '', {[key]: all[0].task_id}) : face; };
    const filing = (one) => html`${one.address ? html`<a href="${one.address}" target="_blank" rel="noopener noreferrer">${one.name}${icon('arrow')}</a>` : one.name || ''} <small class="num">${one.value}</small>`;
    const rows = [['study', [...studies].map(study)], ['filing', of('filing').map(filing)], ['report', of('report').map((one) => one.name)]].filter(([, all]) => all.length).map(([kind, all]) => [word('basis.' + kind), html`${all.map((one) => html`<div>${one}</div>`)}`]);
    const judged = tries(x) || factors(x);
    return judged || rows.length ? html`${judged}${rows.length ? kv(rows) : ''}` : '';
  }
  /* Where it stopped, why, and what to say to have it go on. */
  const halted = (x) => x.stopped ? html`<p>${x.stopped.where ? say('halted', {step: x.stopped.where}) : ''}${x.stopped.where && !I18N.zh ? ' ' : ''}${x.why || ''}</p><div class="empty-ask"><small>${t('workbench.page.empty_ask')}</small><q>${onward(x)}</q>${btn(html`${icon('copy')}${t('Copy')}`, 'copy-text', onward(x), 'button compact')}</div>` : '';
  /* A finished day by what it changed, and the way to its own report. */
  function byDay(x) {
    const day = Researches.days([x.update]).value?.days[x.update];
    return html`${text(day && moved(day))}<p>${link(t('workbench.page.today_whole'), 'overview', 'button compact', open(x).extra)}</p>`;
  }
  const identity = (x) => html`<span class="record-id"><span class="num">${idOf(x)}</span>${btnAttrs(icon('copy'), 'copy-text', x.id, 'icon-btn compact', html`aria-label="${say('copy_id')}" data-tip="${say('copy_id')}"`)}</span>`;
  /* What was asked is a day's or a session's task, a lone file's idea, and any other's question. */
  const askedAs = (x) => x.kind === 'day' || x.first_use || x.session_work ? 'asked_day' : x.source === 'file' ? 'asked_file' : 'asked';
  /* The parts in their order; those nobody wrote are named on one line at the end, but for a work still under way. */
  function report(x) {
    const going = x.state === 'running', name = titleOf(x);
    const parts = [
      [askedAs(x), text(x.kind === 'day' ? say('day_asked', {name}) : x.asked)],
      ...(x.stopped ? [] : [['conclusion', x.update ? byDay(x) : text(going ? word('unfinished') : x.source === 'file' ? measured(x) : x.conclusion)]]),
      ['stopped', halted(x)],
      ['rests_on', basis(x)],
      ...Object.entries({found: x.found, not_done: x.not_done, taught: x.first_use || x.session_work ? [] : x.taught.map((one) => one.line), next: x.next}).map(([key, all]) => [key, lines(all)]),
    ];
    const none = going || x.kind === 'day' ? [] : parts.filter(([key, body]) => !body && !['found', 'stopped'].includes(key)).map(([key]) => word(key));
    const facts = [[say('id'), identity(x)], [say('opened'), when(x.opened_at)], [say('finished'), x.finished_at && when(x.finished_at)], [say('by'), x.by?.host && (PRODUCERS[x.by.host] || x.by.host)]].filter(([, value]) => value);
    return html`<div class="record-report">${parts.filter(([, body]) => body).map(([key, body]) => Panel.section(word(key), body))}${Panel.section(say('facts'), html`${kv(facts)}${none.length ? html`<p class="record-unsaid">${say('unsaid', {parts: none.join(I18N.zh ? '\u3001' : ', ')})}</p>` : ''}`)}</div>`;
  }
  /* The name stands at once where the list has it, and the report once it is read. */
  function opened(key) {
    const {value: x, error} = Researches.entry(key), row = S.held?.rows.find((one) => keyOf(one) === key);
    if (!x) return {name: row ? titleOf(row) : t(dockWord('requests')), body: error ? unread(error) : html`<div class="try-waiting" aria-busy="true"><span class="ph"></span></div>`};
    return {name: titleOf(x), state: ended(x), body: report(x)};
  }

  /* ---- the page ---- */
  function page() {
    const head = objectHead(t(dockWord('requests')), '', '', '', [], {plain: true, views: ''}), {value: all, error} = Researches.record();
    if (error && !all) return html`${head}${unread(error)}`;
    if (all && !all.total) return html`${head}${emptyState(say('none'), '', 'page-empty', '', {ic: 'note', ask: Researches.say('none_ask')})}`;
    const doing = going(all?.entries || []), lifted = S.state === 'running' ? [] : doing; // asked for, they stand in the list
    const counts = all && Object.fromEntries(KINDS.map((kind) => [kind, all.counts[kind] - doing.filter((x) => x.kind === kind).length]));
    Panel.follow({tables: [LIST], list: lifted.map(keyOf), read: opened});
    return html`${head}<div class="page-column">${above(lifted)}${table(all ? {...listed(new Set(lifted.map(keyOf))), counts} : {})}</div>`;
  }
  /* An answer came: the rows alone are drawn again while the field is typed in, so that a word being written is not cut off. */
  function drawn() {
    if (document.activeElement?.dataset?.tableLook !== LIST) return patchMain();
    page();
    DataTable.paint(LIST);
  }
  function look(words) {
    clearTimeout(S.typing);
    S.typing = setTimeout(() => { S.words = words.trim(); drawn(); }, 200);
  }
  const set = (name) => (value) => { S[name] = value; DataTable.restart(LIST); patchMain(); };
  /* A goal was opened, closed or dropped with no Task of its own: what is asked for the page is asked again. */
  const observe = () => { if (shows()) page(); };
  return {shows, page, drawn, observe, kind: set('kind'), state: set('state')};
})();

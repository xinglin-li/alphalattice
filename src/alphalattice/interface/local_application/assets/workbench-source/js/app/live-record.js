/* The library: everything done in the workspace, a row a work of any kind, what is under way first and then the last moved
 * (`/api/workbench/record`): what it came to in one line, how many steps it took, how long, and when it was done. A row opens a page of its own:
 * its report with what it is at the right, the steps it took and its tries, a tab each; a finished day's
 * report is that day's own page. What a day came to is read after the list, for the rows on screen alone. */
const LiveRecord = (() => {
  const S = {kind: '', state: '', words: '', held: null, under: '', typing: 0, lapse: 0}, LIST = 'record';
  const say = (key, slots) => t('workbench.page.record_' + key, slots), word = (key, slots) => t('report.entry.' + key, slots);
  const shows = () => app.page === 'requests', keyOf = (x) => x.id;
  const KINDS = ['research', 'backtest', 'factor', 'day'], STATES = ['finished', 'open', 'stopped', 'dropped', 'running'];

  /* ---- a work in words ---- */
  /* A day is named by its strategy on every page, what a session opened by itself by what was done, as the Host says, and any other
   * as it was asked. */
  const own = (x) => x.kind === 'day' ? x.strategy || word('kind.day') : '';
  const titleOf = (x) => own(x) || x.title || word('kind.' + x.kind);
  const triedOf = (x) => Researches.tally(x.tries, x.passed);
  /* What was asked, in the asker's words, or in the Host's where a session asked it by itself; a day says what it is for. */
  const askedOf = (x) => x.asked ? x.asked : x.kind === 'day' ? say('day_asked', {name: titleOf(x)}) : '';
  const OUTCOMES = {ACHIEVED: 'seen', PARTLY_ACHIEVED: 'short', NOT_ACHIEVED: 'none'}, HALTED = {running: 'running', open: 'waiting', reading: 'waiting', dropped: 'none'}, UNENDED = new Set(['running', 'open']);
  const reviewed = (day) => day.unreadable ? Board.state('stopped', word('state.unreadable')) : day.waits ? Board.state('waiting', t('workbench.page.today_review_unfinished')) : day.watched ? Board.state('watch', t('workbench.page.overview_risks', {n: count(day.watched)})) : day.verdict ? Board.state('seen', say('day_clear')) : Board.state('none', t('workbench.page.review_none'));
  /* How it ended: a try by its verdict and how many passed, a day by what its review found, any other as its report answered. */
  function ended(x, day) {
    if (x.state !== 'finished') return Board.state(HALTED[x.state] || 'stopped', x.source === 'file' && x.state === 'stopped' ? t('workbench.page.judged_stopped') : word('state.' + x.state));
    if (day) return reviewed(day);
    if (x.tries > 1) return Board.state(x.passed ? 'passed' : 'none', html`${t('workbench.page.judged_passed')} <small class="num">${count(x.passed)}/${count(x.tries)}</small>`); // a count is of what passed, none too
    if (x.tries) return Board.state(x.word, t('workbench.page.judged_' + x.word));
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
   * its excess, or how a model ranked what followed, over the years it was measured on. */
  function measured(x) {
    const one = Researches.one(Researches.LOOSE).value?.tries.find((row) => row.trial === x.id), lead = one && Researches.excessOf(one);
    if (one?.measure) return say('file_ranking', {ic: fmt(one.measure.value, 3), span: Researches.years(one.from, one.to)});
    return lead ? say(lead.whole ? 'file_whole' : 'file_yearly', {excess: Researches.share(lead.part), span: (lead.whole ? Researches.months : Researches.years)(one.from, one.to)}) : '';
  }
  const joined = (all) => all.filter(Boolean).map((said, i) => i && !I18N.zh ? said[0].toLowerCase() + said.slice(1) : said).join(I18N.zh ? '\uff0c' : ', ');
  /* A finding out of the record's own figures: how many of its tries passed and what the best earned above its list, and of a day
   * what it changed and what to watch. */
  const UNTOLD = new Set(['short', 'untold', 'repeats']); // a verdict nothing gave
  function tested(x) {
    if (x.source === 'file') return joined([t('workbench.page.judged_' + x.word), measured(x)]);
    const how = UNTOLD.has(x.word) ? joined([countText(x.tries, 'workbench.page.judged_tries_one', 'workbench.page.judged_tries'), t('workbench.page.judged_' + x.word)]) : x.passed || x.tries === 1 ? triedOf(x) : say('none_passed', {n: count(x.tries)});
    const best = x.tries > 1 ? 'best_' : '', came = x.lead !== null ? say(best + 'lead', {excess: Researches.share(x.lead)}) : x.ranking == null ? '' : say(best + 'ranking', {ic: fmt(x.ranking, 3)});
    return joined([how, came]);
  }
  const dated = (x) => html`<span class="num">${x.day.slice(5)}</span> ${x.unreadable ? reviewed(x) : html`${moved(x)} \u00b7 ${x.waits ? t('workbench.page.today_review_unfinished') : x.watched ? say('day_risks', {n: count(x.watched)}) : x.verdict ? say('day_clear') : t('workbench.page.review_none')}`}`;
  /* What it came to in one line. One that is not finished says how it stands, and why; any other without figures of its own has the
   * words its report closed with. */
  function came(x, day) {
    if (x.state !== 'finished') return html`${x.session ? html`<span class="num">${x.session.slice(5)}</span> ` : ''}${ended(x)}${x.why || x.tries && UNENDED.has(x.state) ? html` ${x.why || triedOf(x)}` : ''}`;
    return x.update ? day ? dated(day) : Board.bar() : x.tries ? tested(x) : x.conclusion;
  }
  /* What a person says to have it gone on with: its name and its day, and the end of its id, which tells it from any other. */
  const idOf = (x) => x.id.slice(-8);
  const onward = (x) => say('ask_on', {name: titleOf(x), day: LiveToday.dayOnly(x.session || dayOf(x.opened_at)), id: idOf(x)});

  /* ---- the read ---- */
  const PAGE = 50; // the rows a page of the list holds
  /* The day whose works alone are listed, where the address names one: a bar of the first page leads here. */
  function dayIn() {
    const day = hashParams().get('day') || '';
    return /^\d{4}-\d\d-\d\d$/.test(day) ? {day, tz: Intl.DateTimeFormat().resolvedOptions().timeZone} : {};
  }
  /* Under way: what a Task or a session works on now, as the Host says; one that nobody closed stays in its place. */
  const going = (x) => x.state === 'running';
  /* The works asked for, page after page as far as the reader has turned in the table of this name, each asked for by the cursor the
   * one before it gave. */
  function turned(asked, list) {
    const first = Researches.record(asked), rows = [], most = (DataTable.at(list) + 1) * PAGE;
    for (let page = first; page?.value; page = page.value.next && rows.length < most ? Researches.record({...asked, cursor: page.value.next}) : null) rows.push(...page.value.entries);
    return {first, rows};
  }
  /* Those of the list, the ones under way first. What was read last stands until the next comes. */
  function listed() {
    const {first, rows} = turned({...dayIn(), kind: S.kind, state: S.state, words: S.words}, LIST);
    if (first.value) S.held = {rows: [...rows.filter(going), ...rows.filter((x) => !going(x))], total: first.value.total};
    return first.error && !first.value ? {rows: [], total: 0, error: first.error} : S.held || {};
  }
  const unread = (error) => notRead(say('not_read'), error, '', btn(t('Try again'), 'researches-again'));

  /* ---- the list ---- */
  /* A finished day opens its own report, by the update it came from; any other work a page of its own. */
  const reported = (x) => x.update && x.state === 'finished', whole = (x) => ({page: 'overview', extra: {performance: 'forward', forward_update: x.update, date: '', book: '', session: '', open: 'report'}});
  const open = (x) => reported(x) ? whole(x) : {page: 'requests', extra: {card: keyOf(x), part: ''}};
  /* A work as a row of the search: its mark, its name, what it is of, and the same way in. */
  const sought = (x) => ({icon: Board.KINDS.work[x.kind][0], words: titleOf(x), sub: x.session || !own(x) && x.asked || '', run: () => { const {page, extra} = open(x); navigate(page, extra); }});
  /* The steps of those on screen, read after the list: how many each goal took, and how many operations were refused before they
   * were taken. A file and a day's own update have none. */
  const steps = (key, slots) => t('workbench.page.steps_' + key, slots), ofGoal = (x, walked, of) => x.source !== 'goal' ? '' : x.id in walked ? walked[x.id]?.steps ? of(walked[x.id]) : '' : Board.bar();
  function table({rows = null, total, counts, error}) {
    const at = DataTable.at(LIST), seen = rows ? rows.slice(at * PAGE, (at + 1) * PAGE) : [], told = Researches.told(seen).days, walked = Researches.walked(seen);
    const columns = [
      {key: 'work', word: say('work'), say: titleOf},
      {key: 'came', word: word('conclusion'), say: (x) => came(x, told[x.update])},
      {key: 'steps', word: steps('label'), width: 'count', least: 2, say: (x) => ofGoal(x, walked, (one) => count(one.steps))},
      {key: 'lost', word: steps('lost'), width: 'date', least: 1, say: (x) => ofGoal(x, walked, ({lost}) => Board.state(lost ? 'watch' : 'passed', lost ? steps('lost_n', {n: count(lost)}) : steps('lost_none')))},
      {key: 'took', word: say('took'), width: 'date', least: 1, say: tookOf},
      {key: 'when', word: say('when'), width: 'date', say: (x) => UNENDED.has(x.state) || x.state === 'reading' ? '' : aged(x.finished_at || x.moved_at)},
    ].filter(({key}) => !['steps', 'lost'].includes(key) || !rows || seen.some((x) => x.source === 'goal'));
    const all = counts && Object.values(counts).reduce((n, held) => n + held, 0), kinds = Board.choose(say('kind'), 'record-kind', S.kind, [['', Researches.say('all'), all], ...KINDS.map((kind) => [kind, word('kind.' + kind), counts?.[kind]])]);
    const state = picker('recordState', [['', say('any_state')], ...STATES.map((x) => [x, word('state.' + x)])].map(([value, title]) => ({value, title})), {action: 'record-state', selected: S.state, label: Researches.say('ended')});
    const {day} = dayIn(), letGo = day ? btn(html`${LiveToday.dayOnly(day)}${icon('close')}`, 'record-day', '', 'button') : '';
    return DataTable.render(LIST, {label: t(dockWord('requests')), rows, total, key: keyOf, columns, open, before: (x) => Board.tile('work', x.kind), unit: say('unit'), lead: html`${kinds}${state}${letGo}`, find: {word: say('find'), ask: look}, empty: error ? unread(error) : html`<p class="page-none">${t('workbench.page.table_not_found')}</p>`});
  }
  /* The works of a member of the team, of one version of it or of every one (`numbered` names it), each as the list has it, a page of
   * them at a time. Another question starts on its first page. */
  function under(asked, numbered) {
    const list = 'record-under', question = JSON.stringify(asked);
    if (S.under !== question) { S.under = question; DataTable.restart(list); }
    const {first: {value, error}, rows} = turned(asked, list), at = DataTable.at(list), told = Researches.told(rows.slice(at * PAGE, (at + 1) * PAGE)).days;
    if (error && !value) return unread(error);
    return DataTable.render(list, {label: say('work'), rows: value ? rows : null, total: value?.total, unit: say('unit'), plain: true, key: keyOf, open, before: (x) => Board.tile('work', x.kind), empty: html`<p class="page-none">${t('workbench.page.team_no_works')}</p>`, columns: [{key: 'work', word: say('work'), say: titleOf}, {key: 'came', word: word('conclusion'), say: (x) => came(x, told[x.update])}, ...(asked.version ? [] : [{key: 'version', word: t('workbench.page.team_version'), width: 'date', least: 1, say: (x) => x.versions.length ? x.versions.map(numbered).join(I18N.zh ? '\u3001' : ', ') : html`<span class="hint" data-tip="${t('workbench.page.team_unsure')}" tabindex="0">\u2013</span>`}]), {key: 'when', word: say('when'), width: 'date', say: (x) => UNENDED.has(x.state) || x.state === 'reading' ? '' : aged(x.finished_at || x.moved_at)}]});
  }
  /* How the works of the list stand, how many tests they made, and what was lost on the way where every goal of the
   * workspace is on screen. */
  function sums({rows, total}) {
    const {value, error} = Researches.record({states: 1}), tried = Researches.all().value?.researches, sum = (all, of) => all.reduce((n, one) => n + of(one), 0);
    const goals = rows?.filter((x) => x.source === 'goal') || [], walked = Researches.walked(goals), whole = goals.length && rows.length === total && !S.kind && !S.state && !S.words && !dayIn().day && goals.every((x) => x.id in walked), lost = whole ? goals.map((x) => walked[x.id]).filter((x) => x?.lost) : [];
    const stood = value?.states, others = stood ? ['running', ...STATES.slice(1, -1), 'reading', 'unreadable'].filter((state) => stood[state]).map((state) => html`${word('state.' + state)} ${count(stood[state])}`) : [];
    return error || value && !stood ? '' : Board.strip([
      {name: word('state.finished'), value: stood && count(stood.finished), note: others.length ? html`${others.map((one, i) => html`${i ? ' \u00b7 ' : ''}${one}`)}` : ''},
      {name: say('tested'), value: tried && say('tested_n', {n: count(sum(tried, (x) => x.tried))}), note: tried ? say('passed_n', {n: count(sum(tried, (x) => x.passed_today))}) : ''},
      whole && {name: steps('lost'), value: count(sum(lost, (x) => x.lost)), note: lost.length ? durationText(1000 * sum(lost, (x) => x.lost_seconds)) : ''},
    ], t(dockWord('requests')));
  }

  /* ---- the report ---- */
  const lines = (all) => html`<ul class="record-lines">${all.map((x) => html`<li>${x}</li>`)}</ul>`, text = (value) => value ? html`<p>${value}</p>` : '';
  const FACTORS = 'factor.screening-development', STUDY_PAGES = {[FACTORS]: ['factor', 'test'], 'alpha.model-development': ['alpha', 'study'], 'risk.covariance-development': ['risk', 'study']};
  const goalOf = (x) => x.source === 'goal' ? x.id : Researches.LOOSE;
  /* The files it tried, as its research has them; undefined until they are read. */
  function filesOf(x) {
    const mine = new Set(x.tries_list.map((one) => one.trial)), {value} = Researches.one(goalOf(x));
    return value && {...value, tries: value.tries.filter((one) => mine.has(one.trial))};
  }
  /* What it rests on in figures and a picture: the best of the files it tried beside its list, or the factors of its first test by
   * strength. */
  const testOf = (x) => x.tries_list.length ? null : x.rests_on.find((one) => one.method === FACTORS);
  function shown(x) {
    const test = testOf(x), files = filesOf(x), {value, error} = test ? Researches.factors(test.task_id) : x.tries_list.length ? Researches.one(goalOf(x)) : {};
    if (error && !value) return {body: unread(error)};
    if (files && x.tries_list.length) return LiveTries.led(files);
    if (x.tries_list.length) return x.state === 'stopped' ? {body: Panel.section(word('stopped'), Board.held())} : LiveTries.leading();
    return !test || value && !value.test && !value.unread ? {} : LiveFactors.led(value?.studies.find((one) => one.study === test.task_id), value?.test, value?.unread);
  }
  /* What was tried and why each was left, a line each in the order they were made. */
  function reasons(x) {
    if (x.tries_list.length < 2) return '';
    const files = new Map((filesOf(x)?.tries || []).map((one) => [one.trial, one]));
    return Panel.section(say('left'), DataTable.render('record-left', {label: say('left'), rows: x.tries_list, key: (one) => one.trial, plain: true, open: (one) => ({page: 'portfolio-studies', extra: {goal: goalOf(x), card: one.trial, part: ''}}), columns: [{key: 'name', word: Researches.say('name'), say: (one) => one.name},
      {key: 'state', word: Researches.say('ended'), width: 'state', say: (one) => files.has(one.trial) ? Researches.stateOf(files.get(one.trial)) : Board.kind('result', one.word)}, {key: 'left', word: say('why_left'), say: (one) => one.trial === x.best ? say('is_best') : LiveTries.whyNot(files.get(one.trial) || {}) || one.left}]}), {n: x.tries_list.length});
  }
  /* The rest of it: its other studies, a line a kind, how many where more than one, and the way to its page where there is one; the filings
   * its review quotes, each opened where it was filed. */
  const FIRST = 5, some = (all) => all.length > FIRST + 1 ? [...all.slice(0, FIRST), html`<details class="reveal-details is-plain"><summary>${say('more', {n: count(all.length - FIRST)})}</summary>${all.slice(FIRST).map((one) => html`<div>${one}</div>`)}</details>`] : all;
  function basis(x) {
    const of = (kind) => x.rests_on.filter((one) => one.kind === kind && one !== testOf(x)), studies = new Map();
    for (const one of of('study')) studies.set(one.name, [...(studies.get(one.name) || []), one]);
    const study = ([name, all]) => { const [page, key] = STUDY_PAGES[all[0].method] || [], face = html`${name}${all.length > 1 ? html` <small class="num">\u00d7${count(all.length)}</small>` : ''}`; return all.length === 1 && page ? link(face, page, 'text-btn', {[key]: all[0].task_id, card: '', part: ''}) : face; };
    const filing = (one) => html`${one.address ? html`<a href="${one.address}" target="_blank" rel="noopener noreferrer">${one.name}${icon('arrow')}</a>` : one.name || ''} <small class="num">${one.value}</small>`;
    return [['study', [...studies].map(study)], ['filing', some(of('filing').map(filing))], ['report', of('report').map((one) => one.name)]].filter(([, all]) => all.length).map(([kind, all]) => [word('basis.' + kind), html`${all.map((one) => html`<div>${one}</div>`)}`]);
  }
  /* What the person said of how research should go, in their own words with the day, the newest first; the page writes none. Once
   * nothing stands there is no such part. */
  function directions() {
    const {value} = Researches.directions(), all = (value?.directions || []).map((x) => html`${x.said} <span class="page-note num">\u00b7 ${LiveToday.dayOnly(dayOf(x.said_at))}</span>`);
    return all.length ? Panel.section(say('directions'), lines(some(all)), {n: all.length}) : '';
  }
  /* What its conclusion says of each it was handed: that it followed it, or not and why. */
  const answered = (all) => all.map((x) => html`${x.said} <span class="page-note">\u00b7 ${[say(x.followed ? 'followed' : 'not_followed'), x.why].filter(Boolean).join(I18N.zh ? '\uff1a' : ': ')}</span>`);
  /* A finished day by what it changed, and the way to its own report. */
  function byDay(x) {
    const day = Researches.days([x.update]).value?.days[x.update];
    return html`${text(day && moved(day))}<p>${link(t('workbench.page.today_whole'), whole(x).page, 'button compact', whole(x).extra)}</p>`;
  }
  /* What was asked is a day's or a session's task, the idea of files nobody asked for, and any other's question. */
  const byIdea = (x) => x.session_work && x.tries > 0, askedAs = (x) => x.source === 'file' || byIdea(x) ? 'asked_file' : x.kind === 'day' || x.first_use || x.session_work ? 'asked_day' : 'asked';
  /* What comes next: the steps its closing named, and the ideas nobody has tried yet. */
  function onwards(x) {
    const ideas = (x.to_test || (x.tries_list.length ? filesOf(x)?.to_test : null) || []).map((one) => one.idea);
    return {n: x.next.length + ideas.length, body: html`${x.next.length ? lines(x.next) : ''}${ideas.length ? html`<p class="page-note">${Researches.say('ideas')}</p>${lines(ideas)}` : ''}`};
  }
  /* Where one that did not come to its end stands, and why; what to say to have it go on; and under a day the last that came through,
   * whose positions hold until then. */
  function stands(x) {
    const {where} = x.stopped || {}, open = UNENDED.has(x.state), why = open ? word(x.state === 'open' ? 'left' : 'unfinished') : [where && say('halted', {step: where}), x.why].filter(Boolean).join(I18N.zh ? '' : ' ');
    const last = x.kind === 'day' && Researches.record({kind: 'day', state: 'finished'}).value?.entries.find((one) => one.update && titleOf(one) === titleOf(x)), day = last && Researches.days([last.update]).value?.days[last.update];
    return html`${why ? Panel.section(x.state === 'dropped' ? say('why_left') : open ? say('stands') : word('stopped'), text(why)) : ''}${x.state === 'running' ? '' : Panel.section(Researches.say('go_on'), toAsk(onward(x)))}
      ${last ? Panel.section(say('day_before'), day ? html`<p>${[day.day, moved(day)].filter(Boolean).map((one, i) => html`${i ? ' \u00b7 ' : ''}${one}`)}</p><p>${reviewed(day)}</p>` : Board.bar(), {tools: link(t('workbench.page.today_whole'), whole(last).page, 'text-btn', whole(last).extra)}) : ''}`;
  }
  /* The parts in their order, a card each. One that came to its end opens with what was asked and what it came to, and any other with
   * what was asked and where it stands; then what it rests on, what was tried, and what it found, taught and leaves to do. What
   * nobody wrote in a report is named on one line at the end. */
  function report(x, picture) {
    if (x.source === 'file') return picture;
    const done = x.state === 'finished', rests = basis(x), next = onwards(x), taught = x.first_use || x.session_work && !x.lesson ? [] : x.taught.map((one) => one.line), asked = askedOf(x);
    const part = (key, body, n = null) => isBlank(body) ? '' : Panel.section(word(key), body, {n}), listed = (key, all) => part(key, all.length ? lines(all) : '', all.length);
    const opens = done ? html`${byIdea(x) ? part(askedAs(x), text(asked)) : ''}${part('conclusion', html`${asked && !byIdea(x) ? html`<p class="page-note">${asked}</p>` : ''}${x.update ? byDay(x) : text(x.conclusion)}`)}` : html`${x.kind === 'day' ? '' : part(askedAs(x), text(asked))}${stands(x)}`;
    const none = done && x.kind !== 'day' ? Object.entries({conclusion: x.conclusion, rests_on: rests.length || picture, taught: taught.length, next: next.n, not_done: x.not_done.length}).filter(([, held]) => !held).map(([key]) => word(key)) : [];
    return html`${x.session_work ? part('asked', text(x.sentence)) : ''}${opens}${x.directions?.length ? Panel.section(say('directions'), lines(answered(x.directions)), {n: x.directions.length}) : ''}${picture}${reasons(x)}${listed('found', x.found)}${listed('taught', taught)}${part('next', next.n ? next.body : '', next.n)}${listed('not_done', x.not_done)}${part('rests_on', rests.length ? kv(rests) : '')}
      ${none.length ? html`<p class="page-note">${say('unsaid', {parts: none.join(I18N.zh ? '\u3001' : ', ')})}</p>` : ''}`;
  }

  /* ---- its tries ---- */
  /* Every file it tried, the strongest first, each with its verdict over its days; one opens on the page of its research, where they
   * are compared. */
  function tried(x) {
    const {scoreOf, alike} = Researches, files = filesOf(x), goal = goalOf(x), {error} = Researches.one(goal);
    if (!files && error) return unread(error);
    const rows = files && [...files.tries].sort((a, b) => (scoreOf(b).score ?? -Infinity) - (scoreOf(a).score ?? -Infinity)), years = rows ? alike(rows, (one) => one.from && Researches.years(one.from, one.to)) : '', mark = rows ? alike(rows, Researches.markSaid) : '';
    return html`${files ? LiveTries.roads(files) : ''}${Panel.section(say('each_try'), DataTable.render('record-tries', {label: say('each_try'), rows, plain: true, key: (one) => one.trial, open: (one) => ({page: 'portfolio-studies', extra: {goal, card: one.trial, part: ''}}),
      columns: [{key: 'name', word: Researches.say('name'), say: Researches.nameOf}, {key: 'state', word: Researches.say('ended'), width: 'state', say: Researches.stateOf}, {key: 'excess', word: Researches.say('excess'), width: 'figures', sum: years, say: Researches.excess}, {key: 't', word: Researches.say('t'), width: 'figures', sum: mark, say: (one) => fmt(scoreOf(one).score, 2)}, {key: 'fall', word: Researches.say('fall'), width: 'number', least: 1, say: (one) => Researches.share(one.deepest_fall)}]}), {tools: link(say('beside'), 'portfolio-studies', 'text-btn', {goal, card: '', part: ''})})}`;
  }

  /* ---- a work opened, on a page of its own ---- */
  /* What can be read of it, a tab each: its report; the steps it took, as many as were kept (`process`, none where they are too few to
   * read); and its tries, where there are several. A finished day's report is the day's own page. */
  const SIDES = {steps: (x) => x.process, tries: (x) => x.tries > 1 && x.tries}, sideNow = (x) => SIDES[Panel.part()]?.(x) ? Panel.part() : '';
  function sides(x, now = sideNow(x)) {
    const all = ['', ...Object.keys(SIDES).filter((side) => SIDES[side](x))];
    return all.length > 1 ? tabStrip(say('views'), all.map((side) => ({word: say('view_' + (side || 'report')), action: 'record-side', value: `${keyOf(x)}:${side}`, on: side === now, count: side ? count(SIDES[side](x)) : ''}))) : '';
  }
  function side(value) {
    const [card, part] = value.split(':'), x = [...S.held?.rows || [], Researches.entry(card).value].find((one) => one && keyOf(one) === card);
    if (!part && x && reported(x)) return navigate(whole(x).page, whole(x).extra);
    if (shows() && Board.opened() === card) return Panel.choose(part);
    navigate('requests', {card, part});
  }
  const tookOf = (x) => x.finished_at ? durationText(Date.parse(x.finished_at) - Date.parse(x.opened_at)) : '';
  /* What stands beside its name: how it ended, how long it took, when, and the end of its id, which tells it from any other. */
  const headed = (x) => html`${ended(x, reported(x) ? Researches.days([x.update]).value?.days[x.update] : undefined)}${tookOf(x) ? html`<span class="thing-fact num">${icon('clock')}${tookOf(x)}</span>` : ''}<span class="thing-fact">${aged(x.finished_at || x.moved_at)}</span><span class="thing-fact run-ref"><span class="mono thing-id" data-tip="${x.id}">${idOf(x)}</span>${btnAttrs(icon('copy'), 'copy-text', x.id, 'icon-btn compact', html`aria-label="${t('Copy')}" data-tip="${t('Copy')}"`)}</span>`;
  /* What it is, at the right of its report: when it was begun, how long it took, who did it, how much was tried and how much of it
   * passed, and its id, whole and with the way to copy it; and what it was measured on. */
  function about(x) {
    const today = x.tries_list.length && Researches.one(goalOf(x)).value?.tries.some((one) => one.todays_members), studies = x.rests_on.filter((one) => one.kind === 'study').length;
    const facts = [[t('workbench.board.day'), x.kind === 'day' && x.session], [say('opened'), exactly(x.opened_at)], [say('took'), tookOf(x)], [say('by'), x.by?.host && (PRODUCERS[x.by.host] || x.by.host)], [say('tried'), x.tries > 1 ? count(x.tries) : studies > 1 ? say('studies', {n: count(studies)}) : ''], [t('workbench.page.judged_passed'), x.tries > 1 && count(x.passed)], [say('id'), hashCell(x.id, Infinity)]];
    const data = [[say('list'), x.lists?.length && Window.listsNow().name], [Researches.say('span'), x.span && html`${Researches.months(x.span.from, x.span.to)}${Researches.biased({todays_members: today}).map((one) => html`<small>${one}</small>`)}`]];
    return [[say('about'), facts], [t(dockWord('data')), data]].map(([title, rows]) => ({title, rows: rows.filter(([, value]) => value)}));
  }
  /* The name stands at once where the list has it, and the rest once it is read: until then its page has the same two columns. */
  const coming = () => Panel.beside(Panel.section(word('conclusion'), Board.held()), [{title: say('about'), rows: ['opened', 'took', 'tried', 'id'].map((name) => [say(name), Board.bar()])}]);
  function work(id) {
    const {value: x, error} = Researches.entry(id), named = x || S.held?.rows.find((one) => keyOf(one) === id), now = x && sideNow(x), name = named ? html`${Board.tile('work', named.kind)}${titleOf(named)}` : t(dockWord('requests'));
    const head = objectHead(name, '', '', x ? headed(x) : '', [], {object: true, cls: 'is-thing', views: x ? sides(x) : ''});
    if (!x) return html`${head}${error ? unread(error) : html`<div class="page-column is-thing is-reading" aria-busy="true">${Panel.own(coming)}</div>`}`;
    if (now === 'steps') return html`${head}${LiveSteps.page(x)}`;
    const drawn = () => { const {body = '', aside = []} = shown(x); return Panel.beside(report(x, body), [...about(x), ...aside]); };
    return html`${head}<div class="page-column is-thing">${Panel.own(() => now ? tried(x) : drawn())}</div>`;
  }

  /* ---- the page ---- */
  function page() {
    if (Board.opened()) return work(Board.opened());
    const head = objectHead(html`<span class="kind is-tile is-blue" aria-hidden="true">${icon('note')}</span>${t(dockWord('requests'))}`, '', '', '', [], {object: true, cls: 'is-thing is-place', views: ''}), day = dayIn(), {value: all, error} = Researches.record(day);
    if (error && !all) return html`${head}${unread(error)}`;
    if (all && !all.total && !day.day) return html`${head}<div class="page-column is-thing">${Panel.own(directions)}</div>${emptyState(say('none'), '', 'page-empty', '', {ic: 'note', ask: Researches.say('none_ask')})}`;
    clearTimeout(S.lapse);
    // Host timer: one list read, which has no wait, in the time after which what went quiet is under way no more.
    if (all?.entries.some(going)) S.lapse = setTimeout(() => { if (shows()) drawn(); }, Researches.QUIET);
    const held = all ? listed() : {};
    return html`${head}<div class="page-column is-thing">${Panel.own(directions)}${sums(held)}${table(all ? {...held, counts: all.counts} : {})}</div>`;
  }
  /* An answer came: the rows alone are drawn again while the field is typed in, so that a word being written is not cut off. */
  function drawn() {
    if (Board.opened() || document.activeElement?.dataset?.tableLook !== LIST) return patchMain();
    page();
    DataTable.paint(LIST);
  }
  function look(words) {
    clearTimeout(S.typing);
    S.typing = setTimeout(() => { S.words = words.trim(); drawn(); }, 200);
  }
  const set = (name) => (value) => { S[name] = value; DataTable.restart(LIST); patchMain(); };
  /* The works of one day, from a bar of the first page; with none named, every day's again. */
  function day(value) {
    DataTable.restart(LIST);
    if (value) return navigate('requests', {day: value});
    replaceHash({day: ''});
    patchMain();
  }
  /* A goal was opened, closed or dropped with no Task of its own: what is asked for the page is asked again. */
  const observe = () => { if (shows()) page(); };
  /* The work an update was made for, where the list has it. */
  const ofUpdate = (update) => [...Researches.record().value?.entries || [], ...S.held?.rows || []].find((x) => x.update === update);
  return {shows, page, under, drawn, ended, observe, titleOf, ofUpdate, sought, sides, side, kind: set('kind'), state: set('state'), day};
})();

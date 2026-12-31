/* The first page gives one answer: what the last day came to, over the strategy's whole line. Under it a card each for what the
 * day changed, what its review found and the agent's work, and then the research tried last. Each has the way to its page, and
 * a number stands once. The day is the Host's one value (`/api/workbench/today`), read first; the strategies and the record are
 * asked for once the day has come, and the research after them. */
const LiveOverview = (() => {
  const say = (key, slots) => t('workbench.page.overview_' + key, slots);
  const way = (key, page, extra = {}) => link(say('open_' + key), page, 'text-btn', extra);

  /* When the next update runs by itself, by the Host's own schedule; a press goes to its switch. */
  const SWITCH = ['settings', {row: 'researchUpdate'}], schedule = (v) => v.changed ? 'stopped' : v.status === 'DISABLED' ? 'off' : 'on';
  function daily() {
    const {value: v} = Settings.dailyUpdate();
    if (!v) return '';
    const state = schedule(v), failed = v.status === 'AUTOMATION_CHECK_FAILED', at = v.next_due_at && instantParts(v.next_due_at);
    const rest = failed ? say('daily_failed') : at ? say('daily_next', {when: `${pad2(at.month)}-${pad2(at.day)} ${at.hh}:${at.mm}`}) : '';
    return link(html`<span>${t('workbench.page.settings_daily')}</span><b${v.changed ? ' class="warn"' : ''}>${say('daily_' + state)}</b>${rest ? html`<span class="num">\u00b7 ${failed ? html`<b class="warn">${rest}</b>` : rest}</span>` : ''}`, SWITCH[0], 'page-daily', SWITCH[1]);
  }
  /* A first result an update brings says so, with the way to the update while none runs by itself. */
  function waited(v) {
    const {value} = Settings.dailyUpdate();
    return v.owed && value && schedule(value) !== 'on' ? html`${v.waits} ${link(say('daily_start'), SWITCH[0], 'text-btn', SWITCH[1])}` : v.waits;
  }

  /* ---- the line ---- */
  /* The strategy that runs, else the first there is: its line over a span, and over it what the last day came to, or before any
   * day of its own has a result what its backtest did beside the index. Its place is held while the strategies are read, where
   * one `ran`. */
  function strategy(v, ran) {
    const x = LiveStrategies.first(), failed = LiveStrategies.failed(), r = v?.result;
    if (!x && !failed && !(ran && x === undefined) && !v) return ''; // no day, and no strategy is known of
    const drawn = x && LiveStrategies.drawn(x, v), tested = drawn && say('tested', {ours: signedShare(drawn.ends.ours), name: x.against, index: signedShare(drawn.ends.index)});
    const day = r ? {value: r.ours, note: say('day', {day: r.day.slice(5), name: r.names[1], value: r.index})} : {value: tested || (v && x !== undefined ? LiveToday.say('unsettled') : ''), note: v ? waited(v) : ''};
    return Board.card('strategy', {name: x?.name || v?.strategy || t(dockWord('strategies')), ...day, tools: html`${drawn?.lengths || ''}${way('strategy', 'strategies')}`, answer: true}, x === undefined ? Board.held(true) : failed || drawn?.picture || '');
  }

  /* ---- the agent's work, in the order an owner reads it ---- */
  const known = (key, other) => catalogWord('workbench.page.' + key) ? t('workbench.page.' + key) : other;
  const work = (name, said, day, way) => { const words = html`<span class="work-name">${name}</span><span class="work-said">${said}</span><span class="work-day num">${day}</span>`; return html`<li class="page-item">${way ? link(words, way.page, 'page-row is-work', way.extra) : html`<div class="page-row is-work">${words}</div>`}</li>`; };
  const part = (word, body) => html`<div class="work-part"><h3>${word}</h3>${body}</div>`;
  /* What runs now: which step of how many, what the step does, and how long it has run by the Host's clock. */
  function doing(x) {
    const step = known('step_' + String(x.current_stage).replace(/^u\d{2,3}_/, ''), ''), at = Math.min(x.verified_stage_count + 1, x.total_stage_count);
    return work(known('work_' + x.task_kind, codeWords(x.task_kind)), html`${say('step', {at: count(at), all: count(x.total_stage_count)})}${step ? ` \u00b7 ${step}` : ''}`, durationOf(x));
  }
  /* What waits on the person: an agent's questions with their choices, and one line that opens on whatever else waits. */
  const waitsFor = (needs) => needs.unread ? LiveToday.say('needs_unread') : t('workbench.page.today_needs', {n: count(needs.count)});
  const waits = (needs) => needs.count || needs.unread ? html`<p class="page-asks">${btn(html`${icon('warning')}${waitsFor(needs)}${icon('arrow')}`, 'card', 'needs', 'text-btn')}</p>` : '';
  /* An update that stopped stands before all else: its strategy, what it waits for, and its day. Prices in doubt lead to where they
   * are confirmed; whatever else stopped one leads to its report, which says how to go on. */
  const IN_DOUBT = 'data.truth_review_required', priced = (needs, x) => x.reason_code === IN_DOUBT && needs.prices;
  function halted(needs, x) {
    const prices = priced(needs, x), why = prices ? t('workbench.page.overview_prices', {n: count(prices)}) : x.why;
    return work(LiveRecord.titleOf(x), Board.state('stopped', say('halted', {why})), (x.session || '').slice(5), prices ? {page: 'data'} : {page: 'requests', extra: {card: x.id}});
  }
  function damaged(read) {
    const visible = (read?.damage || []).filter((record) => !record.dates.length || !read.date || record.dates.includes(read.date));
    return visible.length ? html`<ul class="page-rows">${visible.map((record) => work(
      LiveToday.damageWord(record),
      html`<code>${record.id}</code> <code>${record.command || ''}</code> ${LiveToday.say('damage_restore')}`,
      record.ended_at ? new Date(record.ended_at).toLocaleString(I18N.zh ? 'zh-CN' : 'en-US') : ''
    ))}</ul>` : '';
  }
  const WORTH = 2; // the few worth a look, by worth and never by date, a strategy below its history first; one alone beside an update that stopped
  const found = (worth, few) => worth.length ? part(say('worth', {n: count(worth.length)}), html`<ul class="page-rows">${worth.slice(0, few).map((x) => work(x.name, x.said, aged(x.at), x.way))}</ul>`) : '';
  /* What it did a day over two weeks of the reader's own days, by kind: today's count beside the day they come to on average, over a bar a day whose press goes
   * to its works. One day alone has no average beside it. */
  const SPAN = 14, INKS = {day: 'var(--work-day)', research: 'var(--work-research)', backtest: 'var(--work-backtest)', factor: 'var(--work-factor)', model: 'var(--work-model)'}, KINDS = Object.keys(INKS);
  function done() {
    const {value, error} = Researches.record({done: SPAN, tz: Intl.DateTimeFormat().resolvedOptions().timeZone});
    if (!value) return {body: error ? Board.unread(say('done_not_read'), 'researches-again') : Board.held()};
    if (!value.days?.length) return null; // no work yet
    const rows = value.days.map(({date, counts}) => ({key: date, name: date.slice(5), of: counts, value: KINDS.reduce((n, kind) => n + (counts[kind] || 0), 0), said: [[say('done_none'), '']]})), all = rows.reduce((n, one) => n + one.value, 0), mean = all / rows.length;
    if (!all) return {body: html`<p class="page-note">${say('days_none', {n: count(SPAN)})}</p>`};
    const said = fmt(mean, Number.isInteger(mean) ? 0 : 1), many = rows.length > 1;
    return {value: say('done_today', {n: count(rows.at(-1).value)}), note: many ? say('done_mean', {n: said, days: count(rows.length)}) : '', body: Chart.bars('agent-days', {label: say('agent'), act: 'record-day', opens: say('done_open'), low: true, mark: many ? {value: mean, name: say('mean', {n: said})} : null, sorts: KINDS.map((key) => ({key, name: t('report.entry.kind.' + key), ink: INKS[key]})), rows})};
  }
  /* The researches, asked for once the strategies have come; undefined on their way, and none where they were not read. */
  function studied() {
    if (LiveStrategies.first() === undefined && !LiveStrategies.failed()) return undefined;
    const {value, error} = Researches.all();
    return value ? value.researches : error ? [] : undefined;
  }
  /* `come`: the day has been read, so the record may be; its place is held until it is. `stops`: the updates that stopped. */
  const HELD = 'held'; // before the day has come, when nothing else is asked for
  function agent(needs, come, stops = []) {
    const week = come === HELD ? undefined : come ? LiveHistory.week(studied()) : null, runs = Data.tasks().filter((x) => x.lifecycle === 'RUNNING').map(doing), asked = needs.asked();
    const low = come === true ? LiveStrategies.below() : [], said = [found([...low, ...week?.worth || []], stops.length ? 1 : WORTH), week === undefined ? html`<div class="work-held" aria-busy="true">${Board.bar()}</div>` : week ? '' : come && LiveHistory.failed()], did = come === HELD ? {body: Board.held()} : come ? done() : null;
    const parts = [stops.length && html`<div class="work-part"><ul class="page-rows">${stops.map((x) => halted(needs, x))}</ul></div>`, runs.length && part(Board.state('running', say('doing')), html`<ul class="page-rows">${runs}</ul>`), asked ? part(t('report.yours'), html`${asked}${waits(needs)}`) : '', ...said].filter((one) => one && !isBlank(one));
    const body = [did?.body, parts.length && parts].filter((one) => one && !isBlank(one));
    return did || body.length ? Board.card('agent', {name: say('agent'), value: did?.value, note: did?.note, tools: html`${asked ? '' : waits(needs)}${way('agent', 'requests')}`}, body.length ? html`<div class="work-both">${body.map((one) => html`<div>${one}</div>`)}</div>` : '') : '';
  }

  /* ---- every strategy at work, once there are two ---- */
  /* Each by its own newest day: what it changed, what its review came to or still waits for and, under its name, why its schedule could
   * not run the next. The page goes on to tell one of them; a press opens another on its own day. */
  const TONES = {good: 'passed', warn: 'watch', bad: 'failed'};
  function dayState(x) {
    if (x.unread) return Board.state('lost', explainCode(x.unread) || t('workbench.page.read_failed_why'));
    if (!x.date) return say('no_day', {day: (x.since || '').slice(5)});
    if (!x.verdict) return LiveToday.unfinished(x);
    const {words, tone} = LiveToday.verdictOf(x);
    return Board.state(TONES[tone], words);
  }
  const NOWHERE = {book: '', strategy: '', performance: '', session: '', forward_update: ''};
  const atWork = (rows) => !rows?.length ? '' : Board.card('at_work', {name: t('workbench.page.watch_at_work'), ic: 'layers'}, html`${DataTable.render('at_work_days', {label: t('workbench.page.watch_at_work'), rows, key: (x) => x.strategy_package_id, plain: true,
    ...(rows.some((x) => x.refused_day) && {under: (x) => LiveWatch.refusedDay(x)}),
    open: (x) => x.date ? {page: 'portfolio', extra: {...NOWHERE, ...LiveToday.whose({book: x.book_task_id, file: x.file}), date: x.date, list: 'changes'}} : {page: 'strategies', extra: {strategy: x.book_task_id}},
    columns: [{key: 'name', word: t('workbench.page.watch_name'), width: 'rest', say: (x) => x.strategy}, {key: 'when', word: t('workbench.page.history_day'), width: 'date', say: (x) => x.date || ''},
      {key: 'changes', word: t(dockWord('changes')), width: 'count', say: (x) => x.compared ? count(LiveToday.movedOf(x)) : ''}, {key: 'review', word: LiveToday.say('review'), say: dayState, width: 'state'}]})}<p class="page-note">${say('apart')}</p>`);

  /* ---- the day, a card each ---- */
  const changes = (v) => v.compared ? Board.card('changes', {name: t(dockWord('changes')), value: count(LiveToday.movedOf(v)), note: LiveToday.kindWords(v), tools: way('changes', 'portfolio', {...LiveToday.dayNamed(), list: 'changes'})}, LiveToday.biggest(v)) : '';
  function review(v) {
    const n = v.reviewed_as?.levels.find((x) => x.level === 'watch').count, to = LiveToday.reviewAt(v);
    return Board.card('review', {name: LiveToday.say('review'), value: v.verdict ? LiveToday.verdictOf(v).words : LiveToday.unfinished(v), note: n ? say('risks', {n: count(n)}) : '', tools: way('review', to.page, to.extra)}, LiveToday.risks(v));
  }
  const tries = () => studied() === undefined ? '' : LiveTries.card((goal) => way('tries', 'portfolio-studies', {goal}));
  /* The cards under the answer, side by side. */
  const row = (...cards) => { const all = cards.filter((one) => one && !isBlank(one)); return all.length ? html`<div class="page-cards is-row">${all}</div>` : ''; };
  /* While the first day is read the page stands in its own form, each card named over the grey of what it will say. */
  const waiting = (needs) => html`<p class="sr-only" role="status">${LiveToday.say('reading')}</p>${Board.card('strategy', {name: t(dockWord('strategies')), answer: true}, Board.held(true))}${row(...[['changes', t(dockWord('changes'))], ['review', LiveToday.say('review')]].map(([key, name]) => Board.card(key, {name}, Board.held())), agent(needs, HELD))}`;
  /* `all`: what waits on the person: an agent's own questions (`asked`), how many prices are in doubt, and what there is beside them;
   * `unprepared`: no research input is here yet, and `loaded` what has come for one; `begun`: a goal is under way. A day with no
   * positions, or one not read, says so in the day's place; the strategy and the research stand all the same. */
  function page({needs: all, unprepared, loaded = '', begun}) {
    const {value: v, error, loading} = Data.today(), today = v?.status === 'TODAY', none = v?.status === 'NO_BOOK', word = t(dockWord('overview'));
    const read = error?.body?.damage ? error.body : v;
    const head = objectHead(word, '', today ? LiveToday.report(v) : '', html`${today ? daily() : ''}${!read && unprepared ? '' : LiveToday.days(read)}`, [], {plain: true});
    const stops = (v || error) && !unprepared ? LiveHistory.stops() : [], needs = {...all, ...all.beside(stops.some((x) => priced(all, x)))};
    if (!v && !error) return html`${head}${loading && !unprepared ? html`<div class="page-column" aria-busy="true">${waiting(needs)}</div>` : agent(needs, false)}`;
    LiveToday.follow(today ? v : null, null, {needs: () => needs.count || needs.unread ? {name: waitsFor(needs), body: needs.list()} : null});
    const off = error || none && v.date ? LiveToday.instead(v, error) : '', line = strategy(today ? v : null, v?.days?.length), tried = tries(), empty = none && !v.date && LiveStrategies.first() === null && !line && !unprepared && (begun || Data.history().length) ? html`<p class="page-none">${LiveToday.say('no_day')}</p>` : '';
    return html`${head}<div class="page-column"${loading ? ' aria-busy="true"' : ''}>${off}${damaged(read)}${atWork(v?.at_work)}${today ? LiveToday.near(v) : ''}${line}${row(today ? changes(v) : '', today ? review(v) : '', agent(needs, !unprepared, stops))}${loaded}${tried}${LiveStrategies.table()}${empty}</div>`;
  }
  return {page};
})();

/* The first page: the strategy's line with what the last day came to, under it the agent's work, then a card each for what
 * the day changed, what its review found, what it holds by industry, its ten largest and the research tried last. Each has
 * its picture and the way to its page, and a number stands once. The day is the Host's one value (`/api/workbench/today`),
 * read first; the strategies and the record are asked for once the day has come, and the research after them. */
const LiveOverview = (() => {
  const say = (key, slots) => t('workbench.page.overview_' + key, slots);
  const way = (key, page, extra = {}) => link(say('open_' + key), page, 'text-btn', extra);
  const before = (value) => value == null ? '' : say('before', {value});

  /* When the next update runs by itself, by the Host's own schedule; a press goes to its switch. */
  function daily() {
    const {value: v} = Settings.dailyUpdate();
    if (!v) return '';
    const state = v.changed ? 'stopped' : v.status === 'DISABLED' ? 'off' : 'on', failed = v.status === 'AUTOMATION_CHECK_FAILED', at = v.next_due_at && instantParts(v.next_due_at);
    const rest = failed ? say('daily_failed') : at ? say('daily_next', {when: `${pad2(at.month)}-${pad2(at.day)} ${at.hh}:${at.mm}`}) : '';
    return link(html`<span>${t('workbench.page.settings_daily')}</span><b${failed || v.changed ? ' class="warn"' : ''}>${say('daily_' + state)}</b>${rest ? html`<span class="num">\u00b7 ${rest}</span>` : ''}`, 'settings', 'page-daily', {row: 'researchUpdate'});
  }

  /* ---- the line ---- */
  /* The strategy that runs, else the first there is: its line over a span, and over it what the last day came to. Its place is
   * held while the strategies are read. */
  function strategy(v) {
    const x = LiveStrategies.first(), failed = LiveStrategies.failed(), r = v?.result;
    if (!x && !failed && !v) return ''; // no day, and no strategy is known of
    const day = r ? {value: r.ours, tone: Board.toneOf(r.ours), note: say('day', {day: r.day.slice(5), name: r.names[1], value: r.index})} : v ? {value: LiveToday.say('unsettled'), note: v.waits} : {};
    const drawn = x && LiveStrategies.drawn(x, v);
    return Board.card('strategy', {ic: 'layers', name: x?.name || v?.strategy || t(dockWord('strategies')), ...day, tools: html`${drawn?.lengths || ''}${way('strategy', 'strategies')}`}, x === undefined ? html`<div class="plot-held" aria-busy="true"></div>` : failed || drawn?.picture || '');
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
  const waitsFor = (needs) => needs.unread ? LiveToday.say('needs_unread') : countText(needs.count, 'workbench.page.today_needs_one', 'workbench.page.today_needs');
  const waits = (needs) => needs.count || needs.unread ? html`<p class="page-asks">${btn(html`${icon('warning')}${waitsFor(needs)}${icon('arrow')}`, 'card', 'needs', 'text-btn')}</p>` : '';
  const WORTH = 3; // the few worth a look, by worth and never by date
  function found({done, more, worth}) {
    if (!done && !worth.length) return html`<p class="page-note">${say('week_none')}</p>`;
    return html`${Board.led(worth.length ? say('worth', {n: count(worth.length)}) : say('worth_none'), say('week', {n: count(done) + (more ? '+' : '')}))}${worth.length ? html`<ul class="page-rows">${worth.slice(0, WORTH).map((x) => work(x.name, x.said, x.day, x.way))}</ul>` : ''}`;
  }
  /* The researches, asked for once the strategies have come; undefined on their way, and none where they were not read. */
  function studied() {
    if (LiveStrategies.first() === undefined && !LiveStrategies.failed()) return undefined;
    const {value, error} = Researches.all();
    return value ? value.researches : error ? [] : undefined;
  }
  /* `come`: the day has been read, so the record may be; its place is held until it is. */
  function agent(needs, come) {
    const week = come ? LiveHistory.week(studied()) : null, runs = Data.tasks().filter((x) => x.lifecycle === 'RUNNING').map(doing), asked = needs.asked();
    const said = week === undefined ? html`<div class="work-held" aria-busy="true"></div>` : week ? week.any && found(week) : come && LiveHistory.failed();
    const parts = [runs.length && part(Board.state('running', say('doing')), html`<ul class="page-rows">${runs}</ul>`), (asked || needs.count || needs.unread) && part(t('report.yours'), html`${asked}${waits(needs)}`), said].filter(Boolean);
    return parts.length ? Board.card('agent', {ic: 'agent', name: say('agent'), tools: way('agent', 'requests')}, html`${parts}`) : '';
  }

  /* ---- the day, a card each ---- */
  const changes = (v) => v.compared ? Board.card('changes', {ic: 'swap', name: t(dockWord('changes')), value: count(LiveToday.movedOf(v)), note: LiveToday.kindWords(v), tools: way('changes', 'portfolio', {...LiveToday.dayNamed(), list: 'changes'})}, LiveToday.biggest(v)) : '';
  function review(v) {
    const n = v.reviewed_as?.levels.find((x) => x.level === 'watch').count, to = LiveToday.reviewAt(v);
    return Board.card('review', {ic: 'approve', name: LiveToday.say('review'), value: v.verdict ? LiveToday.verdictOf(v).words : LiveToday.unfinished(v.review), note: n ? say('risks', {n: count(n)}) : '', tools: way('review', to.page, to.extra)}, LiveToday.risks(v));
  }
  const holdings = (v) => Board.card('holdings', {ic: 'pie', name: LiveToday.say('holdings'), value: count(v.counts.held), note: before(v.counts.before == null ? null : count(v.counts.before)), tools: way('holdings', 'portfolio', LiveToday.dayNamed())}, LiveToday.bySector(v));
  const top = (v) => Board.card('top', {ic: 'bars', name: LiveToday.say('top'), value: v.top.now, note: before(v.top.before)}, LiveToday.largest(v));
  const tries = () => studied() === undefined ? '' : LiveTries.card((goal) => way('tries', 'portfolio-studies', {goal}));
  /* `needs`: what waits on the person, with an agent's own questions (`asked`); `unprepared`: no research input is here yet; `begun`: a goal is under way. */
  function page({needs, unprepared, begun}) {
    const {value: v, error, loading} = Data.today(), today = v?.status === 'TODAY', none = v?.status === 'NO_BOOK', word = t(dockWord('overview'));
    const head = objectHead(word, '', today ? LiveToday.report(v) : '', html`${today ? daily() : ''}${LiveToday.days(v)}`, [], {plain: true});
    if (none && v.date) return html`${head}${agent(needs, false)}${LiveToday.missed(v)}`;
    if (!v && !error) return loading ? html`${head}<div class="page-column is-reading" aria-busy="true"><p class="sr-only" role="status">${LiveToday.say('reading')}</p>${agent(needs, false)}</div>` : html`${head}${agent(needs, false)}`;
    LiveToday.follow(today ? v : null, null, {needs: () => needs.count || needs.unread ? {name: waitsFor(needs), body: needs.list()} : null});
    const line = today || none ? strategy(today ? v : null) : '', cards = [...(today ? [changes, review, holdings, top].map((of) => of(v)) : []), today || none ? tries() : ''].filter(String), empty = none && LiveStrategies.first() === null && !line && !unprepared && (begun || Data.history().length) ? html`<p class="page-none">${LiveToday.say('no_day')}</p>` : '';
    return html`${head}<div class="page-column"${loading ? ' aria-busy="true"' : ''}>${today ? LiveToday.near(v) : ''}${line}${agent(needs, true)}${cards.length ? html`<div class="page-cards">${cards}</div>` : ''}${today || none ? LiveStrategies.table() : ''}${empty}${error ? LiveToday.refused(error) : ''}</div>`;
  }
  return {page};
})();

/* What was researched, as the Host holds it: every research as a row (`/api/workbench/researches`), one whole with its tries in
 * order (`/api/experience-research`), one try opened on its two books (`/api/workbench/try`) and several on the days they share
 * (`/api/workbench/compare`); and every work whatever its kind, a page of them or one whole by its id
 * (`/api/workbench/record`), with what the days of a page came to (`/api/workbench/history`). A page asks while it is drawn.
 * The lists are read again when a Task or a goal moves, or the language does; what a try came to never changes, so it is read
 * once. */
const Researches = (() => {
  const kept = new Map();
  const say = (key, slots) => t('workbench.page.tries_' + key, slots);
  let round = 0;
  /* The last time a goal was opened, closed or dropped. */
  const GOALS = new Set(['GOAL_OPEN', 'GOAL_SUBMIT', 'GOAL_ABANDON']);
  const moved = () => (LiveActivity.retained?.() || []).flatMap((group) => group.items || []).filter((x) => GOALS.has(x.payload?.operation)).reduce((most, x) => Math.max(most, x.ordinal), 0);
  const moment = (counts = () => true) => JSON.stringify([round, I18N.zh, moved(), Data.tasks().filter(counts).map((x) => x.task_id + x.lifecycle)]), once = () => 'once ' + round;
  /* What a path answered: its value, or its error, or neither while it is on its way. The value read last stands until the
   * next one comes, asked for once the moment it was read at (`now`) has gone; the page that asked last is drawn again then. */
  function ask(path, now = moment()) {
    const held = kept.get(path) || {value: null, error: null, at: ''};
    held.on = app.page;
    if (Data.workspaceStatus !== 'ready' || held.at === now) return held;
    const next = {value: held.value, error: null, at: now, on: app.page};
    kept.set(path, next);
    void Data.read(path).then((value) => { next.value = value; }).catch((error) => { if (error.name === 'AbortError') next.at = ''; else next.error = error; })
      .finally(() => { if (kept.get(path) === next && next.on === app.page) LiveRecord.shows() ? LiveRecord.drawn() : patchMain(); });
    return next;
  }
  const all = () => ask('/api/workbench/researches');
  /* One research by its goal; the tries made for no goal are one too, asked for without an id. */
  const LOOSE = 'none', keyOf = (row) => row.goal_id || LOOSE;
  const one = (key) => ask('/api/experience-research' + (key === LOOSE ? '' : '?' + new URLSearchParams({goal_id: key})));
  const tried = (trial) => ask('/api/workbench/try?' + new URLSearchParams({trial}), once());
  const beside = (keys, kind = 'trial') => ask('/api/workbench/compare?' + new URLSearchParams(keys.map((key) => [kind, key])), once());
  /* The factor studies, with the results of the one asked for, else of the newest. */
  const factors = (study = '') => ask('/api/workbench/factors' + (study ? '?' + new URLSearchParams({study}) : ''));
  /* A page of every work, by what is asked of it, the empty left out; one whole; and the days of the updates named. */
  const record = (asked = {}) => { const said = new URLSearchParams(Object.entries(asked).filter(([, value]) => value)).toString(); return ask('/api/workbench/record' + (said && '?' + said)); };
  const entry = (id) => ask('/api/workbench/record?' + new URLSearchParams({id}));
  const TRYING = new Set(['research_experiment', 'strategy_judge']); // no study and no try changes what a day came to
  const days = (updates) => ask('/api/workbench/history?' + new URLSearchParams(updates.map((update) => ['day', update])), moment((x) => !TRYING.has(x.task_kind)));
  /* What the days of these works came to, by the update each came from: each day once, a few at a time from the first. */
  const FEW = 10;
  function told(works) {
    const updates = [...new Set(works.map((x) => x.update).filter(Boolean))], came = {days: {}, error: null};
    for (let i = 0; i < updates.length; i += FEW) {
      const {value, error} = days(updates.slice(i, i + FEW));
      if (!value) { came.error = error; break; }
      Object.assign(came.days, value.days);
    }
    return came;
  }
  const again = () => { round++; patchMain(); };

  /* ---- a try in words ---- */
  /* How it ended, by the count of tries of today: what passed the day it was judged may not pass now. */
  const ENDED = {better: 'passed', worse: 'failed', 'cannot be told from luck': 'failed', 'the span is too short to tell': 'short', 'did not run': 'stopped', 'not measured': 'none'};
  const kindOf = (x) => ENDED[x.word_today] || (x.state === 'running' ? 'running' : x.state === 'registered' ? 'queued' : 'none');
  const MOVING = {running: 'running', queued: 'waiting'}; // the shape of a try that has not ended
  const wordOf = (x) => { const kind = kindOf(x); return MOVING[kind] ? say(kind) : t('workbench.page.judged_' + kind); };
  const markOf = (x) => MOVING[kindOf(x)] || kindOf(x), stateOf = (x) => Board.state(markOf(x), wordOf(x));
  const METHODS = {'factor.screening-development': 'factor', 'alpha.model-development': 'model', 'portfolio.policy-development': 'portfolio', 'risk.covariance-development': 'risk'};
  const nameOf = (x) => x.label || [METHODS[x.method] ? say('of_' + METHODS[x.method]) : codeWords(x.method || x.file || ''), x.candidate].filter(Boolean).join(' ');
  /* Its excess in its own errors and the mark it has to pass today; a study's are its measure's own. */
  const scoreOf = (x) => { const {t: score, mark, mark_today: today} = x.measure || x; return {score, mark, today}; };
  /* What every row of a column says alike stands once, under the column's name; nothing where they differ. */
  const alike = (rows, of) => { const said = new Set(rows.map((x) => of(x)).filter((x) => x !== undefined && x !== '')); return said.size === 1 ? [...said][0] : ''; };
  const markSaid = (x) => { const {today} = scoreOf(x); return today === undefined ? undefined : say('mark', {mark: fmt(today, 2)}); };
  const share = signedShare;
  const plain = (part, places = 1) => part == null ? '' : fmt(100 * part, places) + '%';
  /* The excess over holding the whole list: a yearly one, or over the span itself where that is less than a year. */
  const excessOf = (x) => x.lead?.yearly === undefined ? x.lead?.over_the_span === undefined ? null : {part: x.lead.over_the_span, whole: true} : {part: x.lead.yearly, whole: false};
  function excess(x) { const own = excessOf(x); return own && html`<span class="${Board.toneOf(share(own.part))}">${share(own.part)}</span>${own.whole ? html` <small>${say('whole')}</small>` : ''}`; }
  const years = (from, to) => `${String(from).slice(0, 4)}\u2013${String(to).slice(0, 4)}`; // where a figure has little room
  const month = (day) => String(day).slice(0, 7), months = (from, to) => `${month(from)} \u2013 ${month(to)}`;
  /* The months a try was measured over, and beside them what makes its figures look better than they were: a list of today's
   * members holds none of those that left it. */
  const span = (x, said = months) => x.from ? [said(x.from, x.to), ...biased(x)].join(' \u00b7 ') : '', biased = (x) => x.todays_members ? [t('report.strategy.survivorship')] : [];
  /* What was asked, with the days it was measured on beside it, so that a question that names other days is seen to. */
  function question(words, measured) {
    const held = measured.filter((x) => x.from), over = held.length ? span({from: held.map((x) => x.from).sort()[0], to: held.map((x) => x.to).sort().at(-1), todays_members: held.some((x) => x.todays_members)}) : '';
    return words || over ? html`<p class="page-note tries-question">${words ? html`<span>${words}</span>` : ''}${over ? html`<span class="num">${over}</span>` : ''}</p>` : '';
  }
  /* A calendar year of a table; one that was measured on a part of it alone says on how many days. */
  const WHOLE_YEAR = 245, yearOf = ({year, sessions}) => html`${year}${sessions < WHOLE_YEAR ? html`<small class="num">${say('days', {n: count(sessions)})}</small>` : ''}`;
  return {all, one, tried, beside, factors, record, entry, days, told, moved, again, keyOf, LOOSE, kindOf, markOf, wordOf, yearOf, stateOf, nameOf, scoreOf, alike, markSaid, share, plain, excessOf, excess, month, months, years, span, biased, question, say};
})();

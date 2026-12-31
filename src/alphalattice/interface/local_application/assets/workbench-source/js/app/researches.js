/* What was researched, as the Host holds it: every research as a row (`/api/workbench/researches`), one whole with its tries in
 * order (`/api/experience-research`), one try opened on its two books (`/api/workbench/try`) and several on the days they share
 * (`/api/workbench/compare`); and every work whatever its kind, a page of them or one whole by its id
 * (`/api/workbench/record`), with what the days of a page came to (`/api/workbench/history`), and what the person said of how
 * research should go (`/api/tools/directions`). A page asks while it is drawn.
 * The lists are read again when a Task or a goal moves, or the language does; what a try came to never changes, so it is read
 * once. */
const Researches = (() => {
  const kept = new Map();
  const say = (key, slots) => t('workbench.page.tries_' + key, slots);
  let round = 0;
  /* The last time a goal was opened, closed or dropped, the person's directions changed, or a lesson was recorded or weighed. */
  const GOALS = new Set(['GOAL_OPEN', 'GOAL_SUBMIT', 'GOAL_ABANDON', 'DIRECTION_KEEP', 'DIRECTION_TAKE_BACK', 'RECORD_JUDGE', 'EXPERIENCE_RECORD', 'EXPERIENCE_WEIGH', 'EXPERIENCE_ABOUT']);
  const lastOf = (all) => all.reduce((most, x) => Math.max(most, x.ordinal), 0), fed = () => (LiveActivity.retained?.() || []).map((group) => group.items || []);
  const moved = () => lastOf(fed().flat().filter((x) => GOALS.has(x.payload?.operation)));
  /* The last the activity feed holds of a work, by its goal, its update or its Task, with what a Task of it did since. */
  const isOf = (id) => ({task_id, payload: p}) => [task_id, p?.goal_id, p?.task_id, p?.subject?.goal_id, p?.subject?.update_task_id].includes(id);
  const heard = (id) => lastOf(fed().filter((items) => items.some(isOf(id))).flat());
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
  /* Whether anything the page shown asked for is still on its way, with no earlier answer in its place. */
  const reading = () => [...kept.values()].some((x) => x.on === app.page && x.at && !x.value && !x.error);
  /* An answer that never changes, read once. */
  const held = (path) => ask(path, once());
  const all = () => ask('/api/workbench/researches');
  /* One research by its goal; the tries made for no goal are one too, asked for without an id. */
  const LOOSE = 'none', keyOf = (row) => row.goal_id || LOOSE;
  const one = (key) => ask('/api/experience-research' + (key === LOOSE ? '' : '?' + new URLSearchParams({goal_id: key})));
  const QUIET = 15 * 6e4; // after so long without a move a goal is under way no more, so the list is asked for again
  /* What a try came to never changes; the sessions since its file was written do as each closes, whether or not anything runs. */
  const tried = (trial) => ask('/api/workbench/try?' + new URLSearchParams({trial}), `${once()} ${Math.floor(Date.now() / QUIET)}`);
  const beside = (keys, kind = 'trial') => held('/api/workbench/compare?' + new URLSearchParams(keys.map((key) => [kind, key])));
  /* What the workspace's models are, by the days they scored and what each leans on. */
  const models = () => ask('/api/workbench/models?' + new URLSearchParams({language: I18N.zh ? 'zh' : 'en'}));
  /* Where a factor puts the companies on the newest day it holds a value. */
  const factor = (id) => ask('/api/workbench/factor?' + new URLSearchParams({factor: id}));
  /* The factor studies, with the results of the one asked for, else of the newest. */
  const factors = (study = '') => ask('/api/workbench/factors' + (study ? '?' + new URLSearchParams({study}) : ''));
  /* A page of every work, by what is asked of it, the empty left out; one whole; and the days of the updates named. */
  const record = (asked = {}) => { const said = new URLSearchParams(Object.entries(asked).filter(([, value]) => value)).toString(); return ask('/api/workbench/record' + (said && '?' + said), `${moment()} ${Math.floor(Date.now() / QUIET)}`); };
  /* Everyone who does the research; and one of them, with the text of a version and what moved since another. Of these the one asked
   * for last is kept alone, so that the page holds the texts it shows and no more. */
  const TEAM = '/api/workbench/team', team = () => ask(TEAM);
  function member(asked) {
    const path = TEAM + '?' + new URLSearchParams(Object.entries(asked).filter(([, value]) => value));
    for (const key of kept.keys()) if (key.startsWith(TEAM + '?') && key !== path) kept.delete(key);
    return ask(path);
  }
  /* What AlphaLattice is made of; whether a part is in use and how often it was used move with the work. */
  const plugins = () => ask('/api/workbench/plugins?' + new URLSearchParams({language: I18N.zh ? 'zh' : 'en'}));
  const checked = () => held('/api/models'); // the checks each model passes, which run its fits: asked for where one of them bars it
  /* How the works or the tools' calls went over some days, on the reader's own clock. */
  const COUNTS = {'tool-counts': '/api/workbench/tool-counts', 'work-counts': '/api/workbench/work-counts'};
  const counts = (page, {span, tool = ''}) => ask(COUNTS[page] + '?' + new URLSearchParams({span, tz: Intl.DateTimeFormat().resolvedOptions().timeZone, ...(tool ? {tool} : {})}));
  const directions = () => ask('/api/tools/directions'); // what the person said of how research should go
  /* The last move of a work under way that has been still for so long: the Host may call it finished by now, with nothing in the feed. */
  const stilled = new Map(), still = (id) => {
    const {state, moved_at: at} = kept.get(pathOf('/api/workbench/record', {id}))?.value || {};
    if (state === 'running' && Date.now() - Date.parse(at) > QUIET) stilled.set(id, at);
    return stilled.get(id) || '';
  };
  const pathOf = (path, more) => path + '?' + new URLSearchParams(more), work = (path, id, more) => ask(pathOf(path, more), `${moment()} ${heard(id)} ${still(id)}`);
  const entry = (id) => work('/api/workbench/record', id, {id});
  const steps = (goal) => work('/api/workbench/process', goal, {goal_id: goal}); // how it was done
  const step = (goal, key) => work('/api/workbench/process', goal, {goal_id: goal, step: key}); // one step, its texts whole
  /* How many steps each of these goals took and how many were lost, by its id: a few goals at a time from the first. */
  function walked(works) {
    const goals = works.filter((x) => x.source === 'goal').map((x) => x.id), came = {};
    for (let i = 0; i < goals.length; i += FEW) {
      const {value} = ask('/api/workbench/process?' + new URLSearchParams(goals.slice(i, i + FEW).map((id) => ['of', id])));
      if (!value) break;
      Object.assign(came, value.works);
    }
    return came;
  }
  const TRYING = new Set(['research_experiment', 'strategy_judge', 'strategy_set']); // no study and no try changes what a day came to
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
  /* The finished works that wait for the person's word, and those that have one. One just given moves its work to the others at once,
   * and what stands is asked for again. */
  const WORDS = '/api/workbench/words', words = () => ask(WORDS);
  function judged(id, word) {
    const {value} = words(), others = (side) => value[side].filter((x) => x.id !== id), x = [...value.waiting, ...value.judged].find((one) => one.id === id);
    const waiting = others('waiting'), had = value.waiting.length - waiting.length;
    Object.assign(value, {waiting, judged: [{...x, judged: word}, ...others('judged')], counts: {waiting: value.counts.waiting - had, judged: value.counts.judged + had}});
    again();
  }

  /* What was learned, by what is asked of it: a state, the page after one, one lesson, or the works behind a number. One asked for at a
   * place in the log (`at`, or where a page goes on `from`) never changes; those of the place asked for last alone are kept. */
  const LESSONS = '/api/workbench/lessons?', placeOf = (path) => { const said = new URLSearchParams(path.slice(LESSONS.length)); return said.get('at') || said.get('from')?.split(':')[0] || ''; };
  function lessons(asked = {}) {
    const path = LESSONS + new URLSearchParams(Object.entries(asked).filter(([, value]) => value)), place = placeOf(path);
    if (!place) return ask(path.replace(/\?$/, ''));
    for (const key of kept.keys()) if (key.startsWith(LESSONS) && placeOf(key) && placeOf(key) !== place) kept.delete(key);
    return held(path);
  }

  /* ---- a try in words ---- */
  /* How it ended, by the count of tries of today: what passed the day it was judged may not pass now. */
  const ENDED = {better: 'passed', 'cannot be told on this list': 'untold', 'cannot be told from the files before it': 'repeats', worse: 'failed', 'cannot be told from luck': 'failed', 'the span is too short to tell': 'short', 'did not run': 'stopped', 'not measured': 'none'};
  const endedAs = (word) => ENDED[word] || 'none';
  const kindOf = (x) => ENDED[x.word_today] || (x.state === 'unreadable' ? 'elsewhere' : x.state === 'damaged' ? 'lost' : x.state === 'running' ? 'running' : x.state === 'registered' ? 'queued' : 'none');
  const MOVING = {running: 'running', queued: 'waiting'}; // the shape of a try that has not ended
  /* One that ended and whose scorecard this workspace does not hold has no word: it says where that is not. */
  const wordOf = (x) => t('workbench.page.judged_' + kindOf(x));
  const markOf = (x) => MOVING[kindOf(x)] || kindOf(x), stateOf = (x) => Board.kind('result', kindOf(x));
  const METHODS = {'factor.screening-development': 'factor', 'alpha.model-development': 'model', 'portfolio.policy-development': 'portfolio', 'risk.covariance-development': 'risk'};
  const nameOf = (x) => x.name || x.label || [METHODS[x.method] ? say('of_' + METHODS[x.method]) : codeWords(x.method || x.file || ''), x.candidate].filter(Boolean).join(' ');
  /* Its excess in its own errors and the mark it has to pass today; a study's are its measure's own. */
  const scoreOf = (x) => { const {t: score, mark, mark_today: today} = x.measure || x; return {score, mark, today}; };
  /* What every row of a column says alike stands once, under the column's name; nothing where they differ. */
  const alike = (rows, of) => { const said = new Set(rows.map((x) => of(x)).filter((x) => x !== undefined && x !== '')); return said.size === 1 ? [...said][0] : ''; };
  const markSaid = (x) => { const {today} = scoreOf(x); return today === undefined ? undefined : say('mark', {mark: fmt(today, 2)}); };
  const share = signedShare;
  const plain = (part, places = 1) => part == null ? '' : fmt(100 * part, places) + '%';
  /* The excess over holding the whole list: a yearly one, or over the span itself where that is less than a year. */
  const excessOf = (x) => x.lead?.yearly === undefined ? x.lead?.over_the_span === undefined ? null : {part: x.lead.over_the_span, whole: true} : {part: x.lead.yearly, whole: false};
  function excess(x, toned = true) { const own = excessOf(x); return own && html`<span class="${toned ? Board.toneOf(share(own.part)) : ''}">${share(own.part)}</span>${own.whole ? html` <small>${say('whole')}</small>` : ''}`; }
  const years = (from, to) => `${String(from).slice(0, 4)}\u2013${String(to).slice(0, 4)}`; // where a figure has little room
  const month = (day) => String(day).slice(0, 7), months = (from, to) => `${month(from)} \u2013 ${month(to)}`;
  /* The months a try was measured over, and beside them what makes its figures look better than they were: a list of today's
   * members holds none of those that left it, and holds the others in years before they joined it. */
  const span = (x, said = months) => x.from ? [said(x.from, x.to), ...biased(x)].join(' \u00b7 ') : '', biased = (x) => x.todays_members ? [t('report.strategy.survivorship')] : [];
  /* The line a research's page opens with: its name and what was asked, and at its end when it was worked on last and the way to its
   * report. */
  const heading = (name, {question = '', at = '', goal = ''}) => Board.title(name, '', html`${at ? html`<span class="page-note">${aged(at)}</span>` : ''}${goal ? link(t('workbench.page.today_whole'), 'requests', 'text-btn', {card: goal, part: ''}) : ''}`, question);
  /* A calendar year of a table; one that was measured on a part of it alone says on how many days. */
  const WHOLE_YEAR = 245, yearOf = ({year, sessions}) => html`${year}${sessions < WHOLE_YEAR ? html` <small class="num">${say('days', {n: count(sessions)})}</small>` : ''}`;
  /* What stands beside a verdict and never moves it, of a judged file and of a strategy alike: its excess with trading two and three
   * times as dear, and the sessions since it was written, with what it came to on those it was tested on once they are enough. */
  function robust({at_costs: dearer = [], since_written: since} = {}) {
    const far = ({error}, value, how) => ({value, error: how(error)}), rows = [];
    if (dearer.length) rows.push([say('dearer'), html`<span class="num" data-tip="${say('dearer_tip')}" tabindex="0">${dearer.map(({times, lead}, i) => html`${i ? ' \u00b7 ' : ''}<span class="nowrap">${say('dearer_at', {n: times, ...far(lead, share(lead.yearly), plain)})}</span>`)}</span>`]);
    if (since) {
      const {lead, ranking, needed} = since, n = count(since.judged), rank = (value) => fmt(value, 3);
      const note = lead ? say('since_excess', {n, ...far(lead, share(lead.over_the_span), plain)}) : ranking ? say('since_ic', {n, ...far(ranking, rank(ranking.mean), rank)}) : since.sessions < needed ? say('since_waits', {n: count(needed)}) : say('since_tested', {n});
      rows.push([say('since'), html`<span class="num" data-tip="${say('since_tip', {day: since.written})}" tabindex="0">${t('workbench.page.tries_since_days', {n: count(since.sessions)})}</span><small>${note}</small>`]);
    }
    return {title: say('robust'), rows};
  }
  /* How many were tried and how many of them pass, on every page in the same words. */
  const tally = (n, passed) => say('row', {n: count(n), passed: count(passed)});
  return {QUIET, held, reading, tally, all, words, judged, lessons, one, tried, beside, models, factor, factors, record, counts, directions, team, member, plugins, checked, entry, steps, step, walked, days, told, moved, again, keyOf, LOOSE, kindOf, endedAs, markOf, wordOf, yearOf, WHOLE_YEAR, stateOf, nameOf, scoreOf, alike, markSaid, share, plain, excessOf, excess, robust, month, months, years, span, biased, heading, say};
})();

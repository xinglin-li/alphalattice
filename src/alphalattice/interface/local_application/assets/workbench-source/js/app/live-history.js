/* The days that ran and the work of a week, for the pages beside the library: both out of the one list of what was done
 * (`Researches.record`), so that a number is the same on every page. */
const LiveHistory = (() => {
  const S = {asked: false}, RECENT = 20; // the newest days, read for what each changed and how its review came out
  const say = (key, slots) => t('workbench.page.history_' + key, slots);

  /* What was done last, and the newest of its days, one that ran twice by its newest run; `days` is missing while the first of
   * them are on their way, and both where they were not read (`error`). */
  function held() {
    const {value, error} = Researches.record();
    if (!value) return {error};
    const works = value.entries.filter((x) => x.update).slice(0, RECENT), {days, error: lost} = Researches.told(works), all = Object.values(days), seen = new Set();
    const once = ({book, day}) => { const of = `${book} ${day}`; return day && !seen.has(of) && seen.add(of); };
    return {done: value, error: lost, days: works.length && !all.length ? undefined : all.filter(once).sort((a, b) => b.day.localeCompare(a.day))};
  }

  /* A day opens on what it changed, by the update that made it. */
  const way = ({book, day, update}) => ['portfolio', {performance: 'forward', book, date: day, forward_update: update, session: '', list: 'changes'}];
  /* The days one strategy ran, the newest first, each with the way to it; undefined while they are read, null where they were
   * not. */
  function ran(book) {
    const {days, error} = held();
    return days ? days.filter((x) => x.book === book).map((x) => ({...x, way: way(x)})) : error ? null : undefined;
  }
  /* What each day of a strategy held and what its review came to, for the list a day is chosen from; asked for once the day in
   * view has come, and empty until it is read. */
  function noted(book) {
    if (!Data.today().loading) S.asked = true;
    const said = ({counts, verdict, waits}) => [counts ? t('workbench.page.holdings_stocks', {n: count(counts.held)}) : '', verdict ? t('report.' + verdict.word, verdict.slots) : waits ? LiveToday.unfinished(waits) : ''].filter(Boolean).join(' \u00b7 ');
    return new Map((S.asked && held().days || []).filter((x) => x.book === book).map((x) => [x.day, said(x)]));
  }

  /* ---- the work of the last days ---- */
  const WEEK = 7 * 864e5;
  /* Where a day's report is: the day in view has its own, and another day is read first. */
  function report({book, day, update}) {
    const v = Data.today().value;
    return v?.selector?.update_task_id === update ? LiveToday.reportAt(v) : {page: 'overview', extra: {performance: 'forward', book: book || '', date: day, forward_update: update, session: '', open: 'report'}};
  }
  /* How much was finished in seven days, and what of it is worth a look, by worth: a research with tries that pass, the most of
   * them first, then the last day's review where it names a risk in what is held. Undefined while the list, its days or the
   * `researches` are read, null where they were not; `any` is whether anything was ever done, and `more` that the week began
   * before what was read. */
  function week(researches) {
    const {done, days, error} = held();
    if (!done || !days || !researches) return error && !days ? null : undefined;
    const since = Date.now() - WEEK, inside = (x) => Date.parse(x.finished_at || x.moved_at) >= since, [last] = days, risky = last?.watched && done.entries.find((x) => x.update === last.update && inside(x));
    const passed = researches.filter((x) => x.passed_today && Date.parse(x.asked_at) >= since).sort((a, b) => b.passed_today - a.passed_today)
      .map((x) => ({key: x.goal_id, name: LiveTries.titleOf(x), said: Board.state('passed', say('passed', {n: count(x.passed_today), all: count(x.tried)})), at: x.asked_at, way: {page: 'portfolio-studies', extra: {goal: Researches.keyOf(x)}}}));
    const watched = risky ? [{key: last.update, name: LiveRecord.titleOf(risky), said: Board.state('watch', t('workbench.page.overview_risks', {n: count(last.watched)})), at: risky.finished_at || risky.moved_at, way: report(last)}] : [];
    return {any: done.total > 0, done: done.entries.filter((x) => x.state === 'finished' && inside(x)).length, more: Boolean(done.next) && done.entries.every(inside), worth: [...passed, ...watched]};
  }
  /* The last update of each strategy where it stopped, the newest first: one that a later update may be of its strategy has been
   * gone on from. */
  function stops() {
    const days = (held().done?.entries || []).filter((x) => x.kind === 'day');
    return days.filter((x, at) => x.state === 'stopped' && !days.slice(0, at).some((one) => !x.strategy || !one.strategy || one.strategy === x.strategy));
  }
  const failed = () => { const {days, error} = held(); return error && !days ? notRead(t('workbench.page.record_not_read'), error, '', btn(t('Try again'), 'researches-again')) : ''; };

  return {ran, noted, week, stops, failed, observe: () => { if (LiveStrategies.shows()) held(); }};
})();

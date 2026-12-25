/* Data: is it fresh, is it whole, and does a gap change a result. How far the prices go and how many filings are held; how
 * much of the list each kind of data covers and the day it goes to; and what each gap changes, the companies not used
 * opened from their line. It draws the Host's one value (`/api/workbench/data`), and `LiveWorkspace` the
 * updates and the issues around it. */
const LivePrices = (() => {
  const S = {key: '', value: null, error: null, again: 0, reading: null};
  const say = (key, slots) => t('workbench.page.data_' + key, slots);
  const many = (n, key, slots = {}) => pluralText(n, 'workbench.page.data_' + key + '_one', 'workbench.page.data_' + key, {n: count(n), ...slots});

  /* ---- the read: again when a Task ends, since an update brings prices and may settle a company ---- */
  function read() {
    if (Data.workspaceStatus !== 'ready') return;
    const language = I18N.zh ? 'zh' : 'en', key = JSON.stringify([language, S.again, Data.tasks().filter((x) => x.lifecycle === 'SUCCEEDED').map((x) => x.task_id)]);
    if (S.key === key) return;
    const reading = S.reading = {};
    Object.assign(S, {key, error: null, value: S.language === language ? S.value : null, language});
    void Data.read('/api/workbench/data?' + new URLSearchParams({language})).then((v) => { if (S.reading === reading) S.value = v.status === 'PREPARED' ? v : null; })
      .catch((error) => { if (S.reading === reading) { if (error.name === 'AbortError') S.key = ''; else S.error = error; } })
      .finally(() => { if (S.reading === reading && app.page === 'data') patchMain(); });
  }

  const years = (sessions) => sessions / 252, out = (v) => v.companies.filter((x) => x.why);
  /* How far the prices go and how much of the list they cover, the price issues that wait, and the filings held. */
  const reading = () => html`<span class="ph ph-short" aria-label="${t('Reading')}"></span>`; // a figure whose owner has not answered yet
  function figures(v, {waits, settled}) {
    const filed = v.kinds.find((x) => x.kind === 'filings').through;
    const cells = [
      {name: say('stands'), value: v.through, note: say('closed', {day: v.closed.slice(5)})},
      {name: say('used'), value: count(v.used), note: say('listed', {n: count(v.companies.length)})},
      {name: say('history'), value: many(Math.round(years(v.sessions)), 'years'), note: say('since', {day: v.since})},
      {name: say('issues'), value: waits === null ? reading() : count(waits), note: settled ? say('issues_settled', {n: count(settled)}) : ''},
      {name: say('kind_filings'), value: count(v.filings), note: filed ? say('filings_to', {day: onDay(filed)}) : say('filings_none')},
    ];
    return Board.strip(cells, t(dockWord('data')));
  }
  /* A row for each kind of data: the part of the list it covers, and the day it goes to. The index is one line of its own. */
  const onDay = (at) => { if (!at) return ''; if (at.length === 10) return at.slice(5); const x = instantParts(at); return `${pad2(x.month)}-${pad2(x.day)}`; };
  function picture(v) {
    const list = v.companies.length, rows = v.kinds.map(({kind, covered, through}) => ({name: say('kind_' + kind), part: covered ?? list, beside: list - (covered ?? list), said: covered === null ? say('kind_index_said') : t('workbench.page.review_companies', {n: count(covered)}), besides: onDay(through)}));
    return Board.card('kinds', {ic: 'bars', name: say('kinds')}, html`<p class="card-led"><span>${say('kinds_note', {n: count(list)})}</span></p>${Chart.rows({label: say('kinds'), rows, names: [say('has'), say('lacks')], stack: true})}`);
  }
  /* What is missing, and what that changes in a result. */
  function gaps(v, backfilled) {
    const missing = out(v), young = missing.filter((x) => x.why === 'young').length, span = count(Math.round(years(v.sessions)));
    const whose = `${many(missing.length, 'gap_out')}${young ? say('gap_out_young', {n: count(young), years: span}) : ''}`;
    const all = [
      v.late && [many(v.late, 'gap_late'), say('gap_late_then')],
      missing.length && [btnAttrs(whose, 'card', OUT, 'text-btn'), say('gap_out_then')],
      backfilled && [say('gap_left'), say('gap_left_then')],
    ].filter(Boolean);
    return all.length ? Board.card('gaps', {ic: 'info', name: say('gaps')}, html`<ul class="data-gaps">${all.map(([what, then]) => html`<li><span>${what}</span><b>${then}</b></li>`)}</ul>`) : '';
  }
  /* ---- the companies not used, opened from the line that counts them: each reason once, and under it its companies ---- */
  const OUT = 'out', WHYS = ['young', 'history', 'prices', 'sector'];
  function opened(v, key) {
    if (key !== OUT) return null;
    const span = count(Math.round(years(v.sessions)));
    const group = (why) => {
      const held = out(v).filter((x) => x.why === why), word = say('why_' + why, {years: span}), young = why === 'young';
      const columns = [{key: 'name', word: t('workbench.page.review_company'), say: (x) => html`${x.name}${x.name === x.ticker ? '' : html`<small>${x.ticker}</small>`}`, by: (x) => x.name},
        young && {key: 'years', word: say('years_held'), width: 'number', say: (x) => fmt(x.years, 1), by: (x) => x.years}].filter(Boolean);
      return held.length ? Panel.section(html`${word} \u00b7 ${t('workbench.page.review_companies', {n: count(held.length)})}`, DataTable.render('prices-' + why, {label: word, rows: held, key: (x) => x.ticker, columns, order: [young ? 'years' : 'name'], plain: true})) : '';
    };
    return {name: many(out(v).length, 'out'), body: html`${WHYS.map(group)}`};
  }
  /* `around`: what the workspace's own reads say beside it: {waits, settled, backfilled}. */
  function report(around) {
    if (S.error) return notRead(say('not_read'), S.error, '', btn(t('Try again'), 'prices-again'));
    const v = S.value;
    if (!v) return skeleton('rows');
    Panel.follow({read: (key) => opened(v, key)});
    return html`${figures(v, around)}<div class="page-cards is-led">${picture(v)}${gaps(v, around.backfilled)}</div>`;
  }
  return {read, report, late: () => S.value?.late ?? null, again: () => { S.again++; patchMain(); }};
})();

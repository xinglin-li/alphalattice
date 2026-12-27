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
    void Data.read('/api/workbench/data?' + new URLSearchParams({language})).then((v) => { if (S.reading === reading) S.value = v; })
      .catch((error) => { if (S.reading === reading) { if (error.name === 'AbortError') S.key = ''; else S.error = error; } })
      .finally(() => { if (S.reading === reading && ['data', 'issues'].includes(app.page)) patchMain(); });
  }

  const listed = (v) => v.listed ?? v.companies.length; // the example has the number alone, and by name those not used
  const years = (sessions) => sessions / 252, out = (v) => v.companies.filter((x) => x.why);
  /* How far the prices go and how much of the list they cover, the price issues that wait, and the filings held. */
  function figures(v, {waits, settled}) {
    const filed = v.kinds.find((x) => x.kind === 'filings').through;
    const cells = [
      {name: say('stands'), value: v.through.slice(5), tip: v.through, note: say('closed', {day: v.closed.slice(5)})},
      {name: say('used'), value: count(v.used), note: say('listed', {n: count(listed(v))})},
      {name: say('history'), value: many(Math.round(years(v.sessions)), 'years'), note: say('since', {day: v.since})},
      {name: say('issues'), value: waits === null ? undefined : count(waits), note: settled ? say('issues_settled', {n: count(settled)}) : ''},
      {name: say('kind_filings'), value: count(v.filings), note: filed ? aged(filed, say('filings_to', {day: ago(filed)})) : say('filings_none')},
    ];
    return Board.strip(cells, t(dockWord('data')));
  }
  /* A row for each kind of data: the part of the list it covers, and how old the last of it is. The index is one line of its own. */
  function kinds(v) {
    const list = count(listed(v)), columns = [
      {key: 'kind', word: say('kind'), say: (x) => say('kind_' + x.kind)},
      {key: 'covers', word: say('covers'), width: 'figures', say: (x) => x.covered === null ? say('kind_index_said') : html`${count(x.covered)} <small>/ ${list}</small>`},
      {key: 'through', word: say('through'), width: 'date', say: (x) => aged(x.through)},
    ];
    return Board.card('kinds', {name: say('kinds')}, html`<p class="card-led"><span>${say('kinds_note', {n: list})}</span></p>${DataTable.render('kinds', {label: say('kinds'), rows: v.kinds, key: (x) => x.kind, columns, plain: true})}`);
  }
  /* What the person's own sources brought: a row for each kind of it, with whose it is and the day it goes to. */
  function sources() {
    const rows = S.value?.sources || [];
    return rows.length ? Board.card('sources', {name: say('sources')}, DataTable.render('sources', {label: say('sources'), rows, key: (x) => x.kind + ':' + x.source, plain: true, columns: [
      {key: 'source', word: say('source'), say: (x) => x.source}, {key: 'kind', word: say('kind'), say: (x) => say('kind_' + x.kind)},
      {key: 'whose', word: say('whose'), say: (x) => x.whose}, {key: 'through', word: say('through'), width: 'date', say: (x) => x.through ? aged(x.through) : ''}]})) : '';
  }
  /* What is missing, and what that changes in a result. */
  function gaps(v, backfilled) {
    const missing = out(v), of = (why) => missing.filter((x) => x.why === why).length, young = of('young'), fresh = of('new'), span = count(Math.round(years(v.sessions)));
    const whose = `${many(missing.length, 'gap_out')}${young ? say('gap_out_young', {n: count(young), years: span}) : ''}${fresh ? say('gap_out_new', {n: count(fresh)}) : ''}`;
    const all = [
      v.missing && [say('gap_late', {day: when(v.missing.closes)}), say('gap_late_then', {day: when(v.missing.holdings)})],
      missing.length && [btnAttrs(whose, 'card', OUT, 'text-btn'), say('gap_out_then')],
      backfilled && [say('gap_left'), say('gap_left_then')],
    ].filter(Boolean);
    return all.length ? Board.card('gaps', {name: say('gaps')}, html`<ul class="data-gaps">${all.map(([what, then]) => html`<li><span>${what}</span><b>${then}</b></li>`)}</ul>`) : '';
  }
  /* ---- the companies not used, opened from the line that counts them: each reason once, and under it its companies ---- */
  const OUT = 'out', WHYS = ['new', 'young', 'history', 'prices', 'sector'];
  function opened(v, key) {
    if (key !== OUT) return null;
    const span = count(Math.round(years(v.sessions)));
    const group = (why) => {
      const held = out(v).filter((x) => x.why === why), word = say('why_' + why, {years: span}), young = why === 'young', fresh = why === 'new';
      const columns = [{key: 'name', word: t('workbench.page.review_company'), say: (x) => html`${x.name}${x.name === x.ticker ? '' : html`<small>${x.ticker}</small>`}`, by: (x) => x.name},
        young && {key: 'years', word: say('years_held'), width: 'number', say: (x) => fmt(x.years, 1), by: (x) => x.years},
        fresh && {key: 'sessions', word: say('sessions_held'), width: 'number', say: (x) => count(x.sessions), by: (x) => x.sessions},
        fresh && {key: 'ranked', word: say('ranked_from'), say: (x) => x.ranked_from, by: (x) => x.ranked_from}].filter(Boolean);
      return held.length ? Panel.section(html`${word} \u00b7 ${countText(held.length, 'workbench.page.review_companies_one', 'workbench.page.review_companies')}`, DataTable.render('prices-' + why, {label: word, rows: held, key: (x) => x.ticker, columns, order: [young ? 'years' : 'name'], plain: true})) : '';
    };
    return {name: many(out(v).length, 'out'), body: html`${WHYS.map(group)}`};
  }
  /* The same while they are read. */
  const waiting = () => html`${Board.strip(['stands', 'used', 'history', 'issues', 'kind_filings'].map((key) => ({name: say(key), note: Board.bar()})), t(dockWord('data')))}<div class="page-cards">${['kinds', 'gaps'].map((key) => Board.card(key, {name: say(key)}, Board.held()))}</div>`;
  /* `around`: what the workspace's own reads say beside it: {waits, settled, backfilled}. */
  function report(around) {
    if (S.error) return Board.unread(say('not_read'), 'prices-again');
    const v = S.value;
    if (!v) return waiting();
    if (v.status !== 'PREPARED') return '';
    Panel.follow({read: (key) => opened(v, key)});
    return html`${figures(v, around)}<div class="page-cards">${kinds(v)}${gaps(v, around.backfilled)}${sources()}</div>`;
  }
  /* How many days with a close have no prices: undefined while it is read, null where it is not known. */
  const late = () => S.value || S.error ? S.value?.late ?? null : undefined;
  /* ---- while the first prices come (`PREPARATION_PREVIEW`): how many of the companies have theirs, and of those the ten that rose
   * most in a year; a first look, and never what a result reads ---- */
  function loaded(p) {
    const m = p?.status === 'PREVIEW' ? p.market : null, names = I18N.zh ? p?.presentation?.companies : null, word = (key, slots) => t('workbench.page.loaded_' + key, slots);
    if (!m) return '';
    const rows = (m.listings || []).filter((x) => Number.isFinite(x.return_12m)).sort((a, b) => b.return_12m - a.return_12m).slice(0, 10), {breadth: b} = m;
    const move = (key) => ({key, word: word(key), width: 'number', say: (x) => { const said = signedShare(x[key], 1); return html`<span class="${Board.toneOf(said)}">${said}</span>`; }});
    return Board.card('loaded', {name: word('name'), value: word('count', {n: count(m.loaded), all: count(m.candidates)}), note: b?.listings_with_a_month ? word('month', {up: fmt(100 * b.share_up_1m, 0) + '%', median: signedShare(b.median_return_1m, 1)}) : ''},
      html`${meter({kind: 'progress', now: m.loaded, max: m.candidates, label: word('name')})}${rows.length ? DataTable.render('loaded', {label: word('rows'), rows, key: (x) => x.listing_id, plain: true, columns: [
        {key: 'name', word: word('rows'), say: (x) => LiveToday.company({name: names?.[x.listing_id] || x.name, ticker: x.symbol})}, {key: 'last_close', word: word('last_close'), width: 'number', say: (x) => fmt(x.last_close, 2)}, move('return_1m'), move('return_12m')]}) : ''}`);
  }
  const nameOf = (ticker) => S.value?.companies?.find((x) => x.ticker === ticker)?.name || '';
  return {read, report, sources, loaded, late, nameOf, again: () => { S.again++; patchMain(); }};
})();

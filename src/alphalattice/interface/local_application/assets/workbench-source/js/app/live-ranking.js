/* Models: is the model in use still good, and is it getting worse. One model in use at a time: how it stands in a word, its
 * figures, each in a card with its picture: how the order of its scores agreed with the returns that followed, month by month,
 * whether that holds, and what its first names earned; then every model trained here in one table, each opened in the panel. It draws the Host's one value
 * (`/api/workbench/models`). The methods a model can be trained with, and the plugins, open from the page's menu. */
const LiveRanking = (() => {
  const S = {key: '', value: null, error: null, again: 0};
  const say = (key, slots) => t('workbench.page.model_' + key, slots);
  const KINDS = 'kinds'; // what the menu opens in the panel
  const shows = () => app.page === 'alpha' && !hashParams().get('study');

  /* ---- the read: again when a Task ends, since a study trains a model and an update scores another day ---- */
  function read() {
    if (Data.workspaceStatus !== 'ready') return;
    const language = I18N.zh ? 'zh' : 'en', key = JSON.stringify([language, S.again, Data.tasks().filter((x) => x.lifecycle === 'SUCCEEDED').map((x) => x.task_id)]);
    if (S.key === key) return;
    const reading = S.reading = {};
    Object.assign(S, {key, error: null, value: S.language === language ? S.value : null, language});
    void Data.read('/api/workbench/models?' + new URLSearchParams({language})).then((v) => { if (S.reading === reading) S.value = v; })
      .catch((error) => { if (S.reading === reading) { if (error.name === 'AbortError') S.key = ''; else S.error = error; } })
      .finally(() => { if (S.reading === reading && shows()) patchMain(); });
  }

  /* ---- a model in words and figures ---- */
  const nameOf = (m) => m.name || methodWords(m.method);
  const MARKS = {holds: 'passed', fading: 'watch', unproven: 'short'};
  const stateOf = (m) => m.standing ? Board.state(MARKS[m.standing], say(m.standing)) : Board.state('none', say('no_record'));
  const days = (n) => pluralText(n, 'workbench.page.model_day_one', 'workbench.page.model_day', {n: count(n)});
  const ic = (value) => fmt(value, 3);
  const earned = (value) => value === null ? '' : signedShare(value, 2);

  /* ---- the pictures, each in a card with what it came to: every month's IC leads, then whether it holds, and what it earned ---- */
  function cards(v, m) {
    const r = m.record, {months} = r, id = (part) => `model:${m.task_id}:${part}`, mean = (words) => say('mean', {value: words}), top = {n: count(v.names)};
    const chosen = say('names_chosen', {n: count(r.names)}), every = say('names_all'), dated = (note, t) => [note, say('t', {t: fmt(t, 2)})].filter(Boolean).join(' \u00b7 ');
    const right = say('of_months', {n: count(months.filter((x) => x.ic > 0).length), all: count(months.length)});
    const monthly = Chart.bars(id('ic'), {label: `${say('by_month')} \u00b7 ${right}`, mark: {value: r.ic, name: mean(ic(r.ic))}, rows: months.map((x) => ({name: x.month, value: x.ic, said: [[say('ic'), ic(x.ic)], [say('days'), count(x.days)]]}))});
    const lead = html`${Board.led(ic(r.ic), html`${dated(r.offered ? chosen : '', r.ic_t)} \u00b7 ${right}`)}${r.offered ? Board.led(ic(r.offered.ic), dated(every, r.offered.ic_t)) : ''}`;
    const held = months.filter((x) => x.trend !== null), trend = held.length > 1 && Chart.lines(id('trend'), {label: say('trend'), draws: 'level', tell: ic, mark: {value: r.ic, name: mean(ic(r.ic))}, days: held.map((x) => x.month),
      lines: [...(r.offered ? [{name: every, kind: 'index', values: held.map((x) => x.trend_offered)}] : []), {name: r.offered ? chosen : say('trend'), values: held.map((x) => x.trend)}]});
    const lent = Chart.bars(id('excess'), {label: say('excess', top), parts: true, mark: {value: r.excess, name: mean(earned(r.excess))}, rows: months.map((x) => ({name: x.month, value: x.excess, kind: x.excess < 0 ? 'loss' : 'gain', said: [[say('excess', top), earned(x.excess)]]}))});
    return html`<div class="page-cards is-led">
      ${Board.card('ic', {ic: 'bars', name: say('by_month')}, html`<div class="card-leads">${lead}</div>${monthly}`)}
      ${trend ? Board.card('trend', {ic: 'rise', name: say('trend'), value: ic(r.recent), note: r.before === null ? '' : say('before', {ic: ic(r.before)})}, trend) : ''}
      ${Board.card('excess', {ic: 'bars', name: say('excess', top), value: earned(r.excess), tone: Board.toneOf(earned(r.excess)), note: say('every', {days: days(r.horizon), t: fmt(r.excess_t, 2)})}, lent)}</div>`;
  }

  /* ---- every model ---- */
  function table(v) {
    const columns = [
      {key: 'name', word: say('name'), say: nameOf, by: nameOf},
      {key: 'use', word: say('use'), say: (m) => m.serves.join(', '), by: (m) => m.serves.join(', '), least: 1},
      {key: 'effect', word: say('effect'), width: 'state', say: stateOf, by: (m) => ['unproven', 'fading', 'holds'].indexOf(m.standing)},
      {key: 'ic', word: say('ic'), width: 'number', say: (m) => ic(m.ic), by: (m) => m.ic},
      {key: 't', word: 't', width: 'number', say: (m) => fmt(m.ic_t, 2), by: (m) => m.ic_t},
      {key: 'excess', word: say('excess', {n: count(v?.names || 0)}), width: 'figures', least: 1, say: (m) => html`${earned(m.excess)}${m.record ? html` <small>${say('each', {n: count(m.record.horizon)})}</small>` : ''}`, by: (m) => m.excess},
      {key: 'made', word: say('made'), width: 'date', least: 1, say: (m) => dayOf(m.made), by: (m) => m.made},
    ];
    return Board.section('models', say('all'), DataTable.render('models', {label: say('all'), rows: v ? v.models : null, key: (m) => m.task_id, columns, order: ['made'], unit: say('unit'), plain: Boolean(v) && v.models.length < 8, open: true}));
  }

  /* ---- one model, opened: what it is, and each of its months ---- */
  function opened(v, key) {
    if (key === KINDS) return kinds();
    const m = v.models.find((x) => x.task_id === key), r = m?.record;
    if (!m) return null;
    const what = [
      [say('method'), say('features', {method: methodWords(m.method), n: count(m.features)})],
      ...(r ? [[say('ahead'), say('ahead_said', {days: days(r.horizon)})]] : []),
      ...(r?.trained ? [[say('again'), r.next ? say('again_said', {last: r.trained, next: r.next}) : r.trained]] : []),
      [say('span'), r ? t('workbench.page.judged_span', {from: r.start, to: r.end}) : t('workbench.page.judged_span', {from: m.start, to: m.end})],
      ...(m.serves.length ? [[say('use'), m.serves.join(', ')]] : []),
      [say('made'), when(m.made)],
    ];
    const months = r && DataTable.render('model-months', {label: say('by_month'), rows: r.months, key: (x) => x.month, order: ['month'], plain: true, columns: [
      {key: 'month', word: say('month'), say: (x) => html`<span class="num">${x.month}</span>`, by: (x) => x.month},
      {key: 'state', word: say('came'), width: 'state', say: (x) => x.ic > 0 ? Board.state('passed', say('right')) : Board.state('failed', say('wrong'))},
      {key: 'ic', word: say('ic'), width: 'number', say: (x) => ic(x.ic)},
      {key: 'excess', word: say('excess', {n: count(v.names)}), width: 'number', say: (x) => earned(x.excess)},
      {key: 'days', word: say('days'), width: 'count', say: (x) => count(x.days)}]});
    const missing = m.standing ? '' : emptyState(say('no_record_said'), '', '', '', {ask: say('no_record_ask', {name: nameOf(m)})});
    return {name: nameOf(m), state: stateOf(m), measures: [[say('ic'), ic(m.ic)], ['t', fmt(m.ic_t, 2)]].filter(([, value]) => value),
      tools: link(say('study'), 'alpha', 'text-btn', {study: m.task_id, card: '', part: ''}),
      body: html`${missing}${Panel.section(say('what'), kv(what))}${months ? Panel.section(say('by_month'), months) : ''}`};
  }

  /* ---- the methods and the plugins: what stands installed, and what a person turns on or off ---- */
  const plain = (id) => String(id).split('.').at(-1).replaceAll('_', ' ');
  function kinds() {
    LiveModels.ensure(true); LivePlugins.ensure(true);
    const methods = LiveModels.all(), plugins = LivePlugins.all();
    const STATES = {INSTALLED: ['none', 'installed'], ACTIVE: ['passed', 'on'], NOT_ACTIVE: ['none', 'off']};
    const stand = (m) => m.status === 'REFUSED' ? Board.state('failed', say('refused')) : Board.state(STATES[m.state]?.[0] || 'none', say(STATES[m.state]?.[1] || 'off'));
    const refused = LiveModels.told();
    const rows = (id, word, all, columns, none) => DataTable.render(id, {label: word, rows: all, key: (x) => x.key, plain: true, short: all ? 0 : 2, empty: html`<p class="page-none">${none}</p>`, columns});
    return {name: say('kinds'), body: html`${refused}${Panel.section(say('kinds_methods'), rows('model-kinds', say('kinds_methods'), methods && methods.map((m) => ({...m, key: m.model_id})), [
      {key: 'name', word: say('kind'), say: (m) => methodWords(m.model_id) === m.model_id ? plain(m.model_id) : methodWords(m.model_id)}, {key: 'state', word: say('stands'), width: 'state', say: stand}, ...(methods?.some((m) => m.state !== 'INSTALLED') ? [{key: 'act', word: '', say: (m) => LiveModels.act(m, 'text-btn compact')}] : [])], ''))}
      ${Panel.section(say('kinds_plugins'), rows('model-plugins', say('kinds_plugins'), plugins && plugins.map((p) => ({...p, key: p.capability})), [
        {key: 'name', word: say('plugin'), say: (p) => plain(p.capability)}, {key: 'state', word: say('stands'), width: 'state', say: (p) => Board.state(p.state === 'ACTIVE' ? 'passed' : 'none', say(p.state === 'ACTIVE' ? 'on' : p.workspace ? 'off' : 'installed'))}], say('no_plugin')))}`};
  }

  /* ---- the page ---- */
  const menu = () => [{ic: 'list', action: 'card', value: KINDS, word: say('kinds')}, {ic: 'approve', action: 'go', value: 'risk', word: t('workbench.page.risk')}];
  function answer(v) {
    Panel.follow({tables: ['models'], read: (key) => opened(v, key)});
    const used = v.models.filter((m) => m.record?.months.length), m = used.find((x) => x.task_id === hashParams().get('model')) || used[0];
    if (!m) return table(v);
    const r = m.record, standing = html`${stateOf(m)}${r.trained ? html`<span class="num">${say('trained_last', {month: r.trained})}</span>` : ''}`;
    const choice = used.length > 1 ? Board.choose(say('choose'), 'ranking-choose', m.task_id, used.map((x) => [x.task_id, nameOf(x)])) : '';
    return html`<div>${Board.title(nameOf(m), standing, choice)}<p class="page-note model-said">${say('said', {n: count(r.names), days: days(r.horizon)})}${I18N.zh ? '' : ' '}${say('said_for', {strategy: m.serves.join(', ')})}</p></div>${cards(v, m)}${table(v)}`;
  }
  function page() {
    read();
    const v = S.value, head = objectHead(t(dockWord('alpha')), '', '', '', menu());
    if (S.error) return html`${head}${notRead(say('not_read'), S.error, '', btn(t('Try again'), 'ranking-again'))}`;
    if (v && !v.models.length) return html`${head}${emptyState(say('none'), '', 'page-empty', '', {ic: 'nodes', ask: say('none_ask')})}`;
    return html`${head}<div class="page-column"${v ? '' : ' aria-busy="true"'}>${v ? answer(v) : table(null)}</div>`;
  }
  return {shows, page, choose: (id) => { replaceHash({model: id}); patchMain(); }, again: () => { S.again++; patchMain(); }};
})();

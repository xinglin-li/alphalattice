/* Models: whether each still ranks the returns that follow, what it looks at, and which companies it likes now. Every model trained
 * here or written as a file stands in a list, those in use first, and beside it the one that is read (`Reader`): its figures, then what stands behind
 * them, each in a part whose first line is its answer, and at the right what it is. It draws the Host's one value
 * (`/api/workbench/models`). The methods a model can be trained with, and the plugins, open from the page's menu. */
const LiveRanking = (() => {
  const S = {key: '', value: null, error: null, again: 0, order: 'use', whole: new Set()};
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
  const nameOf = (m) => m.name || methodWords(m.method), keyOf = (m) => m.task_id || m.trial; // a model's own file is judged, never trained by a study
  const MARKS = {holds: 'passed', fading: 'watch', untold: 'untold', unproven: 'short', short: 'short'};
  const kindOf = (m) => m.unread ? 'lost' : MARKS[m.standing] || 'none', standOf = (m) => m.unread ? t('workbench.page.judged_lost') : say(m.standing || 'no_record');
  const days = (n) => pluralText(n, 'workbench.page.model_day_one', 'workbench.page.model_day', {n: count(n)}), every = (n) => pluralText(n, 'workbench.page.model_every_one', 'workbench.page.model_every', {n: count(n)});
  const ic = (value) => fmt(value, 3), scoreOf = (value) => say('t', {t: fmt(value, 2)});
  const earned = (value) => value === null ? '' : signedShare(value, 2);
  const markOf = (m) => html`<span class="state-mark is-${kindOf(m)}">${icon(Board.SHAPES[kindOf(m)])}</span>`, wordOf = (m) => html`<span class="reader-word">${standOf(m)}</span>`;
  /* What the columns of a model are that no study of factors tests by itself: a day or a few of one company, its industry, the market. */
  const OWN = new Set(['sessions_since_252_high', 'ppo_12_26', 'ppo_signal_gap_9', 'recovery_from_21d_low', 'trend_r2_21', 'trend_r2_63', 'momentum_sign_consistency_21', 'momentum_sign_consistency_63', 'mean_return_acceleration_5_21', 'at_own_high_share_63',
    'stock_sharpe_21', 'stock_sharpe_63', 'return_run_length_21', 'high_extension', 'observed_breadth_positive_share', 'market_drawdown_252', 'sector_trend_20', 'sector_recovery_from_low_21', 'natr_5', 'observed_new_high_low_share', 'direction_balance_3',
    'prior_slope_3', 'fast_slope_2', 'dmi_3', 'rca_5', 'tcd_vol', 'clv', 'price_efficiency_3', 'relative_volume_5', 'iie_3']);
  const factorOf = (factor) => OWN.has(factor) ? say('feature_' + factor) : LiveFactors.nameOf({factor});

  /* ---- what stands behind its figures, each part under its answer, which its head says while it is folded ---- */
  const part = (title, {n = null, value = '', note = '', shut = false}, body) => Panel.section(title, html`${value ? Board.led(value, note) : ''}${body}`, {n, shut, said: value ? html`<b class="num">${value}</b> ${note}` : ''});
  const pictured = (m, name) => `model:${keyOf(m)}:${name}`, marked = (value) => ({value, name: say('mean')});
  /* How many went the right way, and how many the wrong one. */
  const split = (rows, of, word) => { const right = rows.filter((x) => of(x) > 0).length; return {value: count(right), note: say(word, {n: count(rows.length - right)})}; };
  /* Whether its ranking still holds: how each month came out, and over them the mean of the six up to it. */
  function byMonth(m) {
    const {months} = m.record, trend = {name: say('trend'), kind: 'ours', tell: ic, values: months.map((x) => x.trend)}, over = trend.values.filter(Number.isFinite).length > 1 ? [trend] : [];
    return part(say('by_month'), split(months, (x) => x.ic, 'months_right'),
      Chart.bars(pictured(m, 'ic'), {label: say('by_month'), over, rows: months.map((x) => ({name: x.month, value: x.ic, said: [[say('ic'), ic(x.ic)], [say('days'), count(x.days)]]}))}));
  }
  /* What each tenth of its ranking earned above all it ranks: ten bars, since they are no sequence, and the one its first line tells of
   * has the colour. */
  function tenths(m) {
    const values = m.record.tenths.map((x) => x.excess), last = values.length - 1, rises = values.every((value, i) => !i || value > values[i - 1]), ends = {0: 'tenth_low', [last]: 'tenth_high'};
    if (!values.length || values.includes(null)) return '';
    return part(say('tenths'), {value: earned(values[last]), note: `${say('tenth_said', {every: every(m.record.horizon)})}${say(rises ? 'tenth_rises' : 'tenth_mixed')}`},
      Chart.bars(pictured(m, 'tenths'), {label: say('tenths'), parts: true, unit: say('tenth_unit'), rows: values.map((value, i) => ({name: say('tenth', {n: count(i + 1)}), foot: ends[i] ? say(ends[i], {n: count(i + 1)}) : '', value, kind: i === last ? '' : 'rest', said: [[say('tenth_excess'), earned(value)], ['t', fmt(m.record.tenths[i].t, 2)]]}))}));
  }
  /* A long part shows its first few until all are asked for. */
  const few = (m, key, all, n, word) => {
    const open = S.whole.has(m.task_id + key), more = all.length > n ? html`<p class="page-way">${btnAttrs(open ? t('workbench.page.review_fold') : say(word, {n: count(all.length)}), 'ranking-whole', m.task_id + key, 'text-btn', html`aria-expanded="${open}"`)}</p>` : '';
    return {rows: open ? all : all.slice(0, n), more};
  };
  /* What its newest training leaned on, as shares of all it gained by; one that a study of factors tests leads to it. */
  function leans(m) {
    if (!m.leans.length) return '';
    const tested = new Set((Researches.factors().value?.test?.factors || []).map((x) => x.factor)), share = (value) => Researches.plain(value), {rows, more} = few(m, 'leans', m.leans, 10, 'every_factor');
    return part(say('leans'), {n: m.leans.length, value: share(m.leans[0].share), note: say('lean_said', {factor: factorOf(m.leans[0].factor)})},
      html`${Chart.pairs({label: say('leans'), whole: true, rows: rows.map((x) => ({name: factorOf(x.factor), now: 100 * x.share, said: share(x.share), go: tested.has(x.factor) ? {page: 'factor', extra: {card: x.factor, part: ''}} : null}))})}${more}`);
  }
  /* The companies it rates highest on its newest day, the first of them first, and where each stood the day before. Each opens over
   * the page, as from every other. */
  function first(m) {
    if (!m.first?.rows.length) return '';
    const book = Data.today().value?.holdings, held = new Set((book || []).filter((x) => x.move !== 'exited').map((x) => x.ticker)), day = {day: m.first.day}, own = m.first.rows.filter((x) => held.has(x.ticker)).length;
    const columns = [
      {key: 'name', word: say('company'), say: (x) => html`<span class="model-rank num">${count(x.rank)}</span>${LiveToday.company(x)}`},
      {key: 'before', word: say('rank_before'), width: 'number', say: (x) => x.before === null ? html`<small>${say('unranked')}</small>` : count(x.before)},
      ...(book ? [{key: 'held', word: say('held'), width: 'count', say: (x) => held.has(x.ticker) ? html`<span class="state-mark is-passed" role="img" aria-label="${say('held')}">${icon('checkcircle')}</span>` : ''}] : [])];
    return part(say('first'), {n: m.first.rows.length, ...(book ? {value: count(own), note: say('first_held', day)} : {value: m.first.day, note: say('first_said')})},
      DataTable.render('model-first', {label: say('first'), rows: m.first.rows, key: (x) => x.ticker, plain: true, columns, open: book ? () => ({act: 'panel-part'}) : null}));
  }
  function company(v, ticker) {
    const day = Data.today().value, x = v?.models.flatMap((m) => m.first?.rows || []).find((one) => one.ticker === ticker);
    return x && day?.holdings ? LiveToday.opened(day, ticker) || LiveCompany.opened(day, ticker, {name: LiveToday.company(x), ticker}) : null;
  }
  /* Each time it was trained: what it learned from, and how the months from it to the next training came out. */
  function trainings(m) {
    if (!m.trainings.length) return '';
    const {rows, more} = few(m, 'trainings', m.trainings, 6, 'every_training'), told = m.trainings.filter((x) => x.ic !== null);
    const columns = [
      {key: 'month', word: say('month'), sum: say('learned'), say: (x) => html`<span class="num">${x.month}</span>`},
      {key: 'rows', word: say('rows'), width: 'number', least: 1, say: (x) => count(x.rows)},
      {key: 'state', word: say('came'), width: 'state', say: (x) => x.ic === null ? '' : x.ic > 0 ? Board.state('passed', say('right')) : Board.state('failed', say('wrong'))},
      {key: 'ic', word: say('after'), sum: say('until_next'), width: 'figures', say: (x) => x.ic === null ? '' : ic(x.ic)}];
    return part(say('trainings'), {n: m.trainings.length, ...(told.length ? split(told, (x) => x.ic, 'trainings_right') : {})},
      html`${DataTable.render('model-trainings', {label: say('trainings'), rows, key: (x) => x.month, plain: true, columns, under: (x) => html`<span class="num">${Researches.months(x.start, x.end)}</span>`})}${more}`);
  }
  function excess(v, m) {
    if (m.record.excess === null) return '';
    const {months} = m.record, word = say('excess', {n: count(v.names)});
    return part(say('excess_months', {n: count(v.names)}), {shut: true, ...split(months, (x) => x.excess, 'months_ahead')},
      Chart.bars(pictured(m, 'excess'), {label: word, parts: true, mark: marked(m.record.excess), rows: months.map((x) => ({name: x.month, value: x.excess, kind: x.excess < 0 ? 'loss' : 'gain', said: [[word, earned(x.excess)]]}))}));
  }

  /* ---- one model, read ---- */
  /* Where it was made: the study that trained it, or the try a file of its own was judged in. */
  const wayOf = (m) => { const to = (word, ...way) => link(html`${say(word)}${icon('arrow')}`, way[0], 'text-btn compact', way[1]); return m.trial ? to('its_try', 'portfolio-studies', {goal: m.goal || Researches.LOOSE, card: m.trial, part: ''}) : to('open_study', 'alpha', {study: m.task_id, card: '', part: ''}); };
  const years = ({start, end}) => Math.round((Date.parse(end) - Date.parse(start)) / 31557600e3); // of 365.25 days
  function facts(m) {
    const r = m.record, newest = m.trainings[0], learned = newest || m;
    return [{title: say('what'), rows: [
      [say('method'), m.trial ? say('own_file') : methodWords(m.method)],
      m.trial && [say('judged'), when(m.made)],
      !m.trial && [say('features'), count(m.features)],
      !m.trial && [say('learns'), html`${pluralText(years(learned), 'workbench.page.model_years_one', 'workbench.page.model_years', {n: count(years(learned))})} \u00b7 <span class="num">${Researches.months(learned.start, learned.end)}</span>`],
      r && [say('ahead'), say('ahead_said', {days: days(r.horizon)})],
      (r?.trained || newest) && [say('last'), html`<span class="num">${r?.trained || newest.month}</span>`],
      r?.next && [say('next'), html`<span class="num">${r.next}</span>`],
      m.serves.length && [say('use'), m.serves.join(', ')],
      r?.offered && [say('ic_all'), html`<span class="num">${ic(r.offered.ic)} \u00b7 ${scoreOf(r.offered.ic_t)}</span>`]].filter(Boolean)}];
  }
  function reading(v, m) {
    const r = m.record?.months.length ? m.record : null;
    const figures = Board.strip([
      m.ic !== null && {name: say('ic'), value: ic(m.ic), note: m.ic_t === null ? '' : scoreOf(m.ic_t)},
      r && {name: say('recent'), value: ic(r.recent), note: r.before === null ? '' : say('before', {ic: ic(r.before)})},
      m.excess !== null && {name: r ? pluralText(r.horizon, 'workbench.page.model_excess_day', 'workbench.page.model_excess_days', {n: count(v.names), days: count(r.horizon)}) : say('excess', {n: count(v.names)}), value: earned(m.excess), tone: Board.toneOf(earned(m.excess)), note: m.excess_t === null ? '' : scoreOf(m.excess_t)},
      r && {name: say('scored'), value: count(r.days), note: say('scored_from', {month: r.start.slice(0, 7)})}], nameOf(m));
    const missing = m.standing === 'untold' && !m.unread ? html`<p>${t('report.strategy.untold')}</p>` : m.unread ? notRead(say('records_not_read'), {body: m.unread}, '', btn(t('Try again'), 'ranking-again')) : m.standing === 'short' ? html`<p>${pluralText(m.sessions_missing, 'workbench.page.model_short_one', 'workbench.page.model_short_said', {n: count(m.sessions_missing)})}</p>` : m.standing ? '' : emptyState(say('no_record_said'), '', '', '', {ask: say('no_record_ask', {name: nameOf(m)})});
    const said = r ? html`<p>${say('said', {n: count(r.names), days: days(r.horizon)})}</p>` : '', pair = (...all) => all.some((x) => !isBlank(x)) ? html`<div class="reader-pair">${all}</div>` : '';
    const parts = html`${r ? pair(byMonth(m), tenths(m)) : ''}${pair(leans(m), first(m))}${trainings(m)}${r ? excess(v, m) : ''}`;
    return html`<div class="reader-parts">${missing}${said}${m.ic === null && m.excess === null ? '' : figures}${Panel.beside(parts, facts(m))}</div>`;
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
  const menu = () => [{ic: 'list', action: 'panel-part', value: KINDS, word: say('kinds')}, {ic: 'approve', action: 'go', value: 'risk', word: t('workbench.page.risk')}];
  /* Those in use first, or the ones that rank best; either way the newer of two alike stands first. */
  const ORDERS = {use: (m) => m.serves.length ? 1 : 0, ic: (m) => m.ic ?? -1}, MANY = 4;
  function list(v) {
    const by = ORDERS[S.order], rows = v && [...v.models].sort((a, b) => by(b) - by(a) || String(b.made).localeCompare(a.made));
    return Reader.draw('model', {label: say('all'), part: 26, stands: true, lead: v && v.models.length >= MANY ? Board.choose(say('order'), 'ranking-order', S.order, Object.keys(ORDERS).map((x) => [x, say('order_' + x)])) : '', rows, key: keyOf,
      row: (m) => ({mark: markOf(m), name: nameOf(m), aside: aged(m.made), under: html`${wordOf(m)}${m.serves.length ? html`<span class="page-chip">${say('in_use')}</span>` : ''}`, figure: m.ic === null ? '' : html`${say('ic')} ${ic(m.ic)}`}),
      read: (m) => ({name: nameOf(m), state: html`${Board.state(kindOf(m), standOf(m))}${m.serves.length ? html`<span class="page-chip">${say('in_use')}</span>` : ''}`, tools: wayOf(m), body: reading(v, m)})});
  }
  function page() {
    read();
    const v = S.value, head = objectHead(t(dockWord('alpha')), '', '', '', menu());
    if (S.error) return html`${head}<div class="page-column">${Board.unread(say('not_read'), 'ranking-again')}</div>`;
    if (v && !v.models.length) return html`${head}${Board.lost(v.lost)}${emptyState(say('none'), '', 'page-empty', '', {ic: 'nodes', ask: say('none_ask')})}`;
    Panel.follow({at: 'part', tables: ['model-first'], read: (key) => key === KINDS ? kinds() : company(v, key)});
    return html`${head}<div class="page-column"${v ? '' : ' aria-busy="true"'}>${list(v)}${Board.lost(v?.lost)}</div>`;
  }
  const whole = (key) => { S.whole[S.whole.has(key) ? 'delete' : 'add'](key); patchMain(); };
  return {shows, page, whole, order: (value) => { S.order = value; patchMain(); }, again: () => { S.again++; patchMain(); }};
})();

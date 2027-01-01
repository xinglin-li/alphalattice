/* How the book in use could lose, and how much: what carries its risk, what past falls would have cost it, and whether
 * the model that says so has been right; and a saved study of a risk model, by its address. Every figure is the tool's own; a part it does
 * not hold is not drawn. */
const BookRisk = (() => {
  const S = {key: '', day: null, value: null, refused: null};
  const say = (key, slots) => t('workbench.tools.book_risk_' + key, slots);
  const shows = () => app.page === 'risk-analysis';
  const share = (part, places = 1) => fmt(100 * part, places) + '%', loss = (part) => signed(100 * part, 'ratio', 1).replace(/%?$/, '%');

  /* ---- the read: one a book's day, and one more when a day whose risk was refused is read again ---- */
  function read(day) {
    const {update_task_id: task_id, update_publication_hash} = day.selector;
    const query = new URLSearchParams({task_id, update_publication_hash}), key = query.toString();
    if (S.key === key && (!S.refused || S.day === day)) return;
    const reading = S.reading = {};
    Object.assign(S, {key, day, value: null, refused: null});
    const {route} = TOOL_PAGES.find((x) => x.id === 'risk-analysis');
    void Data.read(route + '?' + key)
      .then((value) => { if (S.reading !== reading) return; if (value.status === 'REFUSED') S.refused = {body: value}; else S.value = value; })
      .catch((error) => { if (S.reading !== reading) return; if (error.name === 'AbortError') S.key = ''; else S.refused = error; })
      .finally(() => { if (S.reading === reading && shows()) patchMain(); });
  }

  /* ---- a saved study of a risk model, by its address: what the model expected of the companies held at one weight each, and what the
   * next session came to, a day a row. The study holds both as variances; their roots are read here, as every other figure of
   * the page is a volatility or a return. ---- */
  function study(task) {
    const {value: b, error} = Researches.held('/api/experiments/readback?' + new URLSearchParams({task_id: task})), root = (value) => value == null ? null : Math.sqrt(value);
    const headed = (note = '') => objectHead(t('workbench.tools.book_risk'), '', link(say('study_back'), 'risk-analysis', 'button', {study: ''}), note);
    if (error && !b) return html`${headed()}${notRead(say('study_not_read'), error, '', btn(t('Try again'), 'researches-again'))}`;
    if (!b) return html`${headed()}${skeleton('rows')}`;
    const rows = (b.result?.evaluations || []).map((x) => ({...x, expected: root(x.equal_weight_predicted_variance), came: root(x.equal_weight_realized_squared_return)}));
    if (!rows.length) return html`${headed()}${emptyState(say('study_none'))}`;
    const both = rows.filter((x) => x.expected !== null && x.came !== null), whole = (key) => share(Math.sqrt(sum(both.map((x) => ({square: x[key] ** 2})), 'square') / both.length), 2), figure = (value, places) => value == null ? '' : fmt(value, places);
    const [first, last] = [rows[0].formation_session, rows.at(-1).formation_session], foot = first.slice(0, 4) === last.slice(0, 4) ? (day) => day.slice(5) : (day) => day.slice(2, 7);
    const dot = (x) => ({name: x.next_session, foot: foot(x.next_session), value: x.came, kind: '', said: [[say('study_came'), share(x.came, 2)], [say('study_expected'), share(x.expected, 2)]]});
    const columns = [
      {key: 'day', word: say('study_day'), width: 'date', say: (x) => x.formation_session, by: (x) => x.formation_session},
      {key: 'expected', word: say('study_expected'), width: 'number', say: (x) => x.expected === null ? '' : share(x.expected, 2), by: (x) => x.expected},
      {key: 'came', word: say('study_came'), width: 'number', say: (x) => x.came === null ? '' : share(x.came, 2), by: (x) => x.came},
      {key: 'middle', word: say('study_middle'), sum: say('study_middle_said'), width: 'number', least: 1, say: (x) => x.annualized_volatility_median == null ? '' : share(x.annualized_volatility_median), by: (x) => x.annualized_volatility_median},
      {key: 'shrinkage', word: say('study_shrinkage'), sum: say('study_shrinkage_said'), width: 'number', least: 2, say: (x) => figure(x.shrinkage, 3), by: (x) => x.shrinkage},
      {key: 'condition', word: say('study_condition'), sum: say('study_condition_said'), width: 'number', least: 2, say: (x) => figure(x.condition_number, 1), by: (x) => x.condition_number},
      {key: 'score', word: say('study_score'), sum: say('study_score_said'), width: 'number', least: 1, say: (x) => figure(x.gaussian_log_score_per_asset, 3), by: (x) => x.gaussian_log_score_per_asset}];
    return html`${headed(html`<span class="page-note">${methodWords(b.document.risk.estimator.capability)} \u00b7 ${dateRange(first, last)}</span>`)}<div class="page-column">${both.length ? Board.card('study', {name: say('study'), ic: 'measure', value: whole('came'), note: say('study_note', {expected: whole('expected'), n: count(both.length)})},
      html`${Chart.path('risk-study', {label: say('study'), rows: both.map(dot), words: (value, step) => Chart.weight(100 * value, 100 * step), line: {name: '', values: both.map((x) => x.expected)}, beside: html`<span class="plot-key is-index is-dashed">${say('study_expected')}</span>`})}<p class="page-note">${say('study_said')}</p>`) : ''}${DataTable.render('risk-study', {label: say('study_days'), rows, key: (x) => x.formation_session, order: ['day', false], columns})}</div>`;
  }

  /* ---- the figures ---- */
  /* How much of the holdings' weight the day's model covers, where it leaves one out. */
  const part = (x) => x.uncovered?.length ? share(x.covered_weight) : '';
  function tailLoss(x) {
    const history = x.historical_tail_loss;
    const historical = history?.status === 'ESTIMATED';
    const fromHistory = (field) => historical ? share(history[field]) : '—';
    const unpriced = history?.without_a_price?.map(({name, weight}) => name + ' ' + share(weight)).join(within());
    return html`<div class="book-tail-loss"><table>
      <thead><tr><th scope="col">${say('tail_horizon')}</th><th scope="col">${part(x) ? say('tail_normal_part', {weight: part(x)}) : say('tail_normal')}</th><th scope="col">${say('tail_history')}</th></tr></thead>
      <tbody>
        <tr><th scope="row">${say('tail_var')}</th><td class="num">${share(x.loss_one_day_in_twenty)}</td><td class="num">${fromHistory('loss_one_day_in_twenty')}</td></tr>
        <tr><th scope="row">${say('tail_es')}</th><td class="num">${share(x.expected_shortfall_one_day_in_twenty)}</td><td class="num">${fromHistory('expected_shortfall_one_day_in_twenty')}</td></tr>
      </tbody>
    </table>
    <p class="page-note">${historical ? say('tail_sample', {tail: count(history.tail_sessions), n: count(history.sessions)}) : say('tail_unavailable')}</p>
    ${unpriced ? html`<p class="page-note">${say('tail_unpriced', {names: unpriced})}</p>` : ''}</div>`;
  }

  function lead(x) {
    const beside = x.beside_index, weight = part(x), hasTail = Number.isFinite(x.expected_shortfall_one_day_in_twenty);
    const strip = Board.strip([
      {name: weight ? say('swing_part', {weight}) : say('swing'), tip: say('swing_tip'), value: share(x.volatility_annualized), note: beside ? say('swing_note', {value: share(beside.index_volatility_annualized)}) : ''},
      beside && {name: say('beta'), tip: say('beta_tip'), value: fmt(beside.beta, 2), note: beside.through < x.risk_as_of ? say('beta_through', {day: beside.through}) : say('beta_note')},
      !hasTail && {name: say('loss'), value: share(x.loss_one_day_in_twenty), note: say('loss_note')},
      {name: say('alike'), tip: say('alike_tip'), value: say('alike_value', {n: fmt(x.as_many_as, 0)}), note: say(weight ? 'alike_part' : 'alike_note', {n: count(x.companies)})},
    ], t('workbench.tools.book_risk'));
    return hasTail ? html`${strip}${tailLoss(x)}` : strip;
  }

  /* ---- what the day's figures rest on, opened from the head: all of it read from the day's own record ---- */
  /* One day's loss under the normal curve, across \u00b13.7 volatilities, its last twentieth in colour. */
  const BASIS = 'basis', REACH = 3.7, HILL = 88, across = (z) => 100 * (z + REACH) / (2 * REACH);
  function curve(at, lost) {
    const road = (from, to) => Array.from({length: 61}, (_, i) => { const z = from + (to - from) * i / 60; return `${i ? 'L' : 'M'}${across(z).toFixed(2)} ${(100 - HILL * Math.exp(-z * z / 2)).toFixed(2)}`; }).join('');
    const half = (from, to, cls) => html`<path class="basis-under ${cls}" d="${road(from, to)}V100H${across(from).toFixed(2)}Z"/><path class="basis-line ${cls}" d="${road(from, to)}"/>`, left = `left:${across(at).toFixed(2)}%`;
    return html`<figure class="basis-curve" role="img" aria-label="${say('basis_said', {loss: lost})}"><div><svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${half(-REACH, at, '')}${half(at, REACH, 'is-tail')}</svg><i style="${left}"></i><b style="${left}">${say('basis_tail')}</b></div><figcaption aria-hidden="true"><span>${say('basis_gain')}</span><span style="left:50%">0</span><b style="${left}">${lost}</b><span>${say('basis_lost')}</span></figcaption></figure>`;
  }
  const several = (rows) => { const told = rows.slice(0, 3).map((row) => row.name).join(within()), weight = share(sum(rows, 'weight')); return rows.length > 3 ? say('falls_more', {names: told, n: count(rows.length - 3), weight}) : `${told} \u00b7 ${weight}`; };
  /* The number of separate directions, or why the day has none. */
  const WHY = new Set(['NO_PRICES', 'TOO_LITTLE_HISTORY', 'TOO_FEW_MOVING_HOLDINGS', 'NEAR_ZERO_VARIANCE']);
  function ways(x) {
    const {status, reason, sessions, needed, missing = [], effective_directions: n, largest_share: most} = x.directions, short = needed - sessions;
    const why = reason === 'TOO_LITTLE_HISTORY' && !(short > 0) ? 'ONE_HOLDING' : WHY.has(reason) ? reason : 'NOT_READ';
    const said = status === 'HELD' ? say('ways_held', {n: fmt(n, 1), sessions: count(sessions), share: share(most, 0)}) : say('ways_' + why.toLowerCase(), {names: missing.length ? several(missing) : '', sessions: count(sessions || 0), needed: count(needed || 0)});
    return html`<div class="basis-ways"><h3>${say('ways')} <small>${say('ways_by')}</small></h3><p>${said}</p>${why === 'TOO_LITTLE_HISTORY' ? html`<details><summary>${say('ways_needs')}${icon('chevron')}</summary><p>${say('ways_needs_said', {needed: count(needed), short: count(short)})}</p></details>` : ''}</div>`;
  }
  function basis(x) {
    const lost = share(x.loss_one_day_in_twenty, 2), at = x.loss_one_day_in_twenty / x.volatility_per_session;
    const rows = [[say('basis_day'), x.risk_as_of], [say('basis_session'), share(x.volatility_per_session, 4)], [say('basis_quantile'), fmt(at, 4)], [say('basis_loss'), lost], x.industries_fitted_on && [say('fitted'), count(x.industries_fitted_on.companies)], x.uncovered.length && [say('basis_uncovered'), several(x.uncovered)]].filter(Boolean);
    return html`<section class="basis" id="risk-basis" aria-label="${say('basis')}"><div class="basis-lead"><div><h2>${say('basis_loss')} <small>${say('basis_normal')}</small></h2><p class="basis-said">${say('basis_said', {loss: lost})}</p><p>${say(x.uncovered.length ? 'basis_covered' : 'basis_beyond')}</p>${curve(at, lost)}</div><div><header><h3>${say('basis_now')}</h3>${link(say('basis_methods'), 'plugins', 'text-btn', {card: 'tool:book_risk'})}</header>${kv(rows, 'side-props')}</div></div>${x.directions ? ways(x) : ''}</section>`;
  }
  const uncovered = (x) => !x.uncovered.length ? '' : html`<p class="page-note">${say('uncovered', {names: x.uncovered.map((row) => row.name).join(I18N.zh ? '、' : ', '), weight: share(x.uncovered.reduce((sum, row) => sum + row.weight, 0))})}</p>`;

  /* ---- where the risk comes from: every company, then its Sectors beside the groups that move together ---- */
  const sum = (rows, key) => rows.reduce((all, row) => all + row[key], 0), within = () => I18N.zh ? '\u3001' : ', ';
  const percents = (value) => value ? fmt(value, value % 1 ? 1 : 0) + '%' : '0%';
  function companies(x, called) {
    const top = x.holdings.slice(0, 10), dot = (row, i) => { const said = [[say('weight'), share(row.weight)], [say('share'), share(row.share)]]; return {key: row.name, name: called(row.name), x: 100 * row.weight, y: 100 * row.share, kind: i < 10 ? 'lead' : '', told: i < 10 ? row.name : '', lifts: Chart.lifts(row.name, said), said}; };
    return Board.card('companies', {name: say('companies'), ic: 'speed', lined: true, value: share(sum(top, 'share'), 0), note: say('companies_note', {weight: share(sum(top, 'weight'), 0)})},
      Chart.points({label: say('companies'), rows: x.holdings.map(dot), x: {name: say('weight'), words: percents}, y: {name: say('share'), words: percents}, same: say('even'), lined: true, opens: ''}));
  }
  /* A ring at a Sector's part of the money and a dot at its part of the risk; the one the sentence names has the colour. */
  const bare = (x) => !x.without_a_sector ? '' : html`<p class="page-note">${say('without_a_sector', {names: x.without_a_sector.names.join(I18N.zh ? '、' : ', ')})}</p>`;
  const alone = (x) => !x.without_a_group ? '' : html`<p class="page-note">${say('groups_left', {names: x.without_a_group.names.map(({name, weight}) => name + ' ' + share(weight)).join(within())})}</p>`;
  const fewer = (x) => !x.over_fewer_sessions ? '' : html`<p class="page-note">${say('groups_fewer', {names: x.over_fewer_sessions.names.map(({name, sessions}) => name + ' ' + count(sessions)).join(within())})}</p>`;
  const lately = (x) => !x.together_lately ? '' : html`<p class="page-note">${say('groups_lately', {n: count(x.together_lately.count), pairs: x.together_lately.pairs.slice(0, 3).map(({names: [one, other], year, last_quarter}) => say('groups_pair', {one, other, year: fmt(year, 2), last: fmt(last_quarter, 2)})).join(I18N.zh ? '\uff1b' : '; ')})}</p>`;
  const fitted = (x) => !x.industries_fitted_on?.both_lists ? '' : html`<p class="page-note">${say('fitted_both', {n: count(x.industries_fitted_on.companies)})}</p>`;
  const sectorOf = (name) => name ? LiveToday.sectorWord(name) : say('no_sector');
  function sectors(x) {
    const [first] = x.sectors, apart = (row) => signed(Number(fmt(100 * row.share, 1)) - Number(fmt(100 * row.weight, 1)), 'number', 1) + '%';
    const row = (one) => ({name: sectorOf(one.sector), now: 100 * one.share, was: 100 * one.weight, tone: one === first ? 'one' : '', said: apart(one), tip: `${say('share')} ${share(one.share)} \u00b7 ${say('weight')} ${share(one.weight)}`});
    return Board.card('sectors', {name: say('sectors'), lined: true, tools: Chart.sides([say('weight'), say('share')]), value: share(first.share, 0), note: say('sectors_note', {sector: sectorOf(first.sector), weight: share(first.weight, 0)})},
      Chart.pairs({label: say('sectors'), rows: x.sectors.map(row)}));
  }
  /* A group is named by its largest companies, and under them by the Sectors that hold a fifth of it or more. */
  function together(x, called) {
    const all = (x.groups || []).filter((one) => one.names.length > 2).slice(0, 5);
    if (!all.length) return '';
    const [first] = all, others = x.companies - sum(all.map((one) => ({n: one.names.length})), 'n'), rest = {names: [], share: 1 - sum(all, 'share'), weight: sum(x.holdings, 'weight') - sum(all, 'weight')};
    const sectorsOf = (one) => Object.entries(one.sectors || {}).sort((a, b) => b[1] - a[1]).filter(([, weight]) => weight >= one.weight / 5).map(([sector]) => sectorOf(sector)).join(within());
    const nameOf = (one) => one.names.length ? one.names.slice(0, 2).map(called).join(within()) : say('groups_rest', {n: count(others)}), underOf = (one) => one.names.length ? say('groups_count', {n: count(one.names.length - 2), sectors: sectorsOf(one)}) : '';
    const columns = [
      {key: 'name', word: say('groups_names'), say: nameOf},
      {key: 'weight', word: say('weight'), width: 'number', say: (one) => share(one.weight)},
      {key: 'share', word: say('share'), width: 'number', say: (one) => share(one.share)},
      {key: 'alike', word: say('groups_alike'), width: 'number', say: (one) => one.moves_alike ? fmt(one.moves_alike, 2) : ''},
    ];
    return Board.card('groups', {name: say('groups'), ic: 'stream', value: share(first.share, 0), note: say('groups_note', {n: count(first.names.length), weight: share(first.weight, 0)})},
      html`${DataTable.render('book-risk-groups', {label: say('groups'), rows: [...all, ...(others ? [rest] : [])], key: (one) => one.names[0] || '', columns, under: underOf, plain: true})}<p class="page-note">${say('groups_said')}</p>`);
  }

  /* ---- what it could cost, and whether to believe it ---- */
  /* The falls a reader knows by name, each by a day inside it. */
  const KNOWN = {2018: '2018-12-20', 2020: '2020-03-16', 2022: '2022-06-16', 2025: '2025-04-04'};
  function falls(x) {
    const all = x.past_falls || [];
    if (!all.length) return '';
    const held = all.filter((one) => Number.isFinite(one.book)), worst = held.length ? held.reduce((one, other) => other.book < one.book ? other : one) : null, span = (one) => say('falls_span', {from: one.from, to: one.to});
    const known = (one) => one.kind === 'WORST_MONTH_OF_THE_YEAR' ? 'worst' : Object.keys(KNOWN).find((year) => one.from <= KNOWN[year] && KNOWN[year] <= one.to), nameOf = (one) => known(one) ? say('falls_' + known(one)) : span(one);
    const priced = (one) => { const all = one.without_a_price, told = (some) => some.map((row) => `${row.name} ${share(row.weight)}`).join(within()), rest = all.slice(3); return !all.length ? '' : html`<span class="hint" data-tip="${told(all)}" tabindex="0">${say('falls_priced', {names: rest.length ? say('falls_more', {names: told(all.slice(0, 3)), n: count(rest.length), weight: share(sum(rest, 'weight'))}) : told(all)})}</span>`; };
    /* The index's own fall and days, where its exchange was closed on others than the holdings' own. */
    const its = (one) => one.index_fall || (one.index_over && {...one.index_over, came: one.index}), own = (one) => its(one) ? say('falls_own', {came: loss(its(one).came), from: its(one).from, to: its(one).to}) : '';
    const under = (one) => [known(one) ? span(one) : '', own(one), Number.isFinite(one.book) ? priced(one) : say('falls_alone')].filter(Boolean).map((part, i) => html`${i ? ' \u00b7 ' : ''}${part}`);
    const small = (one) => ({key: one.from, name: nameOf(one), note: under(one), on: one === worst, days: one.path.sessions,
      lines: [one.path.index && {kind: 'index', name: say('falls_index'), values: one.path.index}, one.path.book && {kind: 'ours', name: say('falls_book'), values: one.path.book}].filter(Boolean)});
    return Board.card('falls', {name: say('falls'), ic: 'history', value: worst ? loss(worst.book) : '', note: worst ? say('falls_note', {span: nameOf(worst)}) : ''},
      Chart.several('book-risk-falls', {label: say('falls'), all: all.map(small), tell: loss, monthly: x.grain === 'month', bridged: true, beside: html`<p>${say('falls_said')}</p>`}));
  }
  /* A day a dot, under it the loss the model gave one day in twenty to pass; a day that passed it is orange. */
  function record(x) {
    const read = x.model_record, days = read?.days;
    if (!days?.sessions.length) return '';
    const [sixty] = read.spans, deepest = Math.min(...days.came);
    const spanned = (one) => html`<p class="page-note">${say('record_span', {n: count(one.sessions), expected: share(one.expected_volatility_annualized), came: share(one.came_volatility_annualized), beyond: count(one.days_beyond_the_loss), due: fmt(one.days_beyond_expected, 0)})}</p>`;
    const row = (day, i) => ({name: day, foot: day.slice(5), value: days.came[i], kind: days.came[i] < days.loss_line[i] ? 'watch' : '', told: days.came[i] === deepest ? loss(deepest) : '', said: [[say('record_came'), loss(days.came[i])], [say('record_line'), loss(days.loss_line[i])]]});
    return Board.card('record', {name: say('record'), ic: 'measure', value: say('record_value', {n: count(sixty.days_beyond_the_loss)}), note: say('record_note', {n: count(sixty.sessions), due: count(sixty.days_beyond_expected)})},
      html`${Chart.path('book-risk-record', {label: say('record'), rows: days.sessions.map(row), words: Chart.parts, line: {name: '', values: days.loss_line}, beside: html`<span class="plot-key is-index is-dashed">${say('record_line')}</span>`})}${read.spans.map(spanned)}<p class="page-note">${say('record_said')}</p>`);
  }

  function page() {
    const task = hashParams().get('study');
    if (task) return study(task);
    const {value: v, loading, error} = Data.today(), headed = (note = '', way = '') => objectHead(t('workbench.tools.book_risk'), '', way, html`${note}${LiveToday.days(v)}`), head = headed();
    if (error) return html`${head}${LiveToday.refused(error)}`;
    if (!v || loading) return html`${head}${skeleton('rows')}`;
    if (v.status !== 'TODAY') return html`${head}${v.date ? LiveToday.missed(v) : emptyState(say('none'), '', 'page-empty', '', {ask: say('none_ask')})}`;
    if (!v.selector?.update_task_id || !v.selector.update_publication_hash) return html`${head}${notRead(say('not_read'), 'risk_research.installed_risk_surface_absent')}`;
    read(v);
    const {value: x, refused} = S;
    if (refused && refusalParts(refused).code === 'risk_research.positions_outside_the_risk_axis') {
      return html`${head}${emptyState(say('not_calculated'), '', 'page-empty', '', {ask: say('outside_model')})}`;
    }
    if (refused) return html`${head}${notRead(say('not_read'), refused, '', btn(t('Try again'), 'today-again'))}`;
    if (!x) return html`${head}${skeleton('rows')}`;
    const open = Board.opened() === BASIS, way = btnAttrs(html`${say('basis')}${icon('chevron')}`, 'card', BASIS, 'button basis-way', html`aria-expanded="${open}"${open ? html` aria-controls="risk-basis"` : ''}`);
    const names = new Map(v.holdings.map((row) => [row.ticker, row.name])), called = (ticker) => names.get(ticker) || ticker;
    return html`${headed(html`<span class="page-note">${say('as_of', {date: x.risk_as_of})}</span>`, way)}<div class="page-column">${lead(x)}${open ? basis(x) : ''}${uncovered(x)}${alone(x)}${fewer(x)}${lately(x)}${bare(x)}${fitted(x)}<div class="page-cards is-led">${companies(x, called)}${sectors(x)}${together(x, called)}</div><div class="page-cards">${falls(x)}</div><div class="page-cards">${record(x)}</div></div>`;
  }
  return {page};
})();
PAGES['risk-analysis'] = () => BookRisk.page();

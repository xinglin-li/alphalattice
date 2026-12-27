/* How the book in use could lose, and how much: what carries its risk, what past falls would have cost it, and whether
 * the model that says so has been right. Every figure is the tool's own; a part it does
 * not hold is not drawn. */
const BookRisk = (() => {
  const S = {task: '', day: null, value: null, refused: null};
  const say = (key, slots) => t('workbench.tools.book_risk_' + key, slots);
  const shows = () => app.page === 'risk-analysis';
  const share = (part, places = 1) => fmt(100 * part, places) + '%', loss = (part) => signed(100 * part, 'ratio', 1).replace(/%?$/, '%');

  /* ---- the read: one a book's day, and one more when a day whose risk was refused is read again ---- */
  function read(day) {
    const task = day.selector.update_task_id;
    if (S.task === task && (!S.refused || S.day === day)) return;
    const reading = S.reading = {};
    Object.assign(S, {task, day, value: null, refused: null});
    const {route} = TOOL_PAGES.find((x) => x.id === 'risk-analysis');
    void Data.read(route + '?' + new URLSearchParams({task_id: task}))
      .then((value) => { if (S.reading !== reading) return; if (value.status === 'REFUSED') S.refused = {message: value.detail, code: value.failure_code}; else S.value = value; })
      .catch((error) => { if (S.reading !== reading) return; if (error.name === 'AbortError') S.task = ''; else S.refused = error; })
      .finally(() => { if (S.reading === reading && shows()) patchMain(); });
  }

  /* ---- the figures ---- */
  function lead(x) {
    const beside = x.beside_index;
    return Board.strip([
      {name: say('swing'), tip: say('swing_tip'), value: share(x.volatility_annualized), note: beside ? say('swing_note', {value: share(beside.index_volatility_annualized)}) : ''},
      beside && {name: say('beta'), tip: say('beta_tip'), value: fmt(beside.beta, 2), note: say('beta_note')},
      {name: say('loss'), value: share(x.loss_one_day_in_twenty), note: say('loss_note')},
      {name: say('alike'), tip: say('alike_tip'), value: say('alike_value', {n: fmt(x.as_many_as, 0)}), note: say('alike_note', {n: count(x.companies)})},
    ], t('workbench.tools.book_risk'));
  }
  const uncovered = (x) => !x.uncovered.length ? '' : html`<p class="page-note">${say('uncovered', {names: x.uncovered.map((row) => row.name).join(I18N.zh ? '、' : ', '), weight: share(x.uncovered.reduce((sum, row) => sum + row.weight, 0))})}</p>`;

  /* ---- where the risk comes from: every company, then its Sectors beside the groups that move together ---- */
  const sum = (rows, key) => rows.reduce((all, row) => all + row[key], 0), within = () => I18N.zh ? '\u3001' : ', ';
  const percents = (value) => value ? fmt(value, value % 1 ? 1 : 0) + '%' : '0%';
  function companies(x, called) {
    const top = x.holdings.slice(0, 10), alike = (near) => Object.entries(near).map(([name, tie]) => `${name} ${fmt(tie, 2)}`).join(within());
    const dot = (row, i) => { const near = x.closest?.[row.name] || {}; return {key: row.name, name: called(row.name), x: 100 * row.weight, y: 100 * row.share, kind: i < 10 ? 'lead' : '', told: i < 10 ? row.name : '', near, said: [[say('share'), share(row.share)], [say('weight'), share(row.weight)], ...(isBlank(alike(near)) ? [] : [[say('closest'), alike(near)]])]}; };
    return Board.card('companies', {name: say('companies'), lined: true, value: share(sum(top, 'share'), 0), note: say('companies_note', {weight: share(sum(top, 'weight'), 0)})},
      Chart.points({label: say('companies'), rows: x.holdings.map(dot), x: {name: say('weight'), words: percents}, y: {name: say('share'), words: percents}, same: say('even'), lined: true}));
  }
  /* A ring at a Sector's part of the money and a dot at its part of the risk; the one the sentence names has the colour. */
  function sectors(x) {
    const [first] = x.sectors, apart = (row) => signed(Number(fmt(100 * row.share, 1)) - Number(fmt(100 * row.weight, 1)), 'number', 1);
    const row = (one) => ({name: LiveToday.sectorWord(one.sector), now: 100 * one.share, was: 100 * one.weight, tone: one === first ? 'one' : '', said: apart(one), tip: `${say('share')} ${share(one.share)} \u00b7 ${say('weight')} ${share(one.weight)}`});
    return Board.card('sectors', {name: say('sectors'), lined: true, ic: '', tools: Chart.sides([say('weight'), say('share')]), value: share(first.share, 0), note: say('sectors_note', {sector: LiveToday.sectorWord(first.sector), weight: share(first.weight, 0)})},
      Chart.pairs({label: say('sectors'), rows: x.sectors.map(row)}));
  }
  /* A group is named by its largest companies, and under them by the Sectors that hold a fifth of it or more. */
  function together(x, called) {
    const all = (x.groups || []).filter((one) => one.names.length > 2).slice(0, 5);
    if (!all.length) return '';
    const [first] = all, others = x.companies - sum(all.map((one) => ({n: one.names.length})), 'n'), rest = {names: [], share: 1 - sum(all, 'share'), weight: sum(x.holdings, 'weight') - sum(all, 'weight')};
    const sectorsOf = (one) => Object.entries(one.sectors || {}).sort((a, b) => b[1] - a[1]).filter(([, weight]) => weight >= one.weight / 5).map(([sector]) => LiveToday.sectorWord(sector)).join(within());
    const nameOf = (one) => one.names.length ? one.names.slice(0, 2).map(called).join(within()) : say('groups_rest', {n: count(others)}), underOf = (one) => one.names.length ? say('groups_count', {n: count(one.names.length - 2), sectors: sectorsOf(one)}) : '';
    const columns = [
      {key: 'name', word: say('groups_names'), say: nameOf},
      {key: 'weight', word: say('weight'), width: 'number', say: (one) => share(one.weight)},
      {key: 'share', word: say('share'), width: 'number', say: (one) => share(one.share)},
      {key: 'alike', word: say('groups_alike'), width: 'number', say: (one) => one.moves_alike ? fmt(one.moves_alike, 2) : ''},
    ];
    return Board.card('groups', {name: say('groups'), value: share(first.share, 0), note: say('groups_note', {n: count(first.names.length), weight: share(first.weight, 0)})},
      html`${DataTable.render('book-risk-groups', {label: say('groups'), rows: [...all, ...(others ? [rest] : [])], key: (one) => one.names[0] || '', columns, under: underOf, plain: true})}<p class="page-note">${say('groups_said')}</p>`);
  }

  /* ---- what it could cost, and whether to believe it ---- */
  /* The falls a reader knows by name, each by a day inside it. */
  const KNOWN = {2018: '2018-12-20', 2020: '2020-03-16', 2022: '2022-06-16', 2025: '2025-04-04'};
  function falls(x) {
    const all = x.past_falls || [];
    if (!all.length) return '';
    const worst = all.reduce((one, other) => other.book < one.book ? other : one), span = (one) => say('falls_span', {from: one.from, to: one.to});
    const known = (one) => one.kind === 'WORST_MONTH_OF_THE_YEAR' ? 'worst' : Object.keys(KNOWN).find((year) => one.from <= KNOWN[year] && KNOWN[year] <= one.to), nameOf = (one) => known(one) ? say('falls_' + known(one)) : span(one);
    const priced = (one) => { const all = one.without_a_price, told = (some) => some.map((row) => `${row.name} ${share(row.weight)}`).join(within()), rest = all.slice(3); return !all.length ? '' : html`<span class="hint" data-tip="${told(all)}" tabindex="0">${say('falls_priced', {names: rest.length ? say('falls_more', {names: told(all.slice(0, 3)), n: count(rest.length), weight: share(sum(rest, 'weight'))}) : told(all)})}</span>`; };
    const under = (one) => { const at = known(one) ? span(one) : '', gone = priced(one); return html`${at}${at && gone ? ' \u00b7 ' : ''}${gone}`; };
    const small = (one) => ({key: one.from, name: nameOf(one), note: under(one), on: one === worst, days: one.path.sessions,
      lines: [{kind: 'index', name: say('falls_index'), values: one.path.index}, {kind: 'ours', name: say('falls_book'), values: one.path.book}]});
    return Board.card('falls', {name: say('falls'), value: loss(worst.book), note: say('falls_note', {span: nameOf(worst)})},
      Chart.several('book-risk-falls', {label: say('falls'), all: all.map(small), tell: loss, monthly: x.grain === 'month', beside: html`<p>${say('falls_said')}</p>`}));
  }
  /* A day a dot, under it the loss the model gave one day in twenty to pass; a day that passed it is orange. */
  function record(x) {
    const read = x.model_record, days = read?.days;
    if (!days?.sessions.length) return '';
    const [sixty] = read.spans, deepest = Math.min(...days.came);
    const spanned = (one) => html`<p class="page-note">${say('record_span', {n: count(one.sessions), expected: share(one.expected_volatility_annualized), came: share(one.came_volatility_annualized), beyond: count(one.days_beyond_the_loss), due: fmt(one.days_beyond_expected, 0)})}</p>`;
    const row = (day, i) => ({name: day, foot: day.slice(5), value: days.came[i], kind: days.came[i] < days.loss_line[i] ? 'watch' : '', told: days.came[i] === deepest ? loss(deepest) : '', said: [[say('record_came'), loss(days.came[i])], [say('record_line'), loss(days.loss_line[i])]]});
    return Board.card('record', {name: say('record'), value: say('record_value', {n: count(sixty.days_beyond_the_loss)}), note: say('record_note', {n: count(sixty.sessions), due: count(sixty.days_beyond_expected)})},
      html`${Chart.path('book-risk-record', {label: say('record'), rows: days.sessions.map(row), words: Chart.parts, line: {name: '', values: days.loss_line}, beside: html`<span class="plot-key is-index is-dashed">${say('record_line')}</span>`})}${read.spans.map(spanned)}<p class="page-note">${say('record_said')}</p>`);
  }

  function page() {
    const {value: v, loading, error} = Data.today(), headed = (note = '') => objectHead(t('workbench.tools.book_risk'), '', '', html`${note}${LiveToday.days(v)}`), head = headed();
    if (error) return html`${head}${LiveToday.refused(error)}`;
    if (!v || loading) return html`${head}${skeleton('rows')}`;
    if (v.status !== 'TODAY') return html`${head}${v.date ? LiveToday.missed(v) : emptyState(say('none'), '', 'page-empty', '', {ask: say('none_ask')})}`;
    read(v);
    const {value: x, refused} = S;
    if (refused) return html`${head}${notRead(say('not_read'), refused, '', btn(t('Try again'), 'today-again'))}`;
    if (!x) return html`${head}${skeleton('rows')}`;
    const names = new Map(v.holdings.map((row) => [row.ticker, row.name])), called = (ticker) => names.get(ticker) || ticker;
    return html`${headed(html`<span class="page-note">${say('as_of', {date: x.risk_as_of})}</span>`)}<div class="page-column">${lead(x)}${uncovered(x)}<div class="page-cards is-led">${companies(x, called)}${sectors(x)}${together(x, called)}</div><div class="page-cards">${falls(x)}</div><div class="page-cards">${record(x)}</div></div>`;
  }
  return {page};
})();
PAGES['risk-analysis'] = () => BookRisk.page();

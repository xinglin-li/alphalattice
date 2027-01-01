/* A company, one and the same from every page that names it: how its price went beside the index, what each time the book held it
 * came to, why it is held, how it went beside its industry, and what the day's review found of it; at the right stands what it is. The day itself knows its name, its weight and its industry, which stand at once. The rest is the company's own read
 * (`/api/workbench/company`) and the review's (`/api/workbench/review`), neither of which changes once it is made; what they do
 * not hold is left out. */
const LiveCompany = (() => {
  const S = {span: 'year', every: false};
  const say = (key, slots) => t('workbench.page.company_' + key, slots), ofDay = (key) => LiveToday.say(key), review = (key, slots) => t('workbench.page.review_' + key, slots);
  const asked = (path, fields) => Researches.held(path + '?' + new URLSearchParams(Object.entries({...fields, language: I18N.zh ? 'zh' : 'en'}).filter(([, value]) => value)));
  const dayOf = (v) => ({book: v.book_task_id, date: v.date, update: v.selector?.update_task_id || v.earlier_update, update_publication_hash: v.selector?.update_publication_hash});
  /* A day that knows when a filing of it came in (`filed`) is told what it came to since. */
  const read = (v, id) => asked('/api/workbench/company', {...dayOf(v), company: id, filed: v.filed});
  /* Every company a book holds or let go on a day, and the last days it changed, at once: without a day, on the last of its backtest. */
  const every = (book) => asked('/api/workbench/companies', {book});
  const cards = (v) => asked('/api/workbench/companies', dayOf(v));
  /* The review the day itself names; a day that has none is not asked for one. */
  const reviewOf = (v) => v.reviewed ? asked('/api/workbench/review', {...v.selector, review_publication_hash: v.reviewed.publication}) : null;
  const dash = '\u2013', toned = (words, tone = Board.toneOf(words)) => words ? html`<span class="${tone}">${words}</span>` : '';

  /* ---- how its price went beside the index, over three months, a year or all that is read ---- */
  const SPANS = {quarter: 63, year: 252, years: 755};
  const spans = (x) => { const all = Object.keys(SPANS).filter((key, i, keys) => !i || x.days.length > SPANS[keys[i - 1]] + 1); return all.length > 1 ? Board.choose(say('span'), 'company-span', all.includes(S.span) ? S.span : all.at(-1), all.map((key) => [key, say('span_' + key)])) : ''; };
  /* Both from one close that both have, each on every day of its own exchange to its own last; over them how far it is ahead of the
   * index to the last day both have, said with its days and what each came to over them where one of the two goes on, or what it came to where there is no index. */
  function price(x) {
    const priced = (days, close) => new Map(days.map((day, i) => [day, close[i]]).filter(([, value]) => Number.isFinite(value))), own = priced(x.days, x.close), index = priced(x.index?.days || x.days, x.index?.close || []), last = (some) => [...some.keys()].at(-1);
    const shared = [...own.keys()].filter((day) => index.has(day)), paired = shared.length > 1, both = paired ? shared : [...own.keys()], early = [...own.keys()].at(-1 - SPANS[S.span]) || '';
    const from = both.findLast((day) => day <= early) ?? both[0], end = both.at(-1), days = [...new Set([...own.keys(), ...(paired ? index.keys() : [])])].sort().filter((day) => day >= from), rose = (some) => (day) => some.has(day) ? some.get(day) / some.get(from) - 1 : null;
    const told = (value) => Chart.led([{ours: value, index: 0}]);
    const line = days.map((date) => ({date, ours: rose(own)(date), index: paired ? rose(index)(date) : 0})), ahead = !paired ? say('came') : say(end === last(own) && end === last(index) ? 'ahead' : 'ahead_over', {index: x.index.name, first: from, last: end, name: x.ticker, own: told(rose(own)(end)), its: told(rose(index)(end))});
    return html`${Board.led(toned(Chart.led(line.slice(0, days.indexOf(end) + 1))), ahead)}${Chart.lines(`company:${x.id}:${S.span}`, {label: say('price'), monthly: x.grain === 'month', bridged: true, ...(paired ? {line, names: [x.ticker, x.index.name]} : {days, lines: [{name: x.ticker, kind: 'ours', values: line.map((one) => one.ours)}]})})}`;
  }

  /* ---- each time the book held it: a bar each by what it came to, and the same as rows, the newest first ---- */
  const FEW = 8;
  function rounds(x) {
    const {rows, mean, note} = x.rounds, cut = rows.length > FEW && !S.every, until = (one) => one.to || say('still');
    const bars = rows.filter((one) => one.came !== null).reverse().map((one) => ({name: `${one.from} \u2013 ${until(one)}`, foot: one.from.slice(0, 7), value: one.came, kind: one.came > 0 ? 'gain' : one.came < 0 ? 'loss' : 'rest', said: [[say('came'), one.said], [say('days'), count(one.days)], [say('most'), one.most]]}));
    return html`${Board.led(toned(mean), [note, x.lived_said].filter(Boolean).join(' \u00b7 '))}${Chart.bars(`company-rounds:${x.id}`, {label: say('rounds'), parts: true, rows: bars})}${DataTable.render('company-rounds', {label: say('rounds'), rows, key: (one) => one.from, plain: true, ...(cut ? {short: FEW, way: html`<p class="part-way">${btn(say('every', {n: count(rows.length)}), 'company-every', '', 'text-btn')}</p>`} : {}), columns: [
      {key: 'from', word: say('from'), say: (one) => one.from, width: 'date'}, {key: 'to', word: say('to'), say: (one) => one.to || html`<span class="still">${say('still')}</span>`, width: 'date'}, {key: 'days', word: say('days'), say: (one) => count(one.days), width: 'count'},
      {key: 'most', word: say('most'), say: (one) => one.most, width: 'number'}, {key: 'came', word: say('came'), say: (one) => toned(one.said), width: 'number'}, {key: 'why', word: say('reason'), say: (one) => [one.in, one.out].filter(Boolean).join(' \u2192 '), least: 1}]})}`;
  }

  /* ---- why it is held: the day's own reason, and where each score had it when it was chosen and has it now ---- */
  const chosen = (one) => 'was' in one;
  /* The places stand on one line from the first to the last, the near ones further apart, with the ground on which one is kept.
   * One whose choice is in no record, or who was not chosen, has only the place it has now. */
  function places(p, id) {
    const spread = (place) => 100 * (Math.sqrt(place) - 1) / (Math.sqrt(p.of) - 1), word = (place, one) => place == null ? say('beyond', {n: count(one.of)}) : count(place), stood = (place, one) => spread(place ?? Math.min(p.of, one.of + 1));
    return Chart.pairs({label: say('why'), on: {left: spread, ground: p.out, marks: [[1, '1'], [p.in, say('in', {n: count(p.in)})], [p.out, say('out', {n: count(p.out)})], [p.of, count(p.of)]]}, rows: p.rows.map((one) => ({name: one.name, ...(chosen(one) ? {was: stood(one.was, one)} : {}), now: stood(one.now, one), tone: 'one', said: `${chosen(one) ? word(one.was, one) + ' \u2192 ' : ''}${word(one.now, one)}`}))});
  }
  const why = (x) => x.said || x.places ? html`${x.said ? html`<p class="company-said">${x.said}</p>` : ''}${x.places ? places(x.places, x.id) : ''}` : '';

  const beside = (x) => x.peers.names.map((name, i) => [name, i]).filter(([, i]) => x.peers.rows.some((one) => one.values[i]));
  const peers = (x) => x.peers?.rows.length ? html`${DataTable.render('company-peers', {label: say('peers'), rows: x.peers.rows, key: (one) => one.name, plain: true, columns: [{key: 'name', word: say('over'), say: (one) => one.name}, ...beside(x).map(([name, i]) => ({key: 'c' + i, word: name, say: (one) => toned(one.values[i]), width: 'figures'}))]})}${x.peers.said ? html`<p class="page-note">${x.peers.said}</p>` : ''}` : '';

  /* ---- what the review found of it ---- */
  /* What is to be watched: the risk in a sentence, why it matters, the filing's own words and what to look at next. Who objects to it,
   * and one of which no more is known than their line, stand with the reviewers. */
  const told = (risk) => risk?.risks.some((one) => one.why || one.next || one.quote) ? html`<div class="page-opened">${risk.line ? html`<p>${risk.line}</p>` : ''}${Board.reason({...risk, against: 0})}</div>` : '';
  /* Each filing it read, with the one line a reviewer drew from it; a press goes on to the review's own page, where it is read. */
  function filings(v, r, h) {
    const to = LiveToday.reviewAt(v), rows = r.filings[h.entity] || [];
    const drawn = (file) => { const own = new Set(file.passages.map((one) => one.id)), cites = (one) => one.passages.some((id) => own.has(id)); return r.risks.find((one) => one.tickers.includes(h.ticker) && cites(one))?.title || h.found.find(cites)?.words || (file.unread ? say('unread') : review('read_nothing')); };
    return rows.length ? DataTable.render('company-filings', {label: say('filings'), rows, key: (file) => file.accession, plain: true, open: () => ({page: to.page, extra: {...to.extra, card: h.ticker}}), columns: [
      {key: 'form', word: review('source'), say: (file) => file.form, width: 'date'}, {key: 'filed', word: say('on'), say: (file) => file.filed, width: 'date'}, {key: 'point', word: say('point'), say: drawn}]}) : '';
  }
  /* Each reviewer's own stance on it, the objections first, with the line they gave it; who answered whom is the review's own page's. */
  const SEAT = {ALPHA: 'seat_alpha', RISK: 'seat_risk', CRO: 'seat_cro', PM: 'seat_pm'}, STANCES = ['OBJECT', 'RESERVE', 'SUPPORT'], MARK = {OBJECT: 'failed', RESERVE: 'short', SUPPORT: 'passed'};
  const stancesOf = (r, h) => (r.turns[h.ticker] || []).filter((one) => one.kind === 'STANCE' && !one.under).sort((a, b) => STANCES.indexOf(a.position) - STANCES.indexOf(b.position));
  const stances = (rows) => rows.length ? DataTable.render('company-review', {label: say('review'), rows, key: (one) => one.id, plain: true, columns: [
    {key: 'seat', word: say('seat'), say: (one) => review(SEAT[one.member]), width: 'date'}, {key: 'stance', word: say('stance'), say: (one) => Board.state(MARK[one.position] || 'none', review('did_' + String(one.position || 'stance').toLowerCase())), width: 'state'}, {key: 'point', word: say('point'), say: (one) => one.words}]}) : '';

  /* How a row's price went over its last days: its line, and what it came to where that is `told`; the example has no day's price,
   * and says what it came to over them all, where it is told over 5 days too (`changes`). */
  function lately(x, told = false) {
    if (x.changes?.length && !told) return toned(signedShare(x.changes.at(-1)[1]));
    if (x.changes?.length) return html`${x.changes.map(([n, came], i) => html`${i ? ' \u00b7 ' : ''}<small>${t('workbench.page.strategies_days', {n: count(n)})}</small> ${toned(signedShare(came))}`)}`;
    const close = (x.close || []).filter(Number.isFinite);
    return close.length > 1 ? html`${Chart.spark(x.close)}${told ? toned(signedShare(close.at(-1) / close[0] - 1)) : ''}` : '';
  }

  /* ---- the small card of a row, while the pointer rests on it ---- */
  /* What the table has no column for: why it is held or went (`said`), its part of the day's risk, and its last days of price. `x`
   * is the row of the day's companies, none while they are read (`waits`); the rest is as the row's own page has it. */
  function small(x, {name, sector, move = '', weight, days = 0, waits = false}) {
    const facts = [[ofDay('weight'), weight], [t('workbench.page.holdings_risk_share'), waits ? Board.bar() : x?.risk == null ? '' : fmt(x.risk, 1) + '%'], [days ? t('workbench.page.strategies_days', {n: count(days)}) : say('price'), waits ? Board.bar() : x && lately(x, true)]].filter(([, said]) => said);
    return html`<p class="peek-head">${sector ? LiveToday.sectorKind(sector) : ''}<b>${name}</b>${move ? Board.kind('move', move) : ''}</p>${waits ? html`<p class="peek-said">${Board.bar()}</p>` : x?.said ? html`<p class="peek-said">${x.said}</p>` : ''}<dl class="peek-facts">${facts.map(([word, said]) => html`<div><dt>${word}</dt><dd>${said}</dd></div>`)}</dl>`;
  }
  /* A row of the day's own tables. */
  function rowCard(v, row) {
    const {value, error} = cards(v), change = v.compared && Board.toneFor(row.move) ? toned(Board.points(row), Board.toneFor(row.move)) : '';
    return small(value?.rows?.find((one) => one.id === row.id || one.ticker === row.ticker), {name: LiveToday.company(row), sector: row.sector, move: row.move === 'kept' ? '' : row.move, weight: html`${Board.weights(row)} ${change}`, days: value?.days?.length, waits: !value && !error});
  }

  /* ---- a company, as the panel opens it ---- */
  /* A figure of its strip, with what it means under the pointer; and the places of the four there are while they are read. */
  const figure = (one) => [one.tip ? html`<span class="hint" data-tip="${one.tip}" tabindex="0">${one.name}</span>` : one.name, one.value, one.tone, one.note], WAITS = Array.from({length: 4}, () => [Board.bar(), Board.bar()]);
  const MARKS = {price: 'rise', why: 'info', why_not: 'info', why_left: 'info', rounds: 'swap', peers: 'office', filings: 'file', review: 'approve'};
  /* `v` is the day, `id` the company as the day names it, `row` its holding, `state` how it stands in the review and `risk` what is to
   * be watched of it; `dates` are when it was picked and held from, as the page's own day has them, and `rank` its place by weight. */
  function opened(v, id, {name, ticker, row = null, risk = null, share = '', state = '', dates = [], rank = ''}) {
    const {value, error} = read(v, id), x = value?.status === 'COMPANY' ? value : null, refused = value && !x, said = reviewOf(v)?.value, h = said?.status === 'REVIEW' ? said.holdings.find((one) => one.ticker === ticker) : null;
    const weight = row ? row.move === 'exited' ? '0%' : row.now : share, moved = row && v.compared && Board.toneFor(row.move) ? toned(Board.points(row), Board.toneFor(row.move)) : '';
    const about = x ? x.facts.map((one) => [one.name, html`${one.value}${one.note ? html` <small>${one.note}</small>` : ''}`]) : [[say('ticker'), ticker], [ofDay('sector'), row?.sector && LiveToday.sectorWord(row.sector)], ...dates].filter(([, one]) => one), placed = rank ? [[ofDay('rank'), rank]] : [];
    const part = (key, body, rest) => isBlank(body) ? '' : Panel.section(say(key), body, {ic: MARKS[key], ...rest}), waits = (key, long) => Panel.section(say(key), Board.held(long), {ic: MARKS[key]});
    const files = h ? said.filings[h.entity]?.length : 0, views = h ? stancesOf(said, h) : [], left = row?.move === 'exited';
    return {name, state, kind: row?.sector ? LiveToday.sectorKind(row.sector) : '', measures: [[ofDay('weight'), weight, '', moved], ...(x ? x.figures.map(figure) : value || error ? [] : WAITS)].filter(([, one]) => one), aside: [{title: say('about'), rows: [...about, ...placed]}],
      body: html`${row?.unpriced ? html`<p>${row.unpriced}</p>` : ''}${error ? Board.unread(say('not_read'), 'researches-again') : refused ? html`<p>${value.said}</p>` : !x ? html`${waits('price', true)}${waits('why')}`
        : html`${x.close ? part('price', price(x), {tools: spans(x)}) : ''}${part(left ? 'why_left' : x.unheld ? 'why_not' : 'why', why(x), {tools: x.places?.rows.some(chosen) ? Chart.sides([say('then'), say('now')]) : ''})}${x.rounds ? part('rounds', rounds(x), {n: x.rounds.rows.length}) : ''}`}${isBlank(told(risk)) ? '' : Panel.section(review('risk'), told(risk), {ic: 'warning'})}${x ? part('peers', peers(x)) : ''}${h ? part('filings', filings(v, said, h), {n: files}) : ''}${part('review', stances(views), {n: views.length})}`};
  }
  return {read, opened, small, lately, rowCard, book: every, cards, span: (key) => { S.span = key; patchMain(); }, every: () => { S.every = true; patchMain(); }};
})();

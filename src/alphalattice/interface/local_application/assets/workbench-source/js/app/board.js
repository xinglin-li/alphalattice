/* The pieces the pages are made of: what the page is of, a figure's card, a strip of figures, a section under its hairline, a
 * company's name with its weights, and what a press opens in place. A card's picture is `Chart`'s. One thing is open at a time and the address names it (`card`), so a link, a reload and the browser's way back
 * keep it. */
const Board = (() => {
  const say = (key, slots) => t('workbench.board.' + key, slots);
  const opened = () => hashParams().get('card') || '';
  function press(key) {
    const next = opened() === key ? '' : key;
    (next && !opened() ? pushHash : replaceHash)({card: next});
    patchMain();
    markCut();
  }

  /* ---- figures, sections and choices ---- */
  const toneOf = (words) => String(words).startsWith('+') ? 'gain' : String(words).startsWith('\u2212') ? 'loss' : '';
  const bar = () => html`<span class="ph" aria-hidden="true"></span>`; // in the place of words still on their way
  /* A figure with its words; one that brings no `value` is still read. */
  const figure = ({name, value = bar(), tone = '', note = '', tip = ''}) => html`<div class="page-stat"><dt>${tip ? html`<span class="hint" data-tip="${tip}" tabindex="0">${name}</span>` : name}</dt><dd class="num ${tone}">${value}</dd>${note ? html`<dd class="page-stat-note">${note}</dd>` : ''}</div>`;
  /* `even`: cells of one width, whose first letters the columns of the table under them start at (`is-quarter`, `is-fifth`). */
  const strip = (cells, label, even = false) => html`<dl class="page-strip${even ? ' is-even' : ''}" aria-label="${label}">${cells.filter(Boolean).map(figure)}</dl>`;
  /* A figure's card opens in one way: what it is of, with its choices (`tools`) and the way to its page beside it; the one figure
   * that is its answer (`value`), with a grey sentence beside it (`note`); and under them its picture. */
  const led = (value, note = '') => html`<p class="card-led"><b class="num">${value}</b>${note ? html`<span>${note}</span>` : ''}</p>`;
  /* The icon before its name (`ic`), by its part of the page where the page names none. */
  const ICONS = {strategy: 'layers', strategies: 'layers', line: 'rise', books: 'rise', rolling: 'rise', trend: 'rise', months: 'bars', ic: 'bars', by_month: 'bars', excess: 'bars', tenths: 'bars', agent: 'agent', changes: 'swap', review: 'approve', sectors: 'grid', risk: 'speed', topics: 'warning', tries: 'lab', t: 'rise', kinds: 'data', sources: 'data', gaps: 'info', loaded: 'download'};
  /* The one `answer` of a page has no frame, and its figure is the page's largest. One that is `lined` says its name and its figure on
   * one line, over a picture of as many rows as there are industries. */
  function card(key, {name, ic = ICONS[key], n = null, value = '', note = '', tools = '', lined = false, answer = false}, body = '') {
    return html`<section class="page-card${lined ? ' is-lined' : ''}${answer ? ' is-answer' : ''}" data-part="${key}" aria-label="${name}"><header class="card-head"><h2>${ic ? icon(ic) : ''}${name}</h2>${beside(n, tools)}</header>${value ? led(value, note) : ''}${body}</section>`;
  }
  /* What stands beside a card's name, on a page as in the drawer: how many it holds, and at the line's end what can be done with it. */
  const beside = (n, tools = '') => html`${n === null ? '' : html`<span class="page-count num">${count(n)}</span>`}${tools ? html`<span class="page-tools">${tools}</span>` : ''}`;
  /* What stands in a card while it is read: its figure's bar and four rows, in the height of a picture or, with `long`, of one
   * of many days. And the one sentence of a card with nothing to show, which says what to do next, or of one that was not read
   * (`failed`); `unread` asks again. */
  const held = (long = false) => html`<div class="card-held${long ? ' is-long' : ''}" aria-busy="true" aria-label="${t('Reading')}">${Array.from({length: 5}, () => html`<span class="ph"></span>`)}</div>`;
  const none = (words, failed = false) => html`<div class="card-none${failed ? ' is-failed' : ''}">${words}</div>`;
  /* The records a list could not read, under what it could: which they are, by the last of their IDs, and why the first was not. */
  const NAMED = 5, lost = (all) => all?.length ? notRead(say('lost', {n: count(all.length), ids: [...all.slice(0, NAMED).map((one) => one.capability || (one.task_id || one.trial || one.feature_plan_hash).slice(-8)), ...(all.length > NAMED ? ['\u2026'] : [])].join(', ')}), {body: all[0]}) : '';
  const unread = (words, action) => none(html`<p>${words}</p>${btn(t('Try again'), action)}`, true);
  /* The pages of one place, their names in a list at its left and over it on a narrow page: each with its icon, a grey word
   * (`note`), or how many things in it wait for the person (`waits`). */
  const rooms = (label, all, now, body) => html`<div class="page-rooms"><nav aria-label="${label}">${all.map((x) => html`<a href="${routeUrl(x.page)}"${x.page === now ? html` aria-current="page"` : ''}>${icon(x.ic)}<span>${x.name}</span>${x.waits ? html`<b class="num" data-tip="${say('waits', {n: count(x.waits)})}">${count(x.waits)}</b>` : x.note ? html`<small class="num">${x.note}</small>` : ''}</a>`)}</nav><div class="page-column">${body}</div></div>`;
  /* What the page is of: its name, what was asked of it (`asked`), how it stands, and at the row's end a choice or its counts; without
   * a name it is still read. */
  const title = (name = '', state = '', end = '', asked = '') => html`<header class="page-title"><h2${name ? '' : html` aria-label="${t('Reading')}"`}>${name || bar()}</h2>${asked ? html`<p class="page-asked" data-tip="@overflow">${asked}</p>` : ''}${state ? html`<span class="page-standing">${state}</span>` : ''}${end ? html`<span class="page-tools">${end}</span>` : ''}</header>`;
  const head = (title, {n = null, note = '', tools = ''} = {}) => html`<header class="page-head">${title}${n === null ? '' : html`<span class="page-count num">${count(n)}</span>`}${note ? html`<span class="page-note">${note}</span>` : ''}${tools ? html`<span class="page-tools">${tools}</span>` : ''}</header>`;
  const section = (key, title, body, rest) => html`<section class="page-section" data-part="${key}" aria-label="${title}">${head(html`<h2>${title}</h2>`, rest)}${body}</section>`;
  /* A choice of one: each with its word and, where it counts, how many. */
  const choose = (label, action, now, all) => html`<span class="ui-segments" role="group" aria-label="${label}">${all.map(([value, word, n]) => segBtn(n === undefined ? word : html`${word} <b class="num">${count(n)}</b>`, action, value, value === now))}</span>`;

  /* The day in view between the day before and the day after, and every day in its list. `all`: each day's value, its words
   * and what is known of it, the newest first; one that is the day above it once more is `again`, and no step stops at it. `from`:
   * the day last asked for, which the arrows go on from while it is read; `foot`: a line under the list. */
  function days(id, action, all, shown, face, busy = false, from = shown, foot = '') {
    const whole = (one) => !one.again, each = all.filter(whole), here = all.slice(0, all.findIndex((one) => one.value === from) + 1).filter(whole).length - 1;
    const step = (one, word) => btnAttrs(icon('chevron', 'is-' + word), action, one?.value || '', 'icon-btn', html`aria-label="${say(word)}" data-tip="${one ? one.title : say(word)}"${one ? '' : ' disabled'}`);
    return html`<span class="day-switch"${busy ? ' aria-busy="true"' : ''}>${step(here < 0 ? null : each[here + 1], 'before')}${picker(id, all, {kind: 'text', selected: shown, label: say('day'), foot, face: html`<span class="num">${face}</span>`})}${step(here < 0 ? null : each[here - 1], 'after')}</span>`;
  }

  /* ---- a company's row ---- */
  const named = (row) => row.name && row.name !== row.ticker;
  const name = (row, note = '') => html`<span class="page-name"><b>${row.name || row.ticker}</b><small>${named(row) ? html`<span>${row.ticker}</span>` : ''}${note ? html`<span>${note}</span>` : ''}</small></span>`;
  const toneFor = (move) => ({opened: 'gain', increased: 'gain', reduced: 'loss', exited: 'loss'})[move] || '';
  const bare = (weight) => String(weight).replace('%', '');
  /* The weight before and the weight now; a side the company was not held on is a dash. */
  const weights = (row) => html`<span>${row.before === null && row.move !== 'opened' ? '' : html`<span class="still">${row.move === 'opened' ? '\u2013' : bare(row.before)}</span> `}<span>${row.before === null && row.move !== 'opened' ? '' : '\u2192 '}${row.move === 'exited' ? '\u2013' : row.now}</span></span>`;
  /* The same in plain words, for what the pointer says. */
  const weighed = (row) => `${row.move === 'opened' || row.before === null ? '\u2013' : row.before} \u2192 ${row.move === 'exited' ? '\u2013' : row.now}`;
  /* A change of weight, with the unit the weights beside it have. */
  const percent = (change) => change ? change + '%' : '', points = (row) => percent(signed(row.points, 'ratio'));
  /* ---- a state, and how a strategy was judged ---- */
  /* A state is a shape and a word: a tick, a cross, a turning mark, an empty ring. */
  const SHAPES = {passed: 'checkcircle', seen: 'checkcircle', failed: 'ban', running: 'activity', waiting: 'clock', short: 'partial', untold: 'minus', repeats: 'copy', none: 'ring', elsewhere: 'ring', lost: 'info', watch: 'warning', stopped: 'warning'};
  /* Why a result that leads has no verdict, by its list or by the files before it: under the pointer wherever its word stands. */
  const untold = (key) => ['untold', 'repeats'].includes(key) ? html` data-tip="${t('report.strategy.' + key)}"` : '';
  const state = (kind, word) => html`<span class="state-mark is-${kind}"${untold(kind)}>${icon(SHAPES[kind])}<span>${word}</span></span>`;
  /* What kind a thing is, as a chip: its mark and its word on a pale ground, the same in a list, on the thing that is opened and in
   * its title. One table for every page: `words` is where the kinds of a sort have their words, and a kind's ground is one of the
   * six of the design (`chip-…`), none of which is a state's colour. */
  const KINDS = {
    work: {words: 'report.entry.kind.', research: ['note', 'blue'], backtest: ['rise', 'teal'], factor: ['bars', 'violet'], day: ['history', 'grey']},
    result: {words: 'workbench.page.judged_', passed: ['checkcircle', 'blue'], failed: ['ban', 'grey'], short: ['partial', 'amber'], untold: ['minus', 'grey'], repeats: ['copy', 'grey'], too_few: ['calendar', 'grey'], stopped: ['warning', 'amber'], running: ['activity', 'grey'], queued: ['clock', 'grey'], elsewhere: ['outside', 'grey'], lost: ['info', 'amber'], none: ['ring', 'grey']},
    lesson: {words: 'workbench.page.learned_is_', verified: ['checkcircle', 'blue'], unverified: ['clock', 'grey'], broken: ['ban', 'amber']},
    family: {words: 'workbench.page.factor_family_', momentum: ['linear', 'blue'], trend: ['rise', 'blue'], reversal: ['turned', 'blue'], seasonality: ['calendar', 'blue'], volatility: ['speed', 'violet'], systematic: ['globe', 'violet'], moments: ['grouped', 'violet'], lottery: ['lightning', 'violet'],
      liquidity: ['stream', 'teal'], volume: ['dollar', 'teal'], technical: ['measure', 'pink'], own: ['user', 'grey']},
    sector: {words: 'workbench.sector.', technology: ['chip', 'blue'], communication_services: ['speech', 'blue'], financial_services: ['dollar', 'teal'], real_estate: ['office', 'teal'], healthcare: ['plusbox', 'pink'], consumer_defensive: ['shop', 'pink'], consumer_cyclical: ['credit', 'violet'],
      energy: ['data', 'amber'], utilities: ['lightning', 'amber'], industrials: ['wrench', 'grey'], basic_materials: ['cube', 'grey']},
    step: {words: 'workbench.page.step_kind_', work: ['note', 'grey'], person: ['user', 'blue'], agent: ['agent', 'violet'], review: ['approve', 'violet'], data: ['data', 'teal'], filing: ['text', 'teal'], backtest: ['rise', 'teal'], study: ['nodes', 'blue'], strategy: ['layers', 'blue'], script: ['code', 'blue'], positions: ['pie', 'pink'], note: ['edit', 'grey'], other: ['wrench', 'grey']},
    move: {words: 'workbench.page.today_', opened: ['plus', 'blue'], increased: ['above', 'teal'], reduced: ['below', 'pink'], exited: ['minus', 'grey'], put_off: ['clock', 'amber']},
    risk: {words: 'workbench.page.review_topic_', legal_regulatory: ['gavel', 'violet'], governance_controls: ['office', 'blue'], capital_dilution: ['pie', 'pink'], commercial_counterparty: ['connect', 'teal'], liquidity_going_concern: ['dollar', 'amber'], operations_supply: ['wrench', 'teal'],
      product_safety_cyber: ['exposed', 'violet'], corporate_action_listing: ['branch', 'blue'], objected: ['speech', 'amber'], none: ['info', 'grey']},
    member: {words: 'workbench.page.team_name_', lead: ['team', 'blue'], analyst: ['text', 'teal'], reviewer: ['approve', 'violet'], committee: ['gavel', 'violet'], signal: ['rise', 'blue'], risk: ['speed', 'amber'], factor: ['bars', 'teal'], portfolio: ['pie', 'pink'], data: ['data', 'teal'], keeper: ['edit', 'grey'],
      research: ['lab', 'blue'], upkeep: ['wrench', 'grey'], own: ['user', 'grey']},
    seat: {words: 'workbench.page.review_seat_', alpha: ['nodes', 'blue'], risk: ['review', 'violet'], cro: ['approve', 'teal'], pm: ['portfolio', 'grey']},
  };
  /* Things one can open, two to a line where there is room: each its mark in a tile, its name with a word for what is out of the
   * ordinary, one sentence, and at its end one figure or a switch. */
  const shelf = (label, page, rows) => html`<ul class="shelf" aria-label="${label}">${rows.map(({mark: [sort, key] = [], glyph: drawn, name, tags = [], says = '', end = '', turn = '', to}) => { const [ic, ground] = drawn ? [] : KINDS[sort][key]; return html`<li>${link(html`<span class="shelf-tile" aria-hidden="true">${drawn ? glyph(drawn) : html`<span class="kind is-${ground}">${icon(ic)}</span>`}</span><span class="shelf-words"><b><span data-tip="@overflow">${name}</span>${tags.map((tag) => html`<span class="kind is-blue">${tag}</span>`)}</b><small data-tip="@overflow">${says}</small></span>${end ? html`<span class="shelf-end num">${end}</span>` : ''}`, page, 'shelf-row', to)}${turn}</li>`; })}</ul>`;
  /* With `n`, how many there are of it: a chip that is pressed to show them. */
  const kind = (sort, key, n = null) => { const {words, [key]: [ic, ground]} = KINDS[sort]; return html`<span class="kind is-${ground}"${untold(key)}>${icon(ic)}<span>${t(words + key)}</span>${n === null ? '' : html`<b class="num">${count(n)}</b>`}</span>`; };
  /* The same as a mark alone, before the name of a thing that has a page of its own; its word is under the pointer. */
  const tile = (sort, key) => { const {words, [key]: [ic, ground]} = KINDS[sort]; return html`<span class="kind is-tile is-${ground}" role="img" aria-label="${t(words + key)}" data-tip="${t(words + key)}">${icon(ic)}</span>`; };
  /* What stands beside any return of a strategy or a try: whether it passed, among how many tries, over which days. `kind`
   * is `passed`, `failed`, `short` (too few days to say), `untold` (a list that cannot tell), `repeats` (the lead of earlier files), `stopped`, `waiting`, or `none` where it never was judged. */
  const judged = ({word = '', kind = Researches.endedAs(word), tries = null, from = '', to = ''}) => html`<span class="page-judged">${state(kind, t('workbench.page.judged_' + kind))}${tries ? html`<span class="num">${t('workbench.page.judged_tries', {n: count(tries)})}</span>` : ''}${from ? html`<span class="num">${t('workbench.page.judged_span', {from, to})}</span>` : ''}</span>`;

  /* How a holding stands in its review, in one mark and one word on every page; amber is for the ones to watch alone. */
  const LEVELS = {watch: 'watch', minor: 'none', calm: 'passed', quiet: 'none', missed: 'short'};
  /* How heavy a risk is, by the Host's rank from one to three (`how_heavy`), as three bars: their count says it without the colour.
   * NOTICE names its source. */
  const heavyWord = (rank) => t('workbench.board.heavy_' + rank), heavy = (rank, said = '') => html`<svg class="heavy-mark is-${rank}" viewBox="0 0 12 11" role="img" aria-label="${said || heavyWord(rank)}">${[0, 1, 2].map((i) => html`<rect x="${4.5 * i}" y="${7 - 3 * i}" width="3" height="${4 + 3 * i}" rx="0.5"${i < rank ? ' class="is-on"' : ''}/>`)}</svg>`;
  const levelWord = (level) => t('workbench.page.review_level_' + level), level = (one, rank = 0) => rank ? html`<span class="state-mark">${heavy(rank)}<span>${levelWord(one)}</span></span>` : state(LEVELS[one], levelWord(one));

  /* ---- a company to watch: its reason, the filing it rests on, and what the reviewers hold ---- */
  const codes = (x) => (x.tickers || [x.ticker]).join(', '); // a company with several share classes at issue names each
  /* How many members are against a holding, by its own code: a company's share classes are judged apart. */
  const against = (x, ticker) => new Set((x?.said || []).filter((s) => s.on.includes(ticker) && AGAINST.has(s.position)).map((s) => s.member)).size;
  const SEATS = {ALPHA: 'seat_alpha', RISK: 'seat_risk', CRO: 'seat_cro', PM: 'seat_pm'}, AGAINST = new Set(['OBJECT', 'CHALLENGE']);
  function reason(x) {
    const after = (words, said) => String(words || '').startsWith(said) ? words.slice(said.length).trim() : words; // what its row has not said yet
    const told = (risk) => html`${after(risk.title, x.line) ? html`<p>${after(risk.title, x.line)}</p>` : ''}${after(after(risk.why, x.line), risk.title) ? html`<p>${after(after(risk.why, x.line), risk.title)}</p>` : ''}${risk.quote ? quote(risk.quote) : ''}${risk.next ? html`<p class="page-next"><b>${say('next')}</b> ${risk.next}</p>` : ''}`;
    const seat = (s) => html`<li><b>${t('workbench.page.review_' + SEATS[s.member])}</b><span>${t('workbench.page.review_did_' + s.position.toLowerCase())}</span><span>${x.tickers?.length > 1 ? html`<small>${s.on.join(', ')}</small> ` : ''}${s.line || ''}</span></li>`;
    const said = x.said.filter((s) => AGAINST.has(s.position) || s.position === 'RESERVE');
    return html`${x.risks.map(told)}${x.against ? html`<ul class="page-seats">${said.map(seat)}</ul>` : ''}`;
  }
  const source = (x) => x.form ? html`<span class="page-source num">${x.form}${x.filed ? ' ' + String(x.filed).slice(5) : ''}</span>` : '';
  /* `inline`: it opens under its row; without, in the panel. */
  function watched(x, key, inline = true) {
    const open = inline && opened() === key;
    const face = html`<span class="page-name"><b data-tip="@overflow">${x.name || codes(x)}</b><small>${named(x) ? html`<span>${codes(x)}</span>` : ''}<span class="page-share num">${x.share}</span>${source(x)}</small></span>${x.against ? html`<span class="page-chip warn">${say('against', {n: count(x.against)})}</span>` : html`<span></span>`}<span class="page-reason">${x.line}</span>`;
    return html`<li class="page-item is-watch${open ? ' is-open' : ''}">${btnAttrs(face, 'card', key, 'page-row is-watch', inline ? html`aria-expanded="${open}"` : '')}${open ? html`<div class="page-opened">${reason(x)}</div>` : ''}</li>`;
  }
  const quote = (x) => html`<figure class="page-quote">${fold(x.text)}<figcaption>${x.address ? html`<a href="${x.address}" target="_blank" rel="noopener noreferrer">${x.form} · ${x.filed}${icon('arrow')}</a>` : html`${x.form} · ${x.filed}`}</figcaption></figure>`;
  const fold = (text, word = t('workbench.page.review_unfold')) => html`<div class="verdict-quote"><blockquote>${text}</blockquote>${btnAttrs(html`<span class="when-cut">${word}</span><span class="when-whole">${t('workbench.page.review_fold')}</span>${icon('chevron')}`, 'quote-unfold', '', 'text-btn compact', 'aria-expanded="false"')}</div>`;
  // only a passage its place cuts, or one whose unmarked paragraphs wait (`is-apart`), is unfolded
  function markCut() { for (const text of $$('.verdict-quote > blockquote')) text.parentElement.toggleAttribute('data-cut', text.scrollHeight > text.clientHeight + 1 || Boolean(text.querySelector('.is-apart'))); }
  function unfold(button) { button.setAttribute('aria-expanded', String(button.parentElement.classList.toggle('is-whole'))); }
  return {opened, press, toneOf, SHAPES, rooms, KINDS, kind, tile, shelf, card, beside, led, bar, held, none, unread, lost, strip, title, head, section, choose, days, name, weights, weighed, percent, points, toneFor, state, heavy, heavyWord, level, levelWord, judged, against, reason, watched, fold, markCut, unfold};
})();

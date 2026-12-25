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
  const figure = ({name, value, tone = '', note = '', tip = ''}) => html`<div class="page-stat"><dt>${tip ? html`<span class="hint" data-tip="${tip}" tabindex="0">${name}</span>` : name}</dt><dd class="num ${tone}">${value}</dd>${note ? html`<dd class="page-stat-note">${note}</dd>` : ''}</div>`;
  const strip = (cells, label) => html`<dl class="page-strip" aria-label="${label}">${cells.filter(Boolean).map(figure)}</dl>`;
  /* A figure's card: what it is of, with its choices (`tools`) and the way to its page beside it; what it came to (`value`)
   * with a grey line beside that (`note`); and under them its picture. */
  const led = (value, note = '', tone = '') => html`<p class="card-led"><b class="num ${tone}">${value}</b>${note ? html`<span>${note}</span>` : ''}</p>`;
  const card = (key, {ic, name, value = '', tone = '', note = '', tools = ''}, body = '') => html`<section class="page-card" data-part="${key}" aria-label="${name}"><header class="card-head"><h2>${icon(ic)}<span>${name}</span></h2>${tools ? html`<span class="page-tools">${tools}</span>` : ''}</header>${value ? led(value, note, tone) : ''}${body}</section>`;
  /* What the page is of: its name, how it stands, and at the row's end a choice or its counts. */
  const title = (name, state = '', end = '') => html`<header class="page-title"><h2>${name}</h2>${state ? html`<span class="page-standing">${state}</span>` : ''}${end ? html`<span class="page-tools">${end}</span>` : ''}</header>`;
  const head = (title, {n = null, note = '', tools = ''} = {}) => html`<header class="page-head">${title}${n === null ? '' : html`<span class="page-count num">${count(n)}</span>`}${note ? html`<span class="page-note">${note}</span>` : ''}${tools ? html`<span class="page-tools">${tools}</span>` : ''}</header>`;
  const section = (key, title, body, rest) => html`<section class="page-section" data-part="${key}" aria-label="${title}">${head(html`<h2>${title}</h2>`, rest)}${body}</section>`;
  /* A choice of one: each with its word and, where it counts, how many. */
  const choose = (label, action, now, all) => html`<span class="ui-segments" role="group" aria-label="${label}">${all.map(([value, word, n]) => segBtn(n === undefined ? word : html`${word} <b class="num">${count(n)}</b>`, action, value, value === now))}</span>`;

  /* The day in view between the day before and the day after, and every day in its list. `all`: each day's value, its words
   * and what is known of it, the newest first; one that is the day above it once more is `again`, and no step stops at it. `from`:
   * the day last asked for, which the arrows go on from while it is read. */
  function days(id, action, all, shown, face, busy = false, from = shown) {
    const whole = (one) => !one.again, each = all.filter(whole), here = all.slice(0, all.findIndex((one) => one.value === from) + 1).filter(whole).length - 1;
    const step = (one, word) => btnAttrs(icon('chevron', 'is-' + word), action, one?.value || '', 'icon-btn', html`aria-label="${say(word)}" data-tip="${one ? one.title : say(word)}"${one ? '' : ' disabled'}`);
    return html`<span class="day-switch"${busy ? ' aria-busy="true"' : ''}>${step(here < 0 ? null : each[here + 1], 'before')}${picker(id, all, {kind: 'text', selected: shown, label: say('day'), face: html`<span class="num">${face}</span>`})}${step(here < 0 ? null : each[here - 1], 'after')}</span>`;
  }

  /* ---- a company's row ---- */
  const named = (row) => row.name && row.name !== row.ticker;
  const name = (row, note = '') => html`<span class="page-name"><b>${row.name || row.ticker}</b><small>${named(row) ? html`<span>${row.ticker}</span>` : ''}${note ? html`<span>${note}</span>` : ''}</small></span>`;
  const toneFor = (move) => ({opened: 'gain', increased: 'gain', reduced: 'loss', exited: 'loss'})[move] || '';
  const bare = (weight) => String(weight).replace('%', '');
  /* The weight before and the weight now; a side the company was not held on is a dash. */
  const weights = (row) => html`<span>${row.before === null && row.move !== 'opened' ? '' : html`<span class="still">${row.move === 'opened' ? '\u2013' : bare(row.before)} \u2192</span> `}${row.move === 'exited' ? '\u2013' : row.now}</span>`;
  const points = (row) => signed(row.points, 'ratio');
  /* ---- a state, and how a strategy was judged ---- */
  /* A state is a shape and a word: a tick, a cross, a turning mark, an empty ring. */
  const SHAPES = {passed: 'checkcircle', seen: 'checkcircle', failed: 'ban', running: 'activity', waiting: 'clock', short: 'partial', none: 'ring', watch: 'warning', stopped: 'warning'};
  const state = (kind, word) => html`<span class="state-mark is-${kind}">${icon(SHAPES[kind])}<span>${word}</span></span>`;
  /* What stands beside any return of a strategy or a try: whether it passed, among how many tries, over which days. `kind`
   * is `passed`, `failed`, `short` (too few days to say), `stopped`, `waiting`, or `none` where it never was judged. */
  const judged = ({kind, tries = null, from = '', to = ''}) => html`<span class="page-judged">${state(kind, t('workbench.page.judged_' + kind))}${tries ? html`<span class="num">${t('workbench.page.judged_tries', {n: count(tries)})}</span>` : ''}${from ? html`<span class="num">${t('workbench.page.judged_span', {from, to})}</span>` : ''}</span>`;

  /* How a holding stands in its review, in one mark and one word on every page; amber is for the ones to watch alone. */
  const LEVELS = {watch: 'watch', minor: 'none', calm: 'passed', quiet: 'none', missed: 'short'};
  const levelWord = (level) => t('workbench.page.review_level_' + level), level = (one) => state(LEVELS[one], levelWord(one));

  /* ---- a company to watch: its reason, the filing it rests on, and what the reviewers hold ---- */
  const codes = (x) => (x.tickers || [x.ticker]).join(', '); // a company with several share classes at issue names each
  /* How many members are against a holding, by its own code: a company's share classes are judged apart. */
  const against = (x, ticker) => new Set((x?.said || []).filter((s) => s.on.includes(ticker) && AGAINST.has(s.position)).map((s) => s.member)).size;
  const SEATS = {ALPHA: 'seat_alpha', RISK: 'seat_risk', CRO: 'seat_cro', PM: 'seat_pm'}, AGAINST = new Set(['OBJECT', 'CHALLENGE']);
  function reason(x) {
    const after = (words, said) => String(words || '').startsWith(said) ? words.slice(said.length).trim() : words; // what its row has not said yet
    const told = (risk) => html`${after(risk.title, x.line) ? html`<p>${after(risk.title, x.line)}</p>` : ''}${after(after(risk.why, x.line), risk.title) ? html`<p>${after(after(risk.why, x.line), risk.title)}</p>` : ''}${risk.quote ? quote(risk.quote) : ''}${risk.next ? html`<p class="page-next"><b>${say('next')}</b> ${risk.next}</p>` : ''}`;
    const seat = (s) => html`<li><b>${t('workbench.page.review_' + SEATS[s.member])}</b><span>${t('workbench.page.review_said_' + s.position.toLowerCase())}</span><span>${x.tickers?.length > 1 ? html`<small>${s.on.join(', ')}</small> ` : ''}${s.line || ''}</span></li>`;
    const said = x.said.filter((s) => AGAINST.has(s.position) || s.position === 'RESERVE');
    return html`${x.risks.map(told)}${x.against ? html`<ul class="page-seats">${said.map(seat)}</ul>` : ''}`;
  }
  const source = (x) => x.form ? `${x.form}${x.filed ? ' · ' + String(x.filed).slice(5) : ''}` : '';
  /* `inline`: it opens under its row; without, in the panel. */
  function watched(x, key, inline = true) {
    const open = inline && opened() === key;
    const face = html`<span class="page-name"><b>${x.name || codes(x)}</b><small>${named(x) ? html`<span>${codes(x)}</span>` : ''}<span class="page-share num">${x.share}</span></small></span><span class="page-source num">${x.against ? html`<span class="page-chip warn">${say('against', {n: count(x.against)})}</span> ` : ''}${source(x)}</span><span class="page-reason">${x.line}</span>`;
    return html`<li class="page-item is-watch${open ? ' is-open' : ''}">${btnAttrs(face, 'card', key, 'page-row is-watch', inline ? html`aria-expanded="${open}"` : '')}${open ? html`<div class="page-opened">${reason(x)}</div>` : ''}</li>`;
  }
  const quote = (x) => html`<figure class="page-quote">${fold(x.text)}<figcaption>${x.address ? html`<a href="${x.address}" target="_blank" rel="noopener noreferrer">${x.form} · ${x.filed}${icon('arrow')}</a>` : html`${x.form} · ${x.filed}`}</figcaption></figure>`;
  const fold = (text, word = t('workbench.page.review_unfold')) => html`<div class="verdict-quote"><blockquote>${text}</blockquote>${btnAttrs(html`<span class="when-cut">${word}</span><span class="when-whole">${t('workbench.page.review_fold')}</span>${icon('chevron')}`, 'quote-unfold', '', 'text-btn compact', 'aria-expanded="false"')}</div>`;
  // only a passage its place cuts, or one whose unmarked paragraphs wait (`is-apart`), is unfolded
  function markCut() { for (const text of $$('.verdict-quote > blockquote')) text.parentElement.toggleAttribute('data-cut', text.scrollHeight > text.clientHeight + 1 || Boolean(text.querySelector('.is-apart'))); }
  function unfold(button) { button.setAttribute('aria-expanded', String(button.parentElement.classList.toggle('is-whole'))); }
  return {opened, press, toneOf, SHAPES, card, led, strip, title, head, section, choose, days, name, weights, points, toneFor, state, level, levelWord, judged, against, reason, watched, fold, markCut, unfold};
})();

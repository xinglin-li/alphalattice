/* The review's two pages. Review says what a published review came to and names each company to watch: a row pressed
 * opens in place with the filing's own sentence and what each reviewer holds. Sources, at its own address, says what was
 * read of every company. Both draw the Host's one value (`/api/workbench/review`); every figure is the value's own. */
const LiveVerdict = (() => {
  const pages = new Set(['books', 'evidence', 'evidence-stream']); // `books`: the old list of books; the day's picker lists them
  const S = {key: '', named: '', value: null, error: null, loading: false, again: 0, held: '', reading: null, all: false, found: 'with', query: '', sheet: null, unsure: ''};
  const say = (key, slots) => t('workbench.page.review_' + key, slots);
  const many = (n, key, slots = {}) => pluralText(n, 'workbench.page.review_' + key + '_one', 'workbench.page.review_' + key, {n: count(n), ...slots});
  const shows = () => pages.has(app.page) && !onDesk();
  const day = (iso) => String(iso || '').slice(5);
  const same = (selector) => JSON.stringify(Object.entries(selector || {}).sort());

  /* ---- which review: the one the address names, a book's newest, or the latest holding day's ---- */
  function asked() {
    const q = hashParams(), selector = JSON.parse(q.get('review_selector') || '{}'), publication = q.get('review_publication');
    return {...selector, ...(publication ? {review_publication_hash: publication} : {})};
  }
  const recorded = () => Data.history().filter((x) => x.raw?.book);
  /* A published review never changes, so one read serves both pages in one language; one that is not named by its
   * publication is read again when History records another. */
  const shut = () => { if (S.sheet) queueMicrotask(() => Window.closeInspector(false)); }; // a sheet is of the review it was opened from
  function read() {
    if (Data.workspaceStatus !== 'ready') return;
    let query;
    try { query = asked(); } catch { S.key = ''; S.value = null; S.error = Error('Invalid exact review selector'); return; }
    const language = I18N.zh ? 'zh' : 'en', named = same(query), newest = query.review_publication_hash ? '' : recorded()[0]?.raw.entry_id || '';
    const key = JSON.stringify([named, language, newest, S.again]);
    if (S.key === key) return;
    if (S.value?.publication && query.review_publication_hash === S.value.publication && S.held === language + S.again) { Object.assign(S, {key, named, error: null, loading: false, reading: null}); return; }
    if (S.named !== named && query.review_publication_hash !== S.value?.publication) { S.value = null; S.all = false; shut(); }
    const reading = S.reading = {}, again = S.again;
    Object.assign(S, {key, named, error: null, loading: true});
    const settle = (found) => { if (S.reading !== reading) return; if (found.value && found.value.publication !== S.value?.publication) shut(); Object.assign(S, {loading: false, held: language + again}, found); if (shows()) patchMain(); };
    void Data.read('/api/workbench/review?' + new URLSearchParams({...query, language})).then((value) => settle({value}))
      .catch((error) => settle(error.name === 'AbortError' ? {key: ''} : {error}));
  }
  const context = () => S.value?.selector ? {review_selector: JSON.stringify(S.value.selector), review_publication: S.value.publication || ''} : {review_selector: hashParams().get('review_selector') || '', review_publication: hashParams().get('review_publication') || ''};

  /* ---- the top row: the day, the day before and after it, and what a reader does with a review ---- */
  /* Every saved book by its own day, the newest first; one reviewed more than once is listed once for each review. */
  function days() {
    const books = new Map();
    for (const {raw: r, words} of recorded()) {
      const id = same(r.book), book = books.get(id) || {selector: r.book, name: words || '', date: r.book.portfolio_session || '', strategy: '', reviews: []};
      books.set(id, book);
      if (r.positions_session) book.date = r.positions_session;
      if (r.strategy_package_id) book.strategy = r.strategy_package_id;
      if (r.kind === 'CONTINUOUS_UPDATE') book.passed = r.final_delivery !== true;
      if (r.review_publication_hash) book.reviews.push({publication: r.review_publication_hash, at: r.recorded_at});
    }
    return [...books.values()].filter((b) => b.reviews.length || !b.passed).sort((a, b) => b.date.localeCompare(a.date));
  }
  const at = (book, review = book.reviews[0]) => JSON.stringify({review_selector: JSON.stringify(book.selector), review_publication: review?.publication || ''});
  const titleOf = (b) => b.date ? LiveToday.dayWords(b.date).join('') : b.name || t('installed result'); // a result installed without its day goes by its name
  function dayPicker(v) {
    const all = days(), here = all.find((b) => same(b.selector) === same(v?.selector)), date = v?.date || here?.date;
    if (!all.length && !date) return '';
    const several = new Set(all.map((b) => b.strategy)).size > 1;
    const choices = all.flatMap((b) => (b.reviews.length ? b.reviews : [null]).map((review, i) => ({value: at(b, review || undefined), title: titleOf(b),
      meta: [several && b.date ? b.strategy : '', review ? (i ? say('published', {date: when(review.at)}) : '') : say('none')].filter(Boolean).join(' · ')})));
    const [before, words, after] = date ? LiveToday.dayWords(date) : ['', here ? titleOf(here) : t('Choose a saved book'), ''], wide = (part) => part ? html`<span class="today-wide">${part}</span>` : '';
    const line = all.filter((b) => b.date && b.strategy === here?.strategy), i = line.indexOf(here);
    const step = (book, ic, word) => btnAttrs(icon(ic), 'verdict-day', book ? at(book) : '', 'icon-btn compact', html`aria-label="${say(word)}" data-tip="${book ? titleOf(book) : say(word)}"${book ? '' : ' disabled'}`);
    const chosen = here && at(here, here.reviews.find((r) => r.publication === v?.publication));
    return html`<span class="verdict-days">${picker('verdictDay', choices, {kind: 'text', selected: chosen, label: say('day'), face: html`${wide(before)}${words}${wide(after)}`})}${step(i < 0 ? null : line[i + 1], 'back', 'earlier')}${step(i < 0 ? null : line[i - 1], 'arrow', 'later')}</span>`;
  }
  const DESK = {again: ['evidence', 'refresh', 'evidence_reading'], hand: ['handoff', 'edit', 'handoff'], export: ['report', 'file', 'report'], runs: ['evidence', 'history', 'review_runs']};
  const tools = () => Object.entries(DESK).map(([value, [, ic, word]]) => ({ic, action: 'verdict-desk', value, word: t('workbench.page.' + word)}));
  /* The desk works on the book's current review; only its export is of the publication on screen. */
  function desk(way) {
    const [page] = DESK[way], to = context();
    if (way === 'runs') LiveReview.showRuns();
    navigate(page, {...to, review_publication: way === 'export' ? to.review_publication : '', desk: page === 'evidence' ? '1' : '', parts: way === 'export' ? '1' : ''});
  }

  const named = (name, ticker) => name && name !== ticker ? name : ticker;
  const company = (name, ticker) => html`<span class="today-company"><span>${named(name, ticker)}</span>${named(name, ticker) === ticker ? '' : html`<small>${ticker}</small>`}</span>`;
  const part = (v, reached) => v.totals.find((x) => x.reached === reached);
  const filingWords = (f) => f.filed ? say('filing', {form: f.form, date: day(f.filed)}) : f.form;

  /* A passage's filing, by the passage's handle. */
  function sourceOf(v, id) {
    for (const filings of Object.values(v.filings)) for (const filing of filings) if (filing.passages.some((p) => p.id === id)) return filing;
    return null;
  }

  /* ---- Review: one line, then a row for each company to watch, in the review's own order; pressed, a row is its own card ---- */
  const MOST = 4; // the companies shown before the rest is asked for
  const worries = (v, h) => v.risks.filter((r) => r.serious && r.tickers.includes(h.ticker));
  const objects = (s) => s.position === 'OBJECT' || s.position === 'CHALLENGE';
  /* What the reviewers hold of this company: each who objects on one line; the unsure together on one that opens theirs.
   * One who holds is not on the card, and with no objection nobody is. */
  function voices(said, h) {
    const against = said.filter(objects), unsure = said.filter((s) => s.position === 'RESERVE'), {ticker} = h, open = S.unsure === ticker;
    const line = (s, word) => html`<li><b>${say(SEATS[s.member])}</b><span>${word}</span><span class="page-line">${h.tickers.length > 1 ? html`<small>${s.on.join(', ')}</small> ` : ''}${s.line || ''}</span></li>`;
    if (!against.length) return '';
    return html`<ul class="page-seats">${against.map((s) => line(s, say('said_' + s.position.toLowerCase())))}</ul>${unsure.length ? html`<p class="page-way">${btnAttrs(say('unsure', {n: count(unsure.length)}), 'verdict-unsure', ticker, 'text-btn', html`aria-expanded="${open}"`)}</p>${open ? html`<ul class="page-seats">${unsure.map((s) => line(s, ''))}</ul>` : ''}` : ''}`;
  }
  /* What stands behind a risk: its title, unless an objection's own line is all of it; the filing's words, a passage of prose
   * before a table's; and what the reviewers hold of this company. */
  function behind(v, r, h) {
    const held = r.stances.filter((s) => h.tickers.includes(s.ticker)), voice = (s) => JSON.stringify([s.member, s.position, s.ruling, s.line]);
    // one line says what is on several of its holdings only where who said it, how it was ruled and every word are the same
    const said = held.filter((s, i) => held.findIndex((x) => voice(x) === voice(s)) === i).map((s) => ({...s, on: held.filter((x) => voice(x) === voice(s)).map((x) => x.ticker)})), quoted = r.passages.map((id) => { const f = sourceOf(v, id); return f && {text: f.passages.find((p) => p.id === id).text, form: f.form, filed: f.filed, address: f.address}; }).filter(Boolean);
    const passage = quoted.find((x) => !x.text.startsWith('Columns: ')) || quoted[0];
    return html`${r.title && !said.some((s) => objects(s) && s.line === r.title) ? html`<p class="page-why">${r.title}</p>` : ''}${passage ? Cards.quote(passage) : ''}${voices(said, h)}`;
  }
  function watched(v, h) {
    const risks = worries(v, h), open = Cards.opened() === h.ticker, key = html`data-card="${h.ticker}"`;
    const face = html`${Cards.name(h)}<span class="page-line">${open ? '' : h.line || t('workbench.page.today_disputed')}</span><span class="page-figure num">${h.share}</span>`;
    const row = btnAttrs(face, 'card', h.ticker, 'page-row is-company is-line', html`${open ? '' : key} aria-expanded="${open}"`);
    return open ? html`<li class="page-card" ${key}>${row}${risks.map((r) => behind(v, r, h))}</li>` : html`<li>${row}</li>`;
  }
  function answer(v) {
    const all = v.watch, whole = S.all || all.findIndex((h) => h.ticker === Cards.opened()) >= MOST, shown = whole ? all : all.slice(0, MOST);
    const rest = all.length - shown.length;
    return html`${Cards.first(v.says)}${shown.length ? html`<ul class="page-rows">${shown.map((h) => watched(v, h))}</ul>` : ''}${rest ? html`<p class="page-way">${btn(say('rest', {n: count(rest)}), 'verdict-all', '', 'text-btn')}</p>` : ''}`;
  }

  /* ---- Sources: three totals choose the one list below them ---- */
  const KEPT = 4; // filings a row names before it counts the rest; a narrow row shows half
  const CHOSEN = {calm: [(h) => h.kind === 'read', 'nothing_major'], partly: [(h) => h.partly, 'partly_only']}; // the parts of the companies read that a figure on Verdict leads to
  const reachOf = (v) => { const kind = hashParams().get('reach'); return ['read', 'quiet', 'missed', ...Object.keys(CHOSEN)].includes(kind) ? kind : part(v, 'missed').count ? 'missed' : 'read'; };
  const filingsOf = (v, h) => v.filings[h.entity] || [];
  const reason = (f) => say('unread_' + f.unread, {filing: filingWords(f)});
  const gap = (n) => t(n === 1 ? 'evidence.review.passage_missing' : 'evidence.review.passages_missing', {n: count(n)});
  const gapOf = (f) => f.unread || f.missing === 0 ? '' : html`<p class="verdict-note">${f.missing === null ? say('gaps_unrecorded') : gap(f.missing)}</p>`;
  /* What a company's review left out: its filings not read and its passages missing. A text read before passages were
   * counted has no count, and a review made before then has none at all (`missing` is null): the pages say it is not
   * recorded, never that nothing is missing. */
  function unrecorded(v) {
    const read = v.holdings.filter((h) => h.reached === 'read'), some = read.filter((h) => h.missing === null || h.uncounted).length;
    if (!some) return '';
    return read.every((h) => h.missing === null) ? say('gaps_unrecorded') : many(some, 'gaps_unrecorded_for');
  }
  const gapsOf = (h) => [h.unread ? many(h.unread, 'files_unread') : '', h.missing ? gap(h.missing) : '', h.uncounted ? t(h.uncounted === 1 ? 'evidence.review.filing_uncounted' : 'evidence.review.filings_uncounted', {n: count(h.uncounted)}) : ''].filter(Boolean).join(' · ');
  function readable(v) {
    const kind = reachOf(v), all = v.holdings.filter((h) => h.reached === 'read' && (!CHOSEN[kind] || CHOSEN[kind][0](h))), q = S.query.trim().toLocaleLowerCase();
    const found = all.filter((h) => h.findings).sort((a, b) => b.findings - a.findings || b.weight - a.weight), without = all.filter((h) => !h.findings);
    const rows = (kind === 'partly' ? all : S.found === 'without' ? without : found).filter((h) => !q || `${h.ticker} ${h.name}`.toLocaleLowerCase().includes(q));
    return {kind, all, found, without, rows};
  }
  const listed = (v) => { const kind = reachOf(v); return kind === 'read' || CHOSEN[kind] ? readable(v).rows : v.holdings.filter((h) => h.reached === kind); };
  function readRows(v) {
    const rows = readable(v).rows, rest = (n, cls) => n > 0 ? html`<small class="${cls} num">+${count(n)}</small>` : '';
    const files = (h) => { const read = filingsOf(v, h).filter((f) => !f.unread); return html`${read.slice(0, KEPT).map((f) => html`<span class="verdict-file">${f.form} <small class="num">${day(f.filed)}</small></span>`)}${rest(read.length - KEPT, 'is-wide')}${rest(read.length - KEPT / 2, 'is-narrow')}${gapsOf(h) ? html`<small class="verdict-gap">${gapsOf(h)}</small>` : ''}`; };
    return rows.length ? html`<div class="verdict-cols" aria-hidden="true"><span>${say('company')}</span><span>${say('filings')}</span><span>${S.found === 'without' ? '' : say('findings')}</span><span>${say('weight')}</span></div><ul class="today-rows">${rows.map((h) => html`<li>${btnAttrs(html`${company(h.name, h.ticker)}<span class="verdict-what">${files(h)}</span><span class="verdict-count num">${h.findings ? html`${count(h.findings)}<span class="is-narrow"> ${pluralText(h.findings, 'workbench.page.review_found_one', 'workbench.page.review_found')}</span>` : ''}</span><span class="verdict-share num">${h.share}</span>`, 'verdict-holding', h.ticker, 'verdict-row')}</li>`)}</ul>` : html`<p class="verdict-note">${say(S.query ? 'not_found' : 'no_company')}</p>`;
  }
  function sources(v) {
    const kind = reachOf(v), total = (reached) => { const x = part(v, reached); return html`<button type="button" role="tab" class="verdict-total" data-action="verdict-reach" data-value="${reached}" aria-selected="${reached === (CHOSEN[kind] ? 'read' : kind)}"><span>${say(reached)} <b class="num">${count(x.count)}</b></span><small class="num">${x.share}</small></button>`; };
    const totals = html`<div class="verdict-totals" role="tablist" aria-label="${say('reach')}">${['read', 'quiet', 'missed'].map(total)}</div>`;
    if (kind === 'missed' || kind === 'quiet') {
      const rows = listed(v), head = html`<div class="verdict-cols" aria-hidden="true"><span>${say('company')}</span><span>${kind === 'missed' ? say('reason') : ''}</span><span>${say('weight')}</span></div>`;
      const why = (h) => { const unread = filingsOf(v, h).filter((f) => f.unread); return unread.length ? unread.map(reason).join(I18N.zh ? '；' : '; ') : say('no_record'); };
      const row = (h) => { const words = html`${company(h.name, h.ticker)}<span class="verdict-what">${kind === 'missed' ? why(h) : ''}</span><span class="verdict-share num">${h.share}</span>`; return html`<li>${kind === 'missed' ? btnAttrs(words, 'verdict-holding', h.ticker, 'verdict-row') : html`<div class="verdict-row is-still">${words}</div>`}</li>`; };
      const note = kind === 'quiet' && rows.length ? say('quiet_note') : rows.length ? '' : kind === 'quiet' ? say('no_company') : v.partly.count ? many(v.partly.count, 'partly_said', {share: v.partly.share}) : say('all_read');
      return html`${totals}<section class="verdict-list is-${kind}" aria-label="${say(kind)}">${note ? html`<p class="verdict-note">${note}</p>` : ''}${rows.length ? html`${head}<ul class="today-rows">${rows.map(row)}</ul>` : ''}</section>`;
    }
    const {all, found, without} = readable(v), chip = CHOSEN[kind] ? btnAttrs(html`${say(CHOSEN[kind][1])} <span class="num">${count(all.length)}</span>${icon('close')}`, 'verdict-reach', 'read', 'button compact', html`aria-label="${say('show_all')}"`) : '';
    const search = html`<label class="search-field today-search">${icon('search')}<span class="sr-only">${say('find')}</span><input id="verdictSearch" class="search-input" type="search" value="${S.query}" placeholder="${say('find')}" autocomplete="off"></label>`;
    const choice = (value, rows) => segBtn(`${say(value)} ${count(rows.length)}`, 'verdict-found', value, S.found === value);
    return html`${totals}<section class="verdict-list is-read" aria-label="${say('read')}"><header class="today-head">${chip}${search}${kind === 'partly' ? '' : html`<div class="ui-segments today-sort" role="group" aria-label="${say('findings')}">${choice('with', found)}${choice('without', without)}</div>`}</header>${unrecorded(v) ? html`<p class="verdict-note">${unrecorded(v)}</p>` : ''}<div id="verdictMatches">${readRows(v)}</div></section>`;
  }

  /* ---- Sources' sheet: one company's filings, stepping through the list it was opened from ---- */
  const original = (f) => f.address ? html`<a class="text-btn" href="${f.address}" target="_blank" rel="noopener noreferrer">${say('open')}${icon('arrow')}</a>` : '';
  const SEATS = {ALPHA: 'seat_alpha', RISK: 'seat_risk', CRO: 'seat_cro', PM: 'seat_pm'};
  function holdingBody(v, h) {
    const filings = filingsOf(v, h);
    if (!filings.length) return html`<p>${h.reached === 'quiet' ? html`${say('kind_quiet', {n: count(v.window)})}${I18N.zh ? '。' : '. '}${say('quiet_note')}` : say('no_record')}</p>`;
    return html`${filings.map((f) => html`<h3>${filingWords(f)}</h3>${gapOf(f)}${f.unread ? html`<p>${reason(f)}</p>` : f.passages.length ? f.passages.map((p) => Cards.fold(p.text)) : html`<p>${say('read_nothing')}</p>`}${original(f)}`)}`;
  }
  function subject(v, id) {
    const h = v.holdings.find((x) => x.ticker === id);
    return h && {title: named(h.name, h.ticker) === h.ticker ? h.ticker : `${h.name} ${h.ticker}`, kind: `${say('weight')} ${h.share}`, body: holdingBody(v, h), ids: listed(v).map((x) => x.ticker)};
  }
  function sheet(id) {
    const v = S.value, shown = v?.status === 'REVIEW' && subject(v, id);
    if (!shown) return;
    const i = shown.ids.indexOf(id), step = (to, cls, word) => btnAttrs(icon('chevron'), 'verdict-step', to, `icon-btn compact ${cls}`, html`aria-label="${say(word)}" data-tip="${say(word)}"${shown.ids[i + Number(to)] ? '' : ' disabled'}`);
    const steps = i < 0 ? '' : html`<span class="object-step">${step('-1', 'step-up', 'previous')}${step('1', '', 'following')}</span>`;
    const head = () => { const x = S.value && subject(S.value, id) || shown; return {title: x.title, kind: x.kind, tools: steps}; };
    Window.openInspector({mode: 'detail', ...head(), readHeader: head, body: html`<section class="inspector-section verdict-sheet">${shown.body}</section>`, by: ['verdict-holding', id], onClose: () => { S.sheet = null; }});
    S.sheet = {id, ids: shown.ids, locale: I18N.locale};
    const row = i < 0 ? null : [...document.querySelectorAll('#main .verdict-row')].find((x) => x.dataset.value === id);
    row?.scrollIntoView({block: 'nearest'});
    Cards.markCut();
  }
  function step(by) {
    const x = S.sheet, next = x && x.ids[x.ids.indexOf(x.id) + Number(by)];
    if (next) sheet(next);
    return Boolean(next);
  }
  /* The arrows walk the list behind an open sheet, as its two buttons do. */
  function keys(e) {
    const by = {ArrowDown: 1, ArrowUp: -1}[e.key];
    if (!by || !shows() || !S.sheet || e.altKey || e.ctrlKey || e.metaKey || e.target.closest?.('input, textarea, [role=dialog], [data-relief]')) return false;
    return step(by);
  }

  /* ---- the pages ---- */
  function none(v) {
    if (!v.selector && !days().length) return emptyState(t('No saved book yet'), link(t('New experiment'), 'lab', 'button primary'), 'page-empty');
    return html`<section class="verdict-none"><strong>${say('none')}</strong><p>${say('none_said')}</p>${btnAttrs(say('start'), 'verdict-desk', 'again', 'button primary')}</section>`;
  }
  function page() {
    if (app.page === 'books') { app.page = 'evidence'; replaceHash({page: 'evidence', ...OFF_DESK}); }
    read();
    const v = S.value, shown = v?.status === 'REVIEW', sourced = app.page === 'evidence-stream', word = t(dockWord(app.page)), busy = S.loading ? ' aria-busy="true"' : '';
    if (S.sheet && S.sheet.locale !== I18N.locale && !S.loading) queueMicrotask(() => { if (S.sheet) sheet(S.sheet.id); }); // its words follow the page's language
    if (!sourced) {
      const body = S.error ? notRead(say('not_read'), S.error, '', btn(t('Try again'), 'verdict-again')) : shown ? answer(v) : v ? Cards.first(say('none')) : html`<p class="sr-only" role="status">${say('reading')}</p>`;
      return html`${objectHead(word, '', '', '', [], {day: v?.date || ''})}<div class="page-column${v || S.error ? '' : ' is-reading'}"${busy}><section class="page-body">${body}</section></div>`;
    }
    const body = S.error ? notRead(say('not_read'), S.error, '', btn(t('Try again'), 'verdict-again')) : shown ? sources(v) : v ? none(v) : html`<div class="is-reading" role="status"><p class="verdict-note">${say('reading')}</p>${skeleton('head')}${skeleton('rows', 9)}</div>`;
    return html`${objectHead(word, '', shown && v.entry_passed ? html`<span class="verdict-past">${say('past')}</span>` : '', dayPicker(v), tools())}<div class="verdict-page"${busy}>${body}</div>`;
  }
  function search(value) {
    S.query = value;
    const place = document.getElementById('verdictMatches');
    if (place && S.value?.status === 'REVIEW') place.innerHTML = markupOf(readRows(S.value));
  }
  const facts = () => S.value?.status === 'REVIEW' ? [{title: t('The review'), body: proof()}] : [];
  const proof = () => kv([[t('Book'), html`<span class="mono">${S.value?.selector?.update_task_id || S.value?.selector?.experiment_task_id || ''}</span>`], [t('Holdings date'), S.value?.date || ''], [t('Review publication'), html`<span class="mono">${S.value?.publication || ''}</span>`], [t('Evidence as-of'), S.value?.times?.as_of || ''], [t('Evidence expiry'), S.value?.times?.expires || '']]);
  return {pages, shows, page, desk, sheet, step, keys, search, facts, proof, routeContext: () => ({...context(), reach: ''}),
    choose: (value) => navigate(app.page, {...JSON.parse(value), reach: ''}),
    whole: () => { S.all = true; patchMain(); }, unsure: (ticker) => { S.unsure = S.unsure === ticker ? '' : ticker; patchMain(); }, find: (kind) => { S.found = kind; patchMain(); },
    reach: (kind) => { S.query = ''; S.found = 'with'; replaceHash({reach: kind}); patchMain(); },
    again: () => { S.again++; patchMain(); },
    shown: () => S.value?.selector || null,
    context: () => ({selector: S.value?.selector || null, review_publication_hash: S.value?.publication || null, pinned: Boolean(hashParams().get('review_publication'))})};
})();

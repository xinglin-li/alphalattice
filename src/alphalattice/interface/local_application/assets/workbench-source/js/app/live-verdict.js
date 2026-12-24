/* The review's two pages (the approved picture of 2026-12-22): Verdict says what a published review came
 * to, what limits it and each risk; Sources says what it read of every company. Both draw the Host's one
 * value (`/api/workbench/review`): every figure is the value's own; the pages order, draw and word them. The
 * working desk behind them (LiveReview) prepares, answers and exports, and is reached from their menu. */
const LiveVerdict = (() => {
  const pages = new Set(['books', 'evidence', 'evidence-stream']); // `books`: the old list of books; the day's picker lists them
  const S = {key: '', named: '', value: null, error: null, loading: false, again: 0, held: '', reading: null, risks: 'watch', found: 'with', query: '', sheet: null};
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
    if (S.named !== named && query.review_publication_hash !== S.value?.publication) { S.value = null; shut(); }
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

  /* ---- Verdict: the word beside what limits it, how much was read, the risks ---- */
  const named = (name, ticker) => name && name !== ticker ? name : ticker;
  const company = (name, ticker) => html`<span class="today-company"><span>${named(name, ticker)}</span>${named(name, ticker) === ticker ? '' : html`<small>${ticker}</small>`}</span>`;
  const whose = (r) => r.tickers.length > 1 ? html`<span class="today-company"><span>${r.tickers.map((ticker, i) => named(r.names[i], ticker)).join(I18N.zh ? '、' : ', ')}</span></span>` : company(r.names[0], r.tickers[0]);
  const part = (v, by, kind) => v[by === 'kind' ? 'groups' : 'totals'].find((x) => x[by] === kind);
  const serious = (v) => v.risks.filter((r) => r.serious);
  const standing = (v) => serious(v).filter((r) => r.share); // a risk of a holding that left the book is listed after them
  const risksOf = (v, minor) => minor ? v.risks.filter((r) => !r.serious) : [...standing(v), ...serious(v).filter((r) => !r.share)];
  const seated = (v) => v.risks.some((r) => r.stances.length);
  const minorShown = (v) => S.risks === 'minor' && v.risks.some((r) => !r.serious);
  const share = (r) => r.share || say('exited');
  /* A passage's filing, by the passage's handle. */
  function sourceOf(v, id) {
    for (const filings of Object.values(v.filings)) for (const filing of filings) if (filing.passages.some((p) => p.id === id)) return filing;
    return null;
  }
  const filingWords = (f) => f.filed ? say('filing', {form: f.form, date: day(f.filed)}) : f.form;
  function answer(v) {
    const top = standing(v)[0];
    const limit = (x, word, kind) => x.count ? link(html`${many(x.count, word)} · <span class="num">${x.share}</span>${icon('chevron')}`, 'evidence-stream', 'verdict-limit', {...context(), reach: kind}) : '';
    const lead = top ? btnAttrs(html`<span class="verdict-lead-name"><i class="today-gem" aria-hidden="true"></i><span>${say('first')}</span><span class="verdict-lead-of"><b>${named(top.names[0], top.tickers[0])}</b>${named(top.names[0], top.tickers[0]) === top.tickers[0] ? '' : html`<small>${top.tickers[0]}</small>`}<small class="num">${top.share}</small></span>${icon('chevron')}</span><span class="verdict-lead-title">${top.title}</span>`, 'verdict-risk', top.id, 'verdict-lead') : html`<p class="today-calm">${icon('checkcircle')}<span>${say('calm')}</span></p>`;
    return html`<section class="verdict-answer"><div class="verdict-said">${btnAttrs(v.verdict.words, 'verdict-told', '', `verdict-word is-${v.verdict.tone}`)}<div class="verdict-limits">${limit(part(v, 'reached', 'missed'), 'unread', 'missed')}${limit(v.partly, 'partly', 'partly')}</div></div>${lead}</section>`;
  }
  const kindWord = (v, kind) => kind === 'quiet' ? say('kind_quiet', {n: count(v.window)}) : say('kind_' + kind);
  function reach(v) {
    const groups = v.groups.filter((g) => g.count), tallest = Math.max(...v.holdings.map((h) => h.weight));
    const bar = (h) => html`<i class="reach-bar" data-action="verdict-holding" data-value="${h.ticker}" data-tip="${named(h.name, h.ticker) === h.ticker ? '' : h.name + ' '}${h.ticker} · ${h.share}" style="height:${(100 * h.weight / tallest).toFixed(2)}%"></i>`;
    const bars = groups.map((g) => html`<div class="reach-part is-${g.kind}" style="--reach-count:${g.count}">${v.holdings.filter((h) => h.kind === g.kind).map(bar)}</div>`);
    const words = (g) => html`<span>${kindWord(v, g.kind)} <b class="num">${count(g.count)}</b></span><small class="num">${g.share}</small>`;
    const key = (g) => g.kind === 'watch' ? btnAttrs(words(g), 'verdict-watch', '', 'reach-key is-watch') : link(words(g), 'evidence-stream', `reach-key is-${g.kind}`, {...context(), reach: g.kind === 'read' ? 'calm' : g.kind});
    const columns = groups.map((g, i) => i && i === groups.length - 1 ? `minmax(0,${g.count}fr)` : `minmax(max-content,${g.count}fr)`).join(' ');
    return html`<section class="verdict-reach" aria-label="${say('reach')}"><header class="today-head"><h2>${say('reach')}</h2><span class="verdict-note">${say('only_sec')}</span></header><div class="reach" role="group" tabindex="0" data-relief aria-label="${say('chart')}">${bars}</div><div class="reach-keys" style="grid-template-columns:${columns}">${groups.map(key)}</div></section>`;
  }
  const votes = (r) => [r.against ? html`<em>${say('against', {n: count(r.against)})}</em>` : '', r.reserved ? say('reserved', {n: count(r.reserved)}) : ''].filter(Boolean).map((x, i) => html`${i ? ' · ' : ''}${x}`);
  function riskRow(v, r, floor) {
    const filing = r.passages.length ? sourceOf(v, r.passages[0]) : null;
    return html`<li>${btnAttrs(html`${whose(r)}<span class="verdict-what">${r.title}</span><span class="verdict-from">${filing ? html`${filing.form} · <span class="num">${day(filing.filed)}</span>` : r.stances.length ? say('committee') : ''}</span>${floor ? html`<span class="verdict-votes">${votes(r)}</span>` : ''}<span class="verdict-share num${r.share ? '' : ' is-gone'}">${r.against ? html`<em>${say('against', {n: count(r.against)})}</em>` : ''}${share(r)}</span>`, 'verdict-risk', r.id, 'verdict-row')}</li>`;
  }
  function risks(v) {
    const minor = minorShown(v), shown = risksOf(v, minor), stood = shown.filter((r) => r.share || minor), left = minor ? [] : shown.filter((r) => !r.share), floor = seated(v);
    const head = html`<div class="verdict-cols" aria-hidden="true"><span>${say('company')}</span><span>${say('worry')}</span><span>${say('source')}</span>${floor ? html`<span>${say('committee')}</span>` : ''}<span>${say('weight')}</span></div>`;
    const list = (rows) => html`<ul class="today-rows">${rows.map((r) => riskRow(v, r, floor))}</ul>`;
    const choice = (value, word, n) => segBtn(`${say(word)} ${count(n)}`, 'verdict-list', value, value === (minor ? 'minor' : 'watch'));
    return html`<section class="verdict-list${floor ? ' has-floor' : ''}" id="verdictRisks" aria-label="${say('risks')}"><header class="today-head"><h2>${say('risks')}</h2><div class="ui-segments today-sort" role="group" aria-label="${say('risks')}">${choice('watch', 'kind_watch', standing(v).length)}${choice('minor', 'minor', v.risks.filter((r) => !r.serious).length)}</div></header>${shown.length ? head : html`<p class="verdict-note">${say('calm')}</p>`}${list(stood)}${left.length ? html`<h3 class="verdict-left">${say('exited')} <span class="num">${count(left.length)}</span></h3>${list(left)}` : ''}</section>`;
  }

  /* ---- Sources: three totals choose the one list below them ---- */
  const KEPT = 4; // filings a row names before it counts the rest; a narrow row shows half
  const CHOSEN = {calm: [(h) => h.kind === 'read', 'nothing_major'], partly: [(h) => h.partly, 'partly_only']}; // the parts of the companies read that a figure on Verdict leads to
  const reachOf = (v) => { const kind = hashParams().get('reach'); return ['read', 'quiet', 'missed', ...Object.keys(CHOSEN)].includes(kind) ? kind : part(v, 'reached', 'missed').count ? 'missed' : 'read'; };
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
    const kind = reachOf(v), total = (reached) => { const x = part(v, 'reached', reached); return html`<button type="button" role="tab" class="verdict-total" data-action="verdict-reach" data-value="${reached}" aria-selected="${reached === (CHOSEN[kind] ? 'read' : kind)}"><span>${say(reached)} <b class="num">${count(x.count)}</b></span><small class="num">${x.share}</small></button>`; };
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

  /* ---- the sheet: one risk, one company or the verdict itself, stepping through the list it was opened from ---- */
  const quote = (text) => html`<div class="verdict-quote"><blockquote>${text}</blockquote>${btnAttrs(html`<span class="when-cut">${say('unfold')}</span><span class="when-whole">${say('fold')}</span>${icon('chevron')}`, 'verdict-unfold', '', 'text-btn compact', 'aria-expanded="false"')}</div>`;
  const original = (f) => f.address ? html`<a class="text-btn" href="${f.address}" target="_blank" rel="noopener noreferrer">${say('open')}${icon('arrow')}</a>` : '';
  const SEATS = {ALPHA: 'seat_alpha', RISK: 'seat_risk', CRO: 'seat_cro', PM: 'seat_pm'}, POSITIONS = {OBJECT: ['object', 'loss'], CHALLENGE: ['challenge', 'loss'], RESERVE: ['reserve', ''], SUPPORT: ['support', 'gain']};
  function basisWords(r) {
    if (r.basis === 'LIMITED') return say(r.structure === 'SINGLE_SOURCE' ? 'basis_single' : 'basis_limited');
    return {SUPPORTED: say('basis_supported'), CONTESTED: say('basis_contested')}[r.basis] || '';
  }
  function riskBody(v, r) {
    const told = (word, text) => text ? html`<h3>${say(word)}</h3><p>${text}</p>` : '', basis = basisWords(r);
    const seats = r.stances.length ? html`<h3>${say('committee_said')}</h3><dl class="verdict-seats">${r.stances.map((s) => html`<dt>${say(SEATS[s.member])}</dt><dd class="${POSITIONS[s.position][1]}">${say(POSITIONS[s.position][0])}</dd><dd>${s.line || say('silent')}</dd>`)}</dl>${record(v)}` : '';
    const filings = [...new Set(r.passages.map((id) => sourceOf(v, id)).filter(Boolean))];
    return html`${r.title ? html`<p class="verdict-title">${r.title}</p>` : ''}${basis ? html`<p class="verdict-note">${basis}</p>` : ''}${told('why', r.why)}${told('next', r.next)}${seats}${filings.map((f) => html`<h3>${say('source')} · ${filingWords(f)}</h3>${gapOf(f)}${f.passages.filter((p) => r.passages.includes(p.id)).map((p) => quote(p.text))}${original(f)}`)}`;
  }
  function holdingBody(v, h) {
    const filings = filingsOf(v, h);
    if (!filings.length) return html`<p>${h.reached === 'quiet' ? html`${kindWord(v, 'quiet')}${I18N.zh ? '。' : '. '}${say('quiet_note')}` : say('no_record')}</p>`;
    return html`${filings.map((f) => html`<h3>${filingWords(f)}</h3>${gapOf(f)}${f.unread ? html`<p>${reason(f)}</p>` : f.passages.length ? f.passages.map((p) => quote(p.text)) : html`<p>${say('read_nothing')}</p>`}${original(f)}`)}`;
  }
  const record = (v) => v.committee ? link(say('committee_record'), 'team-committee', 'text-btn', {team: v.committee.native_session_id, committee: v.committee.update_task_id}) : '';
  function toldBody(v) {
    const missed = part(v, 'reached', 'missed'), quiet = part(v, 'reached', 'quiet');
    const unreached = [missed.count ? many(missed.count, 'missed_said', {share: missed.share}) : '', v.partly.count ? many(v.partly.count, 'partly_said', {share: v.partly.share}) : '', quiet.count ? many(quiet.count, 'quiet_said', {share: quiet.share, days: count(v.window)}) : ''].filter(Boolean);
    if (unrecorded(v)) unreached.push(unrecorded(v));
    const times = [[say('entry'), html`<span class="num">${v.date}</span>${v.entry_passed ? ' · ' + say('passed') : ''}`], [say('as_of'), when(v.times.as_of)], [say('expires'), html`${when(v.times.expires)}${v.expired ? ' · ' + say('passed') : ''}`]];
    return html`<p class="verdict-title">${v.verdict.words}</p><p class="verdict-note">${say('published', {date: when(v.times.published)})}</p>${v.committee?.open ? html`<p>${t('workbench.page.today_committee_open')}</p>` : ''}${record(v)}<h3>${say('reviewer_said')}</h3><p>${v.said}</p>${unreached.length ? html`<h3>${say('unreached')}</h3>${unreached.map((x) => html`<p>${x}</p>`)}` : ''}<h3>${say('times')}</h3><dl class="verdict-times">${times.map(([word, at]) => html`<dt>${word}</dt><dd>${at}</dd>`)}</dl>`;
  }
  function subject(v, kind, id) {
    if (kind === 'told') return {title: say('verdict'), kind: LiveToday.dayWords(v.date).join(''), body: toldBody(v), ids: []};
    if (kind === 'risk') {
      const r = v.risks.find((x) => x.id === id);
      return r && {title: r.tickers.map((ticker, i) => named(r.names[i], ticker) === ticker ? ticker : `${r.names[i]} ${ticker}`).join(I18N.zh ? '、' : ', '), kind: `${say('weight')} ${share(r)}`, body: riskBody(v, r), ids: risksOf(v, minorShown(v)).map((x) => x.id)};
    }
    const h = v.holdings.find((x) => x.ticker === id);
    return h && {title: named(h.name, h.ticker) === h.ticker ? h.ticker : `${h.name} ${h.ticker}`, kind: `${say('weight')} ${h.share}`, body: holdingBody(v, h), ids: app.page === 'evidence-stream' ? listed(v).map((x) => x.ticker) : []};
  }
  /* A bar of a holding with a serious risk opens that risk; any other company opens its filings. */
  function holding(ticker) {
    const risk = app.page === 'evidence' && S.value.risks.find((r) => r.serious && r.tickers.includes(ticker));
    return risk ? sheet('risk', risk.id) : sheet('holding', ticker);
  }
  function sheet(kind, id = '') {
    const v = S.value, shown = v?.status === 'REVIEW' && subject(v, kind, id);
    if (!shown) return;
    const i = shown.ids.indexOf(id), step = (to, cls, word) => btnAttrs(icon('chevron'), 'verdict-step', to, `icon-btn compact ${cls}`, html`aria-label="${say(word)}" data-tip="${say(word)}"${shown.ids[i + Number(to)] ? '' : ' disabled'}`);
    const steps = i < 0 ? '' : html`<span class="object-step">${step('-1', 'step-up', 'previous')}${step('1', '', 'following')}</span>`;
    const head = () => { const x = S.value && subject(S.value, kind, id) || shown; return {title: x.title, kind: x.kind, tools: steps}; };
    Window.openInspector({mode: 'detail', ...head(), readHeader: head, body: html`<section class="inspector-section verdict-sheet">${shown.body}</section>`, by: {told: ['verdict-told', id], risk: ['verdict-risk', id], holding: ['verdict-holding', id]}[kind], onClose: () => { S.sheet = null; }});
    S.sheet = {kind, id, ids: shown.ids, locale: I18N.locale};
    const row = i < 0 ? null : [...document.querySelectorAll('#main .verdict-row')].find((x) => x.dataset.value === id);
    row?.scrollIntoView({block: 'nearest'});
    for (const text of document.querySelectorAll('.verdict-quote > blockquote')) text.parentElement.toggleAttribute('data-cut', text.scrollHeight > text.clientHeight + 1); // only a passage the sheet cuts is unfolded
  }
  function step(by) {
    const x = S.sheet, next = x && x.ids[x.ids.indexOf(x.id) + Number(by)];
    if (next) sheet(x.kind, next);
    return Boolean(next);
  }
  function unfold(button) {
    const whole = button.parentElement.classList.toggle('is-whole');
    button.setAttribute('aria-expanded', String(whole));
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
    const v = S.value, shown = v?.status === 'REVIEW', sourced = app.page === 'evidence-stream';
    if (S.sheet && S.sheet.locale !== I18N.locale && !S.loading) queueMicrotask(() => { if (S.sheet) sheet(S.sheet.kind, S.sheet.id); }); // its words follow the page's language
    const body = S.error ? notRead(say('not_read'), S.error, '', btn(t('Try again'), 'verdict-again')) : shown ? sourced ? sources(v) : html`${answer(v)}${reach(v)}${risks(v)}` : v ? none(v) : html`<div class="is-reading" role="status"><p class="verdict-note">${say('reading')}</p>${skeleton('head')}${skeleton('rows', 9)}</div>`;
    return html`${objectHead(t(dockWord(app.page)), '', shown && v.entry_passed ? html`<span class="verdict-past">${say('past')}</span>` : '', dayPicker(v), tools())}<div class="verdict-page"${S.loading ? ' aria-busy="true"' : ''}>${body}</div>`;
  }
  function watch() {
    S.risks = 'watch';
    patchMain();
    document.getElementById('verdictRisks')?.scrollIntoView({block: 'start'});
  }
  function search(value) {
    S.query = value;
    const place = document.getElementById('verdictMatches');
    if (place && S.value?.status === 'REVIEW') place.innerHTML = markupOf(readRows(S.value));
  }
  const facts = () => S.value?.status === 'REVIEW' ? [{title: t('The review'), body: proof()}] : [];
  const proof = () => kv([[t('Book'), html`<span class="mono">${S.value?.selector?.update_task_id || S.value?.selector?.experiment_task_id || ''}</span>`], [t('Holdings date'), S.value?.date || ''], [t('Review publication'), html`<span class="mono">${S.value?.publication || ''}</span>`], [t('Evidence as-of'), S.value?.times?.as_of || ''], [t('Evidence expiry'), S.value?.times?.expires || '']]);
  return {pages, shows, page, desk, sheet, holding, step, unfold, keys, watch, search, facts, proof, routeContext: () => ({...context(), reach: ''}),
    choose: (value) => navigate(app.page, {...JSON.parse(value), reach: ''}),
    show: (list) => { S.risks = list; patchMain(); }, find: (kind) => { S.found = kind; patchMain(); },
    reach: (kind) => { S.query = ''; S.found = 'with'; replaceHash({reach: kind}); patchMain(); },
    again: () => { S.again++; patchMain(); },
    shown: () => S.value?.selector || null,
    context: () => ({selector: S.value?.selector || null, review_publication_hash: S.value?.publication || null, pinned: Boolean(hashParams().get('review_publication'))})};
})();

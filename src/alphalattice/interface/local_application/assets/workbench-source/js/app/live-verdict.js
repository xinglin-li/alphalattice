/* Risk notices: which of the companies held need care. How the book stands in five figures; a picture of what the risks are
 * about by weight, those to watch in the one colour, each kind pressed for its companies; and the companies, each opened in the panel:
 * at the left who read it and what was said, in order, at the right the risk with the filing's own words. It draws the Host's
 * one value (`/api/workbench/review`); every figure is the value's own. */
const LiveVerdict = (() => {
  const pages = new Set(['books', 'evidence', 'evidence-stream']); // `books`: the old list of books; the day's picker lists them
  const S = {key: '', named: '', value: null, error: null, loading: false, again: 0, held: '', reading: null};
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
  /* A published review never changes, so one read serves the page in one language; one that is not named by its
   * publication is read again when History records another. */
  function read() {
    if (Data.workspaceStatus !== 'ready') return;
    let query;
    try { query = asked(); } catch { S.key = ''; S.value = null; S.error = Error('Invalid exact review selector'); return; }
    const language = I18N.zh ? 'zh' : 'en', named = same(query), newest = query.review_publication_hash ? '' : recorded()[0]?.raw.entry_id || '';
    const key = JSON.stringify([named, language, newest, S.again]);
    if (S.key === key) return;
    if (S.value?.publication && query.review_publication_hash === S.value.publication && S.held === language + S.again) { Object.assign(S, {key, named, error: null, loading: false, reading: null}); return; }
    if (S.named !== named && query.review_publication_hash !== S.value?.publication) S.value = null;
    const reading = S.reading = {}, again = S.again;
    Object.assign(S, {key, named, error: null, loading: true});
    const settle = (found) => { if (S.reading !== reading) return; Object.assign(S, {loading: false, held: language + again}, found); if (shows()) patchMain(); };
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
    const choices = all.flatMap((b) => (b.reviews.length ? b.reviews : [null]).map((review, i) => ({value: at(b, review || undefined), title: titleOf(b), again: i > 0,
      meta: [several && b.date ? b.strategy : '', review ? (i ? say('published', {date: when(review.at)}) : '') : say('none')].filter(Boolean).join(' · ')})));
    const chosen = here ? at(here, here.reviews.find((r) => r.publication === v?.publication)) : '';
    return Board.days('verdictDay', 'verdict-day', choices, chosen, date || (here ? titleOf(here) : t('Choose a saved book')));
  }
  const DESK = {again: ['evidence', 'refresh', 'evidence_reading'], hand: ['handoff', 'edit', 'handoff'], export: ['report', 'file', 'report'], runs: ['evidence', 'history', 'review_runs']};
  const tools = () => Object.entries(DESK).map(([value, [, ic, word]]) => ({ic, action: 'verdict-desk', value, word: t('workbench.page.' + word)}));
  /* The desk works on the book's current review; only its export is of the publication on screen. */
  function desk(way) {
    const [page] = DESK[way], to = context();
    if (way === 'runs') LiveReview.showRuns();
    navigate(page, {...to, review_publication: way === 'export' ? to.review_publication : '', desk: page === 'evidence' ? '1' : '', parts: way === 'export' ? '1' : ''});
  }

  /* ---- what it says ---- */
  const LEVELS = ['watch', 'minor', 'calm', 'quiet', 'missed']; // how a holding stands, the gravest first
  const topicWord = (topic) => topic ? say('topic_' + topic.toLowerCase()) : say('topic_none');
  const known = (h) => h.name && h.name !== h.ticker ? h.name : h.ticker;
  const filingsOf = (v, h) => v.filings[h.entity] || [];
  const filingWords = (f) => f.filed ? say('filing', {form: f.form, date: day(f.filed)}) : f.form;
  const watched = (v, h) => v.companies.find((x) => x.tickers.includes(h.ticker)), against = (v, h) => Board.against(watched(v, h), h.ticker);
  const source = (v, h) => { const x = watched(v, h) || filingsOf(v, h).find((f) => !f.unread && f.passages.length); return x?.form ? `${x.form}${x.filed ? ' ' + day(x.filed) : ''}` : ''; };
  const unread = (v, h) => filingsOf(v, h).filter((f) => f.unread).map((f) => say('unread_' + f.unread, {filing: filingWords(f)}));
  const withRisk = (h) => h.level === 'watch' || h.level === 'minor';
  /* One line on a holding: its risk, what else was found, or why nothing could be. */
  const lineOf = (v, h) => watched(v, h)?.line || h.found.find((f) => !f.eases)?.words || h.found[0]?.words || (h.level === 'missed' ? unread(v, h).join(I18N.zh ? '；' : '; ') || say('no_record') : '');

  /* How far the verdict goes: when it was given, how much of the book it read in full and in part, and that the entry it was made for has passed. */
  function extent(v) {
    const part = ({count: n, share}) => ({n: count(n), share});
    return html`<span>${v.times?.published ? `${say('reviewed', {date: when(v.times.published)})} \u00b7 ` : ''}${say('in_full', part(v.whole))}</span>${v.partly.count ? link(say('in_part', part(v.partly)), 'evidence', '', {...context(), reach: 'partly'}) : ''}${v.entry_passed ? html`<span class="page-chip">${say('past')}</span>` : ''}`;
  }
  function figures(v) {
    const cell = ({level, count: n, share}) => ({name: Board.levelWord(level), value: n ? link(count(n), 'evidence', '', {...context(), reach: level}) : count(0), note: n ? say('of_book', {share}) : ''});
    return Board.strip(v.levels.map(cell), say('stands'));
  }

  /* ---- the picture: what the risks are about ---- */
  const inOrder = (v, topic) => ['watch', 'minor'].flatMap((level) => v.holdings.filter((h) => h.level === level && h.topic === topic));
  const OTHER = 'none', keyOf = (topic) => topic || OTHER, topicAsked = () => hashParams().get('topic') || '';
  /* A row a kind, as long as what its companies weigh: those to watch in amber, the minor after them. A press shows them. */
  function picture(v) {
    if (!v.topics.length) return '';
    const asked = topicAsked(), weigh = (held, level) => held.reduce((all, h) => all + (h.level === level ? h.weight : 0), 0);
    const row = (x) => { const held = inOrder(v, x.topic); return {key: keyOf(x.topic), name: topicWord(x.topic), part: weigh(held, 'watch'), beside: weigh(held, 'minor'), said: x.share, besides: say('companies', {n: count(x.count)}), on: keyOf(x.topic) === asked, tip: held.map((h) => `${known(h)} ${h.share}`).join(' \u00b7 ')}; };
    return Board.card('topics', {ic: 'bars', name: say('by_topic')}, html`<p class="card-led"><span>${say('by_topic_note')}</span></p>${Chart.rows({label: say('by_topic'), names: [Board.levelWord('watch'), Board.levelWord('minor')], stack: true, kind: 'watch', act: 'verdict-topic', rows: v.topics.map(row)})}`);
  }

  /* ---- the companies ---- */
  const SHOWS = {all: () => true, read: (h) => h.reached === 'read', partly: (h) => h.partly, ...Object.fromEntries(LEVELS.map((level) => [level, (h) => h.level === level]))};
  const CHOICES = ['watch', 'minor', 'all'];
  function kindOf(v) {
    const asked = hashParams().get('reach');
    return SHOWS[asked] ? asked : v.companies.length ? 'watch' : 'all';
  }
  /* The whole table, or while the review is read its columns alone. */
  function table(v) {
    const kind = v ? kindOf(v) : 'watch', topic = topicAsked(), of = (which) => v.holdings.filter((h) => SHOWS[which](h) && (!topic || withRisk(h) && keyOf(h.topic) === topic));
    const state = {key: 'state', word: say('stands'), width: 'state', say: (h) => Board.level(h.level), by: (h) => -LEVELS.indexOf(h.level)};
    const objects = {key: 'against', word: say('against'), width: 'count', least: 1, say: (h) => against(v, h) ? count(against(v, h)) : '', by: (h) => against(v, h) || null};
    const columns = [
      {key: 'name', word: say('company'), say: (h) => html`${known(h)}${known(h) === h.ticker ? '' : html`<small>${h.ticker}</small>`}`, by: known},
      kind === 'all' && state,
      {key: 'topic', word: say('topic'), width: 'state', least: 2, say: (h) => withRisk(h) ? topicWord(h.topic) : '', by: (h) => withRisk(h) ? topicWord(h.topic) : ''},
      {key: 'line', word: say('risk'), say: (h) => lineOf(v, h)},
      kind !== 'minor' && v?.companies.some((x) => x.against) && objects,
      {key: 'share', word: say('weight'), width: 'number', say: (h) => h.share, by: (h) => h.weight},
      {key: 'filing', word: say('source'), width: 'date', least: 1, say: (h) => source(v, h), by: (h) => source(v, h).split(' ')[1]},
    ].filter(Boolean);
    const other = !CHOICES.includes(kind) && {read: 'read', partly: 'partly_only'}[kind];
    const chip = CHOICES.includes(kind) ? '' : btnAttrs(html`${other ? say(other) : Board.levelWord(kind)} <b class="num">${count(of(kind).length)}</b>${icon('close')}`, 'verdict-reach', '', 'button', html`aria-label="${say('show_watched')}"`), about = topic ? btnAttrs(html`${topicWord(topic === OTHER ? '' : topic)}${icon('close')}`, 'verdict-topic', topic, 'button', html`aria-label="${say('every_topic')}"`) : '';
    const lead = v ? html`${Board.choose(say('stands'), 'verdict-reach', kind, CHOICES.map((x) => [x, x === 'all' ? say('every') : Board.levelWord(x), of(x).length]))}${chip}${about}` : '';
    const quiet = kind === 'quiet' || kind === 'all' && v.levels.some((x) => x.level === 'quiet' && x.count);
    return html`<div>${DataTable.render('review', {label: say('company'), rows: v ? of(kind) : null, key: (h) => h.ticker, columns, order: ['share'], unit: say('unit'), lead, open: true, find: {word: say('find'), of: (h) => `${h.name} ${h.ticker} ${withRisk(h) ? topicWord(h.topic) : ''}`}, empty: html`<p class="page-none">${say(kind === 'watch' ? 'nothing_watch' : 'no_company')}</p>`})}${quiet ? html`<p class="page-note">${say('quiet_note')}</p>` : ''}</div>`;
  }

  /* ---- one company, opened ---- */
  /* A text with its marked places; the paragraphs that hold none wait until it is unfolded. */
  function marked(text, places = []) {
    const at = [...text], cut = (from, to) => at.slice(from, to).join(''), paragraphs = [];
    for (let from = 0; from < at.length;) {
      const next = at.indexOf('\n', from), to = next < 0 ? at.length : next;
      if (cut(from, to).trim()) paragraphs.push({from, to, own: places.filter(([a, b]) => a < to && b > from)});
      from = to + 1;
    }
    function draw({from, to, own}) {
      let here = from;
      const parts = own.map(([a, b]) => { const start = Math.max(a, here), end = Math.min(b, to), part = html`${cut(here, start)}<mark>${cut(start, end)}</mark>`; here = end; return part; });
      return html`${parts}${cut(here, to)}`;
    }
    const some = paragraphs.some((x) => x.own.length);
    return html`${paragraphs.map((x) => html`<p${some && !x.own.length ? html` class="is-apart"` : ''}>${draw(x)}</p>`)}`;
  }
  const way = (f) => f.address ? html`<a class="text-btn compact" href="${f.address}" target="_blank" rel="noopener noreferrer">${say('open')}${icon('outside')}</a>` : '';
  /* The passages named, a card a filing, each with the words the reviewer repeats marked. */
  function quotes(v, ids, marks = {}) {
    const every = Object.values(v.filings).flat(), files = new Map();
    for (const id of new Set(ids)) {
      const filing = every.find((f) => f.passages.some((p) => p.id === id));
      if (filing) files.set(filing, [...files.get(filing) || [], filing.passages.find((p) => p.id === id)]);
    }
    return [...files].map(([f, passages]) => html`<figure class="risk-quote"><figcaption><b>${f.form}${f.filed ? html` <span class="num">${f.filed}</span>` : ''}</b>${way(f)}</figcaption>${passages.sort((a, b) => Boolean(marks[b.id]) - Boolean(marks[a.id])).map((p) => Board.fold(marked(p.text, marks[p.id])))}</figure>`);
  }
  const part = (title, body) => body.length ? Panel.section(title, html`${body}`) : '';
  /* What the filings hold on it: the risk, what to watch next, the filing's own words, what else was found, which others were read and what was left out. */
  function reading(v, h) {
    const risks = v.risks.filter((r) => r.serious && r.tickers.includes(h.ticker)), cited = new Set(risks.flatMap((r) => r.passages)), marks = {};
    for (const [id, places] of risks.flatMap((r) => Object.entries(r.marks))) marks[id] = [...marks[id] || [], ...places].sort((a, b) => a[0] - b[0]);
    const after = (words, said) => String(words || '').startsWith(said) ? words.slice(said.length).trim() : words;
    const told = risks.map((r) => html`<div class="risk-told">${r.title ? html`<p><b>${r.title}</b></p>` : ''}${after(r.why, r.title) ? html`<p>${after(r.why, r.title)}</p>` : ''}</div>`);
    const others = h.found.filter((f) => !f.passages.length || f.passages.some((id) => !cited.has(id)));
    const other = (f) => html`<li><p><span class="page-chip">${f.eases ? say('eased') : topicWord(f.topic)}</span> ${f.words}</p>${risks.length ? '' : quotes(v, f.passages)}</li>`;
    const shown = new Set([...cited, ...(risks.length ? [] : others.flatMap((f) => f.passages))]), files = filingsOf(v, h).filter((f) => !f.unread && !f.passages.some((p) => shown.has(p.id)));
    const missing = [...unread(v, h), h.missing ? t(h.missing === 1 ? 'evidence.review.passage_missing' : 'evidence.review.passages_missing', {n: count(h.missing)}) : ''].filter(Boolean);
    const plain = h.level === 'quiet' ? `${say('kind_quiet', {n: count(v.window)})}${I18N.zh ? '。' : '. '}${say('quiet_note')}` : h.level === 'calm' && !h.found.length ? say('read_nothing') : h.level === 'missed' && !missing.length ? say('no_record') : '';
    return html`<div class="risk-one">${plain ? html`<p>${plain}</p>` : ''}${part(say('risk'), told)}${part(t('workbench.board.next'), risks.filter((r) => r.next).map((r) => html`<p>${r.next}</p>`))}${part(say('quotes'), quotes(v, cited, marks))}${others.length ? Panel.section(say(risks.length ? 'also' : 'findings'), html`<ul class="risk-found">${others.map(other)}</ul>`) : ''}${Panel.facts([{title: say(shown.size ? 'files_also' : 'files'), rows: files.map((f) => [`${f.form} ${f.filed || ''}`, way(f)])}])}${part(say('left_out'), missing.map((x) => html`<p class="page-note">${x}</p>`))}</div>`;
  }
  /* The committee's own record of a company as a tree: who read it, in the order it happened, and each objection and each answer
   * under the one it answers. */
  const SEAT = {ALPHA: 'seat_alpha', RISK: 'seat_risk', CRO: 'seat_cro', PM: 'seat_pm'};
  const STEPS = {object: 'ban', reserve: 'partial', support: 'checkcircle', challenge: 'warning', reply: 'note', adopt: 'approve', reject: 'ban'};
  const didOf = (x) => ({STANCE: x.position, RULING: x.outcome}[x.kind] || x.kind).toLowerCase();
  const doneBy = (x) => `${say(SEAT[x.member])} · ${say('did_' + didOf(x))}`;
  const clock = (iso) => new Date(iso).toLocaleTimeString(I18N.locale, {hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
  const later = (seconds) => seconds < 60 ? say('seconds_later', {n: count(seconds)}) : say('minutes_later', {n: count(Math.round(seconds / 60))});
  function steps(turns) {
    const placed = [];
    const put = (x, deep) => {
      placed.push({key: x.id, ic: STEPS[didOf(x)] || 'review', name: doneBy(x), time: x.under ? later(x.seconds) : clock(x.at), deep});
      for (const y of turns) if (y.under === x.id) put(y, deep + 1);
    };
    for (const x of turns) if (!x.under) put(x, 0);
    return placed;
  }
  function turn(v, x) {
    const own = x.words && x.whole.length > 1.3 * x.words.length, // what it says of this company stands first where the rest is of others
       repeated = Object.keys(x.marks), doubts = ['object', 'challenge'].includes(didOf(x));
    return html`<div class="risk-one"><p class="page-judged">${Board.state(doubts ? 'watch' : 'none', doneBy(x))}<span class="num">${when(x.at)}</span></p>${own ? html`<div class="risk-told"><p>${x.words}</p></div>` : ''}${Panel.section(say(own ? 'whole' : 'said'), Board.fold(marked(x.whole)))}${part(say('quotes'), quotes(v, repeated, x.marks))}</div>`;
  }
  function opened(v, key) {
    const h = v.holdings.find((x) => x.ticker === key.replace(/^w:/, ''));
    if (!h) return null;
    const turns = v.turns[h.ticker] || [], at = turns.find((y) => y.id === Panel.part()), body = at ? turn(v, at) : reading(v, h);
    const all = [{key: '', ic: 'file', name: say('step_read'), time: source(v, h), deep: 0}, ...steps(turns)];
    return {name: known(h), state: Board.level(h.level), body: turns.length ? Panel.parts(Panel.tree(say('tree'), all, at ? at.id : ''), body) : body,
      measures: [[say('weight'), h.share], ...(against(v, h) ? [[say('against'), count(against(v, h))]] : [])]};
  }

  /* ---- the page ---- */
  function none(v) {
    if (!v.selector && !days().length) return emptyState(t('No saved book yet'), link(t('New experiment'), 'lab', 'button primary'), 'page-empty');
    return emptyState(say('none_said'), btnAttrs(say('start'), 'verdict-desk', 'again', 'button primary'), 'page-empty');
  }
  function answer(v) {
    Panel.follow({tables: ['review'], list: v.topics.flatMap((x) => inOrder(v, x.topic)).map((h) => h.ticker), read: (key) => opened(v, key)});
    return html`<div>${Board.title(v.says, extent(v))}${v.said ? html`<div class="risk-said">${Board.fold(html`<p class="is-apart">${v.said}</p>`, say('said_whole'))}</div>` : ''}</div>${figures(v)}${picture(v)}${table(v)}`;
  }
  function page() {
    if (app.page !== 'evidence') { app.page = 'evidence'; replaceHash({page: 'evidence', ...OFF_DESK}); } // the pages it was are one
    read();
    const v = S.value, busy = S.loading ? ' aria-busy="true"' : '';
    const body = S.error ? notRead(say('not_read'), S.error, '', btn(t('Try again'), 'verdict-again')) : v?.status === 'REVIEW' ? answer(v) : v ? none(v) : table(null);
    return html`${objectHead(t(dockWord('evidence')), '', '', dayPicker(v), tools())}<div class="page-column${v || S.error ? '' : ' is-reading'}"${busy}>${body}</div>`;
  }
  const facts = () => S.value?.status === 'REVIEW' ? [{title: t('The review'), body: proof()}] : [];
  const proof = () => kv([[t('Book'), html`<span class="mono">${S.value?.selector?.update_task_id || S.value?.selector?.experiment_task_id || ''}</span>`], [t('Holdings date'), S.value?.date || ''], [t('Review publication'), html`<span class="mono">${S.value?.publication || ''}</span>`], [t('Evidence as-of'), S.value?.times?.as_of || ''], [t('Evidence expiry'), S.value?.times?.expires || '']]);
  return {pages, shows, page, desk, facts, proof, routeContext: () => ({...context(), reach: '', topic: ''}),
    choose: (value) => navigate('evidence', {...JSON.parse(value), reach: '', topic: '', card: '', part: ''}),
    reach: (kind) => { replaceHash({reach: kind}); patchMain(); },
    topic: (key) => { const again = topicAsked() === key; replaceHash({topic: again ? '' : key, reach: again ? '' : 'all'}); patchMain(); },
    again: () => { S.again++; patchMain(); },
    shown: () => S.value?.selector || null,
    context: () => ({selector: S.value?.selector || null, review_publication_hash: S.value?.publication || null, pinned: Boolean(hashParams().get('review_publication'))})};
})();

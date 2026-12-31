/* Risk notices: which of the companies held need care. What the review came to; how the book stands and what its risks are about,
 * each a press away from its companies; and the companies: those of which something was read as a list with the one that is read
 * beside it (`Reader`), the heaviest first, and the others as a table. It draws the Host's one value (`/api/workbench/review`) and,
 * of the company that is read, the company's own (`/api/workbench/company`); every figure is theirs. */
const LiveVerdict = (() => {
  const pages = new Set(['books', 'evidence', 'evidence-stream']); // `books`: the old list of books; the day's picker lists them
  const S = {key: '', named: '', value: null, error: null, loading: false, again: 0, held: '', reading: null};
  const say = (key, slots) => t('workbench.page.review_' + key, slots);
  const many = (n, key, slots = {}) => say(key, {n: count(n), ...slots});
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
  /* Every update's day, the newest first, as on the other pages: what a backtest holds is no day. One reviewed more than once is
   * listed once for each review. */
  function days() {
    const books = new Map();
    for (const {raw: r, words} of recorded()) {
      if (!r.book.update_publication_hash) continue;
      const id = same(r.book), book = books.get(id) || {selector: r.book, date: '', strategy: '', reviews: []};
      books.set(id, book);
      if (r.positions_session) book.date = r.positions_session;
      if (r.strategy_package_id) book.strategy = words; // its name, as History says it
      if (r.kind === 'CONTINUOUS_UPDATE') book.passed = r.final_delivery !== true;
      if (r.review_publication_hash) book.reviews.push({publication: r.review_publication_hash, at: r.recorded_at});
    }
    return [...books.values()].filter((b) => b.date && (b.reviews.length || !b.passed)).sort((a, b) => b.date.localeCompare(a.date));
  }
  const at = (book, review = book.reviews[0]) => JSON.stringify({review_selector: JSON.stringify(book.selector), review_publication: review?.publication || ''});
  function dayPicker(v) {
    const all = days(), here = all.find((b) => same(b.selector) === same(v?.selector)), date = v?.date || here?.date;
    if (!all.length && !date) return '';
    const several = new Set(all.map((b) => b.strategy)).size > 1;
    const choices = all.flatMap((b) => (b.reviews.length ? b.reviews : [null]).map((review, i) => ({value: at(b, review || undefined), title: LiveToday.dayWords(b.date).join(''), again: i > 0,
      meta: [several ? b.strategy : '', review ? (i ? say('published', {date: ago(review.at)}) : '') : say('none')].filter(Boolean).join(' · ')})));
    const chosen = here ? at(here, here.reviews.find((r) => r.publication === v?.publication)) : '';
    return Board.days('verdictDay', 'verdict-day', choices, chosen, date || (S.loading ? Board.bar() : say('choose_day')));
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
  const known = (h) => h.name && h.name !== h.ticker ? h.name : h.ticker, named = (h) => html`${known(h)}${known(h) === h.ticker ? '' : html` <small>${h.ticker}</small>`}`;
  const filingsOf = (v, h) => v.filings[h.entity] || [];
  const filingWords = (f) => f.filed ? say('filing', {form: f.form, date: day(f.filed)}) : f.form;
  const watched = (v, h) => v.companies.find((x) => x.tickers.includes(h.ticker)), against = (v, h) => Board.against(watched(v, h), h.ticker);
  /* The filing its risk rests on, or the newest that was read of one without any; and since when it is known: that filing's day, or
   * when a reviewer first objected. */
  const readOf = (v, h) => filingsOf(v, h).filter((f) => !f.unread);
  const restsOn = (v, h) => { const x = watched(v, h), files = readOf(v, h); return x ? x.form ? x : null : files.find((f) => f.passages.length) || files[0]; };
  const source = (v, h) => { const f = restsOn(v, h); return f ? `${f.form}${f.filed ? ' ' + day(f.filed) : ''}` : ''; };
  const since = (v, h) => restsOn(v, h)?.filed || (v.turns[h.ticker] || []).find(doubts)?.at || v.times?.published;
  const unread = (v, h) => filingsOf(v, h).filter((f) => f.unread).map((f) => say('unread_' + f.unread, {filing: filingWords(f)}));
  const withRisk = (h) => h.level === 'watch' || h.level === 'minor';
  /* What a risk is about, as the chip every page shows it by (`Board.KINDS`). */
  const keyOf = (topic) => (topic || 'none').toLowerCase(), topicWord = (topic) => say('topic_' + keyOf(topic)), about = (h) => Board.kind('risk', keyOf(h.topic));
  /* One line on a holding: its risk, what else was found, or why nothing could be. */
  const lineOf = (v, h) => watched(v, h)?.line || h.found.find((f) => !f.eases)?.words || h.found[0]?.words || (h.level === 'missed' ? unread(v, h).join(I18N.zh ? '；' : '; ') || say('no_record') : '');

  /* How far the verdict goes: when it was given, how much of the book it read in full and in part, that the entry it was made for has passed, that it had lapsed when it was published, and to what hour filings were read. */
  function extent(v) {
    const part = ({count: n, share}) => ({n: count(n), share}), at = v.times?.published;
    return html`<span>${at ? html`${aged(at, say('reviewed', {date: ago(at)}))} \u00b7 ` : ''}${say('in_full', part(v.whole))}</span>${v.partly.count ? link(say('in_part', part(v.partly)), 'evidence', '', {...context(), reach: 'partly'}) : ''}${v.entry_passed ? html`<span class="page-chip">${say('past')}</span>` : ''}${v.expired ? html`<span class="page-chip">${t('report.expired')}</span>` : ''}${v.read_to ? html`<span>${v.read_to}</span>` : ''}`;
  }

  /* ---- which companies stand on the page ---- */
  const topicAsked = () => (hashParams().get('topic') || '').toLowerCase();
  const SHOWS = {all: () => true, read: (h) => h.reached === 'read', partly: (h) => h.partly, topic: (h) => withRisk(h) && keyOf(h.topic) === topicAsked(), ...Object.fromEntries(LEVELS.map((level) => [level, (h) => h.level === level]))};
  /* Those of the kind asked for, else of the standing asked for, else as the one that is read stands, else the gravest there are. */
  function shownOf(v) {
    const asked = hashParams().get('reach'), read = v.holdings.find((h) => h.ticker === Board.opened());
    return topicAsked() ? 'topic' : SHOWS[asked] ? asked : read?.level || (v.companies.length ? 'watch' : v.holdings.some(SHOWS.minor) ? 'minor' : 'all');
  }
  /* What was read of them says something: these stand in a list with the one that is read, and the others in a table. */
  const READ = new Set(['watch', 'minor', 'calm', 'topic']), listed = (v) => READ.has(shownOf(v));
  /* Two rows that are one choice: how the book stands, and what its risks are about. Each says how many companies it has and shows
   * them alone, and how much of the book those shown are stands at the first row's end. */
  function lead(v) {
    const now = shownOf(v), part = now === 'topic' ? v.topics.find((x) => keyOf(x.topic) === topicAsked()) : v.levels.find((x) => x.level === now), other = {read: 'read', partly: 'partly_only'}[now];
    const levels = v.levels.filter((x) => x.count || ['watch', 'minor', now].includes(x.level)).map((x) => [x.level, Board.levelWord(x.level), x.count]);
    const kind = (x) => { const key = keyOf(x.topic); return btnAttrs(Board.kind('risk', key, x.count), 'verdict-topic', key, 'risk-kind', html`aria-pressed="${key === topicAsked()}"${key === topicAsked() ? '' : html` data-tip="${say('of_book', {share: x.share})}"`}`); };
    return html`${Board.choose(say('stands'), 'verdict-reach', now, [...levels, ['all', say('every'), v.holdings.length]])}${other ? btnAttrs(html`${say(other)} <b class="num">${count(v.holdings.filter(SHOWS[now]).length)}</b>${icon('close')}`, 'verdict-reach', '', 'button', html`aria-label="${say('show_watched')}"`) : ''}${part ? html`<span class="risk-share num">${say('of_book', {share: part.share})}</span>` : ''}${v.topics.length ? html`<div class="risk-kinds" role="group" aria-label="${say('by_topic')}">${v.topics.map(kind)}</div>` : ''}`;
  }
  /* The heaviest first: how heavy, the company, since when, what it is about and how much of the book it is. What the risk says
   * stands in the reader alone. */
  const objected = (v, h) => against(v, h) ? html`<span class="warn">${t('workbench.board.against', {n: count(against(v, h))})}</span>` : '';
  function list(v) {
    const rows = v && v.holdings.filter(SHOWS[shownOf(v)]).sort((a, b) => LEVELS.indexOf(a.level) - LEVELS.indexOf(b.level) || b.heavy - a.heavy || against(v, b) - against(v, a));
    return Reader.draw('risk', {label: say('company'), part: 26, lead: v ? lead(v) : html`<span class="ph"></span><div class="risk-kinds"><span class="ph"></span></div>`, rows, key: (h) => h.ticker, empty: say(topicAsked() ? 'no_company' : 'nothing_watch'),
      row: (h) => ({mark: withRisk(h) ? Board.heavy(h.heavy) : icon('checkcircle'), name: named(h), aside: aged(since(v, h)), under: html`${withRisk(h) ? about(h) : many(readOf(v, h).length, 'files_read')}${objected(v, h)}`, figure: html`<span data-tip="${say('of_book', {share: h.share})}">${h.share}</span>`}),
      read: (h) => ({name: known(h), note: known(h) === h.ticker ? '' : h.ticker, tools: btnAttrs(html`${say('company_open')}${icon('arrow')}`, 'panel-part', h.ticker, 'text-btn compact'), state: html`${Board.level(h.level, h.heavy)}${withRisk(h) ? about(h) : ''}${objected(v, h)}${aged(since(v, h))}`, body: reading(v, h)}),
      fresh: (h) => `${h.ticker} ${textHash(lineOf(v, h))}`});
  }
  /* The others: a table, since most have nothing to read. A row of one that was read leads to its reading, and any other opens its
   * company. */
  function table(v) {
    const now = shownOf(v);
    const columns = [
      {key: 'name', word: say('company'), say: named, by: known},
      {key: 'state', word: say('stands'), width: 'state', say: (h) => Board.level(h.level, h.heavy), by: (h) => h.heavy - LEVELS.indexOf(h.level)},
      {key: 'topic', word: say('topic'), least: 2, say: (h) => withRisk(h) ? about(h) : '', by: (h) => withRisk(h) ? topicWord(h.topic) : ''},
      {key: 'line', word: say('risk'), say: (h) => lineOf(v, h)},
      v.companies.some((x) => x.against) && {key: 'against', word: say('against'), width: 'count', least: 1, say: (h) => against(v, h) ? count(against(v, h)) : '', by: (h) => against(v, h) || null},
      {key: 'share', word: say('weight'), width: 'number', say: (h) => h.share, by: (h) => h.weight},
      {key: 'filing', word: say('source'), width: 'date', least: 1, say: (h) => source(v, h), by: (h) => source(v, h).split(' ')[1]},
    ].filter(Boolean);
    const quiet = now === 'quiet' || now === 'all' && v.levels.some((x) => x.level === 'quiet' && x.count), leads = (h) => READ.has(h.level) ? {page: 'evidence', extra: {...context(), reach: '', topic: '', card: h.ticker, part: ''}} : {};
    return html`<div>${DataTable.render('review', {label: say('company'), rows: v.holdings.filter(SHOWS[now]), key: (h) => h.ticker, columns, unit: say('unit'), lead: lead(v), open: leads, find: {word: say('find'), of: (h) => `${h.name} ${h.ticker} ${withRisk(h) ? topicWord(h.topic) : ''}`}, empty: html`<p class="page-none">${say('no_company')}</p>`})}${quiet ? html`<p class="page-note">${say('quiet_note')}</p>` : ''}</div>`;
  }

  /* ---- one company, read ---- */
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
      const parts = own.map(([a, b]) => { const start = Math.max(a, here), end = Math.min(b, to), part = html`${togetherWords(cut(here, start))}<mark>${togetherWords(cut(start, end))}</mark>`; here = end; return part; });
      return html`${parts}${togetherWords(cut(here, to))}`;
    }
    const some = paragraphs.some((x) => x.own.length);
    return html`${paragraphs.map((x) => html`<p${some && !x.own.length ? html` class="is-apart"` : ''}>${draw(x)}</p>`)}`;
  }
  const way = (f) => f.address ? html`<a class="text-btn compact" href="${f.address}" target="_blank" rel="noopener noreferrer">${say('open')}${icon('outside')}</a>` : '', dated = (f) => html`<b>${f.form}</b>${f.filed ? html` <span class="num">${f.filed}</span>` : ''}`;
  /* The passages named, a card a filing, each with the words the reviewer repeats marked. */
  function quotes(v, ids, marks = {}) {
    const every = Object.values(v.filings).flat(), files = new Map();
    for (const id of new Set(ids)) {
      const filing = every.find((f) => f.passages.some((p) => p.id === id));
      if (filing) files.set(filing, [...files.get(filing) || [], filing.passages.find((p) => p.id === id)]);
    }
    return [...files].map(([f, passages]) => html`<figure class="risk-quote"><figcaption><span>${dated(f)}</span>${way(f)}</figcaption>${passages.sort((a, b) => Boolean(marks[b.id]) - Boolean(marks[a.id])).map((p) => Board.fold(marked(p.text, marks[p.id])))}</figure>`);
  }
  /* What the reviewers said of it as talks, those with an objection first: each opens with a message that answers none, and each
   * answer stands under its own. */
  const STEPS = {object: 'ban', reserve: 'partial', support: 'checkcircle', challenge: 'warning', reply: 'note', adopt: 'approve', reject: 'ban'};
  const didOf = (x) => ({STANCE: x.position, RULING: x.outcome}[x.kind] || x.kind).toLowerCase(), doubts = (x) => ['object', 'challenge'].includes(didOf(x));
  const clock = (iso) => new Date(iso).toLocaleTimeString(I18N.locale, {hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
  const later = (seconds) => seconds < 60 ? say('seconds_later', {n: count(seconds)}) : say('minutes_later', {n: count(Math.round(seconds / 60))});
  function talks(turns) {
    const from = (x, deep) => [{...x, deep}, ...turns.filter((y) => y.under === x.id).flatMap((y) => from(y, deep + 1))], all = turns.filter((x) => !x.under).map((x) => from(x, 0));
    return [...all.filter((one) => one.some(doubts)), ...all.filter((one) => !one.some(doubts))].flat();
  }
  /* A message is one line, what it says of this company where that is told apart, and the whole of a longer one waits behind a press;
   * when it was said is under the pointer. */
  function turn(x) {
    const own = x.words && x.whole.length > 1.3 * x.words.length, whole = marked(x.whole);
    return html`<li style="--deep:${x.deep}"><p class="risk-by${doubts(x) ? ' is-watch' : ''}" data-tip="${x.under ? later(x.seconds) : clock(x.at)}">${Board.kind('seat', x.member.toLowerCase())}<span>${icon(STEPS[didOf(x)] || 'review')}${say('did_' + didOf(x))}</span></p>${Board.fold(own ? html`<p>${togetherWords(x.words)}</p><div class="is-apart">${whole}</div>` : whole, say('whole'))}</li>`;
  }
  /* A part of what stands of it, under its name and with how many it holds where that is more than one; nothing of one that is empty. */
  const part = (title, body, n = 0) => isBlank(body) ? '' : html`<section class="risk-part" aria-label="${title}"><h3>${title}${n > 1 ? html` <span class="page-count num">${count(n)}</span>` : ''}</h3>${body}</section>`;
  const those = (rows) => rows.length ? html`${rows}` : '';
  /* The day the company's own page is asked for: the review's, with when the filing its risk rests on came in. */
  const dayOf = (v, h) => ({date: v.date, book_task_id: v.selector.experiment_task_id, earlier_update: v.selector.update_task_id, selector: v.selector, reviewed: v.publication ? {publication: v.publication} : null, filed: restsOn(v, h)?.filed});
  /* What its price did since the filing came in, beside the index, and its line with that day marked. */
  const AROUND = 63, BEFORE = 10; // the sessions drawn, and those before the day that always are
  function price(v, h, {value: x, error}) {
    const filing = restsOn(v, h), told = x?.filed;
    if (!filing?.filed || error || x && !told) return '';
    if (!x) return part(say('price'), Board.held(true));
    const on = x.days.findIndex((one) => one >= filing.filed), from = Math.max(0, Math.min(on - BEFORE, x.days.length - AROUND));
    return part(say('price'), html`${Board.led(html`<span class="${told.tone}">${told.value}</span>`, told.note)}${Chart.lines('risk:' + h.ticker, {label: say('price'), draws: 'level', scaled: Chart.near, monthly: x.grain === 'month', ended: x.grain ? 'value' : true, beside: x.grain ? t('workbench.page.company_grown_basis') : '', tell: (value) => fmt(value, x.grain ? 0 : 2), days: x.days.slice(from), lines: [{name: t('workbench.page.company_' + (x.grain ? 'grown' : 'price')), kind: 'ours', values: x.close.slice(from)}], since: {at: on - from, name: filing.form}})}`);
  }
  /* The other companies whose risk is about the same, a bar each, pressed to be read. */
  function alike(v, h) {
    const all = withRisk(h) && v.topics.find((x) => x.topic === h.topic), others = all ? v.holdings.filter((x) => x !== h && withRisk(x) && x.topic === h.topic) : [];
    return others.length ? part(say('alike'), html`${Board.led(all.share, say('alike_said', {topic: topicWord(h.topic), n: count(all.count)}))}${Chart.pairs({label: say('alike'), whole: true, act: 'verdict-read', rows: others.map((x) => ({key: x.ticker, name: known(x), now: x.weight, said: x.share}))})}`, others.length) : '';
  }
  const fileOf = (f) => f.address ? html`<a class="risk-file" href="${f.address}" target="_blank" rel="noopener noreferrer" aria-label="${say('open')} ${f.form} ${f.filed}">${dated(f)}${icon('outside')}</a>` : html`<span class="risk-file">${dated(f)}</span>`;
  /* What it is: its filings, its kind and why it weighs what it does; and what the company is to the book, as its own page says it. */
  function factsOf(v, h, x, shown) {
    const files = filingsOf(v, h).filter((f) => f.passages.some((p) => shown.has(p.id))), weighs = [h.level === 'minor' ? say('light') : say(h.large ? 'large' : 'small', {share: v.large}), against(v, h) ? t('workbench.board.against', {n: count(against(v, h))}) : ''].filter(Boolean).join(' \u00b7 ');
    const own = (x?.figures || []).filter((one) => one.key !== 'year').map((one) => [html`<span class="hint" data-tip="${one.tip}" tabindex="0">${one.name}</span>`, html`<span class="num ${one.tone}">${one.value}</span>${one.note ? html` <small>${one.note}</small>` : ''}`]);
    return [{title: say(withRisk(h) ? 'about' : 'about_read'), rows: [
      ...(files.length ? [[say('source'), html`${files.map(fileOf)}`]] : []),
      ...(withRisk(h) ? [[say('topic'), about(h)], [say('weighs'), html`${Board.level(h.level, h.heavy)} <small>${weighs}</small>`]] : []),
      ...(v.times?.published ? [[say('given'), html`<span class="num">${exactly(v.times.published)}</span>`]] : [])]},
    {title: say('in_book'), rows: [[say('weight'), html`<span class="num">${h.share}</span>`], ...own]}];
  }
  /* What stands of it, one part under another: the risk, what to watch next, what its price did since, the filing's own words, what
   * the reviewers said with who answered whom, the others with the same kind of risk, what else was found, the other filings read and
   * what was not. One that only a reviewer objects to has no filing's words, and begins with the objection. */
  function reading(v, h) {
    const risks = v.risks.filter((r) => r.serious && r.why && r.tickers.includes(h.ticker)), cited = new Set(risks.flatMap((r) => r.passages)), marks = {}, one = LiveCompany.read(dayOf(v, h), h.ticker);
    for (const [id, places] of risks.flatMap((r) => Object.entries(r.marks))) marks[id] = [...marks[id] || [], ...places].sort((a, b) => a[0] - b[0]);
    const after = (words, title) => words.startsWith(title) ? words.slice(title.length).trim() : words;
    const told = risks.map((r) => html`<div class="risk-told"><p><b>${r.title}</b></p>${after(r.why, r.title) ? html`<p>${after(r.why, r.title)}</p>` : ''}</div>`);
    const others = h.found.filter((f) => !f.passages.length || f.passages.some((id) => !cited.has(id)));
    const other = (f) => html`<li><p>${f.eases ? html`<span class="page-chip">${say('eased')}</span>` : Board.kind('risk', keyOf(f.topic))} ${f.words}</p>${risks.length ? '' : quotes(v, f.passages)}</li>`;
    const shown = new Set([...cited, ...(risks.length ? [] : others.flatMap((f) => f.passages))]), files = readOf(v, h).filter((f) => !f.passages.some((p) => shown.has(p.id)));
    const missing = [...unread(v, h), h.missing ? t('evidence.review.passages_missing', {n: count(h.missing)}) : ''].filter(Boolean);
    const words = quotes(v, cited, marks), turns = v.turns[h.ticker] || [], found = part(say(risks.length ? 'also' : 'findings'), others.length ? html`<ul class="risk-found">${others.map(other)}</ul>` : '', others.length);
    const file = (f) => html`<li${f.passages.length ? html` data-tip="${many(f.passages.length, 'passages')}"` : ''}>${fileOf(f)}</li>`;
    const parts = html`${h.level === 'calm' && !h.found.length ? html`<p>${say('read_nothing')}</p>` : ''}${part(say('risk'), those(told), told.length)}${part(t('workbench.board.next'), those(risks.filter((r) => r.next).map((r) => html`<p>${r.next}</p>`)))}${risks.length ? '' : found}${price(v, h, one)}${part(say('quotes'), those(words), words.length)}
      ${part(say('reviewers'), turns.length ? html`<ol class="risk-talk">${talks(turns).map(turn)}</ol>` : '', new Set(turns.map((x) => x.member)).size)}${alike(v, h)}${risks.length ? found : ''}${part(say(shown.size ? 'files_also' : 'files'), files.length ? html`<ul class="risk-files">${files.map(file)}</ul>` : '', files.length)}${part(say('left_out'), those(missing.map((x) => html`<p>${x}</p>`)))}`;
    return html`<div class="reader-parts risk-one">${Panel.beside(parts, factsOf(v, h, one.value, shown))}</div>`;
  }
  /* A company opened over the page: the same as from every other. */
  function company(v, key) {
    const h = v.holdings.find((x) => x.ticker === key);
    return h ? LiveCompany.opened(dayOf(v, h), h.ticker, {name: named(h), ticker: h.ticker, risk: watched(v, h), share: h.share, state: Board.level(h.level, h.heavy)}) : null;
  }

  /* ---- the page ---- */
  function none(v) {
    if (!v.selector && !days().length) return emptyState(t('workbench.page.holdings_none'), '', 'page-empty', '', {ask: t('workbench.page.strategies_none_ask')});
    return emptyState(say('none_said'), btnAttrs(say('start'), 'verdict-desk', 'again', 'button primary'), 'page-empty');
  }
  function answer(v) {
    Panel.follow({...(listed(v) ? {at: 'part'} : {tables: ['review']}), read: (key) => company(v, key)});
    return html`<div>${Board.title(v.says, extent(v))}${v.said ? html`<div class="risk-said">${Board.fold(html`<p class="is-apart">${v.said}</p>`, say('said_whole'))}</div>` : ''}</div>${listed(v) ? list(v) : table(v)}`;
  }
  /* The same while it is read. */
  const waiting = () => html`<div>${Board.title()}<p class="page-note risk-said">${Board.bar()}</p></div>${list(null)}`;
  function page() {
    if (app.page !== 'evidence') { app.page = 'evidence'; replaceHash({page: 'evidence', ...OFF_DESK}); } // the pages it was are one
    read();
    const v = S.value, busy = S.loading ? ' aria-busy="true"' : '';
    const body = S.error ? Board.unread(say('not_read'), 'verdict-again') : v?.status === 'REVIEW' ? answer(v) : v ? none(v) : waiting();
    return html`${objectHead(t(dockWord('evidence')), '', '', dayPicker(v), tools())}<div class="page-column${v || S.error ? '' : ' is-reading'}"${busy}>${body}</div>`;
  }
  const facts = () => S.value?.status === 'REVIEW' ? [{title: t('The review'), body: proof()}] : [];
  const proof = () => kv([[t('Book'), html`<span class="mono">${S.value?.selector?.update_task_id || S.value?.selector?.experiment_task_id || ''}</span>`], [t('Holdings date'), S.value?.date || ''], [t('Review publication'), html`<span class="mono">${S.value?.publication || ''}</span>`], [t('Evidence as-of'), S.value?.times?.as_of || '']]);
  return {pages, shows, page, desk, facts, proof, routeContext: () => ({...context(), reach: '', topic: ''}),
    choose: (value) => navigate('evidence', {...JSON.parse(value), reach: '', topic: '', card: '', part: ''}),
    reach: (kind) => { replaceHash({reach: kind, topic: '', card: '', part: ''}); patchMain(); },
    topic: (key) => { replaceHash({topic: topicAsked() === key ? '' : key, reach: '', card: '', part: ''}); patchMain(); },
    /* One named beside another's risk is read in the list it is in. */
    read: (key) => { replaceHash({card: key, part: '', ...(topicAsked() ? {} : {reach: ''})}); patchMain(); document.querySelector('#main .reader-row[aria-current]')?.scrollIntoView({block: 'nearest', behavior: 'instant'}); },
    again: () => { S.again++; patchMain(); },
    shown: () => S.value?.selector || null,
    context: () => ({selector: S.value?.selector || null, review_publication_hash: S.value?.publication || null, pinned: Boolean(hashParams().get('review_publication'))})};
})();

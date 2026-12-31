// F30/U173: labelled public History/Portfolio/Review answers, actual consumers and words.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const library = require('./workbench_library.cjs'), {files} = require('./workbench_route_context.cjs');
const [appDir, which] = process.argv.slice(2);
const read = name => fs.readFileSync(path.join(appDir, name + '.js'), 'utf8');
// What the risk page stands on, each the real one: every piece the build loads from the board to the page itself.
const STANDS = files.slice(files.indexOf('board.js'), files.indexOf('live-verdict.js') + 1).map(name => name.slice(0, -3));
const finish = library.guard('installed book names ' + which);
const UNKNOWN = 'QA_UNDECLARED_STRATEGY_PACKAGE', PIN = 'b'.repeat(64);
const known = Object.entries(library(appDir).LABELS).find(([, label]) => label.kind === 'strategy');
assert.ok(known, 'the known specimen uses an installed strategy label');
const entries = [UNKNOWN, null, undefined, known[0]].map((packageId, i) => ({
  entry_id: 'result:' + String(i + 1).repeat(64), task_id: '00000000-0000-0000-0000-00000000000' + (i + 1),
  kind: 'INSTALLED_RESULT', status: 'SUCCEEDED', recorded_at: '2026-08-01T12:00:00Z',
  ...(packageId === undefined ? {} : {strategy_package_id: packageId}),
  book: {result_hash: String(i + 1).repeat(64)},
}));
// The same four strategies as days: the first an update no one reviewed yet, the others a review each.
const updated = entries.map((entry, i) => ({...entry, entry_id: 'day:' + (i + 1), kind: i ? 'CRO_REVIEW' : 'CONTINUOUS_UPDATE', final_delivery: true, positions_session: '2026-08-0' + (i + 3),
  ...(i ? {review_publication_hash: String(i + 5).repeat(64)} : {}), book: {update_task_id: entry.task_id, update_publication_hash: String(i + 1).repeat(64), position_basis: 'CONDITIONAL_ESTIMATE'}}));
const words = markup => String(markup).replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
const unescape = text => text.replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&');
const pickerChoices = markup => [...String(markup).matchAll(/<button\b([^>]*)>([\s\S]*?)<\/button>/g)]
  .filter(match => match[1].includes('role="option"'))
  .map(match => ({value: unescape(match[1].match(/data-value="([^"]*)"/)[1]),
    title: unescape(match[1].match(/data-picker-title="([^"]*)"/)[1]), text: words(match[2])}));

function fixture(viewsSource = read('live-views'), saved = entries) {
  const route = new URLSearchParams({page: 'history'}), requests = [], rows = [], heads = [], inspectors = [];
  const c = {console, URL, URLSearchParams, TextEncoder, setTimeout: () => 0, clearTimeout() {}, queueMicrotask() {},
    app: {page: 'history', historyQuery: '', historyKind: 'all', historySort: 'source', book: '', session: ''},
    window: {AlphaStaticMark: require(path.resolve(appDir, '../engines/static-mark.js'))},
    document: {documentElement: {}, body: {dataset: {}}, querySelector: () => null},
    location: {search: '', get hash() {return '#' + route;}, href: 'http://127.0.0.1:1/workbench.html'},
    render() {}, patchMain() {}, closeDialog() {}, clone: structuredClone, $: () => null, $$: () => [],
    readPreference: () => null, savePreference() {}, copyText() {}, routeObjectId: () => '',
    routeUrl: (page, extra = {}) => '#' + new URLSearchParams({page, ...extra}), listUrl: page => '#page=' + page,
    replaceHash: patch => {for (const [key, value] of Object.entries(patch)) {
      if (value === '' || value == null) route.delete(key); else route.set(key, String(value));
    }}, hashParams: () => new URLSearchParams(route), objectEntry() {},
    PAGES: {}, ACTIONS: {}, ROUTES: {history: ['Workspace', 'History'], books: ['Evidence', 'Books'], evidence: ['Evidence', 'Evidence']},
    Window: {render() {}, inspectorMode: () => '', openInspector: value => inspectors.push(value), focusAfterPaint() {}, clearDetailTrail() {}},
    Inspect: {resetWindow() {}, selectObservation() {}, reopenFromAddress() {}},
    LiveResearch: {ready() {}}, LiveStudy: {pages: new Set(), placed: () => null}, LiveTasks: {open() {}, select() {}},
    LiveActivity: {logLines: () => []}, onDesk: () => route.has('desk'), OFF_DESK: {},
    html: () => '', t: key => key,
    fetch: async url => {
      requests.push(url); const q = new URL(url, 'http://127.0.0.1:1'); let value;
      if (q.pathname === '/api/session') value = {session_token: 'labelled-fixture', workspace_id: 'book-name-fixture', research_context: {tasks: {tasks: []}}};
      else if (q.pathname === '/api/research-history') value = {entries: saved, blocked_entries: [], next_cursor: null};
      else if (q.pathname === '/api/decisions') value = {decisions: []};
      else if (q.pathname === '/api/experiments') value = {experiments: []};
      else if (q.pathname === '/api/workbench/portfolio') value = {subject: {task_id: q.searchParams.get('task_id'), session: '2026-08-01', source_kind: 'INSTALLED_RESULT'}, series: []};
      else if (q.pathname === '/api/workbench/review') value = {status: 'NOT_REVIEWED', selector: null};
      else if (q.pathname === '/api/evidence-cro') value = {state: 'EVIDENCE_AUTHORITY_NOT_ADMITTED', book: {result_hash: q.searchParams.get('result_hash')}, eligible_versions: [], issuer_rows: [], next_requests: {}};
      else throw Error('Unexpected fixture read: ' + url);
      return {ok: true, headers: {get: () => 'application/json'}, text: async () => JSON.stringify(value)};
    }};
  library.context(c, appDir);
  for (const name of ['html', '../data/zh', 'i18n', 'icons', 'status', 'components']) vm.runInContext(read(name), c);
  // Chrome and grouping are presentation ports; each actual consumer and row/picker builder stays real.
  c.objectHead = (title, lede, action, state, tools, options = {}) => {
    heads.push({title, options, days: state}); return vm.runInContext('html', c)`<h1>${title}</h1>${options.switcher || ''}${options.top || ''}${options.subject || ''}`;
  };
  const lobby = vm.runInContext('Lobby', c);
  lobby.listed = () => c.D.history();
  lobby.render = (name, spec) => {
    rows.length = 0; const html = vm.runInContext('html', c);
    return html`${spec.items.map(item => {const markup = spec.row(item, {props: {}, group: 'time'}); rows.push({item, markup}); return markup;})}`;
  };
  vm.runInContext(viewsSource, c);
  for (const name of ['data', 'pages-history', ...STANDS, 'live-review']) vm.runInContext(read(name), c);
  vm.runInContext('globalThis.D=Data;globalThis.V=LiveViews;globalThis.H=History;globalThis.R=LiveReview;globalThis.F=LiveVerdict;globalThis.locale=I18N;', c);
  return {c, route, requests, rows, heads, inspectors};
}
function priorViews() {
  const current = read('live-views'), former = current.replace(
    "words.push(packageId && (labelOf(packageId) || declaredCodeWord(packageId)) ? codeWords(packageId) : t('Installed strategy result'));",
    "words.push(entry?.strategy_package_id ? codeWords(entry.strategy_package_id) : '');");
  assert.notEqual(former, current, 'the negative control restores the retired package-name reader');
  return former;
}
async function historyNames() {
  const f = fixture(); await f.c.D.connect(); await f.c.D.refreshExperiments();
  for (const lang of ['en', 'zh-CN']) {
    f.c.locale.set(lang); f.c.H.page();
    const fallback = lang === 'en' ? 'Installed strategy result' : f.c.locale.t('Installed strategy result');
    for (const {item, markup} of f.rows) {
      const title = words(f.c.V.nameOf(item).name);
      if (item.raw.strategy_package_id !== known[0]) assert.equal(title, fallback, 'absent or undeclared package uses the existing kind once');
      else assert.ok(title.endsWith(lang === 'en' ? known[1].title : known[1].title_zh), title);
      assert.ok(!words(markup).includes(lang === 'en' ? 'Word not declared' : f.c.locale.t('Word not declared')));
      assert.ok(String(markup).includes('data-value="' + item.id + '"'), 'History row retains its exact saved-object opener');
      f.c.V.existing(item.id); const card = f.inspectors.at(-1);
      assert.equal(words(card.title), title); assert.equal(words(card.readHeader().title), title);
      if (item.raw.strategy_package_id === UNKNOWN) {
        assert.ok(String(card.body).includes('data-tip="' + UNKNOWN + '"'), 'the real coded fact retains the exact undeclared package');
        assert.equal(item.summary, UNKNOWN); assert.equal(item.raw.strategy_package_id, UNKNOWN);
      }
    }
  }
  const file = {kind: 'CRO_REVIEW', strategy_package_id: UNKNOWN, strategy_name: 'Calmest eight'};
  assert.equal(f.c.V.nameOf({name: 'CRO review', words: f.c.V.studyFacts(null, file).words, raw: file}).name, 'Calmest eight · ' + f.c.locale.t('CRO review'), 'a strategy file by its own name, which a narrow row keeps');
  const target = entries[0]; await f.c.H.openItem(target.entry_id);
  const request = f.requests.find(url => url.startsWith('/api/workbench/portfolio?'));
  assert.equal(new URL(request, 'http://fixture').searchParams.get('task_id'), target.task_id);
  assert.equal(f.route.get('book'), target.task_id, 'History opens the exact owner Task despite its absent name');
  const old = fixture(priorViews()); await old.c.D.connect(); old.c.H.page();
  assert.ok(words(old.rows[0].markup).includes('Word not declared'), 'the actual History row reproduces the retired naming defect');
}
async function evidenceBookChoices() {
  const f = fixture(), both = fixture(undefined, [...entries, ...updated]); await f.c.D.connect(); await both.c.D.connect();
  for (const lang of ['en', 'zh-CN']) {
    both.c.locale.set(lang); both.c.app.page = 'evidence-stream'; both.c.F.page();
    const days = pickerChoices(both.heads.at(-1).days), nameOf = entry => words(both.c.D.history().find(row => row.id === entry.entry_id).words);
    assert.equal(days.length, updated.length, 'the day picker lists every day updated, and no saved result: it has no day');
    for (const entry of updated) {
      const option = days.find(choice => JSON.parse(choice.value).review_selector === JSON.stringify(entry.book));
      assert.ok(option, 'a day is offered by its exact selector');
      assert.ok(option.text.includes(nameOf(entry)), 'where several strategies were updated a day says whose it is, by its installed name');
      assert.ok(!option.text.includes(UNKNOWN) && !option.text.includes(known[0]), 'and never by its code');
    }
    f.c.locale.set(lang);
    f.route.set('desk', '1'); await f.c.R.open(entries[0].book, PIN, 'evidence'); const markup = String(f.c.R.page()), head = f.heads.at(-1);
    assert.equal(words(head.title), words(f.c.D.history()[0].words), 'Evidence reads the same installed name');
    assert.ok(!words(head.title).includes('Word not declared'));
    const choices = pickerChoices(head.options.switcher);
    for (const entry of entries) {
      const option = choices.find(choice => choice.value === JSON.stringify(entry.book));
      assert.ok(option, 'actual reviewBook picker retains every exact selector');
      assert.equal(option.title, f.c.D.history().find(row => row.id === entry.entry_id).words,
        'actual reviewBook picker reads the same fallback or installed label');
    }
    assert.ok(f.requests.some(url => {
      const q = new URL(url, 'http://fixture'); return q.pathname === '/api/evidence-cro' && q.searchParams.get('result_hash') === entries[0].book.result_hash && q.searchParams.get('review_publication_hash') === PIN;
    }), 'Evidence reads the exact result and pinned publication');
    await f.c.D.openPortfolio(entries[0].task_id, '', 'compare', entries[1].task_id);
    const comparison = String(f.c.V.comparePage());
    const options = pickerChoices(comparison);
    for (const entry of entries.slice(1)) {
      const option = options.find(choice => choice.value === entry.task_id);
      assert.ok(option, 'actual Compare picker retains the exact Task id');
      const label = option.title, expected = words(f.c.V.nameOf(f.c.D.history().find(row => row.task_id === entry.task_id)).name);
      assert.ok(label.startsWith(expected), label);
      const anotherWithTheSameName = expected === f.c.locale.t('Installed strategy result');
      assert.equal(label.includes(entry.task_id.slice(-8)), anotherWithTheSameName, 'a shared label gets a reference');
      assert.equal(label.split(f.c.locale.t('Installed strategy result')).length - 1, 1,
        'Compare names the installed kind once, including absent package names');
    }
  }
  const withSameTail = {...entries[1], entry_id: 'result:' + 'e'.repeat(64), task_id: '1' + entries[1].task_id.slice(1)};
  const longName = 'An installed strategy with a name long enough to be clipped on a narrow phone';
  const tied = fixture(undefined, [entries[0], entries[2], entries[3],
    ...[entries[1], withSameTail].map(entry => ({...entry, strategy_name: longName, book: {...entry.book, portfolio_session: '2026-08-01'}}))]);
  await tied.c.D.connect();
  await tied.c.D.openPortfolio(entries[0].task_id, '', 'compare');
  const project = tied.c.D.history;
  let projections = 0;
  tied.c.D.history = () => { projections++; return project(); };
  const choiceList = String(tied.c.V.comparePage());
  assert.equal(projections, 1, 'one history projection for the Compare page');
  for (const entry of [entries[1], withSameTail]) {
    assert.ok(choiceList.includes(`<span class="list-row-why">Task ${entry.task_id}</span>`),
      'the exact reference is visible below the clipped title when tails collide');
  }
  await tied.c.D.openPortfolio(entries[0].task_id, '', 'compare', withSameTail.task_id);
  const tiedOptions = pickerChoices(tied.c.V.comparePage());
  for (const entry of [entries[1], withSameTail]) {
    const label = tiedOptions.find(option => option.value === entry.task_id)?.title;
    assert.ok(label?.endsWith(entry.task_id), 'the same reference distinguishes the selected option');
  }
  const old = fixture(priorViews(), updated); await old.c.D.connect(); old.c.app.page = 'evidence-stream'; old.c.F.page();
  assert.ok(pickerChoices(old.heads.at(-1).days).at(-1).text.includes('Word not declared'), 'the actual day picker reproduces the retired fallback');
  const current = read('live-views'), former = current.replace(
    'return `${nameOf(row).name}${row.holdingsSession',
    "return `${t(row.name)}${row.words || row.summary ? ' · ' + (row.words || row.summary) : ''}${row.holdingsSession");
  assert.notEqual(former, current, 'the negative control restores the independent retired Compare label');
  const duplicate = fixture(former); await duplicate.c.D.connect(); await duplicate.c.D.openPortfolio(entries[0].task_id, '', 'compare');
  assert.ok(words(duplicate.c.V.comparePage()).includes('Installed strategy result · Installed strategy result'),
    'the real Compare picker reproduces its former duplicated kind');
}
(async () => {
  assert.ok(['history-names', 'evidence-book-choices'].includes(which));
  await (which === 'history-names' ? historyNames() : evidenceBookChoices()); finish();
})().catch(error => {console.error(error); process.exitCode = 1;});

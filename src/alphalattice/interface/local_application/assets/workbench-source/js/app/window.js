/* The navigation, on the right: the first page, then the pages of research, of the portfolio and of the agent's own work under
 * their three names, and Plugins, Data and Settings at its foot. Every row always stands there, with no count and nothing that
 * unfolds. Every other page keeps its address and lights the row it belongs to (`PAGE_GROUPS`, `place`); it is reached from
 * that row's page, as a report is from the record. One row is a part of a page: the day's changes of the holdings' page.
 * `DOCK_WORDS` says the whole name the navigation, the window's title and the page's own head share; the short word (`ROUTES[page][1]`) is a
 * tab's, read beside its object. */
const SIDE = [
  ['', [['overview', 'home']]],
  ['Research', [['portfolio-studies', 'rise'], ['factor', 'bars'], ['alpha', 'nodes']]],
  ['workbench.nav.portfolio', [['strategies', 'layers'], ['portfolio', 'pie'], ['changes', 'swap'], ['evidence', 'approve']]],
  ['Agent', [['requests', 'note'], ['evaluation', 'gavel'], ['experience', 'bulb'], ['members', 'team']]],
];
const SIDE_FOOT = [['plugins', 'blocks'], ['data', 'data'], ['settings', 'gear']];
const PAGE_GROUPS = [
  {place: 'portfolio-studies', word: 'Research', pages: ['portfolio-studies', 'lab', 'foundation', 'alpha-compare', 'compare']},
  {place: 'factor', word: 'Research', pages: ['factor', 'feature-research', 'features']},
  {place: 'alpha', word: 'Research', pages: ['alpha']},
  {place: 'requests', word: 'History', pages: ['requests', 'work-counts', 'goals', 'tasks', 'team-sessions', 'history', 'goal', 'goal-conversation', 'goal-results', 'team', 'team-participants', 'team-outputs', 'team-evidence', 'cases', 'report']},
  {place: 'evaluation', word: 'Agent', pages: ['evaluation']},
  {place: 'experience', word: 'Agent', pages: ['experience']},
  {place: 'members', word: 'Agent', pages: ['members']},
  {place: 'strategies', word: 'Portfolio', pages: ['strategies']},
  {place: 'portfolio', word: 'Portfolio', pages: ['portfolio']},
  {place: 'evidence', word: 'Portfolio', pages: ['evidence', 'evidence-stream', 'team-committee', 'books', 'evidence-reading', 'handoff']},
  {place: 'plugins', word: 'plugins.label.title', pages: ['plugins', 'tool-counts']},
  {place: 'data', word: 'Data', pages: ['data', 'issues', 'inputs']},
  {place: 'settings', word: 'workbench.group.system', pages: ['settings', 'upgrade', 'storage', 'advanced', 'kit']},
];
const DOCK_WORDS = {overview: 'workbench.nav.overview', 'portfolio-studies': 'workbench.nav.backtests', factor: 'workbench.nav.factors', alpha: 'workbench.nav.models', 'alpha-compare': 'workbench.nav.compare', requests: 'workbench.nav.record', evaluation: 'workbench.nav.evaluation', experience: 'workbench.nav.experience', members: 'workbench.nav.team', plugins: 'plugins.label.title', strategies: 'workbench.nav.strategies', portfolio: 'workbench.nav.holdings', changes: 'workbench.nav.changes', evidence: 'workbench.nav.risks', report: 'workbench.nav.report',
  data: 'workbench.page.data', compare: 'workbench.page.compare', 'team-committee': 'workbench.page.team_committee', 'evidence-stream': 'workbench.page.evidence_stream', books: 'workbench.page.books', 'work-counts': 'workbench.page.work_counts', 'tool-counts': 'workbench.page.tool_counts', 'evidence-reading': 'workbench.page.evidence_reading', handoff: 'workbench.page.handoff',
  kit: 'workbench.page.kit', lab: 'workbench.page.lab', foundation: 'workbench.page.foundation', 'feature-research': 'workbench.page.feature_research', advanced: 'workbench.page.advanced', history: 'workbench.page.history', goal: 'workbench.page.goal', 'goal-conversation': 'workbench.page.goal_conversation', 'goal-results': 'workbench.page.goal_results', team: 'workbench.page.team', 'team-outputs': 'workbench.page.team_outputs', storage: 'workbench.page.storage'};
for (const {id, after, icon: ic, word} of TOOL_PAGES) {
  const rows = SIDE.map(([, all]) => all).find((all) => all.some(([key]) => key === after));
  rows.splice(rows.findIndex(([key]) => key === after) + 1, 0, [id, ic]);
  PAGE_GROUPS.push({place: id, word: PAGE_GROUPS.find(({place}) => place === after).word, pages: [id]});
  DOCK_WORDS[id] = word;
}
const DOCK_PARTS = {advanced: '#governance'}; // a row whose page is a section of another: the address opens there
const GROUP_OF = {};
for (const item of PAGE_GROUPS) for (const page of item.pages) GROUP_OF[page] = item;
/* Param names the addressed object; keep retains a list view on an object, and also adds pages without their own tab.
 * The path names the selected tab. */
const PAGE_TABS = {'team-sessions': {tabs: ['team', 'team-committee', 'team-participants', 'team-outputs', 'team-evidence'], param: 'team'},
  requests: {tabs: ['requests', 'work-counts'], words: {requests: 'workbench.nav.record'}},
  plugins: {tabs: ['plugins', 'tool-counts']},
  goals: {tabs: ['goal', 'goal-conversation', 'goal-results'], param: 'goal'},
  factor: {tabs: ['factor', 'feature-research'], words: {factor: 'Experiments'}},
  'alpha-compare': {tabs: ['alpha-compare', 'compare'], keep: ['alpha-compare', 'compare'], words: {'alpha-compare': 'workbench.page.alpha', compare: 'workbench.page.portfolio_studies'}},
  data: {tabs: ['data', 'inputs'], also: ['issues'], keep: ['data'], rows: true}}; // the list at Data's left opens the others, so no strip repeats them; its update Task leaves it Data
const FOLDER_OF = {};
for (const [list, set] of Object.entries(PAGE_TABS)) for (const page of [...set.tabs, ...(set.also || [])]) if (page !== list) FOLDER_OF[page] = list;
const OBJECT_FOLDERS = new Set(Object.keys(PAGE_TABS).filter((list) => PAGE_TABS[list].param)); // an object's folders, as against a list's views
const folderOfObject = (page) => OBJECT_FOLDERS.has(FOLDER_OF[page]);
const pageWord = (page) => ROUTES[page]?.[1] || page;
const dockWord = (page) => DOCK_WORDS[page] || pageWord(page);
/* The page in view, by the entry that opened it; the review's desk is one page, whichever of its parts is open. */
const placeWord = () => dockWord(onDesk() ? 'evidence-reading' : app.page);
/* Text size scales the product itself because an embedded host pane may not zoom. */
const ZOOM_STEPS = [80, 90, 100, 110, 125, 150, 175];

/* One owner holds the navigation, the page's head, the detail layer and the text scale, so an embedded pane needs no host
 * zoom. The navigation stands at the window's right, a rail of icons in a narrow window: the sheet alone decides which. A
 * detail narrows only its hosting list and otherwise floats. */
const Window = (() => {
  const PANE_WIDTH = BREAKPOINTS.window.pane;
  const S = {inspector: null, inspectorReturn: null, sidePainted: '', topPainted: ''};
  const cmdK = () => (/Mac|iPhone|iPad/.test(navigator.platform) ? '⌘ K' : 'Ctrl K');
  const rest = () => $('#rest');

  const pane = () => matchMedia(`(width < ${PANE_WIDTH}px)`).matches; // the pane: the detail is a layer over the lane -- when the sheet draws it as one (its media query reads the viewport, not the text size's scale: at 125 % of 1100 the scaled 880 inerted a lane the sheet drew beside a floating detail)

  /* ---- the rows ---- */
  // the page whose row is current: the list an object was opened from
  const part = () => { const asked = hashParams().get('page') || ''; return DOCK_PARTS[asked] && asked !== app.page ? asked : ''; };
  const here = () => viaPage() || part() || app.page;
  /* The one rule of a row: the first page and those of a day carry what the page on screen names of one
   * (`LiveToday.dayNamed`: the date, the book, its update, the review) and leave the rest to the Host, which they ask. A
   * day read before is never taken for it. Every other row opens its own page. */
  const OF_A_TOOL = new Set(TOOL_PAGES.map((x) => x.id)), DAY = new Set(['overview', 'portfolio', 'changes', 'evidence', ...OF_A_TOOL]);
  function entryUrlOf(key) {
    if (!DAY.has(key)) return railUrl(key);
    const {selector, publication, ...of} = LiveToday.dayNamed(), day = {...of, performance: !of.strategy && (of.date || of.forward_update || of.book) ? 'forward' : '', session: ''};
    if (['portfolio', 'changes'].includes(key)) return routeUrl('portfolio', {...(DATA_PAGES.has(app.page) ? {} : day), list: key === 'changes' ? 'changes' : ''}); // the group's own rows keep a replayed day too
    if (OF_A_TOOL.has(key)) return routeUrl(key, day);
    if (key === 'overview' || !selector) return routeUrl('overview', {...day, ...(key === 'overview' ? {} : {open: 'review'})});
    return routeUrl('evidence', DayReport.at(selector, publication).extra);
  }
  function entryNow() {
    const at = here();
    if (at === 'alpha-compare' && hashParams().get('kind') === 'strategies') return 'strategies'; // where they were ticked
    return at === 'portfolio' && hashParams().get('list') === 'changes' ? 'changes' : GROUP_OF[at]?.place || 'overview';
  }
  /* The companies this workspace studies, as its preparation records them: the Dow's stand in the S&P 500, so the name says
   * the other two and the pointer all three. None where no list is chosen: its sources are then those a first use would read. */
  const SP500 = 'workbench.list.sp500', DOW30 = 'workbench.list.dow30', LISTS = [[SP500, /^SP500:/], ['workbench.list.nasdaq100', /^NASDAQ100:|Nasdaq-100/], [DOW30, /^DJIA:/]];
  function listsNow() {
    const chosen = Data.workspaceFacts()?.research_context?.preparation, sources = chosen?.status === 'INITIALIZATION_REQUIRED' ? [] : chosen?.sources || [], all = LISTS.filter(([, one]) => sources.some((x) => one.test(x))).map(([key]) => key);
    return {name: all.filter((key) => key !== DOW30 || !all.includes(SP500)).map((key) => t(key)).join(' + '), all: all.map((key) => t(key)).join(I18N.zh ? '、' : ', ')};
  }
  function productMenu() {
    const zoom = zoomLevel();
    const language = html`<div class="menu-row menu-static" role="presentation">${icon('globe')}<span class="menu-word">${t('Language')}</span><span class="ui-segments menu-segments" role="group" aria-label="${t('Language')}">${segBtn('EN', 'locale-set', 'en', I18N.locale !== 'zh-CN', html``)}${segBtn('中文', 'locale-set', 'zh-CN', I18N.locale === 'zh-CN', html``)}</span></div>`;
    const dark = effectiveTheme() === 'dark';
    const rows = html`${menuRow({ic: 'search', action: 'quick-open', word: t('Search'), note: cmdK()})}${menuRow({ic: 'keyboard', action: 'shortcuts', word: t('Keyboard shortcuts'), note: '?'})}${menuRow({ic: dark ? 'sun' : 'moon', action: 'appearance', word: t(dark ? 'Switch to Light' : 'Switch to Dark')})}${language}<div class="menu-row menu-static" role="presentation">${icon('edit')}<span class="menu-word">${t('Text size')}</span><span class="menu-note zoom-note">${zoom} %</span>${btnAttrs('−', 'zoom-step', '-1', 'icon-btn zoom-step', html`data-stay aria-label="${t('Smaller text')}" data-tip="${t('Smaller text')}" data-tip-key="Ctrl −"`)}${btnAttrs('+', 'zoom-step', '1', 'icon-btn zoom-step', html`data-stay aria-label="${t('Larger text')}" data-tip="${t('Larger text')}" data-tip-key="Ctrl ="`)}</div>${menuRow({ic: 'info', action: 'about', word: t('About')})}`;
    return html`<span class="side-anchor-wrap" data-anchor="product">${btnAttrs(html`<span class="side-mark">${mark()}</span><span class="side-anchor-name">AlphaLattice</span>`, 'product-menu', '', 'side-anchor', html`aria-haspopup="menu" aria-expanded="false" aria-label="AlphaLattice"`)}<div class="menu" role="menu" aria-label="AlphaLattice" hidden>${rows}</div></span>`;
  }
  function sideMenu(anchor) {
    const wrap = $(`#side [data-anchor="${anchor}"]`), pop = wrap?.querySelector('.menu'), trigger = wrap?.querySelector('[aria-haspopup]');
    return pop ? {wrap, pop, trigger} : null;
  }
  function toggleProduct() {
    const m = sideMenu('product');
    if (!m) return false;
    const {wrap, pop, trigger} = m;
    const note = pop.querySelector('.zoom-note'); if (note) note.textContent = zoomLevel() + ' %';
    toggleMenu(pop, trigger, {root: wrap});
    return true;
  }
  const PLACED = new Set(SIDE.flatMap(([, rows]) => rows.map(([key]) => key)).filter((key) => ROUTES[key]));
  /* Unchanged markup leaves its rows, hover and focus in place; an open menu keeps its anchor until it closes. */
  function renderSide() {
    const side = $('#side');
    if (!side) return;
    document.title = titleText(); // the window's title leads with what needs you (seen from another tab too)
    const at = entryNow();
    if (PLACED.has(at) && readPreference('entry') !== at) savePreference('entry', at); // the next page opens where this one was left
    if (side.querySelector('.menu:not([hidden]):not([data-leaving])')) return;
    const markup = markupOf(sideMarkup(at)); // the memo compares the painted markup
    if (markup === S.sidePainted) return syncRoutes();
    S.sidePainted = markup;
    side.innerHTML = markup;
  }
  function sideMarkup(at) {
    const {name, all} = listsNow(), own = here() === at || at === 'changes';
    const row = ([key, ic]) => html`<a class="side-row" href="${entryUrlOf(key)}" data-entry="${key}" data-tip="@overflow"${key === at ? html` aria-current="${own ? 'page' : 'true'}"` : ''}>${icon(ic)}<span>${t(dockWord(key))}</span></a>`;
    const list = name || Data.workspaceStatus === 'loading' ? html`<p class="side-list" data-tip="${all}" tabindex="0">${name}</p>` : '';
    return html`<div class="side-head">${productMenu()}${list}</div><nav class="side-rows" aria-label="${t('Pages')}">${SIDE.map(([word, rows]) => html`${word ? html`<h2 class="side-title">${t(word)}</h2>` : ''}${rows.map(row)}`)}</nav><nav class="side-foot" aria-label="${t('workbench.group.system')}">${SIDE_FOOT.map(row)}</nav>`;
  }

  /* ---- the page's head: where it stands, and at the end its day, its state and what a reader does with it ---- */
  // the list an object was opened from, where it is not its home's (a version opened from Storage & retention)
  const viaPage = () => { const v = routeObjectId() ? hashParams().get('via') || '' : ''; return v && v !== app.page && (GROUP_OF[v] || FOLDER_OF[v]) ? v : ''; };
  /* Where the page stands: the list of companies, the row it belongs to, and its own name where it is not that row's page. An
   * object says its name in the page itself, so its path ends at the list it is one of; a page that names itself so is under the
   * list of companies, which leads back to the first page. */
  function pathNow() {
    const at = entryNow(), asked = part(), row = t(dockWord(at)), own = at === 'changes' ? row : t(asked ? dockWord(asked) : placeWord());
    if ($('#main .object-header.is-place')) { const {name, all} = listsNow(); return html`<a class="top-title" href="${entryUrlOf('overview')}" data-tip="${all}">${name || t(dockWord('overview'))}</a>`; }
    const steps = [...(own === row ? [] : [[row, entryUrlOf(at)]]), [own, $('#main .object-header h1') ? listUrl(app.page) : '']], {name, all} = listsNow();
    return html`${name ? html`<span class="top-scope" data-tip="${all}" tabindex="0">${name}</span>${icon('chevron')}` : ''}${steps.map(([word, to], i) => { const cls = i === steps.length - 1 ? 'top-title' : ''; return html`${i ? icon('chevron') : ''}${to ? html`<a class="${cls}" href="${to}">${word}</a>` : html`<h1 class="${cls}">${word}</h1>`}`; })}`;
  }
  function renderTop() {
    const top = $('#top');
    if (!top) return;
    top.innerHTML = html`<div class="top-path"></div><span class="top-state"></span><span class="top-actions"></span>`;
    const notice = $('#pageNotice');
    if (notice && Data.example) { notice.hidden = false; notice.innerHTML = html`<b>${t('workbench.example.name')} ${Data.example.days[I18N.zh ? 'zh' : 'en']}</b> ${t('workbench.example.note')}`; }
    S.topPainted = '';
    syncPageTop(); // a redrawn head takes the page's name and state again
  }
  /* What came while the reader was elsewhere: the report is ready. A Task that runs, or is on its way, is Record's. */
  const news = () => html`${typeof Shown !== 'undefined' ? Shown.line() : ''}${typeof LiveActivity !== 'undefined' && LiveActivity.reportReady?.() ? btn(html`${icon('file')}${t('workbench.report.ready')}`, 'day-report-ready', '', 'text-btn') : ''}`;
  function runs() {
    const n = Data.workspaceStatus === 'ready' ? Data.tasks().filter((x) => stateMoving(x.lifecycle)).length : 0;
    return n ? html`<a class="top-runs" href="${railUrl('requests')}"><i aria-hidden="true"></i>${t('workbench.nav.running', {n: count(n)})}</a>` : '';
  }
  function syncPageTop() {
    const main = $('#main'), top = $('#top'), slot = top?.querySelector('.top-actions');
    if (!main || !slot) return;
    const said = (name) => main.querySelector(`template.page-${name}`)?.innerHTML.trim() || '';
    const info = main.querySelector('template.page-info')?.content.textContent.replace(/\s+/g, ' ').trim() || '', state = said('state'), menu = said('menu');
    const path = markupOf(pathNow()), verbs = markupOf(html`${info ? html`<span class="top-info" tabindex="0" role="img" aria-label="${info}" data-tip="${info}">${icon('info')}</span>` : ''}${runs()}${raw(said('actions'))}${menu ? html`<span class="top-menu">${raw(menu)}</span>` : ''}${news()}`);
    const markup = [path, state, verbs].join('|');
    if (S.topPainted === markup) return;
    S.topPainted = markup;
    top.querySelector('.top-path').innerHTML = path;
    top.querySelector('.top-state').innerHTML = state;
    slot.innerHTML = verbs;
    if (typeof Controls !== 'undefined') Controls.sync(top);
  }

  /* A detail stands over the sheet at its right edge and moves no content; a list may draw its own (`hostOf`).
   * by = [action, value] survives body changes, identifying the opening press for its toggle and row mark. */
  const hostOf = (mode) => $(`#main [data-detail-host~="${mode}"]`);
  function detailHeadMarkup(x = S.inspector) {
    if (!x) return '';
    const tabRow = x.tabs && x.tabs.length ? tabStrip(t('Panel'), x.tabs.map((y) => ({word: y.word, action: 'inspector-tab', value: y.key, on: y.on, cls: 'inspector-tab'})), 'inspector-tabs') : '';
    // the body between two marks: a repaint of the list beside it that changes nothing but the body
    // (painted in place, `setInspectorBody`) replaces nothing (the router compares without it)
    return html`<header class="reading-pane-head detail-head"><div class="detail-head-row">${x.lead || ''}<div>${x.kind ? html`<p class="caption detail-kind">${x.kind}</p>` : ''}<h2 id="inspectorTitle">${x.title}</h2></div>${x.facts || ''}${x.tools || ''}${btnAttrs(icon('close'), 'inspector-close', '', x.mode === 'thing' ? 'icon-btn compact' : 'icon-btn', html`aria-label="${t('Close')}" data-tip="${t('Close')}"`)}</div>${tabRow}${x.under || ''}</header>`;
  }
  function detailMarkup(x = S.inspector) {
    return x ? html`${backMarkup()}${detailHeadMarkup(x)}<div class="reading-pane-body"><!--detail-body-->${x.body}<!--/detail-body--></div>` : '';
  }
  // What a list's split draws beside the list while the window's detail is one of the modes it hosts.
  function detailPane(modes) {
    const x = S.inspector;
    if (!x || ![].concat(modes).includes(x.mode)) return '';
    return html`<aside class="reading-pane window-detail" id="windowDetail" data-layer="detail" data-mode="${x.mode}" data-by="${x.by ? x.by.join(' ') : ''}" tabindex="-1" aria-labelledby="inspectorTitle">${detailMarkup(x)}</aside>`;
  }
  const detailEl = () => $('#main .window-detail') || (S.inspector && !$('#inspector')?.hidden ? $('#inspector') : null);
  // The detail drawn where it stands: beside its list (the page repaints with it) or over the lane.
  function paintDetail() {
    const shell = $('#inspector');
    if (!shell) return null;
    const hosted = Boolean(S.inspector) && Boolean(hostOf(S.inspector.mode));
    if (S.inspector) S.inspector.hosted = hosted;
    if (hosted || $('#main .window-detail')) { if (typeof patchMain === 'function') patchMain(); }
    if (hosted) { shell.hidden = true; delete shell.dataset.open; delete shell.dataset.mode; shell.innerHTML = ''; return $('#main .window-detail'); }
    cancelLeave(shell);
    shell.dataset.mode = S.inspector.mode;
    shell.innerHTML = detailMarkup();
    shell.setAttribute('aria-labelledby', 'inspectorTitle');
    shell.hidden = false;
    shell.dataset.open = 'true';
    return shell;
  }
  function openInspector({mode, title, kind = '', body, onClose = null, tabs = null, lead = '', facts = '', tools = '', under = '', by = null, readHeader = null}) { // `lead` stands before the name, `facts` after it, `under` below the row
    if (!$('#inspector')) return false;
    const from = document.activeElement, shown = detailEl();
    if (!S.inspector || (from && from !== document.body && !shown?.contains(from))) S.inspectorReturn = from; // the latest opener, not the first
    if (S.inspector?.onClose && S.inspector.mode !== mode) S.inspector.onClose({nextMode: mode});
    S.inspector = {mode, title, kind, body, tabs, lead, facts, tools, under, onClose, readHeader, locale: I18N.locale, by: by ? [String(by[0]), String(by[1] ?? '')] : S.inspector?.by || null};
    const el = paintDetail();
    syncFrame();
    renderTop();
    if (el) { markScrollEdges(el); el.focus({preventScroll: true}); }
    markDetail();
    return true;
  }
  // A language repaint reads only the open header's words, never reopens or rereads its owner.
  function refreshInspectorHeader() {
    const x = S.inspector;
    if (!x?.readHeader) return;
    const next = x.readHeader(), locale = I18N.locale;
    if (JSON.stringify([x.title, x.kind, x.tabs, x.locale]) === JSON.stringify([next.title, next.kind, next.tabs ?? null, locale])) return;
    drawHeader({...next, locale});
  }
  function drawHeader(next) {
    const x = Object.assign(S.inspector, next);
    const el = detailEl(), head = el?.querySelector('.detail-head');
    if (!head) return;
    const saved = preserveSurface(el), template = document.createElement('template');
    template.innerHTML = detailHeadMarkup(x);
    head.replaceWith(template.content);
    const back = el.querySelector('[data-action="detail-back"]');
    if (back) { template.innerHTML = backMarkup(); back.replaceWith(template.content); }
    restoreSurface(saved, {scroll: false});
  }
  /* The open detail said again: its head and its body, its place and its focus kept. */
  function redrawInspector(head, body) {
    if (!S.inspector) return;
    const el = detailEl(), saved = el && preserveSurface(el);
    drawHeader(head);
    setInspectorBody(body);
    if (saved) restoreSurface(saved, {scroll: false});
  }
  function setInspectorBody(body, {keepScroll = true} = {}) {
    if (!S.inspector) return;
    S.inspector.body = body; // a repaint of the hosting list draws the body it holds now
    const el = detailEl(), host = el?.querySelector('.reading-pane-body');
    if (!host) return;
    const top = keepScroll ? host.scrollTop : 0;
    const lefts = [...host.querySelectorAll('.table-scroll')].map((x) => x.scrollLeft); // a repaint keeps each rolling table's place
    host.innerHTML = html`${body}`;
    host.scrollTop = top;
    [...host.querySelectorAll('.table-scroll')].forEach((x, i) => { if (lefts[i]) x.scrollLeft = lefts[i]; });
    markScrollEdges(host);
  }
  function closeInspector(restore = true, context = {}) {
    clearDetailTrail();
    if (!S.inspector) return false;
    const shell = $('#inspector'), was = S.inspector, old = S.inspectorReturn, hosted = Boolean($('#main .window-detail'));
    S.inspector = null; S.inspectorReturn = null;
    syncFrame();
    renderTop();
    if (was.onClose) was.onClose(context);
    if (hosted && typeof patchMain === 'function') patchMain(); // the list takes its width back
    markDetail();
    if (restore) returnFocus(old);
    if (shell && !shell.hidden) leave(shell, () => {
      shell.hidden = true;
      delete shell.dataset.open;
      delete shell.dataset.mode;
      shell.innerHTML = '';
    });
    return true;
  }
  function toggleInspector() {
    if (S.inspector) return closeInspector(true);
    return Inspect.openPanel();
  }
  const inspectorOpen = () => Boolean(S.inspector);
  const inspectorMode = () => S.inspector?.mode || null;
  // The press that opened the detail in view: the window's column, else the lane's reading.
  function detailBy() {
    if (S.inspector) return S.inspector.by;
    const pane = $('#main .reading-pane[data-by-action]');
    return pane ? [pane.dataset.byAction, pane.dataset.byValue || ''] : null;
  }
  const detailOpen = () => Boolean(S.inspector) || Boolean($('#main .reading-pane'));
  const openedBy = (action, value) => { const by = detailBy(); return Boolean(by) && by[0] === action && by[1] === String(value ?? ''); };
  /* ---- a detail's levels (LS5; the user, 2026-09-26: 这种多层的悬浮box, 需要有回退到上一层的按钮) ----
   * A press inside an open detail that opens another object in it goes one level down: the level it
   * left -- the press that opened it and its title -- is kept, and the head offers `‹ <that title>`,
   * which presses that level's own opener again. A detail opened from the page starts with no level
   * above it; a closed one keeps none. The dispatcher marks each press (`trailMark`) and settles the
   * levels once the press has painted (`trailAfter`). */
  const Trail = {levels: [], inside: false, back: false};
  function clearDetailTrail() { Trail.levels = []; Trail.inside = false; Trail.back = false; }
  const detailTitle = () => (detailEl() || $('#main .reading-pane'))?.querySelector('.reading-pane-head h2')?.textContent.replace(/\s+/g, ' ').trim() || '';
  const notePress = (el) => { Trail.inside = Boolean(el?.closest?.('[data-layer="detail"]')); };
  function trailMark() { const by = detailBy(), title = detailTitle(); const readHeader = S.inspector?.readHeader || (() => ({title: [...$$('#main .reading-pane[data-by-action]')].find(el => el.dataset.byAction === by?.[0] && el.dataset.byValue === by?.[1])?.querySelector('.reading-pane-head h2')?.textContent.trim() || title})); const mark = {by, title, readHeader, inside: Trail.inside}; Trail.inside = false; return mark; }
  function trailAfter(mark) {
    const now = detailBy(), before = Trail.levels.length;
    if (!now) Trail.levels = [];
    else if (Trail.back) Trail.back = false;
    else if (mark.by && mark.by.join('\n') === now.join('\n')) return; // the same level, repainted
    else if (mark.inside && mark.by) Trail.levels.push({by: mark.by, title: mark.title, readHeader: mark.readHeader});
    else Trail.levels = [];
    if (now && Trail.levels.length !== before) repaintDetail(); // the head painted before its level was known
  }
  const backTo = () => (detailOpen() ? Trail.levels.at(-1) || null : null);
  function back() { const level = Trail.levels.pop(); if (!level) return; Trail.back = true; return dispatchAction(level.by[0], level.by[1]); }
  // the way up as the card's hidden tab (readingPane, detailMarkup draw it first in the card): a bare glyph in the
  // card's left inset beside its head, out of sight until the card is under the pointer (the user, 2026-09-26: 就一个
  // <- 就够了; 回退, 能做成左侧隐藏的悬浮标); the level it goes to is its tip
  const backMarkup = () => { const level = backTo(); return level ? btnAttrs(icon('back'), 'detail-back', '', 'icon-btn detail-back detail-back-tab', html`aria-label="${t('Back to {name}', {name: level.readHeader?.().title || level.title})}" data-tip="${t('Back to {name}', {name: level.readHeader?.().title || level.title})}"`) : ''; };
  const repaintDetail = () => { if (S.inspector) paintDetail(); else if (typeof patchMain === 'function') patchMain(); };
  function closeDetail() {
    clearDetailTrail();
    if (S.inspector) return closeInspector(true);
    const close = $('#main .reading-pane .reading-pane-head [data-action]');
    if (close) dispatchAction(close.dataset.action, close.dataset.value);
    return Boolean(close);
  }
  // The row of the press that opened the detail carries the mark (`aria-current`) while it is open
  // and not after; an opener outside a row (a head's (i)) says it is expanded. A repaint marks it
  // again (the router calls this after every paint).
  function markDetail() {
    const by = detailBy(), key = by ? JSON.stringify(by) : '';
    for (const el of document.querySelectorAll('#main [data-detail-mark]')) if (el.dataset.detailMark !== key) { el.removeAttribute(el.matches('tr, .list-row') ? 'aria-current' : 'aria-expanded'); el.removeAttribute('data-detail-mark'); }
    if (S.focusBack && !$('#main .reading-pane')) { const el = openerOf(S.focusBack); S.focusBack = null; if (el) Geometry.focusQuietly(el); }
    if (!by) return;
    for (const b of document.querySelectorAll('#main [data-action]')) {
      if (b.dataset.action !== by[0] || (b.dataset.value || '') !== by[1] || b.closest('[data-layer="detail"]')) continue;
      const row = b.closest('tr, .list-row');
      if (row && row.getAttribute('aria-current') !== 'true') { row.setAttribute('aria-current', 'true'); row.dataset.detailMark = key; }
      else if (!row && !b.hasAttribute('aria-expanded')) { b.setAttribute('aria-expanded', 'true'); b.dataset.detailMark = key; }
    }
  }
  // Closing returns the focus to the opener: the element itself, or its successor after a repaint;
  // a lane reading closes by a repaint (or a Back), so its owner names the press for the paint after.
  const openerOf = (by) => [...document.querySelectorAll('#main [data-action]')].find((x) => x.dataset.action === by[0] && (x.dataset.value || '') === (by[1] || '') && x.getClientRects().length && !x.closest('[data-layer="detail"]')) || null;
  function returnFocus(old) {
    const el = old?.isConnected ? old : old?.dataset?.action ? openerOf([old.dataset.action, old.dataset.value || '']) : null;
    if (el) Geometry.focusQuietly(el);
  }
  function focusAfterPaint(by) { S.focusBack = by; }
  const inspectorTitle = () => $('#inspectorTitle')?.textContent || '';

  /* ---- text size ---- */
  const zoomLevel = () => { const z = Number(readPreference('zoom')); return ZOOM_STEPS.includes(z) ? z : 100; };
  // Viewport lengths divide by the product scale because CSS zoom does not scale them.
  function applyZoom(pct) { const el = document.documentElement; el.style.zoom = pct === 100 ? '' : String(pct / 100); el.style.setProperty('--zoom', String(pct / 100)); }
  function setZoom(pct) {
    const next = ZOOM_STEPS.includes(Number(pct)) ? Number(pct) : 100;
    savePreference('zoom', next);
    applyZoom(next);
    $$('.zoom-note').forEach((el) => { el.textContent = next + ' %'; });
    notify('Text size {n} %', {n: next});
    syncLayout();
    repaintSettings();
    markScrollEdges(); // the text size moved every measured place (a strip's fit, a list's empty state, a table's roll); a zoom fires no resize
  }
  const stepZoom = (dir) => setZoom(ZOOM_STEPS[Math.max(0, Math.min(ZOOM_STEPS.length - 1, ZOOM_STEPS.indexOf(zoomLevel()) + Number(dir)))]);

  /* ---- the frame's attributes ---- */
  function syncFrame() {
    if (typeof DayReport !== 'undefined') DayReport.dress(); // the framed report keeps this width's side padding
    syncPageTop();
    const r = rest();
    if (r) r.dataset.inspector = S.inspector ? 'open' : 'closed';
    const main = $('#main'); if (main) main.inert = Boolean(S.inspector) && pane() && !S.inspector.hosted; // the lane waits under the layer (a detail its list hosts is the layer inside it)
  }
  /* The page has lost its Host: one line over what it still shows, with the sentence to say to the agent beside it. */
  function syncHost() {
    const line = $('#hostLine');
    if (!line) return;
    line.hidden = !Data.lost;
    line.innerHTML = Data.lost ? html`${icon('info')}<span>${t('local_web.service_ended')}</span>${btn(html`${icon('copy')}${t('Copy')}`, 'copy-text', t('local_web.open_again'), 'button compact')}` : '';
  }
  // a width or a scale moves the detail between a layer and a column, and changes how many of its words a table has room for
  const syncLayout = () => { syncFrame(); DataTable.fit(); };
  /* The mounted entries follow the reader's current context: a page's in-place repaint replaces
   * sections of `#main` only, and a full render builds the side before the page records what it
   * shows, so the rows already on screen are re-addressed from the same `routeUrl` that made
   * them -- an href is what a click, a copy or a middle-click opens, and it must name the
   * reader's current session, participant and exchange. Attributes only: nothing is redrawn. */
  function syncRoutes() {
    for (const a of document.querySelectorAll('#side a[data-entry]')) {
      const href = entryUrlOf(a.dataset.entry);
      if (a.getAttribute('href') !== href) a.setAttribute('href', href);
    }
  }
  function render() {
    localizeChrome();
    syncHost();
    renderSide();
    renderTop();
    syncFrame();
  }
  function afterRender() {
    refreshInspectorHeader();
    document.body.classList.toggle('focus-mode', Inspect.focus);
    renderSide(); // a page that moved while it painted (Conversation without a session opens Sessions) moves the dock's current row with it; memoised, free when unchanged
    renderTop(); // the page has painted: its head names the object the top row says
    syncFrame();
    syncRoutes(); // the page has rendered and recorded what it shows; the side was built before it
    markScrollEdges();
    Board.markCut(); DataTable.fit();
    openPart();
  }
  // the section such a row names comes to the top, and stays there while what stands above it is still
  // being drawn, until the reader moves; two frames, since a render puts the reader's place back in the first
  function openPart() {
    const asked = part() || hashParams().get('part') || '';
    if (S.part?.asked !== asked) S.part = asked ? {asked, y: 0} : null;
    if (!S.part) return;
    requestAnimationFrame(() => requestAnimationFrame(() => {
      const at = S.part && $(DOCK_PARTS[S.part.asked] || `#main [data-part="${S.part.asked}"]`);
      for (let fold = at?.closest('details'); fold; fold = fold.parentElement.closest('details')) fold.open = true;
      if (!at || Math.abs(lanePlace().y - S.part.y) > 1) return;
      at.scrollIntoView({block: 'start', behavior: 'instant'});
      S.part.y = lanePlace().y;
    }));
  }
  /* A page change closes the inspector: a body belongs to the page it was opened on. */
  function onNavigate(pageChanged) {
    if (pageChanged) closeInspector(false);
  }
  async function about() {
    if (!Settings.version()) await Settings.readUpgrade(); // the version is the settings' own reading
    openDialog('AlphaLattice', t('About'), html`${kv([[t('Version'), Settings.version()], [t('Workspace'), Data.workspaceName()]])}<p class="caption">${t('workbench.page.about_line')}</p>`, '');
  }
  const OWN = {'product-menu': toggleProduct, 'inspector-toggle': toggleInspector, 'zoom-step': stepZoom, 'zoom-set': setZoom, about};
  function hotkeys(e) {
    if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || !['=', '+', '-', '_', '0', ']'].includes(e.key)) return false;
    e.preventDefault();
    if (e.key === ']') toggleInspector();
    else if (e.key === '0') setZoom(100);
    else stepZoom(e.key === '=' || e.key === '+' ? 1 : -1);
    return true;
  }
  // A preference changed on Settings repaints that page so its rows show the new value.
  const repaintSettings = () => { if (S.repaint && (app.page === 'settings' || app.page === 'advanced')) S.repaint(); };
  function bind(repaint = null) {
    S.repaint = repaint;
    Object.assign(ACTIONS, OWN);
    applyZoom(zoomLevel());
    let resizeTimer;
    addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(syncLayout, 60); });
  }
  /* The static chrome is authored in English in shell.html; `data-i18n` names the text and
     attributes that follow the interface language. The English source is read once. */
  let chrome = null;
  function localizeChrome() {
    if (!chrome) {
      chrome = $$('[data-i18n]').map((el) => {
        const parts = el.dataset.i18n.split(' ');
        const texts = parts.includes('text') ? [...el.childNodes].filter((n) => n.nodeType === 3 && n.nodeValue.trim()).map((n) => [n, n.nodeValue]) : [];
        const attrs = parts.filter((p) => p !== 'text').map((p) => [p, el.getAttribute(p)]);
        return {el, texts, attrs};
      });
    }
    for (const {el, texts, attrs} of chrome) {
      for (const [node, en] of texts) node.nodeValue = t(en);
      for (const [attr, en] of attrs) el.setAttribute(attr, t(en));
    }
  }
  /* Tabs share one row under the head for an object's folders or the list's views; addressed objects keep allowed views.
   * Each count comes from its own owner. */
  const TAB_COUNT = {team: () => LiveTeam.counts?.().exchanges, 'team-participants': () => LiveTeam.counts?.().participants, 'team-evidence': () => LiveTeam.counts?.().observations, inputs: () => (Data.inputs() || []).length, alpha: () => (Data.experiments() || []).filter((v) => v.kind === 'alpha.model-development').length}; // a tab counts its objects where the owner records them
  function pageTabs() {
    const list = FOLDER_OF[app.page] || (PAGE_TABS[app.page] ? app.page : ''), set = PAGE_TABS[list];
    if (!set || set.rows || !set.tabs.includes(app.page)) return '';
    if (set.param ? !hashParams().get(set.param) : routeObjectId() && !set.keep?.includes(app.page)) return '';
    const place = dockWord(list);
    const counted = (page) => { const n = TAB_COUNT[page]?.(); return typeof n === 'number' ? count(n) : ''; }; // a tab with nothing says 0 (a review, 2026-09-24)
    return tabStrip(t(place), set.tabs.filter(page => page !== 'team-committee' || page === app.page || LiveTeam.hasCommittee?.()).map((page) => ({word: t(set.words?.[page] || pageWord(page)), on: page === app.page, action: 'go', value: page, count: counted(page)})), 'page-tabs');
  }
  const leftAt = () => { const key = readPreference('entry'); return PLACED.has(key) ? key : 'overview'; };
  return {entryUrlOf, leftAt, listsNow, render, afterRender, renderSide, renderTop, syncHost, syncFrame, syncRoutes, pageTabs, openInspector, detailPane, inspectorTitle, setInspectorBody, redrawInspector, refreshInspectorHeader, closeInspector, toggleInspector, inspectorOpen, inspectorMode, detailOpen, openedBy, closeDetail, clearDetailTrail, markDetail, notePress, trailMark, trailAfter, backTo, back, backMarkup, returnFocus, focusAfterPaint, onNavigate, bind, pane, zoomLevel, setZoom, stepZoom, toggleProduct, about, hotkeys};
})();

/* Remember how the open dialog was produced so a language switch can rebuild it in place. */
const Dialog = (() => {
  let current = null;
  let parents = [];
  function remember(open, detail = false) {
    if (!detail) parents = [];
    current = open;
  }
  // Read-only documents share the chassis without ending the decision underneath it.
  function suspend() {
    const d = $('#dialog');
    if (!d.open) return false;
    parents.push({nodes: [...d.childNodes], cls: d.className, label: d.getAttribute('aria-label'),
      scroll: d.scrollTop, bodyScroll: d.querySelector('.dialog-body')?.scrollTop || 0,
      focus: document.activeElement, current});
    return true;
  }
  function restore() {
    const d = $('#dialog'), parent = parents.pop();
    if (!d.open || !parent) return false;
    cancelLeave(d);
    d.replaceChildren(...parent.nodes);
    d.className = parent.cls;
    if (parent.label === null) d.removeAttribute('aria-label');
    else d.setAttribute('aria-label', parent.label);
    current = parent.current;
    d.scrollTop = parent.scroll;
    const body = d.querySelector('.dialog-body');
    if (body) body.scrollTop = parent.bodyScroll;
    document.body.classList.add('modal-open');
    Controls.sync(d);
    if (parent.focus?.isConnected) parent.focus.focus({preventScroll: true});
    return true;
  }
  function rerender() {
    const d = $('#dialog');
    if (!d.open || !current) return;
    const values = new Map($$('input,select,textarea', d).filter((x) => x.id).map((x) => [x.id, x.type === 'checkbox' ? x.checked : x.value]));
    const scroll = d.querySelector('.dialog-body')?.scrollTop || 0;
    current();
    for (const [id, value] of values) {
      const el = document.getElementById(id);
      if (!el || !d.contains(el)) continue;
      if (el.type === 'checkbox') el.checked = value;
      else el.value = value;
    }
    const body = d.querySelector('.dialog-body');
    if (body) body.scrollTop = scroll;
    Controls.sync(d);
  }
  return {remember, suspend, restore, rerender, clear: () => { current = null; parents = []; }};
})();

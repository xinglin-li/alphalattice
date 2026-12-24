/* The navigation: the four places a person opens, in this order, and Settings at its foot. Every other page keeps its
 * address and stands under one of them (`place`); it is reached from there, or by the search. `DOCK_WORDS` says the
 * whole name the navigation, the path, the window's title and the page's own head share; the short word
 * (`ROUTES[page][1]`) is a tab's, read beside its object. */
const ENTRIES = [['today', 'calendar', 'workbench.page.today'], ['strategies', 'grid', 'workbench.nav.strategies'], ['review', 'approve', 'Review'], ['record', 'history', 'workbench.nav.record']];
const PAGE_GROUPS = [
  {group: 'holdings', place: 'strategies', word: 'Portfolio', pages: ['performance', 'compare', 'portfolio-studies', 'portfolio']},
  {group: 'review', place: 'review', word: 'Review', pages: ['team-committee', 'report', 'evidence-stream', 'books', 'evidence', 'evidence-reading', 'handoff']},
  {group: 'studies', place: 'strategies', word: 'Research', pages: ['strategies', 'lab', 'factor', 'models', 'foundation', 'alpha', 'risk', 'alpha-compare', 'plugins', 'feature-research', 'features', 'advanced']},
  {group: 'history', place: 'record', word: 'History', pages: ['requests', 'goals', 'tasks', 'team-sessions', 'history', 'goal', 'goal-conversation', 'goal-results', 'team', 'team-participants', 'team-outputs', 'team-evidence', 'cases']},
  {group: 'data', place: 'settings', word: 'Data', pages: ['data', 'issues', 'inputs', 'storage']},
  {group: 'system', place: 'settings', word: 'workbench.group.system', pages: ['settings', 'upgrade', 'kit']},
];
const DOCK_WORDS = {data: 'workbench.page.data', portfolio: 'workbench.page.holdings_holdings', performance: 'workbench.page.holdings_performance', compare: 'workbench.page.compare', 'portfolio-studies': 'workbench.page.portfolio_studies', 'team-committee': 'workbench.page.team_committee', report: 'workbench.page.report', 'evidence-stream': 'workbench.page.evidence_stream', books: 'workbench.page.books', evidence: 'workbench.page.evidence', 'evidence-reading': 'workbench.page.evidence_reading', handoff: 'workbench.page.handoff',
  kit: 'workbench.page.kit', strategies: 'workbench.nav.strategies', lab: 'workbench.page.lab', foundation: 'workbench.page.foundation', alpha: 'workbench.page.alpha', risk: 'workbench.page.risk', 'alpha-compare': 'workbench.page.alpha_compare', 'feature-research': 'workbench.page.feature_research', advanced: 'workbench.page.advanced', requests: 'workbench.nav.record', history: 'workbench.page.history', goal: 'workbench.page.goal', 'goal-conversation': 'workbench.page.goal_conversation', 'goal-results': 'workbench.page.goal_results', team: 'workbench.page.team', 'team-outputs': 'workbench.page.team_outputs', storage: 'workbench.page.storage'};
const DOCK_PARTS = {advanced: '#governance', issues: '#dataIssues'}; // two rows whose page is a section of another: the address opens there
const GROUP_OF = {};
for (const item of PAGE_GROUPS) for (const page of item.pages) GROUP_OF[page] = item;
/* Param names the addressed object; keep retains a list view on an object, and also adds pages without their own tab.
 * The path names the selected tab. */
const PAGE_TABS = {'team-sessions': {tabs: ['team', 'team-committee', 'team-participants', 'team-outputs', 'team-evidence'], param: 'team'},
  goals: {tabs: ['goal', 'goal-conversation', 'goal-results'], param: 'goal'},
  factor: {tabs: ['factor', 'feature-research'], words: {factor: 'Experiments'}},
  alpha: {tabs: ['alpha', 'alpha-compare', 'models'], keep: ['alpha-compare'], words: {alpha: 'Experiments'}},
  data: {tabs: ['data', 'inputs', 'storage'], also: ['issues'], words: {storage: 'workbench.page.storage'}, keep: ['data'], rows: true}}; // Data's own rows open the others, so no strip repeats them; its update Task leaves it Data
const FOLDER_OF = {};
for (const [list, set] of Object.entries(PAGE_TABS)) for (const page of [...set.tabs, ...(set.also || [])]) if (page !== list) FOLDER_OF[page] = list;
const OBJECT_FOLDERS = new Set(Object.keys(PAGE_TABS).filter((list) => PAGE_TABS[list].param)); // an object's folders, as against a list's views
const folderOfObject = (page) => OBJECT_FOLDERS.has(FOLDER_OF[page]);
const pageWord = (page) => ROUTES[page]?.[1] || page;
const dockWord = (page) => DOCK_WORDS[page] || pageWord(page);
/* The page in view, by the entry that opened it; the review's desk is one page, whichever of its parts is open. */
const placeWord = () => (app.page === 'portfolio' && LiveHoldings.byChange() ? 'workbench.nav.changes' : dockWord(onDesk() ? 'evidence-reading' : app.page));
/* Text size scales the product itself because an embedded host pane may not zoom. */
const ZOOM_STEPS = [80, 90, 100, 110, 125, 150, 175];

/* One owner holds the navigation, top row, detail layer and text scale so an embedded pane needs no host zoom.
 * The navigation stands beside the page, or as tabs above it in a narrow window: the sheet alone decides which. A
 * detail narrows only its hosting list and otherwise floats. */
const Window = (() => {
  const PANE_WIDTH = BREAKPOINTS.window.pane;
  const S = {inspector: null, inspectorReturn: null, sidePainted: '', topPainted: ''};
  const rest = () => $('#rest');

  const pane = () => matchMedia(`(width < ${PANE_WIDTH}px)`).matches; // the pane: the detail is a layer over the lane -- when the sheet draws it as one (its media query reads the viewport, not the text size's scale: at 125 % of 1100 the scaled 880 inerted a lane the sheet drew beside a floating detail)

  /* ---- the entries ---- */
  // the page whose row is current: the list an object was opened from
  const part = () => { const asked = hashParams().get('page') || ''; return DOCK_PARTS[asked] && asked !== app.page ? asked : ''; };
  const here = () => viaPage() || part() || app.page;
  /* The one rule of an entry: it carries what the page on screen names of a day (`LiveToday.dayNamed`: the date, the book,
   * its update, the review) and leaves the rest to the Host, which Today asks. A day read before is never taken for it.
   * The other places open on their own page. */
  function entryUrlOf(key) {
    const own = {strategies: 'strategies', record: 'requests', settings: 'settings'}[key];
    if (own) return railUrl(own);
    const {selector, publication, ...of} = LiveToday.dayNamed();
    if (key === 'review' && selector) return routeUrl('evidence', DayReport.at(selector, publication).extra);
    return routeUrl('overview', {...of, performance: of.date || of.forward_update || of.book ? 'forward' : '', session: '', ...(key === 'review' ? {open: 'review'} : {})});
  }
  const dayReport = () => typeof DayReport !== 'undefined' && DayReport.on();
  function entryNow() {
    const at = here();
    if (at === 'overview') return hashParams().get('open') === 'review' ? 'review' : 'today';
    if (dayReport()) return 'today'; // a day's report is the day in full
    return GROUP_OF[at].place;
  }
  function entryRow([key, ic, word], at) {
    return html`<a class="side-row" href="${entryUrlOf(key)}" data-entry="${key}"${at === key ? ' aria-current="page"' : ''}>${icon(ic)}<span>${t(word)}</span>${key === 'today' ? needsBadge(LiveViews.needs()) : ''}</a>`;
  }
  function productMenu() {
    const zoom = zoomLevel();
    const language = html`<div class="menu-row menu-static" role="presentation">${icon('globe')}<span class="menu-word">${t('Language')}</span><span class="ui-segments menu-segments" role="group" aria-label="${t('Language')}">${segBtn('EN', 'locale-set', 'en', I18N.locale !== 'zh-CN', html``)}${segBtn('中文', 'locale-set', 'zh-CN', I18N.locale === 'zh-CN', html``)}</span></div>`;
    const rows = html`${menuRow({ic: 'fork', action: 'research-map', word: t('Map'), title: t('Open research map')})}${menuRow({ic: 'keyboard', action: 'shortcuts', word: t('Keyboard shortcuts'), note: '?'})}${language}<div class="menu-row menu-static" role="presentation">${icon('edit')}<span class="menu-word">${t('Text size')}</span><span class="menu-note zoom-note">${zoom} %</span>${btnAttrs('−', 'zoom-step', '-1', 'icon-btn zoom-step', html`data-stay aria-label="${t('Smaller text')}" data-tip="${t('Smaller text')}" data-tip-key="Ctrl −"`)}${btnAttrs('+', 'zoom-step', '1', 'icon-btn zoom-step', html`data-stay aria-label="${t('Larger text')}" data-tip="${t('Larger text')}" data-tip-key="Ctrl ="`)}</div>${menuRow({ic: 'info', action: 'about', word: t('About')})}`;
    return html`<span class="side-anchor-wrap" data-anchor="product">${btnAttrs(html`<span class="side-mark">${mark()}</span><span class="side-anchor-name">AlphaLattice</span>`, 'product-menu', '', 'side-anchor', html`aria-haspopup="menu" aria-expanded="false" aria-label="AlphaLattice"`)}<div class="menu menu-align-start" role="menu" aria-label="AlphaLattice" hidden>${rows}</div></span>`;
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
  /* What needs you, on Today's row: the warning counter. */
  function needsBadge(n) {
    if (!n) return '';
    const tip = countText(n, '{n} needs a decision', '{n} need a decision');
    return html`<b class="side-badge num is-attention" data-tip="${tip}" aria-label="${tip}">${n}</b>`;
  }
  /* Unchanged markup leaves its rows, hover and focus in place; an open menu keeps its anchor until it closes. */
  function renderSide() {
    const side = $('#side');
    if (!side) return;
    document.title = titleText(); // the window's title leads with what needs you (seen from another tab too)
    const at = entryNow();
    if (at !== 'settings' && readPreference('entry') !== at) savePreference('entry', at); // the next page opens where this one was left
    if (side.querySelector('.menu:not([hidden]):not([data-leaving])')) return;
    const markup = markupOf(sideMarkup(at)); // the memo compares the painted markup
    if (markup === S.sidePainted) return syncRoutes();
    S.sidePainted = markup;
    side.innerHTML = markup;
  }
  function sideMarkup(at) {
    return html`<div class="side-head">${productMenu()}</div><nav class="side-entries" aria-label="${t('Pages')}">${ENTRIES.map((entry) => entryRow(entry, at))}</nav><nav class="side-foot" aria-label="${t('Settings')}">${entryRow(['settings', 'gear', 'Settings'], at)}</nav>`;
  }

  /* ---- the sheet's head: the page's name and its day ---- */
  // the list an object was opened from, where it is not its home's (a version opened from Storage & retention)
  const viaPage = () => { const v = routeObjectId() ? hashParams().get('via') || '' : ''; return v && v !== app.page && (GROUP_OF[v] || FOLDER_OF[v]) ? v : ''; };
  /* An object by its own name, a place by its entry's, any other page by its own word. */
  function titleNow() {
    if (dayReport()) return t('Report');
    if (LiveVerdict.shows()) return t('Review');
    const asked = part(), object = routeObjectId() ? $('#main .object-header h1')?.textContent.trim() : '';
    return object || t(asked ? dockWord(asked) : placeWord());
  }
  function renderTop() {
    const top = $('#top');
    if (!top) return;
    top.innerHTML = html`<h1 class="top-title"></h1><time class="top-day num"></time><span class="top-actions"></span>`;
    S.topPainted = '';
    syncPageTop(); // a redrawn head takes the page's name and day again
  }
  /* What came while the reader was elsewhere: the report is ready. */
  const news = () => typeof LiveActivity !== 'undefined' && LiveActivity.reportReady?.() ? btn(html`${icon('file')}${t('workbench.report.ready')}`, 'day-report-ready', '', 'text-btn') : '';
  /* The four places put a name and a day here. What an older page still puts here, its state, its words, its menu and its
   * verbs, stands after them for as long as that page does. */
  function syncPageTop() {
    const main = $('#main'), top = $('#top'), slot = top?.querySelector('.top-actions');
    if (!main || !slot) return;
    const said = (name) => main.querySelector(`template.page-${name}`)?.innerHTML.trim() || '';
    const info = main.querySelector('template.page-info')?.content.textContent.replace(/\s+/g, ' ').trim() || '', state = said('state'), menu = said('menu');
    const title = titleNow(), day = said('day'), verbs = markupOf(html`${state ? html`<span class="top-state">${raw(state)}</span>` : ''}${info ? html`<span class="top-info" tabindex="0" role="img" aria-label="${info}" data-tip="${info}">${icon('info')}</span>` : ''}${raw(said('actions'))}${menu ? html`<span class="top-menu">${raw(menu)}</span>` : ''}${news()}`);
    const head = main.querySelector('.object-header h1');
    main.toggleAttribute('data-titled', head?.textContent.trim() === title); // said once: here
    const markup = [title, day, verbs].join('|');
    if (S.topPainted === markup) return;
    S.topPainted = markup;
    top.querySelector('.top-title').textContent = title;
    top.querySelector('.top-day').textContent = day;
    slot.innerHTML = verbs;
    if (typeof Controls !== 'undefined') Controls.sync(slot);
  }

  /* A hosted detail narrows only its list; otherwise it floats under the top row and moves no content.
   * by = [action, value] survives body changes, identifying the opening press for its toggle and row mark. */
  const hostOf = (mode) => $(`#main [data-detail-host~="${mode}"]`);
  function detailHeadMarkup(x = S.inspector) {
    if (!x) return '';
    const tabRow = x.tabs && x.tabs.length ? tabStrip(t('Panel'), x.tabs.map((y) => ({word: y.word, action: 'inspector-tab', value: y.key, on: y.on, cls: 'inspector-tab'})), 'inspector-tabs') : '';
    // the body between two marks: a repaint of the list beside it that changes nothing but the body
    // (painted in place, `setInspectorBody`) replaces nothing (the router compares without it)
    return html`<header class="reading-pane-head detail-head"><div class="detail-head-row"><div>${x.kind ? html`<p class="caption detail-kind">${x.kind}</p>` : ''}<h2 id="inspectorTitle">${x.title}</h2></div>${x.tools || ''}${btnAttrs(icon('close'), 'inspector-close', '', 'icon-btn', html`aria-label="${t('Close')}" data-tip="${t('Close')}"`)}</div>${tabRow}</header>`;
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
  function openInspector({mode, title, kind = '', body, onClose = null, tabs = null, tools = '', by = null, readHeader = null}) {
    if (!$('#inspector')) return false;
    const from = document.activeElement, shown = detailEl();
    if (!S.inspector || (from && from !== document.body && !shown?.contains(from))) S.inspectorReturn = from; // the latest opener, not the first
    if (S.inspector?.onClose && S.inspector.mode !== mode) S.inspector.onClose({nextMode: mode});
    S.inspector = {mode, title, kind, body, tabs, tools, onClose, readHeader, locale: I18N.locale, by: by ? [String(by[0]), String(by[1] ?? '')] : S.inspector?.by || null};
    const el = paintDetail();
    syncFrame();
    renderTop();
    if (el) { markScrollEdges(el); el.focus({preventScroll: true}); }
    if (typeof Geometry !== 'undefined' && Geometry.fit) Geometry.fit(); // where it stands: under the page's head or the top row
    markDetail();
    return true;
  }
  // A language repaint reads only the open header's words, never reopens or rereads its owner.
  function refreshInspectorHeader() {
    const x = S.inspector;
    if (!x?.readHeader) return;
    const next = x.readHeader(), locale = I18N.locale;
    if (JSON.stringify([x.title, x.kind, x.tabs, x.locale]) === JSON.stringify([next.title, next.kind, next.tabs ?? null, locale])) return;
    Object.assign(x, next, {locale});
    const el = detailEl(), head = el?.querySelector('.detail-head');
    if (!head) return;
    const saved = preserveSurface(el), template = document.createElement('template');
    template.innerHTML = detailHeadMarkup(x);
    head.replaceWith(template.content);
    const back = el.querySelector('[data-action="detail-back"]');
    if (back) { template.innerHTML = backMarkup(); back.replaceWith(template.content); }
    restoreSurface(saved, {scroll: false});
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
    if (typeof Geometry !== 'undefined' && Geometry.fit) Geometry.fit(); // the detail's height limit from the paint that drew it, not a frame later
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
  // a width or a scale moves the detail between a layer and a column
  const syncLayout = syncFrame;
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
    Cards.markCut();
    openPart();
    drawn();
  }
  // the section such a row names comes to the top, and stays there while what stands above it is still
  // being drawn, until the reader moves; two frames, since a render puts the reader's place back in the first
  /* The washes of light over the plain grounds wait for the page's first content: they cost a frame a reader would
   * otherwise wait for (13 to 31 ms on the first content, 2026-12-22). */
  function drawn() {
    if (S.drawn || $('#main .skeleton')) return;
    S.drawn = true;
    requestAnimationFrame(() => requestAnimationFrame(() => { document.documentElement.dataset.drawn = 'true'; }));
  }
  function openPart() {
    const asked = part();
    if (S.part?.asked !== asked) S.part = asked ? {asked, y: 0} : null;
    if (!S.part) return;
    requestAnimationFrame(() => requestAnimationFrame(() => {
      const at = S.part && $(DOCK_PARTS[S.part.asked]);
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
  function about() {
    openDialog('AlphaLattice', t('About'), html`${kv([[t('Product'), 'AlphaLattice · Local Web'], [t('Version'), window.AlphaLattice?.version || ''], [t('Service'), html`<span class="mono">${location.origin}</span>`], [t('Workspace'), Data.workspace()], [t('Text size'), zoomLevel() + ' %']])}<p class="caption">${t('A person and the agent both run this system; the decisions are the person\'s. Nothing here runs a model or reaches the network.')}</p>`, '');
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
    for (const name of Object.keys(OWN)) READ_ACTIONS.add(name);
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
  return {entryUrlOf, render, afterRender, renderSide, renderTop, syncFrame, syncRoutes, pageTabs, openInspector, detailPane, inspectorTitle, setInspectorBody, refreshInspectorHeader, closeInspector, toggleInspector, inspectorOpen, inspectorMode, detailOpen, openedBy, closeDetail, clearDetailTrail, markDetail, notePress, trailMark, trailAfter, backTo, back, backMarkup, returnFocus, focusAfterPaint, onNavigate, bind, pane, zoomLevel, setZoom, stepZoom, toggleProduct, about, hotkeys};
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

/* The navigation, as the approved drawing has it (2026-12-23): the four things a person opens, in this order, then
 * More, which holds every other page by its group. Every page keeps the address it had. `DOCK_WORDS` says the whole
 * name the navigation, the path, the window's title and the page's own head share; the short word
 * (`ROUTES[page][1]`) is a tab's, read beside its object. */
const ENTRIES = [['today', 'calendar', 'workbench.page.today'], ['holdings', 'bars', 'workbench.page.holdings_holdings'], ['changes', 'swap', 'workbench.nav.changes'], ['review', 'approve', 'Review']];
const MORE_GROUPS = [
  {group: 'holdings', word: 'Portfolio', icon: 'portfolio', pages: ['performance', 'compare', 'portfolio-studies']},
  {group: 'review', word: 'Review', icon: 'approve', pages: ['team-committee', 'report', 'evidence-stream', 'books', 'evidence', 'evidence-reading', 'handoff']},
  {group: 'studies', word: 'Research', icon: 'lab', pages: ['lab', 'factor', 'models', 'foundation', 'alpha', 'risk', 'alpha-compare', 'plugins', 'feature-research', 'features', 'advanced']},
  {group: 'history', word: 'History', icon: 'history', pages: ['requests', 'goals', 'tasks', 'team-sessions', 'history', 'goal', 'goal-conversation', 'goal-results', 'team', 'team-participants', 'team-outputs', 'team-evidence']},
  {group: 'data', word: 'Data', icon: 'data', pages: ['data', 'issues', 'inputs', 'storage']},
  {group: 'system', word: 'workbench.group.system', icon: 'gear', pages: ['settings', 'upgrade', 'kit']},
];
const DOCK_WORDS = {data: 'workbench.page.data', portfolio: 'workbench.page.holdings_holdings', performance: 'workbench.page.holdings_performance', compare: 'workbench.page.compare', 'portfolio-studies': 'workbench.page.portfolio_studies', 'team-committee': 'workbench.page.team_committee', report: 'workbench.page.report', 'evidence-stream': 'workbench.page.evidence_stream', books: 'workbench.page.books', evidence: 'workbench.page.evidence', 'evidence-reading': 'workbench.page.evidence_reading', handoff: 'workbench.page.handoff',
  kit: 'workbench.page.kit', lab: 'workbench.page.lab', foundation: 'workbench.page.foundation', alpha: 'workbench.page.alpha', risk: 'workbench.page.risk', 'alpha-compare': 'workbench.page.alpha_compare', 'feature-research': 'workbench.page.feature_research', advanced: 'workbench.page.advanced', requests: 'workbench.page.requests', history: 'workbench.page.history', goal: 'workbench.page.goal', 'goal-conversation': 'workbench.page.goal_conversation', 'goal-results': 'workbench.page.goal_results', team: 'workbench.page.team', 'team-outputs': 'workbench.page.team_outputs', storage: 'workbench.page.storage'};
const DOCK_PARTS = {advanced: '#governance', issues: '#dataIssues'}; // two rows whose page is a section of another: the address opens there
/* A page's numbers: what needs you, the warning counter, and what merely runs, the neutral one. */
const DOCK_COUNTS = {
  overview: {attention: () => LiveViews.needs()}, // what needs you (Today's Needs a decision)
  tasks: {attention: () => openTaskCount(), count: () => runningTaskCount()}, // what needs you apart from what runs (the user, 2026-09-25)
  data: {attention: () => LiveViews.dataNeeds()},
};
const GROUP_OF = {portfolio: MORE_GROUPS[0], cases: MORE_GROUPS[3]}; // a case's old address opens its goal: it has no row
for (const item of MORE_GROUPS) for (const page of item.pages) GROUP_OF[page] = item;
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
// a row opens its own page: the book in view and its day are the portfolio group's, the goal being read its folders', and
// Export is the review's own (`parts`), where a day's report is Today's
const rowUrl = (page) => (page === 'report' ? routeUrl(page, {parts: '1'}) : (DATA_PAGES.has(page) && DATA_PAGES.has(app.page) && app.page !== page) || FOLDER_OF[page] === 'goals' ? routeUrl(page) : railUrl(page));
/* Text size scales the product itself because an embedded host pane may not zoom. */
const ZOOM_STEPS = [80, 90, 100, 110, 125, 150, 175];

/* One owner holds the navigation, top row, detail layer and text scale so an embedded pane needs no host zoom.
 * The navigation stands beside the page, or as tabs above it in a narrow window: the sheet alone decides which. A
 * detail narrows only its hosting list and otherwise floats. */
const Window = (() => {
  const PANE_WIDTH = BREAKPOINTS.window.pane;
  const S = {inspector: null, inspectorReturn: null, sidePainted: '', morePainted: ''};
  const rest = () => $('#rest');
  const cmdK = () => (/Mac|iPhone|iPad/.test(navigator.platform) ? '⌘ K' : 'Ctrl K');

  const pane = () => matchMedia(`(width < ${PANE_WIDTH}px)`).matches; // the pane: the detail is a layer over the lane -- when the sheet draws it as one (its media query reads the viewport, not the text size's scale: at 125 % of 1100 the scaled 880 inerted a lane the sheet drew beside a floating detail)

  /* ---- the entries ---- */
  // the page whose row is current: the list an object was opened from
  const part = () => { const asked = hashParams().get('page') || ''; return DOCK_PARTS[asked] && asked !== app.page ? asked : ''; };
  const here = () => viaPage() || part() || app.page;
  const dayRead = () => { const v = Data.today().value; return v?.status === 'TODAY' ? v : null; };
  /* The one rule of an entry: it carries what the page on screen names of a day (`LiveToday.dayNamed`: the date, the book,
   * its update, the review) and leaves the rest to the Host, which Today asks. A day read before is never taken for it. */
  function entryUrlOf(key) {
    const {selector, publication, ...of} = LiveToday.dayNamed(), day = {...of, performance: of.date || of.forward_update || of.book ? 'forward' : '', session: ''};
    if (key === 'review' && selector) return routeUrl('evidence', DayReport.at(selector, publication).extra);
    if (key === 'today' || key === 'review') return routeUrl('overview', key === 'review' ? {...day, open: 'review'} : day);
    return routeUrl('portfolio', {...(DATA_PAGES.has(app.page) ? {} : day), list: key === 'changes' ? 'changes' : ''}); // the group's own rows keep a replayed day too
  }
  /* What Today read of the day the page names, or of the one it opened by itself. */
  function heldNow() {
    const v = dayRead(), {forward_update: update, date} = LiveToday.dayNamed();
    return v && (!update || v.selector.update_task_id === update) && (!date || v.date === date) ? v.counts?.held : null;
  }
  const dayReport = () => typeof DayReport !== 'undefined' && DayReport.on();
  function entryNow() {
    const at = here();
    if (at === 'overview') return hashParams().get('open') === 'review' ? 'review' : 'today';
    if (dayReport()) return 'today'; // a day's report is the day in full
    if (at === 'portfolio') return LiveHoldings.byChange() ? 'changes' : 'holdings';
    return GROUP_OF[at]?.group === 'review' ? 'review' : 'more';
  }
  function entryRow([key, ic, word], at) {
    const held = key === 'holdings' ? heldNow() : null;
    return html`<a class="side-row" href="${entryUrlOf(key)}" data-entry="${key}"${at === key ? ' aria-current="page"' : ''}>${icon(ic)}<span>${t(word)}</span>${held ? html`<small class="num">${count(held)}</small>` : ''}${key === 'today' ? badges(DOCK_COUNTS.overview) : ''}</a>`;
  }
  /* Every other place, by its group; drawn when it is asked for. A row opens the page it names: an object's own pages
   * are its tabs, reached from its list, and the old list of books is the review's day picker. */
  const listed = (page) => page !== 'books' && !folderOfObject(page);
  function moreMarkup() {
    const on = dayReport() ? '' : here(), at = folderOfObject(on) ? FOLDER_OF[on] : on;
    const link = (page) => html`<a class="menu-row" role="menuitem" href="${rowUrl(page)}" data-page="${page}"${at === page ? ' aria-current="page"' : ''}><span class="menu-word">${t(dockWord(page))}</span>${badges(DOCK_COUNTS[page])}${Controls.chordFor(page) ? html`<small class="side-key" aria-hidden="true">${keycap(Controls.chordFor(page).replace(' then ', ' '))}</small>` : ''}</a>`;
    return html`${menuRow({ic: 'search', word: t('Search'), action: 'quick-open', note: cmdK(), cls: 'more-find'})}<div class="more-groups">${MORE_GROUPS.map((item) => html`<section class="more-group" aria-label="${t(item.word)}"><p class="menu-section">${icon(item.icon)}${t(item.word)}</p>${item.pages.filter(listed).map(link)}</section>`)}</div>`;
  }
  /* The open panel follows the counts; the reader's place in it stays. */
  function paintMore() {
    const pop = $('#side .more-menu:not([hidden]):not([data-leaving])'), markup = pop && markupOf(moreMarkup());
    if (!pop || markup === S.morePainted) return;
    const at = [...pop.querySelectorAll('.menu-row')].indexOf(document.activeElement);
    pop.innerHTML = S.morePainted = markup;
    if (at >= 0) pop.querySelectorAll('.menu-row')[at]?.focus({preventScroll: true});
  }
  function toggleMore() {
    const m = sideMenu('more');
    if (!m) return false;
    const {wrap, pop, trigger} = m;
    if (!pop.hidden && !pop.dataset.leaving) { toggleMenu(pop, trigger, {root: wrap}); return true; }
    pop.innerHTML = S.morePainted = markupOf(moreMarkup());
    pop.hidden = false; // measured before it is placed
    const x = layoutRect($('#side')).left - param('popover-gap') - pop.offsetWidth, y = layoutRect($('#side .side-entries')).top;
    pop.hidden = true;
    toggleMenu(pop, trigger, {root: wrap, ...(pane() ? {} : {at: {x, y}})}); // beside the navigation, over the page; or under the tabs
    return true;
  }
  function productMenu() {
    const zoom = zoomLevel();
    const language = html`<div class="menu-row menu-static" role="presentation">${icon('globe')}<span class="menu-word">${t('Language')}</span><span class="ui-segments menu-segments" role="group" aria-label="${t('Language')}">${segBtn('EN', 'locale-set', 'en', I18N.locale !== 'zh-CN', html``)}${segBtn('中文', 'locale-set', 'zh-CN', I18N.locale === 'zh-CN', html``)}</span></div>`;
    const name = Data.workspaceName(), rows = html`${menuRow({ic: 'cube', action: 'workspace', word: app.empty ? t('No workspace') : name, title: t('Workspace')})}${menuRow({ic: 'fork', action: 'research-map', word: t('Map'), title: t('Open research map')})}${menuRow({ic: 'keyboard', action: 'shortcuts', word: t('Keyboard shortcuts'), note: '?'})}${language}<div class="menu-row menu-static" role="presentation">${icon('edit')}<span class="menu-word">${t('Text size')}</span><span class="menu-note zoom-note">${zoom} %</span>${btnAttrs('−', 'zoom-step', '-1', 'icon-btn zoom-step', html`data-stay aria-label="${t('Smaller text')}" data-tip="${t('Smaller text')}" data-tip-key="Ctrl −"`)}${btnAttrs('+', 'zoom-step', '1', 'icon-btn zoom-step', html`data-stay aria-label="${t('Larger text')}" data-tip="${t('Larger text')}" data-tip-key="Ctrl ="`)}</div>${menuRow({ic: 'info', action: 'about', word: t('About')})}`;
    return html`<span class="side-anchor-wrap" data-anchor="product">${btnAttrs(html`<span class="side-mark">${mark()}</span><span class="side-anchor-name">AlphaLattice</span>`, 'product-menu', '', 'side-anchor', html`aria-haspopup="menu" aria-expanded="false" aria-label="AlphaLattice"`)}<div class="menu menu-align-start" role="menu" aria-label="AlphaLattice" hidden>${rows}</div>${workspaceMenu()}</span>`;
  }
  const workspaceMenu = () => html`<div class="menu menu-align-start" data-menu="workspace" role="menu" aria-label="${t('Workspace')}" hidden></div>`;
  function workspaceRow() {
    const name = Data.workspaceName();
    return html`<span class="side-anchor-wrap" data-anchor="workspace">${btnAttrs(html`${icon('cube')}<span class="side-anchor-name">${app.empty ? t('No workspace') : name}</span>${icon('chevron')}`, 'workspace', '', 'side-anchor', html`aria-haspopup="menu" aria-expanded="false" data-tip="@overflow" aria-label="${t('workbench.nav.workspace', {name})}"`)}${workspaceMenu()}</span>`;
  }
  function sideMenu(anchor, menu = '') {
    const wrap = $(`#side [data-anchor="${anchor}"]`), pop = wrap?.querySelector(menu ? `.menu[data-menu="${menu}"]` : '.menu'), trigger = wrap?.querySelector('[aria-haspopup]');
    return pop ? {wrap, pop, trigger} : null;
  }
  function toggleWorkspace() {
    const m = sideMenu(pane() ? 'product' : 'workspace', 'workspace'); // the tabs have no foot: the product's menu holds it
    if (!m) return false;
    const {wrap, pop, trigger} = m;
    if (pop.hidden) pop.innerHTML = LiveViews.workspacePopover();
    toggleMenu(pop, trigger, {root: wrap});
    return true;
  }
  function toggleProduct() {
    const m = sideMenu('product');
    if (!m) return false;
    const {wrap, pop, trigger} = m;
    const note = pop.querySelector('.zoom-note'); if (note) note.textContent = zoomLevel() + ' %';
    toggleMenu(pop, trigger, {root: wrap});
    return true;
  }
  /* A row's numbers: what needs you, the warning counter, before what merely runs (neutral). */
  function badges(item = {}) {
    const a = item.attention ? item.attention() : 0, n = item.count ? item.count() : 0;
    if (!a && !n) return ''; // most rows count nothing, and a number's words are dear to make
    const tip = a ? countText(a, '{n} needs a decision', '{n} need a decision') : '';
    return html`${a ? html`<b class="side-badge num is-attention" data-tip="${tip}" aria-label="${tip}">${a}</b>` : ''}${n ? html`<b class="side-badge num">${n}</b>` : ''}`;
  }
  /* Unchanged markup leaves its rows, hover and focus in place; an open menu keeps its anchor and is repainted once it closes. */
  function renderSide() {
    const side = $('#side');
    if (!side) return;
    document.title = titleText(); // the window's title leads with what needs you (seen from another tab too)
    const at = entryNow();
    if (at !== 'more' && readPreference('entry') !== at) savePreference('entry', at); // the next page opens where this one was left
    if (side.querySelector('.menu:not([hidden]):not([data-leaving])')) return paintMore();
    const markup = markupOf(sideMarkup(at)); // the memo compares the painted markup
    if (markup === S.sidePainted) return syncRoutes();
    S.sidePainted = markup;
    side.innerHTML = markup;
  }
  function sideMarkup(at) {
    const find = btnAttrs(html`${icon('search')}<span>${t('Search')}</span><kbd>${cmdK()}</kbd>`, 'quick-open', '', 'side-find', html`aria-label="${t('workbench.nav.search')}"`);
    const more = html`<span class="side-more" data-anchor="more">${btnAttrs(html`${icon('more')}<span>${t('workbench.nav.more')}</span>`, 'more-menu', '', 'side-row', html`aria-haspopup="menu" aria-expanded="false"${at === 'more' ? html` aria-current="page"` : ''}`)}<div class="menu more-menu" role="menu" aria-label="${t('Pages')}" hidden></div></span>`;
    return html`<div class="side-head">${productMenu()}</div>${find}<nav class="side-entries" aria-label="${t('Pages')}">${ENTRIES.map((entry) => entryRow(entry, at))}${more}</nav><div class="side-foot">${workspaceRow()}</div>`;
  }

  /* ---- the top row: back, where you are, the session's objects, the search, the panels ---- */
  /* The path reads group / list / object / folder; a page outside the groups uses its own word.
   * List and object scopes provide the way up, the object name is whole on hover, and an open pane layer is last. */
  // the list an object was opened from, where it is not its home's (a version opened from Storage & retention)
  const viaPage = () => { const v = routeObjectId() ? hashParams().get('via') || '' : ''; return v && v !== app.page && (GROUP_OF[v] || FOLDER_OF[v]) ? v : ''; };
  // a data issue is read on Data maintenance: that is its list in the path
  const LIST_HOME = {issues: 'data'};
  function pathSegments() {
    if (dayReport()) return [{kind: 'list', word: t('workbench.page.today'), href: entryUrlOf('today')}, {kind: 'page', word: DayReport.title()}];
    const asked = part(); // a section opened by its own row is named by that row
    if (asked) return [{kind: 'dir', word: t(GROUP_OF[asked].word)}, {kind: 'page', word: t(dockWord(asked))}];
    const page = app.page, via = viaPage(), tabOf = FOLDER_OF[page], group = ['portfolio', 'requests', 'data'].includes(page) ? null : GROUP_OF[page]; // an entry's page stands under no group, nor does the page its group is named for
    // a tab of a place: an object's folder always, a list's view or Data's page while no object is addressed
    const parent = tabOf && (OBJECT_FOLDERS.has(tabOf) || !routeObjectId() || PAGE_TABS[tabOf].keep?.includes(page)) ? tabOf : '';
    // a place that is a row of its own (Data) opens the path as a group does
    const place = group && group.group === tabOf;
    const segs = place ? [{kind: 'list', word: t(group.word), href: listUrl(tabOf)}] : group ? [{kind: 'dir', word: t(group.word)}] : [];
    if (parent) {
      const scope = OBJECT_FOLDERS.has(parent) ? $('#main template.page-scope') : null;
      if (!place) segs.push({kind: 'list', word: t(dockWord(parent)), href: listUrl(parent)});
      if (scope) segs.push({kind: 'object', word: scope.content.textContent.trim(), href: scope.dataset.self === 'true' ? '' : scope.dataset.href || ''});
      segs.push({kind: 'page', word: t(dockWord(page))});
    } else {
      const word = placeWord();
      if (LiveReview.pages.has(page) && !LiveVerdict.shows()) segs.push({kind: 'list', word: t(dockWord('evidence')), href: routeUrl('evidence', {desk: ''})}); // from the desk, back to the same review
      // an object the address names (a study, a case, an issue, a version) is named by its page's head, the one owner of its name
      const head = routeObjectId() ? $('#main .object-header h1')?.textContent?.trim() || '' : '';
      if (head && head !== t(word)) {
        const home = LIST_HOME[page];
        if (tabOf && !place && !via && !home) segs.push({kind: 'list', word: t(dockWord(tabOf)), href: listUrl(tabOf)});
        segs.push(via ? {kind: 'list', word: t(dockWord(via)), href: listUrl(via)} : home ? {kind: 'list', word: t(dockWord(home)), href: listUrl(home)} : {kind: 'list', word: t(word), href: listUrl(page)});
        const family = via ? '' : $('#main template.page-directory')?.content.textContent.trim(); // a version's family: the directory between its list and it
        if (family) segs.push({kind: 'dir', word: family});
        segs.push({kind: 'object', word: head});
      } else segs.push({kind: 'page', word: t(word)});
    }
    const layer = pane() && S.inspector ? inspectorTitle() : ''; // the pushed layer is the last segment
    if (layer) segs.push({kind: 'page', word: layer});
    return segs;
  }
  function whereMarkup() {
    const segs = pathSegments(), last = segs.length - 1;
    const seg = (s, i) => {
      const cls = `top-seg ${s.href && i !== last ? 'top-group' : 'top-page'}${s.kind === 'object' ? ' top-object' : ''}`;
      const tip = s.kind === 'object' ? ' data-tip="@overflow"' : '', current = i === last ? ' aria-current="page"' : '';
      return s.href && i !== last ? html`<a href="${s.href}" class="${cls}"${tip}>${s.word}</a>` : html`<span class="${cls}"${tip}${current}>${s.word}</span>`;
    };
    const fold = last ? html`<span class="top-fold-wrap">${btnAttrs('…', 'path-fold', '', 'top-fold', html`aria-haspopup="menu" aria-expanded="false" aria-label="${t('The folders above')}" data-tip="${t('The folders above')}"`)}<span class="top-sep" aria-hidden="true">/</span><div class="menu" role="menu" aria-label="${t('The folders above')}" hidden></div></span>` : '';
    return html`${fold}${segs.map((s, i) => html`${i ? html`<span class="top-sep" aria-hidden="true">/</span>` : ''}${seg(s, i)}`)}`;
  }
  function togglePathFold() {
    const wrap = $('#top .top-fold-wrap'), pop = wrap?.querySelector('.menu'), trigger = wrap?.querySelector('.top-fold');
    if (!pop) return false;
    if (pop.hidden) pop.innerHTML = markupOf([...$$('#top .top-where > .top-seg[data-folded]')].map((s) => (s.tagName === 'A' ? menuRow({word: s.textContent.trim(), href: s.getAttribute('href')}) : html`<p class="menu-section">${s.textContent.trim()}</p>`)));
    toggleMenu(pop, trigger, {root: wrap});
    return true;
  }
  function recentMenu() {
    return html`<span class="top-recent-wrap">${btnAttrs(icon('clock'), 'recent-menu', '', 'icon-btn top-recent', html`aria-haspopup="menu" aria-expanded="false" aria-label="${t('Recent')}" data-tip="${t('Recent · the objects this session touched')}"`)}<div class="menu" role="menu" aria-label="${t('Recent')}" hidden></div></span>`;
  }
  function toggleRecent() {
    const wrap = $('#top .top-recent-wrap'), pop = wrap?.querySelector('.menu'), trigger = wrap?.querySelector('.top-recent');
    if (!pop) return false;
    if (pop.hidden) {
      const rows = Data.recent(8);
      pop.innerHTML = rows.length ? html`<p class="menu-section">${t('Recent')}</p>${rows.map((x) => menuRow({ic: Inspect.recordIcon(x), action: 'history-open', value: x.id, word: LiveViews.nameOf(x).name, note: x.recordedAt ? when(x.recordedAt) : ''}))}` : html`<p class="menu-empty">${t('No saved research yet.')}</p>`;
    }
    toggleMenu(pop, trigger, {root: wrap});
    return true;
  }
  function renderTop() {
    const top = $('#top');
    if (!top) return;
    const follow = typeof LiveActivity === 'undefined' ? '' : LiveActivity.reportReady?.() ? btn(html`${icon('file')}${t('workbench.report.ready')}`, 'day-report-ready', '', 'text-btn')
      : LiveActivity.followPaused?.() ? btn(html`${icon('play')}${t('Follow again')}`, 'activity-follow-again', '', 'text-btn') : '';
    const zh = I18N.locale === 'zh-CN', dark = effectiveTheme() === 'dark', lamp = t(dark ? 'Switch to Light' : 'Switch to Dark');
    const appearance = btnAttrs(icon(dark ? 'sun' : 'moon'), 'appearance', '', 'icon-btn top-appearance', html`aria-label="${lamp}" data-tip="${lamp}"`);
    const language = btnAttrs(zh ? 'EN' : '中文', 'locale-set', zh ? 'en' : 'zh-CN', 'text-btn top-language', html`aria-label="${t('Language')}"`);
    top.innerHTML = html`<nav class="top-where" aria-label="${t('Where you are')}">${whereMarkup()}</nav><span class="top-actions"></span>${recentMenu()}${follow}${appearance}${language}`;
    syncPageTop(); // a redrawn row takes the page's marks, menu and verbs again (an inspector's open or close redraws it)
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
    renderTop(); // the toggle's pressed state; in the pane the layer is the crumb's last segment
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
  function syncPageTop() {
    const main = $('#main'), slot = $('#top .top-actions'), where = $('#top .top-where');
    if (!main || !slot || !where) return;
    const actions = main.querySelector('template.page-actions')?.innerHTML.trim() || '';
    if (slot.pageMarkup !== actions) { slot.innerHTML = actions; slot.pageMarkup = actions; where.pageMarks = where.fitIn = null; }
    // the verbs annotate themselves (a disabled one writes its reason beside it) before the row is
    // measured: fitted first, a reason written later crushed the path (W, 900 px in Chinese)
    if (typeof Controls !== 'undefined') Controls.sync(slot);
    const state = main.querySelector('template.page-state')?.innerHTML.trim() || '';
    const info = main.querySelector('template.page-info')?.content.textContent.replace(/\s+/g, ' ').trim() || '';
    const menu = main.querySelector('template.page-menu')?.innerHTML.trim() || '';
    const head = main.querySelector('.object-header h1')?.textContent.trim();
    where.repeated = Boolean(head) && head === String(pathSegments().at(-1)?.word ?? '').trim();
    const path = markupOf(whereMarkup()); // the page's scope and object are known after its paint
    const marks = path + '|' + state + '|' + info + '|' + menu;
    // the same words in the same width fit as they did: a render asks twice, and each measure lays the page out
    const width = [innerWidth, zoomLevel(), document.fonts?.status].join(' ');
    if (where.pageMarks === marks && where.fitIn === width) return main.toggleAttribute('data-titled', where.repeated && !where.cut);
    where.fitIn = width;
    if (where.pageMarks === marks) return fitTop();
    where.pageMarks = marks;
    where.innerHTML = path;
    if (state) where.insertAdjacentHTML('beforeend', html`<span class="top-state">${raw(state)}</span>`);
    if (info) where.insertAdjacentHTML('beforeend', html`<span class="top-info" tabindex="0" role="img" aria-label="${info}" data-tip="${info}">${icon('info')}</span>`);
    if (menu) where.insertAdjacentHTML('beforeend', html`<span class="top-menu">${raw(menu)}</span>`);
    const list = where.querySelector('.top-menu .menu');
    if (list) list.insertAdjacentHTML('afterbegin', markupOf([...slot.querySelectorAll('button[data-action], a[href]')].map((v) => v.tagName === 'A'
      ? html`<a class="menu-row menu-verb" role="menuitem" href="${v.getAttribute('href')}"><span class="menu-word">${v.textContent.trim()}</span></a>`
      : btnAttrs(html`<span class="menu-word">${v.textContent.trim() || v.getAttribute('aria-label')}</span>`, v.dataset.action, v.dataset.value || '', 'menu-row menu-verb', html`role="menuitem"${v.disabled || v.getAttribute('aria-disabled') === 'true' ? html` aria-disabled="true" data-tip="${v.dataset.tip || ''}"` : ''}`)))); // a held verb stays held in the menu, its reason its tip (a plain string here would be escaped: aria-disabled="&quot;true&quot;" pressed through the guard)
    fitTop();
  }
  /* Top-row folding is measured rather than breakpoint-driven so it follows the actual words at every width and text size. */
  function fitTop() {
    const top = $('#top');
    if (!top) return;
    delete top.dataset.fold;
    for (const el of top.querySelectorAll('.top-where > [data-folded]')) el.removeAttribute('data-folded');
    const current = top.querySelector('.top-where .top-page[aria-current]');
    const over = () => top.scrollWidth > top.clientWidth + 1;
    // crushed: narrower than its own width -- a name cut at its parameter (`crumb-object`) is not crushed
    const crushed = (el) => { if (!el) return false; const cap = parseFloat(getComputedStyle(el).maxWidth); return el.clientWidth + 1 < Math.min(el.scrollWidth, Number.isFinite(cap) ? cap : Infinity); };
    const cut = () => crushed(current);
    const tight = () => over() || (cut() && current.clientWidth < top.clientWidth / 3);
    const folds = [];
    const fold = (stage) => { if (!folds.includes(stage)) folds.push(stage); top.dataset.fold = folds.join(' '); };
    // a level above is whole or folded: cut to an ellipsis it names nothing (N6, 375)
    const segs = [...top.querySelectorAll('.top-where > .top-seg')], above = segs.slice(0, -1);
    const upCut = () => above.some((s) => !s.hasAttribute('data-folded') && crushed(s));
    // the page's name is the row's title: what is above it gives way first, then the verbs and the tools
    const crowded = () => over() || cut() || upCut();
    const level = (s, away) => { for (const el of [s, s.nextElementSibling]) if (el === s || el?.classList.contains('top-sep')) el.toggleAttribute('data-folded', away); };
    for (const s of above) {
      if (!crowded()) break;
      level(s, true);
      fold('path');
    }
    if (top.querySelector('.top-actions')?.children.length && (over() || cut())) {
      fold('verbs');
      for (const s of [...above].reverse()) { level(s, false); if (crowded()) { level(s, true); break; } } // the verbs' room is the path's again
      if (!above.some((s) => s.hasAttribute('data-folded'))) { folds.splice(folds.indexOf('path'), 1); top.dataset.fold = folds.join(' '); }
    }
    if (tight()) fold('words');
    if (tight()) fold('tools');
    if (tight()) fold('state');
    // a head that repeats the row's title is left to a reader's software, unless the row cuts the name short
    const where = top.querySelector('.top-where');
    where.cut = Boolean(current) && current.scrollWidth > current.clientWidth + 1;
    $('#main').toggleAttribute('data-titled', where.repeated && !where.cut);
  }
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
    for (const a of document.querySelectorAll('#side a:is([data-entry], [data-page])')) {
      const href = a.dataset.entry ? entryUrlOf(a.dataset.entry) : rowUrl(a.dataset.page); // a chooser page's row is its list; another page's row keeps its subject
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
  const OWN = {'product-menu': toggleProduct, 'more-menu': toggleMore, 'recent-menu': toggleRecent, 'path-fold': togglePathFold, 'inspector-toggle': toggleInspector, 'zoom-step': stepZoom, 'zoom-set': setZoom, about};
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
  return {render, afterRender, renderSide, renderTop, syncFrame, syncRoutes, pageTabs, openInspector, detailPane, inspectorTitle, setInspectorBody, refreshInspectorHeader, closeInspector, toggleInspector, inspectorOpen, inspectorMode, detailOpen, openedBy, closeDetail, clearDetailTrail, markDetail, notePress, trailMark, trailAfter, backTo, back, backMarkup, returnFocus, focusAfterPaint, onNavigate, bind, pane, zoomLevel, setZoom, stepZoom, toggleWorkspace, toggleProduct, toggleMore, toggleRecent, about, hotkeys};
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

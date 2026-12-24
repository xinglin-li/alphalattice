/* Boot: viewer preferences, listeners, first render, the workspace read. */
(function boot() {
  const initial = hashParams();

  // Viewer preferences are independent of the route.
  if (readPreference('opaqueControls')) document.body.classList.add('opaque-controls'); // law 150: the glass off (the parameters' `opaque` mode)
  if (readPreference('wideScrollbars')) document.body.classList.add('wide-scrollbars');
  if (readPreference('reduceFocusEffects')) document.body.classList.add('reduced-focus');
  const theme = initial.get('theme') || readPreference('theme') || app.theme;
  app.theme = THEMES.includes(THEME_ALIASES[theme] || theme) ? (THEME_ALIASES[theme] || theme) : 'follow';
  if (typeof matchMedia === 'function') matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => { if (app.theme === 'follow') { applyTheme(); Window.renderTop(); } }); // following the host, live
  const lang = initial.get('lang') || readPreference('lang') || 'en';
  I18N.set(lang);

  Window.bind(() => render()); // the page's repaint, for a setting changed on the Settings page
  Geometry.bind();
  Events.bind();
  LiveViews.bind(); LiveTasks.bind(); LiveWorkspace.bind();

  if (!initial.has('page')) { // no address: the entry last left
    const left = readPreference('entry');
    app.page = Data.entryPage(initial) || {holdings: 'portfolio', changes: 'portfolio'}[left] || 'overview';
    if (app.page === 'portfolio' && left === 'changes') replaceHash({list: 'changes'});
    if (app.page === 'overview' && left === 'review') replaceHash({open: 'review'}); // no page named: what the workspace waits for still decides
  }
  readRoute();
  // A zh reader's first paint waits for the dictionary the prelude asked for; an
  // English reader's does not wait for anything.
  const dictionary = I18N.ensure(lang);
  const start = () => { render(); Data.connect(); };
  if (dictionary) dictionary.then(start); else start();
  // An error nobody caught: the card when the page is blank, the toast when it is drawn.
  const uncaught = (error) => {
    const main = $('#main');
    if (!main || !main.childElementCount) return renderFailure(error, 'uncaught');
    console.error('Uncaught', error);
    notify(t('Something failed: {message}', {message: String((error && error.message) || error || '')}));
  };
  window.addEventListener('error', (e) => uncaught(e.error || e.message));
  window.addEventListener('unhandledrejection', (e) => uncaught(e.reason));
  /* Read-only inspection surface for tests and tooling. */
  window.AlphaLattice = Object.freeze({
    version: '3.14',
    state: () => clone(app),
    routes: Object.keys(ROUTES),
    navigate,
    render,
    setTheme,
    setLocale,
    failNextRender: () => { app.failNextRender = true; },
    data: Data,
    team: Object.freeze({scene: LiveTeam.scene, resolve: LiveTeam.resolve, resolved: LiveTeam.resolved, roleName: LiveTeam.roleName, recipientName: LiveTeam.recipientName, unique: TeamMembers.unique}),
    untranslated: I18N.untranslated,
    i18nKeys: I18N.keys,
    goalWords, // a goal's title and objective as every page words it, for tooling that judges them
    action: (name, value) => dispatchAction(name, value),
    hasAction: (name) => Object.hasOwn(PRODUCT_ACTIONS, name) || READ_ACTIONS.has(name),
    actions: () => [...new Set([...Object.keys(PRODUCT_ACTIONS), ...READ_ACTIONS])],
  });
})();

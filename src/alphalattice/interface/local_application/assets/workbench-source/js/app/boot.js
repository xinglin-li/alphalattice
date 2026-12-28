/* Boot: viewer preferences, listeners, first render, the workspace read. */
(function boot() {
  const initial = hashParams();

  // Viewer preferences are independent of the route.
  const theme = initial.get('theme') || readPreference('theme') || app.theme;
  app.theme = THEMES.includes(THEME_ALIASES[theme] || theme) ? (THEME_ALIASES[theme] || theme) : 'follow';
  if (typeof matchMedia === 'function') matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => { if (app.theme === 'follow') { applyTheme(); Window.renderSide(); } }); // following the host, live
  const lang = initial.get('lang') || readPreference('lang') || 'en';
  I18N.set(lang);
  if (Data.example) replaceHash({lang: I18N.locale}); // what the pages write into the address from here on is this language's

  Window.bind(() => render()); // the page's repaint, for a setting changed on the Settings page
  Geometry.bind();
  Events.bind();
  LiveViews.bind(); LiveTasks.bind(); LiveWorkspace.bind();
  Data.hear(document); Shown.hear(document);
  document.addEventListener('visibilitychange', () => Data.seen(!document.hidden));

  if (!initial.has('page')) app.page = Data.entryPage(initial) || Window.leftAt(); // no address: the row last left, and what the workspace waits for still decides
  readRoute();
  // A zh reader's first paint waits for the dictionary the prelude asked for; an
  // English reader's does not wait for anything.
  const dictionary = I18N.ensure(lang);
  const start = () => { render(); Data.connect(); void LiveActivity.refresh(); }; // the feed after what the page stands on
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
    hasAction: (name) => Object.hasOwn(PRODUCT_ACTIONS, name) || Object.hasOwn(ACTIONS, name),
    actions: () => [...new Set([...Object.keys(PRODUCT_ACTIONS), ...Object.keys(ACTIONS)])],
  });
})();

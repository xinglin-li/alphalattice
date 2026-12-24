/* Settings and the frame use the same preference owners so their controls cannot become separate implementations. */
const Settings = (() => {
  const THEME_WORDS = {follow: 'Follow the host', light: 'Light', dark: 'Dark'}, THEME_GLYPHS = {follow: 'auto', light: 'sun', dark: 'moon'};
  const say = (key, slots) => t('workbench.page.settings_' + key, slots);
  // how the pages look and answer: the choices a person makes for themselves, then the keys
  function general() {
    const z = Window.zoomLevel();
    return plainRows(say('interface'), html`${formRow({title: t('Appearance'), line: t('Light or dark; following the host takes its choice.'), control: picker('themePick', THEMES.map((theme) => ({value: theme, title: t(THEME_WORDS[theme]), word: t(THEME_WORDS[theme]), glyph: THEME_GLYPHS[theme]})), {action: 'theme-select', selected: app.theme, label: t('Appearance')})})}${formRow({title: t('Text size'), line: t('The product scales itself; the host\'s pane may not.'), control: stepper(html`<span class="zoom-note">${z} %</span>`, 'zoom-step', {label: t('Text size'), reset: z === 100 ? '' : t('Reset'), resetAction: 'zoom-set', resetValue: '100'})})}${formRow({title: t('Language'), line: t('The interface language; machine identifiers, YAML and JSON stay as they are.'), control: picker('localePick', [['en', 'English'], ['zh-CN', '中文']], {action: 'locale-set', selected: I18N.locale, label: t('Language')})})}${plainRow({id: 'settingsSight', name: say('sight'), body: html`${switchRow('opaqueControls', document.body.classList.contains('opaque-controls'), t('Opaque controls'), t('Floating panels and warnings are solid, not frosted glass.'))}${switchRow('wideScrollbars', document.body.classList.contains('wide-scrollbars'), t('Wider scrollbars'), t('Easier to reach with a pointer.'))}${switchRow('reduceFocusEffects', document.body.classList.contains('reduced-focus'), t('Reduce focus effects'), t('No dimming or fog on the page behind a dialog.'))}${formRow({title: t('Reduced motion'), line: t("Your system's reduced-motion preference is respected."), detail: t('follows your system')})}`})}${plainRow({name: t('Keyboard'), body: Inspect.shortcutsBody()})}`);
  }
  /* A Task that ends while this page is in the background (the user, 2026-09-25): the viewer's own
   * choice, off until turned on; the browser asks once, and its refusal is said here. */
  function noticeRow() {
    const s = LiveActivity.noticesState();
    const line = s === 'unsupported' ? t('This browser does not offer notifications.') : s === 'denied' ? t("The browser blocks this page's notifications; allow them in its site settings.") : t('In the background, a system notification says a Task ended; the browser asks once.');
    return switchRow('taskNotices', s === 'on', t('Notify when a Task ends'), line, {disabled: s === 'unsupported' || s === 'denied'});
  }
  let budget = {value: null, refused: ''}, budgetRead = false;
  const repaint = () => (typeof patchMain === 'function' ? patchMain : render)();
  async function readBudget() {
    if (budgetRead) return; budgetRead = true;
    try { budget = {value: await Data.readShared('/api/workspace/cpu-budget', true), refused: ''}; }
    catch (e) { budget = {...budget, refused: String(e?.message || e)}; }
    finally { repaint(); }
  }
  async function setBudget(value, field = 'cpu_budget') {
    try { budget = {value: await Data.post('/api/workspace/cpu-budget', {[field]: value === 'auto' ? 'auto' : Number(value)}), refused: '', field: ''}; }
    catch (e) { budget = {...budget, refused: String(e?.message || e), field}; }
    repaint();
  }
  const setWaiting = (value) => setBudget(value, 'tasks_waiting');
  const setRunning = (value) => setBudget(value, 'tasks_running');
  let storageCap = {value: null, refused: ''}, storageCapRead = false, storageCapDraft = null;
  let storageCapReading = null, storageCapBusy = false, storageCapTicket = 0;
  const editStorageCap = value => { storageCapDraft = value; };
  function readStorageCap(force = false) {
    if (storageCapReading) return storageCapReading;
    if (storageCapBusy || (storageCapRead && !force)) return;
    storageCapRead = true;
    const ticket = ++storageCapTicket;
    storageCapReading = (async () => {
      try {
        const value = await Data.readShared('/api/workspace/storage/cap', true);
        if (ticket === storageCapTicket) storageCap = {...storageCap, value, refused: storageCapDraft === null ? '' : storageCap.refused};
      } catch (e) { if (ticket === storageCapTicket) storageCap = {...storageCap, refused: String(e?.message || e)}; }
      finally { storageCapReading = null; if (app.page === 'settings') repaint(); }
    })();
    return storageCapReading;
  }
  async function setStorageCap(value) {
    if (storageCapBusy) return;
    const chosen = value === 'auto' ? 'auto' : String($('#storageCap')?.value || '').trim();
    const draft = storageCapDraft;
    storageCapBusy = true; ++storageCapTicket;
    try { storageCap = {value: await Data.post('/api/workspace/storage/cap', {storage_cap_bytes: chosen}), refused: ''}; if (storageCapDraft === draft) storageCapDraft = null; }
    catch (e) { storageCap = {...storageCap, refused: String(e?.message || e)}; }
    finally { storageCapBusy = false; repaint(); }
  }
  const observeStorageCap = () => app.page === 'settings' ? readStorageCap(true) : undefined;
  function storageCapRow() {
    if (!storageCapRead && typeof queueMicrotask === 'function') queueMicrotask(() => void readStorageCap());
    const v = storageCap.value, c = v?.capacity;
    const words = t('Bounds managed writes; raising it preserves retained work.');
    const cause = storageCap.refused ? codeWords(storageCap.refused.split(':')[0]) : '';
    const about = [words, c?.estimate_limit ? t(c.estimate_limit) : '', c?.automatic_basis ? t(c.automatic_basis) : ''].filter(Boolean).join(' ');
    const control = html`<div class="flow">${field(t('Bytes'), 'storageCap', storageCapDraft ?? c?.setting?.cap_bytes ?? '', 'text', '', html`inputmode="numeric" aria-label="${t('Storage cap in bytes')}"`, {inline: true})}${btn(t('Set'), 'storage-cap-set', '', 'button compact')}${btn(t('Auto'), 'storage-cap-set', 'auto', 'button compact')}</div>`;
    const reading = c && c.cap_bytes < 1024 ? html`${count(c.cap_bytes)} ${t('Bytes')}` : v?.display?.cap?.split(' (')[0] || '';
    return formRow({title: hint(t('Storage cap'), about), line: cause ? html`${t('Not set')} · ${cause}` : '', detail: reading, control});
  }
  function budgetRow() {
    const about = t('How much of the machine a book\'s preparation, a Task\'s reads and an Alpha study\'s fits use; never what they compute.');
    if (!budgetRead && typeof queueMicrotask === 'function') queueMicrotask(() => void readBudget());
    const v = budget.value || {}, m = v.machine || {}, n = Number(m.processors) || 0;
    const cause = budget.refused && budget.field !== 'tasks_waiting' ? codeWords(budget.refused.split(':')[0]) : '';
    if (!n) return formRow({title: t('CPU budget'), line: cause ? html`${t('Not read')} · ${cause}` : about}); // reading: the value's slot stays empty (ST7)
    const sizes = [...new Set([1, 2, 4, 8, 12, 16, 24, 32, 48, 64, n])].filter((c) => c <= n).sort((a, b) => a - b);
    const choices = [{value: 'auto', title: t('Auto')}, ...sizes.map((c) => ({value: String(c), title: countText(c, '{n} core', '{n} cores')}))];
    // what the last runs took, each as its owner recorded it (R12); the owner's guidance on choosing is its own words
    const last = v.last_preparation, lastTask = v.last_task, lastFits = v.last_model_fits;
    const ran = [last ? t('The last book ran {u} units at once, {th} threads each.', {u: count(last.units_at_once), th: count(last.threads_per_session)}) : '', lastTask ? t('The last Task read with {n} threads.', {n: count(lastTask.reader_threads)}) : '', lastFits ? t('The last Alpha study fitted with {n} LightGBM threads.', {n: count(lastFits.lightgbm_threads)}) : ''].filter(Boolean).join(' ');
    const title = ran ? hint(t('CPU budget'), ran) : t('CPU budget');
    const load = m.busy_processors == null ? '' : t('{busy} / {n} in use', {busy: count(Math.round(m.busy_processors)), n: count(n)});
    const now = v.a_task_now?.cores ? ` ${t('A Task starting now gets {n}.', {n: countText(v.a_task_now.cores, '{n} core', '{n} cores')})}` : '';
    return formRow({title, line: cause ? html`${t('Not set')} · ${cause}` : html`${now ? now.trim() : about}${infoMark([now ? about : '', v.guidance ? t(v.guidance) : ''].filter(Boolean).join(' '))}`, /* the machine's figure in the line, what the budget is in its (i) (WD4: the first screen of Settings, the phase 6 reading) */ detail: load, control: picker('cpuBudgetPick', choices, {action: 'cpu-budget-set', selected: String(v.cpu_budget), label: t('CPU budget')})});
  }
  const WAITING = [1, 2, 4, 8, 16, 32, 64]; // the choices offered; the owner holds the bound (MAXIMUM_TASKS_WAITING)
  const RUNNING = [1, 2, 3, 4]; // the owner holds the bound (MAXIMUM_TASKS_RUNNING)
  function queueRow(field = 'tasks_waiting') {
    const waiting = field === 'tasks_waiting', q = budget.value?.task_queue, cause = budget.refused && budget.field === field ? codeWords(budget.refused.split(':')[0]) : '';
    const title = waiting ? t('Tasks that may wait') : t('Tasks that run at once');
    const line = waiting ? t('How many Tasks may wait behind the running one; a request past the last place is refused before any work.') : t('How many Risk and Factor studies and Evidence installs run at once; they share the CPU budget and compute the same results.');
    if (!q) return formRow({title: hint(title, line), line: cause ? html`${t('Not read')} · ${cause}` : ''}); // reading: the value's slot stays empty (ST7); what it is, on its title (WD4)
    const sizes = [...new Set([...(waiting ? WAITING : RUNNING), ...(q[field] === 'auto' ? [] : [Number(q[field])])])].sort((a, b) => a - b);
    const choices = [{value: 'auto', title: t('Auto')}, ...sizes.map((c) => ({value: String(c), title: countText(c, '{n} Task', '{n} Tasks')}))];
    const detail = waiting ? t('{n} waiting of {places}', {n: count(q.waiting_now), places: count(q.places)}) : countText(q.running_places, '{n} Task', '{n} Tasks');
    const reason = waiting ? q.reason : q.running_reason;
    return formRow({title: hint(title, [line, reason ? t(reason) : ''].filter(Boolean).join(' ')), line: cause ? html`${t('Not set')} · ${cause}` : '', detail, control: picker(waiting ? 'tasksWaitingPick' : 'tasksRunningPick', choices, {action: waiting ? 'tasks-waiting-set' : 'tasks-running-set', selected: String(q[field]), label: title})});
  }
  let sweep = null;
  async function verifyAll() {
    if (sweep?.sending) return;
    sweep = {sending: true}; repaint();
    try { sweep = {answer: await Data.post('/api/experiments/verify-all', {})}; }
    catch (e) { sweep = {refused: String(e?.message || e)}; }
    repaint();
  }
  function sweepRow() {
    const a = sweep?.answer;
    const said = a?.task_id ? html`${t('Admitted as Task {id}', {id: short(a.task_id)})}${a.saved_studies == null ? '' : html` · ${countText(a.saved_studies, '{n} saved study to verify', '{n} saved studies to verify')}`}` : sweep?.refused ? html`${t('Not admitted')} · ${codeWords(sweep.refused.split(':')[0])}` : '';
    const control = a?.task_id ? btn(t('Follow the Task'), 'task', a.task_id, 'button compact') : btn(t(sweep?.sending ? 'Asking' : 'Verify all'), 'studies-verify-all', '', 'button compact');
    return formRow({title: hint(t('Verify saved studies'), t('One Task reads every saved study\'s sealed evidence in full; a study that does not verify says so where it is read.')), line: said || '', control}); // what it does, on its title (WD4: Settings' first screen)
  }
  /* The workspace's network control (CLI-15): whether its sources may be reached and what decides it, read
   * from its owner when the page opens; a person's switch writes it (NETWORK_ACCESS_SET, a person's only),
   * and the row says what the owner answered. The operator's offline switch holds it; its line says why. */
  let network = {value: null, refused: ''}, networkRead = false;
  async function readNetwork() {
    if (networkRead) return; networkRead = true;
    try { network = {value: await Data.readShared('/api/workspace/network', true), refused: ''}; }
    catch (e) { network = {...network, refused: String(e?.message || e)}; }
    finally { repaint(); }
  }
  async function setNetwork(on) {
    try { network = {value: await Data.post('/api/workspace/network', {network_enabled: Boolean(on)}), refused: ''}; }
    catch (e) { network = {...network, refused: String(e?.message || e)}; }
    repaint();
  }
  function networkRow() {
    if (!networkRead && typeof queueMicrotask === 'function') queueMicrotask(() => void readNetwork());
    const v = network.value, cause = network.refused ? codeWords(network.refused.split(':')[0]) : '';
    if (!v) return formRow({title: t('Network access'), line: cause ? html`${t('Not read')} · ${cause}` : t('Whether this workspace may reach its data sources.')}); // reading: no switch until the owner answers (ST7)
    // held for the whole process, the workspace's own choice decides nothing: the row says so in place of a switch, the owner's words folded
    if (v.decided_by === 'OPERATOR_OFFLINE_SWITCH') return plainRow({id: 'networkAccess', name: t('Network access'), line: say('network_held'), end: say('network_locked'), body: html`<p class="settings-why">${LiveWorkspace.networkWords(v)}</p>`});
    return switchRow('networkAccess', v.network_allowed === true, t('Network access'), cause ? html`${t('Not set')} · ${cause}` : LiveWorkspace.networkWords(v));
  }
  let usage = {value: null, error: null, read: false}, usageReading = null, usageTicket = 0, usageBusy = false;
  const repaintUsage = () => { if (app.page === 'settings') repaint(); };
  function readUsage(again = false) {
    if (usageReading) return usageReading;
    if (usageBusy || (usage.read && !again)) return Promise.resolve();
    usage.read = true;
    const ticket = ++usageTicket;
    usageReading = (async () => {
      try {
        const value = await Data.readShared('/api/workspace/usage-reading', true);
        if (ticket === usageTicket) usage = {...usage, value, error: null};
      } catch (error) { if (ticket === usageTicket) usage = {...usage, error}; }
      finally { usageReading = null; repaintUsage(); }
    })();
    return usageReading;
  }
  async function setUsage(on) {
    const request = usage.value?.next_requests?.set;
    if (usageBusy || !request || request.usage_reading_enabled !== on || !Data.offers(request.operation)) { repaintUsage(); return; }
    const {operation, ...payload} = request;
    usageBusy = true; ++usageTicket; repaintUsage();
    try { usage = {...usage, value: await Data.post(Data.route(operation), payload), error: null}; }
    catch (error) { usage = {...usage, error}; }
    finally { usageBusy = false; repaintUsage(); }
  }
  const rereadUsage = () => usageReading ? usageReading.then(() => readUsage(true)) : readUsage(true);
  const observeUsage = () => app.page === 'settings' && !usageReading && !usageBusy ? readUsage(true) : undefined;
  function usageRow() {
    if (!usage.read && typeof queueMicrotask === 'function') queueMicrotask(() => void readUsage());
    const title = t('Usage reading'), v = usage.value;
    const failed = usage.error ? notRead(title, usage.error, '', btn(t('Read again'), 'usage-reading-read', '', 'button compact')) : '';
    if (!['READ', 'OFF'].includes(v?.usage_reading)) return html`${failed}${formRow({title, line: t('Not read')})}`;
    return html`${failed}${switchRow('usageReading', v.usage_reading === 'READ', title, t(v.detail), {disabled: usageBusy || !Data.offers(v.next_requests?.set?.operation)})}`;
  }
  const UPDATE_STATES = {DISABLED: 'Off', ENABLED_SERVICE_LIFETIME: 'On while this service runs', AUTOMATION_CHECK_FAILED: 'Its last check failed'};
  let update = {value: null, refused: '', read: false};
  let updateReading = null, updateTicket = 0, updateBusy = false;
  function readUpdate(again = false) {
    if (updateReading) return updateReading;
    if (updateBusy || (update.read && !again)) return Promise.resolve();
    update.read = true;
    const ticket = ++updateTicket;
    updateReading = (async () => {
      try {
        const value = await Data.readShared('/api/research-update/automation', true);
        if (ticket === updateTicket) { update = {...update, value, refused: '', error: null}; }
      } catch (e) { if (ticket === updateTicket) update = {...update, refused: String(e?.message || e), error: e}; }
      finally { updateReading = null; repaint(); }
    })();
    return updateReading;
  }
  async function setUpdate(on) {
    const request = update.value?.next_requests?.[on ? 'enable' : 'disable'];
    if (updateBusy || !request || !Data.offers(request.operation)) { repaint(); return; }
    const {operation, ...payload} = request;
    updateBusy = true; ++updateTicket; // an earlier GET cannot replace this person's answer
    try { update = {...update, value: await Data.post(Data.route(operation), payload), refused: '', error: null}; }
    catch (e) { update = {...update, refused: String(e?.body?.failure_code || e?.message || e), error: e}; }
    finally { updateBusy = false; repaint(); }
  }
  const rereadUpdate = () => updateReading ? updateReading.then(() => readUpdate(true)) : readUpdate(true);
  // Activation and schedule changes can happen without a Task transition, so the existing activity cadence reads them too.
  const observeUpdate = () => ['overview', 'settings'].includes(app.page) && !updateReading && !updateBusy ? readUpdate(true) : undefined;
  if (typeof Data !== 'undefined' && Data.followTasks) Data.followTasks(rereadUpdate);
  // the daily update's answer, read once for every page that shows it (Settings' switch, Home's Running forward)
  const dailyUpdate = () => { if (!update.read && typeof queueMicrotask === 'function') queueMicrotask(() => void readUpdate()); return update; };
  // a schedule stops when what it was set for changed: the strategies by name, or the workspace itself
  const changedWords = (v) => v.changed.some((c) => c.rows.includes('manifest')) ? t('workbench.settings.daily_update_unproved') : t('workbench.settings.daily_update_changed', {what: v.changed.map((c) => c.strategy_package_id ? codeWords(c.strategy_package_id) : t('Workspace')).join(' · ')});
  const updateState = (v) => v.changed ? changedWords(v) : html`${t(UPDATE_STATES[v.status] || '') || codeWords(v.status)}${v.status === 'ENABLED_SERVICE_LIFETIME' && v.next_due_at ? html` · ${t('next {t}', {t: whenText(v.next_due_at)})}` : ''}`;
  function updateRow() {
    dailyUpdate();
    const v = update.value;
    const title = hint(say('daily'), t('workbench.settings.daily_update_hint'));
    const failed = update.refused ? notRead(t('Daily research update'), update.error || update.refused, '', btn(t('Read again'), 'research-update-read', '', 'button compact')) : '';
    if (!v) return failed || formRow({title, line: ''});
    // on is running (a check that failed is still on); a setting whose own strategies changed since reads off and is turned
    // on again. Only a strategy whose activation is ACTIVE runs forward.
    const forward = (v.runs_forward || []).filter((f) => f.status === 'ACTIVE'), on = ['ENABLED_SERVICE_LIFETIME', 'AUTOMATION_CHECK_FAILED'].includes(v.status);
    const way = on ? v.next_requests?.disable : forward.length ? v.next_requests?.enable : null;
    const state = updateState(v);
    const words = forward.length ? html`${forward.map((f) => codeWords(f.strategy_package_id)).join(' · ')} · ${state}` : t('No strategy runs forward: a person activates a reviewed book first.');
    // on, while a strategy it does not cover runs forward too: the Host offers `enable` for them all
    const covered = new Set(v.settings?.package_ids || []), added = on && v.next_requests?.enable ? forward.filter((f) => !covered.has(f.strategy_package_id)) : [];
    return html`${failed}${switchRow('researchUpdate', on, title, words, {disabled: !way})}${added.length ? formRow({title: t('Also running forward'), line: added.map((f) => codeWords(f.strategy_package_id)).join(' · '), control: btn(t('Include them'), 'research-update-enable', '', 'button compact')}) : ''}`;
  }
  /* A link to one row (`row=<control id>`, the preparation's refusal names the network switch): once the row
   * is drawn it is brought into view and focused, and the address lets the key go */
  let landing = '';
  function land() {
    const el = landing && document.getElementById(landing);
    if (!el) return;
    landing = '';
    el.closest('.form-row')?.scrollIntoView({block: 'center'});
    el.focus({preventScroll: true});
  }
  function capitalRows() {
    const view = update.value;
    const capitals = view?.settings?.capital_usd_by_package || {};
    return (view?.runs_forward || []).map(({strategy_package_id: book}) => {
      const capital = capitals[book];
      return formRow({title: t('workbench.settings.declared_book_capital'), line: book,
        detail: capital == null ? t('Not set') : new Intl.NumberFormat(undefined, {style: 'currency', currency: 'USD'}).format(capital)});
    });
  }
  /* What runs by itself and whether it may reach out (the approved picture of 2026-12-23): each switch says what is in
   * force, and one that is held says why beside it. */
  const running = () => plainRows(say('workspace'), html`${updateRow()}${networkRow()}`);
  /* The rest, a row each: what a person seldom changes, and the facts behind the workspace. */
  function more() {
    if (!upgrade.read && typeof queueMicrotask === 'function') queueMicrotask(() => void readUpgrade());
    const store = storageCap.value?.display?.managed?.split(' (')[0] || '', asks = upgrade.value?.show;
    return plainRows(say('more'), html`${noticeRow()}${plainRow({id: 'settingsResources', name: say('resources'), line: say('resources_line'), body: html`${budgetRow()}${queueRow('tasks_running')}${queueRow()}${sweepRow()}${usageRow()}`})}${plainRow({id: 'settingsStorage', name: say('storage'), end: store, body: html`${storageCapRow()}${plainRow({name: say('storage_open'), to: 'storage'})}`})}${plainRow({id: 'settingsVersion', name: say('version'), end: asks ? html`<b class="settings-asks">${say('to_confirm')}</b>` : '', open: Boolean(asks), body: html`${plainRow({name: say('version_open'), to: 'upgrade'})}${workspace()}${advanced()}`})}`);
  }
  function workspace() {
    const w = Data.workspaceFacts() || {};
    return formGroup(t('Workspace'), html`${formRow({title: t('Workspace'), detail: Data.workspace()})}${formRow({title: t('Operated by'), detail: t('You and the agent alike')})}${formRow({title: t('Scope'), detail: t('Research only')})}${formRow({title: t('Execution mode'), detail: codeWords(w.execution_mode || '')})}${capitalRows()}${formRow({title: t('Manifest'), detail: w.workspace_manifest_hash ? short(w.workspace_manifest_hash, SHORT.hash) : '', mono: true})}${formRow({title: t('Research input'), detail: app.input || ''})}${formRow({title: t('Where you are'), line: t('The workspace popover: its clocks, versions and ways.'), action: 'workspace'})}${formRow({title: t('Create or open a workspace'), action: 'workspace-how', value: 'create'})}`, {note: t('The local research space this window reads; switching never changes it.')});
  }
  function advanced() {
    const {facts, governed} = LiveViews.governanceBody();
    return html`${formGroup(t('Advanced'), facts, {note: t('Governance and validation: what governs this workspace, apart from everyday research; read, never inferred.'), id: 'governance'})}${formGroup(t('Governed actions'), governed)}`;
  }
  let upgrade = {value: null, refused: '', read: false, sending: false};
  async function readUpgrade(again = false) {
    if (upgrade.read && !again) return; upgrade.read = true;
    const was = upgrade.value?.first_start;
    try { upgrade = {...upgrade, value: await Data.readShared('/api/upgrade'), refused: ''}; }
    catch (e) { upgrade = {...upgrade, refused: String(e?.message || e)}; }
    finally { repaint(); followFirstStart(was); }
  }
  /* While the first start runs, its progress is read again each FIRST_START_FOLLOW; once the answer has no
   * first start, the Host composed in full on the same socket and session, and the Workbench loads it. */
  const FIRST_START_FOLLOW = 2000; // ms
  function followFirstStart(was) {
    const first = upgrade.value?.first_start;
    if (was && !first && !upgrade.refused) return void location.replace(location.pathname + location.search);
    if (upgrade.follow) clearTimeout(upgrade.follow);
    // Host timer: first-start progress has no wait on the upgrade route. Follow only while the first start runs.
    if (first?.state === 'RUNNING' && typeof setTimeout === 'function') upgrade.follow = setTimeout(() => void readUpgrade(true), FIRST_START_FOLLOW);
  }
  async function acknowledge() {
    const hash = upgrade.value?.next_requests?.acknowledge?.upgrade_set_hash;
    if (!hash || upgrade.sending) return;
    upgrade.sending = true; repaint();
    try {
      upgrade = {...upgrade, value: await Data.post('/api/upgrade/acknowledge', {upgrade_set_hash: hash}), refused: ''};
      notify('Upgrade acknowledged'); // notify says its English source through t()
      void Data.refreshDecisions().then(repaint); // Home's decision leaves with the Host's next answer
    } catch (e) { upgrade = {...upgrade, refused: String(e?.message || e)}; }
    finally { upgrade.sending = false; repaint(); followFirstStart(null); }
  }
  const UPGRADE_MARKS = {CHANGED: ['historical', 'Changed'], INTEGRITY_FAILED: ['failed', 'Did not verify'], UNREADABLE: ['failed', 'Does not read'], CHANGED_SINCE_ADMISSION: ['blocked', 'Cannot resume'], RESUMABLE: ['ready', 'Resumes']};
  const upgradeMark = (state) => UPGRADE_MARKS[state] ? badge(UPGRADE_MARKS[state][0], t(UPGRADE_MARKS[state][1])) : badge('metadata', codeWords(state));
  function studyWhy(x) {
    if (x.state === 'INTEGRITY_FAILED') return html`${t('Its sealed evidence did not verify when the studies were last checked; it refuses when read.')} · ${coded(x.failure_code)}`;
    const calls = x.refresh_numerical_calls; // ST7: a count the plan did not declare is not said
    return html`${t('Its kind\'s implementation changed since it ran: it reads back as recorded, a replay refuses, and a continuation runs its declared work again.')}${calls == null ? '' : html` · ${countText(calls, '{n} numerical call declared', '{n} numerical calls declared')}`}`;
  }
  const REVIEW_WHY = {CHANGED: 'Sealed under an earlier Evidence binding or review policy; it reads back as recorded, and its book can be reviewed again.', UNREADABLE: 'Its analyses do not verify under any Evidence binding this build reads, so it does not read back here.'};
  const upgradeGroup = (title, rows) => rows.length ? html`${groupHead(title, rows.length)}<div class="card-list lines slotted">${rows}</div>` : '';
  /* The first 0.2.8 start's plan, read before it is acknowledged: each old workspace, each declared family
   * with its progress, and each backup the Host keeps (an existing verified generation) or writes (its
   * repository, about how much, and the space left after). Its refusal says why nothing moves. */
  const FAMILY_MARKS = {done: ['verified', 'Done'], failed: ['failed', 'Stopped'], waiting: ['metadata', 'Waiting']};
  const FAMILY_WORDS = {'market-data': 'upgrade.first_start.family.market_data', 'execution-outcomes': 'upgrade.first_start.family.execution_outcomes', 'strategy-lab-lanes': 'upgrade.first_start.family.strategy_lab_lanes', 'alpha-arrays': 'upgrade.first_start.family.alpha_arrays', 'protected-validation': 'upgrade.first_start.family.protected_validation', 'risk-covariance': 'upgrade.first_start.family.risk_covariance', 'sector-results': 'upgrade.first_start.family.sector_results', 'portfolio-benchmark': 'upgrade.first_start.family.portfolio_benchmark', 'portfolio-results': 'upgrade.first_start.family.portfolio_results', 'panel-closure': 'upgrade.first_start.family.panel_closure', 'research-inputs': 'upgrade.first_start.family.research_inputs', 'research-input-copies': 'upgrade.first_start.family.research_input_copies'}; // every family first_start_families declares; an undeclared one says its name
  const folder = (path) => String(path || '').split(/[/\\]/).filter(Boolean).pop() || String(path || ''); // the row names the folder; its why holds the whole path
  function firstStartBody(f) {
    const done = new Set(f.families_done || []);
    const family = (name) => { const [tone, word] = FAMILY_MARKS[done.has(name) ? 'done' : f.family_failed === name ? 'failed' : 'waiting']; return objectRow({lead: tile('task', 'neutral'), name: FAMILY_WORDS[name] ? t(FAMILY_WORDS[name]) : name, why: ''}, {key: 'family:' + name, props: [badge(tone, t(word))]}); };
    const backup = (b) => objectRow({lead: tile('file', 'neutral'), name: b.kind === 'machine' ? t('upgrade.first_start.machine_backup') : folder(b.workspace), why: b.generation ? t('upgrade.first_start.backup_kept', {generation: b.generation}) : t('upgrade.first_start.backup_written', {repository: b.repository, size: bytesWords(b.bytes), free: bytesWords(b.free_after)})}, {key: 'backup:' + (b.workspace || 'machine')});
    const workspaces = (f.workspaces || []).map((w) => objectRow({lead: tile('file', 'neutral'), name: folder(w), why: w}, {key: 'workspace:' + w}));
    const stopped = f.refusal ? noteLine(t('upgrade.first_start.not_moving'), f.refusal, 'warning') : '';
    return html`${stopped}${upgradeGroup(t('upgrade.first_start.workspaces'), workspaces)}${upgradeGroup(t('upgrade.first_start.families'), (f.families || []).map(family))}${upgradeGroup(t('Backups'), (f.backups || []).map(backup))}`;
  }
  const FIRST_START_STATES = {RUNNING: ['running', 'upgrade.first_start.running'], FAILED: ['failed', 'Stopped'], COMPLETED: ['verified', 'upgrade.first_start.completed']};
  function upgradePage() {
    if (!upgrade.read && typeof queueMicrotask === 'function') queueMicrotask(() => void readUpgrade());
    const v = upgrade.value, first = v?.first_start;
    const lede = first ? t('upgrade.first_start.lede') : t('Each saved study, published review and waiting Task as it stands under the installed code. Reading this runs nothing.');
    const refused = upgrade.refused ? notRead(t('Upgrade overview needs attention'), upgrade.refused, '', btn(t('Read again'), 'upgrade-read', '', 'button compact')) : '';
    if (!v) return html`${objectHead(t('Upgrade'), html`<p class="lede">${lede}</p>`)}${refused || skeleton('rows')}`;
    const ack = v.acknowledged, current = ack && ack.set_hash === v.installed?.set_hash;
    const moving = first && FIRST_START_STATES[first.state];
    const state = moving ? stateLine(moving[0], {word: t(moving[1])}) : current ? stateLine('verified', {word: html`${t('Acknowledged')} ${when(ack.acknowledged_at)}`}) : v.show ? stateLine('review_pending', {word: t('Not acknowledged')}) : '';
    const primary = v.show && v.next_requests?.acknowledge ? btn(t(upgrade.sending ? 'Acknowledging' : 'Acknowledge'), 'upgrade-acknowledge', '', 'button primary') : '';
    const studies = (v.studies || []).filter((x) => x.state !== 'CURRENT').map((x) => objectRow({lead: tile('lab', 'warning'), name: LiveViews.nameOf({task_id: x.task_id, task_kind: 'research_experiment'}).name, why: studyWhy(x), to: {action: 'task-result', value: x.task_id}}, {key: 'study:' + x.task_id, props: [upgradeMark(x.state)]}));
    const reviews = (v.reviews || []).filter((x) => x.state !== 'CURRENT').map((x) => objectRow({lead: tile('review', 'warning'), name: html`${t('Review')}${x.published_at ? html` · ${when(x.published_at)}` : ''}`, why: t(REVIEW_WHY[x.state] || ''), to: LiveViews.reviewWay(x.review_publication_hash, null)}, {key: 'review:' + x.review_publication_hash, props: [upgradeMark(x.state)]}));
    const tasks = (v.tasks || []).map((x) => { const task = Data.tasks().find((y) => y.task_id === x.task_id) || {task_id: x.task_id, task_kind: x.task_kind}, next = x.state === 'RESUMABLE' ? '' : factsRef(t('Next step'), html`<p>${t('The code installed now cannot resume this Task; cancel it and plan the same work again.')}</p>`); return objectRow({lead: tile('task', 'warning'), name: LiveViews.nameOf(task).name, why: x.state === 'RESUMABLE' ? t('It resumes under the installed code; its recovery view offers the way.') : x.resume_refusal ? coded(x.resume_refusal) : '', to: {action: 'task', value: x.task_id}}, {key: 'task:' + x.task_id, columns: ['state', 'next'], props: [upgradeMark(x.state), next]}); });
    const unread = v.acknowledgement_unreadable ? noteLine(t('The last acknowledgement does not read'), coded(v.acknowledgement_unreadable), 'warning') : '';
    const taskRefusals = (v.refusals || []).map(r=>refusal(r,'warning',{catalog:true,more:html`<p>${t('Task')} ${hashCell(r.task_id)}</p>`,next:prerequisiteWays(r.next_requests)}));
    const none = !studies.length && !reviews.length && !tasks.length;
    const body = none ? '' : html`${upgradeGroup(t('Studies'), studies)}${upgradeGroup(t('Reviews'), reviews)}${upgradeGroup(t('Waiting Tasks'), tasks)}`;
    if (first) return html`${objectHead(t('Upgrade'), html`<p class="lede">${lede}</p>`, primary, state)}${refused}<section class="home-groups" aria-label="${t('Upgrade')}">${firstStartBody(first)}</section>`;
    // what the new version asks of the person, before the records: what runs again, what only reads back
    const again = (v.studies || []).filter((x) => x.state === 'CHANGED').length + (v.reviews || []).filter((x) => x.state === 'CHANGED').length, broken = [...(v.studies || []), ...(v.reviews || [])].filter((x) => ['INTEGRITY_FAILED', 'UNREADABLE'].includes(x.state)).length, held = (v.tasks || []).filter((x) => x.state !== 'RESUMABLE').length;
    const impact = broken ? countText(broken, 'workbench.page.settings_impact_broken_one', 'workbench.page.settings_impact_broken') : held ? countText(held, 'workbench.page.settings_impact_held_one', 'workbench.page.settings_impact_held') : again ? countText(again, 'workbench.page.settings_impact_again_one', 'workbench.page.settings_impact_again') : say('impact_none');
    const answer = html`<section class="data-answer settings-impact is-${broken || held || v.show ? 'waits' : 'good'}"><div><h2>${broken || held || v.show ? html`<i class="answer-dot" aria-hidden="true"></i>` : icon('check')}<span>${impact}</span></h2><p>${again ? say('impact_reads') : ''}</p><p>${current ? state : ''}</p></div></section>`;
    return html`${objectHead(t('Upgrade'), html`<p class="lede">${lede}</p>`)}${refused}${unread}${taskRefusals}${answer}<section class="home-groups settings-moved" aria-label="${t('Upgrade')}">${body}</section>${primary ? html`<div class="flow settings-read">${primary}</div>` : ''}${codeRef(t('Installed identities (JSON)'), v.installed || {})}`;
  }
  function page() {
    const tools = typeof ACTIONS['design-tools'] === 'function' ? formGroup(t('Design tools'), formRow({title: t('Open Design tools'), line: t('Design mode only.'), action: 'design-tools'})) : '';
    const row = hashParams().get('row');
    if (row) { landing = row; replaceHash({row: ''}); }
    if (landing && typeof requestAnimationFrame === 'function') requestAnimationFrame(land);
    return html`${objectHead(t('Settings'), t('What you set once: the appearance, the language, the keys, the workspace.'))}${running()}${general()}${more()}${tools}`;
  }
  return {page, setBudget, setWaiting, setRunning, setStorageCap, editStorageCap, observeStorageCap, verifyAll, setNetwork, setUsage, rereadUsage, observeUsage, setUpdate, upgrade: upgradePage, readUpgrade, acknowledge, dailyUpdate, rereadUpdate, observeUpdate, updateState};
})();

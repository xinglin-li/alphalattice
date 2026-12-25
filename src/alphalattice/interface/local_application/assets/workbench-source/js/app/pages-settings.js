/* Settings: what runs by itself, the workspace with its storage and backup, how the pages look, and the version. The frame uses
 * the same preference owners, so a control has one implementation. Every other setting opens by its own address (`row`). */
const Settings = (() => {
  const THEME_WORDS = {follow: 'workbench.page.settings_theme_system', light: 'Light', dark: 'Dark'}, THEME_GLYPHS = {follow: 'gear', light: 'sun', dark: 'moon'};
  const say = (key, slots) => t('workbench.page.settings_' + key, slots);
  const repaint = () => (typeof patchMain === 'function' ? patchMain : render)();
  /* How the pages look. */
  function look() {
    const z = Window.zoomLevel();
    const theme = picker('themePick', THEMES.map((one) => ({value: one, title: t(THEME_WORDS[one]), word: t(THEME_WORDS[one]), glyph: THEME_GLYPHS[one]})), {action: 'theme-select', selected: app.theme, label: t('Appearance')});
    const language = picker('localePick', [['en', 'English'], ['zh-CN', '中文']], {action: 'locale-set', selected: I18N.locale, label: t('Language')});
    const size = stepper(html`<span class="zoom-note">${z} %</span>`, 'zoom-step', {label: t('Text size'), reset: z === 100 ? '' : t('Reset'), resetAction: 'zoom-set', resetValue: '100'});
    return html`${formRow({title: t('Appearance'), control: theme})}${formRow({title: t('Language'), control: language})}${formRow({title: t('Text size'), control: size})}`;
  }
  const asks = (row) => app.page === 'settings' && hashParams().get('row') === row; // only a page that shows a setting reads it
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
      finally { storageCapReading = null; if (['settings', 'data'].includes(app.page)) repaint(); }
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
  const observeStorageCap = () => asks('storageCap') ? readStorageCap(true) : undefined;
  /* The space the workspace takes and the most it may, or null while neither is known: Settings and Data say it. */
  const size = (bytes) => bytes < 1e9 ? `${count(Math.round(bytes / 1e6))} MB` : `${fmt(bytes / 1e9, bytes < 1e10 ? 1 : 0)} GB`;
  function space() {
    if (!storageCapRead && typeof queueMicrotask === 'function') queueMicrotask(() => void readStorageCap());
    const c = storageCap.value?.capacity;
    return c ? {taken: size(c.measured_data_bytes), most: size(c.cap_bytes)} : null;
  }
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
  /* Whether this workspace may reach anything outside the machine, the person's own switch (CLI-15): read from its owner
   * as the page opens, written by a press, and the row says what the owner answered. */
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
    if (!v) return formRow({title: t('Network access'), line: cause ? html`${t('Not read')} · ${cause}` : ''}); // reading: no switch until the owner answers (ST7)
    // held for the whole process, the workspace's own choice decides nothing: the switch is held too, and says why (CT7)
    const held = v.decided_by === 'OPERATOR_OFFLINE_SWITCH';
    return switchRow('networkAccess', v.network_allowed === true, t('Network access'), cause ? html`${t('Not set')} · ${cause}` : say(held ? 'network_held' : 'network_for'), {disabled: held});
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
  const observeUsage = () => asks('usageReading') && !usageReading && !usageBusy ? readUsage(true) : undefined;
  function usageRow() {
    if (!usage.read && typeof queueMicrotask === 'function') queueMicrotask(() => void readUsage());
    const title = t('Usage reading'), v = usage.value;
    const failed = usage.error ? notRead(title, usage.error, '', btn(t('Read again'), 'usage-reading-read', '', 'button compact')) : '';
    if (!['READ', 'OFF'].includes(v?.usage_reading)) return html`${failed}${formRow({title, line: t('Not read')})}`;
    return html`${failed}${switchRow('usageReading', v.usage_reading === 'READ', title, t(v.detail), {disabled: usageBusy || !Data.offers(v.next_requests?.set?.operation)})}`;
  }
  const UPDATE_STATES = {DISABLED: '', ENABLED_SERVICE_LIFETIME: '', AUTOMATION_CHECK_FAILED: 'Its last check failed'};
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
  /* When it runs next, by the reader's own clock. */
  function nextRun(at) { const x = instantParts(at); return t('workbench.page.overview_daily_next', {when: `${pad2(x.month)}-${pad2(x.day)} ${x.hh}:${x.mm}`}); }
  const updateState = (v) => v.changed ? changedWords(v) : v.status === 'ENABLED_SERVICE_LIFETIME' && v.next_due_at ? nextRun(v.next_due_at) : v.status in UPDATE_STATES ? t(UPDATE_STATES[v.status]) : codeWords(v.status);
  function updateRow() {
    dailyUpdate();
    const v = update.value;
    const title = say('daily');
    const failed = update.refused ? notRead(t('Daily research update'), update.error || update.refused, '', btn(t('Read again'), 'research-update-read', '', 'button compact')) : '';
    if (!v) return failed || formRow({title, line: ''});
    // on is running (a check that failed is still on); a setting whose own strategies changed since reads off and is turned
    // on again. Only a strategy whose activation is ACTIVE runs forward.
    const forward = (v.runs_forward || []).filter((f) => f.status === 'ACTIVE'), on = ['ENABLED_SERVICE_LIFETIME', 'AUTOMATION_CHECK_FAILED'].includes(v.status);
    const way = on ? v.next_requests?.disable : forward.length ? v.next_requests?.enable : null;
    const names = forward.map((f) => codeWords(f.strategy_package_id)).join(I18N.zh ? '、' : ', '), stands = updateState(v) || (on ? '' : say('daily_does'));
    const words = forward.length ? [names, stands].filter(Boolean).join(' · ') : say('daily_held');
    // on, while a strategy it does not cover runs forward too: the Host offers `enable` for them all
    const covered = new Set(v.settings?.package_ids || []), added = on && v.next_requests?.enable ? forward.filter((f) => !covered.has(f.strategy_package_id)) : [];
    return html`${failed}${switchRow('researchUpdate', on, title, words, {disabled: !way})}${added.length ? formRow({title: t('Also running forward'), line: added.map((f) => codeWords(f.strategy_package_id)).join(' · '), control: btn(t('Include them'), 'research-update-enable', '', 'button compact')}) : ''}`;
  }
  /* A link to one row (`row=<control id>`, the preparation's refusal names the network switch): once the row
   * is drawn it is brought into view and focused, and the address lets the key go */
  let landing = '', landed = '';
  function land() {
    const el = landing && document.getElementById(landing);
    if (!el) return;
    landing = '';
    if (el.tagName === 'DETAILS') el.open = true;
    (el.closest('.form-row') || el).scrollIntoView({block: 'center'});
    (el.querySelector(':scope > summary') || el).focus({preventScroll: true});
  }
  /* A notice of the system's own when a Task ends and the page is not in view. */
  const NOTICE = {unsupported: 'notice_none', denied: 'notice_denied'};
  function noticeRow() {
    const s = LiveActivity.noticesState();
    return switchRow('taskNotices', s === 'on', say('notice'), say(NOTICE[s] || 'notice_said'), {disabled: s in NOTICE});
  }
  /* The workspace by its folder's name, and the two ways to another. */
  const workspaceRow = () => html`<div class="form-row" id="settingsWorkspace" tabindex="-1"><span class="form-words"><span class="form-title">${app.empty ? t('No workspace') : Data.workspaceName()}</span><small class="form-line">${Window.listsNow().name}</small></span><span class="form-control">${btn(say('workspace_open'), 'workspace-how', 'open', 'button')}${btn(say('workspace_new'), 'workspace-how', 'create', 'button')}</span></div>`;
  let backups = {value: null, read: false};
  async function readBackups() {
    if (backups.read) return; backups.read = true;
    try { backups = {...backups, value: await Data.readShared('/api/workspace/backup', true)}; } catch { /* the storage page says why */ }
    finally { repaint(); }
  }
  /* The space taken and the last backup; the row opens what is kept where. */
  function storageRow() {
    if (!backups.read && typeof queueMicrotask === 'function') queueMicrotask(() => void readBackups());
    const taken = space(), v = backups.value, last = v?.generations?.[0]?.created_at || v?.last_automatic_attempt?.at;
    const words = [taken && say('space', taken), v && (last ? say('backed_up', {date: when(last)}) : say('never_backed_up'))].filter(Boolean).join(' · ');
    return formRow({title: t('workbench.page.storage'), line: words, action: 'go', value: 'storage'});
  }
  /* The version, and whether an upgrade waits for an answer; the row opens what it changed. */
  const version = () => upgrade.value?.installed?.version || '';
  function versionRow() {
    if (!upgrade.read && typeof queueMicrotask === 'function') queueMicrotask(() => void readUpgrade());
    const v = upgrade.value;
    return formRow({title: `AlphaLattice ${version()}`.trim(), line: v ? say(v.show ? 'upgrade_waits' : 'upgrade_none') : '', action: 'go', value: 'upgrade'});
  }
  /* A setting that is not on the page opens by its own address, from what asks for it. */
  const ASKED = {storageCap: storageCapRow, usageReading: usageRow};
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
    const answer = html`<div>${Board.title(impact, current ? state : '')}${again ? html`<p class="page-note">${say('impact_reads')}</p>` : ''}</div>`;
    return html`${objectHead(t('Upgrade'), html`<p class="lede">${lede}</p>`)}${refused}${unread}${taskRefusals}${answer}<section class="home-groups settings-moved" aria-label="${t('Upgrade')}">${body}</section>${primary ? html`<div class="flow settings-read">${primary}</div>` : ''}`;
  }
  function page() {
    const tools = typeof ACTIONS['design-tools'] === 'function' ? formRow({title: t('Open Design tools'), action: 'design-tools'}) : '';
    const row = hashParams().get('row'), asked = ASKED[row];
    if (row && landed !== row) { landing = landed = row; if (!asked) replaceHash({row: ''}); }
    if (!row) landed = '';
    if (landing && typeof requestAnimationFrame === 'function') requestAnimationFrame(land);
    // each group is a section of the page, so an answer that arrives redraws its own and an open menu in another stays open
    const groups = [asked && ['', asked()], [say('runs'), html`${updateRow()}${noticeRow()}${networkRow()}`], [say('workspace'), html`${workspaceRow()}${storageRow()}`], [say('look'), html`${look()}${tools}`], [say('version'), versionRow()]].filter(Boolean);
    return html`${objectHead(t('Settings'), '', '', '', [], {plain: true})}${groups.map(([title, rows]) => html`<div class="page-column">${plainRows(title, rows)}</div>`)}`;
  }
  return {page, space, version, setStorageCap, editStorageCap, observeStorageCap, setNetwork, setUsage, rereadUsage, observeUsage, setUpdate, upgrade: upgradePage, readUpgrade, acknowledge, dailyUpdate, rereadUpdate, observeUpdate, updateState};
})();

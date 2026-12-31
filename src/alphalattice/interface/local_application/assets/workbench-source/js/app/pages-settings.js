/* Settings: what runs by itself, the workspace, how the pages look; and beside them, in one list, storage and the version. The frame uses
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
  async function setStorageCap() {
    if (storageCapBusy) return;
    const draft = storageCapDraft, set = storageCap.value?.capacity?.setting?.cap_bytes ?? 'auto', asked = String(draft ?? '').trim();
    const chosen = draft === null ? String(set) : !asked ? 'auto' : Number(asked) > 0 ? String(Math.round(Number(asked) * 1e9)) : asked; // what is no number, its owner refuses by name
    storageCapBusy = true; ++storageCapTicket;
    try { storageCap = {value: await Data.post('/api/workspace/storage/cap', {storage_cap_bytes: chosen}), refused: ''}; if (storageCapDraft === draft) storageCapDraft = null; }
    catch (e) { storageCap = {...storageCap, refused: String(e?.message || e)}; }
    finally { storageCapBusy = false; repaint(); }
  }
  const observeStorageCap = () => asks('storageCap') ? readStorageCap(true) : undefined;
  /* A size in the unit an owner reads. */
  const size = (bytes) => bytes < 1e6 ? `${count(Math.ceil(bytes / 1e3))} KB` : bytes < 1e9 ? `${count(Math.round(bytes / 1e6))} MB` : `${fmt(bytes / 1e9, bytes < 1e10 ? 1 : 0)} GB`;
  /* The limit as Storage says it, and one field for another: a number of GB, or none for the automatic one. */
  function storageCapRow() {
    if (!storageCapRead && typeof queueMicrotask === 'function') queueMicrotask(() => void readStorageCap());
    const c = storageCap.value?.capacity, set = c?.setting?.cap_bytes ?? 'auto', auto = set === 'auto', held = heldBy('storage-cap-set');
    const about = [t('Bounds managed writes; raising it preserves retained work.'), c?.estimate_limit ? t(c.estimate_limit) : '', c?.automatic_basis ? t(c.automatic_basis) : ''].filter(Boolean).join(' ');
    const control = html`<div class="flow"><div class="field inline"><input id="storageCap" class="ui-field" type="text" inputmode="decimal" value="${storageCapDraft ?? (auto ? '' : String(Number((set / 1e9).toFixed(2))))}" placeholder="${say('limit_auto')}" aria-label="${say('limit_field')}"${held ? html` disabled data-tip="${held}"` : ''}><label for="storageCap">GB</label></div>${btn(t('Set'), 'storage-cap-set', '', 'button compact')}</div>`;
    return html`${formRow({title: hint(say('limit'), about), line: c ? html`${size(c.cap_bytes)}${auto ? html` · ${say('limit_auto')}` : ''}` : '', control})}${storageCap.refused ? refusedRow(storageCap.refused) : ''}`;
  }
  /* Whether this workspace may reach anything outside the machine, the person's own switch (CLI-15): read from its owner
   * as the page opens, written by a press, and the row says what the owner answered. */
  let network = {value: null, refused: null}, networkRead = false;
  async function readNetwork() {
    if (networkRead) return; networkRead = true;
    try { network = {value: await Data.readShared('/api/workspace/network', true), refused: null}; }
    catch (e) { network = {...network, refused: e, sent: false}; }
    finally { repaint(); }
  }
  async function setNetwork(on) {
    try { network = {value: await Data.post('/api/workspace/network', {network_enabled: Boolean(on)}), refused: null}; }
    catch (e) { network = {...network, refused: e, sent: true}; }
    repaint();
  }
  function networkRow() {
    if (!networkRead && typeof queueMicrotask === 'function') queueMicrotask(() => void readNetwork());
    const v = network.value, refused = network.refused ? refusedRow(network.refused, {sent: network.sent}) : '';
    if (!v) return html`${formRow({title: t('Network access'), line: refused ? t('Not read') : ''})}${refused}`; // reading: no switch until the owner answers (ST7)
    // held for the whole process, the workspace's own choice decides nothing: the switch is held too, and says why (CT7)
    const held = v.decided_by === 'OPERATOR_OFFLINE_SWITCH';
    return html`${switchRow('networkAccess', v.network_allowed === true, t('Network access'), say(held ? 'network_held' : 'network_for'), {disabled: held})}${refused}`;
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
      } catch (error) { if (ticket === usageTicket) usage = {...usage, error, sent: false}; }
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
    catch (error) { usage = {...usage, error, sent: true}; }
    finally { usageBusy = false; repaintUsage(); }
  }
  const rereadUsage = () => usageReading ? usageReading.then(() => readUsage(true)) : readUsage(true);
  const observeUsage = () => asks('usageReading') && !usageReading && !usageBusy ? readUsage(true) : undefined;
  function usageRow() {
    if (!usage.read && typeof queueMicrotask === 'function') queueMicrotask(() => void readUsage());
    const title = t('Usage reading'), v = usage.value;
    const refused = usage.error ? refusedRow(usage.error, {sent: usage.sent, again: 'usage-reading-read'}) : '';
    if (!['READ', 'OFF'].includes(v?.usage_reading)) return html`${formRow({title, line: t('Not read')})}${refused}`;
    return html`${switchRow('usageReading', v.usage_reading === 'READ', title, t(v.detail), {disabled: usageBusy || !Data.offers(v.next_requests?.set?.operation)})}${refused}`;
  }
  /* The owner's limits on every strategy's book, each with its last change, and the strategies one of them stopped. They are set in
   * the conversation, by the person's yes, so the page shows them and proposes none. */
  const LIMITS = ['largest_name', 'largest_sector', 'traded_a_day', 'deepest_fall'];
  let limits = {value: null, error: null, read: false}, limitsReading = null;
  function readLimits(again = false) {
    if (limitsReading) return limitsReading;
    if (limits.read && !again) return Promise.resolve();
    limits.read = true;
    limitsReading = (async () => {
      try { limits = {...limits, value: await Data.readShared('/api/strategy/limits', true), error: null}; }
      catch (error) { limits = {...limits, error}; }
      finally { limitsReading = null; if (app.page === 'settings') repaint(); }
    })();
    return limitsReading;
  }
  const observeLimits = () => app.page === 'settings' ? readLimits(true) : undefined;
  const sharePercent = (share) => pctNumber(100 * share), asSet = (share) => (decimalText(100 * share) ?? 100 * share) + '%';  // every place it was set with
  function limitRows() {
    if (!limits.read && typeof queueMicrotask === 'function') queueMicrotask(() => void readLimits());
    const {value, error} = limits, rows = value?.limits || [], named = (limit) => rows.find((one) => one.limit === limit);
    const row = (limit) => { const one = named(limit), at = one?.last_change?.at;
      return formRow({title: say('limit_' + limit), line: at ? say('limit_changed', {when: when(at)}) : '', detail: !one ? '' : one.value == null ? say('limit_unset') : asSet(one.value)}); };
    const stopped = (value?.stopped || []).map((one) => noteLine(say('limit_stopped', {name: one.name, fall: sharePercent(one.fall), since: one.since}), '', 'warning'));
    return html`${LIMITS.map(row)}${stopped}${error ? refusedRow(error, {again: 'limits-read'}) : ''}`;
  }
  const UPDATE_STATES = {DISABLED: '', ENABLED_SERVICE_LIFETIME: '', AUTOMATION_CHECK_FAILED: 'Its last check failed'};
  let update = {value: null, refused: '', read: false};
  let updateReading = null, updateTicket = 0, updateBusy = false;
  /* The strategies at work by the schedule's last answer, which `held` of a list may no longer be: one is put to work or stopped with
   * no Task to tell of it. The list that holds others is asked for once more for that answer (`state.told`, a part of its key). */
  function told(state, held) {
    const now = update.value?.runs_forward?.filter((x) => x.status === 'ACTIVE').map((x) => x.strategy_package_id).filter((id) => !state.name || id === state.name).sort().join();
    if (held && now !== undefined && now !== [...held].sort().join()) state.told = now;
    return state.told;
  }
  function readUpdate(again = false) {
    if (updateReading) return updateReading;
    if (updateBusy || (update.read && !again)) return Promise.resolve();
    update.read = true;
    const ticket = ++updateTicket;
    updateReading = (async () => {
      try {
        await Data.afterOwn();
        const value = await Data.readShared('/api/research-update/automation', true);
        if (ticket === updateTicket) { update = {...update, value, refused: '', error: null}; }
      } catch (e) { if (ticket === updateTicket) update = {...update, refused: String(e?.message || e), error: e, sent: false}; }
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
    catch (e) { update = {...update, refused: String(e?.body?.failure_code || e?.message || e), error: e, sent: true}; }
    finally { updateBusy = false; repaint(); }
  }
  const rereadUpdate = () => updateReading ? updateReading.then(() => readUpdate(true)) : readUpdate(true);
  // Activation and schedule changes can happen without a Task transition, so the existing activity cadence reads them too.
  const observeUpdate = () => ['overview', 'strategies', 'settings'].includes(app.page) && !updateReading && !updateBusy ? readUpdate(true) : undefined;
  if (typeof Data !== 'undefined' && Data.followTasks) Data.followTasks(rereadUpdate);
  // the daily update's answer, read once for every page that shows it (Settings' switch, Home's Running forward)
  const dailyUpdate = () => { if (!update.read && typeof queueMicrotask === 'function') queueMicrotask(() => void readUpdate()); return update; };
  // a schedule stops when what it was set for changed: the strategies by name, or the workspace itself
  const changedWords = (v) => v.changed.some((c) => c.rows.includes('manifest')) ? t('workbench.settings.daily_update_unproved') : t('workbench.settings.daily_update_changed', {what: v.changed.map((c) => c.strategy_package_id ? codeWords(c.strategy_package_id) : t('Workspace')).join(' · ')});
  /* When it runs next, by the reader's own clock. */
  function nextRun(at) { const x = instantParts(at); return t('workbench.page.overview_daily_next', {when: html`<time class="words-together" datetime="${at}">${pad2(x.month)}-${pad2(x.day)} ${x.hh}:${x.mm}</time>`}); }
  const updateState = (v) => v.changed ? changedWords(v) : v.status === 'ENABLED_SERVICE_LIFETIME' && v.next_due_at ? nextRun(v.next_due_at) : v.status in UPDATE_STATES ? t(UPDATE_STATES[v.status]) : codeWords(v.status);
  function updateRow() {
    dailyUpdate();
    const v = update.value;
    const title = say('daily');
    const refused = update.refused ? refusedRow(update.error || update.refused, {sent: update.sent, again: 'research-update-read'}) : '';
    if (!v) return html`${formRow({title, line: ''})}${refused}`;
    // on is running (a check that failed is still on); a setting whose own strategies changed since reads off and is turned
    // on again. Only a strategy whose activation is ACTIVE runs forward.
    const forward = (v.runs_forward || []).filter((f) => f.status === 'ACTIVE'), on = ['ENABLED_SERVICE_LIFETIME', 'AUTOMATION_CHECK_FAILED'].includes(v.status);
    const way = on ? v.next_requests?.disable : forward.length ? v.next_requests?.enable : null;
    const nameOf = (f) => f.name || codeWords(f.strategy_package_id); // a strategy file says its own name; an installed one has its label
    const names = forward.map(nameOf).join(I18N.zh ? '、' : ', '), stands = updateState(v) || (on ? '' : say('daily_does'));
    const words = forward.length ? html`${names}${names && stands ? ' · ' : ''}${stands}` : say('daily_held');
    // on, while a strategy it does not cover runs forward too: the Host offers `enable` for them all
    const covered = new Set(v.settings?.package_ids || []), added = on && v.next_requests?.enable ? forward.filter((f) => !covered.has(f.strategy_package_id)) : [];
    return html`${switchRow('researchUpdate', on, title, words, {disabled: !way})}${refused}${added.length ? formRow({title: t('Also running forward'), line: added.map(nameOf).join(' · '), control: btn(t('Include them'), 'research-update-enable', '', 'button compact')}) : ''}`;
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
  const version = () => upgrade.value?.installed?.version || '';
  /* Settings' three pages, their names at the left; the version waits for the person while an upgrade is not confirmed. */
  function rooms(body) {
    if (!upgrade.read && typeof queueMicrotask === 'function') queueMicrotask(() => void readUpgrade());
    return Board.rooms(t(dockWord('settings')), [{page: 'settings', ic: 'gear', name: t('General')}, {page: 'storage', ic: 'archive', name: t('workbench.page.storage')}, {page: 'upgrade', ic: 'info', name: say('version'), waits: upgrade.value?.show ? 1 : 0, note: version()}], app.page, body);
  }
  /* A setting that is not on the page opens by its own address, from what asks for it. */
  const ASKED = {storageCap: storageCapRow, usageReading: usageRow};
  let upgrade = {value: null, refused: '', read: false, sending: false};
  async function readUpgrade(again = false) {
    if (upgrade.read && !again) return; upgrade.read = true;
    const was = upgrade.value?.first_start || Data.workspaceFacts()?.upgrade;
    try { upgrade = {...upgrade, value: await Data.readShared('/api/upgrade'), refused: ''}; }
    catch (e) { upgrade = {...upgrade, refused: String(e?.message || e)}; }
    finally { repaint(); followFirstStart(was); }
  }
  /* While an upgrade runs, and once it is done until the Host has opened or shows the next one, it is read
   * again each FIRST_START_FOLLOW; once the answer has no first start, the Host composed in full on the same socket and session, and the Workbench loads it. */
  const FIRST_START_FOLLOW = 2000; // ms
  function followFirstStart(was) {
    const first = upgrade.value?.first_start || (upgrade.refused ? was : null);
    if (upgrade.follow) clearTimeout(upgrade.follow);
    if (was && !first && !upgrade.refused) {
      replaceHash({lang: I18N.locale});
      return void location.reload();
    }
    // Host timer: first-start progress has no wait on the upgrade route. Follow only until the Host has opened.
    if (['RUNNING', 'COMPLETED'].includes(first?.state) && typeof setTimeout === 'function') upgrade.follow = setTimeout(() => void readUpgrade(true), FIRST_START_FOLLOW);
  }
  async function acknowledge() {
    const hash = upgrade.value?.next_requests?.acknowledge?.upgrade_set_hash;
    if (!hash || upgrade.sending) return;
    const first = upgrade.value.first_start;
    upgrade.sending = true; repaint();
    try {
      upgrade = {...upgrade, value: await Data.post('/api/upgrade/acknowledge', {upgrade_set_hash: hash}), refused: ''};
      notify(first ? 'upgrade.first_start.started' : 'upgrade.results_reviewed');
      if (!first) void Data.refreshDecisions().then(repaint);
    } catch (e) { upgrade = {...upgrade, refused: String(e?.message || e)}; }
    finally { upgrade.sending = false; repaint(); followFirstStart(null); }
  }
  const UPGRADE_MARKS = {INTEGRITY_FAILED: ['failed', 'Did not verify'], UNREADABLE: ['failed', 'Does not read'], CHANGED_SINCE_ADMISSION: ['blocked', 'Cannot resume'], RESUMABLE: ['ready', 'Resumes']};
  const upgradeMark = (state) => UPGRADE_MARKS[state] ? badge(UPGRADE_MARKS[state][0], t(UPGRADE_MARKS[state][1])) : badge('metadata', codeWords(state));
  const studyWhy = (x) => html`${t('Its sealed evidence did not verify when the studies were last checked; it refuses when read.')} · ${coded(x.failure_code)}`;
  const REVIEW_WHY = {UNREADABLE: 'Its analyses do not verify under any Evidence binding this build reads, so it does not read back here.'};
  const upgradeGroup = (title, rows, slotted = true, foot = '') => rows.length ? plainRows(title, html`<div class="card-list lines settings-moved${slotted ? ' slotted' : ''}">${rows}</div>`, {n: rows.length, foot}) : '';
  /* The first 0.2.8 start's plan, read before it is acknowledged: each old workspace, each declared family
   * with its progress, and each backup the Host keeps (an existing verified generation) or writes (its
   * repository, about how much, and the space left after). Its refusal says why nothing moves. */
  const FAMILY_MARKS = {done: ['verified', 'Done'], failed: ['failed', 'Stopped'], running: ['running', 'Running'], waiting: ['metadata', 'Not started']};
  const FAMILY_WORDS = {'market-data': 'upgrade.first_start.family.market_data', 'execution-outcomes': 'upgrade.first_start.family.execution_outcomes', 'strategy-lab-lanes': 'upgrade.first_start.family.strategy_lab_lanes', 'alpha-arrays': 'upgrade.first_start.family.alpha_arrays', 'protected-validation': 'upgrade.first_start.family.protected_validation', 'risk-covariance': 'upgrade.first_start.family.risk_covariance', 'sector-results': 'upgrade.first_start.family.sector_results', 'portfolio-benchmark': 'upgrade.first_start.family.portfolio_benchmark', 'portfolio-results': 'upgrade.first_start.family.portfolio_results', 'panel-closure': 'upgrade.first_start.family.panel_closure', 'panel-availability': 'upgrade.first_start.family.panel_availability', 'panel-names': 'upgrade.first_start.family.panel_names', 'factor-rows': 'upgrade.first_start.family.factor_rows', 'research-inputs': 'upgrade.first_start.family.research_inputs', 'research-input-copies': 'upgrade.first_start.family.research_input_copies', 'listing-quality': 'upgrade.first_start.family.listing_quality', 'list-updates': 'upgrade.first_start.family.list_updates', 'list-decisions': 'upgrade.first_start.family.list_decisions', 'list-work': 'upgrade.first_start.family.list_work', 'list-changes': 'upgrade.first_start.family.list_changes', 'company-audits': 'upgrade.first_start.family.company_audits', 'company-sectors': 'upgrade.first_start.family.company_sectors', 'list-sectors': 'upgrade.first_start.family.list_sectors', 'own-records': 'upgrade.first_start.family.own_records', 'proof-documents': 'upgrade.first_start.family.proof_documents', goals: 'upgrade.first_start.family.goals'}; // every family first_start_families and store_move_families declare; an undeclared one says its name
  const folder = (path) => String(path || '').split(/[/\\]/).filter(Boolean).pop() || String(path || '');
  const familyName = (name) => FAMILY_WORDS[name] ? t(FAMILY_WORDS[name]) : name;
  const backupName = (name) => name === 'machine' ? t('upgrade.first_start.machine_backup') : folder(name);
  const UPGRADE_STAGES = {preparing: 'upgrade.first_start.preparing', checking_backups: 'upgrade.first_start.checking_backups', finishing: 'upgrade.first_start.finishing'};
  function remaining(f) {
    const began = Date.parse(f?.started_at), seconds = Number(f?.seconds);
    if (!Number.isFinite(began) || !(seconds > 0)) return '';
    const minutes = Math.ceil((seconds - Math.max(0, Date.now() - began) / 1000) / 60);
    return minutes > 0 ? durationText(minutes * 60000) : '';
  }
  function upgradeNotice() {
    if (!upgrade.read) queueMicrotask(() => void readUpgrade());
    const f = upgrade.value?.first_start || Data.workspaceFacts()?.upgrade;
    const time = f?.state === 'RUNNING' ? remaining(f) : '';
    const words = time ? t('upgrade.first_start.notice_estimate', {time}) : t(f?.state === 'RUNNING' ? 'upgrade.first_start.notice_running' : 'upgrade.first_start.notice_pending');
    return html`<section data-upgrade-notice>${noteLine(words, '', 'neutral', link(t('upgrade.first_start.view_progress'), 'upgrade', 'text-btn'))}</section>`;
  }
  function firstStartActive(f) {
    const active = f.active;
    if (!active) return '';
    const title = active.stage === 'backup' ? t('upgrade.first_start.writing_backup_named', {name: backupName(active.backup)}) : active.stage === 'family' ? t('upgrade.first_start.moving_family', {name: familyName(active.family)}) : t(UPGRADE_STAGES[active.stage]);
    return plainRow({name: title, line: t('upgrade.first_start.since', {when: when(active.since)})});
  }
  function firstStartBody(f) {
    const done = new Set(f.families_done || []);
    const family = (name) => { const [tone, word] = FAMILY_MARKS[f.active?.family === name ? 'running' : done.has(name) ? 'done' : f.family_failed === name ? 'failed' : 'waiting']; return objectRow({lead: tile('task', 'neutral'), name: familyName(name)}, {key: 'family:' + name, props: [badge(tone, t(word))]}); };
    const backup = (b) => {
      const name = b.workspace || 'machine';
      const why = b.kept_for_good === false ? t('upgrade.first_start.backup_not_for_good') : b.writing && b.written_bytes != null ? t('upgrade.first_start.backup_progress', {written: size(b.written_bytes), total: size(b.bytes)}) : b.generation ? t('upgrade.first_start.backup_kept') : b.written || b.writing ? '' : t('upgrade.first_start.backup_written', {size: size(b.bytes), free: size(b.free_after)});
      const mark = b.writing ? badge('running', t('upgrade.first_start.writing_backup')) : b.written ? badge('verified', t('Done')) : '';
      return objectRow({lead: tile('file', 'neutral'), name: backupName(name), why: html`${why}${locatorCell(b.repository)}`}, {key: 'backup:' + name, props: [mark]});
    };
    const workspaces = (f.workspaces || []).map((w) => objectRow({lead: tile('file', 'neutral'), name: folder(w), why: ''}, {key: 'workspace:' + w}));
    const stopped = f.refusal ? noteLine(t('upgrade.first_start.not_moving'), f.refusal, 'warning') : '';
    return html`${stopped}${upgradeGroup(t('Backups'), (f.backups || []).map(backup), false, (f.backups || []).some((b) => b.kept_for_good === false) ? '' : t('upgrade.first_start.backups_stay'))}${upgradeGroup(t('upgrade.first_start.workspaces'), workspaces, false)}${upgradeGroup(t('upgrade.first_start.families'), (f.families || []).map(family), false)}`;
  }
  /* What it takes, said before it begins: time and space on each drive. */
  function firstStartTakes(f) {
    if (!['PENDING', 'ENDED'].includes(f.state) || !f.room) return '';
    const time = durationText(Math.max(1, Math.ceil(f.seconds / 60)) * 60000);
    const room = f.room.map((d) => {
      const letter = /^([A-Z]):$/i.exec(d.drive)?.[1];
      const name = letter ? t('upgrade.first_start.room_drive', {drive: letter}) : t('upgrade.first_start.room', {drive: d.drive});
      return plainRow({name, line: t('upgrade.first_start.room_needed', {size: size(d.needed), free: size(d.free)})});
    });
    return html`${plainRow({name: t('upgrade.first_start.time'), line: t('upgrade.first_start.time_about', {time})})}${room}`;
  }
  const FIRST_START_STATES = {RUNNING: ['running', 'upgrade.first_start.running'], ENDED: ['failed', 'Stopped'], FAILED: ['failed', 'Stopped'], COMPLETED: ['verified', 'upgrade.first_start.completed']};
  function upgradePage() {
    if (!upgrade.read && typeof queueMicrotask === 'function') queueMicrotask(() => void readUpgrade());
    const v = upgrade.value, first = v?.first_start;
    const refused = upgrade.refused ? notRead(t('Upgrade overview needs attention'), upgrade.refused, '', btn(t('Read again'), 'upgrade-read', '', 'button compact')) : '';
    const drawn = (body) => html`${objectHead(say('version'))}${rooms(body)}`, notes = !v?.installed?.notes ? '' : html`<a class="text-btn compact" href="${v.installed.notes}" target="_blank" rel="noopener noreferrer"${controlAttrs('text-btn compact')}>${say('version_notes')}${icon('outside')}</a>`;
    const stands = (rows, state, tools, foot = '') => plainRows(`AlphaLattice ${version()}`.trim(), rows, {key: 'version', ic: 'info', note: state, tools, foot});
    if (!v) return drawn(refused || skeleton('rows'));
    const ack = v.acknowledged, current = ack && ack.set_hash === v.installed?.set_hash;
    const moving = first && FIRST_START_STATES[first.state];
    const again = (v.studies || []).filter((x) => x.state === 'CHANGED').length + (v.reviews || []).filter((x) => x.state === 'CHANGED').length;
    const unconfirmed = first ? 'upgrade.first_start.awaiting_confirmation' : again ? '' : 'Not acknowledged';
    const state = moving ? stateLine(moving[0], {word: t(moving[1])}) : current ? stateLine('verified', {word: html`${t('Acknowledged')} ${when(ack.acknowledged_at)}`}) : v.show && unconfirmed ? stateLine('review_pending', {word: t(unconfirmed), next: ''}) : '';
    const action = first ? 'upgrade.first_start.begin' : again ? 'upgrade.acknowledge_older_results' : 'Acknowledge';
    const primary = v.show && v.next_requests?.acknowledge ? btn(t(upgrade.sending ? 'Acknowledging' : action), 'upgrade-acknowledge', '', 'button primary') : '';
    // what only has to run again is the sentence above, never a list
    const listed = (all) => (all || []).filter((x) => !['CURRENT', 'CHANGED'].includes(x.state));
    const studies = listed(v.studies).map((x) => objectRow({lead: tile('lab', 'warning'), name: LiveViews.nameOf({task_id: x.task_id, task_kind: 'research_experiment'}).name, why: studyWhy(x), to: {action: 'task-result', value: x.task_id}}, {key: 'study:' + x.task_id, props: [upgradeMark(x.state)]}));
    const reviews = listed(v.reviews).map((x) => objectRow({lead: tile('review', 'warning'), name: html`${t('Review')}${x.published_at ? html` · ${when(x.published_at)}` : ''}`, why: t(REVIEW_WHY[x.state] || ''), to: LiveViews.reviewWay(x.review_publication_hash, null)}, {key: 'review:' + x.review_publication_hash, props: [upgradeMark(x.state)]}));
    const tasks = (v.tasks || []).map((x) => { const task = Data.tasks().find((y) => y.task_id === x.task_id) || {task_id: x.task_id, task_kind: x.task_kind}, next = x.state === 'RESUMABLE' ? '' : factsRef(t('Next step'), html`<p>${t('The code installed now cannot resume this Task; cancel it and plan the same work again.')}</p>`); return objectRow({lead: tile('task', 'warning'), name: LiveViews.nameOf(task).name, why: x.state === 'RESUMABLE' ? t('It resumes under the installed code; its recovery view offers the way.') : x.resume_refusal ? coded(x.resume_refusal) : '', to: {action: 'task', value: x.task_id}}, {key: 'task:' + x.task_id, columns: ['state', 'next'], props: [upgradeMark(x.state), next]}); });
    const unread = v.acknowledgement_unreadable ? noteLine(t('The last acknowledgement does not read'), coded(v.acknowledgement_unreadable), 'warning') : '';
    const taskRefusals = (v.refusals || []).map(r=>refusal(r,'warning',{catalog:true,more:html`<p>${t('Task')} ${hashCell(r.task_id)}</p>`,next:prerequisiteWays(r.next_requests)}));
    const none = !studies.length && !reviews.length && !tasks.length;
    const body = none ? '' : html`${upgradeGroup(t('Studies'), studies)}${upgradeGroup(t('Reviews'), reviews)}${upgradeGroup(t('Waiting Tasks'), tasks)}`;
    if (first) return drawn(html`${refused}${stands(html`${first.state === 'RUNNING' ? firstStartActive(first) : html`<p class="sheet-body">${t('upgrade.first_start.lede')}</p>${firstStartTakes(first)}`}`, state, primary)}${firstStartBody(first)}`);
    // what the new version asks of the person, before the records: what runs again, what only reads back
    const broken = [...(v.studies || []), ...(v.reviews || [])].filter((x) => ['INTEGRITY_FAILED', 'UNREADABLE'].includes(x.state)).length, held = (v.tasks || []).filter((x) => x.state !== 'RESUMABLE').length;
    const impact = broken ? t('workbench.page.settings_impact_broken', {n: count(broken)}) : held ? t('workbench.page.settings_impact_held', {n: count(held)}) : again ? t('workbench.page.settings_impact_again', {n: count(again)}) : say('impact_none');
    return drawn(html`${refused}${unread}${taskRefusals}${stands(plainRow({name: impact, line: again ? t('upgrade.older_results_confirmation') : say(primary ? 'version_confirm' : 'version_kept')}), state, html`${notes}${primary}`)}${body}`);
  }
  function page() {
    const row = hashParams().get('row'), asked = ASKED[row];
    if (row && landed !== row) { landing = landed = row; if (!asked) replaceHash({row: ''}); }
    if (!row) landed = '';
    if (landing && typeof requestAnimationFrame === 'function') requestAnimationFrame(land);
    // each group is a section of the page, so an answer that arrives redraws its own and an open menu in another stays open
    const groups = [asked && ['', asked()], [say('runs'), html`${updateRow()}${noticeRow()}${networkRow()}`, 'clock'], [say('limits'), limitRows(), 'measure', say('limits_each')], [say('workspace'), workspaceRow(), 'cube'], [say('look'), look(), 'sun']].filter(Boolean);
    return html`${objectHead(t('Settings'), '', '', '', [], {plain: true})}${rooms(groups.map(([title, rows, ic, foot]) => plainRows(title, rows, {ic, foot})))}`;
  }
  return {page, rooms, size, version, setStorageCap, editStorageCap, observeStorageCap, setNetwork, setUsage, rereadUsage, observeUsage, readLimits, observeLimits, setUpdate, upgrade: upgradePage, upgradeNotice, readUpgrade, acknowledge, dailyUpdate, rereadUpdate, observeUpdate, told, updateState};
})();

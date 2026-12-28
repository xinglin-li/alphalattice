/* A strategy's activation (U73; LS1, OW12): a completed book of an installed research strategy, run over its
 * whole support, runs the strategy forward by a person's press on the Plugins page. The Host's CONTROLS answer for the book's package says
 * whether it runs forward and names what it offers (`activation.next_requests`: `activate` the newest book it would admit,
 * `deactivate` while it runs or its package moved) and, for a book it would refuse, why (`held`). Only what the Host named is
 * offered; the activation's own answer -- its next decision session, horizon and models, with no fit run -- is shown once it is
 * bound. A refusal is said in the Host's words. */
const LiveActivation = (() => {
  const S = {pkg: '', value: null, error: '', busy: false, pending: null, ticket: 0};
  async function read(pkg) {
    const ticket = ++S.ticket;
    Object.assign(S, {pkg, value: null, error: ''});
    try {
      const b = await Data.readShared('/api/controls?' + new URLSearchParams({strategy_package_id: pkg}));
      if (ticket === S.ticket) S.value = b.activation || {status: 'INACTIVE'};
    } catch (e) { if (ticket === S.ticket) S.error = String(e?.message || e); }
  }
  /* a strategy's dates as its owner states them (`strategy_dates`), each with its words on hover --
   * the information cutoff (an undetermined one names its missing sources and never shows its latest dated information
   * as the cutoff); the trading start, the first actionable session positions are held from (a conditional one says so);
   * a forward book decided before it, its sessions to then a causal replay in-sample, never out-of-sample. A field the
   * owner does not state reads as not stated; nothing here is computed. */
  const unstated = (word) => hint(t(word), t('Its owner does not state it yet.'));
  function datesOf(d) {
    if (!d) return {replayRange: '', startValue: unstated('Not stated'), cutoffValue: unstated('Not stated')};
    const missing = (d.information_sources || []).filter((s) => s.detail).map((s) => t(s.detail));
    const why = [t('The information cutoff cannot be determined from every required sealed record.'), ...missing, d.latest_dated_information ? t('Its latest dated information is {date}; that is not the cutoff.', {date: d.latest_dated_information}) : ''].filter(Boolean).join(' ');
    // the forward book decided before the trading start: said once, the replayed range in the owner's words
    const decided = d.forward_book_first_decided_session, r = d.replayed_in_sample_forward_sessions;
    const before = Boolean(decided && d.first_actionable_session && decided < d.first_actionable_session);
    const range = r?.count ? t('{first} to {last}', {first: r.first_session, last: r.last_session}) : '';
    const replayRange = !before ? '' : html`${t('Decided from {date}', {date: decided})}${r?.count == null ? html` · ${t('In-sample replay not determined')}` : html` · ${t('workbench.page.count_sessions_replayed_in_sample', {n: count(r.count)})}${range ? html` (${range})` : ''}`}`;
    // the date alone, its words on hover
    const startValue = d.first_actionable_session === undefined ? unstated('Not stated') : d.first_actionable_session ? hint(d.first_actionable_basis === 'IF_ACTIVATED' ? t('{date} if activated', {date: d.first_actionable_session}) : d.first_actionable_session, t(d.first_actionable_detail || '')) : hint(t('Not determined'), t(d.first_actionable_detail || ''));
    const cutoffValue = d.information_cutoff ? hint(d.information_cutoff, t(d.information_cutoff_detail || '')) : hint(t('Not determined'), why);
    return {replayRange, startValue, cutoffValue};
  }
  /* the book's Evidence and CRO review at the decision, as its owner states it
   * on the activation offer and its answer -- reviewed (its publication date and the CRO's route; on hover the
   * owner's words, the evidence's date and what the preparation coverage counts), not reviewed, or no book named;
   * a standing the owner does not state reads as not stated, never inferred. */
  function reviewOf(r) {
    if (!r) return '';
    if (r.status !== 'REVIEWED') return hint(t(r.status === 'NOT_REVIEWED' ? 'Not reviewed' : 'Not available'), t(r.detail || ''));
    const prepared = r.coverage?.prepared || {};
    const words = [t(r.detail || ''), r.evidence_as_of ? t('Evidence as of {date}.', {date: String(r.evidence_as_of).slice(0, 10)}) : '', ...(r.cutoff_words || []).map((said) => t(said)),
      Number.isFinite(prepared.packets) ? t('{a} of {n} analysis-linked packets carry a preparation receipt.', {a: count(prepared.with_preparation_receipt ?? 0), n: count(prepared.packets)}) : '',
      prepared.detail ? t(prepared.detail) : ''].filter(Boolean).join(' ');
    return hint(html`${t('Reviewed {date}', {date: String(r.published_at || '').slice(0, 10)})}${r.cro?.route ? html` · ${codeWords(r.cro.route)}` : ''}`, words);
  }
  // the activation's dates, as the confirmation and its answer say them: the cutoff, the trading start, the replay
  const decisionRows = (dates) => [[t('Information cutoff'), dates.cutoffValue], [t('Trading start'), dates.startValue], ...(dates.replayRange ? [[t('Forward book'), dates.replayRange]] : [])];
  const ACTIVATION_STAGES=[['book','Review and schedule'],['models','Model grants'],['seed','Calibration seed'],['checkpoint','Checkpoint and publication'],['bind','Manifest binding']];
  const activationTiming=(value)=>kv(ACTIVATION_STAGES.filter(([stage])=>value.activating?.stage===stage || value.stage_seconds?.[stage]!=null).map(([stage,word])=>[t(word),durationText(Number(value.activating?.stage===stage ? value.activating.elapsed_seconds : value.stage_seconds[stage])*1000)]));
  /* What the Host offers for this strategy now, its stop or its start, or why it offers neither. */
  async function turn(pkg) {
    if (S.busy) return;
    await read(pkg);
    const a = S.value || {}, next = a.next_requests || {}, kind = next.deactivate ? 'deactivate' : 'activate';
    if (next[kind]) return confirm(kind);
    openDialog(t('Strategy'), codeWords(pkg), html`<p>${S.error ? explainCode(S.error) || S.error : t(a.held?.detail || a.detail || 'Needs a run over its whole support before activation.')}</p>`, btn(t('Close'), 'close', '', 'button'), 'alert');
  }
  /* A person's activation or stop, confirmed with what it binds or removes; the request is the one the Host named. */
  function confirm(kind) {
    const a = S.value, request = a?.next_requests?.[kind];
    if (!request || !Data.offers(request.operation) || S.busy) return;
    const activate = kind === 'activate';
    const operation = activate ? 'STRATEGY_ACTIVATE_RUN' : request.operation;
    if (!Data.offers(operation)) return;
    S.pending = {kind, path: Data.route(operation), payload: activate ? {task_id: request.task_id} : {strategy_package_id: request.strategy_package_id}};
    const facts = activate ? [[t('Strategy'), codeWords(S.pkg)], [t('Book'), html`<span class="mono">${short(request.task_id)}</span>`], ...decisionRows(datesOf(a.strategy_dates)), ...(a.review_standing ? [[t('Review'), reviewOf(a.review_standing)]] : [])]
      : [[t('Strategy'), codeWords(S.pkg)], ...(a.book_task_id ? [[t('From the book'), html`<span class="mono">${short(a.book_task_id)}</span>`]] : []), ...(a.horizon ? [[t('Horizon'), a.horizon]] : [])];
    openDialog(t('Strategy · explicit confirmation'), t(activate ? 'Run this strategy forward from this book?' : 'Stop running this strategy forward?'),
      html`${kv(facts)}<p class="caption">${t(activate ? 'Activation binds its models, seed and opening state from this book and fits nothing; the daily research update then continues it.' : 'Its bindings are removed and the daily research update no longer continues it; its history stays readable.')}</p>`,
      btn(t(activate ? 'Activate' : 'Stop'), 'activation-commit', '', 'button primary', true));
  }
  async function commit() {
    const p = S.pending;
    if (!p || S.busy) return;
    S.pending = null; S.busy = true; closeDialog();
    try {
      const b = await Data.post(p.path, p.payload);
      if (p.kind === 'activate' && b.task_id) await LiveTasks.open(b.task_id, undefined, (answer) => { if (answer.activation_result) bound(answer.activation_result); again(); });
    } catch (e) { openDialog(t('Strategy'), t('Not done'), refusal(e.body || {detail: e.message}), btn(t('Close'), 'close', '', 'button'), 'alert'); }
    finally { S.busy = false; again(); }
  }
  /* What stands of the strategies is asked for again: on the page of plugins, on their own, and which the daily update follows. */
  function again() { LiveStrategies.again(); Researches.again(); void Settings.rereadUpdate(); }
  /* What the activation bound, as its answer says: the next decision session, the horizon, each component's models
   * (the fits it reuses), and that it fitted nothing. */
  function bound(b) {
    const dates = datesOf(b.strategy_dates);
    const models = (b.models || []).map((m) => [codeWords(m.component_id), t('workbench.page.count_fits_reused', {n: count(Number(m.reused_fits) || 0)})]);
    openDialog(t('Strategy'), t('Runs forward'), html`${kv([...decisionRows(dates), ...(dates.replayRange ? [] : [[t('Next decision session'), b.next_decision_session || '']]), [t('Horizon'), b.horizon || ''], ...models, [t('Models fitted'), count(b.fit_calls ?? 0)], ...(b.review_standing ? [[t('Review'), reviewOf(b.review_standing)]] : [])])}${activationTiming(b)}<p class="caption">${t('Positions are held only from the trading start; its daily research update continues the forward book.')}</p>`, btn(t('Close'), 'close', '', 'button'));
  }
  async function controls(value) {
    const {operation,...fields}=JSON.parse(value);
    if(S.busy || operation!=='CONTROLS' || !Data.offers(operation)) return;
    S.busy=true;
    try {
      const b=await Data.readShared(Data.route(operation)+'?'+new URLSearchParams(fields)), a=b.activation || {};
      const book=a.next_requests?.activate?.task_id || a.book_task_id;
      const values=(b.controls || []).map(row=>[
        t(row.label),b.template?.[row.control_id] ?? row.default_value ?? ''
      ]);
      const fixed=(b.frozen || []).map(row=>[
        t(row.label),html`${row.frozen_display}${row.reason ? html` · ${t(row.reason)}` : ''}`
      ]);
      const way=a.status==='ACTIVE'
        ? t('Open the current book and ask the person to Stop it, then read controls again before activation.')
        : t('Open the offered book to check whether it is newer and reviewed; otherwise preview a new book from current data.');
      const facts=kv([
        [t('Strategy'),b.strategy_package_id],
        [t('Activation'),codeWords(a.status || 'INACTIVE')],...values,...fixed
      ]);
      const detail=html`${facts}<p>${way}</p>
        ${a.held ? refusal(a.held) : ''}
        ${a.detail ? html`<p>${t(a.detail)}</p>` : ''}`;
      const ways=html`
        ${book ? btn(t('Open the book'),'task-result',book,'button') : ''}
        ${b.next_requests?.preview ? btn(t('Preview'),'book-plan',JSON.stringify(b.next_requests.preview),'button primary') : ''}`;
      openDialog(t('Portfolio controls'),codeWords(b.strategy_package_id),detail,ways);
    } catch(e) { openDialog(t('Portfolio controls'),t('Not read'),refusal(e.body || {detail:e.message})); }
    finally { S.busy=false; }
  }
  return {turn, confirm, commit, controls};
})();

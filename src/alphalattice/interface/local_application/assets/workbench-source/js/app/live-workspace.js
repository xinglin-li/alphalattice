/* Workspace interaction over existing authenticated operations. No data/science authority here.
 *
 * Five pages over the workspace's owners. The welcome page is the preparation scene: before a
 * Task exists it says what one explicit preparation would do and offers the owner's preview;
 * once a Task is recorded it shows that Task the way its owners describe it, and once the input
 * is verified, the exact input and the one next step. The data page is the returning user's
 * scene: the workspace's freshness in the owner's own cutoffs, one explicit incremental update
 * (previewed, confirmed, then observed in the shared work area with maintenance's own stages
 * and units), and the way to the input versions. Issues, inputs and storage explain the data
 * owner's decisions, the immutable input versions and the bounded storage in the owners' facts.
 * Reading here starts nothing; a scene's readback and recovery view are re-read on the activity
 * cadence while its Task moves, and the page is repainted in place. */
/* The preparation's five steps as the design lists them; `marks` (stage id -> {lifecycle,
 * evidence}) is Task Control's record of each stage; without it the list is the plain roster. Five drawn steps are never five equal durations. */
const PREPARATION_STEPS = ['freeze_sources', 'prepare_data', 'prepare_features', 'publish_inputs', 'verify_inputs'].map((id) => [id, STAGES[id].word, STAGES[id].note]);
const LiveWorkspace = (() => {
  const pages = new Set(['data', 'issues', 'inputs', 'storage']);
  // The preparation scene's key is `welcome` (its reads, its route param, its kept area); the
  // page that hosts it is the Home, so the scene reads `here()` where a page is meant.
  const here=()=>app.page==='overview' ? 'welcome' : app.page;
  const reads = {welcome:'/api/workspace/preparation', data:'/api/data-update',
    issues:'/api/workspace/data-issues', inputs:'/api/research-inputs', storage:'/api/workspace/storage'};
  // a request the owner composed goes to its operation's route as the session names it
  function requestStep(request, expectedOperation) {
    if(!request || request.operation!==expectedOperation || !Data.offers(expectedOperation))
      throw Error(t('Data request is not available. Refresh this page.'));
    const {operation,...payload}=request;
    return [Data.route(operation),payload];
  }
  async function previewIssue(request) {
    try { return await Data.post(...requestStep(request,'DATA_ISSUE_PREVIEW')); }
    catch(error) {
      if(error.body?.failure_code!=='feature_input.case_no_longer_pending')throw error;
      await refresh('issues');
      S.error=explain(error.body.failure_code);
      setNotice('Data issues changed; review the current cases before choosing again.');
      return null;
    }
  }
  const states = new Map();
  const S = {busy:false, pending:null, revision:0, family:'', options:new Map(), notice:'', noticePage:'', error:'', observing:null, watch:null};
  const noticeFor=(page)=>S.notice && S.noticePage===page ? S.notice : '';
  const W = LiveWorkArea, {clockText, readAge, staleFor, clockOf, shownStageOf} = W;
  const readWhen = (state) => when(new Date(state.readAt || Date.now()).toISOString()); // the last successful read, as an instant (law 133)
  /* The Task a scene tells: the route's `preparation` (welcome) or `update` (data) -- an explicit
   * choice, kept until another is chosen -- or none: a bare entry reads the owner's current
   * Task. Discovery never turns that current view into a selected historical record. */
  const SCENE_ROUTE={welcome:'preparation',data:'update'};
  const selectedTask=(page)=>SCENE_ROUTE[page] && typeof hashParams==='function' ? (hashParams().get(SCENE_ROUTE[page]) || null) : null;
  const pinTask=(page,id)=>{ if(typeof replaceHash!=='function' || here()!==page) return false; replaceHash({[SCENE_ROUTE[page]]:id}); return true; };
  const REFUSALS={
    'workspace_preparation.task_not_found':'No preparation Task has this id in this workspace.','workspace_preparation.task_kind_mismatch':'This Task is not a workspace preparation; it has its own page.',
    'workspace_data_update.task_not_found':'No data update Task has this id in this workspace.','workspace_data_update.task_kind_mismatch':'This Task is not a data update; it has its own page.'};
  const refusalOf=(message)=>Object.keys(REFUSALS).find(code=>String(message || '').startsWith(code)) || null;
  const awaitingPreparation=state=>state?.body?.status==='AWAITING_PREPARATION';
  const stringify = v => v == null ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v);
  const facts = rows => kv(rows.map(([k,v]) => [t(k),stringify(v)]));
  const said = (code) => code ? html`<span class="coded" data-tip="${code}">${codeWords(code)}</span>` : ''; // law 80: an owner's code in words, the code on hover
  const action = (label,name,value='',reason='',cls='button compact') => typedBtn(t(label),'workspace-'+name,value,cls,S.busy?t('Waiting for the product owner'):reason);
  const primary = (label,name,value='',reason='') => typedBtn(t(label),'workspace-'+name,value,'button primary',S.busy?t('Waiting for the product owner'):reason);
  const task = b => b?.task_id ? action('Inspect task','task',b.task_id) : '';
  const get = page => states.get(page)?.body;
  const readView = id => Data.readShared('/api/tasks/recovery?'+new URLSearchParams({task_id:id}));
  const dateOr=(v)=>v || '';
  function invalidate() { S.revision++; S.pending=null; S.error=''; }
  const setNotice=(text)=>{ S.notice=text || ''; S.noticePage=here(); };
  /* The owners' typed codes, in words a reader can act on. The code stays beside the text. */
  const CODES={
    'local_web.service_unreachable':'The service did not answer: nothing was read or sent. It may be stopped or restarting; read again once it answers.',
    'local_web.service_answer_unreadable':'The service answered with something other than its JSON: nothing is inferred from it. Read again once it answers.',
    'workspace_maintenance.manifest_update_consent_required':'The membership check found a changed candidate manifest (index members moved), and the data owner holds it as a pending transition: it asks for a new update plan that consents to it before any fetch. Preview an update; the transition it names is what you confirm.',
    'workspace_maintenance.initialization_consent_required':'The workspace is not initialized for research: the preparation on the Workspace page is the consent the data owner asks for before any update.',
    'workspace_data_update.not_configured':'This workspace has no maintained data yet: a daily update maintains a prepared workspace. One explicit preparation makes it usable; nothing starts by opening this page.',
    'data.truth_review_required':'A data decision is needed before this Task can continue: the data owner found an unexplained move and asks for a permitted response, which the agent takes under the first use\'s delegation or asks the person for in one line.',
    'workspace_data_update.source_access_not_admitted':'Source access is not admitted in this service: the configured provider cannot be reached from here. Nothing was fetched.',
    'data.full_history_audit_approval_required':'data.full_history_audit.rerun',
    'workspace_data_update.retry_not_due':'The owner\'s retry time has not come yet; continuing is refused until it is due.',
    'workspace_preparation.retry_not_due':'The owner\'s retry time has not come yet; resuming is refused until it is due.', // Owner refusal.
    'data.rate_limited':'The market data provider limited the requests; the work waits and resumes from every listing already fetched.',
    'data.provider_timeout':'The market data provider did not answer in time, after its retries: a listing that timed out is recorded as failed in this run while the others go on, and a universe source that timed out stops the step. No retry time is set; continue once the provider answers.', // no owner defers on a timeout
    'data.provider_session_unstable':'The market data provider\'s session was unstable; the work waits and resumes from every listing already fetched.',
    'workspace_data_update.stale_plan':'The workspace moved beneath this plan; preview the update again.',
    'workspace_data_update.membership_review_required':'The membership the Panel admits changed during this update: plan again against the new membership.',
    'workspace_maintenance.cancelled_at_safe_checkpoint':'The update was cancelled at a safe checkpoint; listing work already done stays with the maintenance operation.',
    'feature_input.case_no_longer_pending':'This case is no longer pending; the owner reassessed it.',
    'feature_input.case_expired_reassess_required':'The options of this case expired; the owner must reassess it (run the update again) before a decision is confirmed.',
    'feature_input.option_changed':'The option changed since it was shown; preview the decision again.',
    'feature_input.resolution_conflict':'A different decision is already recorded for this case.',
    'feature_input.resolution_policy_changed':'The decision policy changed since this case was raised; the owner must reassess it.',
    'research_input.source_changed_preview_again':'The prepared data changed since this publication was previewed; preview it again.',
    'research_input.publication_plan_stale':'Another version was published since this preview; preview again.',
    'research_input.qualified_data_update_required':'The workspace is not research-ready; a qualified data update comes first.',
    'storage.input_pin_unavailable':'This version cannot be retained: its source files are not present.',
  };
  const explain=(code)=>code ? (CODES[code] ? t(CODES[code]) : '') : '';

  /* `quiet` is the scene's own re-read on the activity cadence: no loading banner, no full
   * render; the page is patched in place with its reading state kept. */
  async function refresh(page=here(), cursor='', quiet=false) {
    if (!reads[page]) return;
    if(!quiet) invalidate();
    const previous=states.get(page);
    const wanted=selectedTask(page);
    // What stays on the page while it reads again are the same Task's facts; a read for
    // another Task (or for the latest, after a chosen one) starts from nothing, so a failed or
    // late answer is only ever kept, marked or shown as the Task it was asked for.
    const same=!SCENE_ROUTE[page] || (previous?.requested ?? '')===(wanted || '');
    const state={body:same ? get(page) : null,view:same ? previous?.view || null : null,viewError:'',readAt:same ? previous?.readAt || 0 : 0,stale:same ? previous?.stale || null : null,loading:!quiet,error:'',requested:wanted || '',lateReads:same ? previous?.lateReads || 0 : 0};states.set(page,state);
    state.decisionStamp=previous?.decisionStamp;
    if(!quiet) render();
    const beside=page==='data' && (!quiet || !states.get('issues')); // the issues are asked for with the update they stand beside, never after it
    if(beside) void refresh('issues','',true);
    try {
      const query=cursor ? {history_cursor:cursor} : wanted ? {task_id:wanted} : null;
      const body=await Data.readShared(reads[page]+(query ? '?'+new URLSearchParams(query) : ''),true);
      if (states.get(page)!==state) return;
      state.body=body;
      if(page==='welcome') {
        // Workspace discovery (the notice on other pages, the bare-entry routing) is the
        // latest preparation's story; reading an earlier Task on request changes nothing there.
        if(!body.selected || !body.latest_task_id || body.task_id===body.latest_task_id) Data.setPreparation(body);
        else {
          try {
            const current=await Data.readShared(reads.welcome,true);
            if(states.get(page)!==state) return;
            Data.setPreparation(current);
          } catch { /* the current preparation read cannot invalidate this historical record */ }
        }
        if(states.get(page)!==state) return;
      }
      if(page==='data' && body.inputs) Data.setWorking(body);
      if(SCENE_ROUTE[page]) {
        // The recovery view of the readback's Task; if that read fails the previous view is
        // kept as the last observation and the scene says it is not current.
        let view=null, viewError='';
        if(body.task_id) { try { view=await readView(body.task_id); } catch(e) { viewError=e.message; } }
        if (states.get(page)!==state) return;
        if(body.task_id && !view && state.view?.task_id===body.task_id) { state.viewError=viewError; state.stale=notCurrent(state,viewError); }
        else { state.view=view; state.viewError=viewError; state.recovered=Boolean(state.stale); state.stale=null; state.readAt=Date.now(); }
        if(body.task_id) {
          const spec=SCENES[page];
          // The answer is absorbed into this scene and Task's state: the visible area when
          // this page is shown, otherwise the kept state -- a late answer to a page the
          // reader has left never takes over the area another scene is showing.
          const area=here()===page ? W.areaFor(spec,body.task_id) : W.entryFor(spec,body.task_id);
          // A completion observed by this page (moving at the previous read, verified now) is
          // accented once, never on a first paint.
          const wasMoving=previous?.view?.task_id===body.task_id && stateMoving(previous.view.lifecycle);
          if(wasMoving && view?.lifecycle==='SUCCEEDED' && spec.completedNow(body)) area.accent=true;
          spec.absorb(body,state,area);
          W.noteTransition(view,area);
        }
        // While a preparation runs, what the person can already see (PREPARATION_PREVIEW): a
        // read beside the Task's, never an input; a failed read shows nothing.
        if(page==='welcome' && body.task_id && stateMoving(view?.lifecycle)) {
          let shown=null;
          try { shown=await Data.readShared('/api/workspace/preparation/preview?'+new URLSearchParams({task_id:body.task_id}),true); } catch { /* the preview is optional; the Task's own facts stand */ }
          if(states.get(page)!==state) return;
          state.preview=shown;
        } else if(page==='welcome') state.preview=null;
        // The verified input's recorded cutoff and file presence come from the input owner.
        if(page==='welcome' && body.inputs?.length && !get('inputs')) await refresh('inputs','',true);
      }
      state.loading=false;
      // the Data overview's figures read the cases beside the update, quietly --
      // on an explicit read, and again when the update's lifecycle moved (a stop raises a case)
      if(page==='data' && !beside && state.view?.lifecycle!==previous?.view?.lifecycle) void refresh('issues','',true);
      // Data issues' next page joins the cases read before it (F2: the lobby holds every case read)
      if(page==='issues' && cursor && previous?.body?.issues) body.issues=[...previous.body.issues.filter(x=>!(body.issues || []).some(y=>y.case.case_token===x.case.case_token)),...(body.issues || [])];
      if(page==='issues')S.options=new Map([...S.options].filter(([key])=>body.issues?.some(v=>v.case.case_token===key)));
      if(page==='inputs')Data.setInputs(body);
      if(page==='inputs'&&!S.family)S.family=body.inputs?.[0]?.input_id || '';
    } catch(e) {
      if(states.get(page)!==state) return;
      state.loading=false;
      // A read that fails after a successful one keeps what was read and marks it as not
      // current, whether the scene re-read on its cadence or the person pressed Refresh:
      // `quiet` chooses how the page is drawn, never whether the retained facts are current.
      // The owners were not reached, and nothing about the Task is inferred from that.
      // A typed refusal of the chosen Task is not an outage: nothing of another Task stays
      // on the page as if it were the chosen one.
      if(SCENE_ROUTE[page] && refusalOf(e.message)) { state.body=null; state.view=null; state.stale=null; state.error=e.message; }
      else if(SCENE_ROUTE[page] && state.body) state.stale=notCurrent(state,e.message); else state.error=e.message;
    }
    // Backups have independent read authority; an inventory refusal cannot hide recovery.
    if(page==='storage' && !quiet) void readBackups(); // reading makes none
    if(quiet) patchMain(); else render();
  }
  /* The page's own fact about its reads: since when the owners have not answered, how many
   * reads failed and the last refusal. It is never a Task fact and never changes one. */
  const notCurrent=(state,error)=>({since:state.readAt || Date.now(),error,failures:(state.stale?.failures || 0)+1,at:Date.now()});
  /* Called on the activity cadence: while a scene's Task moves (or its view is not read yet),
   * the readback and the recovery view are read again; nothing is read on another page. The
   * Task's projection as the activity feed and the Task Center keep it counts too: a resume or
   * a continuation confirmed elsewhere moves the Task before this scene has read it again. */
  function observe() {
    if(S.busy || S.observing) return;
    if(!SCENE_ROUTE[here()]) return settleWatched();
    const page=here()==='data' && awaitingPreparation(states.get('data')) ? 'welcome' : here(), state=states.get(page);
    if(!state?.body || state.loading) return;
    const issueState=states.get('issues'), tokens=new Set((issueState?.body?.issues || []).map(x=>x.case.case_token)), activity=typeof LiveActivity==='undefined' || !LiveActivity.state || !LiveActivity.retained ? null : LiveActivity.state();
    const ordinal=activity?.epoch && !activity.stale && !activity.error ? Math.max(0,...LiveActivity.retained().flatMap(g=>g.items || []).filter(x=>x.schema_kind==='ProductOperationObserved' && x.payload?.operation==='DATA_ISSUE_CONFIRM' && x.payload.phase==='RETURNED' && x.payload.status==='CONFIRMED_PENDING_REVALIDATION' && tokens.has(x.payload.subject?.data_issue_case_token)).map(x=>x.ordinal)) : 0;
    const stamp=ordinal ? activity.epoch+':'+ordinal : '';
    if(stamp && issueState.decisionStamp!==stamp) {
      issueState.decisionStamp=stamp;
      const origin=here();
      S.observing=Data.refreshDecisions().then(()=>{if(here()===origin)return refresh('issues','',true);}).finally(()=>{S.observing=null;});
      return;
    }
    // A preparation admitted elsewhere can arrive after Home read an empty workspace.
    if(!state.body.task_id && !(page==='welcome' && !state.body.inputs?.length && !selectedTask(page) && Data.tasks().some(x=>x.task_id && x.task_kind==='workspace_preparation'))) return;
    const v=state.view, projection=Data.tasks().find(x=>x.task_id===state.body.task_id);
    // A projection that no longer agrees with the view (a resumed Task already finished between
    // two reads, a stage verified) is a reason to read the owners again, moving or not.
    const differs=Boolean(v && projection && (projection.lifecycle!==v.lifecycle || projection.verified_stage_count!==v.verified_stage_count));
    const successor=projection && Data.taskSuccessor?.(projection);
    const continued=page==='welcome' && !selectedTask(page) && successor && state.body.task_id!==successor.successor_task_id;
    // The readback and the recovery view are two reads: a Task that completed between them
    // leaves a verified view beside a readback without its receipt. That is read again on
    // the cadence until the owner's readback says so too, a bounded number of times.
    const late=Boolean(v && v.lifecycle==='SUCCEEDED' && !SCENES[page].completedNow(state.body) && state.lateReads<3);
    if(v && !stateMoving(v.lifecycle) && !v.operation_running && !(projection && stateMoving(projection.lifecycle)) && !differs && !continued && !late) return;
    if(late) state.lateReads+=1;
    S.observing=refresh(page,'',true).finally(()=>{S.observing=null;});
  }

  /* A Task admitted or continued from a page without its own scene (a publication from the
   * inputs page, a continuation from the issues page): once the activity feed's projection shows
   * it settled, that page is read again once -- for a publication, its readback (the receipt)
   * first -- and the admission notice gives way to what the Task became. Nothing is read while
   * it moves, and nothing for a Task this page did not admit. Answers whether it started a read. */
  function settleWatched() {
    const watch=S.watch;
    if(!watch || here()!==watch.page) return false;
    const projection=Data.tasks().find(x=>x.task_id===watch.task);
    if(!projection || stateMoving(projection.lifecycle)) return false;
    S.watch=null;
    S.observing=(async()=>{
      if(watch.page==='inputs') { try { states.set('capture',{body:await Data.readShared('/api/research-inputs/readback?'+new URLSearchParams({task_id:watch.task}),true)}); } catch(e) { /* the versions below say what was published */ } }
      await refresh(watch.page,'',true);
      if(S.noticePage===watch.page) { S.notice=t('Task {id} {word}; the page below was read after it settled.',{id:short(watch.task),word:codeWords(projection.lifecycle).toLowerCase()}); if(here()===watch.page) patchMain(); }
    })().finally(()=>{S.observing=null;});
    return true;
  }
  /* Entering a page without its own scene again (the router says the page changed) reads the
   * owner again, quietly, behind what was read before: an update that stopped for a decision or
   * a publication that settled while another page was read is shown as it is now, without
   * pressing Refresh. A first entry reads through `page()`; the scenes keep their own rule. */
  function entered() {
    const name=here(), state=states.get(name);
    if(name==='data' && awaitingPreparation(state)) void refresh('issues','',true);
    if(!pages.has(name) || SCENE_ROUTE[name] || !state || state.loading || S.observing) return;
    if(!settleWatched()) void refresh(name,'',true);
  }
  /* ---- confirmations: the owner's preview, said in its own terms, then one explicit confirm ---- */
  /* What is asked, what it does, and the word that does it. */
  const asksOf=(key,slots)=>({ask:t(`workbench.page.ask_${key}`,slots),said:t(`workbench.page.ask_${key}_said`,slots),go:t(`workbench.page.ask_${key}_go`)});
  const QUESTIONS={backup:()=>asksOf('backup'),'resume-cleanup':()=>asksOf('resume'),capture:(p)=>asksOf('capture',{day:LiveToday.dayOnly(p.after?.panel_through)}),
    cleanup:(p)=>asksOf('cleanup',{size:Settings.size(p.reclaimable_bytes || 0)}),
    issue:(p)=>({ask:optionText(p.option || {}),said:t('workbench.page.ask_issue_said'),go:t('workbench.page.ask_issue_go')}),
    reopen:(p)=>({
      ask:t('workbench.page.reopen_ask',{symbol:p.symbol}),
      said:t('workbench.page.reopen_effect'),
      go:t('workbench.page.reopen_go'),
    }),
    'delete-missing':(v)=>({ask:t('storage.missing_confirm'),said:t('storage.missing_consequence'),rows:missingSummary(v).map(([k,value])=>[t(k),value]),go:t('storage.missing_delete')})};
  function offer(title, preview, steps, page=here(), kind='') {
    S.pending={title,preview,steps,page,revision:S.revision,kind};
    const preparing=steps.some(([p])=>p==='/api/workspace/preparation/confirm'), plain=QUESTIONS[kind]?.(preview);
    if(plain) return void openDialog('',plain.ask,html`<p>${plain.said}</p>${plain.rows ? kv(plain.rows) : ''}`,html`${btn(t('Cancel'),'close','','button')}${steps.length ? typedBtn(plain.go,'workspace-commit','','button primary') : ''}`,'alert');
    const summary=preparing ? preparationSummary(preview) : kind==='update' ? updateSummary(preview) : kind==='issue' || kind==='delegate' ? issueSummary(preview,kind==='delegate') : kind==='continue' || kind==='continue-update' || kind==='continue-preparation' ? continueSummary(preview) : [['Status',preview.status],['Task',preview.task_id]];
    if(kind==='delegate') summary.push(['Task',preview.preparation_task_id]);
    if(kind==='revoke-delegation') summary.splice(0,summary.length,
      ['Grant',short(preview.grant_hash,SHORT.hash)],['Task',preview.preparation_task_id],
      ['Permitted response',optionText({option_id:preview.option_id})],['Expires',when(preview.expires_at)]);
    const CAPTIONS={update:'Confirming admits one update Task through the data owner. It may reach the configured source for the target session; saved research, published input versions and every selection stay unchanged. Nothing is downloaded before this confirmation, and an unchanged workspace is reused exactly rather than rebuilt.',capture:'Confirming admits one publication Task: the prepared data is sealed as a separate immutable version. Existing versions, configured defaults and saved research stay unchanged; selecting the new version is a further explicit step.',issue:'Confirming records your decision for this case. The data owner re-evaluates the source evidence when the update continues; a decision is not proof of qualified data.',delegate:'This Human authorization permits an external executor to confirm only the displayed case, evidence, option and target for the named blocked preparation Task. No effect is applied by issuing it; the executor remains EXTERNAL_AUTOMATION and the owner revalidates at confirmation.',pin:'Retention only decides what cleanup may release; nothing is deleted or downloaded by this change.',backup:'Backing up copies the held state outside the workspace as one new generation, sealed by its hash; nothing in the workspace changes. The owner keeps its newest generations and removes older ones.'};
    const caption=kind==='revoke-delegation' ? 'Revoking stops future delegated confirmations and continuations; recorded decisions and admitted Tasks are not undone.' : preparing ? 'Confirming admits one Task through the preparation owner. It may access the declared sources; saved research, defaults and selections stay unchanged, and nothing else starts.' : CAPTIONS[kind] || 'Only the displayed operation is sent; nothing else is planned or run.';
    openDialog(t('Workspace · explicit confirmation'),t(title),html`${kv(summary.filter(([,v])=>v!=null).map(([k,v])=>[t(k),typeof v==='string'||typeof v==='number'?String(v):v]))}<p class="caption">${t(caption)}</p>`,
      // the owner's other yes, where it offers one: to this change of the index and to its later ones
      html`${preview.next_templates?.confirm_and_later ? action('workbench.page.index_confirm_and_later','commit','later','','button') : ''}${action('Confirm','commit','','','button primary')}`);
  }
  /* The preparation preview in the owner's terms: scope, reuse versus new work, what may use
   * the network, the storage estimate it does not have yet, and what stays unchanged. */
  const SOURCE_MODES = {
    ACQUIRE_APPROVED_SOURCES: 'New work: the declared sources are accessed after confirmation and ten years of daily bars are acquired for every current member.',
    REUSE_QUALIFIED_LOCAL_DATA_NO_DOWNLOAD: 'Reuse: the qualified local market data and Features are reused; nothing is downloaded.',
    REUSE_CAPTURED_SOURCES_REVALIDATE_LOCAL_STATE: 'Continuation: the sources captured by the earlier Task are reused and the local state is revalidated; nothing is captured again.',
  };
  function preparationSummary(p) {
    const rows=[['Target session',p.target_session],['Work',t(SOURCE_MODES[p.source_mode] || p.source_mode || '')]];
    if(p.initial_history_years) rows.push(['Initial history',t('{n} years of daily bars before the target session',{n:p.initial_history_years})]);
    if(p.universe) rows.push(['Universe',p.universe]);
    if(p.quality) rows.push(['Quality thresholds',t('missing ratio at most {r} · at most {n} consecutive missing sessions',{r:p.quality.maximum_missing_ratio,n:p.quality.maximum_consecutive_missing_sessions})]);
    if(p.sources) rows.push(['Sources',html`${p.sources.map(v=>html`<span class="mono">${v}</span><br>`)}`]);
    rows.push(['Network',t(p.source_mode==='REUSE_QUALIFIED_LOCAL_DATA_NO_DOWNLOAD'?'None: no source is accessed.':'The declared sources, only after this confirmation. No data API key is requested.')]);
    rows.push(['Storage',t(p.candidate_count_basis==='KNOWN_AFTER_SOURCE_CAPTURE'?'Estimated by the owner after the sources are captured (the candidate count is known then); not known at this preview.':'Estimated by the owner from the retained scope.')]);
    const estimate=p.resource_estimate, recovery=p.recovery_work;
    if(estimate) {
      if(estimate.cpu_budget!=null) rows.push(['CPU budget',estimate.cpu_budget==='auto'?t('Auto'):t('workbench.page.count_cores', {n: count(estimate.cpu_budget)})]);
      if(estimate.cpu_cores!=null) rows.push(['CPU estimate',t('workbench.page.count_cores', {n: count(estimate.cpu_cores)})]);
      if(estimate.cpu_sampled_at) rows.push(['Load sampled',when(estimate.cpu_sampled_at)]);
      if(estimate.cpu_selection==='RUN_START' && estimate.cpu_detail) rows.push(['CPU scheduling',t(estimate.cpu_detail)]);
      if(estimate.wall_seconds!=null) rows.push([estimate.elapsed_scope==='REMAINING_WORK'?'Estimated remaining time':'Estimated run time',durationText(estimate.wall_seconds*1000)]);
      else if(estimate.wall_status==='UNKNOWN') rows.push(['Estimated remaining time',t('Not estimated')]);
      if(estimate.peak_memory_bytes!=null) rows.push(['Peak memory',html`${bytesWords(estimate.peak_memory_bytes)}${estimate.memory_scope==='FULL_TASK_CONSERVATIVE'?html` · ${t('Full task estimate')}`:''}`]);
      if(estimate.basis) rows.push(['Estimate basis',t(estimate.basis)]);
    }
    if(recovery) {
      for(const [label,key] of [['Reused stages','reused_stages'],['Remaining stages','remaining_stages']]) {
        if(recovery[key]?.length) rows.push([label,recovery[key].map(id=>t(stageOf(id).word)).join(' · ')]);
      }
      if(recovery.sources_may_be_accessed?.length) rows.push(['Sources that may be accessed',recovery.sources_may_be_accessed.join(' · ')]);
      if(recovery.detail) rows.push(['Remaining work',t(recovery.detail)]);
    }
    if(p.resume_from_cancelled_task) rows.push(['Continues from',html`${t('the cancelled Task')} <span class="mono">${short(p.resume_from_cancelled_task)}</span>`]);
    rows.push(['Unchanged',t('Saved research, configured defaults and every selection. No Foundation or strategy is activated.')]);
    return rows;
  }
  /* The update preview: the target session against the cutoffs the workspace holds now, what
   * the owner will do, what may use the source, what it found due, and any change that needs
   * this confirmation (a membership transition or a full-history audit). */
  function updateSummary(p) {
    const before=p.inputs || {}, change=p.change;
    const rows=[['Target session',p.target_session],['Market data now through',dateOr(before.data_through)],['Features now through',dateOr(before.panel_through)]];
    rows.push(['Work',t(p.target_session && before.data_through && p.target_session<=before.data_through ? 'The workspace already holds the target session: the owner checks the due sources and reuses the unchanged data and Features exactly; no Task is admitted when nothing changed.' : 'Fetch the sessions after the current cutoff for every admitted member, maintain the Features and the Panel for them, publish one update receipt; no Factor research.')]);
    rows.push(['Source access',t(p.source_access==='HOST_SUPPLIED_PROVIDER' ? 'The configured provider, after this confirmation; no data API key is requested.' : 'Network access must be admitted explicitly for this service; the owner stops by name otherwise.')]);
    rows.push(['Membership sources',t(p.source_check_due ? 'Due: the current index memberships are read again before the fetch.' : 'Not due: the last membership check stands.')]);
    if(p.candidate_recheck) rows.push(['Candidate recheck',t('workbench.page.count_listings_due_for_their_feature_recheck', {n: count(p.candidate_recheck.listing_ids?.length ?? '')})]);
    if(p.candidate_data_recheck) rows.push(['Data recheck',t('workbench.page.count_failed_candidates_due_for_a_raw_retry', {n: count(p.candidate_data_recheck.listing_ids?.length ?? '')})]);
    if(change) rows.push(['Change requiring confirmation',change.action==='UNIVERSE' ? t('Membership transition: {a}, {r}; the entrants are hydrated and qualified before they enter.',{a:t('workbench.page.count_additions', {n: count(change.additions?.length ?? 0)}),r:t('workbench.page.count_removals', {n: count(change.removals?.length ?? 0)})}) : t('Full-history audit of {n}: {labels}',{n:t('workbench.page.count_listings', {n: count(change.full_history_listing_ids?.length ?? 0)}),labels:(p.audit_labels || []).join(', ') || ''})]);
    // the same company under another ticker, and what a yes does to a holding of it
    for(const [old,now] of change?.renamed || []) rows.push(['workbench.page.index_new_ticker',t('workbench.page.index_renamed',{old,new:now})]);
    rows.push(['Unchanged',t('Published input versions, saved research and every selection. Foundation research is retained as it is.')]);
    return rows;
  }
  const OPTION_IDS={recoverable_quarantine:'quarantine_listing',exclude_from_next_manifest:'exclude_from_next_manifest',wait_for_provider_recovery:'wait_then_retry',retain_isolated_raw_move_with_caveat:'retain_raw_value_with_caveat',bounded_full_history_retry:'retry_primary',escalate_data_truth_conflict:'escalate_for_human',use_unique_verified_alias_for_this_run:'use_verified_alias',retain_last_known_good_frozen_snapshot:'use_last_known_good'};
  const optionText=(o)=>codeWords(String(o?.policy_args?.action || OPTION_IDS[o?.option_id] || o?.option_id || '').toLowerCase());
  const optionNote=(o)=>{const a=o?.policy_args || {};const parts=[];if(a.recheck_after_at)parts.push(t('recheck after {t}',{t:when(a.recheck_after_at)}));if(a.retry_after_at)parts.push(t('retry after {t}',{t:when(a.retry_after_at)}));if(a.retry_after_seconds)parts.push(t('workbench.page.price_fetch_in',{n:Math.round(Number(a.retry_after_seconds)/60)}));if(o?.disposition==='human_review')parts.push(t('workbench.page.price_noted'));return parts.join(' · ');}; // what tells the responses apart, in the reader's clock
  function issueSummary(p, delegated=false) {
    const o=p.option || {};
    return [['Response',optionText(o)],[delegated ? 'Executor' : 'Applied by',delegated ? t('External automation under this exact grant') : t(o.disposition==='auto' ? 'the owner, once confirmed' : o.disposition==='human_review' ? 'a person, recorded for review' : 'the owner')],['Applied now',t(delegated ? 'No: this grant only authorizes an exact later confirmation.' : p.effect_applied ? 'Yes' : 'No: recorded as your decision; applied when the Task continues and the owner revalidates the source evidence.')],[delegated ? 'Authorized by' : 'Confirmed by',delegated ? t('You') : actorWords(p.confirmation || 'HUMAN')]];
  }
  function continueSummary(c) {
    return [['Recorded as',codeWords(c.lifecycle || c.status)],['Why it stopped',c.failure_reason?.explanation || explain(c.failure_code) || (c.failure_code ? said(c.failure_code) : '')],['Retry',c.retry_after_at ? t('Not before {time}',{time:when(c.retry_after_at)}) : t('Asks the owner to continue under the same plan; it refuses if the retry is not due.')]];
  }
  const missingBackups=(v)=>v.backup_bytes==null ? t('storage.missing_backups_unread') : sizeOf(v.backup_bytes);
  const missingSummary=(v)=>[['Workspace',v.name],['storage.missing_since',dayOf(v.missing_since)],['storage.missing_results',sizeOf(v.results_bytes)],['Backups',missingBackups(v)]];
  const relinks=(p)=>Object.entries(p?.relinks || {}); // {path: bytes} of a retained model copy the plan links to the store
  async function preview(kind, value='') {
    if(S.busy)return;
    invalidate();const page=here(),ticket=S.revision;S.busy=true;S.kind=kind;render();
    try {
      let body,steps,title;
      if(kind==='prepare') {
        body=await Data.post('/api/workspace/preparation/plan',{});
        states.set('prepare',{body}); title='Confirm data preparation';
        if(body.plan_hash&&body.confirmation_available!==false&&['CONFIRMATION_REQUIRED','DEFERRED','BLOCKED','RECOVERY_REQUIRED'].includes(body.status))
          steps=[['/api/workspace/preparation/confirm',{preparation_plan_hash:body.plan_hash}]];
      } else if(kind==='reoffer') {
        // The retained preview, offered again: the owner still checks its plan hash and date.
        body=get('prepare');title='Confirm data preparation';
        if(!body?.plan_hash||body.confirmation_available===false)throw Error('Preview the preparation first.');
        steps=[['/api/workspace/preparation/confirm',{preparation_plan_hash:body.plan_hash}]];
      } else if(kind==='continue-preparation') {
        // The owner's own continuation of a waiting or stopped Task: the same plan hash, confirmed
        // again; the owner refuses a retry that is not due and re-marks the Task when it is.
        const b=get('welcome');
        if(!b?.plan_hash||!b.task_id)throw Error('No preparation Task to continue.');
        if(b.confirmation_available===false)throw Error(t('Preview the preparation first.'));
        body={status:b.status,task_id:b.task_id,plan_hash:b.plan_hash,retry_after_at:b.retry_after_at || b.progress?.retry_after_at || null,failure_code:b.failure_code};
        const resume=resumeOf(b); // a deferral names its own resume
        title=resume ? 'Resume this preparation' : 'Continue this preparation Task';steps=[requestStep(resume || b.next_requests?.confirm,'WORKSPACE_PREPARE_CONFIRM')];
      } else if(kind==='update') {
        body=await Data.post('/api/data-update/plan',{});states.set('update-plan',{body});
        title=body.status==='CONFIRMATION_REQUIRED'?'Approve the change and update data':'Confirm data update';
        if(body.plan_hash&&['PLANNED','CONFIRMATION_REQUIRED'].includes(body.status)) {
          const payload={update_plan_hash:body.plan_hash};steps=[];
          if(body.status==='CONFIRMATION_REQUIRED')steps.push(['/api/data-update/confirm',payload]);
          steps.push(['/api/data-update/run',payload]);
        }
      } else if(kind==='continue-update') {
        // The owner's own continuation of a waiting or stopped update: the same plan hash, run
        // again; the owner refuses a retry that is not due and re-marks the Task when it is.
        const b=get('data');
        if(!b?.plan_hash||!b.task_id)throw Error('No data update Task to continue.');
        body={status:b.task_lifecycle,task_id:b.task_id,plan_hash:b.plan_hash,retry_after_at:b.retry_after_at || b.cycle?.retry_after_at || null,failure_code:b.cycle?.failure_code || null,lifecycle:b.task_lifecycle};
        const resume=resumeOf(b); // a deferral names its own resume
        title=resume ? 'Resume this update' : 'Continue this data update';steps=[resume ? resumeStep(resume) : ['/api/data-update/run',{update_plan_hash:b.plan_hash}]];
      } else if(kind==='capture') {
        if(!S.family)throw Error('Select a published input family first.');
        body=await Data.post('/api/research-inputs/plan',{research_input_id:S.family});
        states.set('capture',{body});title='Publish a separate immutable input';
        if(body.status==='CONFIRMATION_REQUIRED')steps=[['/api/research-inputs/confirm',{research_input_plan_hash:body.plan_hash}]];
      } else if(kind==='cleanup') {
        body=await Data.post('/api/workspace/storage/plan',{});states.set('cleanup',{body});title='Confirm displayed cleanup';
        if(body.plan_hash&&(Object.keys(body.targets || {}).length || relinks(body).length))steps=[['/api/workspace/storage/confirm',{storage_plan_hash:body.plan_hash}]];
      } else if(kind==='delete-missing') { // one missing workspace, by its own plan and question
        const plan=await Data.post('/api/workspace/storage/plan',{});body=(plan.missing_workspaces || []).find(v=>v.workspace_id===value);
        if(!body)throw Error(t('storage.missing_returned'));
        title='storage.missing_confirm';steps=[requestStep(body.next_requests.confirm,'STORAGE_CONFIRM')];
      } else if(kind==='issue') {
        const issue=get('issues')?.issues?.find(v=>v.case.case_token===value);
        const option=issue?.case.options.find(v=>v.option_id===S.options.get(value));
        if(!issue?.options_current||!option||!issue.confirmable_option_ids.includes(option.option_id))throw Error('Select a current permitted data response.');
        const request=get('issues').next_requests?.[`preview:${value}:${option.option_id}`];
        body=await previewIssue(request);if(!body)return;title='Confirm this data decision';
        steps=[requestStep(body.next_requests?.confirm,'DATA_ISSUE_CONFIRM')];
      } else if(kind==='delegate') {
        const [token,taskId]=JSON.parse(value);
        const issue=get('issues')?.issues?.find(v=>v.case.case_token===token);
        const option=issue?.case.options.find(v=>v.option_id===S.options.get(token));
        if(!issue?.options_current||!option||!issue.confirmable_option_ids.includes(option.option_id))
          throw Error('Select a current permitted data response.');
        const previewRequest=get('issues').next_requests?.[`preview:${token}:${option.option_id}`];
        const grantRequest=get('issues').next_requests?.[`delegate:${taskId}:${token}:${option.option_id}`];
        body=await previewIssue(previewRequest);if(!body)return;
        if(!grantRequest)throw Error('No blocked preparation Task is available for this grant.');
        body={...body,preparation_task_id:taskId};
        title='Authorize this exact external decision';
        steps=[requestStep(grantRequest,'DATA_ISSUE_DELEGATE')];
      } else if(kind==='reopen') {
        const offered=(get('issues')?.left_out || []).find(row=>row.next_requests?.['reopen:'+value]);
        steps=[requestStep(offered?.next_requests['reopen:'+value],'DATA_ISSUE_REOPEN')];
        body={symbol:value};
      } else if(kind==='revoke-delegation') {
        const grant=get('issues')?.delegations?.find(v=>v.grant_hash===value);
        if(!grant)throw Error('This grant is no longer active.');
        body=grant;title='Revoke this external decision grant';
        steps=[requestStep(grant.next_requests?.revoke,'DATA_ISSUE_REVOKE')];
      } else if(kind==='continue') {
        const c=get('issues')?.continuations?.[Number(value)];
        if(!c||!Data.offers(c.operation)||Data.route(c.operation)!==c.endpoint)throw Error('Data continuation is not available.');
        if(c.operation==='WORKSPACE_PREPARE_PLAN') {
          body=await Data.post(...requestStep(get('issues').next_requests?.[`continue:${c.task_id}`],c.operation));
          states.set('prepare',{body});
          title='Confirm preparation continuation';
          if(body.confirmation_available!==false && body.plan_hash && body.next_requests?.confirm)
            steps=[requestStep(body.next_requests.confirm,'WORKSPACE_PREPARE_CONFIRM')];
        } else {
          body=c;title='Continue the approved data task';
          steps=[requestStep(get('issues').next_requests?.[`continue:${c.task_id}`],c.operation)];
        }
      } else if(kind==='backup') { // a generation made now, on the person's confirmation
        const bk=get('backups');
        if(!bk || states.get('backups').error)throw Error('The backups are not read; nothing was sent.');
        body=bk;title='Back up the held state now';steps=[['/api/workspace/backup',{}]];
      } else if(kind==='resume-cleanup') {
        if(!get('storage')?.pending_cleanup?.includes(value))throw Error('Approved cleanup not found.');
        // Preview the exact approved operation again; execution owner verifies its retained roots.
        body={storage_plan_hash:value,claim:'RESUME_ALREADY_APPROVED_CLEANUP'};title='Resume approved cleanup';
        steps=[['/api/workspace/storage/confirm',{storage_plan_hash:value}]];
      } else throw Error('Workspace action not available.');
      if(here()!==page||ticket!==S.revision)return;
      setNotice('');
      // A plan the owner refuses by name (a pending transition, a missing binding) is said
      // as attention, with the owner's code; nothing is offered.
      if(kind==='update' && !steps?.length) S.error=t('No update can be planned now ({code}): {why}',{code:body.failure_code || body.status || '',why:t(body.next_action==='RESOLVE_EXISTING_WORKSPACE_TRANSITION' ? 'the workspace has a pending membership transition that the data owner must resolve first; the preparation page shows it.' : 'the owner named no plan to confirm.')});
      S.busy=false;
      if(steps?.length)offer(title,body,steps,page,kind);
      else if(body.task_id)await LiveTasks.open(body.task_id);
    } catch(e) {
      // the press is answered even when the owner repeats a refusal already shown (the user, 2026-09-24:
      // 点prepare workspace, 什么也没发生): the toast says it was refused, the page's notice says why
      if(here()===page){S.error=e.message;notify('Action refused');}
    }
    finally {S.busy=false;render();}
  }
  async function commit(also='') {
    const pending=S.pending;
    if(S.busy||!pending||pending.page!==here()||pending.revision!==S.revision)return;
    if(also==='later') {
      const {person_confirmation,...request}=pending.preview.next_templates.confirm_and_later;
      pending.steps[0]=requestStep(request,'DATA_CHANGE_CONFIRM');
    }
    S.pending=null;S.busy=true;S.error='';closeDialog();render();
    try {
      let body;
      for(const [path,payload] of pending.steps)body=await Data.post(path,payload);
      const last=pending.steps.at(-1)[0], preparing=last==='/api/workspace/preparation/confirm', updating=last==='/api/data-update/run';
      setNotice(preparing || updating ? '' : body.status==='ADMITTED' && body.task_id ? t('Admitted as Task {id}; its progress is on Tasks and here once it settles.',{id:short(body.task_id)}) : body.status || body.disposition || 'Completed');
      if(last==='/api/research-inputs/confirm'){states.set('capture',{body});if(body.task_id) S.watch={task:body.task_id,page:'inputs'};}
      if(preparing)states.delete('prepare'); // admitted: the scene is the Task now, not the preview
      if(preparing && body.task_id && body.task_id!==selectedTask('welcome')) { if(typeof objectEntry==='function') objectEntry('preparation:'+body.task_id); pinTask('welcome',body.task_id); }
      if(updating) {
        states.delete('update-plan');
        if(body.status==='REUSED_EXACT') {
          // Nothing ran: the owner answered with the receipt it reuses. Said as reuse, never as a
          // rebuild; no Task is opened because none exists.
          const r=body.receipt || {};
          setNotice(t('Nothing to update: the workspace already holds {target}. The owner reused the receipt of {at} exactly; no Task was started and nothing was downloaded.',{target:r.target_session || '',at:r.completed_at ? when(r.completed_at) : ''}));
        } else if(body.task_id && here()==='data') { if(body.task_id!==selectedTask('data') && typeof objectEntry==='function') objectEntry('update:'+body.task_id); pinTask('data',body.task_id); }
        else if(body.task_id) { S.watch={task:body.task_id,page:here()}; setNotice(t('The update continues as Task {id}; the Data page shows its work.',{id:short(body.task_id)})); }
      }
      if(last==='/api/workspace/data-issues/confirm') setNotice(t(body.status==='CONFIRMED_PENDING_REVALIDATION' ? 'workbench.page.issue_recorded' : body.status==='ALREADY_APPLIED' ? 'This decision was already recorded; nothing changed.' : body.status || 'Completed'));
      if(last==='/api/workspace/storage/confirm') { // how much it freed is what the plan it was agreed to named
        const freed=get('cleanup')?.reclaimable_bytes;states.delete('cleanup');
        setNotice(body.deleted_workspace ? t('storage.missing_deleted') : body.status==='COMPLETED' ? sayStorage(freed ? 'clean_done' : 'clean_over',{size:sizeOf(freed)}) : t(body.status || 'Completed'));
      }
      if(last==='/api/workspace/backup') setNotice(sayStorage('backup_done'));
      if(pending.kind==='reopen') setNotice(t('workbench.page.reopened',{symbol:body.symbol}));
      if(last==='/api/research-inputs/confirm') setNotice('');
      await refresh(pending.page);
      // The preparation and update scenes are their pages; a publication is named on the inputs
      // page and settles there. Nothing opens the Task Center over the page the person is reading.
    } catch(e) {S.error=e.message;}
    finally {S.busy=false;render();}
  }

  /* ---- the preparation scene ---- */
  /* The workspace's network control (CLI-15, OP5) in words: what decides it, its code on hover (WD2); read
   * by the preparation's refusal and by Settings, which holds the control */
  const NETWORK = {WORKSPACE_CONTROL_ALLOWED:'Allowed by this workspace\'s network control.', WORKSPACE_CONTROL_OFF:'Off by this workspace\'s network control.', DEFAULT:'Off: the workspace sets no network control, so the network stays off.'};
  function networkWords(n) {
    // an opening the first-use goal made holds until its own end, named in the control itself (`set_by`); past
    // its end the control reads closed with no write
    if(n?.decided_by==='WORKSPACE_CONTROL' && n.set_by?.delegation){
      if(n.network_allowed) return html`<span data-tip="${n.set_by.delegation}">${t('Opened for you by your first-use goal, until {t}',{t:whenText(n.set_by.until)})}</span>`;
      if(Date.parse(n.set_by.until)<=Date.now()) return t('Closed when your first use ended');
    }
    const by=n?.decided_by || '', key=by==='WORKSPACE_CONTROL' ? (n.network_allowed ? 'WORKSPACE_CONTROL_ALLOWED' : 'WORKSPACE_CONTROL_OFF') : by;
    // a hold the person cannot lift here -- the operator's offline switch, a run's offline hold -- reads in the
    // network owner's words, which name who lifts it and how; the page recreates no permission advice
    if(['OPERATOR_OFFLINE_SWITCH','RUN_HELD_OFFLINE'].includes(by) && n.detail) return html`<span data-tip="${by}">${literalWords(t(n.detail))}</span>`;
    return NETWORK[key] ? html`<span data-tip="${by}">${t(NETWORK[key])}</span>` : (n?.detail ? literalWords(t(n.detail)) : '');
  }
  function planPreview(p) {
    const refused=p.confirmation_available===false;
    const access=p.source_access || {}, net=access.network_access || {};
    const next=refused && net.decided_by!=='OPERATOR_OFFLINE_SWITCH' ? html`${link(html`${t('Allow network access in Settings')}${icon('arrow')}`,'settings','text-btn',{row:'networkAccess'})} ${t('then preview again; the Host keeps running')}` : '';
    const why=refused ? html`${t('Its sources need the network.')} ${networkWords(net)} ${t(access.verified_source_checkpoint_retained ? 'The verified source checkpoint remains recorded.' : 'No source checkpoint was captured yet.')} ${t('Nothing was admitted.')}` : '';
    return html`<section class="panel prep-preview" data-box="decision">${sectionHead(t('Preparation scope · preview'), t('Recorded by the owner as a plan; nothing has been admitted. Confirming is a separate step.'), refused ? badge('blocked', t('Confirmation unavailable')) : stateLine('planned', {word: t('Awaiting confirmation')}))}<div class="panel-body">${kv(preparationSummary(p).map(([k,v])=>[t(k),typeof v==='string'?v:v]))}${refused ? refusal({code:p.source_access_failure || '',reason:why},'warning',{word:t('Confirmation unavailable'),next}) : ''}<div class="flow">${refused ? '' : action('Confirm preparation','preview','reoffer')}${action('Preview again','preview','prepare')}</div></div></section>`;
  }
  /* A new workspace: one line, and what to say to the agent while it has not been asked. On Data a plan the person asked for there
   * stands in its place. */
  function unprepared(brief=false) {
    const p=brief ? null : get('prepare'), goal=Data.currentGoal?.();
    return p ? planPreview(p) : emptyState(t('workbench.page.first_none'),'','page-empty','',{ask:goal?.question && goal.state!=='COMPLETE' ? '' : t('workbench.page.first_ask')});
  }
  /* The Feature owner's own step while it runs (bound to this Task and stage): its count, or a
   * finished step said to be finished, never shown full. Shared by both scenes. */
  function featureStep(w, state, wait) {
    const label=t(stageOf(w.stage_id).word), n=Number(w.completed_units), total=Number(w.total_units), unit=t(w.unit_name);
    const reported=t('reported at {time} by the Feature owner, bound to this Task and stage',{time:when(w.updated_at)});
    if(w.status==='RUNNING') return {...workCount(n,total,unit),
      detail:html`${label}${w.current_item ? html` · ${t('current')} <span class="mono">${short(w.current_item,SHORT.id)}</span>` : ''} · ${reported}`,wait};
    if(w.status==='FAILED') return {count:html`<span class="tp-denom">${t('{label} stopped · {code}',{label,code:w.failure_code || ''})}</span>`,bar:null,detail:reported,wait};
    return {count:html`<span class="tp-denom">${t('{label} finished · {n} / {total} {unit} · the next step has not reported yet',{label,n:n.toLocaleString('en-US'),total:total.toLocaleString('en-US'),unit})}</span>`,bar:null,detail:reported,wait};
  }
  const NO_COUNT=(wait=null,verified=false)=>({count:html`<span class="tp-denom">${t('No finer count is reported for this stage')}</span>`,bar:null,detail:t(verified ? 'The owner records this stage as one unit; Task Control has verified it.' : 'The owner records this stage as one unit; its verification is the next fact.'),wait});
  const stageVerified=(v,stage)=>v.stages.some(s=>s.stage_id===stage && s.lifecycle==='VERIFIED');
  /* The current stage's own count, with its owner-defined denominator and unit, or an honest
   * "no finer count". Never a percentage across stages, never an estimate of time. */
  function work(b, v, state, shown=null) {
    const stage=shown || v.status.current_stage, p=b.progress, w=b.work_progress, age=readAge(state);
    const tm=v.status.timing?.stages?.find(s=>s.stage_id===stage), actual=b.task_id===v.task_id && b.activity_timing?.stage===stage ? b.activity_timing : null;
    const clocks=html`${tm ? html` · ${t('Stage updated')} · ${when(tm.updated_at)} · ${t('Stage duration')} · ${tm.seconds==null ? t('Not reported') : durationText(Number(tm.seconds)*1000)}` : ''}${actual?.last_work_at ? html` · ${t('Latest actual work')} · ${when(actual.last_work_at)}` : ''}`;
    let result;
    if(stage==='prepare_data' && p?.phase==='prepare_data') {
      // The runner's counts at the last unit snapshot while it is current (they advance
      // within a chunk), otherwise the durable chunk record; both are the owner's, and the
      // caption says which boundary the number is at.
      const la=b.listing_activity, live=la && la.availability==='BOUND' && la.stage===stage && la.counts ? la.counts : null;
      const c=Number((live ? live.candidates : p.candidates) ?? 0), r=Number((live ? live.raw_ready : p.raw_ready) ?? 0);
      const exclusions=live ? live.exclusion_counts : p.exclusion_counts;
      const categories=exclusions && ['acquisition_failure','history_ineligible','quality_rejection'].every(k=>Number.isInteger(exclusions[k]) && exclusions[k]>=0) ? t('{a} acquisition failures · {q} data quality rejections · {h} listings ineligible for history',{a:exclusions.acquisition_failure,q:exclusions.quality_rejection,h:exclusions.history_ineligible}) : t('Exclusion categories not reported');
      const boundary=live ? t('at the unit snapshot of {time} · the chunk record says {r} of {c}',{time:la.written_at ? when(la.written_at) : '',r:Number(p.raw_ready ?? 0).toLocaleString('en-US'),c:Number(p.candidates ?? 0).toLocaleString('en-US')}) : t('the chunk record');
      result={count:html`<span class="tp-number">${r.toLocaleString('en-US')}</span><span class="tp-denom"> / ${c.toLocaleString('en-US')} ${t('candidates with raw bars')}</span>`,bar:[r,c],
        detail:html`${t('{q} quality-eligible · {f} failed · candidates are the captured source membership; raw availability is not research qualification',{q:(live ? live.quality_eligible : p.quality_eligible) ?? '',f:(live ? live.failed : p.failed) ?? ''})} · ${categories} · ${boundary}`,wait:p.retry_after_at};
    }
    else if(stage==='prepare_features' && w?.availability==='BOUND' && w.stage===stage) result=featureStep(w,state,p?.retry_after_at);
    else if(stage==='prepare_features' && p?.phase==='prepare_features') {
      result={count:html`<span class="tp-denom">${t('No finer count is reported for this step')}</span>`,bar:null,
        detail:html`${t('Feature owner status')} ${coded(p.status)}${p.membership_revision ? html` · ${t('membership')} <span class="mono">${short(p.membership_revision,SHORT.hash)}</span>` : ''}`,wait:p.retry_after_at};
    }
    else result=NO_COUNT(null,stageVerified(v,stage));
    return {...result,detail:html`${result.detail}${clocks}`};
  }
  function kept(v) {
    return html`<div class="tp-retained">${icon('archive')}<div><span>${t('Kept safe')}</span><strong>${v.artifact_refs.length ? t('workbench.page.count_artifact_references_verified_by_their_owners', {n: count(v.artifact_refs.length)}) : v.verified_stage_count ? t('{n} of {total} stages verified; their records are kept by Task Control',{n:v.verified_stage_count,total:v.total_stage_count}) : t('No stage verified yet; nothing to keep beyond the admitted Task')}</strong><small>${t('A lost Web connection or a closed page does not erase it; a resume re-verifies it from its evidence and runs only the unverified stage again.')}</small></div></div>`;
  }
  /* The attention state in plain language, with the consequence and only the owner's currently
   * permitted continuation. The owner's code stays in the details. */
  /* a deferral's words as its owner wrote them -- the provider's, and for an update that the published
   * research inputs stand (the owner's second sentence, read on its own) -- and its resume request, the same plan again, sent whole by the route the session names. */
  const HELD_WORDS=' The published research inputs are unchanged, and every study keeps reading them.';
  const deferWords=(detail)=>{ const s=String(detail || ''); if(!s) return ''; const held=s.endsWith(HELD_WORDS); return html`<span class="owner-text">${t(held ? s.slice(0,-HELD_WORDS.length) : s)}${held ? html` ${t(HELD_WORDS.trim())}` : ''}</span>`; };
  const resumeOf=(b)=>{ const r=b?.next_requests?.resume; return r && Data.offers(r.operation) ? r : null; };
  const resumeStep=(r)=>[Data.route(r.operation),Object.fromEntries(Object.entries(r).filter(([k])=>k!=='operation'))];
  function attention(b, v, state) {
    const [tone,ic,text]=LiveTasks.standing(v), id=v.task_id, life=v.lifecycle;
    const truthPending=b.confirmation_available===false && b.next_requests?.issues?.operation==='DATA_ISSUES';
    const truth=b.failure_code==='data.truth_review_required' ? issuesAsking() : null;
    const reason=get('issues')?.continuations?.find(c=>c.task_id===id)?.failure_reason?.explanation;
    const shown=truth ? html`<strong>${t(truth.reading ? 'decisions.decider_reading' : truth.agent ? 'Agent is deciding data issues' : truth.decided && !truth.count ? 'Decision recorded' : 'A data decision is needed')}</strong> · ${truth.agent ? t(truth.firstUse ? 'The agent is deciding under the first-use delegation; the issue states are shown below.' : 'data.left_out.agent_first') : truth.decided && !truth.count ? t('Decided · applied when the update continues') : reason || explain(b.failure_code)}` : text;
    const by=Object.fromEntries(v.actions.map(a=>[a.action,a]));
    const off=(a)=>S.busy || !a?.available ? (a?.reason || '') : '';
    let consequence='', actions='';
    const wait=b.retry_after_at || b.progress?.retry_after_at || null;
    const due=!wait || (Date.parse(wait) <= Date.parse(v.observed_at)+readAge(state)*1000);
    switch(life) {
      case 'RECOVERY_REQUIRED':
        consequence=t('Resuming is confirmed against this exact Task version and creates no new Task; the owner may stop it again and records why.');
        actions=html`${typedBtn(t('Resume this Task'),'task-recovery',id,'button primary',off(by.RECOVER))}`; break;
      case 'DEFERRED': {
        const resume=resumeOf(b);
        consequence=b.detail ? html`${deferWords(b.detail)}${wait ? html` ${t('It resumes from {time}.',{time:when(wait)})}` : ''}` : t('The owner is waiting for a condition it named; nothing is retried on its own. Continuing this Task asks the owner again under the same plan; it refuses until the retry time is due.');
        actions=html`${action(resume ? 'Resume this preparation' : 'Continue this Task','preview','continue-preparation',due ? '' : t('Not due until {time}',{time:when(wait)}))}${link(t('Data issues'),'issues','button compact')}`; break;
      }
      case 'BLOCKED':
        if(String(b.failure_code || '').startsWith('research_experiment.insufficient_listing_support:')) {
          consequence=t('This input has too few listings for research. The minimum support is enforced by the owner; a new qualified source is required before a research input can be published.');
          break;
        }
        if(b.superseded_by_task_id) break;
        if(truthPending || (truth?.decided && !truth.count)) {
          actions=link(t('Data issues'),'issues','button compact');
          break;
        }
        consequence=b.execution_binding_changed ? t('The product changed since this Task was planned, so its plan no longer binds. A new preview continues from the sources this Task captured; this Task stays recorded as it is.') : t('The owner recorded a stop, not an interruption, and explains it above. A data decision belongs on the Data issues page. Retrying asks the owner to run the unverified stage again under the same plan; if the cause is unchanged it stops there again, and nothing recorded is undone.');
        actions=b.execution_binding_changed ? action('Preview preparation','preview','prepare') : html`${b.confirmation_available!==false && b.next_requests?.confirm?.operation==='WORKSPACE_PREPARE_CONFIRM' ? action('Retry this Task','preview','continue-preparation',due ? '' : t('Not due until {time}',{time:when(wait)})) : ''}${link(t('Data issues'),'issues','button compact')}`; break;
      case 'CANCELLED':
        consequence=t('The cancellation was acknowledged at a safe checkpoint. What was recorded before it is kept: a new preview offers to continue from the sources this Task captured, without capturing them again.');
        actions=action('Preview preparation','preview','prepare'); break;
      case 'CANCEL_REQUESTED':
        consequence=t('Requested is not acknowledged: the worker keeps running until its next safe checkpoint (a market-data chunk boundary), then stops. Nothing already committed is undone.'); break;
      case 'RUNNING': case 'QUEUED':
        if(v.liveness.status==='NOT_RECENT') consequence=t('The worker has not reported recently. It may still be running a long unit, or the local service that ran it may have stopped; this page does not decide. A Task recorded as running is not offered a resume; if the service was restarted, read again after it settles.');
        else if(v.worker_failure) consequence=t('The last command for this Task stopped outside Task Control; the Task\'s own lifecycle says where it stands.');
        break;
      default: break;
    }
    if(!consequence && !(tone==='attention')) return '';
    return html`<section class="panel prep-attention panel-body" data-box="decision"><div class="tp-callout ${tone || 'attention'}">${icon(ic)}<p>${shown}</p></div>${consequence ? html`<p class="prep-consequence">${consequence}</p>` : ''}${actions ? html`<div class="flow">${actions}</div>` : ''}</section>`;
  }
  /* The listing snapshot is folded per listing for reading: one row per listing, its
   * transitions in order, its last observation. Retention is bounded (the newest LOG_RETAIN
   * listings); rows first seen on a live read are marked as arrivals once. */
  function absorbListings(b, state, A=W.A) {
    const la=b.listing_activity;
    if(!la || !Array.isArray(la.rows)) return;
    const log=W.freshLog(la.execution_id+'|'+la.stage,la.stage,A), live=W.liveRead(state,A);
    for(const r of la.rows) {
      const rowKey=r.listing_id+'|'+r.state+'|'+r.observed_at;
      if(log.seen.has(rowKey)) continue;
      log.seen.add(rowKey);
      let row=log.rows.get(r.listing_id);
      if(!row){row={listing_id:r.listing_id,symbol:r.symbol,steps:[],at:r.observed_at,noted:r.noted_at || r.observed_at,attention:false};log.rows.delete(r.listing_id);}
      else log.rows.delete(r.listing_id); // re-insert last: the map keeps observation order
      row.steps.push(r);row.at=r.observed_at;row.noted=r.noted_at || r.observed_at;row.attention=row.attention || ['RAW_FAILED','AUDIT_FAILED','QUALITY_INELIGIBLE'].includes(r.state);
      log.rows.set(r.listing_id,row);
      if(live) A.arrived.add(r.listing_id);
    }
    W.retain(log);
    log.snapshot={observed:la.observed,retained:la.retained,dropped:la.dropped,written_at:la.written_at,age:la.age_seconds,availability:la.availability,sequence:la.sequence};
  }
  const STEP_TEXT={
    PENDING:(r)=>r.raw_through ? t('history retained through {d}; waiting to retry the provider',{d:r.raw_through}) : t('waiting for provider data'),
    RAW_READY:(r)=>r.origin==='RETAINED' ? (r.tail_acquired ? t('durable history reused, tail acquired through {d}',{d:r.raw_through || ''}) : t('durable history reused through {d}',{d:r.raw_through || ''})) : t('raw bars acquired through {d}',{d:r.raw_through || ''}),
    QUALITY_ELIGIBLE:()=>t('quality: eligible'),
    QUALITY_INELIGIBLE:(r)=>html`${t('quality: ineligible')} · ${(r.reasons || []).map(x=>codeWords(x)).join(', ') || ''}`,
    FEATURE_READY:()=>t('admitted for Features'),
    RAW_FAILED:(r)=>html`${t('failed')} · ${said(r.failure_code)}`,
    AUDIT_FAILED:(r)=>html`${t('audit failed')} · ${said(r.failure_code)}`,
  };
  const STATE_WORD={PENDING:'waiting for provider data',RAW_READY:'raw bars',QUALITY_ELIGIBLE:'eligible',QUALITY_INELIGIBLE:'ineligible',FEATURE_READY:'admitted',RAW_FAILED:'failed',AUDIT_FAILED:'audit failed'};
  const stepText=(r)=>(STEP_TEXT[r.state] || (()=>r.state))(r);
  /* One listing, one line (N6): the time, the symbol, what the owner recorded for it in order; the listing's identity is the symbol's tip. */
  function listingRow(row) {
    return html`<article class="fv-log-row prep-unit${row.attention ? ' attention' : ''}" data-listing-key="${row.listing_id}"><div class="fv-log-time"><time datetime="${row.noted}">${clockOf(row.noted)}</time><span class="fv-log-dot" aria-hidden="true"></span></div><div class="fv-log-entry"><strong data-tip="${row.listing_id}">${row.symbol}</strong><span class="fv-log-object">${row.steps.map((s,i)=>html`${i ? ' → ' : ''}${stepText(s)}`)}</span></div></article>`;
  }
  /* The Feature owner's step and counters, bound to this Task; no per-listing units. */
  function featureAside(spec, w, state, statusText, current) {
    const bound=w && w.availability==='BOUND';
    const items=bound ? [[t('Feature owner step'),t(stageOf(w.stage_id).word)],[t('Units'),html`${Number(w.completed_units).toLocaleString('en-US')} / ${Number(w.total_units).toLocaleString('en-US')} ${t(w.unit_name)}`],[t('Current item'),w.current_item ? html`<span class="mono">${short(w.current_item,SHORT.id)}</span>` : ''],...Object.entries(w.counters || {}).map(([k,n])=>[k.replaceAll('_',' '),Number(n).toLocaleString('en-US')])] : [];
    const rail=W.logRail({label:t('Feature owner'),value:bound ? t('reported at {time}',{time:when(w.updated_at)}) : w?.availability==='NOT_CURRENT' ? t('last report is of an earlier step') : t('no report yet')},state,W.moving(spec.view(),state,current));
    return W.factsShell(spec,{label:t('Feature work'),title:t('Feature work'),caption:t('The Feature owner\'s own step and counters, bound to this Task; no per-listing units are reported here'),facts:bound ? kv(items) : html`<p class="caption">${statusText}</p>`,rail});
  }
  /* The stage's own recent activity: listing units for market data; the Feature owner's step
   * for Features; the stage as one unit elsewhere. Retained rows of another execution or stage are history, said so, never current work. */
  function stageAside(b, v, state, shown, current) {
    const la=b.listing_activity, log=W.A.log, moving=W.moving(v,state,current);
    if(shown==='prepare_data') {
      const snapshot=log?.snapshot, rows=log ? [...log.rows.values()] : [];
      const history=Boolean(la && la.availability==='NOT_CURRENT') || !current;
      const latest=rows.at(-1);
      const rail=W.logRail({label:history ? t('Last retained unit') : t('Latest unit'),value:latest ? html`${latest.symbol} · ${t(STATE_WORD[latest.steps.at(-1).state] || latest.steps.at(-1).state)} · ${snapshot?.written_at ? t('snapshot of {time}',{time:when(snapshot.written_at)}) : ''}` : t('No unit reported yet')},state,moving);
      const status=!la ? t('No listing activity has been delivered for this stage yet; the counts above are the chunk record.') : la.availability==='UNREADABLE' ? t('The listing snapshot could not be read ({cause}); the rows shown are the last valid snapshot.',{cause:la.cause || ''}) : la.availability==='UNBOUND' ? t('The listing snapshot on disk belongs to another Task; nothing of it is shown.') : snapshot ? html`${t('{r} of {o} units of this execution retained in the snapshot',{r:snapshot.retained,o:snapshot.observed})}${snapshot.dropped ? html` · ${t('{n} earlier units not retained',{n:snapshot.dropped})}` : ''}${log.rows.size>=W.LOG_RETAIN ? html` · ${t('this page keeps the latest {n} listings',{n:W.LOG_RETAIN})}` : ''}${history ? html` · ${t('retained history, not current work')}` : ''}${state.stale ? html` · ${t('last successful read')}` : ''}` : '';
      const empty=html`<p class="caption prep-log-empty">${history ? t('No listing unit was retained for this stage.') : t('Listings appear here as the data owner records each unit; a chunk of parallel fetches completes as several units at once.')}</p>`;
      return W.logShell(PREPARATION,{label:t('Recent listing activity'),title:t('Recent listing activity'),caption:t('Units the data owner recorded · newest last · a bounded snapshot, not a complete history'),history,moving,rows:rows.map(listingRow),empty,status,rail});
    }
    if(shown==='prepare_features') return featureAside(PREPARATION,b.work_progress,state,t(b.progress?.status ? 'The Feature owner reports its status only: {status}.' : 'The Feature owner has not reported a step yet.',{status:codeWords(b.progress?.status || '')}),current);
    return null; // the stage's retained record
  }
  const PREPARATION={key:'preparation',page:'overview',title:'Preparation work',railLabel:'Preparation stages; select to inspect, not execute',factsLabel:'Preparation facts',steps:PREPARATION_STEPS,lines:stageLines(PREPARATION_STEPS.map(([id])=>id)),fallbackLine:'Continuing the reported preparation stage.',
    oneUnit:{freeze_sources:'The sources are captured as one unit: the exact candidate list and its evidence.',publish_inputs:'The input is published as one unit from the panel.',verify_inputs:'The published input is verified as one unit by the input owner.'},
    view:()=>states.get('welcome')?.view,work,aside:stageAside,absorb:absorbListings,completedNow:(b)=>Boolean(b.inputs?.length)};
  /* The preparation while it runs or waits: the attention block, the work area, the
   * liveness line with the cancel beside it; the Home's head and the pinned run say the state. */
  function scene(b, v, state) {
    const life=v.lifecycle, id=v.task_id;
    const successor=Data.tasks().find(r=>r.task_id===b.superseded_by_task_id);
    const caption=successor ? t(successor.last_activity_at ? 'Its successor: {state} at {time}' : 'Its successor: {state}',{state:t(stateOf(successor.lifecycle).word),time:successor.last_activity_at ? when(successor.last_activity_at) : ''}) : '';
    const history=b.selected && b.latest_task_id && id!==b.latest_task_id ? banner(t('Historical Task'),caption,'neutral',b.superseded_by_task_id ? link(t('Continued by Task {task}',{task:short(b.superseded_by_task_id,SHORT.id)}),'overview','button compact',{preparation:b.superseded_by_task_id}) : link(t('Open the current preparation'),'overview','button compact',{preparation:''})) : '';
    const by=Object.fromEntries(v.actions.map(a=>[a.action,a])), cancel=by.CANCEL;
    const stale=state.stale;
    const live=v.liveness, observedNow=life==='RUNNING' && live.status==='OBSERVED' && !stale;
    const cancelControl=stateMoving(life) ? typedBtn(t('Request cancel'),'task-cancel',id,'button compact',S.busy || !cancel?.available ? (cancel?.reason || '') : '') : '';
    const liveness=html`<p class="prep-liveness"${stale ? ' data-retained="true"' : ''}>${icon(observedNow ? 'activity' : 'info')}<span>${stale ? html`${t('Last observation at {time}, not re-read since:',{time:readWhen(state)})} ` : ''}${LiveTasks.liveness(v) || t('The Task is not executing; its lifecycle, not a heartbeat, says where it stands.')}${v.operation_running ? html` · ${t('the operation has not returned')}` : ''}</span>${cancelControl}</p>`;
    return html`${history}${disconnected(state)}${attention(b,v,state)}${W.workArea(PREPARATION,b,v,state)}${LivePrices.loaded(state.preview)}${liveness}<section class="panel prep-kept">${kept(v)}<p class="caption">${t('Closing or minimizing this page does not stop the preparation: it continues while the local service runs. Stopping the service or the computer interrupts it; the recorded stages stay, and a restarted service takes the Task up from its recorded evidence.')}</p><p class="caption">${t('Stage counts are not time estimates; no rate or remaining time is inferred. Missing telemetry is named, not invented.')}</p></section>`;
  }
  // The reader's own outage is the page's fact, kept apart from the Task's: what is shown is
  // the last owner observation, nothing is signalled as fresh, and a successful read recovers.
  const disconnected=(state)=>state.stale ? html`<section class="panel prep-attention prep-disconnected" data-box="decision" data-disconnected="true"><div class="tp-callout attention">${icon('warning')}<p><strong>${t('Owners not reachable')}</strong> · <span class="mono">${state.stale.error}</span><br>${t('This page could not read the owners since {time} ({m}). What is shown is their last observation; whether the Task is still running is not known here and nothing is inferred from time. Reading continues; a successful read replaces this notice.',{time:W.sinceWhen(state),m:t('workbench.page.count_failed_reads', {n: count(state.stale.failures)})})}</p></div></section>` : '';
  /* The viewer's explicit choices on the area, delegated to the shared work area. The way back
   * to the latest Task of the page's kind from a refused or another Task. */
  const fold=()=>W.fold(), inspect=(stageId)=>W.inspect(stageId), follow=()=>W.follow();
  function current() { const page=SCENE_ROUTE[here()] ? here() : 'welcome'; if(typeof replaceHash==='function') replaceHash({[SCENE_ROUTE[page]]:''}); return refresh(page); }
  function refusedScene(state, page) {
    const refused=refusalOf(state.error);
    const head=page==='welcome' ? '' : objectHead(t('Data'),html`<span class="mono">${short(selectedTask(page) || '',SHORT.id)}</span> · ${t('not read')}`,typedBtn(t('Open the current data state'),'workspace-current','','button compact',''));
    return html`${head}${refusal({code:refused,reason:html`${t(REFUSALS[refused])} ${t(page==='welcome' ? 'Nothing else was read or changed; the workspace\'s current preparation is one step away.' : 'Nothing else was read or changed; the workspace\'s current data state is one step away.')}`},'warning',{word:t(page==='welcome' ? 'This preparation Task cannot be shown' : 'This update Task cannot be shown'),action:page==='welcome' ? typedBtn(t('Open the current preparation'),'workspace-current','','button compact','') : ''})}`;
  }
  /* First use on the Home: the preparation as the Home's one run. Before a Task: the
   * facts and the PLAN preview; while it runs or waits: the work area; once the input is
   * verified: nothing -- the Home is the Home. No head of its own. `brief` is Overview's: what it needs from the person alone, since
   * the agent's card says which step runs and Data shows each; one of before, opened by its address, stands whole. */
  /* The owner cannot plan a preparation while the workspace itself is not readable (its manifest
   * absent or refused): the page says why, and offers no way the owner will refuse. */
  const CANNOT_PREPARE=/research_workspace\.(manifest_unreadable|manifest_refused|nonempty_manifest_absent|manifest_from_newer_build|manifest_before_blake3|prepared_before_renames)/;
  const prepareRefused=()=>CANNOT_PREPARE.test(String(S.error || states.get('welcome')?.error || ''));
  /* What a workspace the owner cannot prepare means, and the ways on (the user, 2026-09-24: 然后呢? 什么提示都没
   * 有): the owner's words, then what the reader can do -- restore the manifest where the service log names
   * it, or work in another workspace (the workspace menu's own two ways) -- the code small beneath. */
  function cannotPrepare() {
    const said=String(S.error || states.get('welcome')?.error || ''), code=(said.match(CANNOT_PREPARE) || [])[0];
    if(!code) return '';
    // a workspace prepared before the 2026-10-02 renames reads as the door words it -- the retired spelling it
    // holds, nothing in it changed -- and its way on is a new workspace, never a restore
    if(code.endsWith('prepared_before_renames')) {
      const door=(said.match(/research_workspace\.prepared_before_renames(?::\S*)?: ([\s\S]+)$/) || [])[1] || '';
      return banner(t('This release cannot open this workspace'),html`${door ? t(door.trim()) : explainCode(code)}${infoMark(code)}`,'warning',html`<div class="flow">${btn(t('Create a workspace'),'workspace-how','create','button primary')}${btn(t('Open an existing workspace'),'workspace-how','open','button')}</div>`,'warning');
    }
    return banner(t('This workspace cannot be prepared'),html`${explainCode(code)} ${t(code.endsWith('newer_build') ? 'To research here, open it with the build that wrote it or a newer one, or work in another workspace.' : 'To research here, restore its manifest where the service log names it, or work in another workspace.')}${infoMark(code)}`,'warning',html`<div class="flow">${btn(t('Open an existing workspace'),'workspace-how','open','button primary')}${btn(t('Create a workspace'),'workspace-how','create','button')}</div>`,'warning');
  }
  function sceneState(name) {
    let state=states.get(name);
    if(!state || (SCENE_ROUTE[name] && (state.requested ?? '')!==(selectedTask(name) || ''))) {
      void refresh(name);state=states.get(name);
    }
    return state;
  }
  function firstUse(brief=false) {
    const state=sceneState('welcome');
    if(!state)return skeleton('rows');
    const b=state.body, v=state.view;
    if(refusalOf(state.error)) return refusedScene(state,'welcome');
    const refused=prepareRefused() ? cannotPrepare() : '';
    const notices=html`${refused || (S.error||(state.error && !state.stale)?notRead(t('Workspace action needs attention'),S.error||state.error):'')}${noticeFor('welcome')?noteLine(t('Last operation'),t(noticeFor('welcome'))):''}${state.loading && !b ? skeleton('rows') : ''}`;
    if(!b) return notices;
    if(!b.task_id) return html`${b.inputs?.length ? '' : unprepared(brief)}${notices}`;
    if(!v) return html`${notices}${notRead(t('Task not read'),state.viewError,t('The preparation owner names a Task, but its recovery view was not read. Tasks and the activity feed are unaffected; refresh to ask again.'))}`;
    if(v.lifecycle==='SUCCEEDED' && b.inputs?.length) return notices;
    return html`${brief && !(b.selected && b.latest_task_id && v.task_id!==b.latest_task_id) ? attention(b,v,state) : scene(b,v,state)}${notices}`;
  }
  /* ---- the data page: freshness, one explicit update, the update scene ---- */
  const UPDATE_STEPS=['validate_update_request','maintain_data_feature','publish_update_receipt'].map((id)=>[id,STAGES[id].word,STAGES[id].note]); // the stage words are the one table's (status.js)
  const UPDATE_LINES={validate_update_request:'Checking that the workspace still matches the plan this Task was admitted with: the same membership revision, data revision and Panel; a moved workspace stops here by name.',maintain_data_feature:'Fetching the sessions after the current cutoff for every admitted member, one bounded cycle at a time; then quality governance, the Features and the Panel for the new sessions.',publish_update_receipt:'Sealing one receipt: the cutoffs before and after, the maintenance cycle and its effects. Published input versions are not touched.'};
  const PHASE_TEXT={preflight:'preflight: sources and membership',market_data:'market data: fetching and auditing listings',quality:'quality governance',feature:'Features and Panel',completed:'completed'};
  /* The maintenance stage's own count: the maintenance runner's units while the cycle fetches
   * (from its durable rows), the Feature owner's step while it builds, the cycle's phase otherwise; every denominator is the owner's. */
  function updateWork(b, v, state, shown=null) {
    const stage=shown || v.status.current_stage, c=b.cycle, m=b.maintenance, w=b.work_progress;
    const wait=null; // law 58: a wait is said once, by the update's banner
    if(stage!=='maintain_data_feature') return NO_COUNT(null,stageVerified(v,stage));
    if(!c) return {count:html`<span class="tp-denom">${t('The maintenance cycle has not been admitted yet')}</span>`,bar:null,detail:t('The owner admits one cycle for this plan when the stage starts; its phase and units appear here.'),wait};
    const phase=t(PHASE_TEXT[c.phase] || c.phase), cycleAt=c.updated_at ? t('cycle {phase} · recorded {time}',{phase,time:when(c.updated_at)}) : t('cycle {phase}',{phase}); // laws 57, 133: the cycle's instant, never an age
    if(w?.availability==='BOUND' && w.stage_id!=='market_data_increment' && c.phase!=='completed') { const step=featureStep(w,state,wait); return {...step,detail:html`${step.detail} · ${cycleAt}`}; }
    if(c.phase==='completed' || c.status==='noop') {
      const cs=c.change_set;
      return {count:html`<span class="tp-denom">${cs ? t('{n} with new sessions · {c} with corrected history · membership {a} in, {o} out',{n:t('workbench.page.count_listings', {n: count(cs.listings_with_new_sessions)}),c:t('workbench.page.count_listings', {n: count(cs.listings_with_corrections)}),a:cs.membership_additions??'—',o:cs.membership_removals??'—'}) : t('The cycle recorded no market-data change: the workspace was already current')}</span>`,bar:null,detail:cycleAt,wait};
    }
    if(m && m.availability && m.availability!=='AVAILABLE') return {count:html`<span class="tp-denom">${t(m.availability==='UNREADABLE' ? 'The maintenance units of this update could not be read' : 'The maintenance units of this update are not available')}</span>`,bar:null,detail:html`${said(m.failure_code)} · ${cycleAt}`,wait};
    if(m && m.counts) {
      // The maintenance runner's units: processed = updated or failed, over the listings the
      // cycle admitted; the count while the cycle fetches, and still the fact of what was
      // processed when a later phase (quality, Features) holds or stops.
      const n=m.counts.processed, total=m.counts.listings;
      return {count:html`<span class="tp-number">${n.toLocaleString('en-US')}</span><span class="tp-denom"> / ${total.toLocaleString('en-US')} ${t('listings processed')}</span>`,bar:[n,total],
        detail:html`${unitCounts(m.counts)} · ${cycleAt}`,wait};
    }
    return {count:html`<span class="tp-denom">${t('No finer count is reported for this step')}</span>`,bar:null,detail:cycleAt,wait};
  }
  /* The maintenance runner's durable listing units, one row per listing (its latest state),
   * newest last; a row first seen on a live read is an arrival once. */
  function absorbMaintenance(b, state, A=W.A) {
    const m=b.maintenance;
    if(!m || !Array.isArray(m.rows)) return;
    const log=W.freshLog(m.maintenance_id,'maintain_data_feature',A), live=W.liveRead(state,A);
    for(const r of m.rows) {
      const rowKey=r.listing_id+'|'+r.state+'|'+r.updated_at;
      if(log.seen.has(rowKey)) continue;
      log.seen.add(rowKey);
      log.rows.delete(r.listing_id); // re-insert last: the map keeps the runner's update order
      log.rows.set(r.listing_id,{...r,attention:r.state==='FAILED' || (r.sentinel_disposition && r.sentinel_disposition!=='ANCHORED')});
      if(live) A.arrived.add(r.listing_id);
    }
    W.retain(log);
    log.snapshot={counts:m.counts,moved:m.moved,retained:m.retained,lifecycle:m.lifecycle,as_of:m.as_of_session};
  }
  /* What one unit did, in the runner's own record: fetched new sessions (with corrections
   * beside, when any), corrected history without a new session, re-verified history with
   * nothing new, or failed. The same word names it in the row's meta and the latest-unit rail. */
  // the runner's counts that are not none, each in its words (N6: a zero tally is not shown, law 81)
  const unitCounts=(n)=>[[n.with_new_sessions,'{n} with new sessions'],[n.corrected,'{n} corrected'],[n.reverified,'{n} re-verified'],[n.failed,'{n} failed'],[n.pending,'{n} pending']].filter(([x])=>Number(x)>0).map(([x,w])=>t(w,{n:count(x)})).join(' · ') || t('nothing recorded yet');
  const unitKind=(r)=>r.state==='FAILED' ? 'failed' : r.state!=='UPDATED' ? 'pending' : r.new_sessions?.length ? 'new data' : r.restated_sessions ? 'corrected' : 're-verified';
  const unitText=(r)=>r.state==='FAILED' ? html`${t('failed')} · ${said(r.failure_code)}` : r.new_sessions?.length ? html`${t('workbench.page.count_new_sessions_fetched_through', {n:count(r.new_sessions.length),d:r.raw_through || r.new_sessions.at(-1)})}${r.restated_sessions ? html` · ${t('workbench.page.count_earlier_sessions_corrected', {n: count(r.restated_sessions)})}` : ''}` : r.restated_sessions ? t('workbench.page.count_earlier_sessions_corrected_in_retained_history_through_no_new_session', {n:count(r.restated_sessions),d:r.raw_through || ''}) : t('history re-verified through {d}; nothing new to fetch, nothing corrected',{d:r.raw_through || ''});
  /* One listing, one line (N6): the time, the symbol, what the runner recorded, the audit; the
   * listing's identity is the symbol's tip. */
  function maintenanceRow(r) {
    const extra=[r.audit_scope==='FULL' ? t('full-history audit') : r.audit_scope==='ROLLING' ? t('rolling audit') : '',r.sentinel_disposition && r.sentinel_disposition!=='ANCHORED' ? html`${t('price action')} ${said(r.sentinel_disposition)}` : '',r.attempt_count>1 ? t('attempt {n}',{n:r.attempt_count}) : ''].filter(Boolean);
    return html`<article class="fv-log-row prep-unit${r.attention ? ' attention' : ''}" data-listing-key="${r.listing_id}"><div class="fv-log-time"><time datetime="${r.updated_at}">${clockOf(r.updated_at)}</time><span class="fv-log-dot" aria-hidden="true"></span></div><div class="fv-log-entry"><strong data-tip="${r.listing_id}">${r.symbol}</strong><span class="fv-log-object">${unitText(r)}</span>${extra.map(x=>html`<span class="fv-log-by">${x}</span>`)}</div></article>`;
  }
  function updateAside(b, v, state, shown, current) {
    const c=b.cycle, m=b.maintenance, w=b.work_progress, log=W.A.log, moving=W.moving(v,state,current);
    if(shown!=='maintain_data_feature') return null;
    if(c && w?.availability==='BOUND' && w.stage_id!=='market_data_increment' && c.phase!=='completed') return featureAside(UPDATE,w,state,t('The Feature owner has not reported a step yet.'),current);
    // No units of this cycle's own: not admitted yet while it moves; none recorded once it
    // settled (a transition brings its members' data through its own path, and a cycle whose
    // data was current fetched nothing) -- the change set above is then the cycle's record.
    const unitsShell=(word,text)=>W.factsShell(UPDATE,{label:t('Recent listing activity'),title:t('Recent listing activity'),caption:t('Units the maintenance runner recorded for this update'),facts:html`<p class="caption">${text}</p>`,rail:W.logRail({label:t('Maintenance units'),value:word},state,moving)});
    if(!m && c && (c.phase==='completed' || ['completed','noop','cancelled'].includes(c.status))) return unitsShell(t('none recorded'),t('This cycle recorded no maintenance units of its own: its market data came through another owner\'s path (a membership transition) or needed no fetch. What changed is the cycle\'s change set, read above; nothing of another update is shown here.'));
    if(!m) return featureAside(UPDATE,w,state,t(c ? 'The maintenance runner has not admitted its listing units yet ({phase}).' : 'The maintenance cycle has not been admitted yet; listing units appear as the runner records them.',{phase:t(PHASE_TEXT[c?.phase] || c?.phase || '')}),current);
    if(m.availability && m.availability!=='AVAILABLE') return unitsShell(t(m.availability==='UNREADABLE' ? 'unreadable' : 'not available'),html`${t(m.availability==='UNREADABLE' ? 'The maintenance units recorded for this update could not be read; nothing of another update is shown in their place.' : 'The maintenance units recorded for this update are not available in this workspace; nothing of another update is shown in their place.')} ${said(m.failure_code)}`);
    const rows=log ? [...log.rows.values()] : [], history=!current || !stateMoving(v.lifecycle);
    const latest=rows.at(-1), snapshot=log?.snapshot;
    const rail=W.logRail({label:history ? t('Last recorded unit') : t('Latest unit'),value:latest ? html`${latest.symbol} · ${t(unitKind(latest))} · ${t('recorded {time}',{time:when(latest.updated_at)})}` : t('No unit recorded yet')},state,moving); // law 133: the unit's instant, never an age
    const status=html`${t('{m} of {l} listings moved · {r} shown',{m:snapshot?.moved ?? m.moved,l:m.counts.listings,r:snapshot?.retained ?? m.retained})}${history ? html` · ${t('recorded work of this update, not current activity')}` : ''}${state.stale ? html` · ${t('last successful read')}` : ''}`;
    const empty=html`<p class="caption prep-log-empty">${t('Listings appear here as the maintenance runner records each unit; a chunk of parallel fetches completes as several units at once.')}</p>`;
    return W.logShell(UPDATE,{label:t('Recent listing activity'),title:t('Recent listing activity'),caption:t('Units the maintenance runner recorded for this target session · newest last · one row per listing, the newest shown'),history,moving,rows:rows.map(maintenanceRow),empty,status,rail});
  }
  const UPDATE={key:'update',page:'data',title:'Update work',railLabel:'Update stages; select to inspect, not execute',factsLabel:'Update facts',steps:UPDATE_STEPS,lines:UPDATE_LINES,fallbackLine:'Continuing the reported update stage.',
    oneUnit:{validate_update_request:'The request is validated as one unit against the workspace as it stands.',publish_update_receipt:'The receipt is sealed as one unit.'},
    view:()=>states.get('data')?.view,work:updateWork,aside:updateAside,absorb:absorbMaintenance,completedNow:(b)=>b.status==='PUBLISHED'};
  /* The update's stop or wait, named once with its way on (laws 57-58): what stopped it or
   * what it waits for, in words, and whether the reader must act; the one way on is the primary.
   * The owner's code is the title's tip and the Facts'. A case the data owner asks about comes
   * first -- Data issues decides and the update continues after -- whatever the lifecycle says. */
  function updateStop(b, v, state) {
    const life=v.lifecycle, id=v.task_id, c=b.cycle;
    const by=Object.fromEntries(v.actions.map(a=>[a.action,a]));
    const off=(a)=>S.busy || !a?.available ? (a?.reason || '') : '';
    const code=v.status?.latest_failure_code || c?.failure_code || v.stop?.code || '';
    const wait=b.retry_after_at || c?.retry_after_at || null;
    const due=!wait || (Date.parse(wait) <= Date.parse(v.observed_at)+readAge(state)*1000);
    const ask=issuesAsking();
    let tone='warning', ic='warning', title='', words='', way='', waits=false; // waits: the stopped update waits for the reader now (law 148: a decision whatever its tone)
    switch(life) {
      case 'RECOVERY_REQUIRED':
        title=t('The update was interrupted'); words=t('Resuming is confirmed against this exact Task version; the maintenance work already recorded is kept and verified again.');
        way=typedBtn(t('Resume this Task'),'task-recovery',id,'button primary',off(by.RECOVER)); break;
      case 'BLOCKED': case 'DEFERRED': case 'REVIEW_PENDING':
        if(ask.count || (code==='data.truth_review_required' && !ask.decided)) { title=t(ask.agent ? 'Agent is deciding data issues' : 'A data decision is needed'); words=ask.agent ? t('data.left_out.agent_first') : ask.names.length ? t('The data owner asks how to treat {names}; the update continues after you decide.',{names:ask.names.join(', ')}) : explain(code); way=link(t('Decide on Data issues'),'issues','button primary'); break; } // the owner's code says so before its cases are read
        if(life==='DEFERRED' && !due) { tone='neutral'; ic='clock'; title=t('Waiting until {time}',{time:when(wait)}); words=b.detail ? deferWords(b.detail) : t(code==='data.remediation_wait' ? 'The owner waits for the source to recover, as you decided. Nothing is needed from you until then; after it, continue the update: nothing is retried on its own.' : 'The owner waits for the condition it named. Nothing is needed from you until then; after it, continue the update: nothing is retried on its own.'); way=action(resumeOf(b) ? 'Resume this update' : 'Continue this update','preview','continue-update',t('Not due until {time}',{time:when(wait)})); break; }
        if(ask.decided) { tone='neutral'; ic='checkcircle'; waits=true; title=t('Your decision is recorded'); words=t('Continue the update: the owner checks the evidence again and applies your decision; nothing recorded is undone.'); }
        else if(life==='DEFERRED') { tone='neutral'; ic='clock'; waits=true; title=t('The wait is over'); words=html`${b.detail ? html`${deferWords(b.detail)} ` : ''}${t('Continue the update: the owner tries again under the same plan; listing work already recorded is not fetched again.')}`; }
        else { title=t('The update stopped'); words=html`${explain(code) || v.stop?.detail || ''} ${t('Retrying runs the stopped stage again under the same plan; if the cause is unchanged it stops there again.')}${causeLine(b.failure_cause || v.stop?.cause,true)}`; } // what its owner saw beside the code
        way=action(life==='DEFERRED' && resumeOf(b) && !ask.decided ? 'Resume this update' : ask.decided || life==='DEFERRED' ? 'Continue this update' : 'Retry this update','preview','continue-update','','button primary'); break;
      case 'CANCEL_REQUESTED':
        tone='neutral'; ic='clock'; title=t('Stopping at the next safe checkpoint'); words=t('The worker runs until its next safe checkpoint, a maintenance cycle boundary; nothing already recorded is undone.'); break;
      case 'RUNNING': case 'QUEUED':
        if(v.liveness.status==='NOT_RECENT') { title=t('No recent heartbeat'); words=t('The worker may still be running a long unit, or the service that ran it may have stopped; this page does not decide. Read again once the service settles.'); break; }
        if(v.worker_failure) { title=t('The last command stopped outside Task Control'); words=t('The Task\'s own lifecycle says where it stands.'); break; }
        return '';
      default: return '';
    }
    return banner(html`<span${code ? html` class="coded" data-tip="${code}"` : ''}>${title}</span>`,words,tone,way,ic,tone!=='neutral' || waits);
  }
  /* The cases the data owner asks about now, from its own readback (read once, quietly, where it
   * was not read): the Data page's stop, the Home's and Tasks' way on read the same count. */
  function issuesAsking() {
    const s=states.get('issues');
    if(!s) { void refresh('issues','',true); return {count:0,decided:0,names:[],read:false}; }
    const list=s.body ? askedOnly(s.body).issues : [], asking=list.filter(undecided);
    return {count:asking.length,reading:asking.some(issueReading),agent:asking.length>0 && asking.every(issueAgent),firstUse:(Data.decisions() || []).some(d=>d.kind==='FIRST_USE'),decided:list.filter(x=>x.status==='CONFIRMED_PENDING_REVALIDATION').length,names:asking.flatMap(x=>(x.case?.listing_ids || []).map(id=>listingName(x.subjects || {},id))),read:Boolean(s.body)};
  }
  /* A held data update as the Home and Tasks name it (law 58): the Data page's title and way
   * on -- a case that asks first, then a recorded decision, then the owner's code in words. */
  function stopWords(v) {
    const life=v?.lifecycle || v?.status;
    if(v?.task_kind!=='workspace_data_update' || !stateHeld(life)) return null;
    const ask=issuesAsking(), code=v.latest_failure_code || '';
    if(ask.count || (code==='data.truth_review_required' && !ask.decided)) return ask.agent ? {title:t('Agent is deciding data issues'),next:'',code} : {title:t('A data decision is needed'),next:t('decide on Data issues'),code};
    if(ask.decided) return {title:t('Your decision is recorded'),next:t('continue the update on the Data page'),code};
    return {title:code ? codeWords(code) : t(stateOf(life).word),next:wayOn(code,life),code};
  }
  /* What the last update did to each listing (N6; the user, 2026-09-24: the figure, its legend and
   * the update were one update's facts in three places): the maintenance runner's own counts, said
   * on the completed update itself under its row -- a count of none is not said; the (i) says whose
   * record it is. A moving update's work has its own counts. */
  function lastUpdateCounts(b) {
    const m=b.maintenance, n=m?.counts;
    if(!n || (m.availability && m.availability!=='AVAILABLE') || !n.listings) return '';
    const parts=[[t('Listings'),n.listings],[t('New sessions fetched'),n.with_new_sessions],[t('History corrected'),n.corrected],[t('Re-verified, nothing new'),n.reverified],[t('Failed'),n.failed],[t('Pending'),n.pending]].filter(([,x])=>Number(x)>0);
    return html`<p class="data-update-counts">${parts.map(([word,x],i)=>html`${i ? ' · ' : ''}${word} <b class="num">${count(x)}</b>`)}${infoMark(t('The maintenance runner\'s own record for each listing the update admitted for {d}.',{d:m.as_of_session}))}</p>`;
  }
  const SETTLED=new Set(['SUCCEEDED','CANCELLED','FAILED']);
  /* The updates as rows (N6): the one this page reads first -- its line the change it made, the
   * stage it runs, or its target -- with its work open under it only while it runs or waits; the
   * earlier updates and preparations by day. A row opens its Task. */
  function updateRows(b, v, state) {
    const runs=Data.runsOf('update'), open=!SETTLED.has(v.lifecycle), r=b.receipt;
    const latest=runs.find(x=>x.id===b.task_id) || {id:v.task_id,kind:'workspace_data_update',name:codeWords('workspace_data_update'),state:v.lifecycle,starter:'',started:v.status?.running_since || '',finished:stateMoving(v.lifecycle) ? '' : v.status?.last_activity_at || '',current:v.status?.current_stage || '',verified:[v.verified_stage_count,v.total_stage_count],object:v};
    const target=b.maintenance?.as_of_session || r?.target_session;
    const why=v.lifecycle==='SUCCEEDED' ? (r ? dateMove(r.before.data_through,r.after.data_through) : t('its receipt is being read')) : stateMoving(v.lifecycle) && latest.current ? html`${t('stage')} ${t((UPDATE_STEPS.find(([k])=>k===latest.current) || [0,codeWords(latest.current)])[1])}` : target ? t('target {d}',{d:target}) : codeWords(v.lifecycle);
    const row=runRow({...latest,state:v.lifecycle},{why,columns:['verified'],props:[open ? html`${count(v.verified_stage_count)} / ${count(v.total_stage_count)} ${t('verified')}` : '']});
    const earlier=runs.filter(x=>x.id!==latest.id);
    return html`<div class="card-list lines slotted data-update-row">${row}${v.lifecycle==='SUCCEEDED' ? lastUpdateCounts(b) : ''}</div>${open ? updateScene(b,v,state) : ''}${earlier.length ? html`<div class="card-list lines slotted">${[...Data.groupByDay(earlier)].map(([g,rs])=>html`${groupHead(g,rs.length)}${rs.map(x=>runRow(x,{inDay:true}))}`)}</div>` : ''}`;
  }
  /* The update's work while it runs or waits (N6): its stop or wait named once, the shared work
   * area with maintenance's own stages and units, and -- while it moves -- its liveness beside the
   * cancel. A settled update is its row alone. */
  function updateScene(b, v, state) {
    const life=v.lifecycle, id=v.task_id, stale=state.stale;
    const live=v.liveness, observedNow=life==='RUNNING' && live.status==='OBSERVED' && !stale;
    const by=Object.fromEntries(v.actions.map(a=>[a.action,a])), cancel=by.CANCEL;
    const cancelControl=stateMoving(life) ? typedBtn(t('Request cancel'),'task-cancel',id,'button compact',S.busy || !cancel?.available ? (cancel?.reason || '') : '') : '';
    const liveness=stateMoving(life) ? html`<p class="prep-liveness"${stale ? ' data-retained="true"' : ''}>${icon(observedNow ? 'activity' : 'info')}<span>${stale ? html`${t('Last observation at {time}, not re-read since:',{time:readWhen(state)})} ` : ''}${LiveTasks.liveness(v) || t('No heartbeat recorded yet · liveness unknown')}${v.operation_running ? html` · ${t('the operation has not returned')}` : ''}</span>${cancelControl}</p>` : '';
    const earlier=b.selected && b.latest_task_id && b.latest_task_id!==id ? noteLine(t('An earlier update'),t('the latest is {id}',{id:short(b.latest_task_id)}),'info',action('Open the latest update','current')) : '';
    return html`<section class="prep-scene update-open" data-scene="update" data-lifecycle="${life}">${earlier}${disconnected(state)}${updateStop(b,v,state)}${W.workArea(UPDATE,b,v,state)}${liveness}</section>`;
  }
  const SCENES={welcome:PREPARATION,data:UPDATE};
  /* ST1/WD7: the selected update owner's retained tail account, also present when coverage
   * stops publication. Counts and dates are read as recorded; recent listing activity is no source. */
  function removedMemberTails(b) {
    return html`${(b.removed_member_tails || []).map(row=>noteLine(t('{symbol} left the universe; its last {n} sessions could not be verified and are treated as missing data under the coverage rules.',{symbol:row.symbol,n:row.missing_session_count}),'','neutral'))}`;
  }
  /* What Data says first (the approved picture of 2026-12-23): whether the prices can be used, how far they go, and
   * each price that waits for you with its answers. An answer opens the owner's preview; nothing is confirmed here. */
  const sayData=(key,slots)=>t('workbench.page.data_'+key,slots);
  const askingYou=()=>(states.get('issues')?.body?.issues || []).filter(v=>undecided(v) && v.options_current && !issueAgent(v) && !issueReading(v));
  /* With the Daily's schedule unread the headline says what the prices are and no more; each price keeps its own box below. */
  function dataAnswer(b, v, between) {
    const i=b.inputs || {}, through=i.data_through || i.panel_through, checks=b.daily_health?.checks || [], failed=checks.filter(x=>x.status!=='PASS').length, late=LivePrices.late();
    const asks=askingYou(), held=Data.dailyHeld(Settings.dailyUpdate()), life=v?.lifecycle || '', settled=!v || SETTLED.has(life);
    const word=stateMoving(life) ? 'updating' : asks.length && held!==null ? held ? 'daily_held' : 'waits' : stateHeld(life) ? 'stopped' : asks.length || b.current_input_failure || between || !through ? 'not_ready' : failed ? 'checks_failed' : late===undefined ? '' : late===null ? 'ready' : late ? 'late' : 'fresh';
    const names=asks.slice(0,3).flatMap(subjectsOf).join(I18N.zh ? '、' : ', ')+(asks.length>3 ? '…' : ''), several=(n,slots)=>sayData(word,{n:count(n),...slots});
    const said=word==='waits' || word==='daily_held' ? several(asks.length,{names}) : word==='late' ? several(late) : word ? sayData(word,{n:count(failed),m:count(checks.length)}) : '';
    const again=settled && !between ? action(sayData('update'),'preview','update','','button') : '';
    const done=b.receipt?.completed_at, passed=checks.length && !failed ? sayData('checks_passed',{n:count(checks.length)}) : '';
    return html`${Board.title(said,html`${done ? aged(done,sayData('updated',{date:ago(done)})) : ''}${passed ? html`<span>${passed}</span>` : ''}`,again)}${asks.slice(0,3).map(askBox)}${asks.length>3 ? html`<p class="page-note">${sayData('more_asks',{n:count(asks.length-3)})}</p>` : ''}`;
  }
  /* What the page's figures say beside the data: the issues that wait and those settled. */
  function dataAround(b) {
    const known=states.get('issues')?.body, asked=askingYou();
    return {waits:known ? asked.length + (askedOnly(known).issues || []).filter(x=>!asked.includes(x)).length : null,settled:settled(known?.recorded_decisions || []).length,backfilled:b.membership?.bootstrap?.initialization_assumption==='INITIAL_COHORT_BACKFILL_NOT_POINT_IN_TIME'};
  }
  function askBox(issue) {
    const c=issue.case, m=firstMove(c), e=(c.evidence || [])[0] || {}, name=subjectsOf(issue).join(', '), change=m ? Number(m.close)/Number(m.previous_close)-1 : NaN;
    const what=Number.isFinite(change) ? sayData(change<0 ? 'fell' : 'rose',{name,change:pctNumber(Math.abs(change)*100),day:LiveToday.dayOnly(m.session)}) : html`${issueName(subjectsOf(issue),c.failure_code)}${I18N.zh ? '。' : '.'}`;
    const yours=(c.options || []).filter(o=>issue.confirmable_option_ids.includes(o.option_id));
    return html`<section class="data-ask" data-box="decision" aria-label="${name}"><p>${what}${e.action_explained===false ? html`${I18N.zh ? '' : ' '}${sayData('unexplained')}` : ''}</p>${btn(sayData('why'),'workspace-issue-open',c.case_token,'text-btn')}<div class="flow">${yours.map(o=>action(optionText(o),'answer',JSON.stringify([c.case_token,o.option_id]),'','button'))}</div></section>`;
  }
  /* The updates, after each check that did not pass; where it all comes from stands under them. */
  const CHECKS={source_freshness:'data.health.source_freshness',not_null:'data.health.not_null',unique:'data.health.unique',accepted_values:'data.health.accepted_values',relationships:'data.health.relationships'};
  function dataRows(b, v, updates, settled) {
    const failed=(b.daily_health?.checks || []).filter(x=>x.status!=='PASS');
    const rows=[
      failed.length ? plainRow({id:'dataChecks',name:sayData('checks'),open:true,body:kv(failed.map(x=>[t(CHECKS[x.id] || x.id),x.count==null ? t('Unavailable') : count(x.count)]))}) : '',
      settled ? html`<div class="sheet-body">${updates}</div>` : '',
    ].filter(Boolean);
    return rows.length ? plainRows(sayData('updates'),rows,{key:'updates',ic:'history',foot:sayData('sources_said')}) : '';
  }
  /* The Data overview (N6; law 129: the top row's one verb, not while an update runs or waits --
   * its way on is under its row): the figures, then the updates -- the last one with its counts. */
  function data(state) {
    const b=state.body, v=state.view;
    LivePrices.read(); // the page's own answer waits for no other
    if(refusalOf(state.error)) return refusedScene(state,'data');
    if(awaitingPreparation(state)) {
      // whether the workspace can be prepared is Home's owner's answer, read quietly here where it is not yet
      if(!states.get('welcome')) void refresh('welcome','',true);
      if(!states.get('issues')) void refresh('issues','',true);
      // the menu offers to prepare it only where there is no preparation yet; one that is there says its own way on, whatever its state
      const preparation=states.get('welcome')?.body, refused=prepareRefused(), none=!refused && preparation && !preparation.task_id;
      return html`${objectHead(t(dockWord('data')),'','','',none ? [{ic:'cube',action:'workspace-preview',value:'prepare',word:t('Prepare workspace')}] : [])}${LiveTasks.currentGroup?.() || ''}${refused ? cannotPrepare() : none ? unprepared() : preparation ? firstUse() : skeleton('rows')}${LivePrices.sources()}${issuesSection()}`;
    }
    const settled=!v || SETTLED.has(v.lifecycle), between=['MANIFEST_UPDATE_PENDING','ONBOARDING_IN_PROGRESS'].includes(b?.inputs?.readiness_status);
    const head=html`${objectHead(t(dockWord('data')))}${LiveTasks.currentGroup?.() || ''}`;
    const notices=html`${S.error||(state.error && !state.stale)?notRead(t('Workspace action needs attention'),S.error||state.error):''}${noticeFor('data')?noteLine(t('Last operation'),t(noticeFor('data'))):''}${state.loading && !b ? skeleton('head') : ''}`;
    if(!b) return html`${head}${dataRooms(html`${notices}${LivePrices.report(dataAround({}))}`)}`;
    const blocker=between ? banner(t('The workspace is between states'),t('The data owner asks for a new update plan before anything else; previewing one names the pending transition.'),'warning',primary('Preview update','preview','update')) : b.current_input_failure ? notRead(t('Current inputs not readable'),b.current_input_failure,t('The working store\'s current inputs could not be read; the update owner names the cause. Nothing is inferred from it.')) : '';
    const updates=!b.task_id ? updateRecord(b) : v ? updateRows(b,v,state) : notRead(t('Task not read'),state.viewError,t('The update owner names a Task, but its recovery view was not read. Tasks and the activity feed are unaffected; refresh to ask again.'));
    return html`${head}${dataRooms(html`${notices}<div>${dataAnswer(b,v,between)}</div>${blocker}${removedMemberTails(b)}${settled ? '' : updates}${LivePrices.report(dataAround(b))}${dataRows(b,v,updates,settled)}`)}`;
  }
  /* The data's last update when no update Task of its own names it (ST1): the update owner's receipt
   * (one a research update ran, say), else the first use's preparation that brought the data in; only
   * with neither is no update recorded. */
  function updateRecord(b) { // the page's first line offers the update
    const r=b.receipt, prep=Data.preparation();
    if(r?.after?.data_through) return noteLine(t('data.update.last'),html`${dateMove(r.before?.data_through,r.after.data_through)}${r.completed_at ? html` · ${when(r.completed_at)}` : ''}`,'neutral','','checkcircle');
    if(prep?.status==='SUCCEEDED' && prep.task_id) return noteLine(t('data.update.prepared'),b.inputs?.data_through ? t('data.update.through',{date:b.inputs.data_through}) : '','neutral',action('Inspect task','task',prep.task_id),'checkcircle');
    return emptyState(t('No update recorded yet'));
  }
  /* Data issues are Data maintenance's (N5 of the open-issues plan; the user, 2026-09-24): the owner's cases
   * as the lobby's groups -- a Task waiting for the reader before them, the recorded ones folded -- where it
   * lists any, else one line; an issue keeps its own page. The input versions and the storage are the
   * place's other tabs, so the strip above says neither (law 143). */
  /* What a rule settled stands in the record alone: no row, no count. A company it left out is said
   * once, in the owner's own sentence (`left_out`). */
  function askedOnly(b) {
    const open=(rows)=>(rows || []).filter(x=>!x.settled_by_rule);
    return {...b,issues:open(b.issues),recorded_decisions:open(b.recorded_decisions),continued_dispositions:open(b.continued_dispositions)};
  }
  // a workspace with no prices yet still says each price in doubt, whoever it waits for
  const issuesSection=()=>{const b=states.get('issues')?.body;return b && ['issues','continuations','refused_cases','task_refusals'].some(k=>b[k]?.length) ? issues(b) : '';};

  /* ---- the issues page (N6): the data owner's cases, each read as an issue is read -- the move as a
   * figure, the owner's checks in words, your decision among the permitted responses (in words),
   * the owner's own actions apart; the recorded decision in the form's place; an earlier decision
   * on the same listing beside it. The rules are the page's (i). ---- */
  const ISSUE_STATUS={AWAITING_CHOICE:['review_pending','Your decision is asked'],CONFIRMED_PENDING_REVALIDATION:['planned','Decided · applied when the update continues'],WAITING_FOR_RETRY:['deferred','Waiting for the owner\'s retry time'],OPTION_REFUSED:['blocked','The chosen response was refused at execution']};
  const undecided=issue=>['AWAITING_CHOICE','OPTION_REFUSED'].includes(issue.status); // whoever decides it: a Task waits for every one
  const issueAgent=issue=>undecided(issue) && (Data.decisions() || []).some(d=>d.kind==='DATA_ISSUE' && d.case_token===issue.case.case_token && d.waits_on==='AGENT');
  const issueReading=issue=>Boolean(Data.decisionsPending) && undecided(issue); // whose choice it is comes with the decisions
  const pct=(a,b)=>{ if(!(Number.isFinite(a)&&Number.isFinite(b)&&b)) return ''; const c=(a/b-1)*100; return (c>0 ? '+' : '')+pctNumber(c); }; // the shared percentage rule, a move with its sign
  /* The owner's checks of one listing's evidence, in words: what explains the move and what does not. */
  const checksText=(e)=>{const parts=[];if(e.action_explained===false)parts.push(t('workbench.page.price_no_action'));if(e.provider_correction_observed===false)parts.push(t('workbench.page.price_uncorrected'));if(e.identity_verified===true)parts.push(t('workbench.page.price_right_company'));if(e.retry_exhausted)parts.push(t('workbench.page.price_refetched'));if(e.range_start||e.range_end)parts.push(t('workbench.page.price_checked',{a:e.range_start || '',b:e.range_end || ''}));const moves=Array.isArray(e.unexplained_moves) ? e.unexplained_moves.length : 0;if(moves>1)parts.push(t('workbench.page.count_more_unexplained_moves', {n: count(moves-1)}));else if(!moves&&Array.isArray(e.unexplained_sessions)&&e.unexplained_sessions.length)parts.push(t('workbench.page.count_unexplained_sessions', {n:count(e.unexplained_sessions.length),s:e.unexplained_sessions.slice(0,4).join(', ')+(e.unexplained_sessions.length>4 ? ' …' : '')}));return parts.join(' · ') || t('evidence recorded');};
  /* The move as a figure (N6): the close before, the close, the change -- the owner's own numbers. */
  function moveFigure(e) {
    const m=Array.isArray(e.unexplained_moves) ? e.unexplained_moves[0] : null;
    if(!m) return '';
    return rail(html`${stat(t('Close on {d}',{d:m.previous_session}),Number(m.previous_close).toFixed(2))}${stat(t('Close on {d}',{d:m.session}),Number(m.close).toFixed(2))}${stat(t('Move'),pct(Number(m.close),Number(m.previous_close)))}`,'issue-move',t('The unexplained move'));
  }
  /* The decisions recorded before on the same listing (law 125's shared reference): the ones this
   * case carries, then any resolved case that named one of its listings. */
  function earlierDecisions(issue, history) {
    const ids=new Set(issue.case.listing_ids || []);
    const mine=(issue.prior_decisions || []).map(d=>({option:d.receipt?.policy_decision?.option_id || d.effect?.option_id,retry:d.effect?.retry_after_at,refused:d.effect?.failure_reasons?.length}));
    const others=history.filter(h=>h.case_token!==issue.case.case_token && (h.listing_ids || []).some(id=>ids.has(id))).map(h=>({option:h.resolution?.receipt?.policy_decision?.option_id,retry:h.resolution?.effect?.retry_after_at}));
    const all=[...mine,...others].filter(d=>d.option);
    if(!all.length) return '';
    return html`<ul class="issue-earlier" aria-label="${t('Earlier decisions on this listing')}">${all.map(d=>html`<li>${icon('history')}<span>${t('Earlier decision')}: <strong>${optionText({option_id:d.option})}</strong>${d.retry ? html` · ${t('retry after {t}',{t:when(d.retry)})}` : ''} · ${t(d.refused ? 'refused at execution' : 'workbench.page.price_ran')}</span></li>`)}</ul>`;
  }
  function issueBody(issue, history) {
    const c=issue.case, selected=S.options.get(c.case_token)||'', [tone,word]=ISSUE_STATUS[issue.status] || ['review_pending',issue.status], agent=issueAgent(issue), reading=issueReading(issue);
    const resolution=issue.resolution, effect=resolution?.effect, receipt=resolution?.receipt;
    const decided=Boolean(resolution) && issue.status!=='OPTION_REFUSED';
    const asking=!decided && issue.options_current;
    const subjects=(c.listing_ids || []).map(id=>listingName(issue.subjects,id));
    const evidence=(c.evidence || []).slice(0,6);
    const ok=(o)=>issue.confirmable_option_ids.includes(o.option_id), yours=(c.options || []).filter(ok), owners=(c.options || []).filter(o=>!ok(o));
    const evidenceMarkup=html`${evidence.map(e=>html`<div class="issue-evidence-item">${evidence.length>1 ? html`<h3>${listingName(issue.subjects,e.listing_id)}</h3>` : ''}${moveFigure(e)}<p class="issue-checks">${checksText(e)}</p></div>`)}${(c.evidence || []).length>6 ? html`<p class="issue-checks">${t('workbench.page.count_more_listings_in_the_exact_record', {n: count(c.evidence.length-6)})}</p>` : ''}`;
    const standing=issue.standing_quarantine?.standing?.filter(s=>s.continuation_refused?.length) || [];
    const why=html`${standing.length ? noteLine(t('Asked again although a decision stands'),t('the owner could not continue the standing quarantine: {reasons}',{reasons:standing.flatMap(s=>s.continuation_refused).map(x=>codeWords(x)).join(', ')}),'info') : ''}${effect?.failure_reasons?.length ? noteLine(t('Refused at execution'),effect.failure_reasons.map(x=>codeWords(x)).join(', '),'warning') : ''}`;
    // your decision: the permitted responses in words while it is asked; the recorded one in its place
    const optionRow=(o)=>html`<label class="issue-option${selected===o.option_id ? ' is-selected' : ''}"><input type="radio" name="issue-${c.case_token}" value="${o.option_id}" data-workspace-option="${c.case_token}"${selected===o.option_id ? ' checked' : ''}><span><strong>${optionText(o)}</strong>${optionNote(o) ? html`<small>${optionNote(o)}</small>` : ''}</span></label>`;
    const delegateActions=(get('issues')?.continuations || []).filter(v=>v.task_kind==='workspace_preparation' && v.lifecycle==='BLOCKED' && v.failure_code==='data.truth_review_required')
      .map(v=>action(t('Authorize external executor for Task {id}',{id:short(v.task_id,SHORT.id)}),'delegate',JSON.stringify([c.case_token,v.task_id]),!selected ? t('workbench.page.price_choose') : ''));
    // an agent's first use decides alone; outside it the agent goes first, and the person may choose
    const firstUse=agent && (Data.decisions() || []).some(d=>d.kind==='FIRST_USE');
    const form=asking && reading ? noteLine(t('decisions.decider_reading')) : asking && !firstUse ? html`${agent ? noteLine(t('Agent is deciding data issues'),t('data.left_out.agent_first')) : ''}<fieldset class="issue-options"><legend>${t('Your decision')}</legend>${yours.map(optionRow)}</fieldset><div class="flow">${action('workbench.page.price_preview','issue',c.case_token,!selected ? t('workbench.page.price_choose') : '','button primary')}${delegateActions}</div>` : agent ? noteLine(t('Agent is deciding data issues')) : '';
    const recorded=decided ? html`<p class="issue-decision">${icon('checkcircle')}<span>${t('Decision')}: <strong>${optionText((c.options || []).find(o=>o.option_id===receipt?.policy_decision?.option_id) || {option_id:receipt?.policy_decision?.option_id})}</strong>${effect?.retry_after_at ? html` · ${t('retry after {t}',{t:when(effect.retry_after_at)})}` : ''} · ${t(issue.status==='WAITING_FOR_RETRY' ? 'the owner retries then' : 'applied when the update continues')}</span></p>` : '';
    const expired=!decided && !issue.options_current ? noteLine(t('These options expired'),t('The owner must assess the case again (run the update again) before a decision can be confirmed.'),'warning') : '';
    const theirs=owners.length && asking ? html`<div class="issue-owner-actions"><p class="issue-owner-label">${t('workbench.page.price_by_itself')}${infoMark(t('workbench.page.price_by_itself_about'))}</p><ul>${owners.map(o=>html`<li>${optionText(o)}${optionNote(o) ? html` <span class="muted">· ${optionNote(o)}</span>` : ''}</li>`)}</ul></div>` : '';
    return html`<section class="panel issue-card" data-box="decision" data-issue-status="${issue.status}"><div class="panel-body">${evidenceMarkup}${earlierDecisions(issue,history)}${why}${recorded}${expired}${form}${theirs}<p class="card-foot">${hashCell(c.case_token)}</p></div></section>${delegationRows((get('issues')?.delegations || []).filter(g=>g.case_token===c.case_token))}`;
  }
  /* An issue is named by its listing and its kind in the owner's words (`QD000 · Unexplained move`). */
  /* Every listing the Data issues answer names, by its symbol: an open case's subjects, a rule's decided row, a
   * standing quarantine. A recorded decision carries its listing ids alone, so its row reads its names here. */
  const listingNames=(b)=>Object.assign({},...[...(b.issues || []),...(b.recorded_decisions || [])].map(x=>x.subjects || {}),...[...(b.decided_by_rule?.decided || []),...(b.continued_dispositions || [])].filter(x=>x.listing_id && x.symbol).map(x=>({[x.listing_id]:x.symbol})));
  const issueName=(subjects,code)=>`${subjects.join(', ') || t('Unnamed listing')} · ${codeWords(code)}`;
  // a listing no answer names reads as unnamed: its id is no name; the id stays in the page's labelled Listing fact
  const listingName=(names,id)=>names[id] || t('Unnamed listing');
  const subjectsOf=(issue)=>(issue.case.listing_ids || []).map(id=>listingName(issue.subjects,id));
  const firstMove=(c)=>(c.evidence || [])[0]?.unexplained_moves?.[0] || null;
  const daysOf=(issue)=>(issue.case.evidence || []).flatMap(one=>(one.unexplained_moves || []).map(move=>move.session));
  /* A Task that waits for the reader to continue it (N6): named once, in words -- a decision
   * recorded is said as recorded, never as still needed -- with its one way on. Offered only when no case asks first. */
  function continuationCard(c, i, decided) {
    const code=c.failure_code || c.failure_reason?.code || '', update=c.operation==='DATA_UPDATE_RUN';
    const verb=action(update ? 'Continue this update' : 'Continue this Task','continue',String(i),'','button primary'); // the Data page's and the Home's verb for the same Task
    if(!update && code==='data.truth_review_required' && decided) return banner(t('Decision recorded'),t('Decided · applied when the update continues'),'neutral',verb,'checkcircle',true);
    if(update && code==='data.truth_review_required' && decided) return banner(t('Your decision is recorded'),t('Continue the update: the owner checks the evidence again and applies your decision; nothing recorded is undone.'),'neutral',verb,'checkcircle',true); // law 148: the stopped update waits for the reader -- a decision
    const why=c.failure_reason?.explanation && !String(c.failure_reason.explanation).includes(code || '\0') ? c.failure_reason.explanation : explain(code) || (code ? codeWords(code) : t('The Task stopped by name.'));
    return banner(t(Data.decisionsPending ? 'decisions.continuer_reading' : (Data.decisions() || []).some(d=>d.kind==='STOPPED_TASK' && d.task_id===c.task_id && d.waits_on==='AGENT') ? update ? 'Data update needs attention' : 'Preparation needs attention' : update ? 'The data update waits for you to continue it' : 'The preparation waits for you to continue it'),why,'neutral',verb,'clock',true); // law 148: a decision
  }
  function delegationRows(grants) {
    if(!grants.length) return '';
    return panel(t('External decision grants'),'',html`${grants.map(g=>formRow({
      title:optionText({option_id:g.option_id}),
      line:html`${t('Expires')} ${when(g.expires_at)}`,
      control:action('Revoke grant','revoke-delegation',g.grant_hash),
    }))}`);
  }

  // the family every first use prepares is named by what it holds; one a person named keeps that name
  const familyName=(id)=>id==='factor-development' ? t('workbench.page.inputs_daily') : id;
  const inputLifecycle=(lifecycle)=>lifecycle==='REGISTERED' ? t('workbench.page.inputs_first') : lifecycle==='SUCCEEDED' ? sayInputs('later') : lifecycle ? coded(lifecycle) : '';
  /* ---- Data's three pages: their names at the left, and at the right cards with a head ---- */
  function dataRooms(body) {
    const cutoff=Data.inputs().map(x=>x.cutoff).filter(Boolean).sort().at(-1), asks=askingYou().length;
    return Board.rooms(t(dockWord('data')),[{page:'data',ic:'data',name:sayData('overview')},{page:'inputs',ic:'cube',name:sayData('research'),note:cutoff ? cutoff.slice(5) : ''},{page:'issues',ic:'warning',name:sayData('issues'),waits:asks}],here(),body);
  }

  /* A record that was refused, with the end of its id and the way to copy the whole; a file reads as a place, never by its path. */
  const refusedAt=(r,id,file='')=>refusal(r,'warning',{catalog:true,more:html`<p>${file ? copyId(file,t('workbench.page.storage_place')) : hashCell(id)}</p>`,next:prerequisiteWays(r.next_requests)});

  /* ---- the prices in doubt: what waits for the person, what was settled and how, and what is not used for now ---- */
  const sayIssue=(key,slots)=>t('workbench.page.issue_'+key,slots), MANY=10;
  /* Companies by their own names, one the prices do not name by its symbol; and under them their symbols with what is wrong. */
  const namedStock=(symbol)=>(get('issues')?.recorded_decisions || []).find(x=>x.companies?.[symbol])?.companies[symbol] || LivePrices.nameOf(symbol) || symbol, stocks=(symbols)=>symbols.map(namedStock).join(I18N.zh ? '、' : ', ');
  const begun=(words)=>words.charAt(0).toUpperCase()+words.slice(1); // a reason another sentence holds, standing alone
  const wrongWith=(symbols,code,days=[])=>[...symbols.filter(x=>namedStock(x)!==x),codeWords(code),days.map(LiveToday.wholeDay).join(I18N.zh ? '、' : '; ')].filter(Boolean).join(' · ');
  /* One move is one row, however often the prices behind it were read again and asked of. */
  const moveOf=(h)=>h ? JSON.stringify([h.listing_ids,h.failure_code,h.sessions?.length ? h.sessions : h.case_token]) : '';
  const settled=(history)=>history.filter((h,i)=>history.findIndex(x=>moveOf(x)===moveOf(h))===i);
  /* The first ten stand, and the rest under one line. */
  const rowsOf=(rows)=>rows.length>MANY+1 ? html`${rows.slice(0,MANY)}${plainRow({name:sayIssue('rest',{n:count(rows.length-MANY)}),body:html`<div class="plain-box">${rows.slice(MANY)}</div>`})}` : rows;
  function issues(b) {
    const own=askedOnly(b), names=listingNames(b), asked=askingYou(), waiting=(own.issues || []).filter(x=>!asked.includes(x)), history=settled(b.recorded_decisions || []), standing=own.continued_dispositions || [], token=hashParams().get('issue') || '', sought=moveOf((b.recorded_decisions || []).find(h=>h.case_token===token));
    const refused=[...(b.task_refusals || []),...(b.refused_cases || [])].map(r=>refusedAt(r,r.task_id || r.case_token));
    const decided=(own.issues || []).some(x=>x.status==='CONFIRMED_PENDING_REVALIDATION'), onward=(own.issues || []).some(undecided) ? '' : (b.continuations || []).map((c,i)=>c.operation==='DATA_UPDATE_RUN' ? '' : continuationCard(c,i,decided));
    const state=(x)=>t(issueReading(x) ? 'decisions.decider_reading' : issueAgent(x) ? 'Agent is deciding data issues' : (ISSUE_STATUS[x.status] || ['',x.status])[1]);
    const open=waiting.map(x=>plainRow({name:stocks(subjectsOf(x)),line:wrongWith(subjectsOf(x),x.case.failure_code,daysOf(x)),end:state(x),to:'issues',extra:{issue:x.case.case_token}}));
    const done=history.map(h=>{const {facts}=dataDecisionWords(h.resolution?.receipt), symbols=(h.listing_ids || []).map(id=>listingName(names,id)), option=h.resolution?.receipt?.policy_decision?.option_id;
      return plainRow({name:stocks(symbols),line:wrongWith(symbols,h.failure_code,h.sessions),end:option ? optionText({option_id:option}) : '',open:moveOf(h)===sought,body:kv([...facts.map(([k,v])=>[k || sayIssue('by'),v]),...(h.resolution?.effect?.quarantines || []).slice(0,1).filter(q=>q.recheck_after_at).map(q=>[sayIssue('recheck'),when(q.recheck_after_at)]),[sayIssue('id'),hashCell(h.case_token)]])});});
    const left=[...(b.left_out || []).map(x=>{
      const symbols=x.symbols || [];
      const controls=symbols.filter(symbol=>x.next_requests?.['reopen:'+symbol]).map(symbol=>
        typedBtn(t('workbench.page.reopen_action',{symbol}),'workspace-reopen',symbol,'button compact'));
      return plainRow({
        name:x.companies.join(I18N.zh ? '、' : ', '),
        line:[...symbols.filter(one=>!x.companies.includes(one)),begun(t(x.why))].join(' · '),
        end:controls.length ? controls : '',
      });
    }),
      ...standing.map(d=>plainRow({name:namedStock(d.symbol || t('Unnamed listing')),line:[d.symbol,d.recheck_after_at ? sayIssue('again',{when:when(d.recheck_after_at)}) : ''].filter(Boolean).join(' · ')}))];
    return html`${refused}${onward}
      ${plainRows(sayIssue('waiting'),asked.length || open.length ? html`${asked.map(askBox)}${open}${b.next_cursor ? html`<div class="sheet-note"><span>${sayIssue('more',{n:count((b.issues || []).length)})}</span><span class="page-tools">${typedBtn(t('Read more'),'workspace-more',b.next_cursor,'button compact',S.busy ? t('Reading') : '')}</span></div>` : ''}` : plainRow({name:sayIssue('none')}),{key:'waiting',ic:'warning',n:asked.length+open.length})}
      ${done.length ? plainRows(sayData('settled'),rowsOf(done),{key:'settled',ic:'check',n:done.length}) : ''}
      ${left.length ? plainRows(sayIssue('left'),left,{key:'left',ic:'eye',n:(b.left_out || []).reduce((n,x)=>n+x.companies.length,0)+standing.length}) : ''}${delegationRows(b.delegations || [])}`;
  }
  /* A price in doubt on a page of its own: the move, what was checked, and what can be done. */
  function issuePage(b, token) {
    const issue=(b.issues || []).find(v=>v.case.case_token===token);
    if(!issue) return null;
    const history=b.recorded_decisions || [], asking=(b.issues || []).some(undecided), decided=(b.issues || []).some(v=>v.status==='CONFIRMED_PENDING_REVALIDATION'), facts=dataDecisionWords(issue.resolution?.receipt).facts.map(([k,v])=>[k || sayIssue('by'),v]);
    return html`${plainRows(stocks(subjectsOf(issue)),html`<div class="sheet-body">${issueBody(issue,history)}${facts.length ? kv(facts) : ''}</div>`,{key:'issue',ic:'warning',note:wrongWith(subjectsOf(issue),issue.case.failure_code,daysOf(issue))})}${asking ? '' : (b.continuations || []).map((c,i)=>continuationCard(c,i,decided))}`;
  }

  /* ---- the inputs page: each copy of the data that research reads, the newest first ---- */
  const sayInputs=(key,slots)=>t('workbench.page.inputs_'+key,slots);
  const CAPTURED={REUSED_EXACT:'saved_before',SUCCEEDED:'saved'};
  function inputs(b) {
    const groups=b.inputs || [], capture=get('capture'), all=groups.flatMap(group=>[...(group.versions || [])].reverse().map(v=>({...v,group}))), token=hashParams().get('version') || '';
    const cutoff=all.map(v=>v.end).filter(Boolean).sort().at(-1) || '', through=Data.clocks().data, newer=all.length>0 && through>cutoff, day=LiveToday.dayOnly;
    const refused=(b.refusals || []).map(r=>refusedAt(r,r.publication_hash || r.input_id));
    // more than one kind of data asks which; the one every workspace has is chosen already
    const kind=groups.length>1 ? html`<span id="workspaceInputFamilyLabel" class="sr-only">${t('Input family')}</span>${picker('workspaceInputFamily',[['',t('Choose explicitly')],...groups.map(v=>[v.input_id,familyName(v.input_id)])],{selected:S.family,labelId:'workspaceInputFamilyLabel'})}` : '';
    const save=newer ? html`<div class="sheet-note"><span>${sayInputs('newer',{day:day(through),cutoff:day(cutoff)})}</span><span class="page-tools">${kind}${typedBtn(sayInputs('update',{day:day(through)}),'workspace-preview','capture','button primary',S.busy ? t('Waiting for the product owner') : S.family ? '' : t('Choose the input family first'))}</span></div>` : '';
    const under=capture && capture.status!=='CONFIRMATION_REQUIRED' ? html`<div class="sheet-note"><span>${CAPTURED[capture.status] ? sayInputs(CAPTURED[capture.status],{day:day(capture.publication?.source?.panel_through || through)}) : capture.failure_code ? explain(capture.failure_code) || codeWords(capture.failure_code) : sayInputs('saving')}</span>${capture.task_id ? html`<span class="page-tools">${task(capture)}</span>` : ''}</div>` : '';
    const shown=all.some(v=>v.binding_hash===token) ? token : all[0]?.binding_hash, runs=Data.experiments();
    const row=(v)=>{
      const years=v.start && v.end ? Math.round((new Date(v.end)-new Date(v.start))/YEAR) : 0, used=runs ? runs.filter(x=>x.input_binding_hash===v.binding_hash).length : null, bad=v.unreadable || !v.available;
      return plainRow({id:'version-'+v.binding_hash.slice(-8),name:v.end ? sayInputs('to',{day:v.end}) : sayInputs('unread'),line:v.start ? sayInputs('from',{day:v.start,years:count(years)}) : '',open:v.binding_hash===shown,
        end:bad ? Board.state('watch',sayInputs('unread')) : v.configured_default ? Board.state('passed',sayInputs('in_use')) : v.end===cutoff ? sayInputs('newest') : '',
        body:kv([groups.length>1 ? [sayInputs('kind'),familyName(v.group.input_id)] : null,[sayInputs('came'),inputLifecycle(v.lifecycle)],bad ? [sayInputs('files'),html`${sayInputs('files_missing')}${v.unreadable ? html` ${explain(v.unreadable) || codeWords(v.unreadable)}` : ''}`] : null,used===null ? null : [sayInputs('used'),t('workbench.page.inputs_used_n', {n: count(used)})],[sayIssue('id'),hashCell(v.binding_hash)]].filter(Boolean))});
    };
    return html`${refused}${plainRows(sayData('research'),all.length ? html`${save}${under}${rowsOf(all.map(row))}` : plainRow({name:t('No input family published')}),{key:'inputs',ic:'cube',n:all.length>1 ? all.length : null,foot:sayInputs('kept')})}`;
  }
  const YEAR=365.25*24*3600*1000; // ms

  /* ---- the storage page: what takes the space, the backups, and what a cleanup can remove ---- */
  const sayStorage=(key,slots)=>t('workbench.page.storage_'+key,slots), sizeOf=(n)=>Settings.size(Number(n) || 0);
  const PARTS={WORKING_DATABASE:'prices',IMMUTABLE_INPUTS:'versions',ARTIFACTS:'factors',RESEARCH_EXPERIMENTS:'results',PROVIDER_CACHE:'downloads',STAGING:'preparing',EVIDENCE_KNOWLEDGE:'search',ALTERNATIVE_EVIDENCE:'filings',PORTFOLIO_LEDGER:'holdings',PREPARATION:'first_use',HOST_RECORDS:'updates',AUTHORITY:'strategies',RETRIEVAL_MODEL:'model'};
  const ABOUT=new Set(['prices','versions','factors','results','downloads','search','filings','holdings','first_use','updates','strategies','model']); // the parts with a sentence of their own
  const CAPACITY={CLEANUP_RECOMMENDED:'near',CAP_EXCEEDED:'over'}, SMALL=0.005; // a part under half a percent stands with the rest
  /* What takes the space, the largest first, each as long as its share; the small ones in one row, and what every workspace on this
   * computer shares said under them. */
  function spaceCard(b) {
    if(!b) return Board.card('space',{name:sayStorage('space'),ic:'pie',note:''},html`<p class="sheet-warn still">${sayStorage('counting')}</p>${Board.held()}`);
    const total=Number(b.managed_bytes) || 0, parts=Object.entries(b.by_root || {}).map(([root,v])=>({name:PARTS[root] ? sayStorage(PARTS[root]) : codeWords(root),tip:ABOUT.has(PARTS[root]) ? sayStorage(PARTS[root]+'_about') : '',bytes:Number(v.physical_bytes) || 0})).filter(x=>x.bytes).sort((x,y)=>y.bytes-x.bytes);
    const large=parts.filter(x=>x.bytes>=total*SMALL), small=parts.filter(x=>x.bytes<total*SMALL), rest=small.reduce((n,x)=>n+x.bytes,0);
    const rows=[...large,...(rest ? [{name:sayStorage('rest'),bytes:rest,tip:small.map(x=>x.name).join(I18N.zh ? '、' : ', ')}] : [])], cap=b.budget?.cap_bytes, free=sizeOf(b.free_disk_bytes);
    const said=CAPACITY[b.capacity_status];
    return Board.card('space',{name:sayStorage('space'),ic:'pie',tools:link(sayStorage('cap_change'),'settings','text-btn compact',{row:'storageCap'}),value:sizeOf(total),note:cap ? sayStorage('space_of',{cap:sizeOf(cap),free}) : sayStorage('space_free',{free})},
      html`${said ? html`<p class="sheet-warn">${Board.state('watch',sayStorage(said))}</p>` : ''}<dl class="share-rows">${rows.map(x=>html`<div><dt${x.tip ? html` class="hint" tabindex="0" data-tip="${x.tip}"` : ''}>${x.name}</dt><dd class="share-bar"><i style="width:${(100*x.bytes/total).toFixed(1)}%"></i></dd><dd class="num">${sizeOf(x.bytes)}</dd></div>`)}</dl>${b.shared_bytes==null ? '' : html`<p class="card-foot">${sayStorage('space_shared',{size:sizeOf(b.shared_bytes)})}</p>`}`);
  }
  async function readBackups() {
    const state={loading:true,body:get('backups') || null,retry:false};states.set('backups',state);
    const active=()=>states.get('backups')===state && here()==='storage';
    try {
      const body=await Data.read('/api/workspace/backup',true);
      if(active()){state.body=body;state.error='';}else state.retry=true;
    } catch(e) {
      if(e?.name==='AbortError' || !active())state.retry=true;else state.error=e.message;
    } finally {
      state.loading=false;if(active())patchMain();
    }
  }
  /* How to go back to a backup: words for the person, and with them, once copied, the exact command, which needs no workspace that opens. */
  const goBack=(bk,last)=>{const words=sayStorage('backup_ask',{when:when(last.created_at)});return toAsk(words,[words,bk.restore_command,bk.commands_for].filter(Boolean).join('\n'));};
  /* The backups: when the last one was made, those that are kept, how to go back to one, and the one made now. */
  function backupCard() {
    const s=states.get('backups');
    if(!s || (!s.loading && s.retry)) void readBackups();
    const bk=s?.body, name=t('Backups'), ic='archive', failed=s?.error;
    const make=typedBtn(t('Back up now'),'workspace-preview','backup','button compact',S.busy ? t('Waiting for the product owner') : failed ? t('The backups could not be read') : bk ? '' : t('Reading the backups'));
    const unread=failed ? notRead(t('Backups not read'),failed,explain(String(failed).split(':')[0])) : '';
    if(!bk) return Board.card('backups',{name,ic,tools:make},unread || Board.held());
    const kept=bk.generations || [], last=kept[0], attempt=bk.last_automatic_attempt, refused=(bk.refusals || []).map(r=>refusedAt(r,r.generation_hash,r.generation_file));
    const notMade=(one)=>html`<p class="sheet-warn">${Board.state('watch',sayStorage('backup_failed',{when:when(one.at)}))} ${explain(one.failure_code) || codeWords(one.failure_code || '')}</p>`;
    const wrong=bk.being_written ? html`<p class="sheet-warn">${Board.state('waiting',sayStorage('backup_writing',{when:when(bk.being_written.since)}))}</p>` : attempt?.status==='FAILED' ? notMade(attempt) : attempt?.status==='PENDING' ? html`<p class="sheet-warn">${Board.state('waiting',sayStorage('backup_waits'))}</p>${attempt.earlier ? notMade(attempt.earlier) : ''}` : '';
    if(!last) return Board.card('backups',{name,ic,tools:make},html`${unread}${refused}${wrong}${refused.length ? '' : Board.none(html`<p>${sayStorage('backup_none')}</p><p>${sayStorage('backup_next')}</p>`)}`);
    const holds=g=>g.record_holds ? ` · ${sayStorage('backup_record')}` : '';
    const rows=kept.map(g=>html`<li><span>${when(g.created_at)}</span><span class="still">${t(g.reason==='REQUEST' ? 'On request' : 'After a data update')}${holds(g)}</span></li>`);
    return Board.card('backups',{name,ic,tools:make,value:when(last.created_at),note:sayStorage('backup_kept',{n:count(kept.length),size:sizeOf(bk.bytes)})+holds(last)},
      html`${unread}${refused}${wrong}${kept.length>1 ? html`<ul class="sheet-list">${rows}</ul>` : ''}${goBack(bk,last)}<p class="card-foot">${sayStorage('backup_where')} ${btn(html`${icon('copy')}${sayStorage('backup_copy')}`,'copy-text',bk.backup_root,'text-btn compact')}</p>`);
  }
  /* What can be removed: nothing until it is looked for, then how much, and the way to agree to it. */
  function cleanupCard(b) {
    const plan=get('cleanup'), pending=b?.pending_cleanup || [], look=typedBtn(sayStorage('clean_look'),'workspace-preview','cleanup','button compact',S.busy ? t('Waiting for the product owner') : !b ? t('Reading') : pending.length ? sayStorage('clean_stopped') : '');
    const counting=S.busy && S.kind==='cleanup', found=counting ? sayStorage('clean_counting') : plan ? plan.reclaimable_bytes>0 ? sayStorage('clean_found',{size:sizeOf(plan.reclaimable_bytes)}) : sayStorage('clean_nothing') : '';
    return plainRows(sayStorage('clean'),html`${pending.map(hash=>html`<div class="sheet-note"><span>${Board.state('stopped',sayStorage('clean_stopped'))}</span><span class="page-tools">${typedBtn(sayStorage('clean_go_on'),'workspace-resume-cleanup',hash,'button primary')}</span></div>`)}${plainRow({name:found || sayStorage('clean_about')})}`,{key:'cleanup',ic:'brush',tools:look,note:found ? sayStorage('clean_about') : ''});
  }
  /* The workspaces whose folder is gone: each kept whole until the person lets it go here, one at a time. */
  function missingCard(rows) {
    return rows?.length ? plainRows(t('storage.missing_title'),rows.map(v=>formRow({title:v.name,line:html`${t('storage.missing_since')} ${dayOf(v.missing_since)} · ${t('storage.missing_results')} ${sizeOf(v.results_bytes)} · ${t('Backups')} ${missingBackups(v)}`,control:html`${v.last_folder ? btn(sayStorage('backup_copy'),'copy-text',v.last_folder,'text-btn compact') : ''}${action('storage.missing_delete','delete-missing',v.workspace_id)}`})),{key:'missing',ic:'warning',n:rows.length,foot:t('storage.missing_kept')}) : '';
  }
  const storage=(b)=>html`<div class="page-cards">${spaceCard(b)}${backupCard()}</div>${missingCard(b?.missing_workspaces)}${cleanupCard(b)}`;
  /* The pages behind Data and Settings: their own words above the cards, where an operation or a read was refused. */
  function page() {
    const name=here(), state=sceneState(name);
    if(!state) return skeleton('head');
    if(SCENE_ROUTE[name]) return name==='welcome' ? firstUse() : data(state);
    const b=state.body, token=name==='issues' ? hashParams().get('issue') || '' : '', wrong=S.error || state.error;
    if(name!=='storage') LivePrices.read();
    const said=html`${wrong ? notRead(t('Workspace action needs attention'),wrong,explain(String(wrong).split(':')[0])) : ''}${noticeFor(name) ? noteLine(t('Last operation'),t(noticeFor(name))) : ''}`;
    const body=name==='storage' ? storage(b) : !b ? skeleton('rows') : name==='inputs' ? inputs(b) : token && issuePage(b,token) || issues(b);
    return html`${objectHead(t(dockWord(name)))}${name==='storage' ? Settings.rooms(html`${said}${body}`) : dataRooms(html`${said}${body}`)}`;
  }
  const answer=(value)=>{ const [token,option]=JSON.parse(value); S.options.set(token,option); return preview('issue',token); };
  return {pages,page,firstUse,answer,prepareRefused,refresh,preview,commit,observe,loaded:()=>LivePrices.loaded(states.get('welcome')?.preview),fold,inspect,follow,current,stopWords,networkWords,deferWords,afterPaint:(pageChanged=false)=>{W.afterPaint();if(pageChanged)entered();},bind:()=>W.bind(),selectedTask,
    task:id=>LiveTasks.open(id),more:cursor=>refresh('issues',cursor),openIssue:(token)=>{objectEntry('issue:'+token);navigate('issues',{issue:token});},openVersion:(hash)=>{const via=app.page==='storage' ? 'storage' : '';objectEntry('version:'+hash);navigate('inputs',{version:hash,via});},dismissConfirmation:()=>{S.revision++;S.pending=null;},
    changed:(name,value)=>{invalidate();if(name==='family')S.family=value;else S.options.set(name,value);render();},
    scene:(page='welcome')=>{const s=states.get(page);return s ? {body:s.body,view:s.view,loading:s.loading,readAt:s.readAt} : null;},
    area:()=>W.area()};
})();

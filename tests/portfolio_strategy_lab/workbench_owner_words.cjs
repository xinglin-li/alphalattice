// TE12: owner declarations drive the vocabulary boundary, not a scene's few values.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
assert.equal(process.env.TZ,'UTC');
const library=require('./workbench_library.cjs'),finish=library.guard('workbench_owner_words');
const appDir=process.argv[2],[groups,details,counts,kept]=JSON.parse(fs.readFileSync(0,'utf8')),w=library.words(appDir);
for(const [id,slots,en,zh] of counts){
  w.I18N.set('en');
  assert.equal(w.t(id,slots),en,id);
  w.I18N.set('zh-CN');
  assert.equal(w.t(id,slots),zh,id);
  assert.equal(w.said(en,w.MESSAGE_WORDS[id]?.by_id ? id : undefined),zh,id+' from the filled English sentence');
}
w.I18N.set('en');
assert.equal(w.said(kept),kept,'kept words stay as recorded');
assert.ok(Object.isFrozen(w.I18N.catalog));
w.I18N.set('zh-CN');
assert.equal(w.t('strategy_judge.question_asked',{asked:'只看现金'}),'问题：“只看现金”');
w.I18N.set('en');
const messageSamples = ['2026-12-28', 'Acme', 'D:/A folder/book.json', 'Recorded words.'];
const byId = Object.entries(w.MESSAGE_WORDS).filter(([, row]) => row.by_id);
const ones = library(appDir).MESSAGE_ONE;
assert.ok(byId.length, 'the page keeps the registry policy with its words');
for (const [id, forms] of Object.entries(w.MESSAGE_WORDS)) {
  for (const locale of ['en', 'zh-CN']) {
    w.I18N.set(locale);
    assert.equal(w.t(id), forms[locale], 'registered message ' + id + '/' + locale);
  }
}
for (const [id, row] of byId) {
  const one = ones[id];
  const slots = [...new Set([...row.en.matchAll(/\{(\w+)\}/g)].map((match) => match[1]))];
  for (const n of one ? [1, 3] : [3]) {
    const vars = Object.fromEntries(slots.map((slot, i) => [slot, messageSamples[i % messageSamples.length]]));
    if (one) vars[one.by] = n;
    w.I18N.set('en');
    const answer = w.t(id, vars);
    w.I18N.set('zh-CN');
    const expected = w.t(id, vars);
    assert.equal(w.said(answer, id), expected, 'keyed answer ' + id + '/' + n);
    const code = id.endsWith('.detail') ? id.slice(0, -7) : id;
    assert.equal(w.t(answer, undefined, code), expected, 'keyed refusal ' + code + '/' + n);
  }
}
const wrongDetail = 'This is a different owner’s detail.';
assert.equal(w.said(wrongDetail, 'workbench.page.data_years'), wrongDetail);
const missing=[];
const cause={exception_type:'DataTargetSessionLag',step:'prepare_data',detail:'At 2026-10-07, 0 of 10 listings have a market bar; the baseline needs at least 5. Latest common bar: 2026-09-10.'};
w.I18N.set('en');const englishCause=String(w.causeLine(cause));w.I18N.set('zh');const chineseCause=String(w.causeLine(cause));
assert.ok(chineseCause!==englishCause&&/[\u3400-\u9fff]/.test(chineseCause)&&!chineseCause.includes(cause.detail),'generated stop detail reads through its catalog key');
assert.deepEqual(chineseCause.match(/\d+/g)?.sort(),englishCause.match(/\d+/g)?.sort(),'translated stop keeps every owner date and count');
for(const [owner,codes] of Object.entries(groups)) {
  assert.ok(codes.length,'nonempty owner declaration: '+owner);
  for(const code of codes)if(owner==='Task stages' ? w.stageOf(code).word==='Word not declared' : owner==='actor kinds' ? !w.ACTORS[code] : !w.declaredCodeWord(code))missing.push(`${owner}: ${code}`);
}
assert.deepEqual(missing,[],'every consumed closed owner value has explicit words');
// WD3: a typed hash is named by its hex, never by its algorithm (rows read `blake3:1`); other identities keep their cut.
const hex='0123456789abcdef'.repeat(4);
for(const [id,n,shown] of [['blake3:'+hex,8,hex.slice(0,8)],['blake3:'+hex,12,hex.slice(0,12)],[hex,8,hex.slice(0,8)],
  ['fixture-workspace-of-the-reader',8,'fixture-workspace'],['goal:weekly-review',8,'goal:weekly-review']])
  assert.equal(library(appDir).short(id,n),shown,`short(${id}, ${n})`);
for (const [language, label] of [['en', 'Copy the reference'], ['zh-CN', '复制引用']]) {
  w.I18N.set(language);
  const reference = String(w.hashCell('blake3:' + hex));
  assert.ok(reference.includes('data-action="copy-text"') && reference.includes(`data-value="blake3:${hex}"`));
  assert.ok(reference.includes(label));
  assert.doesNotMatch(reference.replace(/<[^>]+>/g, ''), new RegExp(hex.slice(0, 12)));
}
// A sentence that names one slot twice takes each value in its turn, and the data rule's reads in the reader's language.
for(const [id,...values] of [['retrieval.legacy_canary_rebuild','2026-12-23','8'],['strategy_activation.book_too_short','41','252'],['data.issues.decided_by_rule','the rule','3','5','1%','2','4','515','518']]) {
  const forms=w.MESSAGE_WORDS[id]||w.MESSAGES?.[id];assert.ok(forms,'the page holds the sentence: '+id);let i=0;
  const said=forms.en.replace(/\{\w+\}/g,()=>values[i++]);w.I18N.set('zh-CN');const zh=String(w.t(said));w.I18N.set('en');assert.equal(String(w.t(said)),said);
  assert.ok(/[\u3400-\u9fff]/.test(zh)&&zh!==said,id+': '+zh);for(const value of values.filter(v=>/\d/.test(v)))assert.ok(zh.includes(value),id+' keeps '+value+': '+zh);
}
// Where the word that fills a place is Chinese and so is the word beside it, no space stands between them; beside a Latin word or a figure it does.
w.I18N.set('zh-CN');
for(const [id,slots,shown] of [['workbench.board.monthly_of',{name:'等权基准'},'等权基准为月末值'],['workbench.board.monthly_of',{name:'标普 500'},'标普 500 为月末值'],['workbench.board.monthly_alone',{name:'以 100 为起点'},'月末值，以 100 为起点'],['workbench.page.review_reviewed',{date:'18 小时前'},'18 小时前复核'],['workbench.page.review_reviewed',{date:'12-28'},'12-28 复核']])assert.equal(w.t(id,slots),shown);
w.I18N.set('en');assert.equal(w.t('workbench.board.monthly_of',{name:'S&P 500'}),'S&P 500 at month ends');
// A sentence whose slot holds a fragment stays a fragment: its tags compose, its own words are escaped.
for(const locale of ['en','zh-CN']) {
  w.I18N.set(locale);
  const said=w.t('mapping {m}',{m:w.html`<b class="num">100%</b>`}),markup=String(said);
  assert.ok(typeof said==='object'&&markup.includes('<b class="num">100%</b>')&&!markup.includes('&lt;b'),`a slotted fragment composes (${locale}): ${markup}`);
}
w.I18N.set('en');assert.equal(String(w.t('{a} < {b}',{a:w.html`<i>x</i>`,b:'y'})),'<i>x</i> &lt; y','the sentence around a fragment is escaped');
// A refusal that came with no detail reads its catalog words beside its code (Evidence once read the bare code).
for(const code of groups['catalog-worded refusals'])for(const locale of ['en','zh-CN']) {
  w.I18N.set(locale);
  const words = w.MESSAGE_WORDS[code][locale], notice = String(w.notRead('Not read', {message: code}));
  const escape = (text) => text.replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const slots = /\{[a-z][a-z\d_]*(?::[^{}]+)?\}/gi;
  if (words.match(slots)) {
    assert.ok(notice.includes(escape(w.t('workbench.page.read_failed_why'))), code + ' omits incomplete catalog copy');
    assert.doesNotMatch(notice, slots);
  } else {
    assert.ok(notice.includes(escape(words)), `${code} reads its ${locale} words`);
  }
}
// A declaration without its word fails the same census, rather than quietly escaping it.
for(const code of groups['Task incident codes']) {
  const saved=w.CODE_WORDS[code];delete w.CODE_WORDS[code];
  assert.equal(w.declaredCodeWord(code),'','missing incident word is not humanized: '+code);
  w.CODE_WORDS[code]=saved;
}
for(const lang of ['en','zh']) {
  w.I18N.set(lang);
  for(const [owner,codes] of Object.entries(groups))for(const code of codes) {
    const word=owner==='Task stages' ? w.t(w.stageOf(code).word) : ['TaskLifecycle','WorkItemLifecycle'].includes(owner) ? w.t(w.stateOf(code).word) : owner==='actor kinds' ? w.actorWords(code) : w.codeWords(code);
    assert.notEqual(word,w.t('Word not declared'),code);
    assert.notEqual(word,w.t('Unidentified'),code);
    assert.ok(word,code);
  }
  for(const code of ['NEW_OWNER_STATE','owner.new_relation','NewOwnerState','u01_prepare_features','u0000_analyze_evidence','u01_UNKNOWN']) {
    assert.equal(w.codeWords(code),w.t('Word not declared'),'unknown is not humanized: '+code);
    assert.equal(w.t(w.stateOf(code).word),w.t('Word not declared'));
  }
  for(const stage of groups['coverage stages']) {
    assert.equal(w.codeWords('u01_'+stage),w.codeWords(stage));
    assert.equal(w.codeWords('u123_'+stage),w.codeWords(stage));
    assert.equal(w.t(w.stageOf('u01_'+stage).word),w.codeWords(stage));
  }
  const reference={reference_id:'synthetic',label:'Owner reference',stage:'PORTFOLIO',request:{operation:'REPORT'}};
  for(const state of groups['Goal reference states'])for(const intent_relation of groups['GoalReference.intent_relation']) {
    const row=String(w.evidenceRow('reference',{state,reference:{...reference,intent_relation}}));
    assert.ok(row.includes(w.codeWords(state))&&row.includes(w.codeWords(intent_relation)),state+'/'+intent_relation);
  }
  const unavailable=String(w.evidenceRow('reference',{state:'UNAVAILABLE',failure_code:'owner.reference_not_read',reference}));
  assert.ok(unavailable.includes(w.codeWords('UNAVAILABLE')),'failure facts do not replace the reference state');
  assert.ok(unavailable.includes('owner.reference_not_read'),'the exact failure remains a fact');
  assert.deepEqual(Array.from(w.I18N.untranslated()),[],'every declared code word has a zh key');
}
// Every word table participates, even a branch this particular owner matrix does not render.
w.I18N.set('zh');
for(const key of ['Not an estimate','Close estimate; its entry open has passed','The PM gave no verdict.','Not addressed.','Bound historical input'])
  assert.notEqual(w.t(key),key,key);
for(const [word,variants] of [['Case',['case']],['Human review required',['human review required']],['gaps',['gap','gap(s)']]]) {
  assert.notEqual(w.t(word),word,'the canonical noun has a Chinese key: '+word);
  for(const variant of variants)assert.equal(w.t(variant),w.t(word),'one declared noun translation: '+variant);
  w.I18N.set('en');for(const variant of variants)assert.equal(w.t(variant),variant,'English spelling stays owned');w.I18N.set('zh');
}
for(const word of [...Object.values(w.CODE_WORDS),...Object.values(w.STATES).map(s=>s.word),...Object.values(w.STAGES).map(s=>s.word),...Object.values(w.ACTORS)])w.t(word);
assert.deepEqual(Array.from(w.I18N.untranslated()),[],'all word declarations are keyed');
const {babelParse,traverse}=require('../../third_party/playwright/node_modules/playwright/lib/transform/babelBundle.js');
for(const file of fs.readdirSync(appDir).filter(f=>f.endsWith('.js'))) {
  const filename=path.join(appDir,file),ast=babelParse(fs.readFileSync(filename,'utf8'),filename,false);
  traverse(ast,{CallExpression(p){assert.notEqual(p.node.callee.name,'wordsOf','retired humanization caller in '+file);}});
}
(async()=>{
  // Both current and resolved incidents pass through the actual Task list and shared builders.
  const codes=groups['Task incident codes'],future='task_runtime.future_reason';
  const incidents=codes.flatMap(code=>['OPEN','RESOLVED'].map(state=>({
    key:code+':'+state,task_id:'synthetic-task',code,state,attempts:[],
    incident:{incident_code:code,detected_at:'2026-10-05T12:00:00Z',user_safe_detail:details[code]}
  })));
  incidents.push({key:'future',task_id:'synthetic-task',state:'RESOLVED',attempts:[],incident:{incident_code:future}});
  let reads=0;
  const c={...library(appDir),...w,console,app:{page:'tasks'},clearTimeout,setTimeout,
    Data:{readShared:async url=>{reads++;if(url==='/api/tasks')return {tasks:[]};
      if(url==='/api/tasks/guardian')return {tasks:[]};if(url==='/api/tasks/incidents')return {incidents};
      throw Error('unexpected owner read '+url);},setTasks(){},tasks:()=>[],runsOf:()=>[],taskRefusals:()=>[],unrecoverableTasks:()=>[]},
    LiveActivity:{refresh(){}},Window:{renderSide(){},inspectorMode:()=>''},$:()=>null,patchMain(){},stateMoving:()=>false,
    objectHead:library.stubs.empty,btnAttrs:()=>'',icon:()=>'',groupHead:()=>'',pager:()=>'',tile:()=>'',
    emptyState:()=>'',link:()=>'',when:x=>x,pageOf:rows=>({shown:rows,page:0,pages:1})};
  library.context(c);
  vm.runInContext(fs.readFileSync(path.join(appDir,'live-tasks.js'),'utf8')+';globalThis.tasks=LiveTasks;',c);
  await c.tasks.refresh();const initialReads=reads;
  for(const lang of ['en','zh','en']) {
    w.I18N.set(lang);const page=String(c.tasks.page());
    for(const code of codes)for(const state of ['OPEN','RESOLVED']) {
      const key='incident:'+code+':'+state,start=page.indexOf(`data-key="${key}"`);
      assert.ok(start>=0,'actual incident row '+key);
      const next=page.indexOf('data-key="',start+10),row=page.slice(start,next<0?undefined:next);
      assert.ok(row.includes(`data-tip="${code}"`),'exact owner code '+code);
      assert.ok(row.includes(w.codeWords(code)),'declared incident label '+code);
      assert.ok(row.includes(String(w.html`${w.t(details[code])}`)),'owner explanation follows locale '+code);
      assert.ok(row.includes(w.t(state==='OPEN'?'Open':'Resolved')),'incident state '+state);
      assert.ok(row.includes('data-action="task"')&&row.includes('data-value="synthetic-task"'),'exact Task opener');
      if(lang==='zh')assert.notEqual(w.t(details[code]),details[code],'owner explanation has a Chinese key');
    }
    assert.ok(page.includes(`data-tip="${future}"`),'future incident retains its exact owner code');
    assert.ok(page.includes(w.t('Word not declared')),'future incident has no guessed label');
    const uri='semantic://synthetic/owner_future_kind/'+'a'.repeat(64),receipt=String(w.refCell(uri));
    assert.ok(receipt.includes(w.t('Word not declared')),'future receipt has no guessed label');
    assert.ok(receipt.includes(`data-tip="${uri}"`)&&receipt.includes(`data-value="${uri}"`),'future receipt keeps exact tip and copy');
    assert.equal(reads,initialReads,'locale change uses the admitted records without another read');
    assert.deepEqual(Array.from(w.I18N.untranslated()),[],'actual incident words are bilingual');
  }
  finish();
})().catch(e=>{console.error(e);process.exitCode=1;});

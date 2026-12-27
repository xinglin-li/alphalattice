// The team: who does the research, each a row with its mark, one sentence and the works it took part in; and one opened, with its
// versions, the text of one or what went and came between two, and the works under each. The page's own scripts run over a small
// team; layout, colour and the clipboard are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass,decode}=require('./workbench_route_context.cjs');
const {words,rowsOf}=require('./workbench_day.cjs');
const {missing,countIn}=require('./page_lists.cjs');

const member=(key,more={})=>({id:'id-'+key,family:'agent',key,name:key,says:'',source:'ours',stands:true,version:1,changed_at:'2026-12-24T15:00:00+00:00',works:0,known:true,apps:['Claude Code'],...more});
const LEAD=member('AGENTS.md',{works:6}),REVIEWER=member('alphalattice_cro',{works:2,source:'changed',version:3,apps:['Claude Code','Codex','DeepSeek Harness','Cursor']}),FACTOR=member('alphalattice_factor');
const OWN=member('desk/semis',{name:'semis',says:'Follows <b>chips</b>.',source:'own',known:false,works:3}),GONE=member('constructor',{name:'macro',says:'Follows rates.',source:'own',known:false,stands:false,works:1});
const SKILL=member('alphalattice-research',{family:'skill',works:6});
const ALL=[GONE,FACTOR,OWN,SKILL,REVIEWER,LEAD];
const TOLD=Array.from({length:12},(_,i)=>`Line ${i}.\n`).join('');
const HEADS=[{app:'Claude Code',model:'haiku',effort:'medium',tools:'Read, Write, Bash(alphalattice bundle submit:*), Bash(alphalattice session bind:*)'},{app:'Codex',model:'gpt-6',effort:'high'}];
const change=(number)=>number===1?null:{added:2,removed:1,facts:[],apps:false},side=(number,more={})=>({number,heads:HEADS,text:TOLD+'Challenge the whole book.',lost:null,...more});
const OPENED={...REVIEWER,status:'TEAM_MEMBER',versions:[3,2,1].map(number=>({number,at:`2026-12-2${number}T15:00:00+00:00`,works:number===3?0:1})),
  texts:[{key:'0a1b.claude-code',apps:['Claude Code','Codex'],name:'',addition:false},{key:'9f8e.',apps:[],name:'',addition:true}],text:'0a1b.claude-code',heads:HEADS,change:change(3),shown:side(3)};
const PASSAGES=[{same:TOLD},{old:'Challenge the book.',words:[['same','Challenge the '],['gone','<i>old</i> '],['new','whole '],['same','book.']]}];
const WORK={id:'work-1',source:'goal',kind:'research',title:'Momentum',state:'finished',word:'passed',tries:13,passed:2,lead:0.0828,moved_at:'2026-12-23T15:00:00+00:00',finished_at:'2026-12-23T15:00:00+00:00',versions:[1]};

/* The Host over this team: what it was asked, and one member as its version, the one beside it and its part are asked for. */
function reader({hash='#page=members',lang='en',one=OPENED,members=ALL,fail=false,works=[WORK]}={}) {
  const reads=[],answer=asked=>{const now=Number(asked.get('version')||one.version),beside=asked.get('against'),against=beside==='before'?(now>1?now-1:now+1):Number(beside||0),text=asked.get('text')||one.text;
    return {...one,text,change:change(now),shown:{...one.shown,number:now,...(text==='9f8e.'?{heads:[]}:{})},...(against?{against:side(against,{heads:[{...HEADS[0],effort:'low'},HEADS[1]]}),described:[{same:'Reviews.'}],passages:PASSAGES}:{})};};
  const c=makeContext({hash,lang,body:async url=>{reads.push(decodeURIComponent(url));if(!url.startsWith('/api/workbench/'))return {};if(fail)throw Error('fixture.unreadable: Not read.');
    const asked=new URLSearchParams(url.split('?')[1]||'');
    if(url.startsWith('/api/workbench/record?')){const from=Number(asked.get('cursor')||0);return {status:'RECORD',total:works.length,counts:{},next:from+50<works.length?String(from+50):null,entries:works.slice(from,from+50)};}
    return url.startsWith('/api/workbench/team')?asked.get('member')?answer(asked):{status:'TEAM',members}:{};}}),p=c.probe,copied=[];
  p.readRoute();vm.runInContext(`I18N.set('${lang==='zh'?'zh-CN':'en'}')`,c);c.copied=copied;vm.runInContext('copyText=(text)=>{copied.push(text);}',c);
  const page=()=>String(p.LiveViews.page()),open=async()=>{for(let i=0;i<4;i++){page();await settle();}return page();};
  return {c,p,reads,copied,open,at:()=>Object.fromEntries(q(c)),press:async(action,on='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);return open();}};
}
const opened=(more='',given={})=>reader({hash:'#page=members&card=id-alphalattice_cro'+more,...given});
const rows=markup=>markup.split('<li>').slice(1).map(row=>row.split('</li>')[0]).map(row=>[...row.matchAll(/<b>([^]*?)<\/b>|<small[^>]*>([^]*?)<\/small>|class="shelf-end num">([^<]*)/g)].map(found=>decode(words(found.slice(1).join('')))));
const facts=markup=>[...markup.matchAll(/<div class="kv"><dt>([^]*?)<\/dt><dd[^>]*>([^]*?)<\/dd>/g)].map(([,name,value])=>[words(name),decode(words(value))]);
const tabs=markup=>[...markup.matchAll(/role="tab"[^>]*aria-selected="([^"]*)"[^>]*>([^]*?)<\/button>/g)].map(([,on,face])=>[words(face),on==='true']);
const listed=markup=>[...markup.split('class="team-versions"')[1].split('</nav>')[0].matchAll(/<li class="team-version([^"]*)">([^]*?)<\/li>/g)].map(([,state,row])=>[words(row).replace(/\s*\d{4}-\d\d-\d\d \d\d:\d\d/,''),state.trim()]);
const menu=markup=>[...markup.matchAll(/data-action="member-ask" data-value="([^"]*)"/g)].map(([,what])=>what);

run('workbench_members',async()=>{
  await check('each member is a row: its name with what is out of the ordinary, one sentence, and its works where its part is known; the one that is gone stands last',async()=>{
    const r=reader(),markup=await r.open();
    assert.deepEqual(rows(markup),[['Research lead','Plans each study, assigns the members and writes the conclusion','6 studies'],['Portfolio reviewer Modified','Reviews the whole portfolio against the risks in filings','2 studies'],
      ['Factor researcher','Assesses factor tests and which factors to keep','0 studies'],['semis Custom','Follows <b>chips</b>.'],['macro Custom Removed','Follows rates.']]);
    assert.ok(markup.includes('&lt;b&gt;chips&lt;/b&gt;'),'what its author wrote is text');assert.deepEqual(tabs(markup),[['Members 5',true],['Skills 1',false]]);
    assert.deepEqual(markupNodes(markup).filter(n=>hasClass(n,'shelf-row')).map(n=>new URLSearchParams(n.attrs.href.slice(1)).get('card')).slice(0,2),['id-AGENTS.md','id-alphalattice_cro']);
    assert.deepEqual(missing('members',countIn(markupNodes(markup))),[]);
    assert.deepEqual(rows(await r.press('member-kind','skill')),[['Research','How factor, model, portfolio and filings research is carried out','6 studies']]);
    assert.equal(r.reads.filter(url=>url.startsWith('/api/workbench/team')).length,1,'the whole team is read once a visit');
  });
  await check('its words are those of a Chinese page',async()=>{
    const markup=await reader({lang:'zh'}).open();assert.deepEqual(rows(markup)[1],['\u7ec4\u5408\u590d\u6838 \u5df2\u4fee\u6539','\u4f9d\u636e\u516c\u544a\u98ce\u9669\u590d\u6838\u6574\u4e2a\u7ec4\u5408','2 \u9879\u7814\u7a76']);
    assert.deepEqual(tabs(markup),[['\u6210\u5458 5',true],['\u6280\u80fd 1',false]]);
  });
  await check('with no member yet, and with a read that failed, the page says so',async()=>{
    assert.match(words(await reader({members:[]}).open()),/No members recorded yet; they appear when a study starts/);
    assert.match(words(await reader({fail:true}).open()),/The team could not be read.*Try again/);assert.match(words(await opened('',{fail:true}).open()),/The team could not be read.*Try again/);
  });
  await check('one opened says whose it is, its model and its apps at its head, and over its text what the version is and did',async()=>{
    const r=opened(),markup=await r.open(),head=words(markup.split('class="page-column')[0]);
    assert.match(head,/Portfolio reviewer Source Modified Model Haiku \(Claude Code\), gpt-6 \(Codex\) Apps 4 apps/);
    assert.deepEqual(tabs(markup),[['Content',true],['Compare versions',false],['Studies 2',false]]);
    assert.deepEqual(facts(markup).map(([name,value])=>name==='Updated'?[name]:[name,value]),[['Role','Reviews the whole portfolio against the risks in filings'],['Updated'],['Changes','2 lines added, 1 line removed'],['Studies','None yet'],['Assessment','Not assessed'],
      ['Reasoning effort','medium (Claude Code), high (Codex)'],['Tools','read files, write files, run 2 named commands']]);
    assert.deepEqual(listed(markup),[['Version 3 Current','is-now'],['Version 2 1 study',''],['Version 1 1 study','']]);
    assert.ok(markup.includes('Challenge the whole book.'));assert.ok(!/<(input|textarea)/.test(markup.split('class="team-one"')[1]),'the page changes nothing');
    assert.ok(!/claude\/agents|blake3|\.md\b/.test(words(markup)),'no path and no digest');
  });
  await check('an older version is chosen from the list; an earlier text is asked back with its own words, and a change with a sentence',async()=>{
    const r=opened();await r.open();assert.deepEqual(menu(await r.open()),['change']);const markup=await r.press('member-version','2');
    assert.equal(r.at().version,'2');assert.deepEqual(listed(markup).map(([,state])=>state),['','is-now','']);assert.deepEqual(menu(markup),['change','restore']);
    await r.press('member-ask','change');await r.press('member-ask','restore');
    assert.deepEqual(r.copied,['Please change the instructions of the AlphaLattice team member "Portfolio reviewer" as follows: ','Please restore the instructions of the AlphaLattice team member "Portfolio reviewer" to version 2, which read:\n\n'+TOLD+'Challenge the whole book.']);
  });
  await check('two versions stand beside one another, the newest and the one before it until others are chosen: what went is struck, what came is marked, and what is the same is folded but for the lines beside a change',async()=>{
    const r=opened('&part=compare'),markup=await r.open();
    assert.deepEqual(r.reads.filter(url=>url.includes('team?')),['/api/workbench/team?member=id-alphalattice_cro&against=before'],'the two are one read');assert.deepEqual(listed(markup).map(([,state])=>state),['is-now','is-against','']);
    assert.equal(words(markup.split('class="team-head"')[1].split('</h2>')[0]).replace(/^>\s*/,''),'Version 2 and version 3');
    assert.match(words(markup.split('class="team-head"')[1].split('</header>')[0]),/2 lines added, 1 line removed/);assert.ok(!facts(markup).some(([name])=>name==='Changes'),'what moved between the two stands once');
    assert.deepEqual([...markup.matchAll(/<(del|ins) class="(\w+)">([^]*?)<\/\1>/g)].map(([,tag,tone,said])=>[tag,tone,decode(said)]),[['del','loss','<i>old</i> '],['ins','gain','whole ']]);
    assert.match(markup,/class="team-same"><summary>[^]*?9 unchanged lines/);assert.ok(markup.indexOf('Line 0.')>markup.indexOf('9 unchanged lines')&&markup.lastIndexOf('Line 11.')>markup.indexOf('</details>'));
    assert.deepEqual(facts(markup).filter(([name])=>name==='Reasoning effort').map(([,value])=>value),['low (Claude Code), high (Codex)','medium (Claude Code), high (Codex)'],'of the lines at its head those that differ');assert.ok(!facts(markup).some(([name])=>name==='Tools'));
    assert.ok(!words(markup).includes('Description'),'nor its description, which is the same');
  });
  await check('either side is chosen by its half; the same version never stands on both',async()=>{
    const r=opened('&part=compare'),stand=async()=>listed(await r.open()).map(([,state])=>state);await r.open();await r.press('member-against','1');assert.deepEqual([r.at().against,r.at().version],['1',undefined]);
    await r.press('member-version','2');assert.deepEqual([r.at().against,r.at().version],['1','2']);
    await r.press('member-version','1');assert.deepEqual([r.at().against,r.at().version],['2','1']);assert.deepEqual(await stand(),['','is-against','is-now'],'the two change places');
    await r.press('member-against','1');assert.deepEqual(await stand(),['','is-now','is-against']);
    const newest=opened('&part=compare');await newest.open();assert.deepEqual(listed(await newest.press('member-against','3')).map(([,state])=>state),['is-against','is-now',''],'so does the newest, which no address names');
  });
  await check('what is told the same in both is said to be, once',async()=>{
    const r=opened('&part=compare');const same=[{same:'Challenge the whole book.'}];PASSAGES.splice(0,2,...same);
    try{const markup=await r.open();assert.match(words(markup),/This part is the same in both versions/);assert.ok(!markup.includes('team-pair'));}finally{PASSAGES.splice(0,1,{same:TOLD},{old:'a',words:[['gone','a'],['new','b']]});}
  });
  await check('its works are those of every version until one is chosen, each with the version it ran under and opened from there',async()=>{
    const r=opened('&part=works'),markup=await r.open();assert.deepEqual(listed(markup)[0],['All versions 2 studies','is-now']);
    assert.deepEqual(rowsOf(markup,'record-under').map(row=>row.slice(0,3)),[['Momentum','Passed 13 tests, 2 passed, best annual excess +8.3%','Version 1']]);assert.ok(r.reads.some(url=>url.endsWith('/api/workbench/record?member=id-alphalattice_cro')));
    assert.deepEqual(rowsOf(await r.press('member-version','1'),'record-under').map(row=>row.length),[3],'of one version its number stands over the list');assert.ok(r.reads.some(url=>url.endsWith('member=id-alphalattice_cro&version=1')));
    assert.match(words(await opened('&part=works',{works:[]}).open()),/None yet/);
    assert.equal(rowsOf(await opened('&part=works',{works:[{...WORK,versions:[1,2]}]}).open(),'record-under')[0][2],'Version 1, Version 2','one that was read for twice');
    const unsure=await opened('&part=works',{works:[{...WORK,versions:[]}]}).open();assert.equal(rowsOf(unsure,'record-under')[0][2],'\u2013');assert.match(unsure,/its version is not certain/);
  });
  await check('its works are turned page by page, and another version starts on its first page',async()=>{
    const works=Array.from({length:120},(_,i)=>({...WORK,id:'work-'+i,title:'Study '+i})),r=opened('&part=works',{works}),names=markup=>rowsOf(markup,'record-under').map(row=>row[0]),asked=()=>r.reads.filter(url=>url.includes('/record?member')).map(url=>new URLSearchParams(url.split('?')[1]).get('cursor'));
    assert.deepEqual([names(await r.open()).length,asked()],[50,[null]],'a page at a time');
    const last=await r.press('table-page','record-under:2');assert.deepEqual([names(last)[0],names(last).at(-1),names(last).length],['Study 100','Study 119',20]);assert.deepEqual(asked(),[null,'50','100']);
    assert.match(words(last.split('class="table-foot"')[1]),/20 of 120/);await r.press('member-version','1');
    assert.equal(names(await r.press('table-page','record-under:1'))[0],'Study 50');assert.equal(names(await r.press('member-version','all'))[0],'Study 0','one that was read before too');
  });
  await check('of the texts read the page keeps those it shows: one gone back to is asked for again',async()=>{
    const r=opened(),asked=()=>r.reads.filter(url=>url.includes('team?')).length;await r.open();await r.open();assert.equal(asked(),1,'a repaint asks for nothing');
    await r.press('member-version','2');await r.press('member-version','3');await r.press('member-version','2');assert.equal(asked(),4);
  });
  await check('of a member whose part is not recorded the works are named as those of its time, never as its own',async()=>{
    const one={...OPENED,...OWN,versions:[{number:1,at:'2026-12-24T15:00:00+00:00',works:3}],change:null,shown:side(1)},r=reader({hash:'#page=members&card=id-desk/semis',one}),markup=await r.open();
    assert.deepEqual(tabs(markup),[['Content',true],['Studies in that period 3',false]],'one version has none to be held against');assert.deepEqual(facts(markup).slice(2,4),[['Changes','First version'],['Studies in that period','3 studies']]);
    assert.match(words(await r.press('member-view','works')),/Its part in a study is not recorded/);
  });
  await check('a text that was not kept says why, and what the person added is chosen beside the member\u2019s own',async()=>{
    const r=opened();await r.open();const markup=await r.press('member-part','9f8e.');assert.match(words(markup.split('class="page-column')[0]),/Model Haiku/,'its model stays at its head');assert.equal(r.at().text,'9f8e.');assert.ok(r.reads.at(-1).endsWith('text=9f8e.'));assert.match(markup,/id="memberPart/);assert.match(words(markup),/Your addition/);
    for(const [lost,said] of [['credential','holds a credential'],['bounds','too large'],['link','a link to another place'],['irregular','not an ordinary file'],['gone','no longer on this computer'],['binary','not text'],['absent','does not have this part']])
      assert.match(words(await opened('',{one:{...OPENED,shown:side(3,{text:null,lost})}}).open()),new RegExp(said));
    assert.deepEqual(menu(await opened('&version=2',{one:{...OPENED,shown:side(2,{text:null,lost:'gone'})}}).open()),['change'],'a text that is gone is not asked back');
  });
});

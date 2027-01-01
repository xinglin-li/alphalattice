// Production routes and owner readers; each scenario has an isolated VM.
const {assert,fs,path,vm,library,appDir,source,fixedScript,files,counts,H,ID,clone,makeContext,check,q,resetHistory,nonempty,settle,decode,markupNodes,ancestors,hasClass,assertLocators,localizedContext,offered,followAnchor,press,connect,goalBody,studyBody,portfolioBody,reviewBody,lifecycleContext,lifetimeGate,readCancelled,reviewReadContext,reviewReadEntered,reviewReadCompleted,loadedReport,run} = require('./workbench_route_context.cjs');
run('workbench_side_dock', async () => {
  // Hiding the visual brand never hides the application menu's identity.
  for(const lang of ['en','zh']) await check('Named product menu/'+lang,()=>{
    const c=localizedContext(lang), side={innerHTML:'',querySelector(){return null;},querySelectorAll(){return [];}};
    const select=c.document.querySelector;c.document.querySelector=selector=>selector==='#side'?side:select(selector);
    c.probe.Window.renderSide();
    const buttons=markupNodes(side.innerHTML).filter(x=>x.attrs['data-action']==='product-menu');
    assert.equal(buttons.length,1);assert.equal(buttons[0].attrs['aria-label'],'AlphaLattice');
    assert.equal(buttons[0].attrs['aria-haspopup'],'menu');
    counts.named_product_menus=(counts.named_product_menus||0)+1;
  });
  const said=(markup,entry)=>markup.slice(markup.indexOf('>',markup.indexOf(`data-entry="${entry}"`))+1).split('</a>')[0].replace(/<[^>]*>/g,' ').replace(/\s+/g,' ').trim();
  const drawn=(c)=>{const side={innerHTML:'',querySelector(){return null;},querySelectorAll(){return [];}},select=c.document.querySelector;
    c.document.querySelector=selector=>selector==='#side'?side:select(selector);c.probe.Window.renderSide();
    return {markup:side.innerHTML,rows:markupNodes(side.innerHTML).filter(n=>n.attrs['data-entry']).map(n=>({at:n.attrs['data-entry'],said:said(side.innerHTML,n.attrs['data-entry']),lit:n.attrs['aria-current'],page:new URLSearchParams(n.attrs.href.split('#')[1]).get('page')}))};};
  // Fifteen entries, every one always there: the day first, then research, the portfolio and the agent under their names, Plugins, Data and Settings at the foot. No count, nothing that unfolds, and none for the report.
  for(const [lang,words,titles] of [['en',['Overview','Backtests','Factor tests','Models','Strategies','Holdings','Rebalance','Risks','Research log','Evaluation','Experience','Team','Plugins','Data','Settings'],['Research','Portfolio','Agent']],['zh',['\u603b\u89c8','\u56de\u6d4b','\u56e0\u5b50\u68c0\u9a8c','\u6a21\u578b','\u7b56\u7565','\u6301\u4ed3','\u8c03\u4ed3','\u98ce\u9669\u63d0\u793a','\u7814\u7a76\u8bb0\u5f55','\u8bc4\u4f30','\u7ecf\u9a8c','\u56e2\u961f','\u63d2\u4ef6','\u6570\u636e','\u8bbe\u7f6e'],['\u7814\u7a76','\u7ec4\u5408','\u667a\u80fd\u4f53']]]) await check('Fifteen entries under three names/'+lang,()=>{
    const c=localizedContext(lang),drew=drawn(c),{markup}=drew,served=vm.runInContext('TOOL_PAGES',c);
    // A service's own row stands after the row it names; the fifteen stay as they are without it.
    for(const {id,after} of served)assert.ok(drew.rows.findIndex(r=>r.at===id)>drew.rows.findIndex(r=>r.at===after)&&drew.rows.some(r=>r.at===after),id+' stands after '+after);
    const ours=at=>!served.some(x=>x.id===at),rows=drew.rows.filter(r=>ours(r.at));
    assert.deepEqual(rows.map(r=>r.at),['overview','portfolio-studies','factor','alpha','strategies','portfolio','changes','evidence','requests','evaluation','experience','members','plugins','data','settings']);
    assert.deepEqual(rows.map(r=>r.said),words,'each its whole name, with no count');
    assert.deepEqual([...markup.matchAll(/<h2 class="side-title">([^<]*)<\/h2>/g)].map(m=>m[1]),titles);
    assert.deepEqual(markup.split('<h2 class="side-title">').map(part=>[...part.matchAll(/data-entry="([^"]*)"/g)].filter(m=>ours(m[1])).length),[1,3,4,7],'four of the agent, and the foot after them');
    assert.deepEqual(rows.filter(r=>r.lit).map(r=>[r.at,r.lit]),[['overview','page']],'the page in view is lit');
    counts.places=(counts.places||0)+1;
  });
  // Every page keeps its address and stands under one of the fifteen.
  await check('Every page stands under one entry, a report among what was done',()=>{
    const at={},lit=(page,extra='')=>{const c=localizedContext('en');c.setRoute('#page='+page+extra);c.probe.app.page=page;return drawn(c).rows.filter(r=>r.lit);};
    for(const page of Object.keys(makeContext({hash:'#page=overview'}).probe.ROUTES)){const one=lit(page);assert.equal(one.length,1,page+' lights '+JSON.stringify(one));(at[one[0].at]??=[]).push(page);}
    assert.deepEqual(at.overview,['overview']);
    for(const [entry,pages] of Object.entries({requests:['requests','goals','tasks','history','report'],evaluation:['evaluation'],experience:['experience'],members:['members'],'portfolio-studies':['lab','compare'],alpha:['alpha'],strategies:['strategies'],portfolio:['portfolio'],evidence:['team-committee','handoff'],data:['issues'],settings:['storage','upgrade']}))
      for(const page of pages) assert.ok(at[entry].includes(page),page+' stands under '+entry);
    assert.equal(lit('portfolio','&list=changes')[0].at,'changes','what the day changed has its own');
    counts.placed_pages=Object.values(at).flat().length;
  });
  // The workspace is named on Settings, by the folder a person chose and never by its id, with the ways to another.
  for(const lang of ['en','zh']) await check('Settings names the workspace by its folder/'+lang,async()=>{
    const c=localizedContext(lang,{realData:true});
    const fetch=c.fetch;c.fetch=async(endpoint,options)=>{const answer=await fetch(endpoint,options);if(!endpoint.startsWith('/api/session'))return answer;
      const value={...JSON.parse(await answer.text()),workspace_id:'research-26bbff76-0e31-4c55',workspace_name:'my-research'};return {...answer,text:async()=>JSON.stringify(value)};};
    await connect(c);
    const page=String(vm.runInContext('Settings',c).page()),row=page.slice(page.indexOf('id="settingsWorkspace"')).split('form-control')[0];
    assert.match(row,/my-research/);assert.doesNotMatch(row,/research-26bbff76/);
    assert.ok(['create','open'].every(way=>page.includes(`data-action="workspace-how" data-value="${way}"`)),'both ways to another workspace');
    counts.workspace_folder_rows=(counts.workspace_folder_rows||0)+1;
  });

});

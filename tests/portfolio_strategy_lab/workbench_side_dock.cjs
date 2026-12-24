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
    return markupNodes(side.innerHTML).filter(n=>n.attrs['data-entry']).map(n=>({at:n.attrs['data-entry'],said:said(side.innerHTML,n.attrs['data-entry']),current:n.attrs['aria-current']==='page',page:new URLSearchParams(n.attrs.href.split('#')[1]).get('page')}));};
  // Four places and Settings: no fifth, no panel of every page, and nothing of the workspace.
  for(const [lang,words] of [['en',['Today','Strategies','Review','Record','Settings']],['zh',['今日','策略','复核','记录','设置']]]) await check('Four places, and Settings/'+lang,()=>{
    const c=localizedContext(lang), rows=drawn(c);
    assert.deepEqual(rows.map(r=>r.at),['today','strategies','review','record','settings']);
    assert.deepEqual(rows.map(r=>r.said.replace(/ \d+$/,'')),words);
    assert.deepEqual(rows.filter(r=>r.at!=='review').map(r=>r.page),['overview','strategies','requests','settings']);
    assert.equal(rows.filter(r=>r.current).length,1,'one place is lit');
    counts.places=(counts.places||0)+1;
  });
  // Every page keeps its address and stands under one of the five.
  await check('Every page stands under one place',()=>{
    const at={};
    for(const page of Object.keys(makeContext({hash:'#page=overview'}).probe.ROUTES)){
      const c=localizedContext('en');c.probe.app.page=page;const lit=drawn(c).filter(r=>r.current).map(r=>r.at);
      assert.equal(lit.length,1,page+' lights '+JSON.stringify(lit));(at[lit[0]]??=[]).push(page);}
    assert.deepEqual(at.today,['overview']);
    for(const [place,pages] of Object.entries({strategies:['strategies','portfolio','lab','performance'],review:['evidence','report','team-committee'],record:['requests','goals','tasks','history'],settings:['data','storage','upgrade']}))
      for(const page of pages) assert.ok(at[place].includes(page),page+' stands under '+place);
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

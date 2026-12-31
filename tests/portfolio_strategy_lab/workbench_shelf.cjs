// The Plugins page: what the product is made of, a row each under its kind; one opened with what to ask of it and what it may
// touch; and a part turned on or off by the Host's own request. The page's own scripts run over a small answer of the Host; layout,
// colour and the clipboard are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass,decode}=require('./workbench_route_context.cjs');
const {words}=require('./workbench_day.cjs');
const {missing,countIn}=require('./page_lists.cjs');

const tool=(id,name,uses,more={})=>({id,name,says:`${name} does it.`,unfit:'It judges nothing.',glyph:'risk',uses,asks:[`What of ${id}?`,'Two?','Three?'],takes:[],reads:['PRICES'],writes:[],reaches:[],...more});
const factor=(id,family,more={})=>({id,name:id,says:'It measures.',glyph:'factor',family,state:'built_in',asks:['One?'],reads:['PRICES'],...more});
const START={operation:'FEATURE_ACTIVATE',feature_factor_id:'calm'};
const KINDS=[
  {kind:'tool',parts:[tool('look','Performance',0,{methods:[{id:'total-return'},{id:'usual-swing',when:'Of a stock.'}]}),tool('foretell','Range forecast',2,{picture:'range',takes:['SHARE','INDEX'],reads:['PRICES','PREDICTIONS'],writes:['PREDICTIONS']}),tool('review','Filing review',5,{reaches:['SEC_EDGAR'],writes:['RESULTS']})]},
  {kind:'strategy',parts:[{id:'book-1',name:'Trend <b>Rebound</b>',says:'It holds 35.',glyph:'strategy',state:'in_use',on:true,judged:'passed',package:'TREND',asks:['How?']},{id:'MINE',name:'Mine',says:'It holds 5.',glyph:'strategy',state:'available',on:false,asks:['Start?']}]},
  {kind:'factor',parts:[factor('vol_21','volatility'),factor('mom_252_21','momentum'),factor('mom_126_21','momentum'),factor('rev_5','reversal'),factor('amihud_21','liquidity'),factor('calm','',{own:true,state:'available',on:false,switch:START}),factor('fixture.window','volume',{capability:true})]},
  {kind:'known',parts:[{id:'trap',name:'Common pitfalls',says:'Errors of a backtest.',glyph:'known',entries:[{title:'Survivorship',claim:'Only those that lived.'},{title:'Look-ahead',claim:'Known too early.'}]}]},
];
const HOW='The last price over the first, with each dividend put back into the share on the day it is paid, less one.';
const METHODS={'total-return':{name:'Total <i>return</i>',gives:'What it came to.',how:HOW,assumes:'Dividends are put back.',needs:'Two sessions.',fails:{when:'A price is missing.',seen:'A gap.',then:'Read the notes.'},ours:null,sources:[{title:'On returns',cited:'A (1999).',address:'https://doi.org/10.1/a'}],parts:[],example:'It goes from 100 to 104.'},
  'usual-swing':{name:'Usual swing',gives:'How it swings.',how:'By days.',assumes:'None.',needs:'Ten.',fails:{when:'W.',seen:'S.',then:'T.'},ours:'The span is ours.',sources:[],parts:['Total return'],example:null}};
const ANSWER={status:'PLUGINS',days:30,kinds:KINDS,methods:METHODS,lost:[]};
const CAPABILITY={capability:'fixture.window',effect_mode:'READ_ONLY',state:'VERIFIED',input_schema:{type:'object',required:['window'],properties:{window:{type:'integer'}}}};

/* The Host over this answer, and what the page posted to it. */
function reader({hash='#page=plugins',lang='en',answer=ANSWER,fail=false,refuses=null,checked=[]}={}) {
  const reads=[],posts=[],c=makeContext({hash,lang,body:async url=>{reads.push(url);if(url.startsWith('/api/plugins'))return {status:'AVAILABLE',capabilities:[CAPABILITY]};if(url==='/api/models'){if(!checked)throw Error('fixture.unreadable: Not read.');return {models:checked};}
    if(!url.startsWith('/api/workbench/plugins'))return {};if(fail)throw Error(typeof fail==='string'?fail:'fixture.unreadable: Not read.');return answer;}}),p=c.probe,dialogs=[],copied=[];
  p.Data.offers=()=>true;p.Data.post=async(path,request)=>{posts.push([path,request]);if(refuses)throw refuses;return {};};
  p.readRoute();vm.runInContext(`I18N.set('${lang==='zh'?'zh-CN':'en'}')`,c);Object.assign(c,{dialogs,copied});
  vm.runInContext('alertDialog=(title,said,foot)=>{dialogs.push([title,String(said),String(foot)]);};copyText=(text)=>{copied.push(text);};LiveActivation.turn=(pkg)=>{dialogs.push(["strategy",pkg]);};',c);
  const page=()=>String(p.LiveViews.page()),open=async()=>{for(let i=0;i<4;i++){page();await settle();}return page();};
  return {c,p,reads,posts,dialogs,copied,open,at:()=>Object.fromEntries(q(c)),press:async(action,on='')=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);return open();},look:async said=>{vm.runInContext('LiveShelf',c).look(said);return open();}};
}
/* Each kind on the page with its count and note, and its rows: name, tags and what stands at the end. */
const kinds=markup=>markup.split('<section class="plugin-kind">').slice(1).map(one=>{const [head,list]=one.split('</header>');
  return [words(head),...list.split('<li>').slice(1).map(row=>[decode(words(row.split('<b>')[1].split('</b><small')[0])),words((/class="shelf-end num">([^]*?)<\/span>/.exec(row)||[])[1]||''),(/role="switch" aria-checked="(\w+)"/.exec(row)||[])[1]].filter(x=>x!==undefined&&x!==''))];});
const part=(markup,name)=>{const at=markup.split('<section class="plugin-part"><h2>').slice(1).find(one=>one.startsWith(name+'</h2>'));return at&&[...at.split('</section>')[0].matchAll(/<li><span>([^]*?)<\/span>(?:<span class="plugin-end">([^]*?)<\/span>)?<\/li>/g)].map(([,said,end])=>[words(said),words(end||'')]);};
const facts=markup=>[...markup.matchAll(/<div class="kv"><dt>([^]*?)<\/dt><dd[^>]*>([^]*?)<\/dd>/g)].map(([,name,value])=>[words(name),words(value)]);

run('workbench_shelf',async()=>{
  await check('every kind stands with its parts: the tools whole and those used most first, of the others a few by family and all of them a press away',async()=>{
    const r=reader(),markup=await r.open();
    assert.deepEqual(kinds(markup),[['Tools 3 \u00b7 by use over the last 30 days',['Filing review Online','5 uses'],['Range forecast','2 uses'],['Performance']],
      ['Strategies 2',['Trend <b>Rebound</b>','Passed','true'],['Mine','Not in use']],
      ['Factors 7 All 7',['calm','false'],['mom_252_21','Built-in'],['mom_126_21','Built-in'],['rev_5','Built-in']],
      ['Knowledge 2',['Common pitfalls','2 entries']]]);
    assert.ok(markup.includes('&lt;b&gt;Rebound&lt;/b&gt;'),'what a person named is text');
    assert.deepEqual(missing('plugins',countIn(markupNodes(markup))),[]);assert.equal(r.reads.filter(x=>x.includes('/workbench/plugins')).length,1);
  });
  await check('before a first call no tool is said to be used, and they stand as they came',async()=>{
    const never={...ANSWER,kinds:[{kind:'tool',parts:KINDS[0].parts.map(x=>({...x,uses:null}))}]};
    assert.deepEqual(kinds(await reader({answer:never}).open()),[['Tools 3',['Performance'],['Range forecast'],['Filing review Online']]]);
  });
  await check('a kind is chosen in the address and shows all of it; a word finds a part by its name, its sentence, a question or an entry',async()=>{
    const r=reader();await r.open();const all=kinds(await r.press('plugin-kind','factor'));assert.equal(r.at().kind,'factor');assert.deepEqual([all.length,all[0].length],[1,8]);
    await r.press('plugin-kind','');assert.deepEqual(kinds(await r.look('what of look')).map(x=>x[1][0]),['Performance']);
    assert.deepEqual(kinds(await r.look('SURVIVOR')).map(x=>x[1][0]),['Common pitfalls']);assert.match(words(await r.look('zzz')),/No plugin matches/);
  });
  await check('what is in use is chosen by its status, and what can be started by the other',async()=>{
    const r=reader();await r.open();assert.deepEqual(kinds(await r.press('plugin-state','on')).flatMap(x=>x.slice(1).map(y=>y[0])),['Trend <b>Rebound</b>']);
    assert.deepEqual(kinds(await r.press('plugin-state','off')).flatMap(x=>x.slice(1).map(y=>y[0])),['Mine','calm']);
  });
  await check('a switch asks first and then sends the Host its own request; let go, it sends nothing',async()=>{
    const r=reader();await r.open();await r.press('plugin-turn','factor:calm');const [title,said,foot]=r.dialogs[0];
    assert.equal(title,'Start using calm?');assert.match(said,/joins the factors/);assert.match(foot,/data-action="close"[^]*data-action="plugin-turned"/);assert.deepEqual(r.posts,[]);
    await r.press('plugin-turned');assert.deepEqual(r.posts.map(([,request])=>request),[START]);assert.equal(r.reads.filter(x=>x.includes('/workbench/plugins')).length,2,'the page is read again');
    await r.press('plugin-turned');assert.equal(r.posts.length,1,'once');
    await r.press('plugin-turn','strategy:book-1');assert.deepEqual([...r.dialogs.at(-1)],['strategy','TREND'],'a strategy by its own confirmation');
    const before=r.dialogs.length;await r.press('plugin-turn','factor:rev_5');assert.equal(r.dialogs.length,before,'nothing the Host does not turn');
  });
  await check('a change the Host refuses is said in its words, and nothing is said to have changed',async()=>{
    const refuses=Object.assign(Error('feature_extension.not_offered'),{body:{failure_code:'feature_extension.not_offered',detail:'Try it first.'}}),r=reader({refuses});
    await r.open();await r.press('plugin-turn','factor:calm');await r.press('plugin-turned');assert.deepEqual([...r.dialogs.at(-1)].slice(0,2),['Not changed','Try it first.']);
  });
  await check('the methods of a tool stand a line each with when they are used, and one opened tells how, when it fails, an example and its paper',async()=>{
    const markup=await reader({hash:'#page=plugins&card=tool:look'}).open(),body=markup.split('<h2>Calculation methods</h2>')[1].split('</section>')[0],[first,second]=body.split('<details>').slice(1);
    assert.deepEqual([first,second].map(x=>decode(words(x.split('</summary>')[0]))),['Total <i>return</i>','Usual swing Of a stock'],'what a record says is text');
    const rows=x=>[...x.matchAll(/<dt>([^]*?)<\/dt><dd>([^]*?)<\/dd>/g)].map(([,name,said])=>[words(name),words(said)]);
    assert.deepEqual(rows(first),[['Calculation',HOW],['Assumption','Dividends are put back.'],['Data needed','Two sessions.'],['Where it fails','A price is missing. Seen by: A gap. Then: Read the notes.'],['Example','It goes from 100 to 104.'],['Source','On returns']]);
    assert.deepEqual(rows(second).slice(3).map(x=>x[0]),['Rests on','Where it fails','Source']);assert.ok(first.includes('href="https://doi.org/10.1/a" target="_blank" rel="noopener noreferrer"'));
    assert.ok(!(await reader({hash:'#page=plugins&card=tool:review'}).open()).includes('Calculation methods'),'a tool that works nothing out');
  });
  await check('a tool opened shows a question and the shape of its answer, what to ask, what it may touch and what it is not for',async()=>{
    const r=reader({hash:'#page=plugins&card=tool:foretell'}),markup=await r.open();
    assert.match(words(markup),/You ask What of foretell\? You get/);assert.match(markup,/<svg class="answer-picture"[^>]*role="img" aria-label="Range forecast does it\."/);
    assert.deepEqual(part(markup,'Example questions').map(x=>x[0]),['What of foretell?','Two?','Three?']);await r.press('copy-text','Two?');assert.deepEqual(r.copied,['Two?']);
    assert.deepEqual(part(markup,'Permissions'),[['Prices and index members','Read only'],['Forecast record','Read and write'],['Network','Not used']]);assert.match(words(markup),/Not for It judges nothing\./);
    assert.deepEqual(facts(markup),[['Category','Tools'],['Asked about','Stocks, indexes'],['Source','Built-in'],['Used','2 uses']]);
    assert.deepEqual(part(await reader({hash:'#page=plugins&card=tool:review'}).open(),'Permissions'),[['Prices and index members','Read only'],['Research results','Write'],['Network','SEC EDGAR']]);
  });
  await check('a factor says how it is worked out, a subject of knowledge its entries, and a strategy how it was judged',async()=>{
    assert.match(words(await reader({hash:'#page=plugins&card=factor:mom_252_21'}).open()),/Formula Sum of daily log returns from 252 to 21 days ago/);
    assert.match(words(await reader({hash:'#page=plugins&card=known:trap'}).open()),/Contents Survivorship Only those that lived\. Look-ahead/);
    assert.deepEqual(facts(await reader({hash:'#page=plugins&card=strategy:book-1'}).open()),[['Category','Strategies'],['Source','Built-in'],['Status','In use'],['Assessment','Passed']]);
  });
  await check('a capability has its run form last, by its key and by the address it had before',async()=>{
    for(const hash of ['#page=plugins&card=factor:fixture.window','#page=plugins&capability=fixture.window']){const r=reader({hash}),markup=await r.open();
      assert.ok(markup.indexOf('data-plugin-param="window"')>markup.indexOf('Permissions'),hash);assert.match(markup,/data-action="plugin-run"/);assert.equal(r.reads.filter(x=>x.startsWith('/api/plugins')).length,1,'its form alone reads the capabilities');}
    const r=reader();await r.open();await r.press('plugin-kind','factor');assert.deepEqual(r.reads.filter(x=>x.startsWith('/api/plugins')),[],'the list reads none');
  });
  await check('a data source with no yes says so and has no switch, a capability reads what is entered, and a strategy is turned only where the Host names it',async()=>{
    const source=(id,state,on)=>({id,name:id,says:'Daily prices.',glyph:'prices',own:true,capability:true,state,on,asks:[],writes:['TABLES'],reaches:['api.example.com']});
    const kinds_=[{kind:'strategy',parts:[{id:'held',name:'Held',says:'It holds 5.',glyph:'strategy',state:'saved',on:false,asks:['Start?']},{id:'ready',name:'Ready',says:'It holds 5.',glyph:'strategy',state:'saved',on:false,package:'READY',asks:['Start?']}]},
      {kind:'factor',parts:[factor('fixture.window','volume',{capability:true,reads:['ENTERED'],writes:[]})]},{kind:'source',parts:[source('new','unanswered',false),source('refused','declined',false),source('mine','in_use',true)]}];
    const answer={...ANSWER,kinds:kinds_};
    assert.deepEqual(kinds(await reader({answer}).open()),[['Strategies 2',['Held','Not in use'],['Ready','false']],['Factors 1',['fixture.window','Built-in']],['Data sources 3',['new','Awaiting your approval'],['refused','Not approved'],['mine','In use']]]);
    assert.deepEqual(part(await reader({answer,hash:'#page=plugins&card=factor:fixture.window'}).open(),'Permissions'),[['Values you enter in its form','Read only'],['Network','Not used']]);
    assert.deepEqual(facts(await reader({answer,lang:'zh',hash:'#page=plugins&card=source:new'}).open()).at(-1),['\u72b6\u6001','\u5f85\u6279\u51c6']);
  });
  await check('a model of the workspace\'s own that cannot be put to use says why, and when it was last tried',async()=>{
    const mine=(id,more={})=>({id,name:id,says:'It ranks.',glyph:'model',own:true,state:'saved',on:false,asks:['One?'],trial:null,...more}),passed=[{check:'route',code:null},{check:'imports',code:null}];
    const answer={...ANSWER,kinds:[{kind:'model',parts:[mine('fails'),mine('untried'),mine('failed',{trial:{at:'2026-12-01T10:00:00Z',passed:false}}),mine('gone'),mine('ready',{switch:START,trial:{at:'2026-12-02T10:00:00Z',passed:true}})]}]};
    const checked=[{model_id:'fails',contract:{findings:[{check:'route',code:null},{check:'imports',code:'model_contract.import_outside_lock:xgboost'}]}},{model_id:'untried',contract:{findings:passed}},{model_id:'failed',contract:{findings:passed}},{model_id:'gone',status:'REFUSED'}];
    const WHY='Why it cannot be used yet',open=async(id,more={})=>{const r=reader({answer,checked,hash:'#page=plugins&card=model:'+id,...more}),markup=await r.open();return [r,markup,words(markup.split(`<h2>${WHY}</h2>`)[1]?.split('</section>')[0]||'')];};
    for(const [id,why] of [['fails','A check failed: packages it uses'],['untried','Every check passed; it has not had a trial run'],['failed','Every check passed; its last trial run failed'],['gone','The model file cannot be read']])assert.equal((await open(id))[2],why);
    const [r,ready]=await open('ready');assert.ok(!ready.includes(WHY));assert.deepEqual(facts(ready).at(-1),['Trial run','Dec 2 \u00b7 Passed']);assert.equal(r.reads.filter(x=>x==='/api/models').length,0,'its checks are read only where they say why');
    assert.deepEqual(facts((await open('failed'))[1]).at(-1),['Trial run','Dec 1 \u00b7 Failed']);assert.match((await open('fails',{checked:null}))[2],/Try again/);
  });
  await check('a part that is gone says so with the way back, a read that failed says why, and what cannot be read is named',async()=>{
    assert.match(words(await reader({hash:'#page=plugins&card=tool:lost'}).open()),/no longer here All plugins/);assert.match(words(await reader({fail:true}).open()),/The plugin list could not be read.*Try again/);
    const incomplete=words(await reader({lang:'zh',fail:'fixture.unreadable: Cannot read {subject}.'}).open());
    assert.match(incomplete,/无法读取插件列表/);
    assert.doesNotMatch(incomplete,/\{subject\}/);
    const lost=words(await reader({answer:{...ANSWER,lost:[{status:'REFUSED',feature_plan_hash:'blake3:'+'b'.repeat(64),detail:'It is damaged.'}]}}).open());assert.match(lost,/Records unavailable \(1\): bbbbbbbb/);
    assert.match(words(await reader({answer:{...ANSWER,lost:[{status:'REFUSED',capability:'factor.mine',failure_code:'plugin_registry.manifest_invalid'}]}}).open()),/Records unavailable \(1\): factor\.mine/,'a plugin by its whole name');
  });
  await check('its words are those of a Chinese page',async()=>{
    const markup=await reader({lang:'zh'}).open();assert.deepEqual(kinds(markup).map(x=>x[0]),['\u5de5\u5177 3 \u00b7 \u6309\u6700\u8fd1 30 \u5929\u7684\u4f7f\u7528\u6b21\u6570\u6392\u5217','\u7b56\u7565 2','\u56e0\u5b50 7 \u5168\u90e8 7 \u4e2a','\u77e5\u8bc6 2']);
  });
});

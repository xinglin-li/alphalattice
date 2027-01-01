// How a work was done: its steps as a tree, the one that is read beside it, its grades beside the whole, and the ways between them.
// The page's own scripts run over a small work; layout, colour and the wheel are the browser walk's.
const {run,assert,vm,makeContext,check,q,settle,markupNodes,hasClass} = require('./workbench_route_context.cjs');
const {words} = require('./workbench_day.cjs');

const ID='00000000-0000-0000-0000-000000000001',at=s=>new Date(Date.UTC(2026,11,23,19,0,s)).toISOString();
const step=(key,parent,kind,name,from,to,more={})=>({key,parent,kind,name,began:at(from),ended:to===null?null:at(to),seconds:to===null?null:to-from,state:to===null?'running':'done',more:'',refused:[],takes:[],gives:[],...more});
const said=(text,who,more={})=>({text,who,person:false,cut:false,...more});
const FINDING={name:'Occidental',ticker:'OXY',way:'bad',says:'Against',topic:'Debt',text:'It owes.',cut:false};
const STEPS=[
  step(ID,null,'work','The whole',0,300,{takes:[said('Is it so?','You',{person:true})],gives:[said('It is.','The agent')]}),
  step('asked',ID,'person','What you asked',0,0,{gives:[said('Is it so?','You',{person:true})]}),
  step('read',ID,'filing','2 analysts read the filings',10,90,{more:'findings: 1'}),
  step('one','read','agent','Analyst 1',10,40,{more:'findings: 1',takes:[{facts:[{label:'Read',value:'Occidental'}]}],gives:[{findings:[FINDING]}]}),
  step('two','read','agent','Analyst 2',10,90,{more:'nothing found',gives:[said('Long wor\u2026',null,{cut:true})]}),
  step('meet',ID,'review','The committee',100,200,{refused:[{call:'a-refused-call',code:'fixture.refused'}],gives:[{attempts:[{at:at(100),ok:false,said:'Not in the form.'},{at:at(104),ok:true,said:'The form was corrected.'}]}]}),
  step('m1','meet','agent','Risk officer \u00b7 a challenge',100,150,{gives:[said('No.','Risk officer',{rests_on:['A fact.']})]}),
  step('m2','m1','review','Portfolio manager \u00b7 adopted',150,200,{takes:[said('No.','Risk officer',{rests_on:['A fact.']})],gives:[said('Adopted.','Portfolio manager',{rests_on:[]})]}),
];
const PROCESS={status:'PROCESS',id:ID,total:8,more:0,busy:180,steps:STEPS,lost:[{step:'meet',seconds:4,said:'The committee: written wrong, taken on attempt 2'}],next:[{step:'m2',said:'Read what was adopted.'}]};
const ENTRY={id:ID,source:'goal',kind:'research',title:'Calm',asked:'Is it so?',conclusion:'It is.',outcome:'ACHIEVED',state:'finished',word:'none',tries:0,passed:0,update:null,strategy:null,session:null,session_work:null,opened_at:at(0),moved_at:at(300),finished_at:at(300),tries_list:[],rests_on:[],not_done:[],found:[],taught:[],next:[],stopped:null,by:null,process:8};

function reader(answers={},more='') {
  const reads=[],own={'/api/workbench/record?id=':ENTRY,'/api/workbench/process':PROCESS,'/api/experience-research':{tries:[]},...answers};
  const c=makeContext({hash:`#page=requests&card=${ID}&part=steps${more}`,body:async url=>{reads.push(decodeURIComponent(url));const path=Object.keys(own).filter(one=>decodeURIComponent(url).startsWith(one)).sort((a,b)=>b.length-a.length)[0],answer=own[path];if(answer instanceof Error)throw answer;return answer||{};}}),p=c.probe;
  c.setTimeout=fn=>{fn();return 1;};c.clearTimeout=()=>{};p.Data.tasks=()=>[];p.readRoute();
  const page=()=>String(p.LiveViews.page()),open=async()=>{for(let i=0;i<6;i++){page();await settle();}return page();};
  const face=(markup,action,value)=>markupNodes(markup).find(n=>n.attrs['data-action']===action&&(value===undefined||n.attrs['data-value']===value));
  return {c,p,own,reads,open,face,in:name=>vm.runInContext(name,c),press:async(action,on)=>{await (p.PRODUCT_ACTIONS[action]||p.ACTIONS[action])(on);return open();}};
}
const rows=markup=>[...markup.matchAll(/<li class="step-row([^"]*)">([^]*?)<\/li>/g)].map(([,cls,body])=>({chosen:cls.includes('is-chosen'),deep:(body.match(/class="step-line/g)||[]).length,said:words(body)}));
const one=markup=>markup.split('<article class="step-one"')[1].split('</article>')[0],parts=markup=>[...one(markup).matchAll(/<h3>([^]*?)<\/h3>/g)].map(([,name])=>words(name));

run('workbench_steps',async()=>{
  await check('a work of a few steps stands open: each under the one it belongs to, with its time and its one count',async()=>{
    const markup=await reader().open();
    assert.deepEqual(rows(markup).map(x=>[x.deep,x.said]),[[0,'The whole 5 min 0 s'],[1,'What you asked'],[1,'2 analysts read the filings 1 min 20 s findings: 1'],[2,'Analyst 1 30 s findings: 1'],[2,'Analyst 2 1 min 20 s nothing found'],[1,'The committee 1 min 40 s'],[2,'Risk officer \u00b7 a challenge 50 s'],[3,'Portfolio manager \u00b7 adopted 50 s']]);
    assert.deepEqual(rows(markup).map(x=>x.chosen),[true,...Array(7).fill(false)],'the whole is read until another is chosen');
    assert.deepEqual(parts(markup),['Input','Output']);assert.ok(words(markup).includes('Steps 8'),'the tab counts them');
  });
  await check('a work of many steps opens on its first level, and on what holds the one the address names',async()=>{
    const many=[...STEPS,...Array.from({length:20},(_,i)=>step('x'+i,'read','agent','Analyst '+(i+3),20,30))],own={'/api/workbench/process':{...PROCESS,steps:many}};
    assert.equal(rows(await reader(own).open()).length,4);
    const deep=rows(await reader(own,'&step=m2').open());assert.deepEqual(deep.map(x=>x.deep),[0,1,1,1,2,3]);assert.ok(deep.at(-1).chosen);
    const lost=rows(await reader(own,'&step=gone').open());assert.ok(lost[0].chosen,'a step this work has not is the whole');
    assert.equal(rows(await reader({},'&step=a-refused-call').open()).find(x=>x.chosen).said.split(' 1 min')[0],'The committee','a refused call is read at the step that holds it');
  });
  await check('a step that is folded takes the place of the one read inside it',async()=>{
    const r=reader({},'&step=m2'),had=[...rows(await r.open())].length;r.c.document.querySelector=on=>on.startsWith('.step-fold')?{getAttribute:()=>'true'}:null;
    const markup=await r.press('step-fold','meet');assert.equal(q(r.c).get('step'),'meet');assert.equal(rows(markup).length,had-2);assert.ok(rows(markup).at(-1).chosen);
  });
  await check('a reader shows what it was given and each thing it found, and a message what it answers and the facts it names',async()=>{
    const r=reader({},'&step=one'),markup=await r.open(),text=words(one(markup));
    assert.deepEqual(parts(markup),['Input','Output']);assert.ok(text.includes('Read Occidental ')&&text.includes('Occidental OXY Against Debt It owes.'),text);
    const ruled=await r.press('step-open','m2');assert.deepEqual(parts(ruled),['Input','Output']);assert.ok(words(one(ruled)).includes(r.in('t')('workbench.page.steps_rests_on',{n:'1'})+' A fact.'));
    const meeting=await r.press('step-open','meet');assert.deepEqual(parts(meeting),['Output','Sub-steps 1']);assert.ok(/Submission 1: rejected .* Not in the form\. Submission 2: accepted .* The form was corrected\./.test(words(one(meeting))));
    const shut=await r.press('step-shut','came');assert.ok(!words(one(shut)).includes('Submission 1'),'a part is folded');
  });
  await check('a text that was cut is read whole when it is asked for, and not before',async()=>{
    const r=reader({['/api/workbench/process?goal_id='+ID+'&step=two']:{status:'PROCESS_STEP',id:ID,step:{...STEPS[4],gives:[said('Long words in full.',null)]}}},'&step=two');
    await r.open();assert.ok(!r.reads.some(url=>url.includes('step=two')));const markup=await r.press('step-whole','two');
    assert.ok(words(one(markup)).includes('Long words in full.'));assert.ok(!r.face(markup,'step-whole'));
  });
  await check('the details say when it ran, and of the whole how much of it was between its steps',async()=>{
    const r=reader();await r.open();const text=words(one(await r.press('step-side','facts')));
    assert.ok(/Duration 5 min 0 s Status Completed Time in steps 3 min 0 s Time between steps 2 min 0 s/.test(text),text);
    const own=words(one(await r.press('step-open','one'))),code=r.in('t')('workbench.page.steps_code');assert.ok(!own.includes('Time between steps')&&!own.includes(code),own);
    assert.ok(words(one(await r.press('step-open','meet'))).includes(`${code} fixture.refused`),'a refusal is named by its code here alone');
  });
  await check('its grades stand beside the whole alone, and each line leads to its step',async()=>{
    const r=reader(),markup=await r.open(),side=markup.split('class="step-grades"')[1],text=words(side);
    const lost=[r.in('t')('workbench.page.steps_lost_n',{n:'1'}),PROCESS.lost[0].said,'4 s'].join(' ');assert.ok(text.includes(lost),text);assert.ok(text.includes(r.in('t')('workbench.page.steps_next')+' '+PROCESS.next[0].said));
    assert.deepEqual(markupNodes(side).filter(n=>hasClass(n,'step-link')).map(n=>n.attrs['data-value']),['meet','m2']);
    assert.ok(!(await r.press('step-open','one')).includes('class="step-grades"'));
    const day={day:'2026-12-23',counts:{held:5,before:4},net:0.012,verdict:{word:'review_passed'},watched:2,waits:null,unreadable:null},clean=reader({'/api/workbench/record?id=':{...ENTRY,kind:'day',update:'u'},'/api/workbench/history?day=u':{status:'DAYS',days:{u:day}},'/api/workbench/process':{...PROCESS,lost:[],next:[]}}),graded=words((await clean.open()).split('class="step-grades"')[1]);
    assert.ok(/Wasted steps Rule check None Review Independent review 2 on watch Subsequent return Market \+1\.20%/.test(graded),graded);
  });
  await check('by the clock every step has its bar, from when it began and as long as it took',async()=>{
    const r=reader();await r.open();const bars=[...(await r.press('step-timed')).matchAll(/--step-from:([\d.]+)%;--step-part:([\d.]+)%/g)].map(([,from,part])=>[Number(from),Number(part)]);
    assert.deepEqual([bars[0],bars[2],bars[7]],[[0,100],[3.333,26.667],[50,16.667]]);
  });
  await check('one still under way claims no end, and no work without steps has the tab',async()=>{
    const going=reader({'/api/workbench/record?id=':{...ENTRY,state:'running',finished_at:null},'/api/workbench/process':{...PROCESS,steps:[step(ID,null,'work','The whole',0,null),step('go',ID,'study','Studies',5,null),STEPS[1]]}}),markup=await going.open();
    assert.ok(rows(markup)[0].said.endsWith('running'),rows(markup)[0].said);
    assert.equal(words(markup.split('class="step-head">')[1].split('</header>')[0]),'The whole Running','what runs says so once at its head');
    assert.ok(!(await reader({'/api/workbench/record?id=':{...ENTRY,process:null}}).open()).includes('step-row'));
  });
  await check('steps that were not read say so and are asked for again',async()=>{
    const r=reader({'/api/workbench/process':Error('fixture.unreadable: Not read.')});assert.ok(words(await r.open()).includes(r.in('t')('workbench.page.steps_not_read')));
    r.own['/api/workbench/process']=PROCESS;assert.equal(rows(await r.press('researches-again')).length,8);
  });
});

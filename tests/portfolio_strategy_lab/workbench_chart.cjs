// The pictures every page draws with: lines, bars, a path of tries, dots on two axes, and pairs. What stands where
// is read from the markup, and what the pointer reads from the sheet it opens; how they look is the browser walk's.
const {run,assert,fs,path,appDir,makeContext,check,markupNodes,hasClass} = require('./workbench_route_context.cjs');
const {words} = require('./workbench_day.cjs');

const {Chart}=makeContext().probe;
const marked=(markup,cls)=>markupNodes(String(markup)).filter(n=>hasClass(n,cls));
const scale=markup=>[...String(markup).matchAll(/<span class="plot-scale[^>]*>([^]*?)<\/span>/g)].map(([,marks])=>[...marks.matchAll(/>([^<]+)<\/i>/g)].map(([,word])=>word));
const of=(node,name)=>new RegExp('(?:^|;)'+name+':([^;]*)').exec(node.attrs.style)?.[1];
/* The names in a picture, each with the side it stands on in a wide one and in a narrow one. */
const called=markup=>[...String(markup).matchAll(/<small class="plot-called at-([\w-]+)( is-\w+)?"[^>]*>([^<]*)</g)].map(([,side,width='',name])=>[name,side+width]);
// the names as they stand in every picture but the least, which has places of its own where room asks it
const wide=markup=>called(markup).filter(([,at])=>!at.endsWith(' is-low')).map(([name,at])=>[name,at.replace(' is-more','')]);
const ended=markup=>[...String(markup).matchAll(/<small class="plot-ended [^"]*" style="top:(-?[\d.]+)%[^>]*>([^<]*)</g)].map(([,top,name])=>[words(name),Number(top)]);
const days=n=>Array.from({length:n},(_,i)=>new Date(Date.UTC(2026,0,1+i)).toISOString().slice(0,10));
/* What the sheet says at each press of an arrow over a picture that holds the focus. */
function sheet(id){
  const tip={innerHTML:''},plot={dataset:{plot:id},style:{setProperty(){}},toggleAttribute(){},querySelector:()=>tip,closest:selector=>selector==='[data-plot]'?plot:{querySelector:()=>({})}};
  return key=>{assert.ok(Chart.keys({key,target:plot}));return words(tip.innerHTML);};
}
/* What the sheet beside a dot says while the dot has the focus. */
function beside({attrs}){
  const tip={innerHTML:''},box={left:0,top:0,width:100,height:8},picture={dataset:{},style:{setProperty(){}},getBoundingClientRect:()=>box,querySelector:()=>tip,contains:()=>false};
  Chart.focused({target:{closest:()=>({dataset:{action:attrs['data-action'],value:attrs['data-value']},closest:(asked)=>asked==='[data-ui-style]'?null:picture,getBoundingClientRect:()=>box})}});return words(tip.innerHTML);
}
const level=(n,more={})=>Chart.lines('line-'+n,{label:'IC',draws:'level',days:days(n),lines:[{name:'IC',values:days(n).map((_,i)=>[0.1,0.4,0.2,0.2][i%4])}],tell:value=>value.toFixed(1),...more});

run('workbench_chart',async()=>{
  await check('a rebased line gives its last value at the end and explains the base below', async () => {
    const picture = level(3, {ended: 'value', beside: 'First close set to 100.'});
    assert.deepEqual(ended(picture).map(([name]) => name), ['0.2']);
    assert.match(String(picture), /<figcaption>[^]*First close set to 100/);
  });
  await check('a line joins its days straight, for nothing was measured between two of them; up to twenty have a dot each; the picture a page is of stands higher',async()=>{
    const road=markup=>/class="plot-line is-line[^"]*" d="([^"]*)"/.exec(String(markup))[1],dots=markup=>/class="plot-ends[^"]*" d="([^"]*)"/.exec(String(markup))?.[1].match(/M/g).length;
    assert.equal(road(level(3)),'M0.0 225.0L500.0 0.0L1000.0 150.0');assert.deepEqual([dots(level(20)),dots(level(21))],[20,undefined]);
    assert.deepEqual([{},{tall:true}].map(more=>hasClass(marked(level(41,more),'page-picture')[0],'is-tall')),[false,true]);
  });
  await check('one line or two are named where they end, with what they came to, a line of words apart; more stand in one legend, each with its own mark',async()=>{
    const all=['A','B','C'].map((name,i)=>({name,values:[0,0.1+i/1000]})),drawn=n=>Chart.lines('few-'+n,{label:'Few',days:days(2),lines:all.slice(0,n)});
    const names=ended(drawn(2));assert.deepEqual(names.map(([name])=>name),['B +10.1%','A +10.0%']);assert.ok(names[1][1]-names[0][1]>=10-1e-9,'they never cover one another');
    const ends=(name)=>Number(/--plot-ends:(\d+)px/.exec(String(Chart.lines('end',{label:'End',days:days(2),lines:[{name,values:[0,0.095]}]})))[1]);assert.deepEqual([ends('AB'),ends('\u8d85\u989d')],[80,89],'the room beside them is as wide as they are reckoned, with 4 px to spare');
    assert.ok(ends('Top 10, 10% cap per stock') > 172, 'the desktop rail grows with a moderately long label');
    const longName = '\u7b56'.repeat(80);
    const overflow = Chart.lines('authored-name', {label: 'Return', days: days(2), lines: [{name: longName, values: [0, 0.095]}]});
    assert.ok(ends(longName) < 100 && hasClass(marked(overflow, 'page-picture')[0], 'is-legend'));
    assert.deepEqual(ended(overflow), []);
    const caption = /<figcaption>([^]*?)<\/figcaption>/.exec(String(overflow))?.[1];
    assert.equal(words(caption), longName + ' +9.5%');
    const long=String(Chart.lines('long',{label:'Long',days:days(2),lines:['Momentum, low volume','Equal-weight benchmark'].map((name,i)=>({name,values:[0,5+i/1000]}))}));
    assert.deepEqual([...long.matchAll(/<span>([^<]*)<\/span> <b>([^<]*)<\/b><\/small>/g)].map(([,name,figure])=>[name,figure]),[['Equal-weight benchmark','+500.1%'],['Momentum, low volume','+500.0%']],'a name that does not fit beside its figure has a line of its own, the figure under it');
    const [first,second]=ended(long).map(([,top])=>top);assert.ok(first>=5-1e-9&&second-first>=20-1e-9,'two lines of words keep the room of two, and stay in the picture');
    for(const [n,under] of [[2,true],[3,false]])assert.equal(hasClass(marked(drawn(n),'page-picture')[0],'is-under'),under);const legend=marked(drawn(2),'plot-key');assert.deepEqual([legend.every(n=>hasClass(n,'is-ended')),words(String(drawn(2)).split('plot-names')[1].split('</figcaption>')[0].replace(/^[^>]*>/,''))],[true,'B +10.1% A +10.0%'],'a narrow picture, which they would leave no field, has them under it');assert.deepEqual([ended(drawn(3)),marked(drawn(3),'plot-key').map(n=>/is-nth-\d/.exec(n.attrs.class)[0]),words(String(drawn(3)).split('<figcaption>')[1])],[[],['is-nth-1','is-nth-2','is-nth-3'],'A B C']);
  });
  await check('a place of a line has its name clear of the dots, and a day from which something held has its own at its head',async()=>{
    const markup=level(5,{calls:[{at:1,of:0,name:'0.4'}],since:{at:3,name:'01-04 below'},mark:{value:0.2,name:'mean 0.2'}});
    assert.deepEqual(called(markup),[['mean 0.2','over'],['01-04 below','before is-more'],['01-04 below','before-foot is-low'],['0.4','over is-full'],['0.4','left is-mid'],['0.4','right is-low']]);
    assert.deepEqual(ended(markup).map(([name])=>name),['IC 0.1']);assert.equal(of(marked(markup,'plot-since')[0],'left'),'75.00%');
    const peak=Chart.lines('peak',{label:'Price',draws:'level',days:days(31),lines:[{name:'Close',values:Array.from({length:31},(_,i)=>i===30?null:i===29?9:1)}],since:{at:30,name:'8-K/A'}});
    assert.deepEqual(wide(peak),[['8-K/A','after-foot']],'the dot a line ends in covers no letter of the day named at it');
    const nowhere=called(level(31,{since:{at:8,name:'Ahead of the index since 2025-11'}}));assert.ok(nowhere.length&&nowhere.every(([,side])=>/^(?:before|after)/.test(side)),'one with room on neither side stands where the least of it is lost: '+JSON.stringify(nowhere));
    const long=Chart.lines('since',{label:'Return',days:days(5),lines:['Trend Rebound','S&P 500'].map((name,i)=>({name,values:[0,0.1,0.2,0.1,0.3+i/10]})),since:{at:2,name:'Ahead since 2025-11'}});assert.deepEqual([wide(long).length>0,called(long).filter(([,at])=>at.endsWith('is-low')).length,marked(long,'plot-key').filter(n=>hasClass(n,'is-low')&&hasClass(n,'is-mark')).length],[true,0,1],'in the least card, where neither side of its line has room for it, it is under the picture');
  });
  await check('a price stands between its own lowest and highest, and stops where a day has none',async()=>{
    const markup=Chart.lines('price',{label:'Price',draws:'level',scaled:Chart.near,tell:value=>value.toFixed(1),days:days(5),lines:[{name:'Close',kind:'ours',values:[100,null,104,110,108]}]});
    assert.deepEqual(scale(markup),[['100','102','104','106','108','110']]);assert.deepEqual(ended(markup).map(([name])=>name),['Close 108.0']);
    assert.equal(/class="plot-line is-ours[^"]*" d="([^"]*)"/.exec(String(markup))[1],'M0.0 300.0h0M500.0 180.0L750.0 0.0L1000.0 60.0','a day without a price is no line');
    const read=sheet('price');assert.equal(read('ArrowLeft'),'2026-01-04 Close 110.0');read('ArrowLeft');assert.equal(read('ArrowLeft'),'2026-01-02 Close \u2013');
  });
  await check('a bar of several sorts is a piece each from its foot up, named under the picture where any has it, and its sheet counts them',async()=>{
    const sorts=[{key:'day',name:'Daily',ink:'blue'},{key:'try',name:'Tries',ink:'teal'},{key:'model',name:'Models',ink:'amber'}],markup=Chart.bars('sorts',{label:'Done',act:'see',opens:'See them',sorts,rows:[{key:'a',name:'12-22',value:4,of:{day:1,try:3}},{key:'b',name:'12-23',value:1,of:{day:1,try:0}},{key:'c',name:'12-24',value:0,of:{},said:[['None','']]}]});
    assert.deepEqual(marked(markup,'plot-piece').map(n=>[of(n,'--dot-ink'),of(n,'--bar-from'),of(n,'--bar-high')]),[['blue','75.00%','25.00%'],['teal','0.00%','75.00%'],['blue','75.00%','25.00%']]);
    assert.deepEqual(marked(markup,'plot-key').map(n=>of(n,'--dot-ink')),['blue','teal'],'one of which there is none is not named');
    const steps=rows=>scale(Chart.bars('counted',{label:'Done',sorts,rows:rows.map((value,i)=>({key:'',name:String(i),value,of:{day:value},said:[]}))}))[0];assert.deepEqual([steps([1,3]),steps([12,3]),steps([1])],[['0','1','2','3'],['0','5','10','15'],['0','1']],'what is counted has whole steps');
    const read=sheet('sorts');assert.equal(read('ArrowRight'),'12-24 None See them');read('ArrowLeft');assert.equal(read('ArrowLeft'),'12-22 Daily 1 Tries 3 See them');
  });
  await check('the name of a dashed line leaves its right end for the left one, or goes further in, where that is clear',()=>{
    const drawn=values=>Chart.lines('named',{label:'IC',draws:'level',days:days(values.length),lines:[{name:'IC',values}],mark:{value:0.2,name:'mean'}}),inward=markup=>of(marked(markup,'plot-called')[0],'--inward')||'0%';
    const held=(first,last)=>days(40).map((_,i)=>[first,...Array(38).fill(0.5),last][i]);assert.deepEqual([held(0.5,0.5),held(0.5,0),held(0,0)].map(values=>inward(drawn(values))),['0%','100%','20%']);
  });
  await check('bars stand from nothing up or down on whole steps, a gain and a loss each its own, and the dashed line has its name at its end, where the fewest bars are',async()=>{
    const markup=Chart.bars('bars',{label:'Lead',parts:true,mark:{value:0.01,name:'mean +1.0%'},rows:[{name:'Jan',value:-0.01,kind:'loss',said:[['Lead','\u22121.0%']]},{name:'Feb',value:0.02,kind:'gain',said:[['Lead','+2.0%']]}]});
    assert.deepEqual(scale(markup),[['\u22121%','0%','+1%','+2%']]);
    assert.deepEqual(marked(markup,'plot-bar').map(n=>[n.attrs.class,n.attrs.style]),[['plot-bar is-loss is-below','left:0.00%;width:50.00%;--bar-from:66.67%;--bar-high:33.33%'],['plot-bar is-gain','left:50.00%;width:50.00%;--bar-from:0.00%;--bar-high:66.67%']]);
    assert.equal(marked(markup,'plot-mark')[0].attrs.style,'top:33.33%');assert.deepEqual(called(markup),[['mean +1.0%','over']]);
    const read=sheet('bars');assert.equal(read('ArrowLeft'),'Jan Lead \u22121.0%');assert.equal(read('ArrowRight'),'Feb Lead +2.0%');
  });
  await check('how often each amount came: a bar a step of their scale, those below nothing in the other colour, and what each step holds in its sheet',async()=>{
    const markup=Chart.falls('falls-of',{values:[-0.03,-0.012,0.004,0.011,0.018,0.02,0.055],label:'Months',counted:'months'}),bars=marked(markup,'plot-bar');
    assert.deepEqual(bars.map(n=>hasClass(n,'is-loss')),bars.map((_,i)=>i<bars.filter(n=>hasClass(n,'is-loss')).length),'the losses stand at the left');
    assert.ok(bars.length>=7);assert.match(words(String(markup).split('class="page-axis')[1]),/\b0%/,'nothing has its word');assert.equal(sheet('falls-of')('ArrowRight'),'+5% to +6% months 1');
  });
  await check('a bar in a cell stands from nothing, its column\'s amounts all on one scale',()=>{
    const cell=Chart.cells([-1,1,3]),place=(value,kind)=>{const [n]=marked(cell(value,String(value),kind),'cell-bar');return [n.attrs.class,...['zero','from','wide'].map(key=>of(n,'--bar-'+key))];};
    assert.deepEqual([place(-1,'loss'),place(3)],[['cell-bar is-loss','25.00%','0.00%','25.00%'],['cell-bar','25.00%','25.00%','75.00%']]);assert.equal(words(cell(3,'3.0')),'3.0');assert.equal(marked(Chart.cells([0,0])(0,'0'),'cell-bar').length,1,'and nothing at all is no fault');
  });
  await check('a picture keeps the room its own widest scale takes, and under several years each stands at its first day',async()=>{
    const over=(n,most)=>Chart.lines(`over-${n}-${most}`,{label:'x',names:['It','List'],line:Array.from({length:n},(_,i)=>({date:new Date(Date.UTC(2018,0,1+30*i)).toISOString().slice(0,10),ours:most*i/n,index:0}))}),room=markup=>parseFloat(/--plot-tick:([\d.]+)/.exec(String(markup))[1]);
    assert.ok(room(over(12,9))>room(over(12,0.09)));const under=markup=>words(String(markup).split('class="page-axis')[1].replace(/^[^>]*>/,'').split('</div>')[0]);
    assert.equal(under(over(60,1)),'2019 2020 2021 2022');assert.match(under(over(12,1)),/^2018-\d\d /);
  });
  await check('what stands under bars is the word of each that has one, or the names where none has',()=>{
    const under=rows=>words(String(Chart.bars('under',{label:'Lead',rows:rows.map(([name,foot])=>({name,foot,value:1,said:[]}))})).split('class="page-axis')[1].replace(/^[^>]*>/,''));
    assert.deepEqual([under([['Group 1','1 low'],['Group 2',''],['Group 3','3 high']]),under([['Jan'],['Feb']])],['1 low 3 high','Jan Feb']);
  });
  await check('a bar with a key is pressed to open what it stands for, and says it without the pointer',async()=>{
    const [bar]=marked(Chart.bars('pressed',{label:'t',act:'open-factor',rows:[{key:'f-1',name:'Quality',value:2.1,said:[['t','2.10']]}]}),'plot-bar');
    assert.deepEqual([bar.tag,bar.attrs['data-action'],bar.attrs['data-value'],bar.attrs['aria-label']],['button','open-factor','f-1','Quality t 2.10']);
  });
  await check('the falls stand in a lower field under the same days, and the sheet says the day\'s in both',async()=>{
    const markup=Chart.lines('falls',{label:'Trend',names:['Trend','S&P 500'],under:'fall',line:[['2026-01-02',0,0],['2026-01-05',0.1,0.05],['2026-01-06',-0.01,0.04]].map(([date,ours,index])=>({date,ours,index}))});
    assert.deepEqual(scale(markup).map(marks=>marks.at(-1)),['+10.0%','0%']);assert.equal(marked(markup,'plot-area').length,1);assert.deepEqual(marked(markup,'plot-line').map(line=>hasClass(line,'is-edge')),[false,false,true],'our fall alone, and the area is what is seen of it');assert.deepEqual(ended(markup).map(([name])=>name),['S&P 500 +4.0%','Trend \u22121.0%','\u221210.0%']);assert.deepEqual(marked(markup,'plot-name').length,1);assert.ok(words(String(markup).split('class="plot-part"')[2].replace(/^[^>]*>/,'')).startsWith('Drawdown '),'the lower field has its own name over its own scale');
    assert.equal(sheet('falls')('ArrowRight'),'2026-01-06 Trend \u22121.0% S&P 500 +4.0% Excess \u22125.0% Drawdown \u221210.0%');
  });
  await check('a lower field may hold falls counted elsewhere, with their own line of the deepest and the name over their scale, and what they came to stands at their end though the line over them says nothing there',async()=>{
    const markup=Chart.lines('since',{label:'Since',days:['12-15','12-16','12-17'],lines:[{kind:'ours',name:'Excess',values:[0,0.01,0.02]}],draws:'level',ended:false,under:{name:'Drawdown',unit:'Drawdown from its peak',values:[0,-0.02,-0.01],mark:{value:-0.25,name:'Deepest -25%'}}}),lower=String(markup).split('class="plot-part"')[2];
    assert.ok(words(lower.replace(/^[^>]*>/,'')).startsWith('Drawdown from its peak'));assert.deepEqual(ended(markup).map(([name])=>name),['\u22121.0%']);
    assert.ok(lower.includes('\u221230%')&&lower.includes('Deepest -25%'),'its scale reaches the deepest: '+words(lower));
    assert.equal(sheet('since')('ArrowRight'),'12-17 Excess +2.0% Drawdown \u22121.0%');
  });
  await check('a try stands where it was made; one without a value has no dot, a way joins the ones it is given straight, and what each has to pass is one line, level where it is the same for all, with its name at the end',async()=>{
    const row=(key,value,kind,more)=>({key,name:'Try '+key,told:key.toUpperCase(),foot:key,value,kind,said:[['t',String(value)]],...more});
    const drawn=(rows,more)=>Chart.path('path',{label:'t',order:'Order',line:{name:'needs 2.9',values:rows.map(()=>2.9)},rows,...more}),rows=[row('a',1,'short'),row('b',undefined,''),row('c',3,'lead')],markup=drawn(rows,{way:[0,2]});
    const dots=Object.fromEntries(marked(markup,'plot-spot').map(n=>[n.attrs['data-value'],[n.attrs.class,of(n,'top')]]));
    assert.deepEqual(dots,{a:['plot-spot is-short','66.67%'],c:['plot-spot is-lead','0.00%']});
    const drawnAs=(cls,markup)=>marked(markup,cls).map(n=>n.attrs.d);assert.deepEqual([drawnAs('plot-way',markup),drawnAs('plot-way',drawn(rows))],[['M166.7 200.0L833.3 0.0'],[]]);const told=markup=>[...new Set(called(markup).map(([name])=>name))];assert.deepEqual([told(markup),ended(markup).map(([name])=>name)],[['A','C'],['needs 2.9']]);
    assert.deepEqual(told(drawn([rows[0],row('c',3,'lead',{told:''})])),['A'],'one that is not told is left to the pointer');
    const passes=values=>drawnAs('plot-level',drawn(rows,{line:{name:'needs',values}}))[0].slice(1).split('L').map(at=>at.split(' ').map(Number));
    assert.equal(new Set(passes([2.9,undefined,2.9]).map(([,top])=>top)).size,1);assert.deepEqual(passes([2,undefined,3]).map(([left])=>left),[0,166.7,833.3,1000]);const own=passes([2,undefined,3]).map(([,top])=>top);assert.ok(own[0]===own[1]&&own[2]===own[3]&&own[1]>own[2],'each is held to its own: '+own);
    assert.equal(words(String(markup).split('class="page-axis')[1].replace(/^[^>]*>/,'')),'a b c Order');drawn(rows);const read=sheet('path');assert.equal(read('ArrowRight'),'Try c t 3 Open','its last line opens the try, as a press on the dot does');const none=read('ArrowLeft');assert.ok(none.startsWith('Try b')&&!none.endsWith('Open'),'its place says why it has none, and leads nowhere: '+none);
  });
  await check('a name held to its mark stands over its dot or under it, on the dot\'s side of the mark and nearer that dot than any other; without room there it stands under the picture beside its dot\'s mark, in that width alone',async()=>{
    const drawn=(values,mark,at=2)=>Chart.path('own',{label:'t',line:{name:'needs',values:values.map(()=>mark)},rows:values.map((value,i)=>({key:'k'+i,name:'n'+i,told:i===at?'Without a buffer 2.53':'',held:true,foot:String(i+1),value,kind:'short',ink:'blue',said:[]}))}),apart=[2,0,2.53,0,-1,0,1,0],close=[2.08,0.19,2.53,2.14,-0.4,2.33,1.18,0.15];
    const keys=markup=>marked(markup,'plot-key').filter(n=>!hasClass(n,'is-low')).map(n=>[n.attrs.class,n.attrs.style]),sides=markup=>[...new Set(called(markup).map(([,at])=>/^(over|under)/.exec(at)?.[0]))];
    for(const [mark,side,why] of [[2.54,'under','just short of it'],[2.5,'over','just past it'],[4,'over','far short of it, where both sides are its own']]) {const markup=drawn(apart,mark);assert.deepEqual([sides(markup),keys(markup)],[[side],[]],why);}
    const markup=drawn(close,2.54);assert.deepEqual(called(markup).map(([name,at])=>[name,/^under.* is-full$/.test(at)]),[['Without a buffer 2.53',true]]);assert.deepEqual(keys(markup),[['plot-key is-dot is-short is-least','--dot-ink:blue']]);assert.ok(words(String(markup).split('<figcaption>')[1]).startsWith('Without a buffer 2.53'));
  });
  await check('every dot can be seen on both grounds: the grey of the rest, and of those that step back, stands 3 to 1 against the sheet, and those in view a step further',async()=>{
    const own=(...at)=>fs.readFileSync(path.join(appDir,'../..',...at),'utf8'),{groups}=JSON.parse(own('design','parameters.json')),css=own('css','13-chart.css');
    const light=hex=>[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)/255).map(x=>x<=0.04045?x/12.92:((x+0.055)/1.055)**2.4).reduce((sum,x,i)=>sum+x*[0.2126,0.7152,0.0722][i],0),apart=(one,other)=>{const [a,b]=[light(one),light(other)].sort((x,y)=>y-x);return (a+0.05)/(b+0.05);};
    for(const ground of ['light','dark']) {const against=token=>apart(token[ground],groups['role.ground'].tokens.sheet[ground]),[rest,shown]=[groups['component.picture'].tokens['rest-ink'],groups['role.ink'].tokens.muted].map(against);assert.ok(rest>=3&&shown>=1.2*rest,`${ground}: ${rest} ${shown}`);}
    const rule=name=>new RegExp(`^\\.plot-spot${name} \\{([^}]*)\\}`,'m').exec(css)[1];assert.ok(rule('::before').includes('var(--dot-ink, var(--rest-ink))'));assert.equal(rule('\\.is-faded').trim(),'--dot-ink: var(--rest-ink);');assert.equal(rule('\\.is-shown').trim(),'--dot-ink: var(--muted);');
  });
  await check('dots on two axes stand by both amounts, the line to pass has its name at its head, and a name that has no room is left to the pointer',async()=>{
    const dot=(key,x,y,told='')=>({key,name:key,x,y,told,said:[['t',String(x)]]}),crowd=Array.from({length:60},(_,i)=>dot('n'+i,1+i%12/12,1+Math.floor(i/12)/10));
    const drawn=rows=>Chart.points({label:'t',rows,x:{name:'t'},y:{name:'spread'},mark:{value:3,name:'needs 3'},opens:'Read it'}),markup=drawn([dot('a',2,1,'Alpha 2'),dot('b',0,2)]);
    assert.deepEqual(marked(markup,'plot-spot').map(n=>[n.attrs['data-value'],of(n,'left'),of(n,'top'),beside(n)]),[['a','66.67%','50.00%','a t 2 Read it'],['b','0.00%','0.00%','b t 0 Read it']]);
    assert.deepEqual(called(markup),[['needs 3','before'],['Alpha 2','right is-more'],['Alpha 2','left is-low']]);assert.deepEqual(wide(drawn([...crowd,dot('z',1.4,1.2,'A name with no room at all around it')])),[['needs 3','before']]);
    assert.deepEqual(wide(drawn([dot('a',3.4,1.9,'A long name past the line 3.4'),dot('b',0,2)])).map(([name,side])=>[name,side.split(' ')[0]]).filter(([name])=>name==='needs 3'),[['needs 3','before-foot']],'the line\'s own name leaves the head to a dot that passes it');
    assert.ok(wide(drawn([dot('a',2.8,1,'By the line 2.8'),dot('b',0,2),...[0.6,0.8,1,1.2,1.4].map(y=>dot('c'+y,2.5,y))])).every(([name,side])=>name==='needs 3'||/left/.test(side)),'a name short of the line never lies across it');
    const twins=wide(drawn([dot('a',2,1,'Alpha 2'),dot('b',2.004,1.01),dot('c',1.85,1),dot('d',2.15,1)]));assert.deepEqual(twins,[['needs 3','before'],['Alpha 2','over']],'a dot on the same spot takes no name its room');
    assert.ok(marked(drawn([dot('a',-2.1,1),dot('b',1,-0.52)]),'plot-spot').every(n=>parseFloat(of(n,'left'))>=0&&parseFloat(of(n,'top'))<=100),'none stands past an end, where the words are');
  });
  await check('a pressed dot says more of itself alone, and the others stand as they did',async()=>{
    const {Chart}=makeContext().probe,said=(share,weight)=>[['Weight',weight],['Risk share',share]],dot=(key,x,y,told=key)=>({key,name:key,x,y,told,lifts:Chart.lifts(key,said(y+'%',x+'%')),said:said(y+'%',x+'%')});
    const drawn=(rows,at='')=>{const c=makeContext(at?{hash:'#page=overview&card='+at}:{});if(at)c.probe.readRoute();return c.probe.Chart.points({label:'Risk',rows,x:{name:'Weight'},y:{name:'Risk'},same:'even'});};
    const rows=[dot('A',2,4),dot('B',1,3,''),dot('C',0.5,0.2,''),dot('D',1.9,1.9)],still=wide(drawn(rows)),spots=markup=>marked(markup,'plot-spot').map(n=>[n.attrs['data-value'],of(n,'left'),of(n,'top')]);
    assert.deepEqual([...new Set(still.map(([name])=>name))].sort(),['A','D']);
    for(const key of ['A','B']) {
      const on=drawn(rows,key),names=wide(on),own=names.filter(([name])=>name.startsWith(key+' '));
      assert.ok(own.length&&own.every(([name])=>name.includes(rows.find(x=>x.key===key).y+'%')&&name.includes(rows.find(x=>x.key===key).x+'%')),'its name with its two figures: '+JSON.stringify(names));
      assert.deepEqual(names.filter(one=>!own.includes(one)),still.filter(([name])=>name!==key),'every other name stands where it stood');assert.deepEqual(spots(on),spots(drawn(rows)));
      assert.ok(!String(on).includes('plot-tie')&&!marked(on,'plot-spot').some(n=>hasClass(n,'is-faded')),'no line leads to another');
    }
    assert.deepEqual(wide(drawn([dot('A',2,4),{...dot('B',1,3),lifts:undefined}],'B')).map(([name])=>name).sort(),['A','B'],'one with nothing more to say keeps its name');
    assert.notEqual(wide(drawn([dot('A',2,4),dot('Z',1.98,1.95)])).find(([name])=>name==='Z')?.[1],'right','a dot beside the line\u2019s end leaves its name free');
    // Beside rows it is as high as they are. The names are set for the height the picture states: a pressed name that the dots drive
    // toward another, wherever its own dot stands, never reaches it.
    const under={over:-26,under:6},apart=[],around=(y,by,all)=>all.map(x=>dot(`N${by}${x}`,2+x,y+by,''));
    for(let y=3.2;y<=5.4;y+=0.05){
      const c=makeContext({hash:'#page=overview&card=H'});c.probe.readRoute();
      const on=String(c.probe.Chart.points({label:'Risk',lined:true,rows:[dot('P',2,3),dot('H',2,y,''),...around(3,0,[-0.15,0.15]),...around(y,0,[-0.4,0.4]),...around(y,0.5,[-0.6,-0.45,-0.3,-0.15,0,0.15,0.3,0.45,0.6]),dot('T',0.1,6,'')],x:{name:'Weight'},y:{name:'Risk'}}));
      const high=parseFloat(/--plot-high:([\d.]+)px/.exec(on)[1])-20,tops=Object.fromEntries(marked(on,'plot-spot').map(n=>[n.attrs['data-value'],parseFloat(of(n,'top'))*high/100]));
      for(const width of ['is-full','is-mid']){const [mine,its]=['H ','P'].map(key=>{const side=called(on).find(([name,at])=>`${name} `.startsWith(key)&&(!at.includes(' ')||{'is-full':['is-full','is-more'],'is-mid':['is-mid','is-more','is-least']}[width].includes(at.split(' ')[1])))[1];return tops[key.trim()]+under[side.split(/[- ]/)[0]];});if(Number.isFinite(mine-its))apart.push(Math.abs(mine-its));}
    }
    assert.ok(apart.length>20&&Math.min(...apart)>=20,'a line of words between them: '+Math.min(...apart)+' of '+apart.length);
    const floor=[dot('A',2,4),dot('F',1,0.2),...[0.2,0.45].flatMap((y,j)=>[0.6,0.7,0.8,0.9,1.1,1.2,1.3,1.4].map((x,i)=>dot(`N${j}${i}`,x,y,'')))],low=wide(drawn(floor,'F')).filter(([name])=>name.startsWith('F '));
    assert.ok(low.length&&low.every(([,side])=>!side.startsWith('under')),'a name at the foot of the picture stands clear of its axis words: '+JSON.stringify(low));
  });
  await check('the sheet of a dot waits until its picture has its place, for a press draws it again',async()=>{
    const {Chart}=makeContext().probe,rect=(left,top,width,height)=>()=>({left,top,width,height}),set={};
    Chart.points({label:'Risk',rows:[{key:'A',name:'A',x:2,y:4,told:'A',said:[['Weight','2%']]}],x:{name:'Weight'},y:{name:'Risk'}});
    const sheet={},picture={dataset:{},style:{setProperty:(name,value)=>{set[name]=value;}},getBoundingClientRect:rect(10,10,400,200),querySelector:()=>sheet,contains:()=>true};let placed=false;
    const dot={dataset:{action:'card',value:'A'},getBoundingClientRect:rect(300,60,24,24),closest:(asked)=>asked==='[data-ui-style]'?(placed?null:picture):asked.includes('.plot-spot')?dot:picture};
    Chart.focused({target:dot});assert.deepEqual([picture.dataset.at,set],[undefined,{}],'not measured where it does not stand yet');
    placed=true;Chart.focused({target:dot});assert.deepEqual([picture.dataset.at,picture.dataset.side,set['--plot-at'],set['--dot-at']],['A','before','302px','62px']);assert.ok(String(sheet.innerHTML).includes('Weight'));
  });
  await check('the same story at several times has one scale, each picture as high as its own lines reach down, and its lines are named once',async()=>{
    const one=(key,ours,index,on=false)=>({key,name:key,on,days:days(3),lines:[{kind:'index',name:'S&P 500',values:index},{kind:'ours',name:'Ours',values:ours}]});
    const markup=Chart.several('falls-again',{label:'Falls',all:[one('2020',[0,-0.2,-0.4],[0,-0.1,-0.3],true),one('2025',[0,-0.1,-0.2],[0,-0.1,-0.1])]}),high=[...String(markup).matchAll(/<section style="--plot-high:(\d+)px"/g)].map(([,px])=>Number(px));
    assert.deepEqual(scale(markup).map(marks=>[marks[0],marks.at(-1)]),[['\u221240%','0%'],['\u221220%','0%']]);assert.equal(high[0],2*high[1],'a step is as high in both');
    assert.deepEqual(ended(markup).map(([name])=>name),['\u221230.0%','\u221240.0%','\u221210.0%','\u221220.0%']);assert.deepEqual(marked(markup,'plot-key').length,2);
    assert.equal((String(markup).match(/<h3 class="is-on">2020</g)||[]).length,1);
    const example=String(Chart.several('falls-kept',{label:'Falls',monthly:true,all:[one('2020',[0,-0.2,-0.4],[0,null,-0.3])]}));
    assert.equal(/class="plot-line is-index[^"]*" d="([^"]*)"/.exec(example)[1].match(/M/g).length,1,'its month ends are one line');
    assert.equal(words(example).match(/S&P 500 at month ends/g)?.length,1,words(example));
  });
  await check('pairs stand on one scale, a ring where each was and a dot where it is, the first two named over their marks; one that did not move is a dot, and one read against nothing the one series',async()=>{
    const row=(key,was,now,tone,said)=>({key,name:key,was,now,tone,said,tip:was+' \u2192 '+now});
    const markup=Chart.pairs({label:'Industries',act:'today-sector',names:['Before','After'],rows:[row('Tech',30,40,'gain','+10.0'),row('Banks',20,10,'loss','\u221210.0'),{name:'Other',was:5,now:5,tone:'',said:'0.0'}]});
    const roads=marked(markup,'page-road').map(n=>[n.attrs.class.trim(),...['from','span','was','now'].map(key=>of(n,'--move-'+key))]);
    assert.deepEqual(roads,[['page-road gain','75.00%','25.00%','75.00%','100.00%'],['page-road loss','25.00%','25.00%','50.00%','25.00%'],['page-road','12.50%','0.00%','12.50%','12.50%']]);
    assert.equal(words(markup),'Before 30.0% After 40.0% Tech +10.0 Banks \u221210.0 Other 0.0','the first row, read out over its marks, is the scale');
    assert.deepEqual(marked(markup,'bar-row').map(n=>[n.tag,n.attrs['data-value'],n.attrs['data-tip']]),[['button','Tech','30 \u2192 40'],['button','Banks','20 \u2192 10'],['span',undefined,undefined]],'one with a key is pressed');
    const far=(name,now)=>/<small class="is-far" style="left:([^"]*)"/.exec(String(Chart.pairs({label:'Far',names:['Was',name],rows:[{name:'A',was:0,now,said:'+4.0'},{name:'B',was:0,now:40,said:'0.0'}]})))[1];
    assert.deepEqual([far('A',36),far('A name as long as this one',36)],['min(90.00%,calc(100% + 18px))','min(90.00%,calc(100% + -196px))'],'the name at the right never passes the end of its row, where the figures end');
    const alone=Chart.pairs({label:'Top',act:'today-sector',rows:[{key:'x',name:'X',now:2,said:'2%',on:true},{key:'y',name:'Y',now:1,said:'1%'}]});
    assert.equal(words(alone),'X 2% Y 1% 0% 0.5% 1.0% 1.5% 2.0%','and with nothing read out it has one under it');assert.deepEqual(marked(alone,'page-road').map(n=>n.attrs.class),['page-road one','page-road one']);assert.deepEqual(marked(alone,'bar-row').map(n=>[n.attrs['aria-pressed'],hasClass(n,'is-faded')]),[['true',false],['false',true]]);
    assert.ok(!String(alone).includes('pair-heads'));
    const least=marked(Chart.pairs({label:'Top',rows:[{name:'X',now:0.21,said:'0.21%'}]}),'page-road')[0].attrs.style;assert.ok(parseFloat(/--move-now:([\d.]+)/.exec(least)[1])<=100,'the largest stands before its figure, never on it: '+least);
    const keys=Chart.sides(['Before','After']);assert.deepEqual(marked(keys,'pair-key').map(n=>hasClass(n,'is-ring')),[true,false]);assert.equal(words(keys),'Before After','where the card names the two, the ring and the dot stand by their names');
  });
  await check('what is no amount stands on a line of its own, its marks where the line has them and the ground up to one of them',async()=>{
    const left=place=>place*place/100,markup=Chart.pairs({label:'Places',on:{left,ground:70,marks:[[0,'1st'],[50,'50 in'],[70,'70 out'],[100,'last']]},rows:[{name:'Trend',was:20,now:80,tone:'one',said:'20 \u2192 80'},{name:'Still',was:40,now:40,tone:'one',said:'40'}]});
    const roads=marked(markup,'page-road'),part=(n,name)=>of(n,name);assert.deepEqual(roads.map(n=>[hasClass(n,'is-ground'),part(n,'--road-ground'),part(n,'--move-was'),part(n,'--move-now')]),[[true,'49.00%','20.00%','80.00%'],[true,'49.00%','40.00%','40.00%']]);
    const marks=[...String(markup).split('pair-scale')[1].matchAll(/<i class="[^"]*is-more" style="left:([\d.]+)%">([^<]*)</g)].map(([,at,word])=>[Number(at),word]);assert.deepEqual(marks,[[0,'1st'],[25,'50 in'],[49,'70 out'],[100,'last']]);
    const near=(out,said='1')=>[...String(Chart.pairs({label:'Near',on:{left:place=>place,ground:out,marks:[[0,'1'],[30,'35 in'],[out,'70 out'],[100,'469']]},rows:[{name:'Trend',was:20,now:80,tone:'one',said}]})).split('pair-scale')[1].matchAll(/<i class="(?:is-(\w+))? is-more" style="left:[^>]*>([^<]*)</g)].map(([,side='',word])=>[word,side]);
    assert.deepEqual([near(60),near(38),near(38,'a figure as wide as nearly all of its row is')],[[['1',''],['35 in',''],['70 out',''],['469','']],[['1',''],['35 in',''],['70 out','after'],['469','']],[['1','']]],'two marks close to one another have their words apart, and one with no room is left out');
  });
  await check('the highest place of a line is named over it, and the picture keeps the room for that name where the line reaches its top',async()=>{
    const drawn=(id,ours,index)=>Chart.lines(id,{label:'Trend',names:['Trend','S&P 500'],line:ours.map((ours,i)=>({date:'2026-01-0'+(i+1),ours,index:index[i]})),calls:[{at:2,of:1,name:'peak'}]});
    const high=drawn('high',[0,0.98,1.01,0.99,0.97],[0,0,0.1,0.1,0.1]),low=drawn('low',[0,0.48,0.5,0.49,0.47],[0,1,1,1,1]);
    const late=Array.from({length:60},(_,i)=>i<50?i/50:i<54?1:0.99),near=Chart.lines('late',{label:'Trend',names:['Trend','S&P 500'],line:late.map((ours,i)=>({date:new Date(Date.UTC(2026,0,1+i)).toISOString().slice(0,10),ours,index:0})),calls:[{at:50,of:1,name:'peak'}]});
    assert.deepEqual(called(near),[['peak','over']],'nor beside it where the line ends a little way on: a wider picture draws it under the name');
    assert.deepEqual([called(high),called(low)],[[['peak','over']],[['peak','over']]],'where the line itself passes at either side of it');assert.deepEqual([high,low].map(one=>marked(one,'is-headed').length),[1,0]);
  });
  await check('an index that stands at month ends alone is joined between them and said to be, and no figure is made up for a day between two',async()=>{
    const line=days(40).map((date,i)=>({date,ours:i/100,index:[0,30,39].includes(i)?i/200:null})),drawn=more=>Chart.lines('months',{label:'Trend',names:['Trend','S&P 500'],line,...more});
    const joined=drawn({monthly:true}),road=markup=>/class="plot-line is-index[^"]*" d="([^"]*)"/.exec(String(markup))[1];
    assert.equal(road(joined).match(/L/g).length,2);assert.equal(road(drawn({})).match(/L/g),null,'elsewhere a day without a value leaves the line open');
    assert.ok(/S&P 500 \w/.test(words(joined))&&!/S&P 500 \w/.test(words(drawn({}))),'its name says at what days it stands, only there: '+words(joined));
    const say=sheet('months'),told=Array.from({length:40},()=>say('ArrowLeft'));assert.deepEqual([told[0],told[1]].map(one=>[one.includes('S&P 500 \u2013'),one.includes('Excess')]),[[true,false],[true,false]],told.slice(0,2).join(' | '));
    const both=Chart.lines('grown',{label:'Price',names:['APA','S&P 500'],line:line.filter(x=>x.index!==null),monthly:true});assert.ok(words(both).includes('Month-end values'),words(both));
  });
  await check('dots on two axes may stand beside the line on which both are the same, named at its end; the few that are told have the colour',async()=>{
    const one=(key,x,y,told='')=>({key,name:key,x,y,told,kind:told?'lead':'',said:[['Weight',x+'%'],['Risk',y+'%']]});
    const markup=Chart.points({label:'Risk',x:{name:'Weight'},y:{name:'Risk'},same:'risk = weight',rows:[one('P',1.4,3.6,'P'),one('APA',2.4,1.2),one('VLO',0.5,0.4)]});
    assert.deepEqual(marked(markup,'plot-level').map(n=>n.attrs.d),['M0.0 300.0L1000.0 112.5'],'from nothing to the last step of the axis below, each on its own scale');
    assert.deepEqual([called(markup).map(([name])=>name).filter((name,i,all)=>all.indexOf(name)===i),ended(markup).map(([name])=>name)],[['P'],['risk = weight']],'named past its end, where no dot stands');
    const flat=Chart.points({label:'Risk',x:{name:'Weight'},y:{name:'Risk'},same:'risk = weight',rows:[one('P',2.4,0.6)]});assert.match(marked(flat,'plot-level')[0].attrs.d,/L1000\.0 0\.0$/,'and it reaches the right edge where every risk is small');
    assert.deepEqual(marked(markup,'plot-spot').map(n=>[n.attrs['data-value'],hasClass(n,'is-lead')]),[['P',true],['APA',false],['VLO',false]]);
    const fine=Chart.points({label:'Risk',x:{name:'Weight',words:value=>value+'%'},y:{name:'Risk',words:value=>value+'%'},rows:[one('P',0.21,0.67)]});assert.ok(words(fine).includes('0.6%')&&!/\d\.\d{4}/.test(words(fine)),'a step is said as it is read: '+words(fine));
  });
});

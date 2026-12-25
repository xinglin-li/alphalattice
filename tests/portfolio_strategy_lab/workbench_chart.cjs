// The pictures every page draws with: lines, bars, dots and rows lying down. What stands where is read from the markup, and what
// the pointer reads from the sheet it opens; how they look is the browser walk's.
const {run,assert,makeContext,check,markupNodes,hasClass} = require('./workbench_route_context.cjs');
const {words} = require('./workbench_day.cjs');

const {Chart}=makeContext().probe;
const marked=(markup,cls)=>markupNodes(String(markup)).filter(n=>hasClass(n,cls));
const scale=markup=>[...String(markup).matchAll(/<span class="plot-scale[^>]*>([^]*?)<\/span>/g)].map(([,marks])=>[...marks.matchAll(/>([^<]+)<\/i>/g)].map(([,word])=>word));
const days=n=>Array.from({length:n},(_,i)=>new Date(Date.UTC(2026,0,1+i)).toISOString().slice(0,10));
/* What the sheet says at each press of an arrow over a picture that holds the focus. */
function sheet(id){
  const tip={innerHTML:''},plot={dataset:{plot:id},style:{setProperty(){}},toggleAttribute(){},querySelector:()=>tip,closest:selector=>selector==='[data-plot]'?plot:{querySelector:()=>({})}};
  return key=>{assert.ok(Chart.keys({key,target:plot}));return words(tip.innerHTML);};
}

run('workbench_chart',async()=>{
  await check('a line of a few days bends through every one of them with a dot on each, and past none; one of more than forty runs straight and ends in one',async()=>{
    const level=n=>String(Chart.lines('line-'+n,{label:'IC',draws:'level',days:days(n),lines:[{name:'IC',values:days(n).map((_,i)=>[0.1,0.4,0.2,0.2][i%4])}]}));
    const road=markup=>/class="plot-line is-line" d="([^"]*)"/.exec(markup)[1],dots=markup=>/class="plot-ends is-line" d="([^"]*)"/.exec(markup)[1].match(/M/g).length;
    const few=road(level(40)),parts=few.split('C').slice(1).map(part=>part.trim().split(/ /).map(Number));
    assert.equal(parts.length,39);assert.equal(dots(level(40)),40);
    let height=Number(few.slice(1).split('C')[0].split(' ')[1]);
    for(const [,first,,second,,end] of parts){const low=Math.min(height,end)-0.11,high=Math.max(height,end)+0.11;assert.ok([first,second].every(y=>y>=low&&y<=high),'it stays between one day and the next');height=end;}
    assert.ok(!road(level(41)).includes('C'));assert.equal(dots(level(41)),1);
  });
  await check('bars stand from nothing up or down on whole steps, a gain and a loss each its own, and the one dashed line has its name under them',async()=>{
    const markup=Chart.bars('bars',{label:'Lead',parts:true,mark:{value:0.01,name:'mean +1.0%'},rows:[{name:'Jan',value:0.02,kind:'gain',said:[['Lead','+2.0%']]},{name:'Feb',value:-0.01,kind:'loss',said:[['Lead','\u22121.0%']]}]});
    assert.deepEqual(scale(markup),[['\u22121%','0%','+1%','+2%']]);
    assert.deepEqual(marked(markup,'plot-bar').map(n=>[n.attrs.class,n.attrs.style]),[['plot-bar is-gain','left:0.00%;width:50.00%;--bar-from:0.00%;--bar-high:66.67%'],['plot-bar is-loss is-below','left:50.00%;width:50.00%;--bar-from:66.67%;--bar-high:33.33%']]);
    assert.equal(marked(markup,'plot-mark')[0].attrs.style,'top:33.33%');assert.equal(words(String(markup).split('<figcaption>')[1]),'mean +1.0%');
    const read=sheet('bars');assert.equal(read('ArrowLeft'),'Jan Lead +2.0%');assert.equal(read('ArrowRight'),'Feb Lead \u22121.0%');
  });
  await check('a bar with a key is pressed to open what it stands for, and says it without the pointer',async()=>{
    const [bar]=marked(Chart.bars('pressed',{label:'t',act:'open-factor',rows:[{key:'f-1',name:'Quality',value:2.1,said:[['t','2.10']]}]}),'plot-bar');
    assert.deepEqual([bar.tag,bar.attrs['data-action'],bar.attrs['data-value'],bar.attrs['aria-label']],['button','open-factor','f-1','Quality t 2.10']);
  });
  await check('the falls stand in a lower field under the same days, and the sheet says the day\'s in both',async()=>{
    const markup=Chart.lines('falls',{label:'Trend',names:['Trend','S&P 500'],under:'fall',line:[['2026-01-02',0,0],['2026-01-05',0.1,0.05],['2026-01-06',-0.01,0.04]].map(([date,ours,index])=>({date,ours,index}))});
    assert.deepEqual(scale(markup).map(marks=>marks.at(-1)),['+10.0%','0%']);assert.equal(marked(markup,'plot-area').length,1);
    assert.equal(sheet('falls')('ArrowRight'),'2026-01-06 Trend \u22121.0% S&P 500 +4.0% Excess \u22125.0% Drawdown \u221210.0%');
  });
  await check('a dot is solid where it passed, stands at the foot without a value, and joins what it came from; the rising line is its own',async()=>{
    const markup=Chart.dots('dots',{label:'t',line:{name:'must pass 2.9',values:[2,2.5,2.9]},ways:[[0,1,true]],legend:[['passed','Passed'],['failed','Failed']],rows:[['a',3,'passed'],['b',1,'failed'],['c',undefined,'running']].map(([key,value,kind],i)=>({key,name:'#'+(i+1),value,kind,said:[]}))});
    assert.deepEqual(marked(markup,'plot-spot').map(n=>[n.attrs['data-value'],n.attrs.class,/top:([^;]*)/.exec(n.attrs.style)[1]]),[['a','plot-spot is-passed','0.00%'],['b','plot-spot is-failed','66.67%'],['c','plot-spot is-running','100.00%']]);
    assert.equal(marked(markup,'plot-way').length,1);assert.equal(words(String(markup).split('<figcaption>')[1]),'Passed Failed must pass 2.9');
  });
  await check('dots lying down stand a row a group on one scale: one that would cover another on the next line of its row, and the first named where it passed',async()=>{
    const one=(key,value,kind='failed')=>({key,name:key.toUpperCase(),value,kind,said:[['t',String(value)]]}),markup=Chart.spread({label:'t',mark:{value:3,name:'needs 3'},groups:[{name:'Momentum',all:[one('a',4,'passed'),one('b',1),one('c',1.01)]},{name:'Size',all:[one('d',2)]}]});
    const lies=marked(markup,'plot-spot').map(n=>[n.attrs['data-value'],...['left','--dot-line'].map(key=>new RegExp(key+':([^;]*)').exec(n.attrs.style)[1])]);
    assert.deepEqual(lies,[['a','100.00%','0'],['b','25.00%','0'],['c','25.25%','1'],['d','50.00%','0']]);assert.deepEqual(marked(markup,'spread-said').length,1);
    assert.ok(words(markup).startsWith('Momentum A Size 0 1 2 3 4 needs 3'),words(markup));assert.equal(marked(markup,'plot-spot')[0].attrs['data-tip'],'A \u00b7 t 4');
  });
  await check('what moved stands on one scale, a ring where each was and a dot where it is, a rise and a fall each its own, with its change where a page gives one',async()=>{
    const row=(key,was,held,tone,change)=>({key,name:key,was,held,tone,said:was+' \u2192 '+held+'%',change});
    const markup=Chart.moves({label:'Industries',act:'today-sector',names:['Before','After'],rows:[row('Tech',30,40,'gain','+10.0'),row('Banks',20,10,'loss','\u221210.0'),{name:'Other',was:5,held:5,tone:'',said:'5%'}]});
    const roads=marked(markup,'page-road').map(n=>[n.attrs.class.trim(),...['from','span','was','now'].map(key=>new RegExp('--move-'+key+':([^;]*)').exec(n.attrs.style)[1])]);
    assert.deepEqual(roads,[['page-road gain','75.00%','25.00%','75.00%','100.00%'],['page-road loss','25.00%','25.00%','50.00%','25.00%'],['page-road','12.50%','0.00%','12.50%','12.50%']]);
    assert.equal(words(markup),'Tech 30 \u2192 40% +10.0 Banks 20 \u2192 10% \u221210.0 Other 5% Before After');
    assert.deepEqual(marked(markup,'bar-row').map(n=>[n.tag,n.attrs['data-value']]),[['button','Tech'],['button','Banks'],['span',undefined]],'one with a key is pressed');
  });
  await check('rows lying down share one scale with what each is read against, and either may be missing; where some are chosen the rest are grey',async()=>{
    const wide=markup=>marked(markup,'bar-track').length&&[...String(markup).matchAll(/<i class="([^"]*)" style="width:([^"]*)"/g)].map(([,cls,width])=>[cls,width]);
    const two=Chart.rows({label:'Sectors',names:['Ours','The list'],rows:[{name:'Tech',part:0.4,said:'40%',beside:0.2,besides:'20%'},{name:'Energy',part:null,said:'',beside:0.1,besides:'10%'}]});
    assert.deepEqual(wide(two),[['is-one','100.00%'],['is-beside','50.00%'],['is-one','0.00%'],['is-beside','25.00%']]);assert.equal(words(two),'Tech 40% 20% Energy 10% Ours The list');
    const some=Chart.rows({label:'Top',act:'today-sector',rows:[{key:'x',name:'X',part:2,said:'2%',on:true},{key:'y',name:'Y',part:1,said:'1%'}]});
    assert.deepEqual(wide(some),[['is-one','100.00%'],['is-rest','50.00%']]);assert.deepEqual(marked(some,'bar-row').map(n=>[n.attrs['data-action'],n.attrs['data-value'],n.attrs['aria-pressed']]),[['today-sector','x','true'],['today-sector','y','false']]);assert.ok(!String(some).includes('<figcaption>'));
  });
  await check('two parts of one stand end to end on the scale of their sums, a part of nothing not at all, and what a row holds is on its hover',async()=>{
    const parts=on=>Chart.rows({label:'Kinds',names:['To watch','Minor'],stack:true,kind:'watch',act:'verdict-topic',rows:[{key:'a',name:'Legal',part:4,beside:3,said:'7%',besides:'2 names',tip:'Alpha 4%'},{key:'b',name:'Debt',part:0,beside:2,said:'2%',besides:'1 name',on}]});
    const wide=markup=>[...String(markup).matchAll(/<i class="is-([^"]*)" style="width:([^"]*)"/g)].map(([,kind,width])=>kind+' '+width);
    assert.deepEqual(wide(parts(false)),['watch 57.14%','beside 42.86%','beside 28.57%']);assert.deepEqual(wide(parts(true)),['rest 57.14%','beside 42.86%','beside 28.57%']);
    assert.deepEqual(marked(parts(false),'bar-row').map(n=>n.attrs['data-tip']),['Alpha 4%',undefined]);assert.equal(words(parts(false)),'Legal 7% 2 names Debt 2% 1 name To watch Minor');
  });
});

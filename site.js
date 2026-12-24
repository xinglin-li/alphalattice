'use strict';
const windowMotion = Object.freeze({
  typeStep:72, sendWait:265, firstStep:110, researchStep:622,
  checkIn:210, fold:260, enter:360, rise:6, complete:240,
  titleAt:35, titleDuration:400, noteAt:195,
  rowAt:375, rowStagger:145, barOffset:40, barDuration:450,
  linksAt:1140, linksDuration:320, promptAt:1220, promptDuration:310,
  ease:'cubic-bezier(.18,.73,.24,1)', foldEase:'cubic-bezier(.45,0,.55,1)',
  enterEase:'cubic-bezier(.22,.68,.25,1)', barEase:'cubic-bezier(.2,.72,.24,1)'
});
const $=(q,r=document)=>r.querySelector(q), $$=(q,r=document)=>Array.from(r.querySelectorAll(q));
const html=document.documentElement;
const zh={
  hostTitle:'Codex 或 Claude Code',browser:'内置浏览器',sent:'我把报告打开了。',
  demoNote:"网页演示。0.2.16 的工作台界面不同。",
  skip:"跳到主要内容",reportNav:"复核示例",historyTitle:"看看评审的不同意见。",processNav:"工作原理",startNav:"开始使用",docs:"文档",kicker:"开源软件",
  tagline:"一句话，从研究到持仓。",pitch:"用 Claude Code 或 Codex 在本机研究美股组合。\n查看持仓占比、申报原文和评审意见。",again:"重播演示",runTitle:"本次研究",runNav:"报告",origin:"在 Codex 或 Claude Code 中提出的请求",why:"持仓有何变化？",viewAll:"查看全部持仓",distribution:"持仓占比",
  explore:"查看示例报告",
  notice:"这是软件为 2026-12-23 生成的真实报告，仅作示例，不构成投资建议，也不是当前持仓。",
  sampleNote:"示例 · 2026 年 12 月 23 日",portfolio:"研究回放",date:"2026 年 12 月 23 日",full:"查看报告",
  verdict:"通过，2 只持仓有异议",unchanged:"委员会没有调整占比。",hold:"持仓",ten:"前十占比",checked:"已核查",
  disputes:"复核",largest:"持仓",changes:"持仓变化",principles:"设计原则",
  processA:"评审可以质疑占比。",processB:"但不能改写数字。",agentP:"AlphaLattice 计算持仓。你的 AI 查阅申报文件，把发现交给投委会讨论。",compute:"计算占比",agent:"评审异议",decide:"处理结果",
  manual:"安装指南",
  codexGuide:"用 Codex 打开一个新建的空文件夹。先发送安装请求。",
  claudeGuide:"用 Claude Code（2.1.275 或更高版本）打开一个新建的空文件夹。依次发送三条消息。",
  terminalCommand:"如果第二条之后收到终端命令，先在这个文件夹里运行，再发第三条。",
  installed:"安装完成后，",newSession:"在同一文件夹里新开会话",trustFolder:"。如果提示是否信任该文件夹，请选择信任。接着发送下面的请求。",
  platforms:"正式支持 Windows。macOS 和 Linux 已测试安装和离线首次使用。",
  uvRequirement:"需要先装好 uv（免费的安装工具）。",getUv:"安装 uv",
  expect:"时间和费用",expectP:"在本机运行。首次使用需要联网获取行情和申报文件。0.2.16 在一台 Windows 台式机上实测，每种情况各跑一次，其他工作基本暂停。费用按服务商公开标价折算。",
  measureLink:"查看 0.2.16 发行说明（英文）",run:"运行",firstUse:"首次使用",nextDay:"次日更新",
  haiku:"Claude Code（Haiku）",luna:"Codex（GPT-6 Luna）",firstHaiku:"33.4 分钟",firstLuna:"41.9 分钟",nextHaiku:"10.9 分钟",nextLuna:"12.4 分钟",terms:"数据条款",
  limits:"仅供研究。历史持仓是回放结果，历史指数成分可能不完整，存在幸存者偏差。研究结果不构成投资建议。"
};
const original=new Map($$('[data-t]').map(e=>[e.dataset.t,e.textContent]));
const icon=id=>'<svg aria-hidden="true"><use href="#'+id+'"/></svg>';
let chinese=new URL(location.href).searchParams.get('lang')==='zh';
const tr=(en,cn)=>chinese?cn:en;
// Each language shows the report its own run wrote: its holdings, changes, disputes and verdict.
let example,cases,data;
function chooseExample(){
  example=exampleData[chinese?'zh':'en'];
  data=example.holdings;
  cases=example.features.map(c=>{
    const [,name,previous,weight]=data.find(r=>r[0]===c.code);
    return {...c,name,previous,weight,ref:example.references[c.code]}
  });
}
chooseExample();
let current=0,activeTab=0;
const pct=n=>n.toFixed(2)+'%',figure=n=>n.toFixed(2)+'<small>%</small>';
const wording=a=>a[chinese?1:0];
function dateText(iso,full=false){
  if(chinese){
    const [year,month,day]=iso.split('-');
    return (full?year+' 年 ':'')+Number(month)+' 月 '+Number(day)+' 日';
  }
  return new Intl.DateTimeFormat('en-US',{
    month:chinese?'numeric':'short',day:'numeric',year:full?'numeric':undefined,timeZone:'UTC'
  }).format(new Date(iso+'T00:00:00Z'));
}
function displayFacts(){
  const {date,verdict,unchanged}=example;
  const full=dateText(date,true);
  const data={
    date:full,verdict,unchanged,
    notice:tr('A real report the software made for '+date+'. An example of its output, not investment advice, and not a current portfolio.',
      '这是软件为 '+date+' 生成的真实报告，仅作示例，不构成投资建议，也不是当前持仓。'),
    sampleNote:tr('Example · ','示例 · ')+full,

  };
  for(const [key,value] of Object.entries(data)) {
    document.querySelectorAll('[data-t="'+key+'"]').forEach(el=>{
      el.textContent=value;
      if(key==='notice'){
        const stamp=document.createElement('time');
        stamp.textContent=stamp.dateTime=date;
        const [before,after]=value.split(date);
        el.replaceChildren(before,stamp,after);
      }
    });
  }

}
const reduce=matchMedia('(prefers-reduced-motion: reduce)');
const reveal=el=>{if(!reduce.matches)el.animate([{opacity:.35,transform:'translateY(4px)'},{opacity:1,transform:'translateY(0)'}],{duration:windowMotion.checkIn,easing:windowMotion.ease})};
function showList(rows){
  const max=Math.max(3,...rows.flatMap(r=>r.slice(2)));
  return '<div class="dataList" role="table"><div class="dataRow head" role="row">'+
    '<span role="columnheader">'+tr('Company','公司')+'</span><span class="plothead" aria-hidden="true"></span>'+
    '<span role="columnheader">'+dateText(example.prior)+'</span><span role="columnheader">'+dateText(example.date)+'</span><span class="delta" role="columnheader">'+tr('Change (pp)','变化（百分点）')+'</span></div>'+
    rows.map(([code,name,a,b])=>{
      const diff=Math.round((b-a)*100)/100, left=a/max*100,right=b/max*100,tone=diff>0?'up':diff<0?'down':'muted';
      return '<div class="dataRow" role="row"><span role="cell"><b>'+name+'</b>'+(code===name?'':'<small>'+code+'</small>')+'</span>'+
        '<span aria-hidden="true" class="dumb '+tone+'" style="--a:'+left+'%;--b:'+right+'%;--left:'+Math.min(left,right)+'%;--width:'+Math.abs(right-left)+'%"><i></i></span>'+
        '<span role="cell" class="muted">'+(a?pct(a):tr('New','新增'))+'</span>'+
        '<span role="cell">'+(b?'<b>'+pct(b)+'</b>':'<span class="gone">'+tr('Exit','退出')+'</span>')+'</span>'+
        '<span class="delta '+tone+'" role="cell">'+(diff>0?'+':'')+diff.toFixed(2).replace('-','−')+'</span></div>'
    }).join('')+'</div>';
}

// A paced replay of one saved run. No live data access or simulated trades.
const frames=[
  ['Prepared market data','准备行情数据'],
  ['Trained the models','训练模型'],
  ['Calculated the positions','计算持仓占比'],
  ['Reviewed SEC filings','复核申报文件'],
  ['Recorded the committee’s views','记录投委会意见']
];
const request=()=>tr('Show me the US stock positions for '+dateText(example.date,true)+', reviewed.',
 '给我 '+dateText(example.date,true)+'的美股持仓，要复核过的。');
const tabs=$$('#tabs button');
const script=$('#script'), play=$('#play'), chat=$('.chat');
const activity=$('#made'), steps=$('#steps');
let timer, paused=false, running=false, t=0, viewed=false;
let delivery=null;
function replayButton(){
 const label=running?(paused?tr('Resume','继续'):tr('Pause','暂停')):tr('Replay request','回放请求');
 play.title=label;play.setAttribute('aria-label',label);
 play.innerHTML='<svg viewBox="0 0 24 24"><path d="'+(running?(paused?'M7 4 19 12 7 20Z':'M8 6v12M16 6v12'):'M4 9a8.5 8.5 0 1 1 1 8M4 3v6h6')+'"/></svg>';
}
function details(show){
 steps.hidden=!show;$('#runSteps').setAttribute('aria-expanded',show);
}
function positionRows(){
 return data.slice(0,5).map(([symbol,name,,weight])=>
  '<div class="holding"><span>'+name+'</span><small>'+symbol+'</small><i><b style="width:'+weight/data[0][3]*100+'%"></b></i><strong>'+pct(weight)+'</strong></div>').join('');
}
function showResult(){
 chat.classList.remove('waiting','typing');$('#example').classList.remove('inFlight','drafting');$('#awaiting').hidden=true;
 details(false);
 steps.innerHTML=frames.map(a=>'<li>'+icon('check')+wording(a)+'</li>').join('');
 $('#question').textContent=request();
 $('#followExchange').hidden=true;
 script.textContent=tr('What happened to the objection on '+cases[current].code+'?',cases[current].code+' 的异议怎么处理了？');
 $('#actionPrompt').setAttribute('aria-label',script.textContent);
 activity.textContent=tr('Research complete','研究已完成');
 $('#resultTitle').textContent=tr(data.length+' holdings. '+example.verdict+'.',
    '共 '+data.length+' 只持仓。'+example.verdict+'。');
 $('.sent span').textContent=tr('I’ve opened the report in your browser.','我把报告打开了。');
 $('.mini').innerHTML=positionRows();
 $('#response').hidden=false;
}
function endReplay(){
 delivery=null;running=false;paused=false;
 replayButton();
}
function finish(animate=false){
 clearTimeout(timer);
 if(delivery){
   for(const motion of delivery)motion.cancel();
   delivery=null;
 }
 if(!animate||reduce.matches){
   showResult();endReplay();return;
 }
 // Keep the transcript still. Fold the checklist before any result is visible.
 const sequence=delivery=[];
 const enter=(el,delay,duration=windowMotion.enter)=>{
   const motion=el.animate([
     {opacity:0,visibility:'hidden',transform:'translateY('+windowMotion.rise+'px)'},
     {opacity:1,visibility:'visible',transform:'translateY(0)'}
   ],{delay,duration,fill:'backwards',easing:windowMotion.enterEase});
   sequence.push(motion);
   return motion;
 };
 function present(){
   if(delivery!==sequence)return;
   showResult();
   enter(activity,0,windowMotion.complete);enter($('.sent'),200);
   enter($('#resultTitle'),windowMotion.titleAt,windowMotion.titleDuration);
   enter($('#response p+p'),windowMotion.noteAt);
   $$('.mini .holding').forEach((row,i)=>{
     const delay=windowMotion.rowAt+i*windowMotion.rowStagger;
     enter(row,delay);
     // Only the metal strip grows. Weight text is always the recorded value.
     sequence.push($('i b',row).animate([
       {transform:'scaleX(0)',transformOrigin:'left center'},
       {transform:'scaleX(1)',transformOrigin:'left center'}
     ],{delay:delay+windowMotion.barOffset,duration:windowMotion.barDuration,fill:'backwards',easing:windowMotion.barEase}));
   });
   enter($('.followup'),windowMotion.linksAt,windowMotion.linksDuration);
   enter(script,windowMotion.promptAt,windowMotion.promptDuration).onfinish=()=>{if(delivery===sequence)endReplay()};
   if(paused)sequence.forEach(m=>m.pause());
 }
 if(steps.hidden){present();return}
 const fold=steps.animate([
   {opacity:1,clipPath:'inset(0 0 0 0)',transform:'translateY(0)'},
   {opacity:0,clipPath:'inset(0 0 100% 0)',transform:'translateY(-6px)'}
 ],{duration:windowMotion.fold,easing:windowMotion.foldEase,fill:'forwards'});
 sequence.push(fold);
 fold.onfinish=()=>{fold.cancel();sequence.shift();present()};
}
reduce.addEventListener('change',()=>{if(reduce.matches&&delivery)finish()});
function tick(){
 if(paused)return;
 if(t<13){
   const s=request();
   $('#question').textContent=s.slice(0,Math.ceil((t+1)*s.length/13));
   script.textContent=tr('Skip to positions','直接查看持仓');
 }else if(t===13){
   chat.classList.remove('typing');$('#example').classList.remove('drafting');$('#question').textContent=request();
   script.textContent=tr('Skip to positions','直接查看持仓');
   details(true);steps.innerHTML='';
 }else if(t<19){
   activity.textContent=tr('Research in progress','研究进行中');
   const task=document.createElement('li');
   task.innerHTML=icon('check')+'<span>'+wording(frames[t-14])+'</span>';
   steps.append(task);reveal(task);
   $('#statusStep').textContent=wording(frames[t-14]);reveal($('#statusStep'))
 }else{return finish(true)}
 const ms=t<12?windowMotion.typeStep:t===12?windowMotion.sendWait:t===13?windowMotion.firstStep:windowMotion.researchStep;
 t++;timer=setTimeout(tick,ms);
}
function startReplay(){
 viewed=true;
 if(activeTab!==0)selectTab(0,false);
 clearTimeout(timer);t=0;paused=false;running=true;
 $('#followExchange').hidden=true;chat.scrollTop=0;details(false);chat.classList.add('waiting','typing');
 $('#example').classList.add('inFlight','drafting');$('#awaiting').hidden=false;
 $('#statusStep').textContent=tr('Waiting for the request','等待研究请求');
 $('#actionPrompt').setAttribute('aria-label',tr('Skip to positions','直接查看持仓'));
 $('#response').hidden=true;activity.textContent=tr('Preparing…','正在准备…');
 replayButton();tick();
}
$('#actionPrompt').onclick=()=>{
 if(running&&$('#example').classList.contains('inFlight')){finish();return}
 const row=cases[current];
 const q=script.textContent;
 selectTab(3,false);
 feature(current,true);
 details(false);
 $('#followExchange').hidden=false;
 $('.quoted').textContent=q;
 $('.actorReply').textContent=
  tr('I found the decision for '+row.code+' in the report: '+example.outcome.toLowerCase()+'. The recorded weight is '+pct(row.weight)+'.',
     '我查了 '+row.code+' 的复核记录。报告写的是「'+example.outcome+'」，记录的占比是 '+pct(row.weight)+'。');
 reveal($('.quoted'));reveal($('.actorReply'));
 $('.progress').scrollTop=$('.progress').scrollHeight
};
play.onclick=()=>{
 if(!running)return startReplay();
 paused=!paused;clearTimeout(timer);
 if(delivery)delivery.forEach(m=>{if(m.playState!=='finished')paused?m.pause():m.play()});
 else if(!paused)tick();
 replayButton()
};
$('#runSteps').onclick=()=>{
 const open=steps.hidden;
 if(delivery)finish();
 details(open);
};
$$('[data-play]').forEach(el=>el.onclick=()=>running?finish():startReplay());
function selectTab(i,focus=false){
 if(running)finish(false);
 activeTab=i;
 tabs.forEach((btn,j)=>{
  const section=document.getElementById(btn.getAttribute('aria-controls'));
  btn.setAttribute('aria-selected',j===i);btn.tabIndex=i===j?0:-1;
  section.hidden=i!==j;
  if(i===j){
    section.scrollTop=0;
    if(focus){btn.focus({preventScroll:true});reveal(section)}
  }
 });
 play.hidden=i!==0;
 if(i===1)paint();
}
function feature(i,animate=true){
 if(i!==current)$('#followExchange').hidden=true;
 current=(i+cases.length)%cases.length;
 const row=cases[current], [label,href]=row.ref;
 if(!running){script.textContent=tr('What happened to the objection on '+row.code+'?',row.code+' 的异议怎么处理了？');$('#actionPrompt').setAttribute('aria-label',script.textContent)}
 $$('[data-issue]').forEach(el=>el.setAttribute('aria-pressed',+el.dataset.issue===current));
 const link='<a class="textlink sec" href="'+href+'" target="_blank" rel="noreferrer">'+icon('file')+'SEC '+label+icon('out')+'</a>';
 const fact='<h3>'+row.title+'</h3><p>'+row.source+'</p>'+link;
 $('#evidence').innerHTML='<div class="identity"><b>'+row.name+'</b><small>'+row.code+'</small></div>'+fact;
 $('#fixedWeight').textContent=pct(row.weight);
 $('#fixedVote').textContent=row.vote;
 $('#fixedResult').textContent=example.outcome;
 $('#detail').innerHTML='<div class="companyTitle"><b>'+row.name+'</b><span>'+(row.previous?pct(row.previous):tr('New','新增'))+icon('arrow')+pct(row.weight)+'</span></div>'+
    '<div class="vote"><small>'+tr('Committee','投委会')+'</small><p>'+row.vote+'</p></div>'+
    '<div class="vote"><small>'+tr('Decision','处理结果')+'</small><p class="gold">'+example.outcome+'</p></div>'+
    '<div class="vote"><small>'+tr('Related filing','相关申报文件')+'</small><p>'+row.source+'<br>'+link+'</p></div>';
 if(animate){reveal($('#detail'));reveal($('#evidence'));reveal($('#timeline'))}
}
function locale(){
  chooseExample();current=0;hot=-1;
  html.lang=chinese?'zh-CN':'en';
  document.title=tr('AlphaLattice — Portfolio research, in one request','AlphaLattice — 一句话，从研究到持仓');
  $$('[data-t]').forEach(e=>{e.textContent=chinese?zh[e.dataset.t]:original.get(e.dataset.t)});
  $('#newIn').innerHTML=tr('New in <span class="num">0.2.16</span>','<span class="num">0.2.16</span> 新版');
  $('#lang').textContent=tr('中文','EN');$('#lang').lang=tr('zh-CN','en');
  const aria=(q,a,c)=>$(q).setAttribute('aria-label',tr(a,c));
  aria('#burger','Menu','菜单');aria('#reportModal','Example report','示例报告');aria('#tabs','Report sections','报告各项');
  aria('#collapse','Hide sidebar','收起侧栏');aria('#restore','Show sidebar','展开侧栏');
  aria('#metal','Holdings by weight. Use left or right to read.','持仓占比，按左右键查看');
  aria('#closeModal','Close','关闭');aria('#navlinks','Main','导航');aria('.footTop nav','Resources','资源');
  aria('#example','Replay of a saved request','已完成研究的回放');
  displayFacts();
  $('.count').textContent=data.length;
  $('#companies').innerHTML=$('#proofNames').innerHTML=cases.map((r,i)=>'<button data-issue="'+i+'" aria-label="'+r.name+'">'+r.code+'</button>').join('');
  $('#largestRows').innerHTML=showList(data);
  $('#moves').innerHTML=showList(example.changes);
  renderStart();
  steps.innerHTML=frames.map(a=>'<li>'+icon('check')+wording(a)+'</li>').join('');
  selectTab(activeTab);
  finish(false);feature(current,false);
}
const menu=on=>{$('#burger').setAttribute('aria-expanded',on);$('.nav').classList.toggle('show',on)};
$('#burger').onclick=()=>menu(!$('.nav').classList.contains('show'));
$('#lang').onclick=()=>{
  chinese=!chinese;
  const u=new URL(location.href);
  if(chinese)u.searchParams.set('lang','zh');else u.searchParams.delete('lang');
  try{history.replaceState(null,'',u)}catch{}
  locale()
};
for(const btn of [$('#collapse'),$('#restore')])btn.onclick=()=>{
 const compact=$('#example').classList.toggle('compact');
 $('#collapse').setAttribute('aria-expanded',!compact);
 $(compact?'#restore':'#collapse').focus({preventScroll:true});
};
document.addEventListener('click',e=>{
 if(!e.target.closest('#burger'))menu(false);
 const choose=e.target.closest('[data-issue]'),next=e.target.closest('[data-switch]');
 if(choose)feature(+choose.dataset.issue);
 if(next){selectTab(+next.dataset.switch,true);if($('#example').getBoundingClientRect().top<62)$('#example').scrollIntoView({block:'start'})}
});
tabs.forEach((el,i)=>el.onclick=()=>selectTab(i,true));
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&$('.nav').classList.contains('show')){menu(false);$('#burger').focus()}
 const n={ArrowRight:1,ArrowDown:1,ArrowLeft:-1,ArrowUp:-1}[e.key];
 if(e.target.closest('#tabs')){
  if(n||['Home','End'].includes(e.key)){
   e.preventDefault();selectTab(n?(activeTab+n+tabs.length)%tabs.length:e.key==='Home'?0:tabs.length-1,true)
  }
 }else if(n&&e.target.matches('[data-issue]')){
  e.preventDefault();feature(current+n);e.target.parentElement.children[current].focus({preventScroll:true})
 }
});
const dlg=$('#reportModal');
let opener;
$('#openExample').onclick=$('#expand').onclick=event=>{
  opener=event.currentTarget;
  const frame=document.createElement('iframe');
  frame.title=tr('Example report','示例报告');
  frame.src=chinese?'example/report-zh.html':'example/report-en.html';
  frame.setAttribute('referrerpolicy','no-referrer');
  $('#viewer').replaceChildren(frame);
  dlg.showModal();$('#closeModal').focus({preventScroll:true})
};
$('#closeModal').onclick=()=>dlg.close();
dlg.addEventListener('click',e=>{if(e.target===dlg)dlg.close()});
dlg.addEventListener('close',()=>{$('#viewer').replaceChildren();opener?.focus({preventScroll:true})});
// #start follows the README. Its first-run date is independent of the featured report.
const firstUseDate='2026-12-22';
const setup=$('#start'), appSwitch=$('.appSwitch',setup);
const copyButtons=$$('[data-copy]',setup), copyState=$('#copyState');
let copyTimer,copyVersion=0;
const messageNumber=button=>$$('[data-copy]',button.closest('.messages')).indexOf(button)+1;
function setCopyLabel(button,copied){
  const step=messageNumber(button);
  $('use',button).setAttribute('href',copied?'#check':'#copyIcon');
  $('span',button).textContent=copied?tr('Copied','已复制'):tr('Copy','复制');
  button.setAttribute('aria-label',tr('Copy message '+step,'复制第 '+step+' 条消息'));
  button.classList.toggle('copied',copied);
}
function clearCopy(){
  clearTimeout(copyTimer);
  copyVersion++;
  copyState.textContent='';
  copyButtons.forEach(button=>setCopyLabel(button,false));
}
function renderStart(){
  const claude=$('input:checked',appSwitch).value==='claude';
  const date=chinese?dateText(firstUseDate,true):new Intl.DateTimeFormat('en-US',{
    year:'numeric',month:'long',day:'numeric',timeZone:'UTC'
  }).format(new Date(firstUseDate+'T00:00:00Z'));
  // Wrap at the project name and date without inserting characters into the copied string.
  const keep=text=>{
    const span=document.createElement('span');
    span.className='keep';span.textContent=text;return span;
  };
  const project=$('#installPlugin .keep:last-child').textContent;
  const request=()=>[tr('Positions for ','给我 '),keep(date),tr(', reviewed.','的持仓，要复核过的。')];
  $('#ask').replaceChildren(tr('Set up AlphaLattice in this folder as "For AI agents" in the README of ','按 '),
    keep('https://github.com/'),keep(project),tr(' says.',' 的 README 里 "For AI agents" 一节，在这个文件夹里装好 AlphaLattice。'));
  $('#codexRequest').replaceChildren(...request());
  $('#claudeRequest').replaceChildren(...request());
  appSwitch.setAttribute('aria-label',tr('Choose an app','选择应用'));
  $('#startHeading').textContent=claude?tr('Install the plugin, then ask.','先装插件，再提问。'):tr('Install, then ask.','先安装，再提问。');
  $('#codexGuide').setAttribute('aria-hidden',claude);
  $('#claudeGuide').setAttribute('aria-hidden',!claude);
  $('#codexStart').hidden=claude;
  $('#claudeStart').hidden=!claude;
  clearCopy();
}
appSwitch.addEventListener('change',renderStart);
copyButtons.forEach(button=>button.onclick=async()=>{
  clearCopy();
  const version=copyVersion;
  const el=document.getElementById(button.dataset.copy);
  let ok=false;
  try{await navigator.clipboard.writeText(el.textContent);ok=true}catch{
    if(version!==copyVersion)return;
    const range=document.createRange(),selection=getSelection();
    range.selectNodeContents(el);selection.removeAllRanges();selection.addRange(range);
    try{ok=document.execCommand('copy')}catch{}
    if(ok)selection.removeAllRanges();
  }
  if(version!==copyVersion)return;
  if(!ok){
    copyState.textContent=tr('Message selected. Use your device’s Copy command.','已选中这条消息，请使用系统的复制功能。');
    return;
  }
  const step=messageNumber(button);
  setCopyLabel(button,true);
  copyState.textContent=tr('Message '+step+' copied.','已复制第 '+step+' 条消息。');
  copyTimer=setTimeout(clearCopy,1900);
});

// The chart lives only in Holdings. Each blade represents one recorded weight.
const plot=$('#metal');
let hot=-1;
function paint(){
 const w=plot.clientWidth,h=plot.clientHeight;
 if(!w||!h)return;
 const dpr=Math.min(3,devicePixelRatio||1),ctx=plot.getContext('2d');
 plot.width=Math.round(w*dpr);plot.height=Math.round(h*dpr);
 ctx.setTransform(dpr,0,0,dpr,0,0);
 const step=w/data.length;
 data.forEach(([ticker,,,v],i)=>{
  const x=Math.round(i*step), y=Math.round(h-5-(h-15)*v/data[0][3]);
  const width=Math.max(1,Math.round((i+1)*step)-x-1), on=hot===i;
  const g=ctx.createLinearGradient(0,y,0,h);
  g.addColorStop(0,on?'#ffe3b4':'#dfdfd9');g.addColorStop(1,on?'#c47a24':'#686d69');
  ctx.fillStyle=g;ctx.fillRect(x,y,width,h-y-5);
  ctx.fillStyle=on?'#ffe1a4':'#fffffbb0';ctx.fillRect(x,y,width,1);
  if(width>=3){ctx.fillStyle='#0003';ctx.fillRect(x+width-1,y+1,1,h-y-6)}
  if(width>=4){
    ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x+1,y-3);ctx.lineTo(x+width+1,y-3);ctx.lineTo(x+width,y);
    ctx.fillStyle=on?'#ffd393':'#eeeeeb';ctx.fill()
  }
 });
 $('#readout').textContent=hot<0?data.length+tr(' holdings',' 只持仓'):data[hot][0]+'  '+pct(data[hot][3]);
}
function pointAt(e){
 const r=plot.getBoundingClientRect();
 const idx=Math.min(data.length-1,Math.max(0,Math.floor((e.clientX-r.left)/r.width*data.length)));
 if(hot!==idx){hot=idx;paint()}
}
plot.addEventListener('pointermove',pointAt);plot.addEventListener('pointerdown',pointAt);
plot.onpointerleave=e=>{if(e.pointerType==='mouse'){hot=-1;paint()}};
plot.onkeydown=e=>{
 if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){
  e.preventDefault();hot=Math.min(data.length-1,Math.max(0,e.key==='Home'?0:e.key==='End'?data.length-1:hot+(e.key==='ArrowRight'?1:-1)));paint();
 }
};
new ResizeObserver(paint).observe(plot);
locale();
// README links enter the same recorded example at the named section.
function openLinkedSection(){
 const key=location.hash.slice(1);
 if(!['report','holdings','review','filing'].includes(key))return;
 viewed=true;
 if(key==='report'){if(!dlg.open)$('#openExample').click();return}
 if(key==='filing'){document.getElementById('process').scrollIntoView({block:'start'});return}
 selectTab(key==='holdings'?1:3);
 $('#example').scrollIntoView({block:'start'});
}
addEventListener('hashchange',openLinkedSection);
if(location.hash)openLinkedSection();
if(!reduce.matches){
 const seen=new IntersectionObserver(([entry])=>{
  if(!entry.isIntersecting)return;
  seen.disconnect();
  if(!viewed&&!activeTab&&!running&&!document.location.hash)startReplay()
 },{threshold:.34});
 seen.observe($('#example'));
}
// A low-resolution, procedurally lit field behind the instrument. The two
// moving planes are composited by the browser. No continuous canvas loop.
function atmosphere(){
 const surface=$('#atmosphere'),ctx=surface.getContext('2d');
 const W=surface.width=880,H=surface.height=560;
 const data=ctx.createImageData(W,H),pixels=data.data;
 let seed=397;
 const grid=Float32Array.from({length:65536},()=>((seed=seed*16807%2147483647)/2147483647)-.5);
 const mix=(a,b,u)=>a+(b-a)*u, smooth=x=>x*x*(3-2*x);
 function wave(x,y){
  const u=Math.floor(x),v=Math.floor(y),a=smooth(x-u),b=smooth(y-v),off=(u+v*256)&65535;
  return mix(mix(grid[off],grid[(off+1)&65535],a),mix(grid[(off+256)&65535],grid[(off+257)&65535],a),b)
 }
 const bell=x=>Math.exp(-x*x);
 for(let i=0;i<W*H;i++){
  const x=i%W/W,y=Math.floor(i/W)/H;
  let f=wave(x*3+10,y*3.6)*.6+wave(x*8,y*7)*.22+wave(22*x,14*y)*.06;
  let cloud=wave(x*5+1,y*4+2)*.48+wave(x*14,y*12+1)*.22+wave(31*x,y*26)*.065;
  const l=.53-.38*x+.08*Math.sin(.3+4.75*x)+.13*f;
  const a=bell((y-l)/.32)*bell((x-.55)/.70)*(1+.56*cloud),
    b=bell((y-l-.06)/(.085+.085*x))*bell((x-.79)/.35)*(1+cloud),
    c=bell((y-.42-x*.33+.065*f)/(.057+x*.11))*bell((x-.16)/.35)*(1+.65*f),
    e=bell((y-.32-.36*x+.26*f)/.16)*bell((x-.18)/.48),
    r=bell((y-.66+.08*x+.075*f)/.19)*bell((x-.7)/.5)*(1+.66*cloud);
  const low=(.32+.75*a)*(.7+.3*bell((y-.25)/.4)), shade=bell((x-.52)/.34)*bell((y-.265)/.22);
  const grain=grid[(i*13+(i%W)*9)&65535]*3;
  const ambient=12+15*low+5*f+5*cloud+grain;
  pixels[4*i]  =ambient+(24*a+62*b+95*c+28*e+25*r)*(1-.55*shade);
  pixels[4*i+1]=ambient+(52*a+74*b+87*c+43*e+31*r)*(1-.51*shade);
  pixels[4*i+2]=ambient+(66*a+90*b+84*c+49*e+36*r)*(1-.51*shade);
  pixels[4*i+3]=255
 }
 ctx.putImageData(data,0,0);
}
atmosphere();
function syncNav(){
  $('.nav').classList.toggle('pinned',window.scrollY>Math.min(350,$('#example').offsetTop-70));
}
addEventListener('scroll',syncNav,{passive:true});
syncNav();
if(!reduce.matches&&'IntersectionObserver' in window){
 const enter=new IntersectionObserver(items=>items.forEach(item=>{
  if(!item.isIntersecting)return;
  item.target.classList.add('seen');enter.unobserve(item.target)
 }),{threshold:.08});
 $$('.chapter,.proof,.prompt,.measures,.startTop').forEach(x=>{
  x.classList.add('rise');enter.observe(x)
 })
}

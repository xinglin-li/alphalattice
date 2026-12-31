// One small day of the running strategy, in the shape the Host answers it (`/api/workbench/today`), and the library that
// lists its days (`/api/workbench/record`) with what each came to (`/api/workbench/history`). The harnesses of the pages that draw a day share it.
const BOOK='task-1';
const line=(...points)=>points.map(([date,ours,index])=>({date,ours,index}));
const share=value=>value===null?null:value.toFixed(2)+'%';
/* A holding by its weights in percent; null is a side it was not held on. */
const holding=(ticker,name,was,held,move,sector,level='quiet',reason='',ranks='')=>({ticker,name,sector,level,reason,ranks,move,before:share(was),now:share(held)||'0.00%',was:was||0,held:held||0,points:(held||0)-(was||0),line:'',why:'',unpriced:'',top:false,marked:false});
const HOLDINGS=[
  holding('TXN','Texas Instruments',2.00,2.50,'increased','Technology','minor','No. 4 by reversal','momentum 3 \u00b7 reversal 4'),holding('ADI','Analog Devices',1.95,1.45,'reduced','Technology','watch','No. 74 by momentum','reversal 12'),
  holding('VLO','Valero Energy',1.40,1.40,'kept','Energy','quiet','','reversal 15'),holding('CCL','Carnival',null,0.51,'opened','Consumer Cyclical','missed','No. 29 by reversal','reversal 29'),holding('DIS','Walt Disney',null,0.50,'opened','Communication Services','quiet','No. 12 by momentum','momentum 12'),
  holding('ORCL','Oracle',0.52,null,'exited','Technology','','No reversal score'),
];
const WATCHED={ticker:'ADI',tickers:['ADI'],name:'Analog Devices',share:'1.45%',form:'10-K',filed:'2026-11-24',against:0,said:[],line:'The 10-K says a tax case could materially affect earnings',
  risks:[{title:'The 10-K says a tax case could materially affect earnings',why:'It is one of the largest holdings.',next:'Read the next filing.',quote:{text:'Should the IRS ultimately prevail',address:'https://www.sec.gov/adi',form:'10-K',filed:'2026-11-24'}}]};
const RAN={status:'TODAY',date:'2026-12-23',days:['2026-12-23','2026-12-22','2026-12-21'],latest:true,newer:null,running:true,strategy:'Trend Rebound',book_task_id:BOOK,earlier_update:null,
  selector:{update_task_id:'update-23',update_publication_hash:'hash-23',position_basis:'CONDITIONAL_ESTIMATE'},reviewed:{publication:'review-23',at:'2026-12-23T03:13:35Z'},review:'DELIVERED',verdict:{words:'Passed, with reservations',tone:'good'},late:[],notices:[],waits:'',
  result:{day:'2026-12-22',ours:'+0.8%',index:'\u22120.6%',excess:'+1.4%',total:{ours:'+1.2%',index:'+0.2%'},names:['Portfolio','S&P 500'],line:line(['2026-12-20',0,0],['2026-12-21',0.004,0.008],['2026-12-22',0.012,0.002]),
    days:[{date:'2026-12-18',ours:'+0.2%',index:'0.0%',excess:'+0.2%'},{date:'2026-12-21',ours:'+0.4%',index:'+0.8%',excess:'\u22120.4%'},{date:'2026-12-22',ours:'+0.8%',index:'\u22120.6%',excess:'+1.4%'}]},
  compared:{session:'12-22',words:'Last close 12-22'},counts:{before:4,held:5,net:1,opened:2,increased:1,reduced:1,exited:1},top:{before:'5.9%',now:'6.4%',count:10,points:'+0.5'},
  moved:{turnover:'1.3%',opened:'+1.0%',increased:'+0.5%',reduced:'\u22120.5%',exited:'\u22120.5%',across:'15.9%'},picked:'2026-12-22',rule:{in:'Entered the top 35',out:'Left the top 70',trades:'1/3 a day'},
  holdings:HOLDINGS,sectors:[{sector:'Technology',held:62.1,share:'62.1%',was:76.2,before:'76.2%',change:'\u221214.1',listed:'17.7%',of_list:17.7,over:'+44.4',gap:44.4},{sector:'Energy',held:22.0,share:'22.0%',was:23.8,before:'23.8%',change:'\u22121.8',listed:'4.3%',of_list:4.3,over:'+17.7',gap:17.7},{sector:'',held:15.9,share:'15.9%',was:0,before:'0.0%',change:'+15.9',listed:'1.6%',of_list:1.6,over:'+14.3',gap:14.3},{sector:'Financial Services',held:0,share:'0.0%',was:0,before:'0.0%',change:'0.0',listed:'14.3%',of_list:14.3,over:'\u221214.3',gap:-14.3}],
  apart:{over:'76.4%',most:'Technology',least:'Financial Services'},
  reviewed_as:{companies:[WATCHED],levels:[{level:'watch',count:1,share:'1.45%'},{level:'minor',count:1,share:'2.50%'},{level:'calm',count:0,share:'0.00%'},{level:'quiet',count:2,share:'1.90%'},{level:'missed',count:1,share:'0.51%'}],partly:{count:1,share:'0.51%'},said:'The tax case is the main risk.'}};
const PASSED={word:'passed_limited',slots:{},tone:'good'};
const did=(update,counts,net,verdict=PASSED)=>({day:'2026-12-'+update.slice(-2),book:BOOK,update,counts,net,verdict,watched:1,waits:null,unreadable:null});
const DAYS={
  'update-23':did('update-23',{before:4,held:5,net:1,opened:2,increased:1,reduced:1,exited:1},null),
  'update-22':did('update-22',{before:4,held:4,net:0,opened:0,increased:0,reduced:0,exited:0},0.008),
  'update-21':did('update-21',{before:null,held:4,net:null,opened:0,increased:0,reduced:0,exited:0},0.004),
};
/* A work of the library, finished at `at`, and one that brought the positions up to a day. */
const work=(id,at,more)=>({id,source:'goal',kind:'research',title:id,asked:null,conclusion:null,outcome:'ACHIEVED',state:'finished',why:null,word:'none',tries:0,passed:0,opened_at:at,moved_at:at,finished_at:at,strategy:null,session:null,update:null,session_work:null,first_use:false,...more});
const RECORD={status:'RECORD',total:3,counts:{research:0,backtest:0,factor:0,day:3},next:null,entries:Object.values(DAYS).map(({day,update})=>work('goal-'+update,day+'T03:20:00Z',{kind:'day',update,session:day}))};
/* What was done a day over two weeks, by kind, the last of them today. */
const DONE={status:'DONE',days:Array.from({length:14},(_,i)=>({date:`2026-12-${10+i}`,counts:{day:i%2,research:0,backtest:i===12?3:0,factor:0,model:i===13?1:0}}))};
/* The answer about a strategy at work (`/api/strategy/watch`): one that does as its history did, with four of its days told; below its
 * history from the second of them; with too few days, or none that counts yet; and one that cannot be read. */
const RUNS_AS='trend_rebound',COURSE=[['2026-12-16',0.004,-0.01,0.012,0],['2026-12-17',-0.01,-0.014,0.016,-0.01],['2026-12-18',-0.02,-0.017,0.02,-0.02],['2026-12-21',-0.031,-0.02,0.024,-0.018]].map(([day,excess,low,high,fall])=>({day,excess,usual:{low,middle:0.002,high},fall,below:null}));
const IN_LINE={strategy_package_id:RUNS_AS,runs:'blake3:runs',began:'2026-11-16',benchmark:'SP500_WITH_DIVIDENDS',history:{first:'2024-04-01',last:'2026-11-13',sessions:660},days:{counted:24,needed:20,last:'2026-12-21',not_counted:{}},state:'USUAL',below_since:null,since_work:{excess:-0.031,usual:COURSE[3].usual},last_month:{excess:0.013,usual:{low:-0.03,middle:0.009,high:0.05},days:21,from:'2026-11-20'},fall:{now:-0.018,deepest_of_history:-0.252},alarm:{sum:2.1,bar:16,spoke_on:null},course:COURSE};
const BELOW={...IN_LINE,state:'BELOW_ITS_HISTORY',below_since:'2026-12-17',warning:{recent_range:'Within its usual range.'},alarm:{sum:17,bar:16,spoke_on:'2026-12-18'}},bare=one=>one&&{...one,usual:null};
const FEW={...IN_LINE,state:'TOO_FEW_DAYS',alarm:null,days:{...IN_LINE.days,counted:4},since_work:bare(IN_LINE.since_work),last_month:{...bare(IN_LINE.last_month),days:4},course:COURSE.map(bare)};
const FIRST={...FEW,days:{...FEW.days,counted:1,last:'2026-12-16'},since_work:bare({excess:0.004}),last_month:{...bare(IN_LINE.last_month),excess:0.004,days:1,from:'2026-12-16'},fall:{...IN_LINE.fall,now:0},course:COURSE.slice(0,1).map(bare)};
const NO_DAY={...FEW,days:{counted:0,needed:20,last:null,not_counted:{BACKFILLED:2,NO_BENCHMARK:1,NO_REVIEW:3,OUTCOME_NOT_YET_SETTLED:1}},since_work:null,last_month:null,fall:{...IN_LINE.fall,now:null},course:[]};
const UNREAD={strategy_package_id:RUNS_AS,runs:'blake3:runs',began:'2026-11-16',state:'NOT_READABLE',reason:{failure_code:'strategy_watch.history_missing',detail:'The history this strategy was put to work on is no longer in the workspace.',next_action:'RUN_THE_STRATEGY_BOOK_AGAIN_AND_PUT_IT_TO_WORK'}};
/* What the route says of `all` at work: each without its days, or the one named with them. */
const watched=(url,all)=>{const named=new URLSearchParams(url.split('?')[1]||'').get('strategy_package_id');return {status:'WATCHED',strategies:all.filter(one=>!named||one.strategy_package_id===named).map(one=>named?one:Object.fromEntries(Object.entries(one).filter(([key])=>key!=='course')))};};
/* What the Host says of them: the list, how many a day, or the days a page names. */
const recorded=(url,record=RECORD,days=DAYS,done=DONE)=>url.startsWith('/api/strategy/watch')?watched(url,[IN_LINE]):url.startsWith('/api/workbench/record?done=')?done:url.startsWith('/api/workbench/record')?record:url.startsWith('/api/workbench/history?')?{status:'DAYS',days:Object.fromEntries(new URLSearchParams(url.split('?')[1]).getAll('day').map(one=>[one,days[one]]))}:url.startsWith('/api/workbench/companies')?COMPANIES:null;
/* A page's words, without its pictures and what a template holds for the frame. */
const words=markup=>String(markup).replace(/<template[^]*?<\/template>|<svg[^]*?<\/svg>/g,' ').replace(/<[^>]*>/g,' ').replace(/&#39;/g,"'").replace(/&quot;/g,'"').replace(/&amp;/g,'&').replace(/\s+/g,' ').replace(/ (?=[,\uff0c])/g,'').trim();
/* The rows of one table (`DataTable`), each its cells' words as a wide page has them. */
function rowsOf(markup,table) {
  const one=(String(markup).split(`data-table="${table}"`)[1]?.split('</section>')[0]||'').replace(/<span class="table-under is-narrow[^>]*>[^]*?<\/span>/g,'');
  return one.split('<tr data-key=').slice(1).map(row=>row.split('</tr>')[0].split(/<td[^>]*>/).slice(1).map(words)).map(cells=>one.includes('class="is-box"')?cells.slice(1):cells);
}
/* The figures of a page's strip, each its name, its value and the note under it. */
const figuresOf=markup=>String(markup).split(/<dl class="page-strip[^"]*"/)[1].split('</dl>')[0].split('<dt').slice(1).map(one=>[one.split('</dt>')[0],...one.split(/<dd[^>]*>/).slice(1).map(part=>part.split('</dd>')[0])].map((part,i)=>words(i?part:part.replace(/^[^>]*>/,''))));
/* One company of the day opened, in the shape its own read answers it (`/api/workbench/company`), and the day's review of it
 * (`/api/workbench/review`). */
const COMPANY={status:'COMPANY',id:'ADI',ticker:'ADI',date:'2026-12-23',days:['2026-12-17','2026-12-18','2026-12-21','2026-12-22','2026-12-23'],close:[100,102,104,103,101.5],index:{name:'S&P 500',close:[500,505,510,500,505]},lived_said:'Held for real from Dec 21',
  figures:[{key:'risk',name:'Share of risk',value:'2.1%',note:'',tone:'',tip:'Its part of the day\'s risk'},{key:'year',name:'Past year',value:'+22.7%',note:'S&P 14.7%',tone:'gain',tip:''},{key:'held',name:'Held for',value:'3 days',note:'',tone:'',tip:''},{key:'since',name:'Since entry',value:'\u22122.4%',note:'from Dec 21',tone:'loss',tip:''}],
  rounds:{mean:'+0.8%',note:'each on average; 1 of 2 rose',rows:[{from:'2026-12-21',to:'',days:3,most:'1.95%',came:-0.024,said:'\u22122.4%',in:'No. 28 by momentum',out:''},{from:'2026-09-01',to:'2026-09-10',days:7,most:'0.50%',came:0.04,said:'+4.0%',in:'No. 3 by reversal',out:'Past No. 100 by momentum'}]},
  places:{rows:[{key:'momentum',name:'momentum',was:28,now:74,of:100},{key:'reversal',name:'reversal',was:9,now:null,of:517}],in:35,out:70,of:517},said:'momentum fell from No. 28 to No. 74, out of the top 70, so 1 of its 3 parts lets it go',
  peers:{names:['Analog Devices','Technology','S&P 500'],rows:[{name:'Past month',values:['+3.2%','+1.1%','\u22120.9%']},{name:'Past year',values:['+22.7%','','+14.7%']}]},
  facts:[{name:'Ticker',value:'ADI',note:''},{name:'Industry',value:'Technology',note:''},{name:'Entered on',value:'2026-12-21',note:''},{name:'Annual volatility',value:'31%',note:''}]};
const REVIEW={status:'REVIEW',holdings:[{ticker:'ADI',entity:'ADI',level:'watch',found:[{words:'Net sales rose 12%',topic:'OPERATIONS_SUPPLY',eases:true,passages:['words-b']}]},{ticker:'VLO',entity:'VLO',level:'quiet',found:[]}],
  risks:[{id:'risk-a',tickers:['ADI'],title:'A tax case could affect earnings',serious:true,passages:['words-a']}],
  filings:{ADI:[{accession:'a-1',form:'10-K',filed:'2026-11-24',address:'https://www.sec.gov/adi-10k',passages:[{id:'words-a',text:''}],unread:null},{accession:'a-2',form:'8-K',filed:'2026-12-02',address:'https://www.sec.gov/adi-8k',passages:[{id:'words-b',text:''}],unread:null},{accession:'a-3',form:'8-K',filed:'2026-12-09',address:'https://www.sec.gov/adi-8k2',passages:[],unread:null}]},
  turns:{ADI:[{id:'said-a',member:'CRO',kind:'STANCE',position:'OBJECT',outcome:null,under:null,words:'The tax case is not priced',whole:'',marks:{},at:'2026-12-23T03:00:00Z'},{id:'said-b',member:'ALPHA',kind:'REPLY',position:null,outcome:null,under:'said-a',words:'It is small',whole:'',marks:{},at:'2026-12-23T03:01:00Z'},{id:'said-c',member:'RISK',kind:'STANCE',position:'RESERVE',outcome:null,under:null,words:'',whole:'On the book',marks:{},at:'2026-12-23T03:02:00Z'}]}};
/* Every company of the day at once, and the last days its book changed (`/api/workbench/companies`). */
const COMPANIES={status:'COMPANIES',date:'2026-12-23',days:COMPANY.days,in:35,out:70,risk:{day:'1.39%',year:'22.1%',market:'95%',as_of:'2026-12-22'},moves:[{date:'2026-12-23',opened:2,increased:1,reduced:1,exited:1,turnover:'1.3%',lived:true},{date:'2026-12-18',opened:0,increased:3,reduced:0,exited:0,turnover:'0.9%',lived:false}],
  rows:HOLDINGS.map(row=>({id:'listing-'+row.ticker.toLowerCase(),ticker:row.ticker,name:row.name,sector:row.sector,close:[100,102,null,104,103],before:row.was,now:row.held,ranks:[{key:'momentum',name:'momentum',rank:12}],said:row.held?'No. 12 by momentum, into the top 35':'It has no reversal score',risk:row.held?1.2:null}))};
module.exports={RUNS_AS,IN_LINE,BELOW,FEW,FIRST,NO_DAY,UNREAD,watched,COMPANY,COMPANIES,REVIEW,DONE,figuresOf,BOOK,RAN,DAYS,RECORD,work,recorded,HOLDINGS,WATCHED,line,words,rowsOf};

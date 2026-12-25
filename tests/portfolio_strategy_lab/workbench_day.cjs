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
  selector:{update_task_id:'update-23',update_publication_hash:'hash-23',position_basis:'CONDITIONAL_ESTIMATE'},reviewed:{publication:'review-23',at:'2026-12-23T03:13:35Z'},review:'DELIVERED',verdict:{words:'Passed, with limits',tone:'good'},late:[],notices:[],waits:'',
  result:{day:'2026-12-22',ours:'+0.8%',index:'\u22120.6%',excess:'+1.4%',total:{ours:'+1.2%',index:'+0.2%'},names:['Portfolio','S&P 500'],line:line(['2026-12-20',0,0],['2026-12-21',0.004,0.008],['2026-12-22',0.012,0.002]),
    days:[{date:'2026-12-18',ours:'+0.2%',index:'0.0%',excess:'+0.2%'},{date:'2026-12-21',ours:'+0.4%',index:'+0.8%',excess:'\u22120.4%'},{date:'2026-12-22',ours:'+0.8%',index:'\u22120.6%',excess:'+1.4%'}]},
  compared:{session:'12-22',words:'Last close 12-22'},counts:{before:4,held:5,net:1,opened:2,increased:1,reduced:1,exited:1},top:{before:'5.9%',now:'6.4%',count:10,points:'+0.5'},
  moved:{turnover:'1.3%',opened:'+1.0%',increased:'+0.5%',reduced:'\u22120.5%',exited:'\u22120.5%',across:'15.9%'},picked:'2026-12-22',rule:{in:'Into the top 35',out:'Out of the top 70',trades:'1/3 a day'},
  holdings:HOLDINGS,sectors:[{sector:'Technology',held:62.1,share:'62.1%',was:76.2,before:'76.2%',change:'\u221214.1',listed:'17.7%',of_list:17.7},{sector:'Energy',held:22.0,share:'22.0%',was:23.8,before:'23.8%',change:'\u22121.8',listed:'4.3%',of_list:4.3},{sector:'',held:15.9,share:'15.9%',was:0,before:'0.0%',change:'+15.9',listed:'',of_list:0}],
  leading:{count:3,now:'84.1%',before:'100.0%'},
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
/* What the Host says of them: the list, or the days a page names. */
const recorded=(url,record=RECORD,days=DAYS)=>url.startsWith('/api/workbench/record')?record:url.startsWith('/api/workbench/history?')?{status:'DAYS',days:Object.fromEntries(new URLSearchParams(url.split('?')[1]).getAll('day').map(one=>[one,days[one]]))}:null;
/* A page's words, without its pictures and what a template holds for the frame. */
const words=markup=>String(markup).replace(/<template[^]*?<\/template>|<svg[^]*?<\/svg>/g,' ').replace(/<[^>]*>/g,' ').replace(/&#39;/g,"'").replace(/&quot;/g,'"').replace(/&amp;/g,'&').replace(/\s+/g,' ').trim();
/* The rows of one table (`DataTable`), each its cells' words. */
function rowsOf(markup,table) {
  const one=String(markup).split(`data-table="${table}"`)[1]?.split('</section>')[0]||'';
  return one.split('<tr data-key=').slice(1).map(row=>row.split('</tr>')[0].split(/<td[^>]*>/).slice(1).map(words)).map(cells=>one.includes('class="is-box"')?cells.slice(1):cells);
}
/* The figures of a page's strip, each its name, its value and the note under it. */
const figuresOf=markup=>String(markup).split('<dl class="page-strip"')[1].split('</dl>')[0].split('<dt').slice(1).map(one=>[one.split('</dt>')[0],...one.split(/<dd[^>]*>/).slice(1).map(part=>part.split('</dd>')[0])].map((part,i)=>words(i?part:part.replace(/^[^>]*>/,''))));
module.exports={figuresOf,BOOK,RAN,DAYS,RECORD,work,recorded,HOLDINGS,WATCHED,line,words,rowsOf};

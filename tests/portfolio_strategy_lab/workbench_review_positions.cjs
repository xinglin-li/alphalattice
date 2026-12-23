// The review delivery reads owner groups without interpreting rounded weights.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const finish=require('./workbench_library.cjs').guard('review positions');
const c={t:x=>x,said:x=>x,num:x=>x,signed:x=>x,sectionHead:x=>x,emptyState:x=>x,html:(p,...v)=>p.reduce((s,x,i)=>s+x+(v[i]??''),'')};
vm.createContext(c);vm.runInContext(fs.readFileSync(path.join(process.argv[2],'review-positions.js'),'utf8')+';globalThis.reader=ReviewPositions;',c);
const held=[{name:'Held',weight:'0.00%'}],exits=[{name:'Exit',weight:'0.00%'}],calls=[];
const table=(id,rows)=>{calls.push([id,rows]);return id;};
const page=Array.from(c.reader.render({position_rows:held,exit_rows:exits},table,()=>''),String).join('');
assert.deepEqual(calls,[['delivery-positions',held],['delivery-exits',exits]]);
assert(page.includes('Exits (not held)'));assert.equal(c.reader.render({},table,()=>''),'');
assert(String(c.reader.render({position_rows:[] ,exit_rows:[]},table,()=>'' )).includes(c.t('No holdings for this date')));
assert(String(c.reader.render({position_rows:held},table,()=>'' )).includes('Positions and changes'));
assert(String(c.reader.render({position_rows:[],exit_rows:[{name:'Exit',basis:'known-basis'}]},table,()=>'' )).includes('known-basis'));
// A holding with no price says since when beside its name; the other rows keep the name alone.
const named=[];c.reader.render({position_rows:[{name:'Held',weight:'1.00%'},{name:'Halted',weight:'1.00%',no_price_since:'2026-12-22'},{name:'Gone',left_at_close_of:'2026-12-22'}]},(id,rows,columns,cells)=>{named.push(...rows.map(r=>cells(r)[0]));return id;},()=>'');
assert.deepEqual(named,['Held','Halted <small>report.no_price</small>','Gone <small>report.left_book</small>']);
finish();

'use strict';
const $ = (q, r = document) => r.querySelector(q), $$ = (q, r = document) => [...r.querySelectorAll(q)];
const zh = document.documentElement.lang.startsWith('zh'), tr = (en, cn) => zh ? cn : en;
const still = matchMedia('(prefers-reduced-motion:reduce)'), phone = matchMedia('(max-width:820px)');
const study = STUDY[zh ? 'zh' : 'en'], tests = study.rows.filter((x) => x.deep === 2), best = tests[study.best], day = study.day;
for (const one of [study, day]) { const {by, last, ours, others} = one.curve; one.curve = ours.map((v, i) => [Math.min(i * by, last), v, others[i]]); }
const icon = (name) => `<svg aria-hidden="true"><use href="#${name}"/></svg>`, clamp = (v) => Math.min(1, Math.max(0, v));
const safe = (text) => String(text).replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})[c]);
const write = (node, html) => { if (node.kept !== html) node.innerHTML = node.kept = html; };
const dated = (text) => safe(text).replace(/\d{4}-\d\d-\d\d|\d+-[KQ]/g, '<span class="whole-word">$&</span>');
const lasted = (seconds) => { const all = Math.round(seconds), m = Math.floor(all / 60); return m ? tr(`${m} min ${all % 60} s`, `${m} 分 ${all % 60} 秒`) : tr(`${all} s`, `${all} 秒`); };
const share = (v, places = 1) => `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(places)}%`, plainly = (v) => (v < 0 ? '−' : '') + Math.abs(v).toFixed(2);
const TILE = {other: 'w-settings', note: 'w-researchlog', work: 'w-researchlog', person: 'w-person', backtest: 'w-backtests', strategy: 'w-strategies', rebalance: 'w-rebalance', research: 'w-researchlog', factor: 'w-factortests', day: 'w-day'};
const KINDS = {research: tr('Research', '研究'), backtest: tr('Backtest', '回测'), factor: tr('Factor test', '因子检验'), day: tr('Daily update', '每日更新')}, RUNNING = tr('Running', '进行中');
const tile = (kind) => `<i class="tile">${icon(TILE[kind])}</i>`, named = (kind, name) => `<span class="name">${tile(kind)}<b>${safe(name)}</b></span>`;
const frame = $('#window'), said = $('#said'), rows = $('#rows'), chosen = $('#chosen'), had = study.works.length;
$('#works').innerHTML = `<div class="head"><span>${tr('Research', '研究')}</span><span>${tr('Conclusion', '结论')}</span><span class="n">${tr('Steps', '步骤')}</span><span>${tr('Duration', '耗时')}</span><span>${tr('Finished', '完成时间')}</span></div>`
+ `<div class="new" id="fresh">${named('research', study.title)}<span class="state"><i class="spin"></i>${RUNNING}</span><span class="n">1</span><span id="freshTime"></span><span></span></div>`
+ study.works.map(({kind, cells: [name, ...rest]}) => `<div>${named(kind, name)}${rest.map((x, i) => `<span${i === 1 ? ' class="n"' : ''}>${safe(x)}</span>`).join('')}</div>`).join('') + '<div class="foot" id="foot"></div>';
function logged(on) {
const all = had + on, of = (kind) => study.works.filter((x) => x.kind === kind).length + (kind === 'research' ? on : 0);
write($('#kinds'), `<span class="on">${tr('All', '全部')} <b>${all}</b></span>` + Object.entries(KINDS).map(([kind, word]) => `<span>${word} <b>${of(kind)}</b></span>`).join(''));
write($('#foot'), `<span>${tr(`${all} of ${all} entries`, `${all} / ${all} 条`)}</span>`);
}
const line = (x, i) => {
const last = i === study.rows.length - 1, end = last || x.deep === 1 && study.rows[i + 1]?.deep === 2;
const joins = x.deep === 0 ? '' : x.deep === 1 ? `<i class="in last${end ? ' end' : ''}"></i>` : `<i class="in off"></i><i class="in last${last ? ' end' : ''}"></i>`;
return `<li${x.deep < 2 ? ' class="whole"' : ''}><button type="button" class="face" data-row="${i}"><span class="words">${joins}${tile(x.kind)}<b>${safe(x.name)}</b></span><span class="lasted">${x.lasts ? lasted(x.lasts) : ''}</span><span class="more">${safe(x.more)}</span><span class="lane"><i style="--from:${(100 * x.from / study.lasts).toFixed(2)};--part:${(100 * x.lasts / study.lasts).toFixed(2)}"></i></span></button></li>`;
};
$('#name').textContent = study.title; $('#name').parentElement.classList.toggle('long', study.title.length > (zh ? 24 : 40)); $('#ident').textContent = study.id;
rows.style.setProperty('--rows', study.rows.length); rows.innerHTML = study.rows.map(line).join('');
const PASSED = tr('Passed', '通过'), FAILED = tr('Failed', '未通过'), PASSED_OR = (x) => x.passed ? PASSED : FAILED;
const lines = $$('li', rows), bars = $$('.lane i', rows), none = !study.passed, verdict = (passed) => `<span class="passed${passed ? '' : ' no'}">${icon(passed ? 'w-passed' : 'w-failed')}${passed ? PASSED : FAILED}</span>`;
const result = (x) => x.change || x.said || x.idea || (x.t === undefined ? lasted(x.lasts) : tr(`t ${x.t.toFixed(2)}, above the threshold of ${study.mark.toFixed(2)}.`, `t 值 ${x.t.toFixed(2)}，高于临界值 ${study.mark.toFixed(2)}。`));
function choose(i) {
const x = study.rows[i];
lines.forEach((one, at) => one.classList.toggle('on', at === i));
write(chosen, x ? `<b>${safe(x.name)}</b>${x.passed || none && x === best ? verdict(x.passed) : ''}<p>${safe(result(x))}</p>` : '');
}
function course({curve, days, years, names, H}) {
const small = phone.matches, W = small ? 330 : 744, L = small ? 42 : 62, R = small ? 324 : 560, T = small ? 44 : 12, B = H - 30, all = curve.flatMap((p) => p.slice(1)), most = Math.max(...all), low = Math.min(0, ...all), by = [10, 25, 50, 100, 200, 500].find((v) => (most - low) / v <= (H > 240 ? 5 : 4)) || 1000, top = most + (most - low) * .04;
const x = (i) => L + (R - L) * i / (days - 1), y = (v) => B - (B - T) * (v - low) / (top - low), path = (at) => 'M' + curve.map((p) => `${x(p[0]).toFixed(1)} ${y(p[at]).toFixed(1)}`).join('L'), end = curve.at(-1);
let ticks = ''; for (let v = Math.ceil(low / by) * by; v <= top; v += by) ticks += `<text x="0" y="${y(v) + 4}">${v ? share(v, 0) : '0%'}</text>`;
const year = years.filter((_, i) => !small || years.length < 5 || i % 2).map(([i, word]) => `<text x="${x(i)}" y="${H - 6}" text-anchor="middle">${word}</text>`).join(''), gap = Math.max(0, 40 - Math.abs(y(end[1]) - y(end[2])));
const told = small ? `<text class="ours" x="0" y="12">${safe(names[0])} ${share(end[1])}</text><text x="0" y="29">${safe(names[1])} ${share(end[2])}</text>`
: `<text class="ours" x="${R + 14}" y="${y(end[1]) - 2}">${safe(names[0])}</text><text class="ours" x="${R + 14}" y="${y(end[1]) + 14}">${share(end[1])}</text><text x="${R + 14}" y="${y(end[2]) + gap}">${safe(names[1])}</text><text x="${R + 14}" y="${y(end[2]) + gap + 16}">${share(end[2])}</text>`;
return `<svg class="plot" viewBox="0 0 ${W} ${H}" role="img" aria-label="${safe(names[0])} ${share(end[1])}, ${safe(names[1])} ${share(end[2])}">${ticks}${year}<path class="floor" d="M${L} ${y(0)}H${R}"/><path class="course" d="${path(2)}"/><path class="course own" d="${path(1)}"/>`
+ `<g class="ends"><circle cx="${R}" cy="${y(end[2])}" r="4"/><g class="own"><circle cx="${R}" cy="${y(end[1])}" r="4"/></g>${told}</g></svg>`;
}
function road() {
const small = phone.matches, W = small ? 330 : 744, H = small ? 230 : 258, L = small ? 20 : 40, R = small ? 310 : 566, T = 32, B = H - 34, n = tests.length, high = Math.ceil(Math.max(...tests.flatMap((x) => [x.t, x.mark]))), low = Math.floor(Math.min(0, ...tests.map((x) => x.t))), letter = zh ? 12 : 6.7;
const x = (i) => L + 14 + (R - L - 14) * i / (n - 1), y = (v) => B - (B - T) * (v - low) / (high - low), own = new Set(); for (let i = study.best; i >= 0 && !own.has(i); i = tests[i].way) own.add(i);
const limit = `${tr('Threshold', '临界值')} ${study.mark.toFixed(2)}`;
let out = ''; for (let v = low; v <= high; v++) out += `<text x="18" y="${y(v) + 4}" text-anchor="end">${v < 0 ? '−' + -v : v}</text>`;
tests.forEach((_, i) => { if (i % (n > 16 ? 5 : 2) === 0) out += `<text x="${x(i)}" y="${H - 8}" text-anchor="middle">${i + 1}</text>`; });
if (!small) out += `<text x="${R + 24}" y="${H - 8}">${tr('Test order', '检验顺序')}</text><text x="${R + 24}" y="${y(study.mark) + 24}">${limit}</text>`;
tests.map((one, i) => [one, i]).filter(([one]) => one.way >= 0).sort(([, a], [, b]) => own.has(a) - own.has(b)).forEach(([one, i]) => { out += `<path class="way${own.has(i) ? ' own' : ''}" style="--n:${i}" d="M${x(one.way)} ${y(tests[one.way].t)}V${y(one.t)}H${x(i)}"/>`; });
out += `<g class="mark-cover"><path class="mark" d="M${tests.map((one, i) => `${x(i)} ${y(one.mark)}`).join('L')}H${R + (small ? 6 : 16)}"/></g>`;
// a name stands beside its dot where nothing else does; the others are told when they are pointed at
const taken = [[R + 20, y(study.mark) + 10, R + 130, y(study.mark) + 30], ...tests.map((one, i) => [x(i) - 6, y(one.t) - 6, x(i) + 6, y(one.t) + 6]), ...tests.map((one, i) => [x(i) - (i ? 22 : 0), y(one.mark) - 6, x(i) + 22, y(one.mark) + 6]), ...tests.filter((one) => one.way >= 0).flatMap((one) => { const i = tests.indexOf(one), a = x(one.way), b = x(i), c = y(tests[one.way].t), d = y(one.t); return [[a, d - 1, b, d + 1], [a - 1, Math.min(c, d), a + 1, Math.max(c, d)]]; })];
const order = [study.best, 0, n - 1, ...tests.keys()].filter((v, i, a) => a.indexOf(v) === i && (!small || v === study.best)), label = new Map();
for (const i of order) {
const word = i === study.best ? `${tests[i].name} ${tests[i].t.toFixed(2)}` : tests[i].name, wide = [...word].reduce((all, c) => all + (c > '⺀' ? letter : 6.7), 0), a = x(i), b = y(tests[i].t);
for (const [dx, dy, anchor] of [...i === n - 1 && !small ? [[14, 4, 'start']] : [], [0, -12, i === study.best ? 'end' : 'middle'], [12, 4, 'start'], [0, 22, 'middle'], [-12, 4, 'end'], [0, 22, 'start'], [0, 22, 'end']]) {
const from = a + dx - (anchor === 'end' ? wide : anchor === 'middle' ? wide / 2 : 0), box = [from, b + dy - 11, from + wide, b + dy + 3];
if (box[0] < L - 6 || box[2] > W || box[1] < 0 || box[3] > B + 8 || taken.some((o) => box[0] < o[2] && box[2] > o[0] && box[1] < o[3] && box[3] > o[1])) continue;
taken.push(box); label.set(i, `<text class="label${i === study.best ? ' ours' : ''}" style="--n:${i}" x="${a + dx}" y="${b + dy}" text-anchor="${anchor}">${safe(word)}</text>`); break;
}
}
tests.forEach((one, i) => { const left = i > n / 2; out += (label.get(i) || '') + `<g class="dot${own.has(i) ? ' own' : ''}${one.passed ? ' is-passed' : ''}" data-test="${i}" style="--n:${i}">${i === study.best ? `<circle class="halo" cx="${x(i)}" cy="${y(one.t)}" r="10"/>` : ''}<circle cx="${x(i)}" cy="${y(one.t)}" r="4.5"/><circle class="hit" cx="${x(i)}" cy="${y(one.t)}" r="15"/><text class="told" x="${x(i) + (left ? -14 : 14)}" y="${y(one.t) + 4}" text-anchor="${left ? 'end' : 'start'}">${safe(one.name)} ${plainly(one.t)}</text></g>`; });
return `<svg class="plot" viewBox="0 0 ${W} ${H}" role="img" aria-label="${tr(`${n} tests by t value. ${study.passed} stand above the threshold of ${study.mark.toFixed(2)}.`, `${n} 次检验的 t 值，${study.passed} 次高于临界值 ${study.mark.toFixed(2)}。`)}">${out}</svg>`;
}
const crumb = (word, rest = '') => `<div class="crumb"><span>${tr('S&amp;P 500 + Nasdaq-100', '标普 500 + 纳指 100')}</span>${icon('chevron')}<b>${word}</b><span class="when">${rest}<time>${day.date}</time></span></div>`;
function moves() {
const top = Math.ceil(Math.max(...day.changes.flatMap((x) => [x.was, x.now]))), at = (v) => (100 * v / top).toFixed(2), part = (v) => `${v.toFixed(2)}%`;
return day.changes.slice(0, 5).map((x, i) => `<li class="${x.by > 0 ? 'more-of' : 'less-of'}" style="--was:${at(x.was)};--now:${at(x.now)};--n:${i}"><b>${safe(x.name)}</b><small>${safe(x.ticker)}</small><span class="reach"><i class="bar"></i><i class="was"></i><i class="now"></i></span><span>${x.was && x.now ? `${x.was.toFixed(2)} → <b>${part(x.now)}</b>` : x.now ? `${tr('New', '新增')} <b>${part(x.now)}</b>` : `${part(x.was)} → <b>${tr('exited', '退出')}</b>`}</span><span class="by">${x.by > 0 ? '+' : '−'}${Math.abs(x.by).toFixed(2)}</span></li>`).join('');
}
function concern(i) {
const x = day.watch[i], q = x.quote; let out = '', from = 0;
q.marks.forEach(([a, b], n) => { out += safe(q.text.slice(from, a)) + `<mark style="--n:${n}">${safe(q.text.slice(a, b))}</mark>`; from = b; });
$$('#watch button').forEach((one, at) => one.setAttribute('aria-pressed', at === i));
$('#concern').innerHTML = `<header><h3>${safe(x.name)}</h3><small>${safe(x.ticker)}</small><span>${safe(day.topics[x.ticker] || '')}</span></header><h4>${tr('Risk', '风险')}</h4><p class="what">${safe(x.title)}</p><p>${safe(x.why)}</p><h4>${tr('Filing text', '公告原文')}<small>${safe(q.form)} · ${q.filed}</small><a href="${safe(q.address)}" target="_blank" rel="noopener">${tr('Open filing', '查看原文')}${icon('out')}</a></h4><blockquote lang="en">${out}${safe(q.text.slice(from))}</blockquote>`;
}
function pages() {
const [excess, span, t, mark, sharpe, itsSharpe, fall, itsFall, ahead] = study.figures, held = tr('Benchmark', '基准'), counts = day.counts;
$('#report').innerHTML = `<div class="best">${tr(`Best of ${study.tried} versions`, `${study.tried} 个版本中最好的一个`)}${verdict(best.passed)}</div>`
+ `<div class="card"><div class="strip"><div>${tr('Annual excess', '年化超额')}<b>${excess}</b>${span}</div><div>${tr('t value', 't 值')}<b>${t}</b>${tr('Threshold', '临界值')} ${mark}</div><div>${tr('Sharpe', '夏普比率')}<b>${sharpe}</b>${held} ${itsSharpe}</div><div>${tr('Max drawdown', '最大回撤')}<b>${fall}</b>${held} ${itsFall}</div></div><p class="lead-line"><b>${ahead}</b>${tr('Total excess', '累计超额')}</p><div class="drawing">${course({...study, names: [tr('Best version', '最佳版本'), tr('All held equally', '等权持有')], H: phone.matches ? 172 : Math.round(Math.min(330, Math.max(196, ($('#window').clientHeight - 366) / .97)))})}</div></div>`;
const ranked = tests.map((x, i) => [x, i]).sort(([a], [b]) => b.t - a.t);
$('#tests').innerHTML = `<header><h3>${tr('t value of each test, in order', '历次检验的 t 值')}</h3><span><span class="way-key own">${tr('Path to the best test', '通往最佳版本的改动')}</span><span class="way-key">${tr('Other changes', '其他改进')}</span></span></header><div class="card"><p class="lead-line"><b>t ${best.t.toFixed(2)}</b>${tr(`${PASSED_OR(best)}. Threshold ${study.mark.toFixed(2)}; it rises with each further test.`, `${PASSED_OR(best)}，临界值 ${study.mark.toFixed(2)}。检验次数越多，临界值越高。`)}</p><div class="drawing">${road()}</div></div>`
+ `<h3>${tr('Result of each test', '历次检验结果')}</h3><div class="table results"><div class="head"><span>${tr('Test', '检验')}</span><span>${tr('Result', '结果')}</span><span>${tr('Annual excess', '年化超额')}</span><span>${tr('t value', 't 值')}</span><span>${tr('Max drawdown', '最大回撤')}</span></div>${ranked.map(([x, i]) => `<div data-test="${i}"><b>${safe(x.name)}</b><span>${verdict(x.passed)}</span><span>${share(x.yearly)}</span><span>${plainly(x.t)}</span><span>${share(x.fall)}</span></div>`).join('')}</div>`;
$('#day').innerHTML = crumb(tr('Overview', '总览'), `<span>${safe(day.daily[0])} <b>${safe(day.daily[1].split(' ')[0])}</b> ${safe(day.daily[1].split(' ').slice(1).join(' '))}</span>`)
+ `<div class="card lead-card"><header>${tile('strategy')}<h3>${safe(day.strategy)}</h3></header><p class="lead-line"><b>${day.settled ? safe(day.settled) : tr('Not settled', '尚未结算')}</b>${safe(day.waits || '')}</p><div class="drawing">${course({...day, names: [day.strategy, tr('S&P 500', '标普 500')], H: 218})}</div><p class="fine-line">${tr(`${day.span[0]} to ${day.span[1]}`, `${day.span[0]} 至 ${day.span[1]}`)}<span>${tr('Backtest · after costs · survivorship bias', '回测 · 扣除成本 · 含幸存者偏差')}</span></p></div>`
+ `<div class="card"><header>${tile('rebalance')}<h3>${tr('Rebalance', '调仓')}</h3></header><p class="lead-line"><b>${counts.opened + counts.exited + counts.increased + counts.reduced}</b>${tr(`New ${counts.opened} · Increased ${counts.increased} · Reduced ${counts.reduced} · Exited ${counts.exited}`, `新增 ${counts.opened} · 增持 ${counts.increased} · 减持 ${counts.reduced} · 退出 ${counts.exited}`)}</p><ol class="moves">${moves()}</ol></div>`;
$('#risks').innerHTML = crumb(tr('Risks', '风险提示')) + `<div class="title"><h2>${safe(day.verdict)}</h2><span class="fact">${safe(day.read)}</span></div><div class="kinds">${day.tabs.map(([word, n], i) => `<span${i ? '' : ' class="on"'}>${safe(word)} <b>${n}</b></span>`).join('')}</div>`
+ `<div class="reading"><ol id="watch">${day.watch.map((x, i) => `<li><button type="button" data-watch="${i}"><b>${safe(x.name)}</b><span>${x.share}</span><small>${safe(day.topics[x.ticker] || '')}</small></button></li>`).join('')}</ol><article id="concern"></article></div>`;
concern(0);
}
pages();
$('#tests').onpointerover = (e) => { const at = e.target.closest('[data-test]')?.dataset.test; $$('#tests [data-test]').forEach((one) => one.classList.toggle('lit', one.dataset.test === at)); $('#tests .plot').classList.toggle('asked', at !== undefined); };
$('#tests').onpointerleave = () => { $$('#tests .lit').forEach((one) => one.classList.remove('lit')); $('#tests .plot').classList.remove('asked'); };
$('#risks').onclick = (e) => { const at = e.target.closest('[data-watch]')?.dataset.watch; if (at !== undefined) concern(+at); };
let read = '';
const drawn = new Set(), ALONE = ['log', 'day', 'risks'], RAIL = {day: 'Overview', risks: 'Risks'};
const leave = (node, on) => { const goes = !on && !node.hidden && drawn.size && !still.matches; clearTimeout(node.leaves); node.classList.toggle('leaving', goes); if (goes) node.leaves = setTimeout(() => node.classList.remove('leaving'), 300); };
function open(name) {
if (name === read) return;
read = name;
for (const page of $$('.page')) { const on = page.id === (ALONE.includes(name) ? name : 'work'); leave(page, on); page.classList.toggle('fresh', on && page.hidden); page.classList.toggle('draw', on && !drawn.has(name)); page.hidden = !on; }
for (const pane of $$('.pane')) { const on = pane.id === name; leave(pane, on); pane.hidden = !on; pane.classList.toggle('fresh', on && !drawn.has(name)); pane.classList.toggle('draw', on && !drawn.has(name)); }
for (const tab of $$('[data-tab]')) { tab.setAttribute('aria-selected', tab.dataset.tab === name); tab.tabIndex = tab.dataset.tab === name ? 0 : -1; }
$$('.rail i').forEach((one) => one.classList.toggle('on', one.dataset.page === (RAIL[name] || 'Research log')));
if (name !== 'steps') drawn.add(name);
}
const TYPED = 2000, CAME = 2350, OPENS = 3500, RUN = 8600, END = OPENS + RUN, tick = 1000 / 30, apart = zh ? '' : ' ';
let now = 0, going = false, picked = false, before = 0;
function draw() {
const at = Math.min(study.lasts, Math.max(0, now - OPENS) / RUN * study.lasts), over = now >= END, running = !over && now >= OPENS;
const ended = tests.filter((x) => x.from + x.lasts <= at), begun = study.rows.filter((x) => x.from <= at), tested = ended.length === tests.length;
frame.classList.toggle('running', running || !over && now >= CAME); frame.classList.toggle('typing', now < TYPED);
logged(+(now >= CAME)); $('#fresh').classList.toggle('in', now >= CAME); $('#fresh').classList.toggle('pressed', now >= OPENS - 380);
write($('#freshTime'), now >= CAME ? lasted(0) : '');
study.rows.forEach((x, i) => {
const on = over || running && x.from <= at, busy = running && on && x.from + x.lasts > at;
lines[i].classList.toggle('wait', !on); lines[i].classList.toggle('now', busy && x.deep === 2);
bars[i].style.setProperty('--part', (100 * (busy ? at - x.from : x.lasts) / study.lasts).toFixed(2));
if (x.deep < 2) $('.lasted', lines[i]).textContent = x.lasts ? lasted(busy ? at - x.from : x.lasts) : '';
else for (const part of ['.lasted', '.more']) $(part, lines[i]).style.opacity = busy ? 0 : 1;
});
if (!picked) choose(over ? study.rows.indexOf(best) : ended.length ? study.rows.indexOf(ended.at(-1)) : -1);
write($('#clock'), lasted(at)); write($('#stepCount'), String(study.starts.filter((x) => over || x <= at).length)); write($('#testCount'), String(tests.filter((x) => over || x.from <= at).length || ''));
$('#state').classList.toggle('no', over && none); write($('#state'), over ? `${icon(none ? 'w-none' : 'w-passed')}${PASSED} ${study.passed}/${study.tried}` : `<i class="spin"></i>${RUNNING}`);
const words = Math.ceil(study.asked.length * clamp(now / TYPED)), last = tests.at(-1), told = over ? 1 : tested ? (at - last.from - last.lasts) / (study.lasts - last.from - last.lasts) : 0, answer = study.answer.split(apart);
const log = ended.slice(-4).map((x) => `<li><span>${safe(x.name)}</span><span>${lasted(x.lasts)}</span></li>`).join('');
if (!STOPS[Math.max(0, stop)].talk || held === 'again') write(said, `<p class="ask">${safe(study.asked.slice(0, words))}</p>` + (now >= CAME ? `<p class="worked"><i></i>${over ? tr('Worked for', '用时') : tr('Working for', '进行中')} ${lasted(over ? study.session : at)}</p>` + (tested ? `<p class="answer">${safe(answer.slice(0, Math.ceil(answer.length * told)).join(apart))}</p>` : `<ol class="log">${log}</ol>`) : ''));
}
function speak() {
const talk = STOPS[stop].talk; if (!talk || held === 'again') return draw();
write(said, `<div class="turn"><p class="ask">${dated(talk[0])}</p>${talk[1] ? `<p class="worked"><i></i>${tr('Worked for', '用时')} ${talk[1]}</p>` : ''}<p class="answer">${dated(talk[2])}</p></div>`);
}
function control() {
const over = now >= END, word = over ? tr('Replay', '重播') : going ? tr('Pause', '暂停') : tr('Resume', '继续'), play = $('#play');
play.title = word; play.setAttribute('aria-label', word);
play.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${over ? 'M4 9a8.5 8.5 0 1 1 1 8M4 3v6h6' : going ? 'M8 6v12M16 6v12' : 'M7 4 19 12 7 20Z'}"/></svg>`;
}
function step(time) {
if (!going) return;
if (time - before >= tick) { now = Math.min(END, now + Math.min(400, time - before)); before = time; draw(); tell(); if (now >= END) { going = false; control(); return; } }
requestAnimationFrame(step);
}
function go(from = now) { now = from; going = true; before = performance.now(); control(); requestAnimationFrame(step); }
function halt() { going = false; control(); }
const finish = () => { if (now < END) { now = END; draw(); } halt(); };
const word = (n, first) => { const said = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'.split(' ')[n] || String(n); return first ? said[0].toUpperCase() + said.slice(1) : said; };
const first = day.watch[0], counts = day.counts, ALL = tests.every((x) => x.yearly > 0), FLATTERS = tr('Companies that failed or dropped out earlier are missing, which flatters the past.', '名单取自今天的成分股，退市和落选的公司不在其中，历史成绩因此偏高。'), STUDIED = tr(`A real study of ${study.tried} tests on ${study.span} prices, replayed faster than it ran. ${FLATTERS}`, `真实研究：${study.span} 年行情，${study.tried} 次检验，加速回放。${FLATTERS}`);
const STOPS = [
{size: 1, title: tr('Ask in one sentence.', '一句话提问。'), body: tr('Your agent runs every test, and each one keeps its time and its result.', '智能体逐项检验，用时和结果全部列出。'), basis: STUDIED, page: () => now < OPENS ? 'log' : 'steps'},
{size: 1.5, title: tr(`${word(study.tried, true)} versions, ${study.passed ? `${word(study.passed)} hold${study.passed > 1 ? '' : 's'}` : 'none holds'} up.`, none ? `${study.tried} 个版本，没有一个站得住。` : `${study.tried} 个版本，${study.passed} 个站得住。`), body: none && study.real ? tr(`${ALL ? 'Every one' : 'The best'} beat holding them all, the best by ${study.lead.toFixed(1)} points a year. None by enough to rule out luck.`, `${ALL ? '全部跑赢等权持有' : '最好的跑赢等权持有'}，最多每年多 ${study.lead.toFixed(1)} 个百分点，但都不足以排除运气。`) : tr(`With ${word(study.tried)} tries, one good result by chance is no surprise, so each is held to a stricter standard.`, `试了 ${study.tried} 次，碰巧出一个好结果并不难，标准也要相应提高。`), basis: STUDIED, page: (part) => part < .4 ? 'report' : 'tests'},
{size: 1, title: tr('See what each day changes.', '每日变化，一目了然。'), body: tr('The strategy beside the S&P 500, and what the day added and cut.', '策略与标普 500 的走势对照，以及当天新增和退出的持仓。'), basis: tr(`A real day, ${day.date}. The curve is worked out from past prices after costs, not earned. ${FLATTERS}`, `真实的一天：${day.date}。曲线按历史行情扣除成本推算，并非实际收益。${FLATTERS}`), page: () => 'day',
talk: [tr(`Show me the positions for ${day.date}.`, `给我 ${day.date} 的持仓。`), lasted(day.took), tr(`${counts.held} holdings: ${counts.opened} new, ${counts.exited} exited. Review: ${day.verdict[0].toLowerCase()}${day.verdict.slice(1)}. I’ve opened the day in your browser.`, `持仓 ${counts.held} 只，新增 ${counts.opened} 只，退出 ${counts.exited} 只。复核${day.verdict}。当天的页面已在浏览器里打开。`)]},
{size: 1, title: tr('A risk comes with its source.', '每条风险都有出处。'), body: tr('The reviewer’s concern, and the filing’s own words behind it.', '上面是复核意见，下面是公告原文。'), basis: tr(`A real review for ${day.date}, with an excerpt of the filing.`, `真实复核：${day.date}，公告原文为节选。`), page: () => 'risks',
talk: [tr(`Why is ${first.name} on watch?`, `为什么要关注 ${first.name}？`), '', tr(`${first.title}. It is in the ${first.quote.form} of ${first.quote.filed}, and I’ve opened the passage.`, `${first.title}。出自 ${first.quote.filed} 的 ${first.quote.form}，原文已经打开。`)]},
];
const WHOLE = STOPS.reduce((all, x) => all + x.size, 0), STARTS = STOPS.map((_, i) => STOPS.slice(0, i).reduce((all, x) => all + x.size, 0));
const stage = $('.stage'), pin = $('.pin'), field = $('.lightfield'), surface = $('#atmosphere');
let stop = -1, held = '', swiped = 0, turned = 0, later = 0, place = 0, straight = true, beat = 0, room = 1, begin = 0, end = 0;
stage.style.setProperty('--stops', WHOLE);
$('#ticks').innerHTML = STOPS.map((x, i) => `<button type="button" data-stop="${i}" aria-label="${safe(x.title)}"></button>`).join('');
function measure() { const at = parseFloat(getComputedStyle(pin).top) || 0, box = stage.getBoundingClientRect(); room = stage.offsetHeight - pin.offsetHeight || 1; begin = box.top + scrollY - at; end = box.bottom + scrollY; }
function where() {
if (phone.matches) return {gone: swiped / (STOPS.length - 1), at: swiped, part: turned};
const gone = place, all = gone * WHOLE, at = STARTS.findLastIndex((from) => all >= from);
return {gone, at, part: clamp((all - STARTS[at]) / STOPS[at].size)};
}
function tell() {
const {gone, part, at} = where(), small = phone.matches;
if (at !== stop) {
const opening = stop < 0; stop = at; held = '';
if (at > 0) finish();
write($('#card'), `<h3>${STOPS[at].title}</h3><p>${STOPS[at].body}</p>`); write($('#basis'), STOPS[at].basis); write($('#talkis'), study.real && !STOPS[at].talk ? study.real : tr('The conversation is an illustration.', '对话为示意。')); speak();
if (!opening) { $('#card').classList.remove('swap'); void $('#card').offsetWidth; $('#card').classList.add('swap'); }
}
$$('#ticks button').forEach((one, i) => { one.style.setProperty('--full', (small ? +(i === at) : i < at ? 1 : i > at ? 0 : part).toFixed(3)); one.setAttribute('aria-current', i === at); });
open(held === 'again' ? STOPS[0].page() : held || STOPS[at].page(part));
surface.style.translate = `${-13 * gone}% ${5 * gone}%`; field.style.opacity = clamp(1.15 - Math.max(0, scrollY + innerHeight - end) / innerHeight);
$('.nav').classList.toggle('pinned', scrollY > (small ? 60 : 260));
}
let asked = false;
function glide(time) {
const to = clamp((scrollY - begin) / room), left = to - place; asked = false;
place = straight || still.matches || phone.matches || Math.abs(left) > .4 || Math.abs(left) < .0004 ? to : place + left * (1 - Math.exp(-Math.min(50, time - beat) / 110));
beat = time; tell(); if (place !== to) soon();
}
const soon = () => { if (!asked) { asked = true; if (performance.now() - beat > 50) beat = performance.now() - 16; requestAnimationFrame(glide); } };
addEventListener('scroll', soon, {passive: true}); for (const one of ['wheel', 'touchmove', 'pointerdown']) addEventListener(one, () => { straight = false; }, {passive: true}); addEventListener('keydown', () => { straight = true; });
new ResizeObserver(() => { measure(); soon(); }).observe(document.body); let tall = $('#window').clientHeight; addEventListener('resize', () => { const now = $('#window').clientHeight; if (Math.abs(now - tall) > 8) { tall = now; pages(); } measure(); soon(); });
phone.addEventListener('change', () => { pages(); swiped = 0; stop = -1; read = ''; measure(); tell(); });
function swipe(to) {
if (to < 0 || to >= STOPS.length || to === swiped) return;
swiped = to; turned = 0; clearTimeout(later); tell();
if (to === 1) later = setTimeout(() => { turned = .5; tell(); }, still.matches ? 0 : 3200);
}
function visit(i) {
if (phone.matches) return swipe(i);
straight = true; scrollTo({top: begin + room * (STARTS[i] + (i ? .1 : 0)) / WHOLE});
}
$('#ticks').onclick = (e) => { const i = e.target.closest('[data-stop]')?.dataset.stop; if (i !== undefined) visit(+i); };
let from = null;
frame.addEventListener('touchstart', (e) => { from = e.target.closest('#watch, .kinds') ? null : [e.touches[0].clientX, e.touches[0].clientY]; }, {passive: true});
frame.addEventListener('touchend', (e) => { if (!from || !phone.matches) return; const dx = e.changedTouches[0].clientX - from[0], dy = e.changedTouches[0].clientY - from[1]; if (Math.abs(dx) > 44 && Math.abs(dx) > 1.6 * Math.abs(dy)) swipe(swiped + (dx < 0 ? 1 : -1)); from = null; }, {passive: true});
function again() { picked = false; held = ''; if (where().at) held = 'again'; now = 0; if (still.matches) finish(); else go(0); tell(); }
$('#play').onclick = () => { if (now >= END) again(); else if (going) halt(); else go(); };
$('#again').onclick = again;
rows.onclick = (e) => { const face = e.target.closest('.face'); if (!face) return; picked = true; if (going) halt(); choose(+face.dataset.row); };
$('.tabs').onclick = (e) => { const tab = e.target.closest('[data-tab]'); if (!tab) return; clearTimeout(later); if (tab.dataset.tab !== 'steps') finish(); held = tab.dataset.tab; open(held); };
$('.tabs').onkeydown = (e) => { const by = {ArrowRight: 1, ArrowLeft: 2}[e.key], all = $$('[data-tab]'); if (!by) return; const next = all[(all.indexOf(document.activeElement) + by) % 3]; next.click(); next.focus(); };
function linked() { const at = {'#report': 1, '#holdings': 2, '#review': 3, '#filing': 3}[location.hash]; if (at === undefined) return; if (phone.matches) stage.scrollIntoView(); visit(at); }
addEventListener('hashchange', linked);
const seen = (node, part, then) => { if (!node) return; if (still.matches || !('IntersectionObserver' in window)) return then(); const eye = new IntersectionObserver((all) => { if (all.some((one) => one.isIntersecting)) { eye.disconnect(); then(); } }, {threshold: part}); eye.observe(node); };
(function bar() {
const {line, rise, tries, best: top, luck} = study.reach, range = $('#tried'), svg = $('#rise'), tip = $('#tip'), N = line.length, H = 262, B = 230, T = 24, L = 30, lead = tries[top][1], all = tries.map((x) => x[1]), ahead = all.filter((v) => v > 0).length;
const most = Math.max(...line, ...all), unit = [1, 2, 3, 5, 10].find((u) => most < u * 3.2), low = Math.floor(Math.min(0, ...all) / unit) * unit, y = (v) => B - (B - T) * (v - low) / (unit * 3.2 - low), p = line.map(y);
const count = (n, first) => zh ? n === 2 ? '两' : (n > 9 ? n > 19 ? '二十' : '十' : '') + ' 一二三四五六七八九'[n % 10].trim() : word(n, first), told = ([name, came, asked]) => tr(`${came.toFixed(1)} ahead, needed ${asked.toFixed(1)}`, `领先 ${came.toFixed(1)}，需要 ${asked.toFixed(1)}`);
const d = (i) => p[i + 1] - p[i], m = p.map((_, i) => i && i < N - 1 ? 2 * d(i - 1) * d(i) / (d(i - 1) + d(i)) : 0); m[0] = y(rise) - y(0); m[N - 1] = (3 * d(N - 2) - m[N - 2]) / 2;
let own = false, at = tries.length, W, step; const x = (n) => L + step * (n - 1), clear = (rect, text) => { const {x, y, width, height} = $(text, svg).getBBox(); for (const [k, v] of Object.entries({x: x - 5, y, width: width + 10, height})) $(rect, svg).setAttribute(k, v); };
function draw() {
if (W === svg.clientWidth) return; W = svg.clientWidth; step = (W - 10 - L) / (N - 1); svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
let ground = ''; for (let v = low; v < unit * 3.2; v += unit) ground += `<path d="M${L} ${y(v)}H${W - 10}"/><text x="14" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
svg.innerHTML = `<mask id="gap" maskUnits="userSpaceOnUse" x="0" y="0" width="${W}" height="${H}"><path fill="#fff" d="M0 0H${W}V${H}H0Z"/><rect class="g1"/><rect class="g2"/><rect class="g3"/></mask><g mask="url(#gap)">${ground}<path class="drop"/></g>`
+ [1, 5, 10, 15, 20].map((n) => `<text x="${x(n)}" y="${B + 28}" text-anchor="middle">${n}</text>`).join('')
+ `<path class="curve" d="M${L} ${p[0]}${p.slice(1).map((v, i) => `C${x(i + 1) + step / 3} ${p[i] + m[i] / 3} ${x(i + 2) - step / 3} ${v - m[i + 1] / 3} ${x(i + 2)} ${v}`).join('')}"/>`
+ tries.map((one, i) => `<circle class="try${i === top ? ' top' : ''}" cx="${x(i + 1)}" cy="${y(one[1])}" r="${i === top ? 6 : 4.5}"/>`).join('')
+ `<text class="best" x="${x(top + 1) + 12}" y="${y(lead) + 4.5}">${tr('Best: ', '最好的一个：')}${lead.toFixed(1)}</text><text class="has" text-anchor="end" x="${W - 10}">${tr('What a result has to reach', '及格线')}</text><circle class="bead" r="6"/><text class="needs-it"></text>`;
const has = $('.has', svg); has.setAttribute('y', p[Math.floor((W - 10 - L - has.getBBox().width) / step)] + 22); clear('.g1', '.best'); clear('.g2', '.has'); set(at);
}
function set(n) {
at = n; const need = line[n - 1], chance = Math.round(100 * (1 - (1 - luck) ** n)), near = Math.abs(need - lead) < .05 ? 2 : 1, says = need.toFixed(near), words = $('.needs-it', svg);
range.value = n; range.style.setProperty('--at', `calc(10px + (100% - 20px)*${(n - 1) / (N - 1)})`); range.setAttribute('aria-valuetext', tr(`${n} versions, ${chance}%, needs ${says}`, `${n} 个版本，${chance}%，需要 ${says}`));
$('#need').textContent = chance + '%'; $('#many').textContent = $('#count').textContent = n;
words.textContent = tr('Needs ', '需要 ') + says; const wide = words.getBBox().width, from = Math.min(W - wide, Math.max(L, x(n) - wide / 2)), high = Math.min(p[n - 1] - 13, p[Math.min(N - 1, Math.ceil((from + wide - L) / step))] - 9);
words.setAttribute('x', from); words.setAttribute('y', high); clear('.g3', '.needs-it'); $('.drop', svg).setAttribute('d', `M${x(n)} ${B}V${high}`); const bead = $('.bead', svg); bead.setAttribute('cx', x(n)); bead.setAttribute('cy', p[n - 1]);
write($('#stands'), tr(`${ahead === all.length ? `${count(ahead, true)} versions, all` : `${count(ahead, true)} of ${count(all.length)} versions`} ahead of the list. After ${count(n)} ${n > 1 ? 'tries' : 'try'} a result needs ${says} points; the best has ${lead.toFixed(near)}.`, `${ahead === all.length ? `${count(ahead)}个版本都` : `${count(all.length)}个版本里有${count(ahead)}个`}跑赢了股票池。试了${count(n)}次，要领先 ${says} 个百分点才算数，最好的一个是 ${lead.toFixed(near)}。`));
}
svg.onpointermove = svg.onclick = (e) => {
const {left, top: over} = svg.getBoundingClientRect(), far = (i) => Math.hypot(e.clientX - left - x(i + 1), e.clientY - over - y(all[i])), i = all.map((_, i) => i).sort((a, b) => far(a) - far(b))[0]; tip.hidden = far(i) > 20; if (tip.hidden) return;
write(tip, `<b>${safe(tries[i][0])}</b>${told(tries[i])}`); tip.style.left = Math.min(W - tip.offsetWidth, Math.max(0, x(i + 1) - tip.offsetWidth / 2)) + 'px'; tip.style.top = y(all[i]) + 14 + 'px';
};
svg.onpointerleave = () => { tip.hidden = true; }; svg.setAttribute('aria-label', tries.map((one) => `${one[0]}: ${told(one)}`).join('; ')); range.oninput = () => { own = true; set(+range.value); };
draw(); new ResizeObserver(draw).observe(svg);
if (!still.matches) seen(svg, .6, () => { const start = performance.now(); (function sweep(time) { if (own) return; const part = clamp((time - start) / 1800); set(Math.round(1 + (tries.length - 1) * (1 - (1 - part) ** 2))); if (part < 1) requestAnimationFrame(sweep); })(start); });
})();
$('#ideas').innerHTML = [...new Set([1, 2, 3, study.best, 4])].map((i) => tests[i]).filter(Boolean).slice(0, 4).map((x, i) => `<li style="--n:${i}"><p>${safe(x.change || x.idea)}</p><small><b>${safe(x.name)}</b>${lasted(x.lasts)}${verdict(x.passed)}</small></li>`).join('');
$('#lesson').classList.toggle('long', study.lesson.length > (zh ? 60 : 130)); $('#lesson').innerHTML = `<p>${safe(study.lesson)}</p><small>${tile('research')}<b>${safe(study.title)}</b><code>${safe(study.id)}</code></small>`;
$('#days').innerHTML = `<li class="next" style="--n:0"><i></i><b>${safe(day.daily[1].split(' · ')[1] || day.daily[1])}</b><span>${safe(day.daily[0])} ${safe(day.daily[1].split(' · ')[0])}</span></li>` + day.before.map((x, i) => `<li style="--n:${i + 1}"><i></i><b>${safe(x.date)}</b><span>${safe(x.told)}</span></li>`).join('');
$$('.cards>article').forEach((card) => seen(card, .35, () => card.classList.add('seen')));
$('.hosts').onchange = () => { const at = $('.hosts input:checked').value; for (const one of ['codex', 'claude', 'terminal']) $('#' + one).hidden = one !== at; };
$('#start').onclick = async (e) => {
const button = e.target.closest('[data-copy]'); if (!button) return;
const words = button.previousElementSibling; let done = false;
try { await navigator.clipboard.writeText(words.textContent); done = true; } catch { getSelection().selectAllChildren(words); }
$('span', button).textContent = done ? tr('Copied', '已复制') : tr('Selected', '已选中'); $('#copied').textContent = done ? tr('Message copied.', '消息已复制。') : tr('Message selected. Use your device’s Copy command.', '消息已选中，请用设备自带的复制功能。');
setTimeout(() => { $('span', button).textContent = tr('Copy', '复制'); $('#copied').textContent = ''; }, 1900);
};
$('#mail').onclick = async () => {
const told = $('#mailed'); let done = false;
try { await navigator.clipboard.writeText('hello@alphalattice.dev'); done = true; } catch { getSelection().selectAllChildren($('#mail')); }
told.textContent = done ? tr('Address copied', '地址已复制') : tr('Address selected', '地址已选中');
setTimeout(() => { told.textContent = ''; }, 2400);
};
function atmosphere() {
const surface = $('#atmosphere'), ctx = surface.getContext('2d'), W = surface.width = 440, H = surface.height = 280, data = ctx.createImageData(W, H), pixels = data.data, tones = [0, 0, 0].map(() => new Float32Array(W * H));
let seed = 397;
const grid = Float32Array.from({length: 65536}, () => ((seed = seed * 16807 % 2147483647) / 2147483647) - .5), mix = (a, b, u) => a + (b - a) * u, smooth = (x) => x * x * (3 - 2 * x), bell = (x) => Math.exp(-x * x);
const wave = (x, y) => { const u = Math.floor(x), v = Math.floor(y), a = smooth(x - u), b = smooth(y - v), off = (u + v * 256) & 65535; return mix(mix(grid[off], grid[(off + 1) & 65535], a), mix(grid[(off + 256) & 65535], grid[(off + 257) & 65535], a), b); };
for (let i = 0; i < W * H; i++) {
const x = i % W / W, y = Math.floor(i / W) / H, f = wave(x * 3 + 10, y * 3.6) * .6 + wave(x * 8, y * 7) * .22 + wave(22 * x, 14 * y) * .06, cloud = wave(x * 5 + 1, y * 4 + 2) * .48 + wave(x * 14, y * 12 + 1) * .22 + wave(31 * x, y * 26) * .065, l = .53 - .38 * x + .08 * Math.sin(.3 + 4.75 * x) + .13 * f;
const a = bell((y - l) / .32) * bell((x - .55) / .70) * (1 + .56 * cloud), b = bell((y - l - .06) / (.085 + .085 * x)) * bell((x - .79) / .35) * (1 + cloud), c = bell((y - .42 - x * .33 + .065 * f) / (.057 + x * .11)) * bell((x - .16) / .35) * (1 + .65 * f), e = bell((y - .32 - .36 * x + .26 * f) / .16) * bell((x - .18) / .48), r = bell((y - .66 + .08 * x + .075 * f) / .19) * bell((x - .7) / .5) * (1 + .66 * cloud);
const low = (.32 + .75 * a) * (.7 + .3 * bell((y - .25) / .4)), shade = bell((x - .52) / .34) * bell((y - .265) / .22), ambient = 12 + 15 * low + 5 * f + 5 * cloud + grid[(i * 13 + (i % W) * 9) & 65535] * 3;
tones[0][i] = ambient + (24 * a + 62 * b + 95 * c + 28 * e + 25 * r) * (1 - .55 * shade); tones[1][i] = ambient + (52 * a + 74 * b + 87 * c + 43 * e + 31 * r) * (1 - .51 * shade); tones[2][i] = ambient + (66 * a + 90 * b + 84 * c + 49 * e + 36 * r) * (1 - .51 * shade);
}
const soften = (tone, n, by, rows, next, spread) => {
const r = Math.max(1, Math.round((Math.sqrt(4 * spread * spread + 1) - 1) / 2)), line = new Float32Array(n);
for (let k = 0; k < 3 * rows; k++) {
const start = k % rows * next, at = (i) => tone[start + Math.min(n - 1, Math.max(0, i)) * by]; let sum = 0;
for (let i = -r; i <= r; i++) sum += at(i);
for (let i = 0; i < n; i++) { line[i] = sum / (2 * r + 1); sum += at(i + r + 1) - at(i - r); }
for (let i = 0; i < n; i++) tone[start + i * by] = line[i];
}
};
for (const tone of tones) { soften(tone, W, 1, H, W, 15 * W / surface.offsetWidth); soften(tone, H, W, W, 1, 15 * H / surface.offsetHeight); }
for (let i = 0; i < W * H; i++) {
const [r, g, b] = tones.map((tone) => tone[i]), grey = .06 * (.213 * r + .715 * g + .072 * b);
[[r, 18], [g, 26], [b, 27]].forEach(([v, under], k) => { pixels[4 * i + k] = .93 * (.94 * v + grey) + .07 * under; }); pixels[4 * i + 3] = 255;
}
ctx.putImageData(data, 0, 0);
}
draw(); measure(); tell(); if (still.matches) { finish(); tell(); } else { control(); seen(frame, .3, () => { if (!going && now === 0) go(0); }); }
atmosphere(); linked();

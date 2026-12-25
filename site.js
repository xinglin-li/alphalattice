'use strict';
const $ = (q, r = document) => r.querySelector(q), $$ = (q, r = document) => [...r.querySelectorAll(q)];
const still = matchMedia('(prefers-reduced-motion:reduce)'), study = STUDY.en, tests = study.rows.filter((x) => x.deep === 2), best = tests[study.best];
const icon = (name) => `<svg aria-hidden="true"><use href="#${name}"/></svg>`, clamp = (v) => Math.min(1, Math.max(0, v));
const safe = (text) => String(text).replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})[c]);
const write = (node, html) => { if (node.kept !== html) node.innerHTML = node.kept = html; };
/* A time and a share as the Workbench writes them. */
const lasted = (seconds) => { const all = Math.round(seconds), m = Math.floor(all / 60); return m ? `${m} min ${all % 60} s` : `${all} s`; };
/* A date never breaks at the end of a line. */
const dated = (text) => safe(text).replace(/\d{4}-\d\d-\d\d/g, '<span class="whole-word">$&</span>');
const share = (v, places = 1) => `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(places)}%`;

/* ---- the research log ---- */
const TILE = {work: ['', 'w-researchlog'], person: ['blue', 'w-person'], backtest: ['teal', 'w-backtests'], strategy: ['', 'w-strategies'], rebalance: ['', 'w-rebalance'], 'Daily update': ['', 'w-day'], Research: ['blue', 'w-researchlog'], Backtest: ['teal', 'w-backtests'], 'Factor test': ['', 'w-factortests']};
const tile = (kind) => `<i class="tile ${TILE[kind][0]}">${icon(TILE[kind][1])}</i>`, named = (kind, name) => `<span class="name">${tile(kind)}<b>${safe(name)}</b></span>`;
const frame = $('#window'), said = $('#said'), rows = $('#rows'), chosen = $('#chosen'), had = study.works.length;
$('#works').innerHTML = `<div class="head"><span>Research</span><span>Conclusion</span><span class="n">Steps</span><span>Duration</span><span>Finished</span></div>`
  + `<div class="new" id="fresh">${named('Research', study.title)}<span class="state"><i class="spin"></i>Running</span><span class="n">1</span><span id="freshTime"></span><span></span></div>`
  + study.works.map(({kind, cells: [name, ...rest]}) => `<div>${named(kind, name)}${rest.map((x, i) => `<span${i === 1 ? ' class="n"' : ''}>${safe(x)}</span>`).join('')}</div>`).join('') + '<div class="foot" id="foot"></div>';
function logged(on) {
  const all = had + on, of = (kind) => study.works.filter((x) => x.kind === kind).length + (kind === 'Research' ? on : 0);
  write($('#kinds'), `<span class="on">All <b>${all}</b></span>` + ['Research', 'Backtest', 'Factor test', 'Daily update'].map((kind) => `<span>${kind} <b>${of(kind)}</b></span>`).join(''));
  write($('#foot'), `<span>${all} of ${all} entries</span>`);
}

/* ---- the study's steps ---- */
const line = (x, i) => {
  const last = i === study.rows.length - 1, end = last || x.deep === 1 && study.rows[i + 1]?.deep === 2;
  const joins = x.deep === 0 ? '' : x.deep === 1 ? `<i class="in last${end ? ' end' : ''}"></i>` : `<i class="in off"></i><i class="in last${last ? ' end' : ''}"></i>`;
  return `<li${x.deep < 2 ? ' class="whole"' : ''}><button type="button" class="face" data-row="${i}"><span class="words">${joins}${tile(x.kind)}<b>${safe(x.name)}</b></span><span class="lasted">${x.lasts ? lasted(x.lasts) : ''}</span><span class="more">${safe(x.more)}</span><span class="lane"><i style="--from:${(100 * x.from / study.lasts).toFixed(2)};--part:${(100 * x.lasts / study.lasts).toFixed(2)}"></i></span></button></li>`;
};
$('#name').textContent = study.title; $('#ident').textContent = study.id;
rows.style.setProperty('--rows', study.rows.length); rows.innerHTML = study.rows.map(line).join('');
const lines = $$('li', rows), bars = $$('.lane i', rows), verdict = (x) => `<span class="passed${x.passed ? '' : ' no'}">${icon(x.passed ? 'w-passed' : 'w-failed')}${x.passed ? 'Passed' : 'Failed'}</span>`;
const result = (x) => x.said || (x.t === undefined ? lasted(x.lasts) : `t ${x.t.toFixed(2)}, above the threshold of ${study.mark.toFixed(2)}.`);
function choose(i) {
  const x = study.rows[i];
  lines.forEach((one, at) => one.classList.toggle('on', at === i));
  write(chosen, x ? `<b>${safe(x.name)}</b>${x.passed ? verdict(x) : ''}<p>${safe(result(x))}</p>` : '');
}

/* ---- the report: its conclusion, the best test's figures, and its course beside its benchmark's ---- */
function course({curve, days, years, names, H}) {
  const W = 744, L = 62, R = 560, T = 12, B = H - 30, all = curve.flatMap((p) => p.slice(1)), most = Math.max(...all), low = Math.min(0, ...all), by = [10, 25, 50, 100, 200, 500].find((v) => (most - low) / v <= 4) || 1000, top = most + (most - low) * .04;
  const x = (i) => L + (R - L) * i / (days - 1), y = (v) => B - (B - T) * (v - low) / (top - low), path = (at) => 'M' + curve.map((p) => `${x(p[0]).toFixed(1)} ${y(p[at]).toFixed(1)}`).join('L'), end = curve.at(-1);
  let ticks = ''; for (let v = Math.ceil(low / by) * by; v <= top; v += by) ticks += `<text x="0" y="${y(v) + 4}">${v ? share(v, 0) : '0%'}</text>`;
  const year = years.map(([i, word]) => `<text x="${x(i)}" y="${H - 6}" text-anchor="middle">${word}</text>`).join(''), gap = Math.max(0, 40 - Math.abs(y(end[1]) - y(end[2])));
  return `<svg class="plot" viewBox="0 0 ${W} ${H}" role="img" aria-label="${safe(names[0])} ${share(end[1])}, ${safe(names[1])} ${share(end[2])}">${ticks}${year}<path class="floor" d="M${L} ${y(0)}H${R}"/><path class="course" d="${path(2)}"/><path class="course own" d="${path(1)}"/>`
    + `<g class="ends"><circle cx="${R}" cy="${y(end[2])}" r="4"/><g class="own"><circle cx="${R}" cy="${y(end[1])}" r="4"/></g><text class="ours" x="${R + 14}" y="${y(end[1]) - 2}">${safe(names[0])}</text><text class="ours" x="${R + 14}" y="${y(end[1]) + 14}">${share(end[1])}</text><text x="${R + 14}" y="${y(end[2]) + gap}">${safe(names[1])}</text><text x="${R + 14}" y="${y(end[2]) + gap + 16}">${share(end[2])}</text></g></svg>`;
}
const [excess, span, t, mark, sharpe, itsSharpe, fall, itsFall, ahead] = study.figures;
$('#report').innerHTML = `<h3>Conclusion</h3><p class="quiet">${safe(study.ask)}</p><p>${safe(study.answer)}</p><div class="best">Best test<b>${safe(best.name)}</b>${verdict(best)}</div>`
  + `<div class="card"><div class="strip"><div>Annual excess<b class="up">${excess}</b>${span}</div><div>t value<b>${t}</b>Threshold ${mark}</div><div>Sharpe<b>${sharpe}</b>Benchmark ${itsSharpe}</div><div>Max drawdown<b>${fall}</b>Benchmark ${itsFall}</div></div><p class="lead-line"><b>${ahead}</b>Excess</p><div style="padding:2px 16px 0">${course({...study, names: [best.name, 'Equal-weight benchmark'], H: 216})}</div></div>`;

/* ---- the tests: each by its t value, in the order they were made, under the mark that rises with their count ---- */
function road() {
  const W = 744, H = 258, L = 40, R = 566, T = 32, B = 224, n = tests.length, high = Math.ceil(Math.max(...tests.flatMap((x) => [x.t, x.mark]))), low = Math.floor(Math.min(0, ...tests.map((x) => x.t)));
  const x = (i) => L + 14 + (R - L - 14) * i / (n - 1), y = (v) => B - (B - T) * (v - low) / (high - low), own = new Set(); for (let i = study.best; i >= 0 && !own.has(i); i = tests[i].way) own.add(i);
  let out = ''; for (let v = low; v <= high; v++) out += `<text x="18" y="${y(v) + 4}" text-anchor="end">${v < 0 ? '−' + -v : v}</text>`;
  tests.forEach((_, i) => { if (i % 2 === 0) out += `<text x="${x(i)}" y="${H - 8}" text-anchor="middle">${i + 1}</text>`; });
  out += `<text x="${R + 24}" y="${H - 8}">Test order</text><text x="${R + 24}" y="${y(study.mark) + 24}">Threshold ${study.mark.toFixed(2)}</text>`;
  tests.map((one, i) => [one, i]).filter(([one]) => one.way >= 0).sort(([, a], [, b]) => own.has(a) - own.has(b)).forEach(([one, i]) => { out += `<path class="way${own.has(i) ? ' own' : ''}" style="--n:${i}" d="M${x(one.way)} ${y(tests[one.way].t)}V${y(one.t)}H${x(i)}"/>`; });
  out += `<g class="mark-cover"><path class="mark" d="M${tests.map((one, i) => `${x(i)} ${y(one.mark)}`).join('L')}H${R + 16}"/></g>`;
  // a name stands beside its dot where nothing else does; the others are told when they are pointed at
  const taken = [[R + 20, y(study.mark) + 10, R + 130, y(study.mark) + 30], ...tests.map((one, i) => [x(i) - 6, y(one.t) - 6, x(i) + 6, y(one.t) + 6]), ...tests.map((one, i) => [x(i) - (i ? 22 : 0), y(one.mark) - 6, x(i) + 22, y(one.mark) + 6]), ...tests.filter((one) => one.way >= 0).flatMap((one) => { const i = tests.indexOf(one), a = x(one.way), b = x(i), c = y(tests[one.way].t), d = y(one.t); return [[a, d - 1, b, d + 1], [a - 1, Math.min(c, d), a + 1, Math.max(c, d)]]; })];
  const order = [study.best, 0, n - 1, ...tests.keys()].filter((v, i, a) => a.indexOf(v) === i), label = new Map();
  for (const i of order) {
    const word = i === study.best ? `${tests[i].name} ${tests[i].t.toFixed(2)}` : tests[i].name, wide = word.length * 6.7, a = x(i), b = y(tests[i].t);
    for (const [dx, dy, anchor] of [...i === n - 1 ? [[14, 4, 'start']] : [], [0, -12, i === study.best ? 'end' : 'middle'], [12, 4, 'start'], [0, 22, 'middle'], [-12, 4, 'end'], [0, 22, 'start'], [0, 22, 'end']]) {
      const from = a + dx - (anchor === 'end' ? wide : anchor === 'middle' ? wide / 2 : 0), box = [from, b + dy - 11, from + wide, b + dy + 3];
      if (box[0] < L - 6 || box[2] > W || box[1] < 0 || box[3] > B + 8 || taken.some((o) => box[0] < o[2] && box[2] > o[0] && box[1] < o[3] && box[3] > o[1])) continue;
      taken.push(box); label.set(i, `<text class="label${i === study.best ? ' ours' : ''}" style="--n:${i}" x="${a + dx}" y="${b + dy}" text-anchor="${anchor}">${safe(word)}</text>`); break;
    }
  }
  tests.forEach((one, i) => { const left = i > n / 2; out += (label.get(i) || '') + `<g class="dot${own.has(i) ? ' own' : ''}${one.passed ? ' is-passed' : ''}" data-test="${i}" style="--n:${i}">${i === study.best ? `<circle class="halo" cx="${x(i)}" cy="${y(one.t)}" r="10"/>` : ''}<circle cx="${x(i)}" cy="${y(one.t)}" r="4.5"/><circle class="hit" cx="${x(i)}" cy="${y(one.t)}" r="15"/><text class="told" x="${x(i) + (left ? -14 : 14)}" y="${y(one.t) + 4}" text-anchor="${left ? 'end' : 'start'}">${safe(one.name)} ${one.t < 0 ? '−' : ''}${Math.abs(one.t).toFixed(2)}</text></g>`; });
  return `<svg class="plot" viewBox="0 0 ${W} ${H}" role="img" aria-label="${n} tests by t value. ${study.passed} stand above the threshold of ${study.mark.toFixed(2)}.">${out}</svg>`;
}
const ranked = tests.map((x, i) => [x, i]).sort(([a], [b]) => b.t - a.t);
$('#tests').innerHTML = `<header><h3>t value of each test, in order</h3><span><span class="way-key own">Path to the best test</span><span class="way-key">Other changes</span></span></header><div class="card"><p class="lead-line"><b>t ${best.t.toFixed(2)}</b>Passed. Threshold ${study.mark.toFixed(2)}; it rises with each further test.</p><div style="padding:4px 16px 6px">${road()}</div></div>`
  + `<h3>Result of each test</h3><div class="table results"><div class="head"><span>Test</span><span>Result</span><span>Annual excess</span><span>t value</span><span>Max drawdown</span></div>${ranked.map(([x, i]) => `<div data-test="${i}"><b>${safe(x.name)}</b><span>${verdict(x)}</span><span${x.yearly > 0 ? ' class="up"' : ''}>${share(x.yearly)}</span><span>${x.t < 0 ? '−' : ''}${Math.abs(x.t).toFixed(2)}</span><span>${share(x.fall)}</span></div>`).join('')}</div>`;
$('#tests').onpointerover = (e) => { const at = e.target.closest('[data-test]')?.dataset.test; $$('#tests [data-test]').forEach((one) => one.classList.toggle('lit', one.dataset.test === at)); $('#tests .plot').classList.toggle('asked', at !== undefined); };
$('#tests').onpointerleave = () => { $$('#tests .lit').forEach((one) => one.classList.remove('lit')); $('#tests .plot').classList.remove('asked'); };

/* ---- the day: the strategy beside its index, and what the day added and cut ---- */
const day = study.day, crumb = (word, rest = '') => `<div class="crumb"><span>S&amp;P 500 + Nasdaq-100</span>${icon('chevron')}<b>${word}</b><span class="when">${rest}<time>${day.date}</time></span></div>`;
function moves() {
  const top = Math.ceil(Math.max(...day.changes.flatMap((x) => [x.was, x.now]))), at = (v) => (100 * v / top).toFixed(2);
  return day.changes.slice(0, 5).map((x, i) => `<li class="${x.by > 0 ? 'more-of' : 'less-of'}" style="--was:${at(x.was)};--now:${at(x.now)};--n:${i}"><b>${safe(x.name)}</b><small>${safe(x.ticker)}</small><span class="reach"><i class="bar"></i><i class="was"></i><i class="now"></i></span><span>${x.was && x.now ? `${x.was.toFixed(2)} → <b>${x.now.toFixed(2)}%</b>` : x.now ? `New <b>${x.now.toFixed(2)}%</b>` : `${x.was.toFixed(2)}% → <b>exited</b>`}</span><span class="by">${x.by > 0 ? '+' : '−'}${Math.abs(x.by).toFixed(2)}</span></li>`).join('');
}
$('#day').innerHTML = crumb('Overview', `<span>${day.daily[0]} <b>${day.daily[1].split(' ')[0]}</b> ${day.daily[1].split(' ').slice(1).join(' ')}</span>`)
  + `<div class="card lead-card"><header>${tile('strategy')}<h3>${safe(day.strategy)}</h3></header><p class="lead-line"><b>${day.settled ? safe(day.settled) : 'Not settled'}</b>${safe(day.waits || '')}</p><div style="padding:0 16px">${course({...day, names: [day.strategy, 'S&P 500'], H: 218})}</div><p class="fine-line">${day.span[0]} to ${day.span[1]}<span>Backtest · after costs · survivorship bias</span></p></div>`
  + `<div class="card"><header>${tile('rebalance')}<h3>Rebalance</h3></header><p class="lead-line"><b>${day.counts.opened + day.counts.exited + day.counts.increased + day.counts.reduced}</b>New ${day.counts.opened} · Increased ${day.counts.increased} · Reduced ${day.counts.reduced} · Exited ${day.counts.exited}</p><ol class="moves">${moves()}</ol></div>`;

/* ---- the risks: each company on watch, the reviewer's concern, and the filing's own words behind it ---- */
$('#risks').innerHTML = crumb('Risks') + `<div class="title"><h2>${safe(day.verdict)}</h2><span class="fact">${safe(day.read)}</span></div><div class="kinds">${day.tabs.map(([word, n], i) => `<span${i ? '' : ' class="on"'}>${safe(word)} <b>${n}</b></span>`).join('')}</div>`
  + `<div class="reading"><ol id="watch">${day.watch.map((x, i) => `<li><button type="button" data-watch="${i}"><b>${safe(x.name)}</b><span>${x.share}</span><small>${safe(day.topics[x.ticker] || '')}</small></button></li>`).join('')}</ol><article id="concern"></article></div>`;
function concern(i) {
  const x = day.watch[i], q = x.quote; let out = '', from = 0;
  q.marks.forEach(([a, b], n) => { out += safe(q.text.slice(from, a)) + `<mark style="--n:${n}">${safe(q.text.slice(a, b))}</mark>`; from = b; });
  $$('#watch button').forEach((one, at) => one.setAttribute('aria-pressed', at === i));
  $('#concern').innerHTML = `<header><h3>${safe(x.name)}</h3><small>${safe(x.ticker)}</small><span>${safe(day.topics[x.ticker] || '')}</span></header><h4>Risk</h4><p class="what">${safe(x.title)}</p><p>${safe(x.why)}</p><h4>Filing text<small>${safe(q.form)} · ${q.filed}</small><a href="${safe(q.address)}" target="_blank" rel="noopener">Open filing${icon('out')}</a></h4><blockquote>${out}${safe(q.text.slice(from))}</blockquote>`;
}
concern(0);
$('#watch').onclick = (e) => { const at = e.target.closest('[data-watch]')?.dataset.watch; if (at !== undefined) concern(+at); };

/* ---- which of its pages is read ---- */
let read = '';
const drawn = new Set();
function open(name) {
  if (name === read) return;
  read = name;
  for (const page of $$('.page')) { const on = page.id === (['log', 'day', 'risks'].includes(name) ? name : 'work'); page.classList.toggle('fresh', on && page.hidden); page.classList.toggle('draw', on && !drawn.has(name)); page.hidden = !on; }
  $$('.rail i').forEach((one) => one.classList.toggle('on', one.title === ({day: 'Overview', risks: 'Risks'}[name] || 'Research log')));
  for (const pane of $$('.pane')) { const on = pane.id === name; pane.hidden = !on; pane.classList.toggle('fresh', on && !drawn.has(name)); pane.classList.toggle('draw', on && !drawn.has(name)); }
  for (const tab of $$('[data-tab]')) { tab.setAttribute('aria-selected', tab.dataset.tab === name); tab.tabIndex = tab.dataset.tab === name ? 0 : -1; }
  if (name !== 'steps') drawn.add(name);
}

/* ---- the first stop: one clock, and everything drawn from what it reads ---- */
const TYPED = 2000, CAME = 2350, OPENS = 3500, RUN = 8600, END = OPENS + RUN, tick = 1000 / 30;
let now = 0, going = false, picked = false, before = 0;
function draw() {
  const at = Math.min(study.lasts, Math.max(0, now - OPENS) / RUN * study.lasts), over = now >= END, running = !over && now >= OPENS;
  const ended = tests.filter((x) => x.from + x.lasts <= at), begun = study.rows.filter((x) => x.from <= at), tested = ended.length === tests.length;
  frame.classList.toggle('running', running || !over && now >= CAME); frame.classList.toggle('typing', now < TYPED);
  logged(+(now >= CAME)); $('#fresh').classList.toggle('in', now >= CAME); $('#fresh').classList.toggle('pressed', now >= OPENS - 380);
  write($('#freshTime'), now >= CAME ? '0 s' : '');
  study.rows.forEach((x, i) => {
    const on = over || running && x.from <= at, busy = running && on && x.from + x.lasts > at;
    lines[i].classList.toggle('wait', !on); lines[i].classList.toggle('now', busy && x.deep === 2);
    bars[i].style.setProperty('--part', (100 * (busy ? at - x.from : x.lasts) / study.lasts).toFixed(2));
    if (x.deep < 2) $('.lasted', lines[i]).textContent = x.lasts ? lasted(busy ? at - x.from : x.lasts) : '';
    else for (const part of ['.lasted', '.more']) $(part, lines[i]).style.opacity = busy ? 0 : 1;
  });
  if (!picked) choose(over ? study.rows.indexOf(best) : ended.length ? study.rows.indexOf(ended.at(-1)) : -1);
  write($('#clock'), lasted(at)); write($('#stepCount'), String(over ? study.rows.length : begun.length)); write($('#testCount'), String(tests.filter((x) => over || x.from <= at).length || ''));
  write($('#state'), over ? `${icon('w-passed')}Passed ${study.passed}/${study.tried}` : `<i class="spin"></i>Running`);
  const words = Math.ceil(study.ask.length * clamp(now / TYPED)), last = tests.at(-1), told = over ? 1 : tested ? (at - last.from - last.lasts) / (study.lasts - last.from - last.lasts) : 0, answer = study.answer.split(' ');
  const log = ended.slice(-4).map((x) => `<li><span>${safe(x.name)}</span><span>${lasted(x.lasts)}</span></li>`).join('');
  if (stop < 2 || held === 'again') write(said, `<p class="ask">${safe(study.ask.slice(0, words))}</p>` + (now >= CAME ? `<p class="worked"><i></i>${over ? 'Worked' : 'Working'} for ${lasted(at)}</p>` + (tested ? `<p class="answer">${safe(answer.slice(0, Math.ceil(answer.length * told)).join(' '))}</p>` : `<ol class="log">${log}</ol>`) : ''));
}
/* The later stops go on with the conversation: what was asked next, and what came of it. */
function speak() {
  const talk = STOPS[stop].talk; if (!talk || held === 'again') return draw();
  write(said, `<div class="turn"><p class="ask">${dated(talk[0])}</p>${talk[1] ? `<p class="worked"><i></i>Worked for ${talk[1]}</p>` : ''}<p class="answer">${dated(talk[2])}</p></div>`);
}
function control() {
  const over = now >= END, word = over ? 'Replay' : going ? 'Pause' : 'Resume', play = $('#play');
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

/* ---- the stage: the window stays while the page goes by, and each stretch of it is one stop of the story.
   After archify's pinned stage (github.com/tt-a1i/archify, Apache-2.0). ---- */
const first = day.watch[0], STUDIED = `A real study of ${study.tried} tests on ${study.span} prices, with survivorship bias, replayed faster than it ran.`;
const STOPS = [
  {size: 1, title: 'Ask in one sentence.', body: 'Your agent runs every test, and each one keeps its time and its result.', basis: STUDIED, page: () => now < OPENS ? 'log' : 'steps'},
  {size: 1.5, title: 'Every test raises the bar.', body: `The more versions you try, the higher the threshold. ${study.passed} of ${study.tried} clear it.`, basis: STUDIED, page: (part) => part < .4 ? 'report' : 'tests'},
  {size: 1, title: 'See what each day changes.', body: 'The strategy beside the S&P 500, and what the day added and cut.', basis: `A real portfolio for ${day.date}. The curve is a backtest after costs, with survivorship bias.`, page: () => 'day',
    talk: [`Show me the positions for ${day.date}.`, lasted(day.took), `${day.counts.held} holdings: ${day.counts.opened} new, ${day.counts.exited} exited. ${day.verdict}. I’ve opened the day in your browser.`]},
  {size: 1, title: 'A risk comes with its source.', body: 'The reviewer’s concern, and the filing’s own words behind it.', basis: `A real review for ${day.date}, with an excerpt of the filing.`, page: () => 'risks',
    talk: [`Why is ${first.name} on watch?`, '', `${first.title}. It is in the ${first.quote.form} of ${first.quote.filed}, and I’ve opened the passage.`]},
];
const WHOLE = STOPS.reduce((all, x) => all + x.size, 0), STARTS = STOPS.map((_, i) => STOPS.slice(0, i).reduce((all, x) => all + x.size, 0));
const stage = $('.stage'), pin = $('.pin'), light = document.documentElement;
let stop = -1, held = '';
stage.style.setProperty('--stops', WHOLE);
$('#ticks').innerHTML = STOPS.map((x, i) => `<button type="button" data-stop="${i}" aria-label="${safe(x.title)}"></button>`).join('');
function where() {
  const room = stage.offsetHeight - pin.offsetHeight, gone = clamp((parseFloat(getComputedStyle(pin).top) - stage.getBoundingClientRect().top) / room), all = gone * WHOLE, at = STARTS.findLastIndex((from) => all >= from);
  return {gone, room, at, part: clamp((all - STARTS[at]) / STOPS[at].size)};
}
function tell() {
  const {gone, part, at} = where();
  if (at !== stop) {
    const first = stop < 0; stop = at; held = '';
    if (at > 0) finish();
    write($('#card'), `<h3>${STOPS[at].title}</h3><p>${STOPS[at].body}</p>`); write($('#basis'), STOPS[at].basis); speak();
    if (!first) { $('#card').classList.remove('swap'); void $('#card').offsetWidth; $('#card').classList.add('swap'); }
  }
  $$('#ticks button').forEach((one, i) => { one.style.setProperty('--full', (i < at ? 1 : i > at ? 0 : part).toFixed(3)); one.setAttribute('aria-current', i === at); });
  open(held === 'again' ? STOPS[0].page() : held || STOPS[at].page(part));
  light.style.setProperty('--gone', gone.toFixed(3)); light.style.setProperty('--light', clamp(1.15 - Math.max(0, -stage.getBoundingClientRect().bottom + innerHeight) / innerHeight).toFixed(3));
  $('.nav').classList.toggle('pinned', scrollY > 260);
}
let asked = false;
const soon = () => { if (!asked) { asked = true; requestAnimationFrame(() => { asked = false; tell(); }); } };
addEventListener('scroll', soon, {passive: true}); addEventListener('resize', soon);
$('#ticks').onclick = (e) => { const i = e.target.closest('[data-stop]')?.dataset.stop; if (i === undefined) return; const {room} = where(); scrollTo({top: scrollY + stage.getBoundingClientRect().top - parseFloat(getComputedStyle(pin).top) + room * (STARTS[i] + (+i ? .1 : 0)) / WHOLE}); };

/* A visitor who presses anything has taken over: the replay waits, and the page stays until the next stop. */
function again() { picked = false; held = ''; const {at} = where(); if (at) held = 'again'; now = 0; if (still.matches) finish(); else go(0); tell(); }
$('#play').onclick = () => { if (now >= END) again(); else if (going) halt(); else go(); };
$('#again').onclick = again;
rows.onclick = (e) => { const face = e.target.closest('.face'); if (!face) return; picked = true; if (going) halt(); choose(+face.dataset.row); };
$('.tabs').onclick = (e) => { const tab = e.target.closest('[data-tab]'); if (!tab) return; if (tab.dataset.tab !== 'steps') finish(); held = tab.dataset.tab; open(held); };
$('.tabs').onkeydown = (e) => { const by = {ArrowRight: 1, ArrowLeft: 2}[e.key], all = $$('[data-tab]'); if (!by) return; const next = all[(all.indexOf(document.activeElement) + by) % 3]; next.click(); next.focus(); };

/* ---- the light ---- */
function atmosphere() {
  const surface = $('#atmosphere'), ctx = surface.getContext('2d'), W = surface.width = 880, H = surface.height = 560, data = ctx.createImageData(W, H), pixels = data.data;
  let seed = 397;
  const grid = Float32Array.from({length: 65536}, () => ((seed = seed * 16807 % 2147483647) / 2147483647) - .5), mix = (a, b, u) => a + (b - a) * u, smooth = (x) => x * x * (3 - 2 * x), bell = (x) => Math.exp(-x * x);
  const wave = (x, y) => { const u = Math.floor(x), v = Math.floor(y), a = smooth(x - u), b = smooth(y - v), off = (u + v * 256) & 65535; return mix(mix(grid[off], grid[(off + 1) & 65535], a), mix(grid[(off + 256) & 65535], grid[(off + 257) & 65535], a), b); };
  for (let i = 0; i < W * H; i++) {
    const x = i % W / W, y = Math.floor(i / W) / H, f = wave(x * 3 + 10, y * 3.6) * .6 + wave(x * 8, y * 7) * .22 + wave(22 * x, 14 * y) * .06, cloud = wave(x * 5 + 1, y * 4 + 2) * .48 + wave(x * 14, y * 12 + 1) * .22 + wave(31 * x, y * 26) * .065, l = .53 - .38 * x + .08 * Math.sin(.3 + 4.75 * x) + .13 * f;
    const a = bell((y - l) / .32) * bell((x - .55) / .70) * (1 + .56 * cloud), b = bell((y - l - .06) / (.085 + .085 * x)) * bell((x - .79) / .35) * (1 + cloud), c = bell((y - .42 - x * .33 + .065 * f) / (.057 + x * .11)) * bell((x - .16) / .35) * (1 + .65 * f), e = bell((y - .32 - .36 * x + .26 * f) / .16) * bell((x - .18) / .48), r = bell((y - .66 + .08 * x + .075 * f) / .19) * bell((x - .7) / .5) * (1 + .66 * cloud);
    const low = (.32 + .75 * a) * (.7 + .3 * bell((y - .25) / .4)), shade = bell((x - .52) / .34) * bell((y - .265) / .22), ambient = 12 + 15 * low + 5 * f + 5 * cloud + grid[(i * 13 + (i % W) * 9) & 65535] * 3;
    pixels[4 * i] = ambient + (24 * a + 62 * b + 95 * c + 28 * e + 25 * r) * (1 - .55 * shade); pixels[4 * i + 1] = ambient + (52 * a + 74 * b + 87 * c + 43 * e + 31 * r) * (1 - .51 * shade); pixels[4 * i + 2] = ambient + (66 * a + 90 * b + 84 * c + 49 * e + 36 * r) * (1 - .51 * shade); pixels[4 * i + 3] = 255;
  }
  ctx.putImageData(data, 0, 0);
}
draw(); tell(); if (still.matches) finish(); else go(0); tell();
atmosphere();

'use strict';
const $ = (q, r = document) => r.querySelector(q), $$ = (q, r = document) => [...r.querySelectorAll(q)];
const still = matchMedia('(prefers-reduced-motion:reduce)'), study = STUDY.en, tests = study.rows.filter((x) => x.deep === 2);
const icon = (name) => `<svg aria-hidden="true"><use href="#${name}"/></svg>`;
const safe = (text) => text.replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})[c]);
/* A time as the Workbench writes it. */
const lasted = (seconds) => { const all = Math.round(seconds), m = Math.floor(all / 60); return m ? `${m} min ${all % 60} s` : `${all} s`; };

/* ---- the window: the study as the Workbench keeps it ---- */
const TILE = {work: ['', 'w-researchlog'], person: ['blue', 'w-person'], backtest: ['teal', 'w-backtests']}, frame = $('#window'), said = $('#said'), rows = $('#rows'), chosen = $('#chosen');
const tile = (kind) => `<i class="tile ${TILE[kind][0]}">${icon(TILE[kind][1])}</i>`;
const line = (x, i) => {
  const last = i === study.rows.length - 1, end = last || x.deep === 1 && study.rows[i + 1]?.deep === 2;
  const lines = x.deep === 0 ? '' : x.deep === 1 ? `<i class="in last${end ? ' end' : ''}"></i>` : `<i class="in off"></i><i class="in last${last ? ' end' : ''}"></i>`;
  return `<li><button type="button" class="face" data-row="${i}"><span class="words">${lines}${tile(x.kind)}<b>${safe(x.name)}</b></span><span class="lasted">${x.lasts ? lasted(x.lasts) : ''}</span><span class="more">${safe(x.more)}</span><span class="lane"><i style="--from:${(100 * x.from / study.lasts).toFixed(2)};--part:${(100 * x.lasts / study.lasts).toFixed(2)}"></i></span></button></li>`;
};
$('#name').textContent = study.title; $('#ident').textContent = study.id;
$('#stepCount').textContent = study.rows.length; $('#testCount').textContent = study.tried;
rows.innerHTML = study.rows.map(line).join('');
const lines = $$('li', rows), bars = $$('.lane i', rows), passed = `<span class="state">${icon('w-passed')}Passed</span>`;
const result = (x) => x.t ? `t ${x.t.toFixed(2)}, above the threshold of ${x.mark.toFixed(2)}.` : x.said;
function choose(i) {
  const x = study.rows[i];
  lines.forEach((one, at) => one.classList.toggle('on', at === i));
  chosen.innerHTML = `<b>${safe(x.name)}</b>${x.passed ? passed : ''}<p>${safe(result(x) || lasted(x.lasts))}</p>`;
}

/* ---- the replay: one clock, and everything drawn from what it reads ---- */
const TYPED = 1500, SENT = 420, RUN = 8600, tick = 1000 / 30;
let now = 0, going = false, taken = false, before = 0;
const END = TYPED + SENT + RUN;
function draw() {
  const at = Math.min(study.lasts, Math.max(0, now - TYPED - SENT) / RUN * study.lasts), over = now >= END, typing = now < TYPED, running = !over && now >= TYPED + SENT;
  const ended = tests.filter((x) => x.from + x.lasts <= at), tested = ended.length === tests.length;
  frame.classList.toggle('running', running); frame.classList.toggle('typing', typing);
  study.rows.forEach((x, i) => {
    const begun = running ? x.from <= at : over, busy = running && begun && x.from + x.lasts > at;
    lines[i].classList.toggle('wait', !begun); lines[i].classList.toggle('now', busy && x.deep === 2);
    bars[i].style.setProperty('--part', (100 * (busy ? at - x.from : x.lasts) / study.lasts).toFixed(2));
    if (x.deep < 2) $('.lasted', lines[i]).textContent = x.lasts ? lasted(busy ? at - x.from : x.lasts) : '';
    else for (const part of ['.lasted', '.more']) $(part, lines[i]).style.opacity = busy ? 0 : 1;
  });
  if (!taken) { const latest = ended.at(-1); if (over) choose(study.rows.findIndex((x) => x.t)); else if (latest) choose(study.rows.indexOf(latest)); else { chosen.innerHTML = ''; lines.forEach((one) => one.classList.remove('on')); } }
  $('#clock').textContent = lasted(at || 0);
  $('#state').innerHTML = over ? `${icon('w-passed')}Passed ${study.passed}/${study.tried}` : running ? `<i class="spin"></i>Running ${ended.length}/${study.tried}` : '';
  $('.title').style.visibility = running || over ? '' : 'hidden';
  const words = Math.min(study.ask.length, Math.ceil(study.ask.length * now / TYPED)), told = over ? 1 : tested ? (at - tests.at(-1).from - tests.at(-1).lasts) / (study.lasts - tests.at(-1).from - tests.at(-1).lasts) : 0, answer = study.answer.split(' ');
  const log = ended.slice(-4).map((x) => `<li><span>${safe(x.name)}</span><span>${lasted(x.lasts)}</span></li>`).join('');
  const talk = `<p class="ask">${safe(study.ask.slice(0, words))}</p>` + (running || over ? `<p class="worked"><i></i>${over ? 'Worked' : 'Working'} for ${lasted(at)}</p>` + (tested ? `<p class="answer">${safe(answer.slice(0, Math.ceil(answer.length * told)).join(' '))}</p>` : `<ol class="log">${log}</ol>`) : '');
  if (said.innerHTML !== talk) said.innerHTML = talk;
}
function control() {
  const over = now >= END, word = over ? 'Replay' : going ? 'Pause' : 'Resume', play = $('#play');
  play.title = word; play.setAttribute('aria-label', word);
  play.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${over ? 'M4 9a8.5 8.5 0 1 1 1 8M4 3v6h6' : going ? 'M8 6v12M16 6v12' : 'M7 4 19 12 7 20Z'}"/></svg>`;
}
function step(time) {
  if (!going) return;
  if (time - before >= tick) { now = Math.min(END, now + Math.min(80, time - before)); before = time; draw(); if (now >= END) { going = false; control(); return; } }
  requestAnimationFrame(step);
}
function go(from = now) { now = from; going = true; before = performance.now(); control(); requestAnimationFrame(step); }
function stop() { going = false; control(); }
$('#play').onclick = () => { if (now >= END) { taken = false; go(0); } else if (going) stop(); else go(); };
$('#again').onclick = () => { taken = false; if (still.matches) { now = END; draw(); } else go(0); };
/* A visitor who presses a step has taken over: the replay waits. */
rows.onclick = (e) => { const face = e.target.closest('.face'); if (!face) return; taken = true; if (going) stop(); choose(+face.dataset.row); };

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
const pin = () => $('.nav').classList.toggle('pinned', scrollY > 260);
addEventListener('scroll', pin, {passive: true}); pin();
if (still.matches) { now = END; draw(); control(); } else { draw(); go(0); }
atmosphere();

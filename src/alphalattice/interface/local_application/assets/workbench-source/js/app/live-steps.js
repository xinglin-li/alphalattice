/* How a work was done, step by step: a tree of its steps at the left, and beside it the one that is chosen, with what it was given
 * and what it came to; beside the whole stand its grades and what the next work should know (`/api/workbench/process`). A
 * step is a row of two lines with the tile of its kind, the lines that join a
 * step to the one it stands under, and the timeline that takes the place of the narrow tree. The first step is the whole; the
 * address names the one chosen (`step`), and the up and down keys go through the tree.
 * NOTICE names its source. */
const LiveSteps = (() => {
  const say = (key, slots) => t('workbench.page.steps_' + key, slots);
  const S = {work: '', chosen: null, folds: new Map(), shut: new Set(), whole: new Set(), side: 'went', timed: false};
  const OPEN = 20; // a tree of no more rows than this stands open

  /* ---- its times ---- */
  function lasted(seconds) {
    const all = Math.round(seconds), h = Math.floor(all / 3600), m = Math.floor(all % 3600 / 60);
    return seconds < 1 ? say('instant') : all < 60 ? t('workbench.page.duration_seconds', {n: all}) : h ? t('workbench.page.duration_hours', {h, m: String(m).padStart(2, '0')}) : say('lasted', {m, s: all % 60});
  }
  const timed = (x) => x.seconds === null ? say('under_way') : x.began === x.ended ? '' : lasted(x.seconds);
  const clock = (iso) => iso ? `${exactly(iso)}:${String(new Date(iso).getSeconds()).padStart(2, '0')}` : '';

  /* ---- the tree ---- */
  /* Each step with how deep it stands, what stands under it, and for each level above it whether that one goes on below. */
  function grown(all) {
    const by = new Map(all.map((x) => [x.key, {...x, under: [], deep: 0, on: []}]));
    for (const x of by.values()) { const up = by.get(x.parent); if (up) { up.under.push(x); x.up = up; x.deep = up.deep + 1; } }
    for (const x of by.values()) if (x.up) x.on = [...x.up.on, x !== x.up.under.at(-1)];
    return by;
  }
  /* A step that is one command and nothing else, as a try is, stands closed over it, and the command's own time is not said again. */
  const alone = (x) => x.under.length === 1 && x.under[0].began === x.began && x.under[0].ended === x.ended;
  const opened = (x, all) => S.folds.get(x.key) ?? (x.deep === 0 || all.size <= OPEN && !alone(x));
  function rows(all, chosen) {
    const above = new Set(); // what the chosen one stands under is open, however it was left
    for (let up = chosen.up; up; up = up.up) above.add(up.key);
    const seen = (x) => [x, ...(x.under.length && (above.has(x.key) || opened(x, all)) ? x.under.flatMap(seen) : [])];
    return seen([...all.values()][0]);
  }
  const mark = (x) => x.state === 'failed' ? html`<span class="step-mark" role="img" aria-label="${say('state_failed')}" data-tip="${say('state_failed')}">${icon('warning')}</span>` : '';
  const more = (x, headed = false) => [headed && x.state === 'running' || !headed && x.up && x.deep > 1 && alone(x.up) ? '' : timed(x), x.more].filter(Boolean).map((one) => html`<span class="num">${one}</span>`);
  function row(x, {chosen, shown, whole}) {
    const open = x.under.some((one) => shown.has(one.key)), lines = x.on.map((on, i) => html`<i class="step-line${on ? ' is-on' : ''}${i === x.on.length - 1 ? ' is-last' : ''}"></i>`);
    const from = 100 * (Date.parse(x.began) - whole.from) / whole.lasts, part = 100 * (Date.parse(x.ended || whole.until) - Date.parse(x.began)) / whole.lasts;
    const face = html`${lines}${Board.tile('step', x.kind)}<span class="step-words"><b data-tip="@overflow">${x.name}${mark(x)}</b><small>${more(x)}</small></span>${S.timed ? html`<span class="step-lane"><i class="step-bar" style="--step-from:${from.toFixed(3)}%;--step-part:${part.toFixed(3)}%"></i></span>` : ''}`;
    const fold = x.under.length ? btnAttrs(icon('chevron'), 'step-fold', x.key, 'icon-btn compact step-fold', html`aria-expanded="${open}" aria-label="${say(open ? 'fold' : 'unfold')}"`) : html`<i class="step-fold"></i>`;
    return html`<li class="step-row${x === chosen ? ' is-chosen' : ''}${open ? ' is-open' : ''}">${fold}${btnAttrs(face, 'step-open', x.key, 'step-face', x === chosen ? 'aria-current="step"' : '')}</li>`;
  }

  /* ---- the one that is chosen ---- */
  const tag = (word, ground) => html`<span class="kind is-${ground}">${word}</span>`, WAYS = {bad: 'pink', mid: 'amber', good: 'teal'};
  const card = (head, body) => html`<div class="step-card">${head ? html`<header>${head}</header>` : ''}${body}</div>`;
  const words = (one, key) => html`<p>${one.text}</p>${one.cut ? btn(say('whole_text'), 'step-whole', key, 'text-btn') : ''}`;
  /* A text with who said it, and the facts it names under it, each by its number. */
  function told(one, key) {
    const rests = one.rests_on?.length ? html`<details class="reveal-details is-plain"><summary>${say('rests_on', {n: count(one.rests_on.length)})}</summary><ol class="step-facts">${one.rests_on.map((fact) => html`<li>${fact}</li>`)}</ol></details>` : '';
    return one.who ? card(html`${Board.tile('step', one.person ? 'person' : 'agent')}<b>${one.who}</b>`, html`${words(one, key)}${rests}`) : html`<div class="step-said">${words(one, key)}</div>`;
  }
  const found = (one, key) => card(html`${Board.tile('step', one.ticker ? 'filing' : 'review')}<b>${one.name}</b>${one.ticker ? html`<small>${one.ticker}</small>` : ''}${one.says ? tag(one.says, WAYS[one.way]) : ''}${one.topic ? tag(one.topic, 'grey') : ''}`, html`${words(one, key)}${one.next ? html`<p class="page-next"><b>${t('workbench.board.next')}</b> ${one.next}</p>` : ''}`);
  const attempt = (one, i) => html`<li>${Board.state(one.ok ? 'passed' : 'failed', say(one.ok ? 'taken' : 'refused', {n: count(i + 1)}))}<small class="num">${clock(one.at)}</small><p>${one.said}</p></li>`;
  function part(one, key) {
    if (one.facts) return html`<dl class="step-given">${one.facts.map((fact) => html`<div><dt>${fact.label}</dt><dd>${fact.value}</dd></div>`)}</dl>`;
    if (one.findings) return html`${one.findings.map((x) => found(x, key))}`;
    if (one.printed) return html`<div class="step-said"><pre class="step-printed" tabindex="0" aria-label="${say('printed')}">${one.text}</pre>${one.cut ? btn(say('whole_text'), 'step-whole', key, 'text-btn') : ''}</div>`;
    if (one.attempts) return html`<ol class="step-attempts">${one.attempts.map(attempt)}</ol>`;
    return told(one, key);
  }
  function section(word, body, n = null) {
    if (isBlank(body)) return '';
    const shut = S.shut.has(word);
    return html`<section class="step-part"><header><h3>${say(word)}${n === null ? '' : html` <span class="page-count num">${count(n)}</span>`}</h3>${btnAttrs(icon('chevron'), 'step-shut', word, 'icon-btn compact', html`aria-expanded="${!shut}" aria-label="${say(shut ? 'unfold' : 'fold')}"`)}</header>${shut ? '' : html`<div class="step-holds">${body}</div>`}</section>`;
  }
  const inside = (x) => x.under.length && x.parent ? html`<ol class="step-inside">${x.under.map((one) => html`<li>${btnAttrs(html`${Board.tile('step', one.kind)}<span>${one.name}${mark(one)}</span><small>${more(one)}</small>`, 'step-open', one.key, 'step-link')}</li>`)}</ol>` : '';
  function went(x, whole) {
    const all = (parts) => html`${parts.map((one) => part(one, x.key))}`;
    return html`${section('given', all(whole.takes))}${section('came', all(whole.gives))}${section('inside', inside(x), x.under.length)}`;
  }
  const codesOf = (x) => { const all = [...new Set((x.refused || []).map(({code}) => code).filter(Boolean))]; return all.length ? html`<span class="mono">${all.join(' ')}</span>` : ''; };
  const facts = (x, busy) => kv([[say('began'), clock(x.began)], [say('ended'), clock(x.ended)], [say('took'), x.paused ? LiveRecord.unpaused(timed(x), x.paused) : timed(x)], [say('state'), say('state_' + x.state)], [say('code'), codesOf(x)], ...x.parent ? [] : [[say('busy'), lasted(busy)], [say('between'), x.seconds === null ? '' : lasted(Math.max(0, x.seconds - busy))]]].filter(([, value]) => value));
  function one(x, work, {busy}) {
    const whole = S.whole.has(x.key) && Researches.step(work, x.key).value?.step || x, body = went(x, whole), held = !isBlank(body), side = held ? S.side : 'facts';
    const tabs = tabStrip(say('views'), [...held ? ['went'] : [], 'facts'].map((key) => ({word: say('view_' + key), action: 'step-side', value: key, on: key === side})));
    return html`<article class="step-one" aria-label="${x.name}"><header class="step-head">${Board.tile('step', x.kind)}<h2>${x.name}</h2><small>${more(x, true)}</small>${x.state === 'done' ? '' : Board.state(x.state === 'failed' ? 'stopped' : 'running', say('state_' + x.state))}</header>${tabs}<div class="step-body" tabindex="0">${side === 'went' ? body : facts(x, busy)}</div></article>`;
  }

  /* ---- its grades, and what the next work should know ---- */
  const grade = (word, by, ic, state, rest = '') => html`<section class="step-grade" aria-label="${say(word)}"><header><h3>${say(word)}</h3><small>${icon(ic)}${say(by)}</small></header>${state}${rest}</section>`;
  const way = (one, body) => btnAttrs(body, 'step-open', one.step, 'step-link');
  /* Each by who gave it: the rules, another agent, and the market once the day has closed. */
  function grades(x, {lost, next}) {
    const day = x.update && Researches.days([x.update]).value?.days[x.update], part = day && day.net !== null ? Researches.share(day.net, 2) : '';
    const wasted = grade('lost', 'by_rule', 'gear', lost.length ? Board.state('watch', say('lost_n', {n: count(lost.length)})) : Board.state('passed', say('lost_none')), lost.length ? html`<ul>${lost.map((one) => html`<li>${way(one, html`<span>${one.said}</span><small class="num">${lasted(one.seconds)}</small>`)}</li>`)}</ul>` : '');
    const reviewed = day ? grade('review', 'by_agent', 'agent', LiveRecord.ended(x, day)) : '', tried = x.tries ? grade('tried', 'by_rule', 'gear', LiveRecord.ended(x)) : '';
    const market = day ? grade('after', 'by_market', 'rise', part ? html`<b class="num ${Board.toneOf(part)}">${part}</b>` : Board.state('waiting', say('after_waits'))) : '';
    return html`<aside class="step-grades" aria-label="${say('grades')}"><h2>${say('grades')}</h2>${wasted}${reviewed}${tried}${market}${next.length ? html`<h2>${say('next')}</h2><ol class="step-next">${next.map((one) => html`<li>${way(one, one.said)}</li>`)}</ol>` : ''}</aside>`;
  }

  /* ---- the page ---- */
  const bars = (n) => Array.from({length: n}, () => html`<span class="ph"></span>`);
  function page(x) {
    if (S.work !== x.id) Object.assign(S, {work: x.id, chosen: null, folds: new Map(), whole: new Set()});
    const {value, error} = Researches.steps(x.id), label = say('label');
    if (error && !value) return html`<div class="page-column is-thing">${notRead(say('not_read'), error, '', btn(t('Try again'), 'researches-again'))}</div>`;
    if (!value) return html`<div class="steps" aria-busy="true" aria-label="${t('Reading')}"><div class="steps-side">${bars(8)}</div><div class="step-one">${bars(4)}</div></div>`;
    const all = grown(value.steps), [root] = all.values(), asked = hashParams().get('step'), chosen = all.get(asked) || [...all.values()].find((one) => one.refused?.some(({call}) => call === asked)) || root, shown = rows(all, chosen);
    if (S.chosen?.key !== chosen.key) queueMicrotask(() => document.querySelector('.step-row.is-chosen')?.scrollIntoView({block: 'nearest', behavior: 'instant'}));
    S.chosen = chosen;
    const from = Date.parse(root.began), until = Date.parse(root.ended || new Date().toISOString()), at = {chosen, shown: new Set(shown.map((one) => one.key)), whole: {from, until: new Date(until).toISOString(), lasts: Math.max(1, until - from)}};
    const timeline = btnAttrs(icon('grouped'), 'step-timed', '', 'icon-btn compact', html`aria-pressed="${S.timed}" aria-label="${say('timeline')}" data-tip="${say('timeline')}"`);
    return html`<div class="steps${S.timed ? ' is-timed' : ''}${chosen === root ? ' is-whole' : ''}"><nav class="steps-side" aria-label="${label}"><header><h2>${label}</h2>${timeline}</header><ol class="steps-tree">${shown.map((one) => row(one, at))}</ol>${value.more ? html`<p class="page-note">${say('more', {n: count(value.more)})}</p>` : ''}</nav>${one(chosen, x.id, value)}${chosen === root ? grades(x, value) : ''}</div>`;
  }

  /* ---- what a press does ---- */
  function open(key) {
    const other = hashParams().get('step') !== key;
    replaceHash({step: key});
    patchMain();
    if (other) document.querySelector('.step-body')?.scrollTo({top: 0, behavior: 'instant'});
  }
  /* The one that is read never stands in what was folded away: the step that holds it is read instead. */
  function fold(key) {
    const shut = document.querySelector(`.step-fold[data-value="${CSS.escape(key)}"]`)?.getAttribute('aria-expanded') === 'true';
    S.folds.set(key, !shut);
    for (let up = S.chosen?.up; up && shut; up = up.up) if (up.key === key) replaceHash({step: key});
    patchMain();
  }
  const turn = (set, key) => { if (!set.delete(key)) set.add(key); patchMain(); };
  function keys(e) {
    const by = {ArrowDown: 1, ArrowUp: -1}[e.key], on = document.activeElement, all = $$('.steps .step-face');
    if (!by || !all.length || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || on && on !== document.body && !on.matches?.('.step-face, .step-fold, #main')) return false;
    const next = all[all.findIndex((one) => one.hasAttribute('aria-current')) + by];
    if (!next) return false;
    open(next.dataset.value);
    document.querySelector('.steps .step-face[aria-current]')?.focus({preventScroll: true});
    return true;
  }
  return {page, open, fold, keys, shut: (word) => turn(S.shut, word), wholly: (key) => { S.whole.add(key); patchMain(); }, timeline: () => { S.timed = !S.timed; patchMain(); }, side: (key) => { S.side = key; patchMain(); }};
})();

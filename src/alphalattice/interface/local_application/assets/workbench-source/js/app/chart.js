/* The pictures, in the form of MLflow's own charts (its experiment overview, Apache-2.0): bars, a few lines, rows lying down
 * and dots, each inside a figure's card (`Board.card`). One series is its light blue; gain and loss are its green and red.
 * Nothing stands behind what is drawn but the one dashed line a reader needs, with its name; one legend stands centred under
 * it, and a sheet says what stands under the pointer. */
const Chart = (() => {
  const say = (key, slots) => t('workbench.board.' + key, slots);
  const WIDE = 1000, HIGH = 300, plots = new Map(), drawn = new Set();
  const percent = (part) => signed(100 * part, 'ratio', 1).replace(/%?$/, '%');

  /* ---- the ground of every picture: its scale, its dashed line, the words under it, its legend and the sheet ---- */
  /* Whole steps from the lowest value to the highest, nothing among them, `most` steps at most; what is past the last by less
   * than a tenth of a step is drawn over its edge. */
  function scaleOf(values, most = 5) {
    const low = Math.min(0, ...values), high = Math.max(0, ...values), base = 10 ** Math.floor(Math.log10((high - low || 0.01) / most));
    const ends = (step) => [Math.floor(low / step + 0.1), Math.ceil(high / step - 0.1)], step = [1, 2, 2.5, 5, 10, 20].map((x) => x * base).find((x) => { const [a, b] = ends(x); return b - a <= most; });
    const [from, last] = ends(step), to = Math.max(last, from + 1);
    return {step, all: Array.from({length: to - from + 1}, (_, i) => (from + i) * step), top: (value) => 100 * (to - value / step) / (to - from)};
  }
  const places = (step) => String(Number(step.toPrecision(2))).split('.')[1]?.length || 0;
  const plain = (value, step) => value ? fmt(value, places(step)) : '0', parts = (value, step) => value ? signedShare(value, places(100 * step)) : '0%';
  const at = (part) => part.toFixed(2) + '%';
  /* Which of `n` places have a word under them: at most nine, evenly apart and the last among them; a narrow picture shows every
   * other one. */
  const placed = (n) => { const step = Math.ceil(n / 9); return Array.from({length: Math.ceil(n / step)}, (_, k) => n - 1 - k * step).reverse(); };
  const middle = (plot, i) => 100 * (plot.band ? (i + 0.5) / plot.n : i / (plot.n - 1 || 1));
  const sheet = (marks) => html`<svg viewBox="0 0 ${WIDE} ${HIGH}" preserveAspectRatio="none" aria-hidden="true">${marks}</svg>`;
  /* `plot` is what the pointer reads: `n` places, `band` where each is a bar's own slot, `tip(i)` what its sheet says, `dots(i)` how
   * high each line stands there, and `said()` the legend. `fields` stand one above the other over the same places, each with its
   * `scale`, the `words` of its marks, what is drawn, and its dashed `mark`: {value, name}, named in the legend so that its name
   * stands on nothing drawn. */
  function frame(id, plot, fields, {label, foot, beside = '', cls = ''}) {
    const once = drawn.has(id) ? '' : ' is-drawn', named = fields.find((x) => x.mark?.name)?.mark;
    plot.chosen = plots.get(id)?.chosen || null;
    plot.legend = () => html`${plot.said?.() || ''}${named ? keys([['level', named.name]]) : ''}`;
    plots.set(id, plot);
    drawn.add(id);
    const said = plot.legend();
    const field = ({name = '', scale, words, marks, mark}) => html`<div class="plot-part">${name ? html`<span class="plot-name">${name}</span>` : ''}<span class="plot-scale num" aria-hidden="true">${scale.all.map((value) => html`<i style="top:${at(scale.top(value))}">${words(value, scale.step)}</i>`)}</span><div class="plot-field">${marks}${mark ? html`<i class="plot-mark" style="top:${at(scale.top(mark.value))}"></i>` : ''}</div></div>`;
    return html`<figure class="page-picture${once}${cls}">
      <div class="page-plot${plot.band ? ' is-bands' : ''}" tabindex="0" role="group" data-plot="${id}" aria-label="${label}"${plot.chosen ? html` data-chosen style="${spanStyle(plot)}"` : ''}>${fields.map(field)}<div class="plot-over"><i class="plot-span" aria-hidden="true"></i><i class="plot-day" aria-hidden="true"></i><output class="plot-tip"></output></div></div>
      <div class="page-axis num${plot.n <= 9 ? ' is-few' : ''}" aria-hidden="true" style="--plot-of:${plot.n}">${foot.map(([i, word]) => html`<span style="left:${at(middle(plot, i))}">${word}</span>`)}</div>
      ${isBlank(said) && isBlank(beside) ? '' : html`<figcaption><span class="plot-said num">${said}</span>${beside}</figcaption>`}</figure>`;
  }
  /* What each kind of mark means, where a picture has more than one: [kind, word], and what stands behind the word (`tip`). */
  const keys = (legend) => legend.map(([kind, word, tip = '']) => html`<span class="is-key is-${kind}"${tip ? html` data-tip="${tip}" tabindex="0"` : ''}>${word}</span>`);
  const row = (cls, ink, word, value) => html`<span class="${cls}"${ink ? html` style="--dot-ink:${ink}"` : ''}><span>${word}</span><b>${value}</b></span>`;

  /* ---- a few lines over the same days ---- */
  const FEW = 40; // the most days a line bends through, a dot on each; a longer one runs straight from day to day and ends in one
  /* How far one is ahead of another: the difference of the two figures as they print, so that a reader can check it. */
  const ahead = (one, other) => (Math.round(1000 * one) - Math.round(1000 * other)) / 1000;
  function fallen(values) { let peak = -Infinity; return values.map((value) => { peak = Math.max(peak, 1 + value); return (1 + value) / peak - 1; }); }
  /* What a picture draws of its lines, the first of which the others are measured from: what each came to, how far the others
   * are ahead of the first, how far each stood below its own peak, or, of what is no return, its level. */
  const DRAWS = {
    net: (all) => all,
    excess: ([first, ...rest]) => rest.map((x) => ({...x, values: x.values.map((value, i) => ahead(value, first.values[i]))})),
    fall: (all) => all.map((x) => ({...x, values: fallen(x.values)})),
    level: (all) => all,
  };
  /* A strategy beside its index, `line` holding `{date, ours, index}`: ours is drawn over the index and measured from it. */
  const pair = (line, [ours, index]) => ({days: line.map((x) => x.date), lines: [['index', index], ['ours', ours]].map(([kind, name]) => ({kind, name, values: line.map((x) => x[kind])}))});
  /* A line's own look, wherever it is named: ours and the index have theirs in the sheet, one of a few brings its ink. */
  const look = (x) => `is-${x.kind || 'line'}${x.dashed ? ' is-dashed' : ''}`;
  /* The road through a line's points: straight, or bent as d3's curveMonotoneX bends it, which passes none of them by. */
  function road(points, bent) {
    if (!bent || points.length < 3) return points.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join('');
    const rise = points.slice(1).map(([x, y], i) => (y - points[i][1]) / (x - points[i][0])), last = rise.length;
    const lean = rise.slice(1).map((next, i) => (Math.sign(rise[i]) + Math.sign(next)) * Math.min(Math.abs(rise[i]), Math.abs(next), Math.abs(rise[i] + next) / 4)); // the days stand evenly
    const slope = [(3 * rise[0] - lean[0]) / 2, ...lean, (3 * rise[last - 1] - lean[last - 2]) / 2];
    return points.map(([x, y], i) => { if (!i) return `M${x.toFixed(1)} ${y.toFixed(1)}`; const [a, b] = points[i - 1], third = (x - a) / 3; return `C${(a + third).toFixed(1)} ${(b + third * slope[i - 1]).toFixed(1)} ${(x - third).toFixed(1)} ${(y - third * slope[i]).toFixed(1)} ${x.toFixed(1)} ${y.toFixed(1)}`; }).join('');
  }
  /* A value is said by `tell`, a mark of the scale by `words`. `line` and `names` for a strategy beside its index, or `days` and `lines` for a few, each `{name, ink, dashed, values}` and the
   * first the one the others are measured from; `draws` is which of the four it is, and with `under: 'fall'` a pair's falls stand
   * in a lower field under the same days. Under them stands each line's name with what its days came to, and `beside` how it was judged. */
  function lines(id, {line, names, days, lines: all, draws = 'net', under = '', tell = percent, words = draws === 'level' ? plain : parts, mark = null, label, beside = ''}) {
    const paired = Boolean(line);
    if (paired) ({days, lines: all} = pair(line, names));
    const few = days.length <= FEW, long = Date.parse(days.at(-1)) - Date.parse(days[0]) > 300 * 864e5;
    const kinds = [draws, under].filter(Boolean).map((kind, n) => { const shown = DRAWS[kind](all); return {kind, shown, scale: scaleOf(shown.flatMap((x) => x.values), n ? 3 : undefined)}; });
    const plot = {n: days.length, days, all, draws, paired, tell, spans: draws !== 'level'};
    const points = ({values}, scale) => values.map((value, i) => [WIDE * i / (days.length - 1 || 1), HIGH * scale.top(value) / 100]);
    const one = (x, scale, area) => { const through = points(x, scale), ink = x.ink ? html` style="--dot-ink:${x.ink}"` : ''; return area
      ? html`<path class="plot-area" d="${road(through, few)}V0H0Z"/>`
      : html`<path class="plot-line ${look(x)}"${ink} d="${road(through, few)}"/><path class="plot-ends ${look(x)}"${ink} d="${(few ? through : through.slice(-1)).map(([left, top]) => `M${left.toFixed(1)} ${top.toFixed(1)}h0`).join('')}"/>`; };
    const zero = ({scale, kind}) => mark && kind === draws ? mark : scale.all[0] < 0 && scale.all.at(-1) > 0 ? {value: 0} : null;
    const fields = kinds.map((field, n) => ({name: n ? say('below') : '', scale: field.scale, words, mark: zero(field), marks: html`${sheet(field.shown.map((x) => one(x, field.scale, n && x.kind === 'ours')))}${field.shown.map((x, i) => html`<i class="plot-dot ${look(x)}" aria-hidden="true" style="${x.ink ? `--dot-ink:${x.ink};` : ''}--dot-at:var(--plot-${n}-${i})"></i>`)}`}));
    plot.dots = (i) => kinds.flatMap((field, n) => field.shown.map((x, k) => [`--plot-${n}-${k}`, at(field.scale.top(x.values[i]))]));
    if (draws !== 'level' || all.length > 1) plot.said = () => legendOf(plot);
    /* The day under the pointer: where each line stands, and of a pair how far ours is ahead and how far below its peak. */
    plot.tip = (i) => {
      const told = readIn({all: kinds[0].shown}).map((x) => row(look(x), x.ink, paired && draws === 'excess' ? say('excess') : x.name, tell(x.values[i]))), excess = paired && draws === 'net' ? row('', '', say('excess'), percent(ahead(all[1].values[i], all[0].values[i]))) : '';
      return html`<b>${days[i]}</b>${told}${excess}${under ? row('', '', say('below'), percent(kinds[1].shown.at(-1).values[i])) : ''}`;
    };
    return frame(id, plot, fields, {label, beside, cls: few ? '' : ' is-long', foot: placed(days.length).map((i) => [i, long ? days[i].slice(0, 7) : days[i].slice(5)])});
  }
  /* What stands under the lines, by what they draw, over the days between two of their own: a span starts from nothing, and a
   * fall is from a peak in it. The index is read last, and of a pair the excess is said beside both. */
  const readIn = ({all}) => [...all].sort((a, b) => (a.kind === 'index') - (b.kind === 'index')), fell = ({values}, from, to) => Math.min(...fallen(values.slice(from, to + 1)));
  function told(plot, from, to) {
    const {all: [first, ...rest], draws, paired} = plot, moved = ({values}) => (1 + values[to]) / (1 + values[from]) - 1, excess = (x) => ahead(moved(x), moved(first));
    if (draws === 'level') return readIn(plot).map((x) => [x.name, x.values.at(-1), x]);
    if (draws === 'excess') return rest.map((x) => [paired ? say('excess') : x.name, excess(x), x]);
    if (draws === 'fall') return readIn(plot).map((x) => [x.name, fell(x, from, to), x]);
    return [...readIn(plot).map((x) => [x.name, moved(x), x]), ...(paired ? [[say('excess'), excess(rest[0])]] : [])];
  }
  /* The legend of the lines; a span drawn over them says its days first, and lets go at a press. */
  function legendOf(plot) {
    const {days, all, draws, paired, chosen, tell} = plot, [from, to] = chosen || [0, days.length - 1];
    const one = ([word, value, x]) => html`<span${x ? html` class="${look(x)}"${x.ink ? html` style="--dot-ink:${x.ink}"` : ''}` : ''}>${word} <b class="${x ? '' : Board.toneOf(tell(value))}">${tell(value)}</b></span>`;
    return html`${chosen ? html`<span>${days[from]} \u2013 ${days[to]}</span>` : ''}${told(plot, from, to).map(one)}${chosen ? html`${draws === 'net' && paired ? one([say('fall'), fell(all[1], from, to)]) : ''}${btnAttrs(icon('close'), 'plot-whole', '', 'icon-btn compact', html`aria-label="${say('whole')}" data-tip="${say('whole')}"`)}` : ''}`;
  }

  /* ---- bars and dots, each in its own place from the first to the last ---- */
  /* Bars from nothing up or down, their scale plain, in `parts` (0.05 is 5%) or as `words` say it: `rows` of {name, value, said, kind, key}; `kind` is gain, loss or rest, and none is the one
   * series' own; `said` is what the sheet says of it under its name, as [word, value]. A row with a `key` opens it (`act`). */
  function bars(id, {rows: all, label, parts: share = false, words = share ? parts : plain, mark = null, legend = [], act = 'card'}) {
    const scale = scaleOf([...all.map((x) => x.value), ...(mark ? [mark.value] : [])]), wide = 100 / all.length, open = Board.opened();
    const bar = (x, i) => {
      const from = scale.top(Math.max(x.value, 0)), to = scale.top(Math.min(x.value, 0)), place = `left:${at(i * wide)};width:${at(wide)};--bar-from:${at(from)};--bar-high:${at(to - from)}`;
      const cls = `plot-bar${x.kind ? ' is-' + x.kind : ''}${x.value < 0 ? ' is-below' : ''}${x.key && x.key === open ? ' is-on' : ''}${x.faded ? ' is-faded' : ''}`;
      return x.key ? btnAttrs('', act, x.key, cls, html`style="${place}" aria-label="${[x.name, ...x.said.flat()].join(' ')}"`) : html`<i class="${cls}" style="${place}"></i>`;
    };
    const tip = (i) => html`<b>${all[i].name}</b>${all[i].said.map(([word, value], n) => row(n ? '' : `is-key is-${all[i].kind || 'one'}`, '', word, value))}`;
    return frame(id, {n: all.length, band: true, tip, said: () => keys(legend)}, [{scale, words, mark, marks: all.map(bar)}], {label, foot: placed(all.length).map((i) => [i, all[i].name])});
  }
  /* Dots over the same places: `rows` of {name, value, said, kind, ink, key}, solid where it passed (`kind` passed), a ring where
   * not, and at the foot where it has no value. `ways` join two of them, [from, to, on]; `line`, {name, values, tip}, is a
   * dashed line of its own values, which goes from one to the next there is, and across where there is only one. `beside` stands under the legend. */
  function dots(id, {rows: all, label, words = plain, line = null, ways = [], legend = [], act = 'card', beside = ''}) {
    const plot = {n: all.length, band: true}, scale = scaleOf([...all.map((x) => x.value), ...(line?.values || [])].filter(Number.isFinite)), open = Board.opened();
    const spot = (i) => [WIDE * middle(plot, i) / 100, HIGH * scale.top(all[i].value) / 100];
    const way = ([from, to, on]) => { const [a, b] = [spot(from), spot(to)], bend = (b[0] - a[0]) * 0.45; return html`<path class="plot-way${on ? ' is-on' : ''}" d="M${a.join(' ')}C${a[0] + bend} ${a[1]} ${b[0] - bend} ${b[1]} ${b.join(' ')}"/>`; };
    const rises = (line?.values || []).map((value, i) => [(WIDE * middle(plot, i) / 100).toFixed(1), value]).filter(([, value]) => Number.isFinite(value)).map(([left, value]) => [left, (HIGH * scale.top(value) / 100).toFixed(1)]);
    const dashed = rises.length ? html`<path class="plot-level" d="${rises.length > 1 ? `M${rises.map((one) => one.join(' ')).join('L')}` : `M0 ${rises[0][1]}H${WIDE}`}"/>` : '';
    const dot = (x, i) => btnAttrs('', act, x.key, `plot-spot is-${x.kind}${x.key === open ? ' is-on' : ''}${x.faded ? ' is-faded' : ''}`, html`style="left:${at(middle(plot, i))};top:${at(Number.isFinite(x.value) ? scale.top(x.value) : 100)}${x.ink ? `;--dot-ink:${x.ink}` : ''}" aria-label="${[x.name, ...x.said.flat()].join(' ')}"`);
    plot.tip = (i) => html`<b>${all[i].name}</b>${all[i].said.map(([word, value]) => row('', '', word, value))}`;
    plot.said = () => keys([...legend, ...(line ? [['level', line.name, line.tip]] : [])]);
    return frame(id, plot, [{scale, words, marks: html`${sheet(html`${ways.map(way)}${dashed}`)}${all.map(dot)}`}], {label, beside, foot: placed(all.length).map((i) => [i, all[i].name])});
  }
  /* Dots lying down, a row a group: `groups` of {name, all}, each of `all` {key, name, value, said, kind, faded} at its value on
   * the one scale under them; one that would cover another stands on the next line of its row. `mark`, {value, name, tip}, is the
   * dashed line across them all, and the first of a group has its name beside it where it passed. */
  const APART = 2; // how far apart two dots of one line stand, in percent of the width
  function spread({groups, label, words = plain, mark, legend = [], act = 'card', beside = ''}) {
    const scale = scaleOf([mark.value, ...groups.flatMap((x) => x.all.map((one) => one.value))]), left = (value) => 100 - scale.top(value), open = Board.opened();
    const row = ({name, all}) => {
      const ends = [], lie = all.map((x) => { const from = left(x.value), free = ends.findIndex((end) => Math.abs(end - from) >= APART), on = free < 0 ? ends.length : free; ends[on] = from; return [x, from, on]; });
      const dot = ([x, from, on]) => btnAttrs('', act, x.key, `plot-spot is-${x.kind}${x.key === open ? ' is-on' : ''}${x.faded ? ' is-faded' : ''}`, html`style="left:${at(from)};--dot-line:${on}" aria-label="${[x.name, ...x.said.flat()].join(' ')}" data-tip="${[x.name, ...x.said.map((one) => one.join(' '))].join(' \u00b7 ')}"`);
      const [first, from, on] = lie[0], said = first.kind === 'passed' ? html`<small class="spread-said${from > 70 ? ' is-before' : ''}" style="left:${at(from)};--dot-line:${on}">${first.name}</small>` : '';
      return html`<li style="--dot-lines:${ends.length}"><span class="bar-name">${name}</span><span class="spread-dots">${lie.map(dot)}${said}</span></li>`;
    };
    return html`<figure class="page-picture is-spread"><div class="spread"><span class="spread-mark" aria-hidden="true"><i style="left:${at(left(mark.value))}"></i></span><ul aria-label="${label}">${groups.map(row)}</ul></div>
      <div class="page-axis num is-few" aria-hidden="true" style="--plot-of:${scale.all.length}">${scale.all.map((value) => html`<span style="left:${at(left(value))}">${words(value, scale.step)}</span>`)}</div>
      <figcaption><span class="plot-said num">${keys([...legend, ['level', mark.name, mark.tip]])}</span>${beside}</figcaption></figure>`;
  }

  /* ---- rows lying down ---- */
  /* Amounts beside one another, from one line on one scale: `rows` of {key, name, part, said, on, tip}; with `names`, [this, that],
   * each brings a second amount on the same scale (`beside`, said as `besides`), drawn grey under the first: the benchmark, or what
   * it was before; or with `stack` after it, the two being parts of one. Either may be missing. `kind` is what the first says of
   * itself (watch). One with a `key` is pressed (`act`). Where some are `on`, the rest stand grey. */
  function rows({label, rows: all, names = null, stack = false, kind = 'one', act = 'card'}) {
    const most = Math.max(...all.flatMap((x) => stack ? [(x.part || 0) + (x.beside || 0)] : [x.part, x.beside]).filter(Number.isFinite), 0) || 1, some = all.some((x) => x.on);
    const bar = (part, cls) => stack && !part ? '' : html`<i class="is-${cls}" style="width:${at(100 * (part || 0) / most)}"></i>`;
    const face = (x) => html`<span class="bar-name">${x.name}</span><span class="bar-track" aria-hidden="true">${bar(x.part, some && !x.on ? 'rest' : kind)}${names ? bar(x.beside, 'beside') : ''}</span><span class="num">${x.said}${names ? html`<small>${x.besides || ''}</small>` : ''}</span>`;
    return lying(label, all, face, act, names ? stack ? ' is-stack' : ' is-two' : '', names ? [[kind, names[0]], ['beside', names[1]]] : null);
  }
  const lying = (label, all, face, act, cls, legend) => html`<figure class="page-picture"><ul class="page-bars${cls}" aria-label="${label}">${all.map((x) => html`<li>${x.key ? btnAttrs(face(x), act, x.key, 'bar-row', html`${act === 'card' ? '' : html`aria-pressed="${Boolean(x.on)}"`}${x.tip ? html` data-tip="${x.tip}"` : ''}`) : html`<span class="bar-row">${face(x)}</span>`}</li>`)}</ul>${legend ? html`<figcaption><span class="plot-said">${keys(legend)}</span></figcaption>` : ''}</figure>`;

  /* ---- what moved: the line from what a thing weighed to what it weighs ---- */
  /* On a scale from nothing to `top`: a ring where it was and a dot where it is, in the colour of its `tone`; one that did not
   * move is a dot alone. */
  const along = (value, top) => at(100 * value / top);
  const shift = ({was, held, tone}, top) => html`<span class="page-road${tone ? ' ' + tone : ''}" aria-hidden="true" style="--road-one:${along(1, top)};--move-from:${along(Math.min(was, held), top)};--move-span:${along(Math.abs(was - held), top)};--move-was:${along(was, top)};--move-now:${along(held, top)}"><i></i>${tone ? html`<b></b>` : ''}<em></em></span>`;
  /* A table's own scale: a half point above the largest weight in it, with a mark at each point. */
  const shiftTop = (all) => Math.max(1, Math.ceil(2 * Math.max(0, ...all.flatMap((x) => [x.was, x.held]))) / 2);
  const shiftScale = (top) => html`<span class="page-scale num" aria-hidden="true">${Array.from({length: Math.floor(top) + 1}, (_, i) => html`<i style="left:${along(i, top)}">${i}%</i>`)}</span>`;
  /* Rows of such lines on one scale: `rows` of {key, name, was, held, tone, said, change, on}, `change` where a page says one;
   * `names`, [before, now], say what the ring and the dot are. */
  function moves({label, rows: all, names, act = 'card'}) {
    const top = Math.max(0, ...all.flatMap((x) => [x.was, x.held])) || 1;
    const face = (x) => html`<span class="bar-name">${x.name}</span>${shift(x, top)}<span class="num">${x.said}${x.change === undefined ? '' : html`<small class="${x.tone}">${x.change}</small>`}</span>`;
    return lying(label, all, face, act, ' is-moves', [['was', names[0]], ['now', names[1]]]);
  }

  /* ---- what stands under the pointer, and the span drawn over the lines ---- */
  const spanStyle = (plot) => `--span-from:${at(middle(plot, plot.chosen[0]))};--span-to:${at(middle(plot, plot.chosen[1]))}`;
  function placeAt(el, plot, x) {
    const box = el.querySelector('.plot-over').getBoundingClientRect(), part = (x - box.left) / box.width;
    return Math.max(0, Math.min(plot.n - 1, plot.band ? Math.floor(part * plot.n) : Math.round(part * (plot.n - 1))));
  }
  function show(el, plot, i) {
    if (i === null) { delete el.dataset.at; return; }
    Object.assign(el.dataset, {at: i, side: middle(plot, i) > 50 ? 'before' : 'after'});
    el.style.setProperty('--plot-at', at(middle(plot, i)));
    el.style.setProperty('--plot-slot', plot.band ? at(100 / plot.n) : '0%');
    for (const [name, top] of plot.dots?.(i) || []) el.style.setProperty(name, top);
    el.querySelector('.plot-tip').innerHTML = markupOf(plot.tip(i));
  }
  function span(el, plot, from, to) {
    plot.chosen = from === to ? null : [Math.min(from, to), Math.max(from, to)];
    el.toggleAttribute('data-chosen', Boolean(plot.chosen));
    if (plot.chosen) ['--span-from', '--span-to'].forEach((name, n) => el.style.setProperty(name, at(middle(plot, plot.chosen[n]))));
    el.closest('.page-picture').querySelector('.plot-said').innerHTML = markupOf(plot.legend());
  }
  let held = null; // the picture a pointer is drawing over, and the day it began on
  const under = (e) => { const el = e.target.closest?.('[data-plot]'), plot = el && plots.get(el.dataset.plot); return plot ? [el, plot] : null; };
  function grab(e) {
    const on = e.button === 0 && under(e);
    if (on?.[1].spans) { held = {el: on[0], plot: on[1], from: placeAt(...on, e.clientX), moved: false}; on[0].setPointerCapture?.(e.pointerId); }
  }
  function trace(e) {
    if (held?.el.isConnected) {
      const to = placeAt(held.el, held.plot, e.clientX);
      if (to === held.from && !held.moved) return;
      held.moved = true;
      show(held.el, held.plot, null);
      return span(held.el, held.plot, held.from, to);
    }
    const on = under(e), left = $('#main [data-plot][data-at]');
    if (left && left !== on?.[0]) show(left, plots.get(left.dataset.plot), null);
    if (on) show(...on, placeAt(...on, e.clientX));
  }
  /* A press on its own lets the chosen span go; a drawn one stays. */
  function drop() {
    if (held && !held.moved && held.plot.chosen && held.el.isConnected) span(held.el, held.plot, 0, 0);
    held = null;
  }
  function whole(button) { const el = button.closest('.page-picture').querySelector('[data-plot]'); span(el, plots.get(el.dataset.plot), 0, 0); el.focus({preventScroll: true}); }
  /* The arrow keys read a picture place by place while it holds the focus, and with Shift draw a span from the day read. */
  function keyed(e) {
    const on = under(e), step = {ArrowRight: 1, ArrowLeft: -1}[e.key];
    if (!on || !step) return false;
    const [el, plot] = on, last = plot.n - 1, here = el.dataset.at === undefined ? last : Number(el.dataset.at), next = Math.max(0, Math.min(last, here + step));
    if (e.shiftKey && plot.spans) { const from = plot.chosen ? plot.chosen[0] === here ? plot.chosen[1] : plot.chosen[0] : here; show(el, plot, next); span(el, plot, from, next); }
    else { if (plot.chosen) span(el, plot, 0, 0); show(el, plot, next); }
    return true;
  }
  return {lines, bars, dots, spread, rows, moves, shift, shiftTop, shiftScale, parts, grab, trace, drop, whole, keys: keyed};
})();

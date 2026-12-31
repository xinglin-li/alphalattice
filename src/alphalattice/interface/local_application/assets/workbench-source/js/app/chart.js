/* The pictures, each in the form that suits what it says: a few lines over the same days, bars, a path of tries, dots on two axes,
 * and pairs of a ring and a dot. Each stands in a card (`Board.card`) under the one figure that is its answer. What
 * the owner should look at has a colour and its name beside it, and the rest is grey and says itself under the pointer. The
 * finish: a line 2 wide, a dashed one with its name inside at its right end, no line behind lines and bars, and one legend under
 * three lines or more. NOTICE names its source. */
const Chart = (() => {
  const say = (key, slots) => t('workbench.board.' + key, slots);
  const WIDE = 1000, HIGH = 300, plots = new Map(), drawn = new Set();
  const percent = (part) => signed(100 * part, 'ratio', 1).replace(/%?$/, '%');

  /* ---- a scale: whole steps from the lowest value to the highest, and the word at each ---- */
  /* Nothing is among the steps, but for what is read near its own height (`close`), and there are `most` at most; what is past the
   * last by less than `over` of a step is drawn over its edge. What is `counted` has whole steps, and `held` is the step of another picture,
   * whose scale this one shares. */
  function scaleOf(values, most = 5, over = 0.1, {close = false, counted = false, held = 0} = {}) {
    const reach = close ? values : [0, ...values], low = Math.min(...reach), high = Math.max(...reach), base = 10 ** Math.floor(Math.log10((high - low || 0.01) / most));
    const ends = (step) => [Math.floor(low / step + over), Math.ceil(high / step - over)], step = held || [1, 2, 2.5, 5, 10, 20].map((x) => x * base).find((x) => { const [a, b] = ends(x); return b - a <= most && !(counted && x % 1); });
    const [from, last] = ends(step), to = Math.max(last, from + 1), top = (value) => 100 * (to - value / step) / (to - from);
    return {step, all: Array.from({length: to - from + 1}, (_, i) => Number(((from + i) * step).toPrecision(12))), top, left: (value) => 100 - top(value)};
  }
  /* A price's, from its own lowest to its own highest. */
  const near = (values) => scaleOf(values, 5, 0.1, {close: true});
  const places = (step) => String(Number(step.toPrecision(2))).split('.')[1]?.length || 0;
  const plain = (value, step) => value ? fmt(value, places(step)) : '0', parts = (value, step) => value ? signedShare(value, places(100 * step)) : '0%', weight = (value, step) => plain(value, step) + '%';
  const at = (part) => part.toFixed(2) + '%';
  /* The room a picture keeps at its left, in px: its widest scale's own, by what each sign of a figure takes at that size, and a gap. */
  const tickOf = (all) => Number((Math.max(...all.flatMap(({scale, words}) => scale.all.map((value) => [...words(value, scale.step)].reduce((sum, sign) => sum + (sign === '%' ? 11.79 : '.,'.includes(sign) ? 3.23 : 7.79), 0)))) + param('space-2')).toFixed(1));
  /* A scale standing up at a picture's left, what it counts over it (`unit`). */
  const standing = (scale, words, unit = '') => html`${unit ? html`<span class="plot-name">${unit}</span>` : ''}<span class="plot-scale num" aria-hidden="true">${scale.all.map((value) => html`<i style="top:${at(scale.top(value))}">${words(value, scale.step)}</i>`)}</span>`;
  /* The words under a picture, [left, word] each, and at their end what they count. As many of them stand, evenly apart and the last
   * among them, as have room beside one another in the least card, in one of two and in one of a middle width; `tick` and `room` px of it are no field. */
  function below(all, unit, tick, room) {
    const each = AWAY + Math.max(...all.map(([, word]) => wideOf(word))), apart = Math.min(1e3, ...all.slice(1).map(([left], i) => left - all[i][0])) / 100;
    const [some, half, low] = [[HALF, room], [LEAST, room], [LOW, keptOf(tick, room)]].reduce((steps, [width, end]) => { const last = steps.at(-1) || 1; return [...steps, last * Math.ceil(each / (Math.max(1, width - tick - end) * apart) / last)]; }, []);
    const shown = (i) => { const from = all.length - 1 - i; return !(from % low) ? '' : !(from % half) ? 'is-half' : from % some ? 'is-full' : 'is-some'; };
    return html`<div class="page-axis num" aria-hidden="true">${all.map(([left, word], i) => html`<span${shown(i) ? html` class="${shown(i)}"` : ''} style="left:${at(left)}">${word}</span>`)}${unit ? html`<small>${unit}</small>` : ''}</div>`;
  }
  const lying = (scale, words, unit, tick, room) => below(scale.all.map((value) => [scale.left(value), words(value, scale.step)]), unit, tick, room);
  /* Lines one can hardly see, where two scales are read together: at each of `tops`, and at each of `lefts`. */
  const ruled = (tops, lefts) => html`<span class="plot-rules" aria-hidden="true">${tops.map((top) => html`<i style="top:${at(top)}"></i>`)}${lefts.map((left) => html`<b style="left:${at(left)}"></b>`)}</span>`;

  /* ---- a dot, and the names in a picture ---- */
  /* A name is set in px for the least width its picture has: in a wider one the dots only stand further apart. `FULL` is a card
   * that takes the whole row, `LEAST` one of two in a row, `LOW` the least there is, in a pane of 360; the sheet shows the names set for one of the three. */
  const FULL = 800, WIDEST = 1140, LEAST = 380, HALF = 640, LOW = 228, LINE = param('plot-word'), highOf = (unit, whole = param('plot-high')) => whole - (unit ? LINE : 0), AWAY = param('plot-away'), DOT = param('plot-spot') / 2 + param('space-05'), FOOT = param('space-2'); // under the field a name reaches as far as the words of its axis
  /* How wide words are at the size of a name, by what each sign takes in the interface's own font. */
  const SIGNS = [[/[\u2e80-\uffff]/, 13], [/[%@MWmw]/, 11.5], [/[\sfijlrtI.,:;'|()\u00b7-]/, 5], [/./, 8.4]], wideOf = (words) => [...String(words)].reduce((all, sign) => all + SIGNS.find(([like]) => like.test(sign))[1], 0);
  const clear = ([a, b, c, d], [e, f, g, h]) => [[c, e], [g, a], [d, f], [h, b]].some(([one, other]) => one < other + 0.01); // two that touch are apart
  /* Where a name may stand beside its dot, and at the head of a dashed line standing up (`HEAD`), as [from its left, from its top].
   * One lying across the field (`LEVEL`), `x` px wide, has its name over or under it: at its right end, else at its left, else as
   * many hundredths of its way in as the side says. */
  const SIDES = {right: () => [AWAY, -LINE / 2], left: (w) => [-AWAY - w, -LINE / 2], over: (w) => [-w / 2, -DOT - LINE], under: (w) => [-w / 2, DOT], 'over-left': (w) => [DOT - w, -DOT - LINE], 'over-right': () => [-DOT, -DOT - LINE], 'under-left': (w) => [DOT - w, DOT], 'under-right': () => [-DOT, DOT]};
  /* One whose dot is held to a `mark` stands over it or under it, for beside a full dot it reads as a legend: on the dot's side of the
   * mark, and with every other dot a line of words farther from it than its own. */
  const off = ([a, b, c, d], {x, y}) => Math.hypot(Math.max(a - x, 0, x - c), Math.max(b - y, 0, y - d));
  const holds = (side, box, spot, dots) => spot.mark === undefined || !['left', 'right'].includes(side) && (spot.y > spot.mark ? box[1] >= spot.mark : box[3] <= spot.mark) && dots.every((one) => one === spot || off(box, one) >= off(box, spot) + LINE);
  const LEVEL = Object.fromEntries([0, 100, 20, 40, 60, 80].flatMap((inward) => [['over', -LINE], ['under', 0]].map(([side, top]) => [`${side} ${inward}`, (w, x) => [-w - (x - w) * inward / 100, top]])));
  const HEAD = {before: (w) => [-AWAY - w, 0], after: () => [AWAY, 0]}, headed = (high) => ({...HEAD, 'before-foot': (w) => [HEAD.before(w)[0], high - LINE], 'after-foot': (w) => [HEAD.after(w)[0], high - LINE]}); // at its foot where a dot stands at its head
  /* The side on which each name of `spots`, {x, y, name, sides}, stands: clear of every dot but one its own dot covers, of the names
   * before it, of the other `words` and of the edge, and where the fewest `roads` cross, the points of what else is drawn. One
   * without room stays with the pointer (''), and so does a `spare` one that would lie on a road; a line's own name is said all the
   * same, where the least of it leaves the picture and then where it meets the fewest of these, a dot that has a name for two. The one that is pressed has its words `lifts` in place of its name, the first of them that the names of the others leave
   * room, over the fewest dots; the others stand as they did. What is drawn is looked at in the widest picture the names are set for too (`wider`, times this one), where it reaches
   * further under them. */
  function sidesOf(spots, wide, high, roads, words, wider) {
    const names = [...words], dots = spots.filter((x) => !x.sides), round = (one) => [one.x - DOT, one.y - DOT, one.x + DOT, one.y + DOT];
    return spots.map((spot) => {
      const {x, y, name, sides, spare} = spot;
      if (!name) return {name: '', side: ''};
      const taken = [...names, ...dots.filter((one) => sides || Math.hypot(one.x - x, one.y - y) > DOT / 2).map(round)];
      const w = wideOf(name), stood = (from, by) => { const [dx, dy] = from(w, x * by), left = x * by + dx; return [left, y + dy, left + w, y + dy + LINE]; }, boxes = Object.entries(sides || SIDES).map(([side, from]) => [side, stood(from, 1), from]);
      const free = boxes.filter(([side, box]) => box[0] >= 0 && box[2] <= wide && box[1] >= -LINE - AWAY && box[3] <= high + FOOT && taken.every((one) => clear(one, box)) && holds(side, box, spot, dots));
      const crossed = ([, , from]) => [1, wider].reduce((n, by) => { const [a, b, c, d] = stood(from, by); return n + roads.filter(([left, top]) => left * by > a && left * by < c && top > b && top < d).length; }, 0), lost = ([, box]) => LINE * (Math.max(0, -box[0]) + Math.max(0, box[2] - wide)) + [...taken, ...dots.filter((one) => one.name).map(round)].filter((one) => !clear(one, box)).length, [best = sides && boxes.sort((one, other) => lost(one) - lost(other))[0]] = free.filter((one) => !spare || !crossed(one)).sort((one, other) => crossed(one) - crossed(other));
      if (best) names.push(best[1]);
      return {name, side: best?.[0] || '', box: best?.[1]};
    }).map((one, at) => {
      const {x, y, lifts = []} = spots[at], held = names.filter((box) => box !== one.box), under = ([, box]) => dots.filter((dot) => dot !== spots[at] && !clear(round(dot), box)).length;
      for (const name of lifts) {
        const w = wideOf(name), stood = Object.entries(SIDES).map(([side, from]) => { const [dx, dy] = from(w); return [side, [x + dx, y + dy, x + dx + w, y + dy + LINE]]; });
        const [best] = stood.filter(([, box]) => box[0] >= 0 && box[2] <= wide && box[1] >= -LINE - AWAY && box[3] <= high + FOOT && held.every((other) => clear(other, box))).sort((a, b) => under(a) - under(b));
        if (best) return {name, side: best[0]};
      }
      return one;
    });
  }
  /* What a picture has for each of its three widths, as [what, the class that shows it there]: two of them beside one another that are the `same` stand once. */
  const perWidth = ([full, mid, low], same = (a, b) => a === b) => same(mid, low) ? same(full, mid) ? [[full, '']] : [[full, ' is-full'], [mid, ' is-least']] : same(full, mid) ? [[full, ' is-more'], [low, ' is-low']] : [[full, ' is-full'], [mid, ' is-mid'], [low, ' is-low']];
  /* A name as the sheet shows it at each width. A side on a line lying across says how far in as well. */
  function called(sides) {
    const one = ({name, side}, width) => { const [at, inward] = (name && side).split(' '); return at ? html`<small class="plot-called at-${at}${width}"${Number(inward) ? html` style="--inward:${inward}%"` : ''} aria-hidden="true">${name}</small>` : ''; };
    return html`${perWidth(sides, (a, b) => a.side === b.side && a.name === b.name).map(([side, width]) => one(side, width))}`;
  }
  /* Where the names of `spots` stand, {left, top, name, sides, spare, mark}, at each of a picture's three widths, in shares of a field `high` px high with `aside` px at its left and `beside` at its
   * right, where the names `ends` stand; `roads` are in the same shares. */
  function placed(spots, {aside, room: beside, high, roads = [], ends = []}) {
    return [[FULL, WIDEST, beside], [LEAST, HALF, beside], [LOW, LEAST, keptOf(aside, beside)]].map(([width, most, room]) => {
      const wide = (width - aside - room) / 100, tall = high / 100, words = ends.map((x) => [100 * wide, (x.top - x.spare) * tall - LINE / 2, 100 * wide + room, (x.top + x.spare) * tall + LINE / 2]);
      return sidesOf(spots.map((x) => ({...x, ...(x.under && width === LOW ? {name: ''} : {}), x: x.left * wide, y: x.top * tall, ...(x.mark === undefined ? {} : {mark: x.mark * tall})})), 100 * wide + room, high, roads.map(([left, top]) => [left * wide, top * tall]), words, (most - aside - room) / (width - aside - room));
    });
  }
  const named = (spots, given) => { const all = placed(spots, given); return spots.map((x, i) => called(all.map((sides) => sides[i]))); };
  /* One dot, pressed where it has a key: one the owner should look at is the `lead` or to `watch`, and the rest
   * is light. `said` is what the pointer says of it under its name, as [word, value], on a sheet of its own where
   * the picture has none for its place: `opens` is the way at its foot, or none (''). */
  function spot(x, style, name = '', act = 'card', opens = null) {
    const said = (x.said || []).map((one) => one.join(' ')), words = opens !== null && !x.key ? html` data-tip="${[x.name, ...said].join(' \u00b7 ')}"` : '';
    if (opens !== null && x.key) sheets.set(`${act}:${x.key}`, html`<b>${x.name}</b>${(x.said || []).map(([word, value]) => row('', '', word, value))}${opener(opens, act, x.key)}`);
    const cls = `plot-spot${x.kind ? ' is-' + x.kind : ''}${x.key && x.key === Board.opened() ? ' is-on' : ''}${x.faded ? ' is-faded' : ''}${x.ink ? ' is-inked' : ''}`, place = html`style="${style}${x.ink ? ';--dot-ink:' + x.ink : ''}"`;
    return x.key ? btnAttrs(name, act, x.key, cls, html`${place} aria-label="${[x.name, ...said].join(' ')}"${words}`) : html`<i class="${cls}" ${place}${words}>${name}</i>`;
  }
  const toldFirst = (all) => [...all].sort((a, b) => Boolean(b.told) - Boolean(a.told));
  /* A dashed line across a field at one height, its name over or under it. */
  const dashed = (top, name = '') => html`<i class="plot-mark" style="top:${at(top)}">${name}</i>`;
  /* One standing up across it, its name at its head. */
  const upright = (left, name) => html`<i class="plot-since" style="left:${at(left)}">${name}</i>`;
  /* The names at a picture's right end, {top, name, cls, ink}, each at the height its line ends at, or as near as the others leave
   * it; and the room they take. A name that does not fit beside its figure has a line of its own, with the figure under it.
   * `spare` is how far it stands past a line of words on either side. */
  const LONGEST = 172, MAX_END_RAIL = 240, linesOf = (name) => AWAY + wideOf(name) > LONGEST && /^(.+) (\S*\d\S*)$/.exec(name)?.slice(1) || [name];
  const roomOf = (all) => Math.max(LINE, ...all.flatMap((x) => linesOf(x.name)).map((words) => Math.ceil(AWAY + wideOf(words) + param('space-1'))));
  const endRail = (room) => room > MAX_END_RAIL ? LINE + param('space-2') : room;
  const figured = (name) => { const [words, figure] = linesOf(name); return figure ? html`<span>${words}</span> <b>${figure}</b>` : name; };
  function endsOf(all, high) {
    const apart = 100 * LINE / high, tops = all.map((x) => ({...x, spare: apart * (linesOf(x.name).length - 1) / 2})).sort((a, b) => a.top - b.top);
    tops.reduce((least, x) => { x.top = Math.max(x.top, least + x.spare); return x.top + x.spare + apart; }, 0);
    tops.reduceRight((most, x) => { x.top = Math.min(x.top, most - x.spare); return x.top - x.spare - apart; }, 100);
    return tops;
  }
  const inkOf = (x) => x.ink ? html` style="--dot-ink:${x.ink}"` : '';
  /* Whether the names at its end leave the field of the least card less than half of it: they stand under a narrow picture then, as
   * a legend, and that one keeps at its right what the last word under it asks. */
  const crowds = (tick, room) => 2 * (tick + room) > LOW, keptOf = (tick, room) => crowds(tick, room) ? LINE + param('space-2') : room, atFoot = (tick, room) => crowds(tick, room) ? ' is-under' : '';
  /* Whether the name at the head of a line standing up, `left` hundredths along, has no room at either side of it in the least card: it is under that picture then too. */
  const homeless = (name, left, tick, room) => { const kept = keptOf(tick, room), wide = LOW - tick - kept, w = AWAY + wideOf(name); return crowds(tick, room) && left * wide / 100 < w && wide + kept - left * wide / 100 < w; };
  const ending = (all) => all.length ? html`<span class="plot-names num">${all.map((x) => html`<span class="plot-key is-ended ${x.cls || 'is-mark'}"${inkOf(x)}>${x.said || x.name}</span>`)}</span>` : '';

  /* ---- the ground of a picture over places, and what the pointer reads of it ---- */
  /* Which of `n` places have a word under them: at most `most`, evenly apart and the last among them. */
  const spaced = (n, most = 9) => { const step = Math.ceil(n / most); return Array.from({length: Math.ceil(n / step)}, (_, k) => n - 1 - k * step).reverse(); };
  const middle = (plot, i) => 100 * (plot.band || plot.n < 2 ? (i + 0.5) / plot.n : i / (plot.n - 1));
  const sheet = (marks) => html`<svg viewBox="0 0 ${WIDE} ${HIGH}" preserveAspectRatio="none" aria-hidden="true">${marks}</svg>`;
  const put = ([left, top]) => `${(WIDE * left / 100).toFixed(1)} ${(HIGH * top / 100).toFixed(1)}`;
  /* The road through a line's points, joined straight: what lies between two of them was never measured. A day without a value is
   * none of it: the road stops before it and goes on after it. */
  const runs = (all) => all.reduce((found, point) => { if (point) found.at(-1).push(point); else found.push([]); return found; }, [[]]).filter((run) => run.length);
  const road = (all) => runs(all).map((run) => `M${run.map(put).join('L')}${run.length > 1 ? '' : 'h0'}`).join('');
  /* What lies between the road and a height of its field. */
  const filled = (all, foot) => runs(all).map((run) => `M${run.map(put).join('L')}V${foot}H${put(run[0]).split(' ')[0]}Z`).join('');
  /* What lies between two roads over the same places. */
  const enclosed = (low, high) => `M${[...low, ...high.reverse()].map(put).join('L')}Z`;
  /* The same road as points close together, for what a name must not stand on. */
  const along = (all) => runs(all).flatMap((run) => between(run)), between = (all) => all.flatMap(([x, y], i) => { const [a, b] = all[i - 1] || [x, y], n = Math.max(1, Math.ceil(Math.max(x - a, Math.abs(y - b)) / 2)); return Array.from({length: n}, (_, k) => [a + (x - a) * (k + 1) / n, b + (y - b) * (k + 1) / n]); });
  /* `plot`: `n` places, `band` where each is a bar's own slot, `tip(i)` what its sheet says, `dots(i)` how high each line stands
   * there, and `said()` what stands under it. `fields` stand one above the other over the same places, each with its `scale`, the
   * `words` of its steps, its `unit`, what is drawn (`marks`), and the names at its right end (`ends`), for which the picture keeps
   * `room`. `order` says what the places count, and `beside` stands under it all. */
  function frame(id, plot, fields, {label, room, foot, order = '', beside = '', cls = ''}) {
    const once = drawn.has(id) ? '' : ' is-drawn', tick = tickOf(fields);
    plot.chosen = plots.get(id)?.chosen || null;
    plots.set(id, plot);
    drawn.add(id);
    const said = plot.said ? html`<span class="plot-said num">${plot.said()}</span>` : '';
    const ended = ({top, name, cls: look, ink}) => html`<small class="plot-ended ${look}" style="top:${at(top)}${ink ? ';--dot-ink:' + ink : ''}">${figured(name)}</small>`;
    const rail = endRail(room), longEnds = rail !== room;
    const names = longEnds || crowds(tick, rail) ? ending(fields.flatMap(({ends = [], heads = []}) => [...ends, ...heads])) : '';
    const field = ({scale, words, unit, marks, ends = []}) => html`<div class="plot-part">${standing(scale, words, unit)}<div class="plot-field">${marks}${longEnds ? '' : ends.map(ended)}</div></div>`;
    return html`<figure class="page-picture${once}${cls}${fields[0].unit ? ' is-named' : ''}${longEnds ? ' is-legend' : atFoot(tick, rail)}" style="--plot-ends:${rail}px;--plot-tick:${tick}px">
      <div class="page-plot${plot.band ? ' is-bands' : ''}" tabindex="0" role="group" data-plot="${id}" aria-label="${label}"${plot.chosen ? html` data-chosen style="${spanStyle(plot)}"` : ''}>${fields.map(field)}<div class="plot-over"><i class="plot-span" aria-hidden="true"></i><i class="plot-day" aria-hidden="true"></i><output class="plot-tip"></output></div></div>
      ${below(foot.map(([i, word]) => [middle(plot, i), word]), order, tick, rail)}
      ${[names, said, beside].every(isBlank) ? '' : html`<figcaption>${names}${said}${beside}</figcaption>`}</figure>`;
  }
  const ground = (name, tip) => html`<span class="plot-key is-usual"><span class="hint" data-tip="${tip}" tabindex="0">${name}</span></span>`; // the key of the range behind a line, and under the pointer what the range is
  const sheets = new Map(); // what a dot's own sheet says, by the press that opens it
  /* The last line of a sheet leads where a press on its mark does: what a mark with a `key` opens, or of a day of lines what `go`
   * says, {word, page, extra}. */
  const opener = (word, act, key) => word && key ? btnAttrs(word, act, key, 'text-btn plot-go') : '';
  const leads = (go) => go ? link(go.word, go.page, 'text-btn plot-go', go.extra) : '';
  const row = (cls, ink, word, value) => html`<span class="${cls}"${inkOf({ink})}><span>${word}</span><b>${value}</b></span>`;

  /* ---- a few lines over the same days ---- */
  const EACH = 20; // the most places a line has a dot at each of
  /* How far one is ahead of another: the difference of the two figures as they print, so that a reader can check it. */
  const ahead = (one, other) => Number.isFinite(one) && Number.isFinite(other) ? (Math.round(1000 * one) - Math.round(1000 * other)) / 1000 : null;
  /* What a strategy's days came to above its index, by `line`: the figure the card of its course opens with. */
  const led = (line) => percent(ahead(line.at(-1).ours, line.at(-1).index));
  function fallen(values) { let peak = -Infinity; return values.map((value) => { if (!Number.isFinite(value)) return null; peak = Math.max(peak, 1 + value); return (1 + value) / peak - 1; }); }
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
  /* The index is read last. */
  const readIn = (all) => [...all].sort((a, b) => (a.kind === 'index') - (b.kind === 'index'));
  const known = (values) => values.filter(Number.isFinite), lastAt = (x) => x.values.findLastIndex(Number.isFinite), last = (x) => x.values[lastAt(x)];
  /* A value is said by `tell`, a step of the scale by `words`. `line` and `names` for a strategy beside its index, or `days` and
   * `lines` for a few, each `{name, ink, dashed, values}` and the first the one the others are measured from; `draws` is which of
   * the four it is, and with `under: 'fall'` our falls stand in a lower field of their own name under the same days, an area hung from
   * the peak as a drawdown is drawn everywhere; it may as well be {name, unit, values, mark}, falls that were counted elsewhere, with
   * their own dashed line and `unit` over their scale. One or two lines are named
   * where they end, with what they came to there, and more in a legend under them, where a name pointed at leaves the others faint.
   * `mark`, {value, name}, is a dashed line at one value; `calls`, {at, of, name}, names a place of the line `of`; `since`, {at,
   * name}, is a day from which something held; `usual`, {name, low, high}, is the range each day lies in as a rule, a quiet ground
   * behind the lines, named in a key of its own (`ground`); a line whose card says its name and its figure is not `ended` by them, and one whose card says its figure is by its `name`; `go(i)` is where a day leads (`leads`); and the picture a page is of is `tall`. The
   * scale is `scaled`: `near` is one beside the plain one. `one` is for a small picture among several, {scale, high}: their own scale and
   * its height in px, the lines named once for all of them. A day without a value is null, and leaves its line open there, but where
   * the index stands at each month's end alone (`monthly`): its line runs on, and its ends are said to be; or where the lines are of
   * exchanges closed on different days (`bridged`): each runs on from one of its own days to the next. */
  function lines(id, {line, names, days, lines: all, draws = 'net', under = '', tell = percent, words = draws === 'level' ? plain : parts, unit = '', mark = null, calls = [], since = null, usual = null, ended = true, scaled = scaleOf, label, beside = '', tall = false, go = null, one = null, monthly = false, bridged = false}) {
    const paired = Boolean(line);
    if (paired) ({days, lines: all} = pair(line, names));
    all = all.filter((x) => known(x.values).length);
    const plot = {n: days.length, days, all, draws, paired, tell}, wordOf = (x) => paired && draws === 'excess' ? say('excess') : x.name, high = one?.high || highOf(unit);
    const shown = DRAWS[draws](all), few = shown.length <= 2, scale = one?.scale || scaled(known([...shown.flatMap((x) => x.values), ...(usual ? [...usual.low, ...usual.high] : []), ...(mark ? [mark.value] : [])]));
    const lower = under === 'fall' ? {shown: DRAWS.fall(all).slice(-1), word: say('below')} : under ? {shown: [{...all.at(-1), values: under.values}], word: under.name, unit: under.unit, mark: under.mark} : null;
    if (lower) lower.scale = scaleOf(known([...lower.shown.flatMap((x) => x.values), lower.mark?.value]), 3);
    const through = (values, on = scale) => values.map((value, i) => Number.isFinite(value) ? [middle(plot, i), on.top(value)] : null), said = (value, words) => Number.isFinite(value) ? words(value) : '\u2013';
    const ends = endsOf(few && ended ? readIn(shown).map((x) => ({top: scale.top(last(x)), name: one || ended === 'value' ? tell(last(x)) : ended === 'name' ? wordOf(x) : `${wordOf(x)} ${tell(last(x))}`, said: ended === 'name' ? wordOf(x) : `${wordOf(x)} ${tell(last(x))}`, cls: look(x), ink: x.ink})) : [], high), foot = lower ? lower.shown.map((x) => ({top: lower.scale.top(last(x)), name: percent(last(x)), said: `${lower.word} ${percent(last(x))}`, cls: look(x)})) : [], room = roomOf([...ends, ...foot]);
    /* The names in the field: the dashed line's own, and a place's beside its dot, where no line runs under it. */
    const speak = calls.map(({at: day, of, name}) => ({...shown[of], name, spare: true, left: middle(plot, day), top: scale.top(shown[of].values[day])}));
    const rail = endRail(room), aside = tickOf([{scale, words}, ...(lower ? [{...lower, words: parts}] : [])]), lost = Boolean(since?.name) && homeless(since.name, middle(plot, since.at), aside, rail), [head, level, ...placed] = named([{name: since?.name, under: lost, sides: headed(high), left: since ? middle(plot, since.at) : 0, top: 0}, {name: mark?.name, sides: LEVEL, left: 100, top: mark ? scale.top(mark.value) : 0}, ...speak, ...(few ? shown.map((x) => ({left: middle(plot, lastAt(x)), top: scale.top(last(x))})) : [])], {aside, room: rail, high, ends: rail === room ? ends : [], roads: shown.flatMap((x) => along(through(x.values)))});
    const [least] = lower?.mark ? named([{name: lower.mark.name, sides: LEVEL, left: 100, top: lower.scale.top(lower.mark.value)}], {aside, room: rail, high: param('plot-under'), ends: rail === room ? foot : [], roads: lower.shown.flatMap((x) => along(through(x.values, lower.scale)))}) : [];
    const dot = (x, left, top, name = '') => html`<i class="plot-spot ${look(x)}" style="left:${at(left)};top:${at(top)}${x.ink ? ';--dot-ink:' + x.ink : ''}" aria-hidden="true">${name}</i>`;
    const roadOf = (x, on, i) => { const every = through(x.values, on), points = monthly || bridged ? every.filter(Boolean) : every, way = road(points), hung = on !== scale; return html`${hung ? html`<path class="plot-area" d="${filled(points, 0)}"/>` : ''}<path class="plot-line ${look(x)} is-nth-${i + 1}${hung ? ' is-edge' : ''}"${inkOf(x)} d="${way}"/>${plot.n <= EACH ? html`<path class="plot-ends ${look(x)} is-nth-${i + 1}"${inkOf(x)} d="${points.filter(Boolean).map((one) => `M${put(one)}h0`).join('')}"/>` : ''}`; };
    const zero = (on) => on.all[0] < 0 && on.all.at(-1) > 0 ? dashed(on.top(0)) : '', follow = (x, n, i) => html`<i class="plot-dot ${look(x)}" aria-hidden="true" style="${x.ink ? `--dot-ink:${x.ink};` : ''}--dot-at:var(--plot-${n}-${i})"></i>`;
    const fields = [{scale, words, unit, ends, heads: lost ? [{name: since.name, cls: 'is-mark is-low'}] : [], marks: html`${mark ? dashed(scale.top(mark.value), level) : zero(scale)}${sheet(html`${usual ? html`<path class="plot-usual" d="${enclosed(usual.low.map((value, i) => [middle(plot, i), scale.top(value)]), usual.high.map((value, i) => [middle(plot, i), scale.top(value)]))}"/>` : ''}${shown.map((x, i) => roadOf(x, scale, i))}`)}${since ? upright(middle(plot, since.at), head) : ''}${few ? shown.map((x) => dot(x, middle(plot, lastAt(x)), scale.top(last(x)))) : ''}${speak.map((x, i) => dot(x, x.left, x.top, placed[i]))}${shown.map((x, i) => follow(x, 0, i))}`}];
    if (lower) fields.push({scale: lower.scale, words: parts, unit: lower.unit || lower.word, ends: foot, marks: html`${lower.mark ? dashed(lower.scale.top(lower.mark.value), least) : ''}${sheet(lower.shown.map((x, i) => roadOf(x, lower.scale, i)))}${lower.shown.map((x, i) => follow(x, 1, i))}`});
    // on a day a line has no value its dot stands far over the picture, where nothing shows it
    plot.dots = (i) => [{shown, scale}, ...(lower ? [lower] : [])].flatMap((x, n) => x.shown.map((one, k) => [`--plot-${n}-${k}`, Number.isFinite(one.values[i]) ? at(x.scale.top(one.values[i])) : '-999%']));
    /* The place under the pointer: where each line stands, and of a pair how far ours is ahead and how far below its peak. */
    plot.tip = (i) => {
      const told = readIn(shown).map((x) => row(look(x), x.ink, wordOf(x), said(x.values[i], tell))), excess = paired && draws === 'net' && known(all.map((x) => x.values[i])).length === 2 ? row('', '', say('excess'), percent(ahead(all[1].values[i], all[0].values[i]))) : '';
      return html`<b>${days[i]}</b>${told}${usual ? row('', '', usual.name, say('between', {from: tell(usual.low[i]), to: tell(usual.high[i])})) : ''}${excess}${lower ? row('', '', lower.word, said(lower.shown[0].values[i], percent)) : ''}${leads(go?.(i))}`;
    };
    plot.spans = draws !== 'level' && !one;
    plot.said = () => plot.chosen ? came(plot) : few ? '' : shown.map((x, i) => html`<span class="plot-key ${look(x)} is-nth-${i + 1}"${inkOf(x)}>${wordOf(x)}</span>`);
    /* Under several years each stands at its first day, under fewer a month, and under less than one a day. */
    const long = Date.parse(days.at(-1)) - Date.parse(days[0]) > 300 * 864e5, turns = days.map((day, i) => [i, day.slice(0, 4)]).filter(([i, year]) => i && year !== days[i - 1].slice(0, 4));
    return frame(id, plot, fields, {label, beside: monthly && !one ? html`${beside}${atEnds(days, all)}` : beside, room, cls: (tall ? ' is-tall' : '') + (speak.some((x) => x.top * high / 100 < DOT + LINE) ? ' is-headed' : ''), foot: !one && turns.length > 2 ? turns : spaced(days.length, one ? 3 : 9).map((i) => [i, long ? days[i].slice(0, 7) : days[i].slice(5)])});
  }
  /* Of an example's lines, the ones that stand at month ends alone by name, and a line of its own by what it counts; none is named where all do. */
  function atEnds(days, all) {
    const sparse = all.filter((x) => known(x.values).length < days.length);
    return html`<span class="plot-beside">${sparse.length ? say(all.length > 1 ? 'monthly_of' : 'monthly_alone', {name: sparse.map((x) => x.name).join(', ')}) : say('monthly')}</span>`;
  }
  /* The same story at several times, a small picture of two lines each: `all` of {key, name, note, on, days, lines}, `on` the one the
   * card speaks of. All have one scale, so a fall in one is as deep as it looks beside another; and each is as high as its own lines
   * reach down. `beside` stands after the last, under what the two lines are. */
  function several(id, {label, all, tell = percent, beside = '', monthly = false, bridged = false}) {
    const values = (some) => some.flatMap((x) => x.lines.flatMap((line) => known(line.values))), whole = scaleOf(values(all)), most = Math.max(...values(all));
    const small = (x) => { const scale = scaleOf([most, ...values([x])], 5, 0.1, {held: whole.step}), high = Math.round(param('plot-high') * (scale.all.length - 1) / (whole.all.length - 1)); return html`<section style="--plot-high:${high}px"><h3${x.on ? html` class="is-on"` : ''}>${x.name}</h3>${x.note ? html`<p>${x.note}</p>` : ''}${lines(`${id}:${x.key}`, {label: `${label} ${x.name}`, days: x.days, lines: x.lines, tell, monthly, bridged, one: {scale, high}})}</section>`; };
    return html`<div class="plot-several" role="figure" aria-label="${label}">${all.map(small)}<div class="plot-beside">${readIn(all[0].lines).map((x) => html`<span class="plot-key ${look(x)}">${x.name}</span>`)}${monthly ? atEnds(all[0].days, all[0].lines) : ''}${beside}</div></div>`;
  }
  /* What the lines came to over a span drawn on them, between two of their own days: a span starts from nothing, and a fall is
   * from a peak in it. Of a pair the excess is said beside both. A press lets the span go. */
  const fell = ({values}, from, to) => Math.min(...fallen(values.slice(from, to + 1)));
  function came({days, all, draws, paired, tell, chosen: [from, to]}) {
    const [first, ...rest] = all, moved = ({values}) => known([values[from], values[to]]).length === 2 ? (1 + values[to]) / (1 + values[from]) - 1 : null, excess = (x) => ahead(moved(x), moved(first));
    const told = draws === 'excess' ? rest.map((x) => [paired ? say('excess') : x.name, excess(x), x]) : draws === 'fall' ? readIn(all).map((x) => [x.name, fell(x, from, to), x]) : [...readIn(all).map((x) => [x.name, moved(x), x]), ...(paired ? [[say('excess'), excess(rest[0])], [say('fall'), fell(rest[0], from, to)]] : [])];
    const one = ([word, value, x]) => html`<span${x ? html` class="plot-key ${look(x)}"${inkOf(x)}` : ''}>${word} <b class="${x || value === null ? '' : Board.toneOf(tell(value))}">${value === null ? '\u2013' : tell(value)}</b></span>`;
    return html`<span>${days[from]} \u2013 ${days[to]}</span>${told.map(one)}${btnAttrs(icon('close'), 'plot-whole', '', 'icon-btn compact', html`aria-label="${say('whole')}" data-tip="${say('whole')}"`)}`;
  }

  /* ---- bars, each in its own place from the first to the last ---- */
  /* Bars from nothing up or down, their scale plain, in `parts` (0.05 is 5%) or as `words` say it: `rows` of {name, foot, value, said,
   * kind, key}; `foot` stands under those that have one, or the names do where none has; `kind` is gain, loss or rest, and none is the
   * one series' own; `said` is what the sheet says of it under its name, as [word, value]. A row with a `key` opens it (`act`), and
   * its sheet says so in the words of `opens`; `mark`, {value, name}, is a dashed line at one value, and `edges` are the words
   * between the bars, in the place of any under them. Bars of several `sorts`, {key, name, ink} each, hold a piece a sort from the
   * foot up, by how many of each a row is `of`. Lines `over` them on the same scale, {name, kind, values, tell} each, are named
   * where they end. */
  function bars(id, {rows: all, label, parts: share = false, words = share ? parts : plain, unit = '', mark = null, edges = null, act = 'card', opens = say('opens'), sorts = [], over = [], low = false}) {
    const plot = {n: all.length, band: true}, scale = scaleOf([...all.map((x) => x.value), ...known(over.flatMap((x) => x.values)), ...(mark ? [mark.value] : [])], low ? 3 : 5, 0.1, {counted: sorts.length > 0}), wide = 100 / all.length, open = Board.opened(), held = (x) => sorts.filter(({key}) => x.of[key]);
    const pieces = (x) => { let foot = 0; return held(x).map(({key, ink}) => { const from = scale.top(foot += x.of[key]), to = scale.top(foot - x.of[key]); return html`<i class="plot-piece" style="--bar-from:${at(from)};--bar-high:${at(to - from)};--dot-ink:${ink}"></i>`; }); };
    const saidOf = (x) => held(x).length ? held(x).map(({key, name}) => [name, words(x.of[key], 1)]) : x.said || [];
    const bar = (x, i) => {
      const from = scale.top(Math.max(x.value, 0)), to = scale.top(Math.min(x.value, 0)), place = `left:${at(i * wide)};width:${at(wide)};--bar-from:${at(from)};--bar-high:${at(to - from)}`;
      const cls = `plot-bar${sorts.length ? ' is-sorts' : ''}${x.kind ? ' is-' + x.kind : ''}${x.value < 0 ? ' is-below' : ''}${x.key && x.key === open ? ' is-on' : ''}${x.faded ? ' is-faded' : ''}`;
      return x.key ? btnAttrs(html`${pieces(x)}`, act, x.key, cls, html`style="${place}" aria-label="${[x.whole || x.name, ...saidOf(x).flat()].join(' ').trim()}"`) : html`<i class="${cls}" style="${place}">${pieces(x)}</i>`;
    };
    /* Its name stands where the fewest bars do. */
    const heads = all.flatMap((x, i) => [0.2, 0.5, 0.8].map((part) => [(i + part) * wide, x.value])), tops = heads.flatMap(([left, value]) => Array.from({length: 21}, (_, k) => [left, scale.top(value * k / 20)]));
    const [level] = named(mark ? [{name: mark.name, sides: LEVEL, left: 100, top: scale.top(mark.value)}] : [], {aside: tickOf([{scale, words}]), room: LINE, high: highOf(unit, low ? param('plot-low') : undefined), roads: tops});
    const inked = (x, n) => held(x)[n]?.ink || '', keyed = (x, n) => held(x).length ? 'is-key' : n || sorts.length ? '' : `is-key is-${x.kind || 'one'}`;
    plot.tip = (i) => html`<b>${all[i].whole || all[i].name}</b>${saidOf(all[i]).map(([word, value], n) => row(keyed(all[i], n), inked(all[i], n), word, value))}${over.filter((x) => Number.isFinite(x.values[i])).map((x) => row(look(x), '', x.name, x.tell(x.values[i])))}${opener(opens, act, all[i].key)}`;
    const lined = over.map((x) => { const way = road(x.values.map((value, i) => Number.isFinite(value) ? [middle(plot, i), scale.top(value)] : null)); return html`<path class="plot-edge" d="${way}"/><path class="plot-line ${look(x)}" d="${way}"/>`; }), ends = endsOf(over.map((x) => ({top: scale.top(last(x)), name: x.name, cls: look(x)})), highOf(unit));
    if (sorts.length) plot.said = () => sorts.filter(({key}) => all.some((x) => x.of[key])).map((x) => html`<span class="plot-key is-piece"${inkOf(x)}>${x.name}</span>`);
    return frame(id, plot, [{scale, words, unit, ends, marks: html`${all.map(bar)}${mark ? dashed(scale.top(mark.value), level) : ''}${over.length ? sheet(html`${lined}`) : ''}`}], {label, room: roomOf(ends), cls: low ? ' is-low' : '', foot: edges ? edges.map((word, i) => [i - 0.5, word]).filter(([, word]) => word) : all.some((x) => x.foot) ? all.map((x, i) => [i, x.foot]).filter(([, word]) => word) : spaced(all.length).map((i) => [i, all[i].name])});
  }
  /* How often each amount came: how many of `values` fall in each step of their scale, those above nothing in one colour and those
   * below it in the other. `counted` says what the bars count; the steps have their words at every other edge, nothing's among them. */
  const STEPS = 14;
  function falls(id, {values, label, counted}) {
    const {step, all: edges} = scaleOf(values, STEPS, 0), within = edges.slice(0, -1).map((from, i) => values.filter((value) => value >= from && (value < edges[i + 1] || i === edges.length - 2)).length);
    const rows = within.map((n, i) => ({name: say('between', {from: parts(edges[i], step), to: parts(edges[i + 1], step)}), value: n, kind: edges[i] < 0 ? 'loss' : 'gain', said: [[counted, count(n)]]}));
    const zero = edges.findIndex((value) => Math.abs(value) < step / 2);
    return bars(id, {rows, label, unit: counted, edges: edges.map((value, i) => (i - zero) % 2 ? '' : parts(value, step))});
  }

  /* ---- a bar in a table's cell ---- */
  /* What draws the amounts of one column, all of `values` on one scale from the least of them, or nothing, to the most: a bar from
   * nothing with its figure beside it, `kind` as a bar's. */
  function cells(values) {
    const low = Math.min(0, ...values), all = Math.max(0, ...values) - low || 1, left = (value) => 100 * (value - low) / all;
    return (value, said, kind = '') => html`<span class="bar-cell"><i class="cell-bar${kind ? ' is-' + kind : ''}" aria-hidden="true" style="--bar-zero:${at(left(0))};--bar-from:${at(left(Math.min(value, 0)))};--bar-wide:${at(100 * Math.abs(value) / all)}"></i><span class="num">${said}</span></span>`;
  }

  /* ---- a path of tries: each a dot in the order it was made ---- */
  /* `rows` of {key, name, told, held, foot, value, said, kind, ink}, `told` beside its dot, on the same side of its mark where it
   * is `held` to that, and `foot` its place under it; one without a value has no dot, and its place says why under the pointer. `way` joins some
   * straight, one after another. `line`, {name, values}, is what each has to pass, dashed from side to side through them all with
   * its name at the right end. `order` says what the places count. A held name without room stands under the picture
   * beside its dot's mark. */
  function path(id, {rows: all, label, words = plain, unit = '', order = '', line = null, way = [], act = 'card', opens = say('opens'), beside = ''}) {
    const plot = {n: all.length, band: true}, scale = scaleOf([...all.map((x) => x.value), ...(line?.values || [])].filter(Number.isFinite)), high = highOf(unit);
    const stands = all.map((x, i) => [middle(plot, i), Number.isFinite(x.value) ? scale.top(x.value) : 100]), joined = way.map((i) => stands[i]);
    const own = (line?.values || []).flatMap((value, i) => Number.isFinite(value) ? [[middle(plot, i), scale.top(value)]] : []), passes = own.length ? [[0, own[0][1]], ...own, [100, own.at(-1)[1]]] : [];
    const ends = endsOf(passes.length && line.name ? [{top: own.at(-1)[1], name: line.name, cls: ''}] : [], high), room = roomOf([{name: order ? order + '\u2003' : ''}, ...ends]);
    const sides = placed(all.map((x, i) => ({left: stands[i][0], top: stands[i][1], name: Number.isFinite(x.value) ? x.told : '', spare: !x.held, mark: x.held && Number.isFinite(line?.values[i]) ? scale.top(line.values[i]) : undefined})), {aside: tickOf([{scale, words}]), room, high, ends, roads: [...along(joined), ...along(passes)]});
    const dots = all.map((x, i) => Number.isFinite(x.value) && spot(x, `left:${at(stands[i][0])};top:${at(stands[i][1])}`, called(sides.map((some) => some[i])), act)).filter(Boolean);
    const keys = all.flatMap((x, i) => perWidth(sides.map((some) => Boolean(x.held && some[i].name && !some[i].side))).filter(([out]) => out).map(([, width]) => html`<span class="plot-key is-dot${x.kind === 'short' ? ' is-short' : ''}${width}"${inkOf(x)}>${x.told}</span>`));
    plot.tip = (i) => html`<b>${all[i].name || all[i].foot}</b>${(all[i].said || []).map(([word, value]) => row('', '', word, value))}${opener(opens, act, Number.isFinite(all[i].value) ? all[i].key : '')}`;
    return frame(id, plot, [{scale, words, unit, marks: html`${sheet(html`${passes.length ? html`<path class="plot-level" d="${road(passes)}"/>` : ''}${joined.length ? html`<path class="plot-way" d="${road(joined)}"/>` : ''}`)}${dots}`, ends}], {label, room, order, beside: keys.length ? html`${keys}${beside}` : beside, foot: spaced(all.length).map((i) => [i, all[i].foot])});
  }

  /* ---- dots on two axes ---- */
  /* `rows` of {key, name, x, y, said, kind, told}, where `told` is what stands beside its dot. `x` and `y` say what each axis
   * counts, {name, words}, and no dot stands past an end of either, where the words are; `mark`, {value, name}, is the dashed
   * line across, at a value of the axis below, named at its head or its foot where the dots' own names leave it room, and no name
   * of a dot short of it lies across it. `same` names the one on which both axes say the same; `beside` stands under
   * it all, and one that is `lined` is as high as the rows beside it less the three steps round its name, and says so to the sheet.
   * A press on a dot shows more of that one alone: its words `lifts`, the longest that has room, in place of its name. */
  const lifts = (name, said) => [`${name} ${said.map((one) => one.join(' ')).join(' \u00b7 ')}`, `${name} ${said.map(([, value]) => value).join(' \u00b7 ')}`];
  function points({rows: all, label, x: across, y: up, mark = null, same = '', lined = false, act = 'card', opens = say('opens'), beside = ''}) {
    const low = scaleOf([...all.map((one) => one.x), ...(mark ? [mark.value] : [])], 8, 1e-9), side = scaleOf([...all.map((one) => one.y), ...(same ? [low.all.at(-1)] : [])], 5, 1e-9), room = Math.max(across.name ? AWAY + roomOf([{name: across.name}]) : LINE, same ? roomOf([{name: same}]) : 0), tick = tickOf([{scale: side, words: up.words || plain}]);
    const order = toldFirst(all), pressed = (one) => one.lifts && one.key === Board.opened();
    const level = same ? [0, low.all.at(-1)].map((value) => [low.left(value), side.top(value)]) : [], whole = lined ? param('plot-rows') * param('plot-row') - 3 * param('space-2') : param('plot-high'), high = highOf(up.name, whole), ends = headed(high);
    const spots = order.map((one) => ({left: low.left(one.x), top: side.top(one.y), name: one.told, spare: Boolean(mark) && one.x < mark.value, ...(pressed(one) ? {lifts: one.lifts} : {})})), names = named([...spots, {name: mark?.name, sides: ends, left: mark ? low.left(mark.value) : 0, top: 0}], {aside: tick, room, high, ends: same ? [{top: level[1][1]}] : [], roads: [...(mark ? Array.from({length: 41}, (_, k) => [low.left(mark.value), 2.5 * k]) : []), ...along(level)]});
    const dots = order.map((one, i) => spot(pressed(one) ? {...one, kind: 'lead'} : one, `left:${at(spots[i].left)};top:${at(spots[i].top)}`, names[i], act, opens));
    return html`<figure class="page-picture is-still${up.name ? ' is-named' : ''}${atFoot(tick, room)}" data-dots style="${lined ? `--plot-high:${whole}px;` : ''}--plot-ends:${room}px;--plot-tick:${tick}px"><div class="page-plot" role="group" aria-label="${label}"><div class="plot-part">${standing(side, up.words || plain, up.name)}<div class="plot-field">${ruled(side.all.map(side.top), low.all.map(low.left))}${same ? html`${sheet(html`<path class="plot-level" d="${road(level)}"/>`)}<small class="plot-ended is-mark" style="top:${at(level[1][1])}">${same}</small>` : ''}${mark ? upright(low.left(mark.value), names.at(-1)) : ''}${dots}</div></div></div>${lying(low, across.words || plain, across.name, tick, room)}${isBlank(beside) && !(same && crowds(tick, room)) ? '' : html`<figcaption>${same && crowds(tick, room) ? ending([{name: same}]) : ''}${beside}</figcaption>`}<output class="plot-tip"></output></figure>`;
  }

  /* ---- pairs: how far one amount stands from another ---- */
  /* No mark passes the end of its row, where the figures stand. */
  /* On a scale from nothing to `top`: a ring where it was, a dot where it is in the colour of its `tone`, and the line between
   * them; one that did not move is a dot alone. */
  const share = (value, top) => at(100 * value / top);
  const shift = ({was, held, tone, ground = 0}, top) => html`<span class="page-road${tone ? ' ' + tone : ''}${ground ? ' is-ground' : ''}" aria-hidden="true" style="${ground ? `--road-ground:${share(ground, top)};` : ''}--road-one:${share(1, top)};--move-from:${share(Math.min(was, held), top)};--move-span:${share(Math.abs(was - held), top)};--move-was:${share(was, top)};--move-now:${share(held, top)}">${was === held ? '' : html`<i></i><b></b>`}<em></em></span>`;
  /* A table's own scale: a half point above the largest weight in it, with a mark at each point. */
  const shiftTop = (all) => Math.max(1, Math.ceil(2 * Math.max(0, ...all.flatMap((x) => [x.was, x.held]))) / 2);
  const shiftScale = (top) => html`<span class="page-scale num" aria-hidden="true">${Array.from({length: Math.floor(top) + 1}, (_, i) => html`<i style="left:${share(i, top)}">${i}%</i>`)}</span>`;
  /* The ring and the dot by their names, for a card that names them in its own line. */
  const sides = (names) => html`${names.map((name, i) => html`<span class="pair-key${i ? '' : ' is-ring'}">${name}</span>`)}`;
  const FEW = 5; // so many rows or less stand further apart
  /* The words of marks on a line `wide` px long, [where, word] each: the first and the last under their marks, and one between them
   * under its own or, where that has no room, at the side of it that has; one with room at neither is left out. `width` is the class that shows them. */
  function apart(marks, wide, width) {
    const taken = [], stand = ([left, word], ways) => {
      const x = wide * left / 100, w = wideOf(word), boxes = {'': [x - w / 2, x + w / 2], 'is-before': [x - w, x], 'is-after': [x, x + w]};
      const way = ways.find((one) => taken.every(([a, b]) => b + param('space-1') <= boxes[one][0] || boxes[one][1] + param('space-1') <= a));
      if (way !== undefined) taken.push(boxes[way]);
      return way === undefined ? '' : html`<i class="${way}${width}" style="left:${at(left)}">${word}</i>`;
    };
    const ends = [marks[0], marks.at(-1)].map((one) => stand(one, [''])), between = marks.slice(1, -1).map((one) => stand(one, ['', 'is-before', 'is-after']));
    return [ends[0], ...between, ends[1]];
  }
  /* Rows of them on one scale: `rows` of {key, name, now, was, tone, said, tip, on}, a dot where each stands and, where it is read
   * against something, a ring there; `said` is the one figure at its end, and `tip` what the pointer says. `names`, [ring, dot],
   * stand over the first row's, each with what `tell` says of it, and are all the scale there is. `tone` is gain or loss for what rose or fell and for nothing else,
   * and `one` for the few to look at; one without is grey beside those, and where none has any, all are the one series. One with a `key` is pressed (`act`), and where some are `on` the rest stand back;
   * one with `go`, {page, extra}, leads there. Parts of one `whole` are bars from nothing, each with its figure and no scale. What
   * is no amount stands `on` a line of its own: rows of places from 0 to 100, {left, ground, marks}, with `marks`, [value, word], where
   * `left` puts them, and the ground up to one of them. */
  function pairs({label, rows: all, names = null, tell = (value) => fmt(value, 1) + '%', act = 'card', whole: parted = false, on = null}) {
    const scale = on ? {left: on.left} : scaleOf(all.flatMap((x) => [x.now, x.was]).filter(Number.isFinite), 4, 1e-9), some = all.some((x) => x.on), both = names && !on && Number.isFinite(all[0]?.was), plainly = all.some((x) => x.tone) ? '' : 'one';
    /* The two stand over their own marks, or where those are close to one another, each on its own side; and none passes the end of
     * its row, where the figures end. */
    const over = both ? [['was', names[0]], ['now', names[1]]].map(([side, name]) => [all[0][side], `${name} ${tell(all[0][side])}`]).sort((a, b) => a[0] - b[0]) : [], close = both && (scale.left(over[1][0]) - scale.left(over[0][0])) * LEAST / 200 < (wideOf(over[0][1]) + wideOf(over[1][1])) / 2 + LINE;
    const end = param('space-4') + Math.max(0, ...all.map((x) => wideOf(x.said))), farthest = ([value, name]) => `min(${at(scale.left(value))},calc(100% + ${Math.floor(end - (close ? wideOf(name) + param('space-1') : wideOf(name) / 2))}px))`;
    /* How long the line of a row is in a picture so wide, and every how many steps of the scale have room for their word on the least. */
    const longest = Math.max(...all.map((x) => wideOf(x.name))), trackOf = (width) => width - param('space-2') - end - (width > LOW ? longest : Math.min(longest, param('pair-name'))), sparse = Math.ceil((Math.max(...scale.all?.map((value) => wideOf(weight(value, scale.step))) || [0]) + param('space-2')) * ((scale.all?.length || 2) - 1) / trackOf(LOW));
    const drawn = (x) => parted ? html`<span class="bar-part" aria-hidden="true" style="--move-span:${share(x.now, scale.all.at(-1))}"></span>` : shift({was: x.was ?? x.now, held: x.now, tone: x.tone || plainly, ...(on ? {ground: on.left(on.ground)} : {})}, on ? 100 : scale.all.at(-1));
    const face = (x) => html`<span class="bar-name" data-tip="@overflow">${x.name}</span>${drawn(x)}<span class="num ${x.tone || ''}">${x.said}</span>`;
    const line = (x) => { const cls = `bar-row${some && !x.on ? ' is-faded' : ''}`, tip = x.tip ? html` data-tip="${x.tip}"` : ''; return html`<li>${x.go ? link(face(x), x.go.page, cls, x.go.extra) : x.key ? btnAttrs(face(x), act, x.key, cls, html`${act === 'card' ? '' : html`aria-pressed="${Boolean(x.on)}"`}${tip}`) : html`<span class="${cls}"${tip}>${face(x)}</span>`}</li>`; };
    const across = (cls, marks) => html`<li class="${cls}" aria-hidden="true"><span class="num">${marks}</span></li>`;
    return html`<figure class="page-picture"><ul class="page-bars${all.length > FEW ? '' : ' is-few'}" aria-label="${label}">${both ? across('pair-heads' + (close ? ' is-close' : ''), over.map((x, i) => html`<small class="${i ? 'is-far' : ''}" style="left:${i ? farthest(x) : at(scale.left(x[0]))}">${x[1]}</small>`)) : ''}${all.map(line)}${parted || both ? '' : across('pair-scale', on ? [[LEAST, ' is-more'], [LOW, ' is-low']].flatMap(([width, cls]) => apart(on.marks.map(([value, word]) => [scale.left(value), word]), trackOf(width), cls)) : scale.all.map((value, i) => html`<i${(scale.all.length - 1 - i) % sparse ? html` class="is-more"` : ''} style="left:${at(scale.left(value))}">${weight(value, scale.step)}</i>`))}</ul></figure>`;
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
    el.closest('.page-picture').querySelector('.plot-said').innerHTML = markupOf(html`${plot.said()}`);
  }
  /* A pointer that rested and then sets out for the sheet finds it where it stood, for its last line can be pressed. */
  const REST = 120, CROSS = 300;
  let moved = {time: 0, x: 0}, crossing = 0;
  function crosses(el, e) {
    if (e.timeStamp - moved.time > REST) crossing = e.timeStamp + CROSS;
    const towards = (el.dataset.side === 'before' ? -1 : 1) * (e.clientX - moved.x) > 0;
    moved = {time: e.timeStamp, x: e.clientX};
    return towards && e.timeStamp < crossing && el.dataset.at !== undefined && Boolean(el.querySelector('.plot-go'));
  }
  /* A dot on two axes has its sheet beside it while the pointer is on either of them, or the focus on the dot. */
  let told = null, going = 0;
  function hush() { clearTimeout(going); going = 0; if (told) delete told.picture.dataset.at; told = null; }
  function tellOf(dot) {
    clearTimeout(going); going = 0;
    if (dot === told?.dot) return;
    hush();
    const picture = dot.closest('[data-dots]'), said = sheets.get(`${dot.dataset.action}:${dot.dataset.value}`), sheet = picture.querySelector(':scope > .plot-tip');
    if (!said) return;
    const all = picture.getBoundingClientRect(), own = dot.getBoundingClientRect(), x = own.left + own.width / 2 - all.left;
    sheet.innerHTML = markupOf(said);
    Object.assign(picture.dataset, {at: dot.dataset.value, side: x > all.width / 2 ? 'before' : 'after'});
    picture.style.setProperty('--plot-at', `${x}px`);
    picture.style.setProperty('--dot-at', `${own.top + own.height / 2 - all.top}px`);
    told = {dot, picture};
  }
  const dotAt = (e) => e.target.closest?.('[data-dots] .plot-spot[data-action]');
  /* A press draws its picture again and the focus comes back to the dot before the dot has its place: its name says the figures by then. */
  function focused(e) { const dot = dotAt(e); if (dot?.closest('[data-ui-style]')) return; if (dot) tellOf(dot); else if (told && !told.picture.contains(e.target)) hush(); }
  let held = null; // the picture a pointer is drawing over, and the day it began on
  const under = (e) => { const el = e.target.closest?.('[data-plot]'), plot = el && plots.get(el.dataset.plot); return plot ? [el, plot] : null; };
  function grab(e) {
    const on = e.button === 0 && !e.target.closest?.('.plot-tip') && under(e);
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
    if (e.target.closest?.('.plot-tip')) { clearTimeout(going); going = 0; return; } // under the pointer the sheet holds still
    const dot = dotAt(e);
    if (dot) tellOf(dot); else if (told && !going) going = setTimeout(hush, REST);
    const on = under(e), left = $('[data-plot][data-at]');
    if (on && crosses(on[0], e)) return;
    if (left && left !== on?.[0]) show(left, plots.get(left.dataset.plot), null);
    if (on) show(...on, placeAt(...on, e.clientX));
  }
  /* A press on its own lets the chosen span go, and a drawn one stays; with none it goes where the day leads. A finger's first press
   * only shows the day. */
  function drop(e) {
    if (held && !held.moved && held.el.isConnected) {
      if (held.plot.chosen) span(held.el, held.plot, 0, 0);
      else if (e.pointerType === 'mouse') held.el.querySelector('.plot-go')?.click();
    }
    held = null;
  }
  function whole(button) { const el = button.closest('.page-picture').querySelector('[data-plot]'); span(el, plots.get(el.dataset.plot), 0, 0); el.focus({preventScroll: true}); }
  /* The arrow keys read a picture place by place while it holds the focus, and with Shift draw a span from the day read; Enter goes
   * where the day leads. */
  function keyed(e) {
    const on = under(e), step = {ArrowRight: 1, ArrowLeft: -1}[e.key], go = e.key === 'Enter' && on?.[0] === e.target && on[0].querySelector('[data-at] .plot-go');
    if (go) { go.click(); return true; }
    if (!on || !step) return false;
    const [el, plot] = on, last = plot.n - 1, here = el.dataset.at === undefined ? last : Number(el.dataset.at), next = Math.max(0, Math.min(last, here + step));
    if (e.shiftKey && plot.spans) { const from = plot.chosen ? plot.chosen[0] === here ? plot.chosen[1] : plot.chosen[0] : here; show(el, plot, next); span(el, plot, from, next); }
    else { if (plot.chosen) span(el, plot, 0, 0); show(el, plot, next); }
    return true;
  }
  /* The line of a few days alone, with no word. */
  const spark = (values) => { const scale = near(known(values)); return html`<span class="plot-spark" aria-hidden="true">${sheet(html`<path class="plot-line" d="${road(values.map((value, i) => Number.isFinite(value) ? [100 * i / (values.length - 1 || 1), scale.top(value)] : null))}"/>`)}</span>`; };
  return {lines, ground, several, near, spark, bars, falls, cells, path, points, lifts, pairs, sides, ahead, shift, shiftTop, shiftScale, parts, weight, led, wideOf, grab, trace, drop, focused, whole, keys: keyed};
})();

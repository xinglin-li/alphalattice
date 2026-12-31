// Places the graph of every task a person can bring, in English and in Chinese, and writes
// docs/site/shapes-placed.json. Nothing is placed by hand: dagre lays each graph out many ways from a
// fixed seed, and the narrowest is kept that has no crossing, no line through a step or a word and no
// word on another. A graph that keeps one after its last try is refused by its name.
//   npm ci --prefix third_party/dagre && node docs/shapes.cjs [task ...]
const fs = require('node:fs');
const path = require('node:path');
const {Worker, isMainThread, parentPort, workerData} = require('node:worker_threads');

const ROOT = path.join(__dirname, '..');
const SHAPES = path.join(ROOT, 'src/alphalattice/foundation/resources/shapes');
const PLACED = path.join(__dirname, 'site/shapes-placed.json');
const TRIES = 2600, ENOUGH = 900, PHONE = 345, LINE = 8.2;
const read = file => JSON.parse(fs.readFileSync(file, 'utf8'));

const width = text => [...text].reduce((sum, c) => sum + (c.codePointAt(0) > 255 ? 1 : 0.56), 0);

function lines(text, language, breaks) {
  if (language === 'zh') {
    if (breaks[text]) return breaks[text].split('|');
    if (width(text) <= LINE) return [text];
    throw new Error(`docs/site/shape-breaks.json: say where "${text}" breaks`);
  }
  const words = text.split(' ');
  let best = [text];
  for (let many = 1; many <= 3; many++) {
    const cuts = many === 1 ? [[]] : many === 2 ? words.slice(1).map((_, i) => [i + 1])
      : words.slice(1).flatMap((_, i) => words.slice(i + 2).map((_, j) => [i + 1, i + 2 + j]));
    const ways = cuts.map(cut => [0, ...cut].map((from, i) => words.slice(from, cut[i]).join(' ')));
    const widest = way => Math.max(...way.map(width));
    ways.sort((a, b) => widest(a) - widest(b));
    if (ways.length) best = ways[0];
    if (widest(best) <= LINE + 1.4) break;
  }
  return best;
}

const crosses = (a, b, c, d) => {
  const side = (p, q, r) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
  return side(a, b, c) * side(a, b, d) < 0 && side(c, d, a) * side(c, d, b) < 0;
};
const within = (a, b, box) => {
  for (let t = 0; t <= 1; t += 0.05) {
    const x = a[0] + (b[0] - a[0]) * t, y = a[1] + (b[1] - a[1]) * t;
    if (x > box.l && x < box.r && y > box.t && y < box.b) return true;
  }
  return false;
};
const over = (a, b) => a.l < b.r && b.l < a.r && a.t < b.b && b.t < a.b;

function curve(points) {
  if (points.length < 3) return points;
  const last = points.at(-1), q = [points[0], points[0], ...points, last, last], out = [points[0]];
  for (let i = 1; i < q.length - 2; i++) for (let t = 0.25; t <= 1; t += 0.25) {
    const f = [(1 - t) ** 3 / 6, (3 * t ** 3 - 6 * t * t + 4) / 6, (-3 * t ** 3 + 3 * t * t + 3 * t + 1) / 6, t ** 3 / 6];
    out.push([0, 1].map(k => f[0] * q[i - 1][k] + f[1] * q[i][k] + f[2] * q[i + 1][k] + f[3] * q[Math.min(i + 2, q.length - 1)][k]));
  }
  return out;
}

function edgeOf(node, gate, from) {
  const dx = from[0] - node.x, dy = from[1] - node.y, w = node.width / 2, h = node.height / 2;
  if (!gate) {
    const s = Math.min(w / Math.abs(dx || 1e-9), h / Math.abs(dy || 1e-9));
    return [node.x + dx * s, node.y + dy * s];
  }
  const six = [[-w, 0], [-w + 16, -h], [w - 16, -h], [w, 0], [w - 16, h], [-w + 16, h]];
  let best = [node.x + dx, node.y + dy], near = 9;
  six.forEach((a, i) => {
    const b = six[(i + 1) % 6], ex = b[0] - a[0], ey = b[1] - a[1], d = dx * ey - dy * ex;
    if (!d) return;
    const s = (a[0] * ey - a[1] * ex) / d, u = (a[0] * dy - a[1] * dx) / d;
    if (s > 0 && u >= 0 && u <= 1 && s < near) { near = s; best = [node.x + dx * s, node.y + dy * s]; }
  });
  return best;
}

function place(name, language, kinds, breaks) {
  const dagre = require(path.join(ROOT, 'third_party/dagre/node_modules/@dagrejs/dagre'));
  const shape = read(path.join(SHAPES, `${name}.json`));
  let seed = 7;
  const next = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
  const mixed = list => {
    const out = list.slice();
    for (let i = out.length - 1; i > 0; i--) { const j = Math.floor(next() * (i + 1)); [out[i], out[j]] = [out[j], out[i]]; }
    return out;
  };
  const steps = Object.fromEntries(Object.entries(shape.steps).map(([id, step]) => {
    const said = lines(step.says[language], language, breaks), kind = kinds[step.kind].name[language];
    const wide = Math.max(...said.map(line => width(line) * 13.2), width(kind) * 12 + (step.opens ? 34 : 16));
    return [id, {gate: !!step.gate, said, width: wide + (step.gate ? 46 : 24), height: (step.gate ? 62 : 50) + (said.length - 1) * 17}];
  }));
  const ids = ['in', ...Object.keys(steps), 'out'];
  const roads = shape.roads.map((road, i) => [road, i, road.when?.[language] ?? '']);
  let best = null;
  for (let k = 0; k < TRIES && !(best && best.bad === 0 && k > ENOUGH); k++) {
    const g = new dagre.graphlib.Graph({multigraph: true}), align = ['', 'UL', 'UR', 'DL'][Math.floor(k / 3) % 4];
    g.setGraph({rankdir: 'TB', nodesep: 14, ranksep: 32, edgesep: 12, marginx: 8, marginy: 6,
      ranker: ['network-simplex', 'tight-tree', 'longest-path'][k % 3], ...(align ? {align} : {})});
    g.setDefaultEdgeLabel(() => ({}));
    for (const id of k ? mixed(ids) : ids) {
      g.setNode(id, steps[id] ? {width: steps[id].width, height: steps[id].height} : {width: 52, height: 26});
    }
    for (const [road, i, when] of k ? mixed(roads) : roads) {
      g.setEdge(road.from, road.to, when ? {width: width(when) * 12 + 12, height: 18, labelpos: 'c'} : {}, `e${i}`);
    }
    dagre.layout(g);
    const drawn = roads.map(([road, i, when]) => {
      const at = g.edge(road.from, road.to, `e${i}`), points = at.points.map(p => [p.x, p.y]);
      points[0] = edgeOf(g.node(road.from), steps[road.from]?.gate, points[1]);
      points[points.length - 1] = edgeOf(g.node(road.to), steps[road.to]?.gate, points.at(-2));
      const half = width(when) * 6 + 5;
      return {road, points, line: curve(points), x: at.x, y: at.y, word: when ? {l: at.x - half, r: at.x + half, t: at.y - 10, b: at.y + 10} : null};
    });
    const boxes = ids.map(id => [id, g.node(id)]).map(([id, n]) => [id, {l: n.x - n.width / 2 + 1, r: n.x + n.width / 2 - 1, t: n.y - n.height / 2 + 1, b: n.y + n.height / 2 - 1}]);
    let crossing = 0, through = 0, words = 0, turned = 0;
    const passes = (line, box) => line.some((p, i) => i && within(line[i - 1], p, box));
    drawn.forEach((one, i) => {
      drawn.slice(i + 1).forEach(other => {
        for (let m = 1; m < one.line.length; m++) for (let n = 1; n < other.line.length; n++) {
          if (crosses(one.line[m - 1], one.line[m], other.line[n - 1], other.line[n])) crossing++;
        }
        if (one.word && other.word && over(one.word, other.word)) words++;
      });
      for (const [id, box] of boxes) {
        if (id === one.road.from || id === one.road.to) continue;
        if (passes(one.line, box)) through++;
        if (one.word && over(one.word, box)) words++;
      }
      for (const other of drawn) if (other !== one && other.word && passes(one.line, other.word)) words++;
    });
    const beside = {};
    for (const {road} of drawn) if (!road.when) (beside[road.from] ??= []).push(g.node(road.to).x);
    for (const xs of Object.values(beside)) xs.forEach((x, i) => { if (i && x < xs[i - 1]) turned++; });
    const {width: w, height: h} = g.graph(), bad = crossing * 3 + through * 4 + words * 2;
    const score = bad * 1000 + Math.max(0, w - PHONE) * 6 + w * 0.4 + h * 0.15 + turned * 120;
    if (!best || score < best.score) best = {score, bad, crossing, through, words, w, h, g, drawn};
  }
  const round = v => +v.toFixed(1);
  return {
    name, language, bad: best.bad, told: `${best.crossing} crossing, ${best.through} through a step, ${best.words} on a word`,
    placed: {
      size: [Math.ceil(best.w), Math.ceil(best.h)],
      steps: Object.fromEntries(ids.map(id => { const n = best.g.node(id); return [id, {at: [n.x, n.y, n.width, n.height].map(round), lines: steps[id]?.said ?? []}]; })),
      roads: best.drawn.map(one => ({points: one.points.map(p => p.map(round)), word: one.word ? [round(one.x), round(one.y)] : null})),
    },
  };
}

if (isMainThread) {
  const {order, kinds} = read(path.join(SHAPES, 'kinds.json')), breaks = read(path.join(__dirname, 'site/shape-breaks.json'));
  const asked = process.argv.slice(2), placed = fs.existsSync(PLACED) ? read(PLACED) : {};
  const waiting = (asked.length ? asked : order).flatMap(name => ['en', 'zh'].map(language => ({name, language})));
  const refused = [];
  const work = () => new Promise((done, fail) => {
    const worker = new Worker(__filename, {workerData: {kinds, breaks}});
    const give = () => { const one = waiting.shift(); if (one) worker.postMessage(one); else worker.terminate().then(done); };
    worker.on('message', one => {
      (placed[one.name] ??= {})[one.language] = one.placed;
      console.log(`${one.name} ${one.language} ${one.placed.size.join('x')}${one.bad ? `  REFUSED: ${one.told}` : ''}`);
      if (one.bad) refused.push(`${one.name} (${one.language}): ${one.told}`);
      give();
    });
    worker.on('error', fail);
    give();
  });
  Promise.all(Array.from({length: 6}, work)).then(() => {
    if (refused.length) throw new Error(`simplify these graphs, never draw a line by hand:\n${refused.join('\n')}`);
    const row = name => `${JSON.stringify(name)}: {\n"en": ${JSON.stringify(placed[name].en)},\n"zh": ${JSON.stringify(placed[name].zh)}}`;
    fs.writeFileSync(PLACED, `{\n${order.map(row).join(',\n')}\n}\n`);
  }).catch(error => { console.error(String(error.message ?? error)); process.exit(1); });
} else {
  parentPort.on('message', ({name, language}) => parentPort.postMessage(place(name, language, workerData.kinds, workerData.breaks)));
}
